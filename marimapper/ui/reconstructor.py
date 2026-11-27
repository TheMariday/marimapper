"""Reconstruction for the UI: one request in flight, the newest one waiting.

The solver cannot stop part way, so a newer request replaces the waiting
one, and an answer nobody wants any more is dropped.
"""

from typing import Optional

from marimapper.processes.sfm_process import SFM
from marimapper.processes.queues import Queue3D, ReconstructFailure
from marimapper.ui.pipeline_events import Reconstructed, ReconstructFailed

STOP_TIMEOUT_SECONDS = 10


class Reconstructor:
    def __init__(self, camera_model: str, camera_fov: int = 60, solver=SFM):
        """solver is the process class doing the work: SFM, or a stand-in."""
        self._camera_model = camera_model
        self._camera_fov = camera_fov
        self._solver = solver
        self._sfm: Optional[SFM] = None
        self._leds_3d = Queue3D()
        # _reconstructing: one is in flight. _pending: the newest asked for since.
        self._reconstructing = False
        self._pending = None
        # the one in flight is no longer wanted: its answer is dropped
        self._discard_in_flight = False

    def reconstructing(self) -> bool:
        in_flight = self._reconstructing and not self._discard_in_flight
        return in_flight or self._pending is not None

    def forget(self) -> None:
        """Nothing being reconstructed is wanted any more; the one in flight is dropped."""
        self._pending = None
        if self._reconstructing:
            self._discard_in_flight = True

    def reconstruct(self, request, camera_model: Optional[str] = None) -> None:
        """Ask for a 3D map; poll() says when it lands. A new model respawns the solver."""
        if camera_model and camera_model != self._camera_model:
            self._camera_model = camera_model
            if self._sfm is not None:
                # told to stop, not waited on: colmap finishes the set it has
                # first, which held the loop up for as long. It answers into
                # a queue nobody reads any more, so the old model's map can't
                # land as the new one's.
                self._sfm.stop()
                self._sfm = None
                self._leds_3d.let_go_on_exit()
                self._leds_3d = Queue3D()
            self._reconstructing = False
            self._discard_in_flight = False
            self._pending = None

        if self._reconstructing:
            self._pending = request  # goes when the one in flight lands
            return

        self._send(request)

    def _send(self, request) -> None:
        if self._sfm is None or not self._sfm.is_alive():
            self._sfm = self._solver(
                camera_model=self._camera_model,
                camera_fov=self._camera_fov,
            )
            self._sfm.add_output_queue(self._leds_3d)
            self._sfm.start()

        self._reconstructing = True
        self._sfm.reconstruct(request)

    def _landed(self, result) -> list:
        """The one in flight has answered: say so, and send the next."""
        discard = self._discard_in_flight
        self._reconstructing = False
        self._discard_in_flight = False

        events = []
        if isinstance(result, ReconstructFailure):
            if not discard:
                events.append(ReconstructFailed(result.message))
        elif not discard:
            events.append(Reconstructed(result))

        if self._pending is not None:
            request, self._pending = self._pending, None
            self._send(request)

        return events

    def poll(self) -> list:
        events = []
        while not self._leds_3d.empty():
            events.extend(self._landed(self._leds_3d.get()))

        # a solver that died will never answer
        sfm_died = self._sfm is not None and not self._sfm.is_alive()
        if self._reconstructing and sfm_died and self._leds_3d.empty():
            events.extend(
                self._landed(ReconstructFailure("the reconstruction process stopped"))
            )
        return events

    def close(self) -> None:
        if self._sfm is not None:
            self._sfm.stop()
            self._sfm.join(timeout=STOP_TIMEOUT_SECONDS)
            self._sfm = None
