"""What happens when something fails: a driver, a save, a handler, a solver.

Each of these used to take more down with it than the part that failed.
"""

import time

import numpy as np
import pytest

from marimapper.led import LedMap, fill_gaps, rescale
from marimapper.workers.backend_loop import BackendLoop
from marimapper.workers.camera_loop import EventQueue
from marimapper.ui.pipeline import Pipeline
from marimapper.events import PipelineError, PipelineStopped

# ---------------------------------------------------------------- the map


def along_x(*ids) -> LedMap:
    """These LEDs, each at x = its id."""
    return LedMap.of({led_id: (float(led_id), 0.0, 0.0) for led_id in ids})


def test_a_map_with_no_neighbours_keeps_its_scale_rather_than_going_nan():
    led_map = LedMap.of({0: (0, 0, 0), 2: (1, 0, 0), 4: (2, 0, 0)})

    rescaled = rescale(led_map)

    assert rescaled is led_map
    assert np.isfinite(rescaled.positions).all()


def test_neighbours_at_the_same_spot_are_not_a_spacing():
    """A spacing of nothing would scale the map to infinity."""
    led_map = LedMap.of({0: (1, 0, 0), 1: (1, 0, 0)})

    assert led_map.spacing() is None
    assert rescale(led_map) is led_map


def test_the_next_led_up_the_strip_is_the_next_row():
    led_map = along_x(7, 0, 3, 1, 12)

    assert list(led_map.ids) == [0, 1, 3, 7, 12]
    assert list(led_map.neighbours()) == [0], "only 0 and 1 are next to each other"


def test_gap_filling_a_long_strip_is_quick():
    """Quadratic, ten thousand LEDs took seconds a rebuild."""
    led_map = along_x(*(i for i in range(10_001) if i % 7 != 3))

    start = time.time()
    filled = fill_gaps(rescale(led_map))

    assert time.time() - start < 2.0
    assert len(filled) == 10_001, "every gap between neighbours filled"


# ---------------------------------------------------------- the backend thread


class Flaky:
    """A driver whose link drops every packet."""

    def __init__(self):
        self.tries = 0

    def get_led_count(self):
        return 10

    def set_led(self, led_id, on):
        self.tries += 1
        raise ConnectionError("dropped")


def dropped(driver: Flaky, count: int) -> bool:
    """Wait until the blink has tried the driver count times."""
    deadline = time.time() + 5
    while driver.tries < count and time.time() < deadline:
        time.sleep(0.01)
    return driver.tries >= count


def test_a_driver_failing_while_an_led_blinks_does_not_end_the_thread():
    driver = Flaky()
    loop = BackendLoop(driver)
    loop.start()
    try:
        loop.set_test_led(3, True)

        assert dropped(driver, 3), "the blink stopped after a dropped packet"
        assert loop.is_alive(), "one dropped packet took the backend down"
    finally:
        loop.stop()
        loop.join(timeout=5)


def test_a_driver_failing_on_the_way_out_still_lets_the_thread_end():
    driver = Flaky()
    loop = BackendLoop(driver)
    loop.start()
    loop.set_test_led(3, True)
    assert dropped(driver, 2)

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
    pipeline._updates.put(PipelineStopped("The LED backend stopped answering."))

    events = pipeline.poll()

    assert [type(event) for event in events] == [PipelineStopped]


def test_draining_a_queue_never_waits():
    queue = EventQueue()
    queue.put(1)
    queue.put(2)

    assert queue.drain() == [1, 2]
    assert queue.drain() == []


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
    monkeypatch.setattr(app, "say", lambda message, error=False: told.append(message))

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
    from marimapper.ui import projects as imports

    (tmp_path / "a.csv").write_bytes(b"\xff\xfe\x00garbage")
    (tmp_path / "b.csv").write_text("index,u,v\n0,0.1,0.2\n")

    assert len(imports.scans_from(tmp_path)) == 1


def test_a_spot_with_no_area_is_not_an_led_at_the_corner():
    from marimapper.detector import find_led_in_image

    image = np.zeros((100, 100), dtype=np.uint8)
    image[50, 20:40] = 255  # a line one pixel high

    point = find_led_in_image(image, threshold=128)

    assert point is None or point.u() > 0.1
