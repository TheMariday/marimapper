import argparse
import importlib.metadata
import logging
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import viser

from marimapper.backends import backend_utils
from marimapper.scene import START_LOOK_AT, START_POSITION, SceneRenderer
from marimapper.ui import exports
from marimapper.ui import project
from marimapper.ui import transform
from marimapper.camera_list import CameraWatcher
from marimapper.ui.cameras import Cameras
from marimapper.ui.capture import Capture
from marimapper.ui.controls import Controls
from marimapper.ui.jobs import Busy, Jobs
from marimapper.ui import commands
from marimapper.ui import jobs
from marimapper.ui.commands import CommandQueue, needs_the_camera
from marimapper.ui.custom_ui_elements import notify
from marimapper.ui.led_backend import LedBackend
from marimapper.ui.mapping import Mapping
from marimapper.ui.projects import NothingToImport, Projects, scans_from
from marimapper.ui.scene_feed import SceneFeed
from marimapper.ui.pipeline import Pipeline
from marimapper.events import (
    CameraLost,
    Detected,
    Frame,
    PipelineError,
    PipelineStopped,
    ReconstructFailed,
    Reconstructed,
    ScanFailed,
    ScanFinished,
)
from marimapper.ui.camera_panel import CameraPanel
from marimapper.ui.configure import Configure
from marimapper.ui import fixture_library
from marimapper.ui.fixture_panel import FixturePanel
from marimapper.ui.fixtures import Fixtures
from marimapper.ui.scan_list import ScanList
from marimapper.ui.scanning import Scanning
from marimapper.ui.selection import Eye, Selection
from marimapper.ui.sidebar import MarimapperSidebar
from marimapper.ui.state import MMState
from marimapper.ui.ui_style import Color, populate_theme
from marimapper.utils import quieten_empty_websocket_connections

TICK_SECONDS = 1 / 30

# every button writes to disk, so serve this machine only, not 0.0.0.0
LOCALHOST = "127.0.0.1"


