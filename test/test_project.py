"""Projects on disk. No state, no UI, so these are plain file tests."""

import json
import os
from pathlib import Path

import pytest

from marimapper.ui import project


def test_a_name_becomes_a_filename():
    assert project.slugify("My Big Tree") == "my-big-tree"
    assert project.slugify("  spaces  ") == "spaces"
    assert project.slugify("odd!@#chars") == "oddchars"
    assert project.slugify("") == ""


def test_saving_then_loading_gives_back_what_went_in(tmp_path):
    contents = {"name": "tree", "scans": [{"view_id": 0}], "led_fill": 3}

    project.save("tree", contents, tmp_path)

    assert project.load("tree", tmp_path) == contents


def test_a_saved_project_is_listed(tmp_path):
    project.save("one", {"name": "one"}, tmp_path)
    project.save("two", {"name": "two"}, tmp_path)

    assert sorted(project.list_projects(tmp_path)) == ["one", "two"]


def test_projects_are_listed_newest_first(tmp_path):
    import os

    for name, saved_at in (("old", 1000), ("newest", 3000), ("middle", 2000)):
        project.save(name, {"name": name}, tmp_path)
        os.utime(project.path_for(name, tmp_path), (saved_at, saved_at))

    assert project.list_projects(tmp_path) == ["newest", "middle", "old"]


def test_projects_saved_at_the_same_moment_are_listed_by_name(tmp_path):
    import os

    for name in ("b", "c", "a"):
        project.save(name, {"name": name}, tmp_path)
        os.utime(project.path_for(name, tmp_path), (1000, 1000))

    assert project.list_projects(tmp_path) == ["a", "b", "c"]


def test_other_files_are_not_projects(tmp_path):
    project.save("real", {"name": "real"}, tmp_path)
    (tmp_path / "notes.txt").write_text("hello")
    os.makedirs(tmp_path / "real")  # the scans directory sits beside the file

    assert project.list_projects(tmp_path) == ["real"]


def test_saving_leaves_no_temporary_file_behind(tmp_path):
    project.save("tidy", {"name": "tidy"}, tmp_path)

    assert [p.name for p in tmp_path.iterdir()] == ["tidy.marimapper"]


def test_saving_over_a_project_replaces_it(tmp_path):
    project.save("same", {"version": 1}, tmp_path)
    project.save("same", {"version": 2}, tmp_path)

    assert project.load("same", tmp_path) == {"version": 2}


