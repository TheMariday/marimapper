"""The LED backend's lifecycle as the UI sees it: the counterpart of Cameras.

Choosing a driver, connecting, the LED lit by hand, and uploading a map.
"""

import logging
from functools import partial

from marimapper.backends import backend_utils
from marimapper.ui import exports, jobs
from marimapper.ui.backends import BackendUI
from marimapper.ui.pipeline_events import PipelineError, PipelineStopped


class LedBackend:
    def __init__(self, app):
        self._app = app
        self._state = app.state
        self.ui = None
        # the LED lit by hand, so lighting another can put it out
        self._test_led_lit = None

    @property
    def _pipeline(self):
        """Asked each time: tests swap it for a fake."""
        return self._app.pipeline

    def choose(self, name: str) -> None:
        """Swap the settings panel for this driver's, filled with what was typed before."""
        app, state = self._app, self._state
        if self.ui is not None:
            self.ui.remove()

        with app.sidebar.backend_folder:
            self.ui = BackendUI(
                app.server.gui,
                name,
                saved=state.backend_settings.get(name, {}),
                on_change=self._settings_changed,
            )

        if name and self.ui.name != name:
            logging.warning("No backend called %s; choose one", name)

        spec = backend_utils.BY_NAME.get(self.ui.name)
        offers = spec is not None and spec.offers(backend_utils.UPLOAD)
        state.upload_to = self.ui.name if offers else ""

        app.sidebar.set_led_driver_ui(self.ui)

    def _settings_changed(self, values: dict) -> None:
        """Keep what was typed into the driver's settings with the project.

        On viser's thread, so it only assigns.
        """
        name = self.ui.name
        if not name:
            return
        self._state.backend_settings = {**self._state.backend_settings, name: values}

    def connect(self) -> None:
        if not self._state.name:
            raise PipelineError("Create or load a project before connecting")
        if self.ui is None or self.ui.spec is None:
            raise PipelineError("Choose a backend before connecting")

        # read on the loop, so the job touches nothing shared
        try:
            factory = self.ui.factory()
        except (
            Exception
        ) as failure:  # a setting the driver refuses, like ArtNet's counts
            raise PipelineError(f"Could not open the LED backend: {failure}")
        start = partial(self._pipeline.start, backend_factory=factory)

        self._state.connecting = True

        self._app.jobs.start(
            "Connecting",
            start,
            lambda led_count, error: self.connected(
                self._app.cameras.live(), led_count, error
            ),
            lane=jobs.BACKEND,
        )

    def connected(self, has_camera: bool, led_count, error) -> None:
        state = self._state
        state.connecting = False

        if error is not None:
            raise error

        state.backend_leds = led_count
        state.backend_connected = True
        # a custom driver may only say what it offers once built
        if not state.upload_to and self._pipeline.can_upload_map():
            state.upload_to = state.backend

        if has_camera:
            self._app.notify_all(
                "Connected to the camera and the backend, "
                f"which reports {led_count} LEDs."
            )
        else:
            self._app.notify_all(
                f"Connected to the backend, which reports {led_count} LEDs. "
                "Choose a camera under Camera to configure and scan."
            )

    def disconnect(self, then=None) -> None:
        """Put the LED backend down, as a job, then carry on with `then`."""
        self._state.connecting = True

        self._app.jobs.start(
            "Disconnecting",
            self._pipeline.stop_backend,
            lambda _result, error: self.disconnected(error, then),
            lane=jobs.BACKEND,
        )

    def disconnected(self, error, then=None) -> None:
        self._state.connecting = False
        self.gone()

        if error is not None:
            raise error

        if then is not None:
            then()
        else:
            self._app.cameras.refresh()

    def fell_over(self, event: PipelineStopped) -> None:
        self.gone()
        self._app.notify_all(event.message, error=True)

    def gone(self) -> None:
        """Whichever way it went, nothing that needed it carries on."""
        # closing Configure puts out its LED, so before forgetting which
        self._app.hardware_lost()
        self._state.uploading_map = False
        self._state.backend_connected = False
        self._state.backend_leds = 0
        self._test_led_lit = None

    def set_test_led(self, on: bool) -> None:
        """Light the LED under test, putting out whichever was lit before."""
        wanted = self._state.test_led if on else None

        if self._test_led_lit is not None and self._test_led_lit != wanted:
            self._pipeline.set_test_led(self._test_led_lit, False)

        if wanted is not None:
            self._pipeline.set_test_led(wanted, True)

        self._test_led_lit = wanted

    def upload_map(self) -> None:
        """Send the map to the controller as a background job."""
        state = self._state
        if state.uploading_map:
            return  # a second click while the first is on its way
        reason = state.why_not_upload()
        if reason:
            raise PipelineError(reason)

        positions = exports.map_positions(self._app.mapping.map_as_shown())
        if not positions:
            raise PipelineError("Nothing has been reconstructed yet.")

        # Busy raises here, before the flag is set
        self._app.jobs.start(
            "Uploading the map",
            partial(self._pipeline.upload_map, positions),
            self.uploaded,
            lane=jobs.BACKEND,
        )
        state.uploading_map = True

    def uploaded(self, _result, error) -> None:
        state = self._state
        state.uploading_map = False
        if error is not None:
            state.export_note = f"_Upload failed: {error}_"
            self._app.notify_all(f"Map upload failed: {error}", error=True)
            return
        state.export_note = f"_Uploaded the map to {state.upload_to}_"
        self._app.notify_all(f"Uploaded the map to {state.upload_to}")