class MarimapperUI:
    """Owns the state, the parts, and the loop that joins them.

    viser callbacks only queue commands; tick() is the one place they run.
    """

    def __init__(self, port: Optional[int] = None, import_from=None):
        """port=0 lets tests take a free one. import_from is offered on the splash."""
        self.import_from = import_from
        logging.info("Marimapper UI initialising")
        self.server = (
            viser.ViserServer(host=LOCALHOST)
            if port is None
            else viser.ViserServer(host=LOCALHOST, port=port, verbose=False)
        )
        populate_theme(self.server.gui)

        self.state = MMState()
        self._loop_thread = None  # set on the first tick; only it may render
        self.commands = CommandQueue()
        self.pipeline = Pipeline()
        self.jobs = Jobs()
        self.cameras = Cameras(self)
        self.camera_watcher = CameraWatcher()
        self.camera_watcher.start()
        self.state.available_cameras = self.camera_watcher.cameras

        self.sidebar = MarimapperSidebar(self.server.gui, self.state)
        self.scan_list = ScanList(
            self.server.gui, self.sidebar.scans_tab, self.commands, self
        )
        self.camera_panel = CameraPanel(
            self.server.gui, self.sidebar.camera_folder, self.commands, self
        )
        self.configure = Configure(self)
        self.scene = SceneRenderer(self.server.scene)
        # for browsers yet to arrive: one already open keeps its own view
        self.server.initial_camera.position = START_POSITION
        self.server.initial_camera.look_at = START_LOOK_AT
        self.scene.on_transform(
            lambda handle: self.commands.later(
                self.mapping.map_moved,
                transform.Transform(handle.position, handle.wxyz),
            )
        )
        self.selection = Selection(self)
        self.scene.on_led_click(
            lambda led_id: self.commands.later(self.selection.toggle, led_id)
        )
        self.scene.on_box(self.box_dragged)
        self.mapping = Mapping(self)
        self.fixtures = Fixtures(self)
        self.fixture_panel = FixturePanel(
            self.server.gui,
            self.sidebar.fixtures_tab,
            self.commands,
            self.state,
            self,
        )
        self.scanning = Scanning(self)
        self.scene_feed = SceneFeed(self, self.scene)

        self.led_backend = LedBackend(self)
        self.led_backend.choose(self.state.backend)

        self._handlers = {
            Frame: lambda event: self.show_frame(event.jpeg),
            Detected: lambda event: self.scanning.detected(event.led_id, event.point),
            ScanFinished: self.scanning.finished,
            ScanFailed: self.scanning.failed,
            Reconstructed: self.mapping.landed,
            ReconstructFailed: self.mapping.failed,
            PipelineStopped: self.led_backend.fell_over,
            CameraLost: self.cameras.lost,
        }

        self.projects = Projects(self)

        self.controls = Controls(
            self.server, self.sidebar, self.state, self.commands, self
        )

        logging.info("Marimapper UI initialised")

    def box_dragged(self, event) -> None:
        """On viser's thread: where the browser looks from is read now, before
        anybody turns the view."""
        self.commands.later(
            self.selection.add_box,
            event.screen_min,
            event.screen_max,
            Eye.of(event.client.camera),
        )

    def url(self) -> str:
        """By address: Windows resolves localhost to ::1, which viser does not serve."""
        return f"http://127.0.0.1:{self.server.get_port()}"

    def open_in_browser(self):
        logging.info("Marimapper UI is at %s", self.url())
        webbrowser.open(self.url())

    def tick(self):
        """One pass of the loop: jobs land, commands run, events arrive, then one redraw."""
        self._loop_thread = threading.get_ident()

        for then, result, error in self.jobs.collect():
            try:
                then(result, error)
            except (PipelineError, Busy) as failure:
                self.say(str(failure), error=True)
            except Exception:  # a failed job must not take the UI down
                logging.exception("a background job failed")

        for command in self.commands.drain():
            try:
                self.apply(command)
            except (PipelineError, Busy) as error:
                self.say(str(error), error=True)
            except Exception:  # a bad command must not take the UI down
                logging.exception("%s failed", commands.describe(command))

        for event in self.safely("polling the pipeline", self.pipeline.poll) or ():
            self.safely(f"handling {type(event).__name__}", self.handle, event)

        self.safely("watching the cameras", self.cameras.watch, self.camera_watcher)
        self.safely("waiting on the camera", self.cameras.check_opening, time.time())

        self.safely("looking for fixtures", self.fixtures.tick)
        self.safely("reconstructing live", self.mapping.reconstruct_live)
        self.safely("drawing the scene", self.scene_feed.draw)

        self.safely("saving", self.projects.tick)
        self.safely("settling the session", self.settle)

        if self.state.dirty():
            self.state.redrawn()
            self.safely("drawing the sidebar", self.render)

    def settle(self) -> None:
        """Copy into the session what the pipeline and the jobs already know,
        once a tick and only when it changed: the state is what the sidebar is
        drawn from, and an assignment to it is what asks for a redraw. Nothing
        else writes these, so they can't disagree with what they mirror."""
        backend_job = self.jobs.running_in(jobs.BACKEND)
        settled = {
            "reconstructing": self.pipeline.reconstructing(),
            "connecting": backend_job in (jobs.CONNECTING, jobs.DISCONNECTING),
            "uploading_map": backend_job == jobs.UPLOADING_MAP,
            "camera_closing": self.jobs.running_in(jobs.CAMERA) == jobs.CLOSING_CAMERA,
        }
        for name, value in settled.items():
            if getattr(self.state, name) != value:
                setattr(self.state, name, value)

    def safely(self, what: str, work, *args):
        """One part of the tick, which failing must not take the rest down:
        it used to end the process, scans and all. Returns what work did."""
        try:
            return work(*args)
        except (PipelineError, Busy) as failure:
            self.say(str(failure), error=True)
        except Exception:
            logging.exception("%s failed", what)
        return None

    def apply(self, command):
        if self.jobs.busy(jobs.CAMERA) and commands.wants_the_camera(command):
            raise PipelineError(
                f"{self.jobs.running_in(jobs.CAMERA)} is still going, hold on"
            )

        command()

    def show_frame(self, jpeg: bytes):
        """Decode once, for every panel showing it."""
        if not self.state.camera_connected:
            return  # still on its way out: the preview has already gone grey
        self.cameras.saw_a_picture()
        image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if image is not None:
            rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            self.camera_panel.show_frame(rgb)
            self.configure.show_frame(rgb)

    def handle(self, event):
        self._handlers[type(event)](event)

    def redraw(self):
        """Ask for a redraw, for changes the state cannot see."""
        self.state.ask_for_redraw()

    def render(self):
        if self._loop_thread not in (None, threading.get_ident()):
            raise RuntimeError(
                "render() was called off the loop. Assign to the state instead "
                "and let the loop draw it; see MMState.__setattr__."
            )

        self.sidebar.render(
            self.state, self.configure.is_open(), self.capture, self.mapping.leds_3d
        )
        self.scene.set_transform(self.state.map_transform)
        self.scan_list.render(
            self.state,
            self.mapping.reconstructed(),
            self.mapping.left_out(),
            self.mapping.view_errors(),
        )
        self.fixture_panel.render(self.state, self.mapping.leds_3d.ids)
        self.camera_panel.render(self.state)
        self.configure.render(self.state)

    def hardware_lost(self, reason: str = ""):
        """The camera or the backend has gone: the scan and Configure stop.
        A scan that found something is asked about, saying why it ended."""
        self.scanning.halt(reason)
        self.configure.stop()

    def say(self, message: str, error: bool = False):
        """A notice in every browser, for a while."""
        clients = list(self.server.get_clients().values())
        if clients:
            notify(clients, message, color=Color.ERROR if error else Color.DEFAULT)
        logging.info("Marimapper UI: %s", message)

    def tell(self, message: str) -> None:
        """Like say, but it stays up until OK: for what went wrong with a scan."""
        clients = list(self.server.get_clients().values())
        if clients:
            notify(clients, message, notification=False, modal=True)
        logging.info("Marimapper UI: %s", message)

    @property
    def capture(self) -> Optional[Capture]:
        return self.scanning.capture

    # Widgets queue the owning part's method directly. What is left here spans
    # parts: browsers coming and going, the camera, and exports.

    def browser_arrived(self, client):
        """A browser arriving mid-question is asked it too, so a refresh can answer."""
        self.scanning.ask(client)

    @needs_the_camera
    def choose_camera(self, source: str, value=None):
        """Choosing puts down whatever was open, so Configure closes first."""
        self.configure.stop()
        self.cameras.choose(source, value)

    @needs_the_camera
    def connect_camera(self):
        self.cameras.connect()

    @needs_the_camera
    def disconnect_camera(self):
        self.configure.stop()
        self.cameras.disconnect()

    def browser_left(self, client):
        """A browser has gone; Configure, if it was there, is put away properly."""
        if self.configure.belongs_to(client):
            self.configure.stop()
        self.scanning.browser_left(client)

    def export(self, kind: str, client=None):
        """Send a file of the project to the browser. Nothing is written beside it."""
        if not self.state.name:
            raise PipelineError("Create or load a project before exporting")

        try:
            download = exports.build(
                kind,
                self.state,
                self.mapping.map_as_shown(),
                self.fixtures.library,
            )
        except (exports.NothingToExport, exports.NoSuchExport) as why:
            raise PipelineError(str(why)) from why

        named = f"{project.slugify(self.state.name)}_{download.filename}"
        (client or self.server).send_file_download(
            named,
            download.content,
            save_immediately=True,
        )
        if download.note:
            self.say(download.note)


