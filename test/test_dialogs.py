"""The splash and the naming dialogue.

These are built out of viser widgets, so the test builds a stand-in gui and
drives the callbacks the way a click would. What is checked is the same as
everywhere else in the UI: what came out of the command queue, and that a
name nobody can use never gets that far.
"""

import pytest

from marimapper.ui import dialogs, project
from marimapper.ui.commands import CommandQueue, describe


class FakeWidget:
    def __init__(self, label, value=None, **kwargs):
        self.label = label
        self.value = value
        self.visible = True
        self.disabled = kwargs.get("disabled", False)
        self.content = label
        self.clicked = None
        self.updated = None

    def on_click(self, handler):
        self.clicked = handler
        return handler

    def on_update(self, handler):
        self.updated = handler
        return handler


class FakeContainer:
    def __init__(self, gui, label):
        self._gui = gui
        self.label = label

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def close(self):
        self._gui.closed.append(self.label)


class FakeGui:
    """Enough of client.gui to build a splash and read it back."""

    def __init__(self):
        self.widgets = []
        self.modals = []
        self.closed = []

    def _made(self, widget):
        self.widgets.append(widget)
        return widget

    def add_modal(self, title):
        self.modals.append(title)
        return FakeContainer(self, title)

    def add_folder(self, label):
        return FakeContainer(self, label)

    def add_button(self, label, **kwargs):
        return self._made(FakeWidget(label, **kwargs))

    def add_button_group(self, label, options):
        widget = self._made(FakeWidget(label))
        widget.options = options
        return widget

    def add_text(self, label, initial=""):
        return self._made(FakeWidget(label, value=initial))

    def add_markdown(self, content):
        return self._made(FakeWidget(content))


class FakeClient:
    def __init__(self):
        self.gui = FakeGui()
        self.notifications = []

    def __iter__(self):
        """notify() takes one client or many, and this is the one."""
        return iter([self])

    def add_notification(self, message, **_kwargs):
        self.notifications.append(message)


class FakeProjects:
    """The project verbs the splash is allowed to ask for."""

    def new(self, name): ...

    def import_from(self, name, directory): ...

    def load(self, name): ...

    def rename(self, old, new): ...

    def delete(self, name): ...


class FakeScanning:
    def decide(self, view_id, save): ...


class FakeApp:
    import_from = None

    def __init__(self):
        self.projects = FakeProjects()
        self.scanning = FakeScanning()


class Event:
    def __init__(self, client, target=None):
        self.client = client
        self.target = target


def asked(commands) -> list:
    return [(describe(call), call.args) for call in commands.drain()]


def widget(gui, label) -> FakeWidget:
    """The one widget with this label, which is how a splash is read back."""
    found = [w for w in gui.widgets if w.label == label]
    assert len(found) == 1, f"{label} appears {len(found)} times"
    return found[0]


@pytest.fixture
def splash(tmp_path):
    """A splash over an empty projects directory of our own."""
    original = project.use_directory(tmp_path)
    try:
        yield _splash
    finally:
        project.use_directory(original)


def _splash(current_name=""):
    client, commands = FakeClient(), CommandQueue()
    dialogs.open_a_project(client, commands, FakeApp(), current_name)
    return client, commands


def naming_dialogue(client):
    """The text box and the button beneath it, of the most recent one opened."""
    gui = client.gui
    where = max(i for i, w in enumerate(gui.widgets) if w.label == "project name")
    return gui.widgets[where], gui.widgets[where + 1]


def type_a_name(client, name) -> None:
    """Fill the naming dialogue in and press its button."""
    text, button = naming_dialogue(client)
    text.value = name
    text.updated(Event(client))
    button.clicked(Event(client))


# ------------------------------------------------- where the projects are


def test_the_splash_says_where_projects_are_kept(splash, tmp_path):
    client, _commands = splash()

    said = [w.content for w in client.gui.widgets if str(tmp_path) in str(w.content)]

    assert said, f"nothing on the splash mentions {tmp_path}"


def test_the_path_follows_wherever_projects_are_being_kept(splash, tmp_path):
    elsewhere = tmp_path / "somewhere-else"
    project.use_directory(elsewhere)

    client, _commands = splash()

    assert any(str(elsewhere) in str(w.content) for w in client.gui.widgets)


# ------------------------------------------------------ renaming a project


def test_the_open_project_can_be_renamed(splash):
    """It is the one missing from the list, so it needs its own button."""
    client, commands = splash(current_name="ceiling")

    widget(client.gui, "Rename ceiling").clicked(Event(client))
    type_a_name(client, "the ceiling")

    assert asked(commands) == [("rename", ("ceiling", "the-ceiling"))]


