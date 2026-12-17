"""sACN, checked against its standard: ANSI E1.31-2018."""

import logging
import socket
import time
from itertools import pairwise
from uuid import UUID

import pytest

from marimapper.backends import sacn
from marimapper.backends.backend_utils import settings_of


class Clock:
    """Moves only when told to, or slept on."""

    def __init__(self):
        self.now = 1000.0

    def perf_counter(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Socket:
    def __init__(self, clock):
        self.clock = clock
        self.sent = []  # (when, packet, address)
        self.down = False

    def sendto(self, packet, address):
        if self.down:
            raise OSError("the network is unreachable")
        self.sent.append((self.clock.now, bytes(packet), address))

    def setsockopt(self, *_):
        pass

    def close(self):
        pass


def settings(**changes) -> dict:
    """200 RGB LEDs: 170 in universe 1, 30 in universe 2."""
    return {
        "server": "",
        "led_type": "RGB",
        "fixture_count": 200,
        "base_universe": 1,
        "priority": 100,
        **changes,
    }


@pytest.fixture
def backend(monkeypatch):
    """Builds one that only sends when told to, on a clock of its own."""
    clock = Clock()
    monkeypatch.setattr(sacn, "time", clock)
    monkeypatch.setattr(sacn, "TURN_SECONDS", 3600)
    monkeypatch.setattr(sacn.socket, "socket", lambda *_: Socket(clock))
    built = []

    def build(**changes):
        built.append(sacn.Backend(**settings(**changes)))
        built[-1].clock = clock
        return built[-1]

    yield build
    for each in built:
        each.close()


def is_data(packet: bytes) -> bool:
    return packet[18:22] == b"\x00\x00\x00\x04"


def universe_of(packet: bytes) -> int:
    return int.from_bytes(packet[113:115])


def lit(packet: bytes) -> list:
    return [channel for channel, level in enumerate(packet[126:], start=1) if level]


def data_sent(backend) -> list:
    """(when, universe, packet) of each, leaving discovery out."""
    return [
        (when, universe_of(packet), packet)
        for when, packet, _address in backend.sock.sent
        if is_data(packet)
    ]


def run(backend, seconds: float) -> None:
    """A turn every 25 ms, as its thread would."""
    until = backend.clock.now + seconds
    while backend.clock.now < until:
        backend.clock.now += 0.025
        backend.take_turn()


# ------------------------------------------------------------------ packets


def test_a_data_packet_is_the_one_in_the_standard():
    """Appendix B, table B-13, but for what it's synchronized with: 0 here."""
    cid = UUID("ef07c8dd-0064-4401-a3a2-459ef8e6143e").bytes

    packet = sacn.data_packet(cid, universe=1, priority=100)

    assert len(packet) == 638
    assert packet[0:4] == bytes.fromhex("00100000")
    assert packet[4:16] == bytes.fromhex("4153432d45312e3137000000")
    assert packet[16:18] == bytes.fromhex("726e")
    assert packet[18:22] == bytes.fromhex("00000004")
    assert packet[22:38] == cid
    assert packet[38:40] == bytes.fromhex("7258")
    assert packet[40:44] == bytes.fromhex("00000002")
    assert packet[44:108] == b"Marimapper" + bytes(54)
    assert packet[108] == 100
    assert packet[109:111] == bytes(2), "not synchronized"
    assert packet[111:113] == bytes(2), "sequence number and options"
    assert packet[113:115] == bytes.fromhex("0001")
    assert packet[115:117] == bytes.fromhex("720b")
    assert packet[117:125] == bytes.fromhex("02a1000000010201")
    assert not any(packet[125:]), "start code 0, and every channel dark"


def test_a_discovery_packet_lists_the_universes_in_order():
    """Table 4-3."""
    packet = sacn.discovery_packet(bytes(16), range(7, 10))

    assert len(packet) == 120 + 2 * 3
    assert packet[16:18] == (0x7000 | 126 - 16).to_bytes(2)
    assert packet[18:22] == bytes.fromhex("00000008")
    assert packet[38:40] == (0x7000 | 126 - 38).to_bytes(2)
    assert packet[40:44] == bytes.fromhex("00000002")
    assert packet[44:112] == b"Marimapper" + bytes(58)
    assert packet[112:114] == (0x7000 | 126 - 112).to_bytes(2)
    assert packet[114:118] == bytes.fromhex("00000001")
    assert packet[118:120] == bytes([0, 0]), "page 0, and it's the last"
    assert packet[120:] == bytes.fromhex("000700080009")


# ------------------------------------------------------------------ LEDs


@pytest.mark.parametrize(
    "led_type, led_id, universe, channels",
    [
        ("RGB", 0, 1, [1, 2, 3]),
        ("RGB", 169, 1, [508, 509, 510]),
        ("RGB", 170, 2, [1, 2, 3]),
        ("RGBW", 127, 1, [509, 510, 511, 512]),
        ("RGBW", 128, 2, [1, 2, 3, 4]),
    ],
)
def test_an_led_is_all_of_its_channels(backend, led_type, led_id, universe, channels):
    one = backend(led_type=led_type)

    one.light(led_id)

    showing = {number: lit(packet) for _, number, packet in data_sent(one)}
    assert showing == {1: [], 2: [], universe: channels}


def test_only_one_led_is_ever_lit(backend):
    one = backend()
    showing = {}

    for led_id in (5, 6, 190, None, 190, 5):
        one.light(led_id)
        showing.update((number, lit(packet)) for _, number, packet in data_sent(one))
        wanted = [] if led_id is None else [3 * (led_id % 170) + c for c in (1, 2, 3)]
        assert sum(showing.values(), []) == wanted


def test_an_led_goes_out_before_one_in_another_universe_lights(backend):
    """Both were lit for up to 23 ms, if only the first's universe had to wait."""
    one = backend()
    for led_id in (5, 170, 6, 171):
        one.light(led_id)

    showing = {}
    for _, number, packet in data_sent(one):
        showing[number] = lit(packet)
        assert len(sum(showing.values(), [])) <= 3


def test_a_universe_whose_leds_have_not_changed_is_not_sent_again(backend):
    """6.6.2: only when its data changes."""
    one = backend()
    one.light(5)
    one.sock.sent.clear()

    one.light(6)

    assert [number for _, number, _ in data_sent(one)] == [1]


# ------------------------------------------------------------------ timing


def test_a_change_is_sent_three_times_more_then_every_second_or_so(backend):
    """6.6.2: three repeats, then one every 0.8 to 1 second."""
    one = backend()
    one.light(5)
    run(one, 5)

    for universe in (1, 2):
        times = [when for when, number, _ in data_sent(one) if number == universe]
        gaps = [later - earlier for earlier, later in pairwise(times)]
        assert all(gap < 0.1 for gap in gaps[:3])
        assert len(gaps) > 6
        assert all(0.8 <= gap <= 1 for gap in gaps[3:])


def test_a_universe_is_never_sent_faster_than_dmx_could(backend):
    """6.6.1. A change waits until it may be sent, rather than being left out."""
    one = backend()
    for led_id in range(100):
        one.light(led_id)
        one.clock.now += 0.001
        one.take_turn()

    sent = [(when, lit(p)) for when, number, p in data_sent(one) if number == 1]
    gaps = [later[0] - earlier[0] for earlier, later in pairwise(sent)]
    assert min(gaps) > 1 / 44.1
    assert [channels[0] // 3 for _, channels in sent] == list(range(100))


def test_each_universe_is_numbered_on_its_own(backend):
    """6.2.5: one more for every packet, whatever the others are up to."""
    one = backend()
    for led_id in [*range(150), None, 180] * 2:
        one.light(led_id)
    run(one, 3)

    for universe in (1, 2):
        numbers = [p[111] for _, number, p in data_sent(one) if number == universe]
        assert numbers == [count % 256 for count in range(len(numbers))]
    assert len(numbers) < len(data_sent(one)) / 2


def test_it_says_which_universes_it_sends_every_ten_seconds(backend):
    """4.3, on a universe of its own, even with the rest going to one address."""
    one = backend(server="192.168.1.50")
    one.light(0)
    run(one, 25)

    found = [(when, a) for when, p, a in one.sock.sent if not is_data(p)]
    assert [address for _, address in found] == [("239.255.250.214", 5568)] * 3
    assert found[1][0] - found[0][0] == pytest.approx(10, abs=0.1)


def test_controllers_are_told_when_it_stops(backend):
    """6.2.6: three packets each, with the bit that says so."""
    one = backend()
    one.light(0)
    before = len(data_sent(one))
    one.close()

    last = data_sent(one)[before:]
    assert sorted(number for _, number, _ in last) == [1, 1, 1, 2, 2, 2]
    assert all(packet[112] == 0x40 for _, _, packet in last)
    assert not any(p[112] for _, _, p in data_sent(one)[:before])


def test_closing_without_ever_lighting_sends_nothing(backend):
    one = backend()
    one.close()
    assert one.sock.sent == []


# ------------------------------------------------------------------ where to


def test_each_universe_has_a_multicast_address_of_its_own(backend):
    """9.3.1: the universe is its last two bytes."""
    one = backend(base_universe=255)
    one.light(0)
    assert {universe_of(p): a for _, p, a in one.sock.sent if is_data(p)} == {
        255: ("239.255.0.255", 5568),
        256: ("239.255.1.0", 5568),
    }


def test_a_server_gets_every_universe_itself(backend):
    one = backend(server=" 192.168.1.50 ")
    one.light(0)
    assert {a for _, p, a in one.sock.sent if is_data(p)} == {("192.168.1.50", 5568)}


def test_it_may_send_to_a_broadcast_address():
    """macOS and Linux refuse to unless the socket asks for it."""
    one = sacn.Backend(**settings(server="255.255.255.255"))
    try:
        assert one.sock.getsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST)
    finally:
        one.close()


# ------------------------------------------------------------------ settings


def test_it_starts_as_the_standard_does_and_explains_every_setting():
    defaults = {each.name: each.default for each in settings_of(sacn.Backend)}
    assert defaults["priority"] == 100
    assert defaults["base_universe"] == 1
    assert all(each.hint for each in settings_of(sacn.Backend))
    sacn.Backend(**defaults).close()


@pytest.mark.parametrize(
    "changes, reason",
    [
        ({"base_universe": 0}, "Base universe is 0, which is outside 1 to 63999"),
        ({"base_universe": 64000}, "which is outside 1 to 63999"),
        ({"base_universe": 63999}, "past sACN's last, 63999"),
        ({"fixture_count": 512 * 170 + 1}, "need 513 universes, and it can send 512"),
        ({"priority": 201}, "Priority is 201, which is outside 0 to 200"),
        ({"priority": -1}, "Priority is -1"),
        ({"priority": "high"}, "Priority is not a number"),
        ({"fixture_count": 0}, "Total fixture count is 0"),
        ({"server": "bananas.invalid"}, "Server is bananas.invalid, which is not"),
    ],
)
def test_settings_that_cannot_work_are_refused_on_connect(changes, reason):
    with pytest.raises(RuntimeError, match=reason):
        sacn.Backend(**settings(**changes))


def test_an_led_past_the_last_is_refused(backend):
    with pytest.raises(IndexError):
        backend().light(200)


# ------------------------------------------------------------------ for real


def test_a_change_that_could_not_be_sent_is_sent_again_soon(backend):
    one = backend()
    one.light(5)
    one.sock.sent.clear()

    one.sock.down = True
    with pytest.raises(OSError):
        one.light(6)
    one.sock.down = False
    run(one, 0.1)

    assert lit(data_sent(one)[0][2]) == [19, 20, 21]


def test_its_thread_keeps_sending_through_a_dead_link(monkeypatch, caplog):
    """Over a real socket, on this computer, in real time."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as controller:
        controller.bind(("127.0.0.1", 0))
        controller.settimeout(5)
        monkeypatch.setattr(sacn, "PORT", controller.getsockname()[1])
        monkeypatch.setattr(sacn, "KEEP_ALIVE_SECONDS", 0.05)
        one = sacn.Backend(**settings(server="127.0.0.1", fixture_count=100))
        try:
            one.light(5)
            for _ in range(6):  # light() sends only the first
                assert lit(controller.recv(1024)) == [16, 17, 18]

            with monkeypatch.context() as unplugged, caplog.at_level(logging.WARNING):
                unplugged.setattr(sacn.Universe, "send", unreachable)
                time.sleep(0.4)
            assert caplog.text.count("could not send sACN") == 1

            one.light(6)
            while lit(controller.recv(1024)) != [19, 20, 21]:
                pass
        finally:
            one.close()


def unreachable(_universe, _sock):
    raise OSError("the network is unreachable")