def existing_file(text: str) -> Path:
    """Refused here, before the server starts: Connect is too late to hear of it."""
    path = Path(text).expanduser()
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"there is no file at {path.resolve()}")
    return path


def directory_of_maps(text: str) -> Path:
    """Refused here, before the server starts: the splash is too late to hear of it."""
    path = Path(text).expanduser()
    try:
        scans_from(path)
    except NothingToImport as why:
        raise argparse.ArgumentTypeError(str(why)) from why
    return path


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="marimapper",
        description="Scan LEDs in 3D space using your webcam.",
    )
    parser.add_argument(
        "--import-from",
        metavar="DIRECTORY",
        type=directory_of_maps,
        help="A directory of led_map_2d_*.csv files, offered on the splash "
        "as somewhere to start a project from.",
    )
    parser.add_argument(
        "--projects",
        metavar="DIRECTORY",
        help="Where to keep projects, instead of this platform's own place "
        "for them. The splash says which directory is in use.",
    )
    parser.add_argument(
        "--custom-backend",
        metavar="FILE",
        type=existing_file,
        help="A python file with a Backend class with light (or set_led) in it. It is "
        "offered in the backend dropdown under that file's own name.",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {installed_version()}",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Log everything, for working out what went wrong.",
    )
    return parser.parse_args(argv)


def installed_version() -> str:
    try:
        return importlib.metadata.version("marimapper")
    except importlib.metadata.PackageNotFoundError:
        return "(not installed)"


def main(argv=None):
    args = parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO)
    quieten_empty_websocket_connections()

    if args.projects:
        project.use_directory(args.projects)
    logging.info("Projects are kept in %s", project.projects_directory())
    fixture_library.make_directory()
    logging.info("GDTF files go in %s", fixture_library.fixtures_directory())

    if args.custom_backend:
        named = backend_utils.use_custom_backend(args.custom_backend)
        logging.info("Using the custom LED driver in %s", named)

    marimapper_ui = MarimapperUI(import_from=args.import_from)
    marimapper_ui.open_in_browser()

    try:
        while True:
            marimapper_ui.tick()
            time.sleep(TICK_SECONDS)
    except KeyboardInterrupt:
        print("shutting down")
    finally:
        marimapper_ui.projects.save()
        marimapper_ui.camera_watcher.stop()
        marimapper_ui.pipeline.close()


if __name__ == "__main__":
    main()