def test_there_is_nothing_to_rename_with_no_project_open(splash):
    client, _commands = splash()

    assert widget(client.gui, "Rename ").visible is False


def test_a_project_in_the_list_can_be_renamed(splash):
    project.save("old-name", {"name": "old-name"})
    client, commands = splash(current_name="other")

    row = widget(client.gui, "old-name")
    assert "Rename" in row.options

    row.value = "Rename"
    row.clicked(Event(client, target=row))
    type_a_name(client, "new name")

    assert asked(commands) == [("rename", ("old-name", "new-name"))]


def test_a_name_already_taken_is_refused(splash):
    project.save("taken", {})
    client, commands = splash(current_name="ceiling")

    widget(client.gui, "Rename ceiling").clicked(Event(client))
    type_a_name(client, "taken")

    assert asked(commands) == []


def test_a_name_that_slugifies_to_nothing_is_refused(splash):
    client, commands = splash(current_name="ceiling")

    widget(client.gui, "Rename ceiling").clicked(Event(client))

    text, button = naming_dialogue(client)
    text.value = "!!!"
    text.updated(Event(client))

    # the button goes out as soon as the name does, so this is what viser
    # shows anyone typing it
    assert button.disabled is True

    # pressing it anyway is still refused
    button.clicked(Event(client))
    assert asked(commands) == []
    assert client.notifications == ["A project needs a name."]


def test_the_rename_dialogue_starts_on_the_current_name(splash):
    client, _commands = splash(current_name="ceiling")

    widget(client.gui, "Rename ceiling").clicked(Event(client))

    text, button = naming_dialogue(client)
    assert text.value == "ceiling"
    assert button.disabled is False, "a name is already there to accept"


# ----------------------------------------------- the rest of the splash still works


def test_loading_a_listed_project_still_loads_it(splash):
    project.save("saved", {})
    client, commands = splash(current_name="other")

    row = widget(client.gui, "saved")
    row.value = "Load"
    row.clicked(Event(client, target=row))

    assert asked(commands) == [("load", ("saved",))]


def test_a_new_project_is_still_named_before_it_starts(splash):
    client, commands = splash()

    widget(client.gui, "New Project").clicked(Event(client))
    assert asked(commands) == [], "naming it is the whole point"

    type_a_name(client, "first one")

    assert asked(commands) == [("new", ("first-one",))]


# ---------------------------------------------------------- importing


def test_a_folder_named_on_the_command_line_is_offered_as_an_import(splash, tmp_path):
    client, commands = FakeClient(), CommandQueue()
    app = FakeApp()
    app.import_from = tmp_path / "maps"

    dialogs.open_a_project(client, commands, app, "")
    widget(client.gui, f"Import from {app.import_from}").clicked(Event(client))
    type_a_name(client, "from the folder")

    assert asked(commands) == [
        ("import_from", ("from-the-folder", str(app.import_from)))
    ]


def test_with_nothing_to_import_there_is_no_import_button(splash):
    client, _commands = splash()

    assert not [w for w in client.gui.widgets if str(w.label).startswith("Import")]


# ------------------------------------------------------------ deleting


def press(client, label):
    """The most recent button with this label, as a confirmation adds them."""
    button = [w for w in client.gui.widgets if w.label == label][-1]
    button.clicked(Event(client))


def test_deleting_asks_first_and_then_takes_the_row_away(splash):
    project.save("doomed", {})
    client, commands = splash(current_name="other")
    row = widget(client.gui, "doomed")

    row.value = "Delete"
    row.clicked(Event(client, target=row))
    assert asked(commands) == [], "deleted without asking"

    press(client, "Yes")

    assert asked(commands) == [("delete", ("doomed",))]
    assert row.visible is False


def test_saying_no_deletes_nothing(splash):
    project.save("kept", {})
    client, commands = splash(current_name="other")
    row = widget(client.gui, "kept")

    row.value = "Delete"
    row.clicked(Event(client, target=row))
    press(client, "No")

    assert asked(commands) == []
    assert row.visible is True


# ----------------------------------------------- keeping a stopped scan


@pytest.mark.parametrize("answer, keep", [("Save", True), ("Discard", False)])
def test_the_scan_question_queues_the_answer(answer, keep):
    client, commands = FakeClient(), CommandQueue()

    dialogs.ask_to_keep_a_scan(client, commands, FakeApp(), 4, "Keep it?")
    widget(client.gui, answer).clicked(Event(client))

    assert client.gui.modals == ["Keep it?"]
    assert asked(commands) == [("decide", (4, keep))]
