"""The reconstruction pool, for real: colmap in a worker process."""

import multiprocessing.connection
import pickle
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, wait

import pytest

from utils import SCANS, get_all_2d_led_maps, get_test_dir
from marimapper.led import LED2D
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


def test_a_big_scan_does_not_go_down_the_pipe(pool, monkeypatch, tmp_path):
    """On Windows, killing the worker as a write too big for the pipe's buffer
    starts could leave it blocked, and Python waiting for it on exit."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    sent = []
    submit = ProcessPoolExecutor.submit

    def recorded(self, fn, /, *args, **kwargs):
        sent.append(len(pickle.dumps((fn, args, kwargs))))
        return submit(self, fn, *args, **kwargs)

    monkeypatch.setattr(ProcessPoolExecutor, "submit", recorded)
    leds = [LED2D(i, i % 8, 0.5, 0.5) for i in range(20000)]

    assert pool.submit(len, leds).result(ANSWER_SECONDS) == len(leds)
    assert len(sent) == 1
    assert sent[0] < multiprocessing.connection.BUFSIZE / 2


@pytest.mark.parametrize("ending", ["answered", "raised", "killed"])
def test_a_request_leaves_no_file_behind(monkeypatch, tmp_path, ending):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    executor = solver()
    try:
        if ending == "answered":
            future = executor.submit(len, [1, 2, 3])
        elif ending == "raised":
            future = executor.submit(len, 3)
        else:
            future = executor.submit(time.sleep, ANSWER_SECONDS)
            stop_now(executor)
        wait([future], ANSWER_SECONDS)
        assert future.done()

        # the file goes in a callback, which can run just after the wait ends
        deadline = time.monotonic() + 5
        while list(tmp_path.iterdir()) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert list(tmp_path.iterdir()) == []
    finally:
        if ending != "killed":
            stop_now(executor)


def test_the_solver_is_spawned_not_forked_on_every_os():
    """Forked on Linux, it copied the camera and backend threads' locks, and
    Python's after-fork tidy-up hit CameraWatcher's _stop."""
    from marimapper.workers.sfm_process import solver, stop_now

    pool = solver()
    try:
        assert pool._mp_context.get_start_method() == "spawn"
    finally:
        stop_now(pool)
