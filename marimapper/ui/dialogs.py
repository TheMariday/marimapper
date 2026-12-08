"""The modal dialogs, built per browser. They only queue commands."""

import logging

import viser

from marimapper.ui import custom_ui_elements as viser_custom
from marimapper.ui import project
from marimapper.ui.commands import CommandQueue
from marimapper.ui.custom_ui_elements import set_prop
from marimapper.ui.ui_style import Color, logo_url

logger = logging.getLogger(__name__)


def why_not_text(name: str, current: str = "") -> str:
    """The line under the name box: what's wrong with it, or nothing."""
    problem = project.name_problem(name, current)
    return f"_{problem}_" if problem else ""


def check_name(name_text, why, button, current: str = "") -> None:
    """On the loop, not viser's thread: grey the button out, and say why, as
    the name is typed. A modal closed meanwhile is let be."""
    name = name_text.value
    set_prop(why, "content", why_not_text(name, current))
    set_prop(button, "disabled", not project.name_usable(name, current))


def ask_for_a_name(
    client,
    commands: CommandQueue,
    title: str,
    action: str,
    accept,
    parent_modal=None,
    suggested: str = "",
    current: str = "",
):
    """Ask for a project name: the button stays greyed out until it's one
    that can be used, and the line under the box says why not."""
    logger.info("asking for a project name")

    with client.gui.add_modal(title) as text_modal:
        name_text = client.gui.add_text("Project name", suggested)
        why = client.gui.add_markdown(why_not_text(suggested, current))
        create_button = client.gui.add_button(
            action,
            color=Color.YES,
            disabled=not project.name_usable(suggested, current),
        )
        close_button = client.gui.add_button("Close", color=Color.NO)

        close_button.on_click(lambda _: text_modal.close())

        @name_text.on_update
        def _(event):
            commands.later(check_name, name_text, why, create_button, current)

        @create_button.on_click
        def _(event):
            name = name_text.value
            if not project.name_usable(name, current):
                return  # clicked before the check caught up with the typing
            with viser_custom.ProgressWrapper(name_text, create_button, close_button):
                accept(name)

            # after the wrapper has restored the widgets: closing removes them
            text_modal.close()
            if parent_modal:
                parent_modal.close()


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
        commands,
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
        commands,
        f"Rename {current}",
        "Rename",
        lambda name: commands.later(app.projects.rename, current, name),
        parent_modal,
        suggested=current,
        current=current,
    )


def example_label(example: str) -> str:
    """Open Glowstick Example: a button, so in Title Case."""
    return f"Open {example.replace('_', ' ').replace('-', ' ').title()} Example"


def welcome_logo() -> str:
    """The logo, centred, to head the welcome screen."""
    return (
        '<div style="text-align: center; margin-bottom: 1em">'
        f'<img src="{logo_url()}" alt="Marimapper" style="max-width: 100%">'
        "</div>"
    )


def open_a_project(
    client,
    commands: CommandQueue,
    app,
    current_name: str,
    welcome: bool = False,
):
    """The splash: start a project, or pick one already on disk. The welcome
    screen, and the File tab's Projects button."""
    if client is None:
        return

    logger.info("showing splash")

    # the welcome screen is headed by the logo rather than a title
    with client.gui.add_modal("" if welcome else "Projects") as splash_modal:
        if welcome:
            client.gui.add_html(welcome_logo())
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

        new_button = client.gui.add_button(
            "New Project", icon=viser.Icon.FILE_PLUS, color=Color.YES
        )
        new_button.on_click(
            lambda _: name_a_project(client, commands, app, splash_modal)
        )

        # what Load previous project lists: every project but the open one
        listed = [name for name in project.list_projects() if name != current_name]

        # each shipped example, copied into the projects folder to open: only
        # while there's nothing of your own to load
        for example in () if listed else project.list_examples():
            example_button = client.gui.add_button(
                example_label(example), icon=viser.Icon.SPARKLES, color=Color.DEFAULT
            )

            @example_button.on_click
            def _(event, example=example):
                commands.later(app.projects.open_example, example)
                splash_modal.close()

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

        close_button = client.gui.add_button("Close", color=Color.NO)
        close_button.on_click(lambda _: splash_modal.close())
        close_button.visible = current_name != ""

        open_buttons = []

        def forget(name):
            commands.later(app.projects.delete, name)
            for button in open_buttons:
                if button.label == name:
                    button.visible = False
            # the last one deleted: nothing left to load
            if not any(button.visible for button in open_buttons):
                previous.visible = False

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
                    f"Are you sure you want to delete {name}?",
                    lambda: forget(name),
                )

        # hidden with nothing in it
        previous = client.gui.add_folder("Load previous project", visible=bool(listed))
        with previous:
            for name in listed:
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
