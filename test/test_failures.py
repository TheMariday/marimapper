"""What happens when something fails: a driver, a save, a handler, a solver.

Each of these used to take more down with it than the part that failed.
"""

import time

import numpy as np
import pytest

from marimapper.led import LED3D, fill_gaps, get_next, neighbour_pairs, rescale
from marimapper.processes.backend_loop import BackendLoop
from marimapper.processes.queues import (
    DetectionControlEnum,
    Queue2D,
    Queue3D,
    ReconstructRequest,
)
from marimapper.ui.pipeline import Pipeline
from marimapper.ui.pipeline_events import PipelineError, PipelineStopped, Reconstructed

# ---------------------------------------------------------------- the map


def placed(led_id, x, y=0.0, z=0.0) -> LED3D:
    led = LED3D(led_id)
    led.point.position = np.array([x, y, z], dtype=float)
    return led


def test_a_map_with_no_neighbours_keeps_its_scale_rather_than_going_nan():
    leds = [placed(0, 0.0), placed(2, 1.0), placed(4, 2.0)]

    assert rescale(leds) == 1.0
    assert all(np.isfinite(led.point.position).all() for led in leds)


def test_neighbours_at_the_same_spot_are_not_a_spacing():
    """A spacing of nothing would scale the map to infinity."""
    leds = [placed(0, 1.0), placed(1, 1.0)]

    assert rescale(leds) == 1.0


def test_neighbour_pairs_pair_as_get_next_does():
    leds = [placed(i, float(i)) for i in (7, 0, 3, 3, 1, 12)]

    paired = {(id(a), id(b)) for a, b in neighbour_pairs(leds)}
    expected = {
        (id(led), id(get_next(led, leds)))
        for led in leds
        if get_next(led, leds) is not None
    }

    assert paired == expected


def test_neighbour_pairs_skip_duplicates_to_the_next_id_up():
    a, b, c = placed(1, 0.0), placed(1, 0.0), placed(2, 1.0)

    assert [(x.led_id, y.led_id) for x, y in neighbour_pairs([a, b, c])] == [
        (1, 2),
        (1, 2),
    ]


def test_gap_filling_a_long_strip_is_quick():
    """Quadratic, ten thousand LEDs took seconds a rebuild."""
    leds = [placed(i, float(i)) for i in range(10_001) if i % 7 != 3]

    start = time.time()
    rescale(leds)
    fill_gaps(leds)

    assert time.time() - start < 2.0
    assert len(leds) == 10_001, "every gap between neighbours filled"


# ---------------------------------------------------------- the backend thread


class Flaky:
    """A driver whose link drops every packet."""

    def get_led_count(self):
        return 10

    def set_led(self, led_id, on):
        raise ConnectionError("dropped")


def test_a_driver_failing_while_an_led_blinks_does_not_end_the_thread():
    loop = BackendLoop(Flaky())
    loop.start()
    try:
        loop.set_test_led(3, True)
        time.sleep(0.6)  # a blink or two

        assert loop.is_alive(), "one dropped packet took the backend down"
    finally:
        loop.stop()
        loop.join(timeout=5)


def test_a_driver_failing_on_the_way_out_still_lets_the_thread_end():
    loop = BackendLoop(Flaky())
    loop.start()
    loop.set_test_led(3, True)
    time.sleep(0.5)

    loop.stop()
    loop.join(timeout=5)

    assert not loop.is_alive()


# ----------------------------------------------------------------- the pipeline


class Camera:
    def is_alive(self):
        return True

    def stop(self):
        raise AssertionError("the camera was put down with the backend")


class DeadBackend:
    stopped = False

    def is_alive(self):
        return False

    def stop(self):
        self.stopped = True


def test_a_backend_dying_leaves_the_camera_open():
    pipeline = Pipeline()
    pipeline._camera, pipeline._device = Camera(), 0
    pipeline._backend = DeadBackend()

    events = pipeline.poll()

    assert events == [PipelineStopped("The LED backend stopped unexpectedly")]
    assert pipeline.live_device() == 0


def test_a_backend_dying_mid_scan_is_reported_once():
    """Found dead, and the scan finding it gone: the same news, said once."""
    pipeline = Pipeline()
    pipeline._backend = DeadBackend()
    pipeline._updates.put(DetectionControlEnum.UNANSWERED, "it has stopped")

    events = pipeline.poll()

    assert [type(event) for event in events] == [PipelineStopped]


def test_draining_a_queue_never_waits():
    queue = Queue2D()
    queue.put(DetectionControlEnum.SKIP, 1)
    queue.put(DetectionControlEnum.SKIP, 2)

    assert [data for _, data in queue.drain()] == [1, 2]
    assert queue.drain() == []


# ------------------------------------------------------------ the solver


