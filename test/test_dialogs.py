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
        self.color = kwargs.get("color")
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

    def add_folder(self, label, visible=True, **_kwargs):
        folder = FakeContainer(self, label)
        folder.visible = visible
        self.folders = getattr(self, "folders", {})
        self.folders[label] = folder
        return folder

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

    def open_example(self, example): ...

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
    """The text box and the button, of the most recent one opened: between
    them is the line saying what's wrong with the name."""
    gui = client.gui
    where = max(i for i, w in enumerate(gui.widgets) if w.label == "Project name")
    return gui.widgets[where], gui.widgets[where + 2]


def why_not(client) -> str:
    """The naming dialogue's line under the box."""
    gui = client.gui
    where = max(i for i, w in enumerate(gui.widgets) if w.label == "Project name")
    return gui.widgets[where + 1].content


def typed(client, commands, name) -> None:
    """Type into the naming dialogue, and let the loop run the check it queued."""
    text, _button = naming_dialogue(client)
    text.value = name
    text.updated(Event(client, target=text))
    for call in commands.drain():
        call()


def type_a_name(client, name) -> None:
    """Fill the naming dialogue in and press its button."""
    text, button = naming_dialogue(client)
    text.value = name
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
    type_a_name(client, "the-ceiling")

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
    type_a_name(client, "new_name")

    assert asked(commands) == [("rename", ("old-name", "new_name"))]


def test_a_name_already_taken_is_refused(splash):
    project.save("taken", {})
    client, commands = splash(current_name="ceiling")

    widget(client.gui, "Rename ceiling").clicked(Event(client))
    type_a_name(client, "taken")

    assert asked(commands) == []


def test_new_project_is_greyed_out_until_there_is_a_name(splash):
    client, commands = splash()
    widget(client.gui, "New Project").clicked(Event(client))
    _text, button = naming_dialogue(client)
    assert button.disabled is True, "an empty box"
    assert why_not(client) == "", "nothing wrong with a box not filled in yet"

    typed(client, commands, "porch")

    assert button.disabled is False
    assert why_not(client) == ""


def test_a_character_that_can_t_be_in_a_name_is_said_not_stripped(splash):
    client, commands = splash()
    widget(client.gui, "New Project").clicked(Event(client))
    _text, button = naming_dialogue(client)

    typed(client, commands, "my porch!")

    assert button.disabled is True
    assert "only supports letters" in why_not(client)
    button.clicked(Event(client))
    assert asked(commands) == [], "refused, not cleaned up behind your back"


def test_a_name_taken_in_any_case_is_greyed_out(splash):
    project.save("porch", {})
    client, commands = splash()
    widget(client.gui, "New Project").clicked(Event(client))
    _text, button = naming_dialogue(client)

    typed(client, commands, "Porch")

    assert button.disabled is True
    assert "already taken" in why_not(client)


def test_renaming_starts_greyed_out_on_its_own_name(splash):
    client, commands = splash(current_name="ceiling")
    widget(client.gui, "Rename ceiling").clicked(Event(client))
    _text, button = naming_dialogue(client)
    assert button.disabled is True
    assert "already taken" in why_not(client)

    typed(client, commands, "Ceiling")

    assert button.disabled is False, "a new case for its own name is a rename"


def test_the_check_runs_on_the_loop_not_viser_s_thread(splash):
    """Typing only queues it: the widgets are written when the loop runs it."""
    client, commands = splash()
    widget(client.gui, "New Project").clicked(Event(client))
    text, button = naming_dialogue(client)

    text.value = "porch"
    text.updated(Event(client, target=text))

    assert button.disabled is True, "not yet: nothing has run the check"
    assert [name for name, _args in asked(commands)] == ["check_name"]


def test_the_rename_dialogue_starts_on_the_current_name(splash):
    client, _commands = splash(current_name="ceiling")

    widget(client.gui, "Rename ceiling").clicked(Event(client))

    text, _button = naming_dialogue(client)
    assert text.value == "ceiling"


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

    type_a_name(client, "first-one")

    assert asked(commands) == [("new", ("first-one",))]


# ---------------------------------------------------------- importing


def test_a_folder_named_on_the_command_line_is_offered_as_an_import(splash, tmp_path):
    client, commands = FakeClient(), CommandQueue()
    app = FakeApp()
    app.import_from = tmp_path / "maps"

    dialogs.open_a_project(client, commands, app, "")
    widget(client.gui, f"Import from {app.import_from}").clicked(Event(client))
    type_a_name(client, "from-the-folder")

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


def test_the_splash_offers_each_example_to_open(splash):
    client, commands = splash()

    widget(client.gui, "Open Glowstick Example").clicked(Event(client))

    assert asked(commands) == [("open_example", ("glowstick",))]
    assert client.gui.closed, "the splash goes, as with Load"


def test_the_examples_are_offered_only_with_nothing_to_load(splash):
    project.save("porch", {})
    client, _commands = splash()

    assert not [w for w in client.gui.widgets if w.label.endswith("Example")]


def test_the_open_project_alone_leaves_nothing_to_load(splash):
    """It isn't listed: the section is empty, so the examples are offered."""
    project.save("porch", {})
    client, _commands = splash(current_name="porch")

    assert widget(client.gui, "Open Glowstick Example")


def test_load_previous_project_is_hidden_with_nothing_in_it(splash):
    client, _commands = splash()

    assert client.gui.folders["Load previous project"].visible is False


def test_load_previous_project_shows_with_a_project_to_load(splash):
    project.save("porch", {})
    client, _commands = splash()

    assert client.gui.folders["Load previous project"].visible is True


def test_deleting_the_last_project_hides_the_section(splash):
    project.save("porch", {})
    client, _commands = splash()

    row = widget(client.gui, "porch")
    row.value = "Delete"
    row.clicked(Event(client, target=row))
    press(client, "Yes")

    assert client.gui.folders["Load previous project"].visible is False
