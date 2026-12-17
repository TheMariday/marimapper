"""The LED drivers against stand-ins for their hardware."""

import socket
import struct
from pathlib import Path

import pytest

from marimapper.backends import artnet as artnet_backend
from marimapper.backends import wled as wled_backend

# ---------------------------------------------------------------- ArtNet


class Socket:
    """Records options and packets instead of sending them."""

    def __init__(self, *_args):
        self.options = {}
        self.sent = []

    def setsockopt(self, _level, option, value):
        self.options[option] = value

    def sendto(self, packet, address):
        if address[0].endswith(".255") and not self.options.get(socket.SO_BROADCAST):
            raise PermissionError("broadcast refused")  # as the OS does
        self.sent.append((bytes(packet), address))

    def close(self):
        pass


@pytest.fixture
def artnet(monkeypatch):
    monkeypatch.setattr(socket, "socket", Socket)
    monkeypatch.setattr(artnet_backend, "sleep", lambda _seconds: None)

    def build(**changes):
        settings = dict(
            fixture_count=400,
            base_universe=0,
            channels_per_fixture=3,
            server="255.255.255.255",
            broadcast=False,
        )
        settings.update(changes)
        return artnet_backend.Backend(**settings)

    return build


def dmx(packet: bytes):
    """(universe, channels) of an ArtDMX packet."""
    universe = struct.unpack("<H", packet[14:16])[0]
    length = struct.unpack(">H", packet[16:18])[0]
    return universe, packet[18 : 18 + length]


def test_the_default_settings_can_send(artnet):
    """255.255.255.255 with Broadcast unticked refused every packet."""
    backend = artnet()

    backend.light(0)

    assert backend.sock.sent


def test_a_unicast_address_is_not_made_a_broadcast(artnet):
    backend = artnet(server="192.168.1.20")

    assert socket.SO_BROADCAST not in backend.sock.options


def test_rgb_fixtures_are_170_to_a_universe_and_never_split(artnet):
    backend = artnet(base_universe=2)

    backend.light(170)
    first = {dmx(packet)[0] for packet, _ in backend.sock.sent[:-1]}
    assert first == {2, 3, 4}, "every universe goes dark the first time"
    backend.sock.sent.clear()
    backend.light(170)

    dmx_packets = [dmx(packet) for packet, _ in backend.sock.sent[:-1]]
    assert {universe for universe, _ in dmx_packets} == {3}, "then only its universe"
    _, channels = dmx_packets[0]
    assert list(channels[:3]) == [255, 255, 255]
    assert not any(channels[3:])


def test_a_fixture_past_the_last_is_not_lit(artnet):
    with pytest.raises(IndexError):
        artnet(fixture_count=10).light(10)


@pytest.mark.parametrize("channels", [0, 513])
def test_channels_per_fixture_must_fit_a_universe(artnet, channels):
    with pytest.raises(RuntimeError, match="Channels per fixture"):
        artnet(channels_per_fixture=channels)


def test_universes_past_art_nets_last_are_refused(artnet):
    with pytest.raises(RuntimeError, match="past Art-Net's last"):
        artnet(base_universe=0x7FFF, fixture_count=1000)


# ------------------------------------------------------------------ WLED


@pytest.mark.parametrize(
    "address", ["4.3.2.1", "wled.local", "192.168.1.20:8080", "http://wled.local/"]
)
def test_wled_takes_an_address_or_a_name(address):
    assert wled_backend.base_url(address).startswith("http://")


@pytest.mark.parametrize("address", ["bananas", "", "a b.local", "wled.local/../x"])
def test_wled_refuses_what_is_not_an_address(address):
    with pytest.raises(RuntimeError):
        wled_backend.base_url(address)


class Recording:
    """A requests.Session that answers 200 and writes down what it was asked."""

    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(("get", url, None, kwargs))
        return self.ok()

    def post(self, url, json=None, **kwargs):
        self.calls.append(("post", url, json, kwargs))
        return self.ok()

    def close(self):
        pass

    @staticmethod
    def ok():
        class Ok:
            status_code = 200

            def json(self):
                return {"leds": {"count": 300}}

        return Ok()


@pytest.fixture
def wled(monkeypatch):
    import requests

    monkeypatch.setattr(requests, "Session", Recording)
    return wled_backend.Backend("4.3.2.1")


def test_wled_puts_every_led_out_in_one_request(wled):
    """It was one request per LED: hundreds before the first scan."""
    assert [kind for kind, *_ in wled.session.calls] == ["get", "post"]


def test_wled_never_waits_for_good(wled):
    wled.light(5)
    wled.light(None)

    assert all(kwargs.get("timeout") for *_, kwargs in wled.session.calls)


# ------------------------------------------------------------------ WLED, several controllers


