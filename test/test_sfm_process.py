"""The reconstruction pool, for real: colmap in a worker process."""

import multiprocessing.connection
import os
import pickle
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ProcessPoolExecutor, wait

import pytest

from utils import SCANS, get_all_2d_led_maps, get_test_dir
from marimapper.events import Reconstructed
from marimapper.led import LED2D
from marimapper.ui.reconstructor import Reconstructor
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
import sys
import time

from marimapper.led import LED2D
from marimapper.ui.reconstructor import Reconstructor
from marimapper.workers.sfm_process import ReconstructRequest

if __name__ == "__main__":
    reconstructor = Reconstructor()
    # a big set, still being solved when the app quits
    leds = [LED2D(i, i % 8, 0.5, 0.5) for i in range(20000)]
    reconstructor.reconstruct(ReconstructRequest(leds), "SIMPLE_PINHOLE")
    time.sleep(float(sys.argv[1]))
    reconstructor.close()
    print("stopped", flush=True)
"""


@pytest.mark.parametrize("after", [0, 0.05, 1.5])
def test_quitting_mid_reconstruction_does_not_hang(tmp_path, after):
    """Issue #49: marimapper hung on exit, waiting on the solver. Bench step K1.
    As the scan is written out, as the worker starts, and once it has it."""
    script = tmp_path / "quit.py"
    script.write_text(QUIT_SCRIPT)

    try:
        finished = subprocess.run(
            [sys.executable, str(script), str(after)],
            capture_output=True,
            text=True,
            timeout=30,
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
    if ending == "answered":
        future = executor.submit(len, [1, 2, 3])
    elif ending == "raised":
        future = executor.submit(len, 3)
    else:
        future = executor.submit(time.sleep, ANSWER_SECONDS)
        stop_now(executor)
    done, _ = wait([future], ANSWER_SECONDS)
    if ending != "killed":
        stop_now(executor)

    assert done, "it was never answered"
    assert list(tmp_path.iterdir()) == []


def test_a_worker_that_starts_just_as_the_pool_stops_is_stopped(pool, monkeypatch):
    """It was missed, and its work waited for: up to a whole solve on quitting."""
    workers = []
    shutdown = pool.shutdown

    def started_meanwhile(**kwargs):
        working = ProcessPoolExecutor.submit(pool, time.sleep, ANSWER_SECONDS)
        while not working.running():
            time.sleep(0.01)
        workers.extend(pool._processes.values())
        shutdown(**kwargs)

    monkeypatch.setattr(pool, "shutdown", started_meanwhile)
    stop_now(pool)
    monkeypatch.undo()

    (worker,) = workers
    worker.join(ANSWER_SECONDS / 4)
    stopped = not worker.is_alive()
    worker.terminate()  # or it would be waited for here too
    assert stopped


def test_the_file_is_gone_before_the_work_starts(pool, monkeypatch, tmp_path):
    """So that a crash part way through a solve leaves nothing behind."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    assert pool.submit(os.listdir, tmp_path).result(ANSWER_SECONDS) == []


def test_a_scan_that_cannot_be_written_fails_its_future(pool, monkeypatch, tmp_path):
    """A full disk is a reconstruction that failed, not an error in the UI loop."""
    with monkeypatch.context() as broken:
        broken.setattr(tempfile, "tempdir", str(tmp_path / "missing"))
        future = pool.submit(len, [1, 2, 3])
        with pytest.raises(FileNotFoundError):
            future.result(ANSWER_SECONDS)

    assert pool.submit(len, [1, 2, 3]).result(ANSWER_SECONDS) == 3


def test_submitting_does_not_wait_for_the_scan_to_be_written(pool, monkeypatch):
    written = threading.Event()
    dump = pickle.dump

    def slow_dump(*args):
        assert written.wait(ANSWER_SECONDS)
        dump(*args)

    monkeypatch.setattr(pickle, "dump", slow_dump)
    future = pool.submit(len, [1, 2, 3])
    assert not future.done()

    written.set()
    assert future.result(ANSWER_SECONDS) == 3


def test_stopping_while_a_scan_is_written_starts_no_worker(monkeypatch, tmp_path):
    """The worker it would have started would be waited for on exit."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    written = threading.Event()
    dump = pickle.dump

    def slow_dump(*args):
        assert written.wait(ANSWER_SECONDS)
        dump(*args)

    monkeypatch.setattr(pickle, "dump", slow_dump)
    executor = solver()
    processes = executor._processes
    future = executor.submit(time.sleep, ANSWER_SECONDS)
    stop_now(executor)
    written.set()

    with pytest.raises(RuntimeError, match="shutdown"):
        future.result(ANSWER_SECONDS)
    assert not processes
    assert list(tmp_path.iterdir()) == []


def test_a_worker_that_dies_idle_is_replaced():
    """Nothing was in flight to say it had gone, and every later request failed."""
    reconstructor = Reconstructor()

    def ask():
        reconstructor.reconstruct(ReconstructRequest([]), "SIMPLE_PINHOLE")
        wait([reconstructor._in_flight], ANSWER_SECONDS)
        (event,) = reconstructor.poll()
        return event

    try:
        assert isinstance(ask(), Reconstructed)
        dead = reconstructor._pool
        for worker in list(dead._processes.values()):
            worker.terminate()
        deadline = time.monotonic() + ANSWER_SECONDS
        while not dead._broken and time.monotonic() < deadline:
            time.sleep(0.01)

        assert isinstance(ask(), Reconstructed)
        assert reconstructor._pool is not dead
    finally:
        reconstructor.close()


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
