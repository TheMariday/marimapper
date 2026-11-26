"""The modal dialogs, built per browser. They only queue commands."""

import logging

import viser

from marimapper.ui import custom_ui_elements as viser_custom
from marimapper.ui import project
from marimapper.ui.commands import CommandQueue, from_a_person
from marimapper.ui.custom_ui_elements import notify
from marimapper.ui.ui_style import Color

logger = logging.getLogger(__name__)


def ask_for_a_name(
    client, title: str, action: str, accept, parent_modal=None, suggested: str = ""
):
    """Ask for a project name, refusing ones that cannot be used."""
    logger.info("asking for a project name")

    with client.gui.add_modal(title) as text_modal:
        name_text = client.gui.add_text("project name", suggested)
        create_button = client.gui.add_button(
            action, disabled=project.slugify(suggested) == ""
        )
        close_button = client.gui.add_button("Close")

        close_button.on_click(lambda _: text_modal.close())

        @create_button.on_click
        def _(event):
            with viser_custom.ProgressWrapper(name_text, create_button, close_button):
                name = project.slugify(name_text.value)
                if name == "":
                    notify(event.client, "A project needs a name.")
                    return
                if project.exists(name):
                    notify(
                        event.client,
                        f"Project named {name} already exists.",
                        notification=False,
                        modal=True,
                        color=Color.ERROR,
                    )
                    return

                accept(name)

            # after the wrapper has restored the widgets: closing removes them
            text_modal.close()
            if parent_modal:
                parent_modal.close()

        @name_text.on_update
        @from_a_person
        def _(event):
            create_button.disabled = project.slugify(name_text.value) == ""


def name_a_project(
    client, commands: CommandQueue, app, parent_modal=None, importing=None
):
    """Ask for a name, then start or import the project under it."""

    def accept(name):
        if importing:
            commands.later(app.projects.import_from, name, importing)
        else:
            commands.later(app.projects.new, name)

    ask_for_a_name(
        client,
        "Name your project",
        "Import" if importing else "New Project",
        accept,
        parent_modal,
    )


def rename_a_project(
    client, commands: CommandQueue, app, current: str, parent_modal=None
):
    ask_for_a_name(
        client,
        f"Rename {current}",
        "Rename",
        lambda name: commands.later(app.projects.rename, current, name),
        parent_modal,
        suggested=current,
    )


def open_a_project(
    client,
    commands: CommandQueue,
    app,
    current_name: str,
    welcome: bool = False,
    allow_new: bool = True,
):
    """The splash: start a project, or pick one already on disk."""
    if client is None:
        return

    logger.info("showing splash")

    with client.gui.add_modal("welcome!" if welcome else "Save/Load") as splash_modal:
        if app.import_from:
            where = str(app.import_from)
            import_button = client.gui.add_button(
                f"Import from {where}", icon=viser.Icon.FILE_IMPORT
            )

            @import_button.on_click
            def _(event):
                name_a_project(
                    event.client, commands, app, splash_modal, importing=where
                )

        new_button = client.gui.add_button("New Project", icon=viser.Icon.FILE_PLUS)
        new_button.on_click(
            lambda _: name_a_project(client, commands, app, splash_modal)
        )
        new_button.visible = allow_new

        rename_button = client.gui.add_button(
            f"Rename {current_name}", icon=viser.Icon.PENCIL
        )
        rename_button.on_click(
            lambda event: rename_a_project(
                event.client, commands, app, current_name, splash_modal
            )
        )
        # the open project is missing from the list below
        rename_button.visible = current_name != ""

        close_button = client.gui.add_button("close")
        close_button.on_click(lambda _: splash_modal.close())
        close_button.visible = current_name != ""

        open_buttons = []

        def forget(name):
            commands.later(app.projects.delete, name)
            for button in open_buttons:
                if button.label == name:
                    button.visible = False

        def chosen(event):
            name = event.target.label
            if event.target.value == "Load":
                commands.later(app.projects.load, name)
                splash_modal.close()
            elif event.target.value == "Rename":
                rename_a_project(event.client, commands, app, name, splash_modal)
            elif event.target.value == "Delete":
                viser_custom.get_confirmation(
                    event.client,
                    f"are you sure you want to delete {name}?",
                    lambda: forget(name),
                )

        with client.gui.add_folder("Load previous project"):
            for name in project.list_projects():
                if name == current_name:
                    continue

                open_buttons.append(
                    client.gui.add_button_group(name, ["Load", "Rename", "Delete"])
                )
                open_buttons[-1].on_click(chosen)

        client.gui.add_markdown(f"_Projects live in_ `{project.projects_directory()}`")


def ask_to_keep_a_scan(client, commands: CommandQueue, app, view_id: int, question):
    """Save or discard a scan that did not end cleanly. Returns the modal."""
    with client.gui.add_modal(question) as modal:
        save = client.gui.add_button(
            "Save", color=Color.YES, icon=viser.Icon.DEVICE_FLOPPY
        )
        discard = client.gui.add_button(
            "Discard", color=Color.NO, icon=viser.Icon.TRASH
        )

        save.on_click(lambda _: commands.later(app.scanning.decide, view_id, True))
        discard.on_click(lambda _: commands.later(app.scanning.decide, view_id, False))

    return modal
