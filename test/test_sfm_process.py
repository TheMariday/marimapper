import time

import pytest

from utils import SCANS, get_all_2d_led_maps, get_test_dir
from marimapper.processes.queues import Queue3D, ReconstructRequest
from marimapper.processes.sfm_process import SFM


def wait_for(queue, seconds=60):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if not queue.empty():
            return queue.get()
        time.sleep(0.05)
    return None


def test_sfm_process_answers_a_request():
    leds_2d = get_all_2d_led_maps(get_test_dir(SCANS))

    output = Queue3D()
    sfm = SFM()
    sfm.add_output_queue(output)
    sfm.start()

    try:
        sfm.reconstruct(ReconstructRequest(leds_2d))
        leds_3d = wait_for(output)

        assert leds_3d is not None, "sfm never answered"
        assert len(leds_3d) > 20
    finally:
        sfm.stop()
        sfm.join(timeout=10)


def test_sfm_process_carries_no_state_between_requests():
    leds_2d = get_all_2d_led_maps(get_test_dir(SCANS))
    dropped = min(led.view_id for led in leds_2d)

    output = Queue3D()
    sfm = SFM()
    sfm.add_output_queue(output)
    sfm.start()

    try:
        sfm.reconstruct(ReconstructRequest(leds_2d))
        assert wait_for(output) is not None

        # the same process, a smaller set: the first request must not linger
        sfm.reconstruct(
            ReconstructRequest([led for led in leds_2d if led.view_id != dropped])
        )
        second = wait_for(output)

        assert second is not None
        assert dropped not in {view.view_id for led in second for view in led.views}
    finally:
        sfm.stop()
        sfm.join(timeout=10)


def test_sfm_process_stops_cleanly():
    sfm = SFM()
    sfm.start()

    sfm.stop()
    sfm.join(timeout=10)

    assert sfm.exitcode == 0


def test_a_reconstruction_that_raises_is_answered_and_survived():
    """One bad set gets a failure back, and the process goes on to the next."""
    from marimapper.processes.queues import ReconstructFailure

    leds_2d = get_all_2d_led_maps(get_test_dir(SCANS))
    output = Queue3D()
    sfm = SFM()
    sfm.add_output_queue(output)
    sfm.start()

    try:
        sfm.reconstruct(ReconstructRequest(["not an LED"]))
        failed = wait_for(output)
        assert isinstance(failed, ReconstructFailure), failed
        assert "AttributeError" in failed.message

        sfm.reconstruct(ReconstructRequest(leds_2d))
        assert wait_for(output), "it did not survive the bad one"
    finally:
        sfm.stop()
        sfm.join(timeout=10)


# ------------------------------------------------- quitting with work in hand

QUIT_SCRIPT = """
import sys
from marimapper.led import LED2D, Point2D
from marimapper.processes.queues import ReconstructRequest
from marimapper.processes.sfm_process import SFM

if __name__ == "__main__":
    sfm = SFM()
    sfm.start()
    sfm.stop()
    # far more than a pipe holds, put after the process was told to stop, so
    # nobody ever reads it: what a quit just after a live rebuild leaves
    leds = [LED2D(i, i % 8, Point2D(0.5, 0.5)) for i in range(20000)]
    sfm.reconstruct(ReconstructRequest(leds))
    sfm.join(timeout=10)
    print("stopped", sfm.exitcode, flush=True)
"""


def test_quitting_with_a_request_unread_does_not_hang(tmp_path):
    """Issue #49: marimapper hung on exit, waiting to hand the solver work it
    would never read. Bench step K1."""
    import subprocess
    import sys

    script = tmp_path / "quit.py"
    script.write_text(QUIT_SCRIPT)

    try:
        finished = subprocess.run(
            [sys.executable, str(script)], capture_output=True, text=True, timeout=15
        )
    except subprocess.TimeoutExpired as hung:
        pytest.fail(f"still running after 15s, having printed {hung.stdout!r}")

    assert finished.returncode == 0, finished.stderr
    assert "stopped" in finished.stdout


def test_stopping_with_an_answer_unread_lets_the_process_end():
    """The other way round: an answer nobody reads, at shutdown, must not
    hold the solver open until it is killed."""
    from pathlib import Path

    highbeam = Path(__file__).parent.parent / "docs" / "highbeam_example"
    leds_2d = get_all_2d_led_maps(highbeam)

    answers = Queue3D()  # never read
    sfm = SFM()
    sfm.add_output_queue(answers)
    sfm.start()
    sfm.reconstruct(ReconstructRequest(leds_2d))

    deadline = time.time() + 60
    while answers.empty() and time.time() < deadline:
        time.sleep(0.05)
    assert not answers.empty(), "it never answered"
    sfm.stop()
    sfm.join(timeout=5)

    assert sfm.exitcode == 0, "still trying to hand over an answer nobody wanted"
