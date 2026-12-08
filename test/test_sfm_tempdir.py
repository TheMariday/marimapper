import os
import shutil

from marimapper import sfm


def test_temporary_directory_is_removed():
    with sfm.temporary_directory() as path:
        open(os.path.join(path, "database.db"), "w").close()
    assert not os.path.exists(path)


def test_a_folder_that_cant_be_removed_does_not_raise(monkeypatch):
    calls = []

    def locked(path):
        calls.append(path)
        raise PermissionError("in use by another process")

    monkeypatch.setattr(shutil, "rmtree", locked)
    monkeypatch.setattr(sfm.time, "sleep", lambda s: None)
    with sfm.temporary_directory() as path:
        pass
    assert len(calls) == 10  # retried, then left behind without an exception
    os.rmdir(path)


def test_a_folder_locked_for_a_moment_is_removed(monkeypatch):
    real_rmtree = shutil.rmtree
    attempts = []

    def locked_twice(path):
        attempts.append(path)
        if len(attempts) < 3:
            raise PermissionError("in use by another process")
        real_rmtree(path)

    monkeypatch.setattr(shutil, "rmtree", locked_twice)
    monkeypatch.setattr(sfm.time, "sleep", lambda s: None)
    with sfm.temporary_directory() as path:
        pass
    assert len(attempts) == 3 and not os.path.exists(path)
