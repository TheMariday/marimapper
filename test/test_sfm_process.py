"""The reconstruction pool, for real: colmap in a worker process."""

import subprocess
import sys

import pytest

from utils import SCANS, get_all_2d_led_maps, get_test_dir
from marimapper.workers.sfm_process import (
    ReconstructRequest,
    solve,
    solver,
    stop_now,
)

ANSWER_SECONDS = 60


@pytest.fixture
def pool():
    executor = solver()
    yield executor
    stop_now(executor)


def test_the_pool_answers_a_request(pool):
    leds_2d = get_all_2d_led_maps(get_test_dir(SCANS))

    leds_3d = pool.submit(solve, ReconstructRequest(leds_2d), "SIMPLE_PINHOLE").result(
        ANSWER_SECONDS
    )

    assert len(leds_3d) > 20


def test_the_pool_carries_no_state_between_requests(pool):
    leds_2d = get_all_2d_led_maps(get_test_dir(SCANS))
    dropped = min(led.view_id for led in leds_2d)

    pool.submit(solve, ReconstructRequest(leds_2d), "SIMPLE_PINHOLE").result(
        ANSWER_SECONDS
    )
    # the same worker, a smaller set: the first request must not linger
    fewer = ReconstructRequest([led for led in leds_2d if led.view_id != dropped])
    second = pool.submit(solve, fewer, "SIMPLE_PINHOLE").result(ANSWER_SECONDS)

    assert dropped not in second.cameras


def test_a_reconstruction_that_raises_is_answered_and_survived(pool):
    """One bad set gets its exception back, and the worker goes on to the next."""
    leds_2d = get_all_2d_led_maps(get_test_dir(SCANS))

    with pytest.raises(AttributeError):
        pool.submit(solve, ReconstructRequest(["not an LED"]), "SIMPLE_PINHOLE").result(
            ANSWER_SECONDS
        )

    assert pool.submit(solve, ReconstructRequest(leds_2d), "SIMPLE_PINHOLE").result(
        ANSWER_SECONDS
    ), "it did not survive the bad one"


def test_an_unknown_camera_model_is_refused(pool):
    with pytest.raises(ValueError, match="camera model"):
        pool.submit(solve, ReconstructRequest([]), "FISHEYE").result(ANSWER_SECONDS)


# ------------------------------------------------- quitting with work in hand

QUIT_SCRIPT = """
from marimapper.led import LED2D
from marimapper.ui.reconstructor import Reconstructor
from marimapper.workers.sfm_process import ReconstructRequest

if __name__ == "__main__":
    reconstructor = Reconstructor()
    # a big set, still being solved when the app quits
    leds = [LED2D(i, i % 8, 0.5, 0.5) for i in range(20000)]
    reconstructor.reconstruct(ReconstructRequest(leds), "SIMPLE_PINHOLE")
    reconstructor.close()
    print("stopped", flush=True)
"""


def test_quitting_mid_reconstruction_does_not_hang(tmp_path):
    """Issue #49: marimapper hung on exit, waiting on the solver. Bench step K1."""
    script = tmp_path / "quit.py"
    script.write_text(QUIT_SCRIPT)

    try:
        finished = subprocess.run(
            [sys.executable, str(script)], capture_output=True, text=True, timeout=30
        )
    except subprocess.TimeoutExpired as hung:
        pytest.fail(f"still running after 30s, having printed {hung.stdout!r}")

    assert finished.returncode == 0, finished.stderr
    assert "stopped" in finished.stdout


def test_the_solver_is_spawned_not_forked_on_every_os():
    """Forked on Linux, it copied the camera and backend threads' locks, and
    Python's after-fork tidy-up hit CameraWatcher's _stop."""
    from marimapper.workers.sfm_process import solver, stop_now

    pool = solver()
    try:
        assert pool._mp_context.get_start_method() == "spawn"
    finally:
        stop_now(pool)


# ------------------------------------------ the solve kept between requests


@pytest.fixture
def counted_sfm(monkeypatch):
    """colmap, faked: a strip with a two-LED gap, and how many times it ran."""
    import numpy as np

    from marimapper.led import LedMap, View
    from marimapper.workers import sfm_process

    sfm_process.forget_last_solve()
    calls = []

    def fake_sfm(leds_2d, camera_model, camera_fov):
        calls.append((len(leds_2d), camera_model, camera_fov))
        ids = (0, 1, 2, 5, 6, 7)
        return LedMap.of(
            {i: (float(i), 0.0, 0.0) for i in ids},
            [View(0, np.array([3.0, 0.0, 10.0]))],
            seen_from={i: (0,) for i in ids},
        )

    monkeypatch.setattr(sfm_process, "sfm", fake_sfm)
    yield calls
    sfm_process.forget_last_solve()


def some_leds_2d(view_id=0):
    from marimapper.led import LED2D

    return [LED2D(i, view_id, 0.1 * i, 0.5) for i in range(8)]


def test_changing_only_how_gaps_are_filled_does_not_solve_again(counted_sfm):
    from marimapper.workers.sfm_process import reconstruct

    reconstruct(some_leds_2d(), interpolation_max_fill=0)
    filled = reconstruct(some_leds_2d(), interpolation_max_fill=5, gap_shape="curved")
    reconstruct(some_leds_2d(), interpolation_max_error=0.5)

    assert len(counted_sfm) == 1
    assert sorted(filled.ids.tolist()) == list(range(8)), "the gap still filled"


@pytest.mark.parametrize(
    "changed",
    [
        dict(leds_2d=some_leds_2d(view_id=1)),
        dict(camera_model="OPENCV"),
        dict(camera_fov=90),
    ],
    ids=["scans", "camera model", "field of view"],
)
def test_changing_what_colmap_is_given_solves_again(counted_sfm, changed):
    from marimapper.workers.sfm_process import reconstruct

    reconstruct(some_leds_2d())
    reconstruct(**{"leds_2d": some_leds_2d(), **changed})

    assert len(counted_sfm) == 2


def test_a_kept_solve_gives_what_a_fresh_one_would(counted_sfm):
    """Nothing after the solve changes it in place: one fill can't leak into
    the next."""
    from marimapper.workers.sfm_process import forget_last_solve, reconstruct

    first = reconstruct(some_leds_2d(), interpolation_max_fill=0)
    reconstruct(some_leds_2d(), interpolation_max_fill=5, gap_shape="curved")
    again = reconstruct(some_leds_2d(), interpolation_max_fill=0)
    forget_last_solve()
    fresh = reconstruct(some_leds_2d(), interpolation_max_fill=0)

    for other in (again, fresh):
        assert other.ids.tolist() == first.ids.tolist()
        assert (other.positions == first.positions).all()
        assert (other.orientations == first.orientations).all()


def test_a_solve_that_fails_is_not_kept(counted_sfm, monkeypatch):
    from marimapper.workers import sfm_process

    def broken(*args, **kwargs):
        counted_sfm.append("broken")
        raise RuntimeError("colmap fell over")

    monkeypatch.setattr(sfm_process, "sfm", broken)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            sfm_process.reconstruct(some_leds_2d())

    assert counted_sfm == ["broken", "broken"]
