"""A dialog, and the browsers it is up in."""

from marimapper.ui.custom_ui_elements import PerBrowser


class Modal:
    def __init__(self, broken=False):
        self.closed = False
        self.broken = broken

    def close(self):
        if self.broken:
            raise RuntimeError("its browser has gone")
        self.closed = True


class Browser:
    def __init__(self, client_id):
        self.client_id = client_id


def test_it_goes_up_once_per_browser():
    shown = PerBrowser()
    built = []

    assert shown.show(Browser(1), lambda b: built.append(b) or Modal())
    assert not shown.show(Browser(1), lambda b: built.append(b) or Modal())

    assert len(built) == 1, "the same browser was asked twice"


def test_a_refreshed_browser_is_a_different_browser():
    shown = PerBrowser()
    shown.show(Browser(1), lambda b: Modal())

    assert shown.show(Browser(2), lambda b: Modal())


def test_a_limit_keeps_it_to_that_many_browsers():
    shown = PerBrowser(limit=1)

    assert shown.show(Browser(1), lambda b: Modal())
    assert not shown.show(Browser(2), lambda b: Modal())


def test_without_a_browser_nothing_goes_up():
    """Our own writes have no browser."""
    assert not PerBrowser().show(None, lambda b: Modal())


def test_it_knows_where_it_is_up():
    shown = PerBrowser()
    here, there = Browser(1), Browser(2)
    shown.show(here, lambda b: Modal())

    assert shown.shown_in(here)
    assert not shown.shown_in(there)
    assert not shown.shown_in(None)
    assert shown.any()


def test_closing_takes_it_down_everywhere():
    shown = PerBrowser()
    modals = [Modal(), Modal()]
    shown.show(Browser(1), lambda b: modals[0])
    shown.show(Browser(2), lambda b: modals[1])

    shown.close_all()

    assert all(modal.closed for modal in modals)
    assert not shown.any()


def test_a_modal_whose_browser_has_gone_does_not_stop_the_rest_closing():
    shown = PerBrowser()
    fine = Modal()
    shown.show(Browser(1), lambda b: Modal(broken=True))
    shown.show(Browser(2), lambda b: fine)

    shown.close_all()

    assert fine.closed
    assert not shown.any()


def test_a_browser_leaving_takes_only_its_own():
    shown = PerBrowser()
    shown.show(Browser(1), lambda b: Modal())
    shown.show(Browser(2), lambda b: Modal())

    assert shown.gone(Browser(1)) is True
    assert not shown.shown_in(Browser(1))
    assert shown.shown_in(Browser(2))
    assert shown.gone(Browser(1)) is False, "it was gone already"


def test_a_browser_that_left_can_be_shown_it_again():
    shown = PerBrowser(limit=1)
    shown.show(Browser(1), lambda b: Modal())
    shown.gone(Browser(1))

    assert shown.show(Browser(1), lambda b: Modal())
