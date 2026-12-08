import multiprocessing
import sys
from pathlib import Path

import pytest

from marimapper.ui import project

sys.path.insert(0, str(Path(__file__).parent / "test"))
from utils import TEST_DATA_MISSING, test_data_present


def pytest_report_header(config):
    """Said once at the top of the run, so a clone made without --recursive
    knows why its image and reconstruction tests were skipped."""
    if not test_data_present():
        return f"NOTE: {TEST_DATA_MISSING}. Tests that need it will be skipped."
    return None


# Linux uses fork as its default start method, Windows and Mac use spawn.
# Force spawn so tests behave the same on all three. This originally worked
# around an open3d bug (https://github.com/TheMariday/marimapper/issues/46);
# open3d is no longer a dependency, but matching production is still right.
@pytest.fixture(scope="session", autouse=True)
def force_spawn():
    multiprocessing.set_start_method("spawn")


@pytest.fixture(autouse=True)
def no_blackout_grace(monkeypatch):
    """A pretend controller applies a blackout at once; waiting a second
    for it on every backend put down made up a sixth of the run."""
    from marimapper.workers import backend_loop

    monkeypatch.setattr(backend_loop, "BLACKOUT_GRACE_SECONDS", 0)


@pytest.fixture(autouse=True)
def projects_go_nowhere_real(tmp_path):
    """No test writes into the directory a real install keeps projects in.

    Saving is a side effect of nearly everything the app does, so this is
    autouse rather than something each test has to remember.
    """
    original = project.use_directory(tmp_path / "projects")
    yield
    project.use_directory(original)


@pytest.fixture
def app():
    """The whole app, on a port the OS picks, with no hardware."""
    from marimapper.ui.app import MarimapperUI

    ui = MarimapperUI(port=0)
    try:
        yield ui
    finally:
        # a camera job is a daemon thread opening cv2 captures; left running
        # it lands in the next test's, and two at once corrupts the heap
        ui.jobs.wait()
        ui.camera_watcher.stop()
        ui.server.stop()
