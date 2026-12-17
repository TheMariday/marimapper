"""The Zenoh backend against a real receiver, on this machine only."""

import json
import socket
import struct
import time

import pytest
import zenoh

from marimapper.backends import zenoh as zenoh_backend

# not the default: a test shouldn't light anything that's really on the network
KEY = "marimapper-test/led"


class Receiver:
    def __init__(self, knows: list = ()):
        with socket.create_server(("127.0.0.1", 0)) as taken:
            port = taken.getsockname()[1]  # free once it is closed
        self.address = f"127.0.0.1:{port}"
        self.received = []
        config = zenoh.Config()
        config.insert_json5("listen/endpoints", json.dumps([f"tcp/{self.address}"]))
        config.insert_json5("connect/endpoints", json.dumps(list(knows)))
        config.insert_json5("scouting/multicast/enabled", "false")
        self.session = zenoh.open(config)
        self.session.declare_subscriber(
            KEY, lambda sample: self.received.append(sample.payload.to_bytes())
        )

    def wait_for(self, count: int) -> list:
        wait_until(lambda: len(self.received) >= count)
        return [struct.unpack("<i", message)[0] for message in self.received]

    def close(self):
        self.session.close()


def wait_until(done, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < deadline, "it never happened"
        time.sleep(0.01)


@pytest.fixture
def receiver():
    made = Receiver()
    yield made
    made.close()


@pytest.fixture
def backend(receiver):
    made = zenoh_backend.Backend(receiver.address, KEY)
    yield made
    made.close()


def test_each_led_is_sent_as_its_number_and_none_as_minus_one(receiver, backend):
    """0 would light LED 0, rather than put them all out."""
    for led_id in (0, 6399, None, None):
        backend.light(led_id)

    assert receiver.wait_for(4) == [0, 6399, -1, -1]
    assert receiver.received[1] == bytes([0xFF, 0x18, 0, 0]), "little-endian"


def test_connecting_lights_nothing(receiver, backend):
    """Until Marimapper lights one, whatever it's showing is left running."""
    backend.light(7)

    assert receiver.wait_for(1) == [7]


def test_the_last_led_sent_before_closing_still_arrives(receiver):
    backend = zenoh_backend.Backend(receiver.address, KEY)
    for led_id in range(200):
        backend.light(led_id)
    backend.close()

    assert receiver.wait_for(200) == list(range(200))


def test_a_receiver_that_is_not_there_is_said_so(monkeypatch):
    monkeypatch.setattr(zenoh_backend, "FIND_SECONDS", 0.1)

    with pytest.raises(ConnectionError, match=KEY):
        zenoh_backend.Backend("", KEY)


def test_a_receiver_that_goes_away_is_said_so(receiver, backend):
    """Publishing to nobody isn't an error: every LED would just go unseen."""
    receiver.close()
    wait_until(lambda: not backend.has_receiver())

    with pytest.raises(ConnectionError, match=KEY):
        backend.light(0)


def test_a_server_is_the_only_one_sent_to(receiver):
    """One that the server knows was found through it, and lit the same LED."""
    other = Receiver(knows=[f"tcp/{receiver.address}"])
    wait_until(lambda: list(receiver.session.info.peers_zid()))
    backend = zenoh_backend.Backend(receiver.address, KEY)
    try:
        time.sleep(1)  # for the other to be found, if it's going to be
        backend.light(3)

        assert receiver.wait_for(1) == [3]
        assert len(list(backend.session.info.peers_zid())) == 1
        assert other.received == []
    finally:
        backend.close()
        other.close()


def test_a_server_with_nothing_there_is_named(monkeypatch):
    """Whatever else is on the network isn't used instead."""
    monkeypatch.setattr(zenoh_backend, "FIND_SECONDS", 0.1)

    with pytest.raises(ConnectionError, match="at nosuch.invalid is subscribed"):
        zenoh_backend.Backend("nosuch.invalid", KEY)


@pytest.mark.parametrize(
    "server, found",
    [
        ("192.168.1.20", "tcp/192.168.1.20:7447"),
        ("suit.local:7448", "tcp/suit.local:7448"),
        ("udp/192.168.1.20:7447", "udp/192.168.1.20:7447"),
        ("fd00::20", "tcp/[fd00::20]:7447"),
        ("[fd00::20]", "tcp/[fd00::20]:7447"),
        ("[fd00::20]:7448", "tcp/[fd00::20]:7448"),
    ],
)
def test_a_server_needs_only_its_address(server, found):
    assert zenoh_backend.endpoint(server) == found


@pytest.mark.parametrize("key", ["", "/led", "led//id", "led#1"])
def test_a_key_zenoh_would_not_take_is_refused(key):
    with pytest.raises(RuntimeError, match="not a Zenoh key"):
        zenoh_backend.Backend("", key)


@pytest.mark.parametrize("server", ["/", "http://192.168.1.20"])
def test_a_server_that_is_not_an_address_is_refused(server):
    with pytest.raises(RuntimeError, match=f"Server is {server}, which"):
        zenoh_backend.Backend(server, KEY)
