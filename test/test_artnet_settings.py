"""The numbers the Art-Net buffers are sized from.

These come out of text boxes, and the backend allocates per fixture and per
channel before it sends anything, so a number that is not one -- or is one
nobody could have hardware for -- has to be refused rather than allocated.
"""

import pytest

from marimapper.backends.artnet import artnet_backend
from marimapper.led import MAX_LED_ID


def a_factory(**changes):
    settings = dict(
        fixture_count=160,
        base_universe=0,
        channels_per_fixture=4,
        server="255.255.255.255",
        broadcast=False,
    )
    settings.update(changes)
    return artnet_backend.factory(**settings)


def test_the_ordinary_settings_build_a_backend():
    assert a_factory() is not None


def test_a_count_nobody_could_have_hardware_for_is_refused():
    with pytest.raises(RuntimeError, match="Fixtures"):
        a_factory(fixture_count=MAX_LED_ID + 1)


def test_a_negative_count_is_refused():
    with pytest.raises(RuntimeError, match="Channels per fixture"):
        a_factory(channels_per_fixture=-1)


def test_something_that_is_not_a_number_says_so():
    with pytest.raises(RuntimeError, match="not a number"):
        a_factory(base_universe="plenty")


def test_a_number_typed_as_text_is_still_a_number():
    """The text boxes hand these over as strings."""
    assert a_factory(fixture_count="160") is not None
