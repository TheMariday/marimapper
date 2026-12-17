"""The LED drivers against stand-ins for their hardware."""

import logging
import socket
import struct
import time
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
    """Sends into a list, and only when light() does: never by itself."""
    monkeypatch.setattr(socket, "socket", Socket)
    monkeypatch.setattr(artnet_backend, "ROUND_SECONDS", 3600)
    built = []

    def build(**changes):
        settings = dict(
            fixture_count=400,
            base_universe=0,
            channels_per_fixture="RGB",
            server="255.255.255.255",
            broadcast=False,
        )
        settings.update(changes)
        built.append(artnet_backend.Backend(**settings))
        return built[-1]

    yield build
    for backend in built:
        backend.close()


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


def rounds(sent) -> list:
    """{universe: channels} of each round, which an ArtSync ends."""
    found, frame = [], {}
    for packet, _address in sent:
        if packet[8:10] == b"\x00\x52":
            found.append(frame)
            frame = {}
        else:
            universe, channels = dmx(packet)
            frame[universe] = channels
    assert not frame, "every round is ended"
    return found


def lit(frame: dict) -> dict:
    """{universe: channels that aren't 0}."""
    return {
        universe: [channel for channel, level in enumerate(channels) if level]
        for universe, channels in frame.items()
        if any(channels)
    }


def test_rgb_fixtures_are_170_to_a_universe_and_never_split(artnet):
    backend = artnet(base_universe=2)

    for led_id in (169, 170, 399):
        backend.light(led_id)

    assert [lit(frame) for frame in rounds(backend.sock.sent)] == [
        {2: [507, 508, 509]},
        {3: [0, 1, 2]},
        {4: [177, 178, 179]},
    ]


def test_every_universe_is_in_every_round(artnet):
    """A PixLite waits for any that are missing, which shows as jitter."""
    backend = artnet()

    for led_id in (0, 399, None):
        backend.light(led_id)

    assert [set(frame) for frame in rounds(backend.sock.sent)] == [{0, 1, 2}] * 3


def test_only_one_fixture_is_ever_lit(artnet):
    backend = artnet()

    for led_id in (5, 6, None, None, 300, 300):
        backend.light(led_id)

    assert [lit(frame) for frame in rounds(backend.sock.sent)] == [
        {0: [15, 16, 17]},
        {0: [18, 19, 20]},
        {},
        {},
        {1: [390, 391, 392]},
        {1: [390, 391, 392]},
    ]


def test_rounds_are_numbered_1_to_255_whatever_their_size(artnet):
    """0 says there is no order. One number for each packet would go up by
    256 in a round of that many universes: no different from the last."""
    backend = artnet()

    for _ in range(257):
        backend.light(0)

    numbers = [p[12] for p, _ in backend.sock.sent if p[8:10] == b"\x00\x50"]
    assert numbers[::3] == [*range(1, 256), 1, 2]
    assert numbers[::3] == numbers[1::3] == numbers[2::3]


