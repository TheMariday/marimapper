"""The reconstruction, run in a process of its own: colmap is CPU-bound, and
not worth taking the UI down with.

`reconstruct` is a pure function of its inputs. `solver()` is the one-worker
pool it runs in: a request is a submit, its answer a Future, and a worker
that dies is a `BrokenProcessPool` on that Future rather than a silence.

colmap's solve is most of the time a reconstruction takes, and changing how
gaps are filled doesn't change it: the worker keeps its last one, and solves
again only when what colmap is given changes. colmap is seeded, so the solve
kept is the one it would make again.
"""

import multiprocessing
import signal
from concurrent.futures import Executor, ProcessPoolExecutor
from dataclasses import dataclass
from multiprocessing import get_logger

from marimapper.database_populator import CAMERA_MODELS, DEFAULT_CAMERA_MODEL
from marimapper.led import (
    LED2D,
    STRAIGHT,
    LedMap,
    add_orientations,
    fill_gaps,
    recenter,
    rescale,
)
from marimapper.sfm import sfm

logger = get_logger()

# (what colmap was given, the rescaled map it made): this process's last solve.
# One worker, one request at a time, so nothing else touches it
_last_solve: tuple = (None, None)


@dataclass
class ReconstructRequest:
    leds_2d: list
    interpolation_max_fill: int = 5
    interpolation_max_error: float = 0.2
    gap_shape: str = STRAIGHT


def reconstruct(
    leds_2d: list[LED2D],
    camera_model: str = DEFAULT_CAMERA_MODEL,
    camera_fov: int = 60,
    interpolation_max_fill: int = 5,
    interpolation_max_error: float = 0.2,
    gap_shape: str = STRAIGHT,
) -> LedMap:
    """Turn a set of 2D detections into a 3D map: a pure function of its inputs."""
    led_map = solved(leds_2d, camera_model, camera_fov)
    led_map = fill_gaps(
        led_map,
        min_distance=1 - interpolation_max_error,
        max_distance=1 + interpolation_max_error,
        max_missing=interpolation_max_fill,
        shape=gap_shape,
    )
    return add_orientations(recenter(led_map))


def solved(leds_2d: list[LED2D], camera_model: str, camera_fov: int) -> LedMap:
    """colmap's map, rescaled: the last one again if these are the inputs it
    was made from. Nothing after this changes a map in place, so it is safe
    to hand out twice."""
    global _last_solve
    inputs = (tuple(leds_2d), camera_model, camera_fov)
    if _last_solve[0] == inputs:
        logger.debug("same scans and camera as last time: reusing that solve")
        return _last_solve[1]

    led_map = rescale(sfm(leds_2d, camera_model=camera_model, camera_fov=camera_fov))
    _last_solve = (inputs, led_map)
    return led_map


def forget_last_solve() -> None:
    global _last_solve
    _last_solve = (None, None)


def solve(
    request: ReconstructRequest, camera_model: str, camera_fov: int = 60
) -> LedMap:
    """What the worker runs for one request. Raising is answering: the
    exception comes back on the Future."""
    if camera_model not in CAMERA_MODELS:
        raise ValueError(f"Cannot find camera model {camera_model}")
    return reconstruct(
        request.leds_2d,
        camera_model=camera_model,
        camera_fov=camera_fov,
        interpolation_max_fill=request.interpolation_max_fill,
        interpolation_max_error=request.interpolation_max_error,
        gap_shape=request.gap_shape,
    )


def _ignore_ctrl_c() -> None:
    # Ctrl-C reaches every process on the console. The one that started the
    # worker stops it, so here it would only print a KeyboardInterrupt.
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def solver() -> Executor:
    """The pool reconstructions run in: one worker, so one at a time.

    Spawned, as on Windows and macOS: Linux would fork it, copying a process
    whose other threads (the camera, the backend, viser) may hold locks the
    copy can never release.
    """
    return ProcessPoolExecutor(
        max_workers=1,
        mp_context=multiprocessing.get_context("spawn"),
        initializer=_ignore_ctrl_c,
    )


def stop_now(executor: Executor) -> None:
    """Shut the pool down without waiting for colmap to finish what it has:
    quitting mid-reconstruction otherwise waits it out (issue #49)."""
    terminate = getattr(executor, "terminate_workers", None)  # Python 3.14
    if terminate is not None:
        terminate()
        return
    workers = list((getattr(executor, "_processes", None) or {}).values())
    executor.shutdown(wait=False, cancel_futures=True)
    for worker in workers:
        worker.terminate()
