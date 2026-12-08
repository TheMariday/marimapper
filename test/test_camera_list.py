"""What is plugged in, asked of the system rather than found by opening."""

import time

from marimapper import camera_list
from marimapper.camera_list import CameraWatcher


def test_a_platform_the_library_cannot_ask_has_no_cameras(monkeypatch):
    def broken(_api):
        raise OSError("no such API")

    monkeypatch.setattr(camera_list, "enumerate_cameras", broken)

    assert camera_list.list_cameras() == ()


def test_cameras_are_listed_by_index_with_their_names(monkeypatch):
    class Found:
        def __init__(self, index, name):
            self.index, self.name = index, name

    monkeypatch.setattr(
        camera_list,
        "enumerate_cameras",
        lambda _api: [Found(2, "Quest"), Found(0, "C930e"), Found(0, "C930e")],
    )

    assert camera_list.list_cameras() == ((0, "C930e"), (2, "Quest"))


def test_the_watcher_has_a_list_before_it_starts():
    watcher = CameraWatcher(lister=lambda: [(0, "C930e")])

    assert watcher.cameras == ((0, "C930e"),)


def test_the_watcher_notices_a_camera_plugged_in():
    plugged_in = [(0, "C930e")]
    watcher = CameraWatcher(lister=lambda: list(plugged_in), seconds=0.01)
    watcher.start()
    try:
        plugged_in.append((1, "USB Camera"))
        deadline = time.time() + 2
        while watcher.cameras != ((0, "C930e"), (1, "USB Camera")):
            assert time.time() < deadline, "never noticed"
            time.sleep(0.01)
    finally:
        watcher.stop()


def test_a_paused_watcher_asks_nothing():
    asked = []
    watcher = CameraWatcher(lister=lambda: asked.append(1) or [], seconds=0.01)
    watcher.paused = True
    asked.clear()
    watcher.start()
    try:
        time.sleep(0.1)
        assert asked == []
    finally:
        watcher.stop()


def test_the_watcher_leaves_thread_s_own_stop_alone():
    """Python calls Thread._stop() on every thread after a fork; an Event in its
    place raised "'Event' object is not callable" on Linux."""
    import threading

    watcher = CameraWatcher(lister=lambda: [], seconds=0.01)
    assert "_stop" not in vars(watcher)
    assert watcher._stop.__func__ is threading.Thread._stop

    watcher.start()
    watcher.stop()
    watcher.join(timeout=2)
    assert not watcher.is_alive()