@pytest.fixture
def device(monkeypatch):
    """One that really listens, on this computer, and a backend sending to it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        monkeypatch.setattr(artnet_backend.Backend, "UDP_PORT", port)
        backend = artnet_backend.Backend("127.0.0.1", False, "RGB", 200, 0)

        def received(seconds: float) -> list:
            """The packets of the next `seconds`, to the end of a round."""
            until = time.monotonic() + seconds
            packets = []
            while (left := until - time.monotonic()) > 0:
                sock.settimeout(left)
                try:
                    packets.append(sock.recvfrom(2048))
                except TimeoutError:
                    break
            while packets and packets[-1][0][8:10] != b"\x00\x52":
                packets.pop()
            return packets

        yield backend, received
        backend.close()


def test_it_keeps_sending_from_the_first_led_until_it_is_closed(device):
    """Devices go dark, or back to another show, without a constant stream."""
    backend, received = device
    assert received(0.2) == [], "another show is left running until then"

    backend.light(180)
    frames = rounds(received(0.5))
    # light() sends only the first. Not how many: a busy computer sends fewer
    assert len(frames) > 2
    assert all(lit(frame) == {1: [30, 31, 32]} for frame in frames)

    backend.close()
    received(0.1)  # whatever was on its way
    assert received(0.2) == []


def test_changing_an_led_does_not_wait_for_the_next_round(artnet):
    """It took a quarter of a second, twice for each LED of a scan."""
    backend = artnet()

    start = time.monotonic()
    for led_id in range(20):
        backend.light(led_id)
    assert time.monotonic() - start < 1
    assert len(rounds(backend.sock.sent)) == 20


def test_the_stream_skips_a_turn_when_an_led_has_just_changed(artnet):
    """Both came to 62 rounds a second in a fast scan: DMX can't do over 44."""
    backend = artnet()

    def sent_by(what, *args) -> int:
        backend.sock.sent.clear()
        what(*args)
        return len(rounds(backend.sock.sent))

    assert sent_by(backend.light, 0) == 1
    assert sent_by(backend.take_turn) == 0
    assert sent_by(backend.take_turn) == 1, "only the one turn"
    assert sent_by(backend.light, None) == 1, "a change is never skipped"


def test_a_change_that_could_not_be_sent_is_sent_by_the_next_turn(artnet):
    backend = artnet()
    send = backend.send_packet

    def unplugged(_packet):
        raise OSError("the network is unreachable")

    backend.send_packet = unplugged
    with pytest.raises(OSError):
        backend.light(2)

    backend.send_packet = send
    backend.take_turn()
    assert lit(rounds(backend.sock.sent)[-1]) == {0: [6, 7, 8]}


def test_a_link_that_goes_down_is_logged_once_and_picked_up_again(device, caplog):
    backend, received = device
    backend.light(1)
    send = backend.send_packet

    def unplugged(_packet):
        raise OSError("the network is unreachable")

    backend.send_packet = unplugged
    with caplog.at_level(logging.WARNING):
        time.sleep(0.3)
    assert caplog.text.count("could not send Art-Net") == 1
    with pytest.raises(OSError, match="unreachable"):
        backend.light(2)  # whoever asks for an LED is told

    backend.send_packet = send
    assert lit(rounds(received(0.3))[-1]) == {0: [6, 7, 8]}


def test_closing_without_ever_lighting_is_fine(artnet):
    artnet().close()


def test_a_fixture_past_the_last_is_not_lit(artnet):
    with pytest.raises(IndexError):
        artnet(fixture_count=10).light(10)


@pytest.mark.parametrize("server", ["", "  "])
def test_a_blank_address_is_refused(artnet, server):
    with pytest.raises(RuntimeError, match="Server is blank"):
        artnet(server=server)


@pytest.mark.parametrize("server", ["bananas.invalid", "10.0.0.5.6", "a..b"])
def test_an_address_there_is_no_such_thing_as_is_refused(artnet, server):
    """On Connect, rather than by the first LED."""
    with pytest.raises(RuntimeError, match="Server is .*, which is not"):
        artnet(server=server)


def test_spaces_around_an_address_are_ignored(artnet):
    backend = artnet(server=" 192.168.1.255 ")
    backend.light(0)
    assert backend.sock.sent[0][1] == ("192.168.1.255", 6454)


def test_no_fixtures_at_all_is_refused(artnet):
    with pytest.raises(
        RuntimeError, match="Total fixture count is 0, which is outside 1"
    ):
        artnet(fixture_count=0)


def test_an_rgbw_led_has_four_channels_and_128_fit_a_universe(artnet):
    backend = artnet(channels_per_fixture="RGBW")
    for led_id in (1, 127, 128):
        backend.light(led_id)

    assert [lit(frame) for frame in rounds(backend.sock.sent)] == [
        {0: [4, 5, 6, 7]},
        {0: [508, 509, 510, 511]},
        {1: [0, 1, 2, 3]},
    ]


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
