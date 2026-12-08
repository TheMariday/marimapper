"""Slow work runs off the loop, and its result is applied by the loop."""

import threading
import time

import pytest

from marimapper.ui.jobs import Busy, Jobs


def collect_until(jobs, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        finished = jobs.collect()
        if finished:
            return finished
        time.sleep(0.01)
    return []


def test_a_result_comes_back_to_whoever_asked():
    jobs = Jobs()
    landed = []

    jobs.start("counting", lambda: 41 + 1, lambda result, error: landed.append(result))

    for then, result, error in collect_until(jobs):
        then(result, error)

    assert landed == [42]


def test_start_returns_before_the_work_does():
    jobs = Jobs()
    release = threading.Event()

    started = time.time()
    jobs.start("waiting", release.wait, lambda result, error: None)
    returned = time.time() - started

    release.set()
    collect_until(jobs)

    assert returned < 0.5, "start() blocked until the work finished"


def test_the_loop_keeps_going_while_work_runs():
    jobs = Jobs()
    release = threading.Event()
    jobs.start("waiting", release.wait, lambda result, error: None)

    # what the app's tick does: collect, find nothing, carry on
    ticks = 0
    while not jobs.collect() and ticks < 20:
        ticks += 1
        time.sleep(0.01)

    assert ticks > 0, "the loop could not run while the job was going"
    assert jobs.busy()

    release.set()
    collect_until(jobs)
    assert not jobs.busy()


def test_a_failure_comes_back_rather_than_vanishing():
    jobs = Jobs()

    def explode():
        raise ValueError("no camera")

    jobs.start("exploding", explode, lambda result, error: None)

    [(then, result, error)] = collect_until(jobs)

    assert result is None
    assert isinstance(error, ValueError)
    assert str(error) == "no camera"


def test_only_one_job_runs_at_a_time():
    jobs = Jobs()
    release = threading.Event()
    jobs.start("first", release.wait, lambda result, error: None)

    with pytest.raises(Busy):
        jobs.start("second", lambda: None, lambda result, error: None)

    release.set()
    collect_until(jobs)


def test_the_next_job_can_start_once_the_last_is_collected():
    jobs = Jobs()
    jobs.start("first", lambda: 1, lambda result, error: None)
    collect_until(jobs)

    jobs.start("second", lambda: 2, lambda result, error: None)

    assert [result for _, result, _ in collect_until(jobs)] == [2]


def test_it_says_what_is_running():
    jobs = Jobs()
    release = threading.Event()

    assert jobs.running is None

    jobs.start("Adding camera 3", release.wait, lambda result, error: None)
    assert jobs.running == "Adding camera 3"

    release.set()
    collect_until(jobs)
    assert jobs.running is None


def test_nothing_finished_means_nothing_collected():
    assert Jobs().collect() == []
