"""The numbers the Art-Net buffers are sized from.

These come out of text boxes, and the backend allocates per fixture and per
channel before it sends anything, so a number that is not one -- or is one
nobody could have hardware for -- has to be refused rather than allocated.
"""

import pytest

from marimapper.backends import artnet
from marimapper.backends.backend_utils import settings_of
from marimapper.led import MAX_LED_ID


def a_backend(**changes):
    settings = dict(
        fixture_count=160,
        base_universe=0,
        channels_per_fixture="RGB",
        server="255.255.255.255",
    )
    settings.update(changes)
    backend = artnet.Backend(**settings)
    backend.close()
    return backend


def test_the_ordinary_settings_build_a_backend():
    assert a_backend() is not None


def test_a_count_nobody_could_have_hardware_for_is_refused():
    with pytest.raises(RuntimeError, match="Total fixture count"):
        a_backend(fixture_count=MAX_LED_ID + 1)


def test_a_negative_count_is_refused():
    with pytest.raises(RuntimeError, match="Base universe"):
        a_backend(base_universe=-1)


def test_something_that_is_not_a_number_says_so():
    with pytest.raises(RuntimeError, match="not a number"):
        a_backend(base_universe="plenty")


def test_a_number_typed_as_text_is_still_a_number():
    """The text boxes hand these over as strings."""
    assert a_backend(fixture_count="160") is not None


def test_it_starts_on_rgb_and_explains_every_setting():
    """On 4, an RGB strip lit the next LED red along with the one asked for."""
    settings = settings_of(artnet.Backend)
    defaults = {setting.name: setting.default for setting in settings}
    assert defaults["channels_per_fixture"] == "RGB"
    assert all(setting.hint for setting in settings)
    a_backend(**defaults)


@pytest.mark.parametrize(
    "saved, led_type",
    [(3, "RGB"), (4, "RGBW"), ("RGBW", "RGBW"), (1, "RGB"), (None, "RGB")],
)
def test_a_project_saved_with_a_number_of_channels_gets_its_led_type(
    app, saved, led_type
):
    """RGBW LEDs read as RGB would be lit, and so mapped, in the wrong places."""
    app.state.backend_settings = {"ArtNet": {"channels_per_fixture": saved}}
    app.led_backend.choose("ArtNet")
    assert app.led_backend.ui.values()["channels_per_fixture"] == led_type


def test_a_project_saved_with_the_broadcast_box_keeps_its_other_settings(app):
    """There used to be one, for broadcast addresses that don't end in .255."""
    others = {"server": "10.0.0.7", "fixture_count": 300, "base_universe": 1}
    app.state.backend_settings = {"ArtNet": {**others, "broadcast": True}}
    app.led_backend.choose("ArtNet")
    assert app.led_backend.ui.values() == {**others, "channels_per_fixture": "RGB"}
