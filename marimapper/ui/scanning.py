"""A scan's life: started, fed detections, then kept, discarded or asked about."""

from typing import Optional

from marimapper.ui.commands import needs_the_camera
from marimapper.ui import dialogs, movement, ranges, scans
from marimapper.ui.capture import Capture
from marimapper.ui.per_browser import PerBrowser
from marimapper.ui.pipeline_events import PipelineError, ScanFailed, ScanFinished


class Scanning:
    def __init__(self, app):
        self._app = app
        self._state = app.state
        self._capture: Optional[Capture] = None
        self._asking = PerBrowser()
        # id(scan) -> (scan, its points): a kept scan never changes, so they are
        # worked out once. The scan is held so its id cannot be reused meanwhile.
        self._kept_points: dict = {}

    @property
    def capture(self) -> Optional[Capture]:
        return self._capture

    @capture.setter
    def capture(self, capture: Optional[Capture]) -> None:
        self._capture = capture
        self._undecided_changed()

    def _undecided_changed(self) -> None:
        """The session's copy of whether the capture waits on an answer: set only here."""
        capture = self._capture
        self._state.scan_undecided = capture is not None and capture.undecided

    def capturing(self) -> Optional[int]:
        return self.capture.view_id if self.capture is not None else None

    def is_capture(self, view_id: int) -> bool:
        return self.capture is not None and self.capture.view_id == view_id

    def name(self, view_id: int) -> str:
        started = self.capture.name if self.is_capture(view_id) else ""
        return scans.name_for(self._state, view_id, started)

    def points(self, view_id: int) -> list:
        if self.is_capture(view_id):
            return self.capture.points()

        scan = scans.by_view_id(self._state, view_id)
        return self.kept_points(scan) if scan is not None else []

    def kept_points(self, scan) -> list:
        """A kept scan's points, worked out once."""
        found = self._kept_points.get(id(scan))
        if found is not None and found[0] is scan:
            return found[1]

        if len(self._kept_points) > 2 * len(self._state.scans) + 8:
            # scans replaced or deleted leave theirs behind
            live = {id(kept) for kept in self._state.scans}
            self._kept_points = {
                key: entry for key, entry in self._kept_points.items() if key in live
            }

        points = scans.points_for(scan)
        self._kept_points[id(scan)] = (scan, points)
        return points

    @needs_the_camera
    def begin(self) -> None:
        app, state = self._app, self._state
        reason = state.why_not_scan()
        if reason:
            raise PipelineError(reason)

        # why_not_scan checked it parses and stays on the strip
        led_ids = ranges.parse(state.scan_range)

        self.capture = Capture(
            view_id=scans.next_view_id(state),
            name=scans.named_at(),
            led_ids=led_ids,
            taken_at=state.camera.taken_at(),
        )

        state.scanning = True
        app.pipeline.start_scan(
            led_ids,
            self.capture.view_id,
            check_movement=state.check_movement,
            movement_tolerance=state.movement_tolerance,
        )

    def detected(self, led_id: int, point) -> None:
        if self.capture is not None:
            self.capture.detected(led_id, point)
            # the capture is not the state, so nothing else says so
            self._state.ask_for_redraw()

    def stop(self) -> None:
        """Stop the scan once the LED in hand is done; before the first, at once."""
        if not self._state.scanning:
            return
        self._state.scan_stopping = True
        self._app.pipeline.abort_scan()

    def finished(self, event: ScanFinished) -> None:
        if self.is_capture(event.view_id) and self.capture.undecided:
            return  # already ended and asked about: the question stands
        stopped = self._state.scan_stopping
        self._state.scanning = False
        self._state.scan_stopping = False
        if event.needs_asking():
            self.ask_about(event)
        elif event.kept:
            self.keep(event.view_id)
        else:
            # named before it is forgotten
            name = self.name(event.view_id)
            lit_none = self.capture is not None and not self.capture.reached
            self.abandon()
            if stopped and lit_none:
                self._app.notify_all(f"{name} was stopped before any LED lit.")
            else:
                self._app.tell_all(
                    f"{name} found nothing, so was discarded. Check that the "
                    "LEDs are in view and that Configure picks them out."
                )

    def keep(self, view_id: int, stopped: bool = False) -> None:
        """Record the finished scan. Stopped part way, it records only what it reached."""
        if not self.is_capture(view_id):
            # already given up on
            return

        name, found = self.name(view_id), self.capture.found()
        asked = len(self.capture.led_ids)
        scan = self.capture.as_scan(stopped)
        self.let_go()

        self._state.scans = self._state.scans + [scan]
        # at once: a scan is the one thing in the file that cannot be redone
        self._app.projects.save()
        self._app.mapping.check_placed(view_id)
        self._app.mapping.request_reconstruction()

        if stopped:
            self._app.notify_all(f"Saved {name}, with {found} LEDs.")
        else:
            self._app.notify_all(
                f"Scan complete: {name} found {found} of {asked} LEDs."
            )

    def abandon(self) -> None:
        self.let_go()
        self.stop_asking()

    def let_go(self) -> None:
        """Drop the scan in flight; the strip goes back to grey."""
        self.capture = None

    def failed(self, event: ScanFailed) -> None:
        if not self.halt(event.message):
            self._app.tell_all(event.message)

    def halt(self, reason: str = "") -> bool:
        """Stop here, whatever stopped it: the one place a scan is stopped from outside.

        A scan that had found something is asked about, as a stopped one is:
        one LED that wouldn't go out at the end of an hour's sweep used to
        throw the whole hour away. True if it was asked about.
        """
        self._state.scanning = False
        self._state.scan_stopping = False
        capture = self.capture
        if capture is not None and not capture.undecided and capture.found() > 0:
            self.ask_after_failure(reason)
            return True
        self.abandon_running()
        return False

    def ask_after_failure(self, reason: str) -> None:
        """Hold a scan the hardware ended early, and ask whether to keep what it found."""
        name, found = self.name(self.capture.view_id), self.capture.found()
        why = f" ({reason.rstrip('.')})" if reason else ""
        question = (
            f"{name} ended early{why}, having found {found} LEDs. Save what it found?"
        )
        # stopped: only what it reached is recorded as swept
        self.capture.wait_for_answer(True, question)
        self._undecided_changed()
        for client in self._app.server.get_clients().values():
            self.ask(client)

    def abandon_running(self) -> None:
        """Give up on a scan still running. One waiting on an answer is left alone."""
        if self.capture is None or not self.capture.undecided:
            had_detections = self.capture is not None and self.capture.found() > 0
            self.abandon()
            if had_detections:
                # the live map may have been built with them
                self._app.mapping.request_reconstruction()

    def update(self, view_id: int, **changes) -> None:
        self._state.scans = scans.with_change(self._state.scans, view_id, **changes)
        self._app.mapping.request_reconstruction()

    def delete(self, view_id: int) -> None:
        """Take a scan out of the project. Not reversible: the file is the only copy."""
        scan = scans.by_view_id(self._state, view_id)
        if scan is not None:
            self._app.notify_all(f"Removed {scans.name_of(scan)}")

        self._state.scans = scans.without(self._state.scans, view_id)
        self._app.mapping.request_reconstruction()

    def ask_about(self, event: ScanFinished) -> None:
        """Hold a stopped or moved scan, still drawn, and ask whether to keep it."""
        if not self.is_capture(event.view_id):
            return  # already given up on, like keep

        name = self.name(event.view_id)
        found = self.capture.found()
        if event.moved:
            # the setting can't change mid-scan, so it is still the one used
            allowed = movement.percent(self._state.movement_tolerance)
            moved = movement.percent(event.moved_by)
            if moved == allowed:  # only just over: say by how much
                moved = movement.percent(event.moved_by, places=2)
            question = (
                f"The camera moved {moved} during "
                f"{name}, more than the {allowed} allowed. It found {found} "
                "LEDs, but they may not line up with the rest. Save it anyway?"
            )
        else:
            question = (
                f"{name} was stopped part way, having found {found} LEDs. Save it?"
            )

        self.capture.wait_for_answer(event.stopped, question)
        self._undecided_changed()
        for client in self._app.server.get_clients().values():
            self.ask(client)

    def ask(self, client) -> None:
        """Put the question to one browser, once."""
        if self.capture is None or not self.capture.undecided:
            return
        view_id, question = self.capture.view_id, self.capture.question
        self._asking.show(
            client,
            lambda client: dialogs.ask_to_keep_a_scan(
                client, self._app.commands, self._app, view_id, question
            ),
        )

    def browser_left(self, client) -> None:
        self._asking.gone(client)

    def decide(self, view_id: int, save: bool) -> None:
        """The first answer is the one that counts."""
        if not (self.is_capture(view_id) and self.capture.undecided):
            return  # another browser got there first

        stopped = self.capture.stopped
        if save:
            self.stop_asking()
            self.keep(view_id, stopped=stopped)
        else:
            name = self.name(view_id)
            self.abandon()
            self._app.notify_all(f"Discarded {name}")
            # the live map was built with it
            self._app.mapping.request_reconstruction()

    def stop_asking(self) -> None:
        self._asking.close_all()