def test_a_half_written_save_cannot_truncate_the_old_one(tmp_path, monkeypatch):
    project.save("precious", {"keep": "me"}, tmp_path)

    def explode(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(json, "dumps", explode)
    with pytest.raises(OSError):
        project.save("precious", {"keep": "lost"}, tmp_path)

    # the write goes to a temporary file, so the original is untouched
    assert project.load("precious", tmp_path) == {"keep": "me"}


def test_a_save_held_up_by_a_scanner_is_tried_again(tmp_path, monkeypatch):
    """Windows: an indexer or virus scanner holding the file for a moment."""
    replace, refusals = os.replace, [2]

    def held(source, destination):
        if refusals[0]:
            refusals[0] -= 1
            raise PermissionError("in use")
        replace(source, destination)

    monkeypatch.setattr(project, "SAVE_RETRY_SECONDS", 0)
    monkeypatch.setattr(project.os, "replace", held)

    project.save("busy", {"kept": True}, tmp_path)

    assert project.load("busy", tmp_path) == {"kept": True}


def test_a_save_held_up_for_good_says_so(tmp_path, monkeypatch):
    def held(_source, _destination):
        raise PermissionError("in use")

    monkeypatch.setattr(project, "SAVE_RETRY_SECONDS", 0)
    monkeypatch.setattr(project.os, "replace", held)

    with pytest.raises(PermissionError):
        project.save("busy", {"kept": True}, tmp_path)


def test_exists_says_whether_a_project_is_there(tmp_path):
    assert not project.exists("ghost", tmp_path)

    project.save("ghost", {}, tmp_path)

    assert project.exists("ghost", tmp_path)


def test_deleting_removes_only_the_project_file(tmp_path):
    project.save("gone", {"name": "gone"}, tmp_path)
    beside_it = tmp_path / "gone"
    beside_it.mkdir()
    (beside_it / "led_map_2d_0.csv").write_text("index,u,v")

    project.delete("gone", tmp_path)

    assert not project.exists("gone", tmp_path)
    assert (beside_it / "led_map_2d_0.csv").is_file(), "an export is not ours to delete"


# ---------------------------------------------- where the projects are kept


def test_projects_are_kept_somewhere_of_this_platforms_own(monkeypatch):
    """Not the directory marimapper happened to be started from."""
    monkeypatch.setenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    monkeypatch.setenv("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))

    where = project.data_directory()

    assert where.is_absolute()
    assert where.parts[-2:] == ("marimapper", "projects")
    assert where != Path(".").resolve()


def test_the_directory_can_be_pointed_somewhere_else(tmp_path):
    original = project.projects_directory()
    try:
        assert project.use_directory(tmp_path) == tmp_path
        assert project.projects_directory() == tmp_path

        project.save("moved", {"name": "moved"})

        assert (tmp_path / "moved.marimapper").is_file()
        assert project.list_projects() == ["moved"]
    finally:
        project.use_directory(original)


def test_saving_makes_the_directory_if_it_is_not_there_yet(tmp_path):
    """Nobody has to create it first, so the first project just saves."""
    fresh = tmp_path / "never" / "existed"

    project.save("first", {"name": "first"}, fresh)

    assert project.load("first", fresh) == {"name": "first"}


def test_listing_an_empty_place_is_no_projects_rather_than_an_error(tmp_path):
    assert project.list_projects(tmp_path / "nothing" / "here") == []


# --------------------------------------------------------- renaming a project


def test_a_renamed_project_keeps_everything_in_it(tmp_path):
    project.save("before", {"name": "before", "scans": [{"view_id": 0}]}, tmp_path)

    project.rename("before", "after", tmp_path)

    assert project.load("after", tmp_path)["scans"] == [{"view_id": 0}]


def test_a_renamed_project_is_called_that_from_the_inside_too(tmp_path):
    """The name is on the file and in it, and the two have to agree."""
    project.save("before", {"name": "before"}, tmp_path)

    project.rename("before", "after", tmp_path)

    assert project.load("after", tmp_path)["name"] == "after"


def test_a_rename_that_cannot_finish_leaves_the_project_where_it_was(tmp_path):
    """The copy goes down before the original comes up, so a failure is a no-op."""
    project.save("precious", {"name": "precious", "keep": "me"}, tmp_path)

    def explode(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatched = pytest.MonkeyPatch()
    monkeypatched.setattr(json, "dumps", explode)
    try:
        with pytest.raises(OSError):
            project.rename("precious", "doomed", tmp_path)
    finally:
        monkeypatched.undo()

    assert project.load("precious", tmp_path) == {"name": "precious", "keep": "me"}
    assert project.list_projects(tmp_path) == ["precious"]


def test_the_old_name_is_free_again_after_a_rename(tmp_path):
    project.save("before", {}, tmp_path)

    project.rename("before", "after", tmp_path)

    assert project.list_projects(tmp_path) == ["after"]
    assert not project.exists("before", tmp_path)


def test_renaming_something_that_is_not_there_says_so(tmp_path):
    with pytest.raises(OSError):
        project.rename("ghost", "spectre", tmp_path)


# ------------------------------------------- names that are not project names


def test_a_name_with_a_path_in_it_is_not_a_project_name(tmp_path):
    """A name reaches here from a project file as well as from a person."""
    for climbing in ("../escaped", "../../escaped", "sub/escaped"):
        with pytest.raises(project.BadName):
            project.path_for(climbing, tmp_path)


def test_an_absolute_name_is_not_a_project_name(tmp_path):
    with pytest.raises(project.BadName):
        project.path_for(str(tmp_path.parent / "escaped"), tmp_path)


def test_nothing_can_be_written_outside_the_directory(tmp_path):
    root = tmp_path / "projects"
    root.mkdir()

    with pytest.raises(project.BadName):
        project.save("../escaped", {"name": "../escaped"}, root)

    assert not (tmp_path / "escaped.marimapper").exists()


def test_nothing_can_be_deleted_outside_the_directory(tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    victim = tmp_path / "important.marimapper"
    victim.write_text("{}")

    with pytest.raises(project.BadName):
        project.delete("../important", root)

    assert victim.is_file()


def test_a_rename_cannot_move_a_project_out_of_the_directory(tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    project.save("here", {"name": "here"}, root)

    with pytest.raises(project.BadName):
        project.rename("here", "../escaped", root)

    assert project.list_projects(root) == ["here"]
    assert not (tmp_path / "escaped.marimapper").exists()


def test_an_ordinary_name_with_spaces_in_it_is_still_fine(tmp_path):
    """The guard is about separators, not about tidiness."""
    project.save("the ceiling", {"name": "the ceiling"}, tmp_path)

    assert project.list_projects(tmp_path) == ["the ceiling"]


def test_a_projects_folder_given_relatively_is_kept_absolute(tmp_path, monkeypatch):
    """The welcome screen says where projects live: a relative path says nothing."""
    from marimapper.ui import project as project_module

    before = project_module.projects_directory()
    monkeypatch.chdir(tmp_path)
    try:
        used = project_module.use_directory("mm-test")
        assert used.is_absolute()
        assert used == (tmp_path / "mm-test").resolve()
    finally:
        project_module.use_directory(before)


@pytest.mark.parametrize("name", ["porch", "Porch_2", "front-door", "a" * 64])
def test_a_usable_name(tmp_path, name):
    assert project.name_problem(name, directory=tmp_path) == ""
    assert project.name_usable(name, directory=tmp_path)


@pytest.mark.parametrize(
    "name, said",
    [
        ("my porch", "only supports"),
        ("porch!", "only supports"),
        ("../escape", "only supports"),
        ("a" * 65, "too long"),
    ],
)
def test_an_unusable_name_says_why(tmp_path, name, said):
    assert said in project.name_problem(name, directory=tmp_path)
    assert not project.name_usable(name, directory=tmp_path)


def test_an_empty_name_is_unusable_but_says_nothing(tmp_path):
    assert project.name_problem("", directory=tmp_path) == ""
    assert not project.name_usable("", directory=tmp_path)


def test_a_name_is_taken_whatever_its_case(tmp_path):
    project.save("porch", {}, tmp_path)

    assert "already taken" in project.name_problem("PORCH", directory=tmp_path)


def test_renaming_may_change_only_the_case(tmp_path):
    project.save("porch", {}, tmp_path)

    assert "already taken" in project.name_problem(
        "porch", current="porch", directory=tmp_path
    )
    assert project.name_usable("Porch", current="porch", directory=tmp_path)


def test_renaming_only_the_case_keeps_the_project(tmp_path):
    """On Windows and macOS porch and Porch are one file: saved as one and
    the other deleted, the project went with it."""
    project.save("porch", {"name": "porch", "led_fill": 7}, tmp_path)

    project.rename("porch", "Porch", tmp_path)

    assert project.list_projects(tmp_path) == ["Porch"]
    assert project.load("Porch", tmp_path)["led_fill"] == 7
    assert project.load("Porch", tmp_path)["name"] == "Porch"


# ------------------------------------------------------- shipped examples


def test_glowstick_ships_as_an_example():
    assert "glowstick" in project.list_examples()


@pytest.mark.parametrize("example", project.list_examples())
def test_every_shipped_example_loads_in_this_version(example):
    """A field this version doesn't know refuses the file: an example saved by
    an older or newer build would quietly stop opening."""
    from marimapper.ui.state import MMState

    with open(project.EXAMPLES / (example + project.SUFFIX)) as file:
        MMState().load_json(json.load(file))


def test_an_example_is_copied_under_a_free_name(tmp_path):
    shipped = (project.EXAMPLES / "glowstick.marimapper").read_bytes()

    first = project.copy_example("glowstick", tmp_path)
    second = project.copy_example("glowstick", tmp_path)

    assert (first, second) == ("glowstick", "glowstick-2")
    assert project.load(second, tmp_path)["name"] == "glowstick-2"
    assert (project.EXAMPLES / "glowstick.marimapper").read_bytes() == shipped
