import multiprocessing

import pytest

from marimapper.ui import project


# Linux uses fork as its default start method, Windows and Mac use spawn.
# Force spawn so tests behave the same on all three. This originally worked
# around an open3d bug (https://github.com/TheMariday/marimapper/issues/46);
# open3d is no longer a dependency, but matching production is still right.
@pytest.fixture(scope="session", autouse=True)
def force_spawn():
    multiprocessing.set_start_method("spawn")


@pytest.fixture(autouse=True)
def projects_go_nowhere_real(tmp_path):
    """No test writes into the directory a real install keeps projects in.

    Saving is a side effect of nearly everything the app does, so this is
    autouse rather than something each test has to remember.
    """
    original = project.use_directory(tmp_path / "projects")
    yield
    project.use_directory(original)
