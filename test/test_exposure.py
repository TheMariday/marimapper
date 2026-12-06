"""Exposure in milliseconds, turned into each driver's own number."""

from types import SimpleNamespace

import pytest

from marimapper import exposure
from marimapper.exposure import HUNDRED_MICROSECONDS, LOG2_SECONDS

# ------------------------------------------------------------ which units


@pytest.mark.parametrize(
    "backend, units",
    [
        ("DSHOW", LOG2_SECONDS),
        ("MSMF", LOG2_SECONDS),
        ("V4L2", HUNDRED_MICROSECONDS),
        ("AVFOUNDATION", None),
    ],
)
def test_the_backend_says_how_exposure_is_counted(backend, units):
    assert exposure.units_for(backend, platform="freebsd14") == units


@pytest.mark.parametrize(
    "platform, units",
    [("win32", LOG2_SECONDS), ("linux", HUNDRED_MICROSECONDS), ("darwin", None)],
)
def test_otherwise_the_platform_does(platform, units):
    """A capture through another backend still reaches the same driver."""
    assert exposure.units_for("FFMPEG", platform=platform) == units
    assert exposure.units_for(None, platform=platform) == units


# ------------------------------------------------------------- converting


@pytest.mark.parametrize(
    "ms, driver", [(1000, 0), (500, -1), (15.625, -6), (1, -10), (0.25, -12)]
)
def test_windows_counts_powers_of_two_seconds(ms, driver):
    assert exposure.to_driver(ms, LOG2_SECONDS) == driver


def test_windows_goes_to_the_nearest_power_of_two():
    assert exposure.to_driver(1.3, LOG2_SECONDS) == -10  # 0.98 ms
    assert exposure.to_driver(1.5, LOG2_SECONDS) == -9  # 1.95 ms


@pytest.mark.parametrize("ms, driver", [(1, 10), (10, 100), (0.1, 1), (33.3, 333)])
def test_linux_counts_hundreds_of_microseconds(ms, driver):
    assert exposure.to_driver(ms, HUNDRED_MICROSECONDS) == driver


def test_linux_never_goes_below_its_shortest():
    assert exposure.to_driver(0.01, HUNDRED_MICROSECONDS) == 1


@pytest.mark.parametrize("ms", [0, -1])
def test_no_time_at_all_is_refused(ms):
    with pytest.raises(ValueError):
        exposure.to_driver(ms, LOG2_SECONDS)


@pytest.mark.parametrize(
    "units, ms",
    [(LOG2_SECONDS, ms) for ms in (1000, 250, 15.625, 0.9765625)]
    + [(HUNDRED_MICROSECONDS, ms) for ms in (0.5, 1, 4, 250)],
)
def test_there_and_back_is_where_it_started(units, ms):
    """For exposures each driver can give exactly: Windows' "1 ms" is 2^-10 s."""
    assert exposure.to_ms(exposure.to_driver(ms, units), units) == pytest.approx(ms)


# ------------------------------------------------- the camera's own, to start


@pytest.mark.parametrize(
    "value, units, ms",
    [
        (-5, LOG2_SECONDS, 31.25),
        (-6.0, LOG2_SECONDS, 15.625),
        (166, HUNDRED_MICROSECONDS, 16.6),
    ],
)
def test_a_camera_s_own_exposure_reads_in_milliseconds(value, units, ms):
    assert exposure.starting_ms(value, units) == ms


@pytest.mark.parametrize(
    "value, units",
    [
        (0, LOG2_SECONDS),  # a whole second: a driver that reported nothing
        (0, HUNDRED_MICROSECONDS),  # no time at all
        (-20, LOG2_SECONDS),  # under 0.01 ms
        (None, LOG2_SECONDS),
        ("not a number", LOG2_SECONDS),
        (-5, None),  # a camera whose exposure can't be set
    ],
)
def test_one_not_worth_starting_from_is_none(value, units):
    assert exposure.starting_ms(value, units) is None


# ----------------------------------------------------------------- typing


@pytest.mark.parametrize("text, ms", [("1", 1.0), (" 0.25 ", 0.25), ("33.3", 33.3)])
def test_milliseconds_are_typed_as_any_positive_number(text, ms):
    assert exposure.parse_ms(text) == ms


@pytest.mark.parametrize("text", ["", ".", "0", "-1", "abc", "nan", "inf"])
def test_anything_else_is_not_one_yet(text):
    assert exposure.parse_ms(text) is None


@pytest.mark.parametrize(
    "ms, text", [(1.0, "1"), (0.25, "0.25"), (31.25, "31.25"), (None, "")]
)
def test_shown_without_zeros_to_type_over(ms, text):
    assert exposure.ms_text(ms) == text


# ---------------------------------------------------------------- the camera


def a_camera(backend, own=None):
    """A Camera without opening anything: a capture that says its backend."""
    from marimapper.camera import Camera

    sent = []
    camera = Camera.__new__(Camera)
    camera.device = SimpleNamespace(
        getBackendName=lambda: backend,
        set=lambda prop, value: sent.append(value) or True,
    )
    camera.default_settings = SimpleNamespace(exposure=own)
    return camera, sent


def test_a_camera_is_told_its_driver_s_number():
    windows, sent_windows = a_camera("DSHOW")
    linux, sent_linux = a_camera("V4L2")

    assert windows.set_exposure_ms(1.0) is True
    assert linux.set_exposure_ms(1.0) is True

    assert sent_windows == [-10]
    assert sent_linux == [10]


def test_a_camera_that_can_t_be_told_says_so():
    mac, sent = a_camera("AVFOUNDATION")

    assert mac.set_exposure_ms(1.0) is False
    assert sent == []


def test_a_camera_says_its_own_exposure_in_milliseconds():
    camera, _sent = a_camera("DSHOW", own=-5.0)

    assert camera.own_exposure_ms() == 31.25