class Solver:
    """Records what it was built for; answers only when a test says so."""

    built: list = []

    def __init__(self, camera_model=None, **_kwargs):
        self.model = camera_model
        self.outputs = []
        self.joined = False
        Solver.built.append(self)

    def add_output_queue(self, queue):
        self.outputs.append(queue)

    def start(self):
        pass

    def is_alive(self):
        return True

    def stop(self):
        pass

    def join(self, timeout=None):
        self.joined = True

    def reconstruct(self, _request):
        pass


def test_changing_the_lens_model_neither_waits_nor_takes_the_old_answer():
    Solver.built = []
    pipeline = Pipeline(solver=Solver)

    pipeline.reconstruct(ReconstructRequest([]), camera_model="SIMPLE_PINHOLE")
    pipeline.reconstruct(ReconstructRequest([]), camera_model="OPENCV")
    old, new = Solver.built

    assert not old.joined, "the loop waited on colmap to finish"

    old.outputs[0].put([LED3D(0)])  # the old model's map, arriving late
    time.sleep(0.2)
    assert pipeline.poll() == []

    new.outputs[0].put([LED3D(1)])
    deadline, events = time.time() + 5, []
    while not events and time.time() < deadline:
        events = pipeline.poll()
        time.sleep(0.01)
    assert [type(event) for event in events] == [Reconstructed]
    assert events[0].leds_3d[0].led_id == 1


def test_queue3d_is_its_own_each_time():
    assert Queue3D()._queue is not Queue3D()._queue


# --------------------------------------------------------------- the loop


def test_a_handler_raising_does_not_end_the_loop(app, monkeypatch):
    def broken(_event):
        raise ValueError("a bug in a handler")

    monkeypatch.setitem(app._handlers, PipelineStopped, broken)
    monkeypatch.setattr(app.pipeline, "poll", lambda: [PipelineStopped("x")])

    app.tick()  # raised out of the loop, and ended the process, before


def test_a_part_of_the_tick_raising_leaves_the_rest_to_run(app, monkeypatch):
    def broken():
        raise RuntimeError("the scene fell over")

    monkeypatch.setattr(app.scene_feed, "draw", broken)
    saved = []
    monkeypatch.setattr(app.projects, "tick", lambda: saved.append(True))

    app.tick()

    assert saved == [True]


# ---------------------------------------------------------------- saving


@pytest.fixture
def unsavable(app, monkeypatch):
    from marimapper.ui import project

    app.state.name = "kept"
    told = []
    monkeypatch.setattr(
        app, "notify_all", lambda message, error=False: told.append(message)
    )

    def refuse(*_args, **_kwargs):
        raise OSError("the disk is full")

    monkeypatch.setattr(project, "save", refuse)
    return told


def test_a_failed_save_is_said_once_and_tried_again(app, unsavable):
    assert app.projects.save() is False
    assert app.projects.save() is False

    assert len(unsavable) == 1
    assert "disk is full" in unsavable[0]
    assert app.projects._save_due_at is not None, "never tried again"


def test_a_project_that_cannot_be_saved_is_not_left(app, unsavable):
    with pytest.raises(PipelineError, match="stays open"):
        app.projects.new("another")

    assert app.state.name == "kept"


def test_saving_again_after_a_failure_says_so(app, unsavable, monkeypatch):
    from marimapper.ui import project

    app.projects.save()
    monkeypatch.setattr(project, "save", lambda *args, **kwargs: None)

    assert app.projects.save() is True
    assert unsavable[-1] == "Saved kept again."


# ------------------------------------------------------- files and frames


def test_an_empty_csv_is_not_a_map(tmp_path):
    from marimapper.file_tools import load_detections

    empty = tmp_path / "led_map_2d_0.csv"
    empty.write_text("")

    assert load_detections(empty, 0) is None


def test_a_csv_saved_by_a_spreadsheet_still_reads(tmp_path):
    """Excel puts a byte-order mark before "index"."""
    from marimapper.file_tools import load_detections

    saved = tmp_path / "led_map_2d_0.csv"
    saved.write_text("index,u,v\n3,0.25,0.5\n", encoding="utf-8-sig")

    (led,) = load_detections(saved, 0)
    assert led.led_id == 3


def test_a_csv_that_is_not_text_is_skipped_on_import(tmp_path):
    from marimapper.ui import imports

    (tmp_path / "a.csv").write_bytes(b"\xff\xfe\x00garbage")
    (tmp_path / "b.csv").write_text("index,u,v\n0,0.1,0.2\n")

    assert len(imports.scans_from(tmp_path)) == 1


def test_a_spot_with_no_area_is_not_an_led_at_the_corner():
    from marimapper.detector import find_led_in_image

    image = np.zeros((100, 100), dtype=np.uint8)
    image[50, 20:40] = 255  # a line one pixel high

    point = find_led_in_image(image, threshold=128)

    assert point is None or point.u() > 0.1
