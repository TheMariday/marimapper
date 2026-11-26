"""The 3D map on show, and when to ask for another.

Never saved: rebuilt when a project opens and when what feeds it changes,
and during a scan as it goes.
"""

import time

from marimapper.led import get_all_views
from marimapper.processes.queues import ReconstructRequest
from marimapper.ui import scans, transform
from marimapper.ui.pipeline_events import Reconstructed, ReconstructFailed

# colmap needs two views to place anything
MIN_VIEWS = 2

# what -1 (no limit) is handed over as: gap filling would read -1 as none
NO_LIMIT_FILL = 10000
NO_LIMIT_ERROR = 10000.0


def unlimited_as(value, limit):
    return limit if value < 0 else value


class Mapping:
    def __init__(self, app):
        self._app = app
        self._state = app.state
        self.leds_3d: list = []
        self._reconstructed_at = 0.0
        self._placed_for = None
        self._placed: set = set()
        # kept since the last map was looked at: is each one's camera in it?
        self._unchecked: set = set()
        # what the last judged map placed and left out, held between
        self._reconstructed: frozenset = frozenset()
        self._left_out: frozenset = frozenset()

    @property
    def _pipeline(self):
        """Asked each time: tests swap it for a fake."""
        return self._app.pipeline

    def request_reconstruction(self) -> None:
        """Something feeding the map changed: rebuild it, if that is automatic."""
        if self._state.auto_reconstruct:
            self.reconstruct_now()

    def set_auto_reconstruct(self, on: bool) -> None:
        """Turned back on, it catches up with whatever changed while off."""
        self._state.auto_reconstruct = on
        if on:
            self.reconstruct_now()

    def set_reconstruct_delay(self, seconds: float) -> None:
        self._state.reconstruct_delay = max(0.0, float(seconds))

    def reconstruct_live(self) -> None:
        """During a scan, ask for another map once the last has landed, the delay
        has passed and the scan has found something new. Called every tick.
        """
        state, capture = self._state, self._app.capture
        if not (state.auto_reconstruct and state.scanning):
            return
        if capture is None or state.reconstructing:
            return
        if time.time() - self._reconstructed_at < state.reconstruct_delay:
            return
        if not capture.has_news():
            return  # nothing new to solve with

        capture.sent_live()
        self.reconstruct_now()

    def leds_to_reconstruct(self) -> list:
        """The enabled scans, and the scan in flight even while it waits on an answer."""
        leds = scans.leds_2d(self._state)
        if self._app.capture is not None:
            leds += self._app.capture.leds_2d()
        return leds

    def reconstruct_now(self) -> None:
        state = self._state
        if not state.name:
            return

        leds_2d = self.leds_to_reconstruct()
        if len({led.view_id for led in leds_2d}) < MIN_VIEWS:
            self.clear_map()
            return

        state.reconstructing = True
        self._pipeline.reconstruct(
            camera_model=state.camera_model,
            request=ReconstructRequest(
                leds_2d=leds_2d,
                interpolation_max_fill=unlimited_as(state.led_fill, NO_LIMIT_FILL),
                interpolation_max_error=unlimited_as(
                    state.interpolation_max_error, NO_LIMIT_ERROR
                ),
            ),
        )

    def landed(self, event: Reconstructed) -> None:
        self.show_map(event.leds_3d)
        # the pipeline may already have sent the next one
        self._state.reconstructing = self._pipeline.reconstructing()
        self.say_what_was_not_placed()

    def check_placed(self, view_id: int) -> None:
        """Once the map has this scan in it, say if its camera couldn't be placed."""
        self._unchecked.add(view_id)

    def say_what_was_not_placed(self) -> None:
        """Only from a map built with every kept scan, and none still to come.

        Mid-scan maps are skipped: early on, a camera is often not placed yet.
        """
        state = self._state
        if not self._unchecked or state.reconstructing or state.mid_scan():
            return

        enabled = {scan.view_id for scan in state.active_scans()}
        unplaced = sorted((self._unchecked & enabled) - self.placed_view_ids())
        self._unchecked = set()
        if not unplaced:
            return

        names = " and ".join(scans.name_for(state, view_id) for view_id in unplaced)
        cameras = "camera" if len(unplaced) == 1 else "cameras"
        self._app.tell_all(
            f"The {cameras} for {names} couldn't be placed, so LEDs only seen "
            "from there aren't in the map. A scan from part way between there "
            "and the others usually helps."
        )

    def judge(self) -> None:
        """Which cameras the map placed and left out.

        Judged only from a finished map, with none still coming and no scan
        running, and held in between: live rebuilds place and lose a camera,
        and it would flicker between the two.
        """
        state = self._state
        if state.reconstructing or state.mid_scan():
            return
        placed = self.placed_view_ids()
        self._reconstructed = frozenset(placed)
        # before any map, nothing has been left out yet
        unplaced = scans.unplaced(state, placed)
        self._left_out = frozenset(unplaced if self.leds_3d else ())

    def reconstructed(self) -> frozenset:
        """Scans whose camera the map placed."""
        self.judge()
        return self._reconstructed

    def left_out(self) -> frozenset:
        """Enabled scans whose camera the map couldn't place."""
        self.judge()
        enabled = {scan.view_id for scan in self._state.active_scans()}
        return self._left_out & enabled

    def forget_project(self) -> None:
        """Another project: its scans share view ids with the last one's."""
        self._unchecked = set()
        self._reconstructed = frozenset()
        self._left_out = frozenset()
        self.clear_map()

    def failed(self, event: ReconstructFailed) -> None:
        """The last map stands; the next change tries again."""
        self._reconstructed_at = time.time()
        self._state.reconstructing = self._pipeline.reconstructing()
        self._app.notify_all(f"Reconstruction failed: {event.message}", error=True)

    def show_map(self, leds_3d: list) -> None:
        self._reconstructed_at = time.time()
        self.leds_3d = leds_3d
        self._state.reconstructed_count = len(leds_3d)
        self._state.gap_filled_count = sum(led.interpolated for led in leds_3d)
        # colmap placed it twice, from cameras that disagreed: one point between
        self._state.merged_count = sum(led.merged for led in leds_3d)

    def clear_map(self) -> None:
        """No map, and nothing on its way allowed to land."""
        self._pipeline.forget_reconstruction()
        self.show_map([])
        self._state.reconstructing = self._pipeline.reconstructing()

    def map_moved(self, moved) -> None:
        if moved == self._state.map_transform:
            return  # our own write coming back round

        self._state.map_transform = moved

    def reset_transform(self) -> None:
        self._state.map_transform = transform.identity()
        self._app.scene.set_transform(self._state.map_transform)

    def placed_view_ids(self) -> set:
        """The views the map placed, worked out once a map."""
        if self._placed_for is not self.leds_3d:
            self._placed_for = self.leds_3d
            self._placed = {view.view_id for view in get_all_views(self.leds_3d)}
        return self._placed

    def map_as_shown(self) -> list:
        """The map with the handle's transform applied, as exports want it."""
        return transform.applied(self.leds_3d, self._state.map_transform)
