"""The backend picker in the sidebar: one panel per driver's settings."""

from marimapper.backends import backend_utils
from marimapper.ui.commands import from_a_person
from marimapper.ui.settings import widget_for

CHOOSE = "Choose your backend"


def names() -> list:
    """Read when asked: a custom driver is added after import."""
    return list(backend_utils.BY_NAME)


def choices() -> list:
    return [CHOOSE] + names()


def chosen(name: str) -> str:
    return name or CHOOSE


def name_for(label: str) -> str:
    return "" if label == CHOOSE else label


class BackendUI:

    def __init__(self, gui, name: str = None, saved: dict = None, on_change=None):
        """saved fills the settings in; on_change hears every change a person makes."""
        by_name = backend_utils.BY_NAME
        # unknown, or none chosen: no settings to show
        self.spec = by_name.get(name)
        self.name = self.spec.name if self.spec else ""
        settings = self.spec.settings if self.spec else ()
        self.handles = {
            setting.name: widget_for(gui, setting, saved) for setting in settings
        }

        if on_change is not None:
            for handle in self.handles.values():
                handle.on_update(from_a_person(lambda _event: on_change(self.values())))

    def remove(self):
        for handle in self.handles.values():
            handle.remove()
        self.handles = {}

    def disabled(self, value: bool):
        for handle in self.handles.values():
            handle.disabled = value

    def values(self) -> dict:
        return {name: handle.value for name, handle in self.handles.items()}

    def factory(self):
        return self.spec.factory(self.values())
