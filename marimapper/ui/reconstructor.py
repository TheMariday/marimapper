"""Reconstruction for the UI: one request in flight, the newest one waiting.

colmap cannot stop part way, so a newer request replaces the waiting one,
and an answer nobody wants any more -- a project closed, the lens model
changed -- is dropped when it lands.

colmap's solve is kept from each answer, and sent back with the next request
of the same detections through the same camera: the worker only fills gaps
in it again, so changing how gaps are filled takes no new solve.
"""

import logging
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from typing import Optional

from marimapper.database_populator import DEFAULT_CAMERA_MODEL
from marimapper.workers.sfm_process import solve, solver as solver_pool, stop_now
from marimapper.events import Reconstructed, ReconstructFailed

logger = logging.getLogger(__name__)


class Reconstructor:
    def __init__(self, camera_fov: int = 60, solver=solver_pool):
        """solver makes the pool the work runs in: a process pool, or a stand-in."""
        self._camera_fov = camera_fov
        self._make_pool = solver
        self._pool = None
        self._in_flight: Optional[Future] = None
        self._in_flight_model = DEFAULT_CAMERA_MODEL
        self._in_flight_leds_2d = None
        # (detections, camera model, colmap's map of them): the last solve
        self._solve = None
        # (request, camera model): the newest asked for since
        self._pending = None
        # the one in flight is no longer wanted: its answer is dropped
        self._discard = False

    def reconstructing(self) -> bool:
        """Whether a map that is still wanted is on its way."""
        in_flight = self._in_flight is not None and not self._discard
        return in_flight or self._pending is not None

    def forget(self) -> None:
        """Nothing being reconstructed is wanted any more."""
        self._pending = None
        if self._in_flight is not None:
            self._discard = True

    def reconstruct(self, request, camera_model: Optional[str] = None) -> None:
        """Ask for a 3D map; poll() says when it lands."""
        model = camera_model or self._in_flight_model
        if self._in_flight is None:
            self._send(request, model)
            return
        if model != self._in_flight_model:
            self._discard = True  # a map through the old lens is not this one
        self._pending = (request, model)

    def _send(self, request, model: str) -> None:
        if self._pool is None:
            self._pool = self._make_pool()
        self._discard = False
        self._in_flight_model = model
        self._in_flight_leds_2d = request.leds_2d
        call = (solve, request, model, self._camera_fov, self.solved(request, model))
        try:
            self._in_flight = self._pool.submit(*call)
        except BrokenProcessPool:
            # its worker died with nothing to do, so no answer ever said so
            self._pool = self._make_pool()
            self._in_flight = self._pool.submit(*call)

    def solved(self, request, model: str):
        """colmap's map of this request's detections through this camera, kept
        from an earlier answer, or None to solve them."""
        if self._solve is None:
            return None
        leds_2d, solved_model, led_map = self._solve
        same = solved_model == model and leds_2d == request.leds_2d
        return led_map if same else None

    def poll(self) -> list:
        future = self._in_flight
        if future is None or not future.done():
            return []

        self._in_flight = None
        discard, self._discard = self._discard, False
        event = self._answer(future)
        events = [] if discard else [event]

        if self._pending is not None:
            (request, model), self._pending = self._pending, None
            self._send(request, model)
        return events

    def _answer(self, future: Future):
        try:
            solution = future.result()
            self._solve = (
                self._in_flight_leds_2d,
                self._in_flight_model,
                solution.solved,
            )
            return Reconstructed(solution.leds_3d)
        except BrokenProcessPool:
            # a worker that died takes its pool with it: the next gets a new one
            self._pool = None
            return ReconstructFailed("the reconstruction process stopped")
        except Exception as failure:  # one bad set must not end anything
            logger.warning("reconstruction failed: %s", failure)
            return ReconstructFailed(f"{type(failure).__name__}: {failure}")

    def close(self) -> None:
        if self._pool is not None:
            stop_now(self._pool)
            self._pool = None
