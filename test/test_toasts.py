"""What every browser is told: toasts, and the dialogs that wait for OK."""

from contextlib import contextmanager

from marimapper.ui.custom_ui_elements import notify


class Gui:
    def __init__(self):
        self.modals, self.buttons = [], []

    @contextmanager
    def add_modal(self, title):
        self.modals.append(title)
        yield self

    def add_button(self, label, color=None, icon=None):
        self.buttons.append(label)
        return self

    def on_click(self, callback):
        pass


class Client:
    def __init__(self):
        self.gui = Gui()
        self.toasts = []

    def add_notification(self, message, body, auto_close_seconds, color):
        self.toasts.append((message, auto_close_seconds))


def test_a_dialog_waits_for_ok_and_nothing_else():
    client = Client()

    notify([client], "found nothing", notification=False, modal=True)

    assert client.toasts == []
    assert client.gui.modals == ["found nothing"]
    assert client.gui.buttons == ["OK"]