class Strips(Recording):
    """Two controllers: a.local drives 100 LEDs, b.local 50."""

    def get(self, url, **kwargs):
        self.calls.append(("get", url, None, kwargs))
        count = 100 if "//a.local/" in url else 50

        class Ok:
            status_code = 200

            def json(self):
                return {"leds": {"count": count}}

        return Ok()


@pytest.fixture
def two_wleds(monkeypatch):
    import requests

    monkeypatch.setattr(requests, "Session", Strips)
    backend = wled_backend.Backend("a.local, b.local")
    backend.session.calls.clear()
    return backend


def posts(backend):
    return [
        (url, json) for kind, url, json, _ in backend.session.calls if kind == "post"
    ]


def test_wled_splits_the_server_box_by_commas():
    assert wled_backend.addresses("4.3.2.1") == ["4.3.2.1"]
    assert wled_backend.addresses(" a.local, b.local ,") == ["a.local", "b.local"]


def test_wled_refuses_a_bad_address_among_several(monkeypatch):
    import requests

    monkeypatch.setattr(requests, "Session", Strips)
    with pytest.raises(RuntimeError):
        wled_backend.Backend("a.local, bananas")


def test_several_wleds_are_one_strip(two_wleds):
    assert two_wleds.led_count == 150
    assert [c.first for c in two_wleds.controllers] == [0, 100]


def test_several_wleds_each_put_out_their_own_leds(monkeypatch):
    import requests

    monkeypatch.setattr(requests, "Session", Strips)
    backend = wled_backend.Backend("a.local, b.local")
    resets = posts(backend)
    assert [url for url, _ in resets] == [
        "http://a.local/json/state",
        "http://b.local/json/state",
    ]
    assert [json["seg"][0]["stop"] for _, json in resets] == [100, 50]


def test_an_led_on_the_second_wled_is_counted_from_its_start(two_wleds):
    two_wleds.light(120)
    assert posts(two_wleds) == [
        ("http://b.local/json/state", {"seg": {"i": [20, "FFFFFF"]}})
    ]


def test_moving_to_another_wled_puts_the_old_led_out_there(two_wleds):
    two_wleds.light(99)
    two_wleds.session.calls.clear()
    two_wleds.light(100)
    assert posts(two_wleds) == [
        ("http://a.local/json/state", {"seg": {"i": [99, "000000"]}}),
        ("http://b.local/json/state", {"seg": {"i": [0, "FFFFFF"]}}),
    ]


def test_moving_along_one_wled_is_still_one_request(two_wleds):
    two_wleds.light(10)
    two_wleds.session.calls.clear()
    two_wleds.light(11)
    assert posts(two_wleds) == [
        ("http://a.local/json/state", {"seg": {"i": [10, "000000", 11, "FFFFFF"]}})
    ]


def test_one_wled_asks_exactly_as_before(wled):
    wled.session.calls.clear()
    wled.light(5)
    wled.light(6)
    wled.light(None)
    assert [json for _, json in posts(wled)] == [
        {"seg": {"i": [5, "FFFFFF"]}},
        {"seg": {"i": [5, "000000", 6, "FFFFFF"]}},
        {"seg": {"i": [6, "000000"]}},
    ]


# ------------------------------------------------------------------ FCMega


def test_an_fcmega_that_stops_answering_says_so(monkeypatch):
    from marimapper.backends import fcmega

    class Silent:
        is_open = True

        def __init__(self, *_args, **_kwargs):
            pass

        def write(self, _data):
            pass

        def read(self, _count):
            return b""  # the timeout passed

        def close(self):
            self.is_open = False

    monkeypatch.setattr(fcmega.serial, "Serial", Silent)

    with pytest.raises(ConnectionError, match="stopped answering"):
        fcmega.FCMega(port="COM3").update()


def test_an_fcmega_that_fell_over_fails_the_next_led(monkeypatch):
    from marimapper.backends import fcmega

    class Unplugged:
        def set_pixels(self, _pixels):
            raise ConnectionError("unplugged")

        def update(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(fcmega, "FCMega", Unplugged)
    backend = fcmega.Backend()
    backend.update_thread.join(timeout=5)

    with pytest.raises(ConnectionError, match="unplugged"):
        backend.light(0)
    backend.close()


# ------------------------------------------------------------------ custom


def test_a_custom_driver_named_twice_is_offered_once(tmp_path, monkeypatch):
    from marimapper.backends import backend_utils

    monkeypatch.setattr(backend_utils, "BACKENDS", backend_utils.BACKENDS)
    monkeypatch.setattr(backend_utils, "BY_NAME", backend_utils.BY_NAME)
    driver = Path(tmp_path, "mine.py")
    driver.write_text("class Backend:\n    def set_led(self, led, on):\n        pass\n")

    backend_utils.use_custom_backend(driver)
    backend_utils.use_custom_backend(driver)

    assert [spec.name for spec in backend_utils.BACKENDS].count("mine") == 1
