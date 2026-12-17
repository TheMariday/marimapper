import json
import select
import socket
import struct
import pytest
import tempfile
from pathlib import Path
from types import SimpleNamespace


def test_basic_usage():

    temp_backend_file = tempfile.NamedTemporaryFile(delete=False, suffix=".py")
    temp_backend_file.write(b"""
class Backend:

    def __init__(self):
        pass

    def set_led(self, led_index, on):
        pass
""")
    from marimapper.backends.backend_utils import load_custom_backend

    temp_backend_file.close()
    backend = load_custom_backend(Path(temp_backend_file.name))

    backend.set_led(0, True)


def test_invalid_backend_due_to_missing_function():
    temp_backend_file = tempfile.NamedTemporaryFile(delete=False, suffix=".py")
    temp_backend_file.write(b"""
class Backend:

        def __init__(self):
            pass

        def set_leds(self, led_index, on): # Should be set_led()
            pass
    """)
    temp_backend_file.close()

    from marimapper.backends.backend_utils import load_custom_backend

    with pytest.raises(RuntimeError, match="set_led"):
        load_custom_backend(Path(temp_backend_file.name))


def test_set_led_is_all_a_backend_needs():
    temp_backend_file = tempfile.NamedTemporaryFile(delete=False, suffix=".py")
    temp_backend_file.write(b"""
class Backend:
    def set_led(self, led_index, on):
        pass
""")
    temp_backend_file.close()

    from marimapper.backends.backend_utils import load_custom_backend

    backend = load_custom_backend(Path(temp_backend_file.name))

    assert backend is not None


def test_invalid_backend_due_to_missing_function_arguments():
    temp_backend_file = tempfile.NamedTemporaryFile(delete=False, suffix=".py")
    temp_backend_file.write(b"""
class Backend:

        def __init__(self):
            pass

        def set_led(self, led_index): # this is missing the on parameter
            pass
    """)
    temp_backend_file.close()

    from marimapper.backends.backend_utils import load_custom_backend

    with pytest.raises(RuntimeError):
        load_custom_backend(Path(temp_backend_file.name))


class OpcServer:
    """A pretend fcserver on a free local port, keeping every byte it is sent."""

    def __init__(self):
        import socket
        import threading

        self.listening = socket.create_server(("127.0.0.1", 0))
        self.address = "127.0.0.1:%d" % self.listening.getsockname()[1]
        self.received = bytearray()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        connection, _ = self.listening.accept()
        with connection:
            while chunk := connection.recv(65536):
                self.received += chunk

    def close(self):
        self.listening.close()


def test_fadecandy_sends_open_pixel_control_frames():
    import time

    from marimapper.backends import fadecandy

    server = OpcServer()
    try:
        backend = fadecandy.Backend(server.address, 2)
        backend.light(1)
        backend.close()
        server.thread.join(timeout=5)
    finally:
        server.close()
    time.sleep(0)

    dark = bytes([0, 0, 0, 6]) + bytes(6)
    lit = bytes([0, 0, 0, 6]) + bytes(3) + bytes([255, 255, 255])
    # dark on connecting, then the LED lit, sent twice
    assert bytes(server.received) == dark + lit + lit
    assert backend.led_count == 2


def test_fadecandy_counts_64_leds_unless_told():
    from marimapper.backends import fadecandy

    server = OpcServer()
    try:
        assert fadecandy.Backend(server.address).led_count == 64
    finally:
        server.close()


def test_a_fadecandy_server_that_is_not_there_is_said_so():
    import socket

    from marimapper.backends import fadecandy

    with socket.create_server(("127.0.0.1", 0)) as taken:
        free = taken.getsockname()[1]  # nothing listens once it is closed

    with pytest.raises(ConnectionError, match="fcserver"):
        fadecandy.Backend(f"127.0.0.1:{free}")


@pytest.mark.parametrize("address", ["localhost", ":7890", "localhost:port"])
def test_a_fadecandy_address_needs_a_host_and_a_port(address):
    from marimapper.backends import fadecandy

    with pytest.raises(RuntimeError, match="host:port"):
        fadecandy.Backend(address)


def test_a_fadecandy_count_nobody_could_have_is_refused():
    from marimapper.backends import fadecandy

    with pytest.raises(RuntimeError, match="LEDs"):
        fadecandy.Backend("localhost:7890", 0)


def test_wled(monkeypatch):

    import requests

    def return_response_patch(*arg, **kwargs):
        class ResponsePatch:
            status_code = 200

            def json(self):
                return {"leds": {"count": 1}}

        return ResponsePatch()

    monkeypatch.setattr(requests.Session, "post", return_response_patch)
    monkeypatch.setattr(requests.Session, "get", return_response_patch)

    from marimapper.backends import wled

    wled.Backend("1.2.3.4")

    with pytest.raises(RuntimeError):
        wled.Backend("bananas")


def test_wled_keeps_one_connection_for_every_led(monkeypatch):
    """A new connection per LED was a round trip twice over, every LED."""
    import requests

    sessions = []

    class Recording(requests.Session):
        def __init__(self):
            super().__init__()
            sessions.append(self)
            self.calls = 0

        def request(self, *args, **kwargs):
            self.calls += 1

            class Ok:
                status_code = 200

                def json(self):
                    return {"leds": {"count": 3}}

            return Ok()

    monkeypatch.setattr(requests, "Session", Recording)
    from marimapper.backends import wled

    driver = wled.Backend("1.2.3.4")
    driver.light(0)
    driver.light(None)
    driver.close()

    assert len(sessions) == 1
    assert sessions[0].calls > 2


def test_fcmega(monkeypatch):

    import serial.tools.list_ports

    class SerialPatch:
        def __init__(self, _, **_settings):
            self.is_open = True

        def write(self, _):
            pass

        def read(self, _):
            return b"1"

        def close(self):
            self.is_open = False

    def comports_patch():
        class ComportPatch:
            serial_number = "FCM000"
            name = "10"
            device = "10"  # what is opened: the path, on Windows the same as the name

        return [ComportPatch()]

    monkeypatch.setattr(serial, "Serial", SerialPatch)
    monkeypatch.setattr(serial.tools.list_ports, "comports", comports_patch)

    from marimapper.backends import fcmega

    backend = fcmega.Backend()
    try:
        assert len(backend.leds) == fcmega.LED_COUNT == 24 * 400
    finally:
        # it writes to the serial port from its own thread, and monkeypatch
        # puts the real serial back the moment this test ends. Leaving it
        # running corrupts the heap somewhere in a later test.
        backend.close()

    assert not backend.update_thread.is_alive(), "the update thread outlived it"
    assert not backend.fc_mega.serial.is_open, "it is still holding the port"


def test_fcmega_opens_the_port_by_the_path_linux_gives_it(monkeypatch):
    import serial
    import serial.tools.list_ports
    from serial.tools.list_ports_common import ListPortInfo

    opened = []

    class SerialPatch:
        def __init__(self, port, **_settings):
            opened.append(port)
            self.is_open = True

        def close(self):
            self.is_open = False

    def comports_patch():
        port = ListPortInfo("/dev/ttyACM0", skip_link_detection=True)
        port.serial_number = "FCM000"
        return [port]

    monkeypatch.setattr(serial, "Serial", SerialPatch)
    monkeypatch.setattr(serial.tools.list_ports, "comports", comports_patch)

    from marimapper.backends.fcmega import FCMega

    FCMega()

    assert opened == ["/dev/ttyACM0"]


# --------------------------------- every driver can be built from its own spec


def test_every_backend_builds_from_its_declared_settings():
    """Each used to describe itself twice, and fadecandy's two disagreed:
    it asked for --server and then read args.uri, so it could never start."""
    from marimapper.backends.backend_utils import BACKENDS

    from inspect import signature

    for spec in BACKENDS:
        factory = spec.factory({s.name: s.default for s in spec.settings})
        assert callable(factory), spec.name
        # each setting is handed to __init__ by its name, so it has to have one
        signature(factory.func).bind(*factory.args, **factory.keywords)


def test_the_dropdown_offers_every_backend():
    from marimapper.backends.backend_utils import BACKENDS
    from marimapper.ui.backends import names

    assert names() == [spec.name for spec in BACKENDS]
    assert len(names()) == 5, "the drivers that need no file beyond their own"


def test_a_custom_driver_is_offered_under_its_own_filename():
    """So a project records which driver it was scanned with, not "Custom"."""
    from marimapper.backends import backend_utils
    from marimapper.ui.backends import names

    before = backend_utils.BACKENDS
    try:
        offered = backend_utils.use_custom_backend("/tmp/ceiling_rig.py")

        assert offered == "ceiling_rig"
        assert names()[0] == "ceiling_rig"
        from marimapper.ui.state import MMState

        assert MMState().backend == "", "offered, not chosen"
    finally:
        backend_utils.BACKENDS = before
        backend_utils.BY_NAME = {s.name: s for s in before}


def test_a_custom_driver_needs_nothing_typed_into_the_ui():
    """Its file came from the command line, so there is nothing left to ask."""
    from marimapper.backends import backend_utils

    before = backend_utils.BACKENDS
    try:
        backend_utils.use_custom_backend("/tmp/ceiling_rig.py")
        spec = backend_utils.BY_NAME["ceiling_rig"]

        assert spec.settings == ()
    finally:
        backend_utils.BACKENDS = before
        backend_utils.BY_NAME = {s.name: s for s in before}


def test_without_a_file_there_is_no_custom_driver():
    """Nothing in the UI can name one, so an entry with no file is a trap."""
    from marimapper.ui.backends import names

    assert "Custom" not in names()


# ------------------------------------- putting a driver down when it is done


class Holder:
    """A driver that is holding something, the way FCMega holds a port."""

    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class Simple:
    """A driver that is not. Most of them: a socket the OS tidies up."""


def test_a_driver_that_can_be_closed_is():
    from marimapper.workers.backend_loop import backend_close

    driver = Holder()

    assert backend_close(driver) is True
    assert driver.closed


def test_a_driver_that_cannot_be_closed_is_left_alone():
    """Optional: most drivers have nothing to put down."""
    from marimapper.workers.backend_loop import backend_close

    assert backend_close(Simple()) is False


def test_a_close_that_fails_is_not_mistaken_for_no_close():
    from marimapper.workers.backend_loop import backend_close

    class Faulty(Simple):
        def close(self):
            raise AttributeError("'Faulty' object has no attribute 'prot'")

    with pytest.raises(AttributeError, match="prot"):
        backend_close(Faulty())


def test_the_loop_puts_its_driver_down_when_it_stops():
    """Switching backends used to leave the old one running forever."""
    from marimapper.workers.backend_loop import BackendLoop

    driver = Holder()
    loop = BackendLoop(driver)
    loop.start()
    loop.stop()
    loop.join(timeout=10)

    assert not loop.is_alive()
    assert driver.closed, "the driver was dropped rather than closed"


# ------------------------------------------------ a map, for a driver that takes one


class TakesAMap:
    def __init__(self, fails=None):
        self.uploaded = []
        self.fails = fails

    def set_led(self, led_id, on):
        pass

    def upload_map(self, positions):
        if self.fails:
            raise RuntimeError(self.fails)
        self.uploaded.append(positions)


def test_the_loop_knows_what_its_driver_offers():
    from marimapper.workers.backend_loop import BackendLoop

    assert BackendLoop(TakesAMap()).offers("upload_map")
    assert not BackendLoop(Simple()).offers("upload_map")


def a_running_loop(driver):
    from marimapper.workers.backend_loop import BackendLoop

    loop = BackendLoop(driver)
    loop.start()
    return loop


def test_an_upload_has_reached_the_driver_by_the_time_it_returns():
    driver = TakesAMap()
    loop = a_running_loop(driver)
    try:
        loop.upload_map({0: (1.0, 2.0, 3.0)})

        assert driver.uploaded == [{0: (1.0, 2.0, 3.0)}]
    finally:
        loop.stop()
        loop.join(timeout=10)


def test_an_upload_the_controller_refuses_raises_its_reason():
    from marimapper.workers.backend_loop import BackendGone

    loop = a_running_loop(TakesAMap(fails="have you uploaded marimapper.epe?"))
    try:
        with pytest.raises(BackendGone, match="marimapper.epe"):
            loop.upload_map({0: (1.0, 2.0, 3.0)})
    finally:
        loop.stop()
        loop.join(timeout=10)


# --------------------------------------------- what each driver offers


def test_pixelblaze_offers_both_and_the_rest_neither():
    from marimapper.backends import backend_utils

    offers = {
        spec.name: (
            spec.offers(backend_utils.UPLOAD),
            spec.offers(backend_utils.DOWNLOAD),
        )
        for spec in backend_utils.BACKENDS
    }

    assert offers.pop("Pixelblaze") == (True, True)
    assert set(offers.values()) == {(False, False)}


def test_every_driver_offering_a_download_is_listed():
    from marimapper.backends import backend_utils

    assert [spec.download_label() for spec in backend_utils.downloads()] == [
        "Pixelblaze map",
    ]
    assert backend_utils.by_download_label("Pixelblaze map").name == "Pixelblaze"
    assert backend_utils.by_download_label("nonsense") is None


def test_a_custom_driver_can_offer_a_download_too(tmp_path, monkeypatch):
    from marimapper.backends import backend_utils

    written = tmp_path / "my_rig.py"
    written.write_text(
        "class Backend:\n"
        "    def set_led(self, led_id, on):\n"
        "        pass\n"
        "    @staticmethod\n"
        "    def download_map(positions):\n"
        "        return 'rig.txt', b'hello'\n"
    )
    monkeypatch.setattr(backend_utils, "BACKENDS", backend_utils.BACKENDS)
    monkeypatch.setattr(backend_utils, "BY_NAME", backend_utils.BY_NAME)

    backend_utils.use_custom_backend(written)

    assert "my_rig map" in [spec.download_label() for spec in backend_utils.downloads()]


def test_a_custom_file_that_will_not_load_offers_nothing(tmp_path):
    from marimapper.backends.backend_utils import BackendSpec

    spec = BackendSpec("broken", driver=lambda: 1 / 0)

    assert spec.driver_class() is None
    assert not spec.offers("download_map")


# ------------------------------------------ Pixelblaze, with its client faked


@pytest.fixture
def fake_pixelblaze(monkeypatch):
    """The real client, up to what it sends: that is written down instead, and
    answered as a controller would."""
    import requests

    from marimapper.backends.pixelblaze import pixelblaze_backend

    class Fake(pixelblaze_backend.client_class()):
        patterns = {"another": "rainbow", "ours": "marimapper"}
        there = True
        takes_maps = True
        changes_pattern = True
        slow = 0  # times it still says the old pattern
        answers = True
        saves_files = True
        fit = 0
        built = []

        def _open(self):
            if not self.there:
                raise ConnectionRefusedError("refused")
            if not self.connected:
                self.connected = True
                # as it starts up: a lost connection may be a reboot
                self.active, self.lost = "another", False
                self.sent, self.files = [], {}
                self.ws = SimpleNamespace(
                    send=lambda message: self.sent.append(json.loads(message)),
                    shutdown=lambda: None,
                )
                self.built.append(self)

        def _close(self):
            self.connected = False

        def _connection_maint(self):
            if self.lost:
                raise ConnectionAbortedError(10053, "aborted")

        def getPatternList(self):
            return self.patterns

        def wsSendJson(self, message, *, expectedResponse=None):
            if message == {"getConfig": True}:
                return self.config(expectedResponse) if self.answers else None
            self.sent.append(message)
            if self.changes_pattern:
                self.active = message.get("activeProgramId", self.active)

        def config(self, key):
            if key == "pixelCount":
                return json.dumps(
                    {"pixelCount": 6, "ver": "3.40", "mapperFit": self.fit}
                )
            if self.slow:
                self.slow -= 1
                return json.dumps({"activeProgram": {"activeProgramId": "another"}})
            return json.dumps({"activeProgram": {"activeProgramId": self.active}})

        def wsSendBinary(self, kind, blob, *, expectedResponse=None):
            self.sent.append((kind, blob))
            return '{"ack":1}' if self.takes_maps else None

        def map_sent(self) -> list:
            """Each LED's position as the Pixelblaze reads it, 0 to 1."""
            ((_kind, blob),) = [each for each in self.sent if type(each) is tuple]
            found = struct.iter_unpack("<3H", blob[12:])
            return [[value / 65535 for value in at] for at in found]

    def post(url, *, files, timeout):
        assert url == "http://1.2.3.4/edit"
        assert timeout, "or a Pixelblaze gone quiet is waited on for good"
        if not Fake.saves_files:
            raise requests.ConnectionError("refused")
        ((name, contents),) = files.values()
        Fake.built[-1].files[name] = contents
        return SimpleNamespace(raise_for_status=lambda: None)

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(pixelblaze_backend, "ANSWER_SECONDS", 0.2)
    monkeypatch.setattr(pixelblaze_backend, "client_class", lambda: Fake)
    return Fake


@pytest.fixture
def a_pixelblaze(fake_pixelblaze):
    from marimapper.backends import pixelblaze

    return pixelblaze.Backend


def test_a_pixelblaze_starts_the_pattern_with_any_playlist_paused(a_pixelblaze):
    """One left running would change the pattern in the middle of a scan."""
    assert a_pixelblaze(" 1.2.3.4 ").pb.sent == [
        {"sendUpdates": False},
        {"runSequencer": False},
        {"activeProgramId": "ours", "save": False},
    ]


@pytest.mark.parametrize("server", ["bananas", "", "::1"])
def test_a_pixelblaze_needs_an_ipv4_address(a_pixelblaze, server):
    with pytest.raises(RuntimeError, match="not a valid IP address"):
        a_pixelblaze(server)


def test_a_pixelblaze_that_is_not_there_is_said_so(a_pixelblaze, fake_pixelblaze):
    fake_pixelblaze.there = False

    with pytest.raises(ConnectionError, match="1.2.3.4"):
        a_pixelblaze("1.2.3.4")


def test_looking_for_a_pixelblaze_gives_up_in_time(monkeypatch):
    """An LED has 5 seconds, reconnecting included."""
    import websocket

    from marimapper.backends.pixelblaze import Backend

    waits = []

    def connect(*_args, timeout=None, **_options):
        waits.append(timeout)
        raise TimeoutError("timed out")

    monkeypatch.setattr(websocket, "create_connection", connect)

    with pytest.raises(ConnectionError, match="1.2.3.4"):
        Backend("1.2.3.4")
    assert waits == [3]


@pytest.mark.parametrize(
    "patterns, reason",
    [({"another": "rainbow"}, "marimapper.epe"), (None, "in time")],
)
def test_a_pixelblaze_that_cannot_start_says_why_and_is_let_go(
    a_pixelblaze, fake_pixelblaze, patterns, reason
):
    fake_pixelblaze.patterns = patterns

    with pytest.raises((RuntimeError, ConnectionError), match=reason):
        a_pixelblaze("1.2.3.4")

    assert not fake_pixelblaze.built[-1].connected


def test_a_pixelblaze_that_keeps_its_old_pattern_is_said_so(
    a_pixelblaze, fake_pixelblaze
):
    fake_pixelblaze.changes_pattern = False

    with pytest.raises(ConnectionError, match="didn't start"):
        a_pixelblaze("1.2.3.4")


def test_a_pixelblaze_is_given_a_moment_to_change_pattern(
    a_pixelblaze, fake_pixelblaze
):
    fake_pixelblaze.slow = 2

    a_pixelblaze("1.2.3.4")


def test_a_pixelblaze_that_goes_quiet_is_not_waited_on_for_good(
    a_pixelblaze, fake_pixelblaze
):
    """The client's own ways to ask for the settings never give up."""
    backend = a_pixelblaze("1.2.3.4")
    fake_pixelblaze.answers = False

    with pytest.raises(ConnectionError, match="Lost"):
        backend.upload_map({0: (0.0, 0.0, 0.0)})
    with pytest.raises(ConnectionError, match="didn't start"):
        a_pixelblaze("1.2.3.4")


@pytest.mark.parametrize("fails", ["sending", "reading"])
def test_the_client_does_not_retry_a_dead_link_for_good(monkeypatch, fails):
    """It only reconnects after a broken pipe, and Windows says 10053."""
    import websocket

    from marimapper.backends.pixelblaze.pixelblaze_backend import client_class

    def dead(*_args):
        raise ConnectionAbortedError(10053, "aborted")

    with socket.socket() as listener, socket.socket() as link:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        link.connect(listener.getsockname())
        far_end, _ = listener.accept()
        with far_end:
            ws = websocket.WebSocket()
            ws.sock, ws.connected = link, True
            answers = iter([ws])

            def connect(*_args, **_options):
                for each in answers:
                    return each
                raise ConnectionRefusedError("refused")

            monkeypatch.setattr(websocket, "create_connection", connect)
            if fails == "sending":
                ws.send_frame = dead
            client = client_class()("1.2.3.4")
            if fails == "reading":
                ws.recv = dead
                far_end.send(b"anything")
                select.select([link], [], [], 5)

            with pytest.raises(ConnectionRefusedError):
                client.wsSendJson({"getConfig": True})


def test_a_pixelblaze_that_is_back_gets_its_pattern_first(a_pixelblaze):
    """After a reboot it's showing another, which would ignore the LED."""
    backend = a_pixelblaze("1.2.3.4")
    started = backend.pb.sent
    backend.pb.lost = True

    backend.light(3)

    lit = {"setVars": {"pixel_to_light": 3, "turn_on": True}}
    assert backend.pb.sent == [*started, lit]
    assert backend.pb.sent is not started, "a new connection"


def test_the_pattern_is_started_if_the_client_reconnected_by_itself(a_pixelblaze):
    """As it does in the middle of an upload."""
    backend = a_pixelblaze("1.2.3.4")
    started = backend.pb.sent
    backend.pb._close()
    backend.pb._open()

    backend.light(3)

    lit = {"setVars": {"pixel_to_light": 3, "turn_on": True}}
    assert backend.pb.sent == [*started, lit]


def test_an_led_waits_for_a_pattern_that_did_not_start(a_pixelblaze, fake_pixelblaze):
    backend = a_pixelblaze("1.2.3.4")
    backend.pb.lost = True
    fake_pixelblaze.changes_pattern = False

    with pytest.raises(ConnectionError):
        backend.upload_map({0: (0.0, 0.0, 0.0)})
    with pytest.raises(ConnectionError):
        backend.light(3)

    assert not any("setVars" in message for message in backend.pb.sent)


def test_an_led_that_can_not_be_sent_is_tried_once(a_pixelblaze):
    """The client tries for good, with the error Windows gives a dead link."""
    backend = a_pixelblaze("1.2.3.4")
    tries = []

    def send(message):
        tries.append(message)
        raise ConnectionAbortedError(10053, "aborted")

    backend.pb.ws.send = send

    with pytest.raises(ConnectionError, match="Lost"):
        backend.light(3)

    assert len(tries) == 1
    assert not backend.pb.connected, "so the next one reconnects"


def test_a_pixelblaze_lights_one_led_through_the_pattern_s_variables(a_pixelblaze):
    backend = a_pixelblaze("1.2.3.4")

    backend.light(3)
    backend.light(None)

    assert backend.pb.sent[-2:] == [
        {"setVars": {"pixel_to_light": 3, "turn_on": True}},
        {"setVars": {"turn_on": False}},
    ]


def test_a_pixelblaze_that_is_lost_is_said_so_and_sent_nothing_late(
    a_pixelblaze, fake_pixelblaze
):
    """The client would wait for it for good, then light the LED."""
    backend = a_pixelblaze("1.2.3.4")
    backend.pb._close()
    fake_pixelblaze.there = False

    with pytest.raises(ConnectionError, match="Lost"):
        backend.light(3)
    with pytest.raises(ConnectionError, match="Lost"):
        backend.upload_map({0: (0.0, 0.0, 0.0)})

    assert not any("setVars" in message for message in backend.pb.sent)


def test_a_pixelblaze_is_let_go_on_disconnect(a_pixelblaze):
    backend = a_pixelblaze("1.2.3.4")

    backend.close()

    assert not backend.pb.connected


def test_an_uploaded_map_runs_the_length_of_the_strip_and_is_kept(a_pixelblaze):
    backend = a_pixelblaze("1.2.3.4")

    backend.upload_map({0: (0.0, 0.0, 0.0), 1: (1.0, 2.0, 4.0)})

    sent = backend.pb.map_sent()
    assert len(sent) == 6, "padded to the strip, not to the last LED placed"
    assert sent[:2] == [[0, 1, 0], [1, 0, 1]], "turned to the Pixelblaze's z-up axes"
    assert sent[2] == pytest.approx([0.5, 0.5, 0.5], abs=0.001), "out of the way"
    assert set(backend.pb.files) == {"/pixelmap.txt", "/pixelmap.dat"}
    # both saved, or a reboot undoes them
    assert backend.pb.sent[-2:] == [
        {"savePixelMap": True},
        {"mapperFit": 0, "save": True},
    ]


def test_an_uploaded_map_fills_every_axis_wherever_it_is(a_pixelblaze):
    """Negative all the way along, or flat, which goes in the middle."""
    backend = a_pixelblaze("1.2.3.4")

    backend.upload_map({n: (n - 9.0, 5.0, 0.0) for n in range(6)})

    across, _, up = zip(*backend.pb.map_sent(), strict=True)
    assert across == pytest.approx([0, 0.2, 0.4, 0.6, 0.8, 1], abs=0.001)
    assert up == pytest.approx([0.5] * 6, abs=0.001)


def test_an_uploaded_map_is_scaled_to_the_fit_it_is_saved_with(
    a_pixelblaze, fake_pixelblaze
):
    """The client would scale it to the one the Pixelblaze had before."""
    fake_pixelblaze.fit = 1  # contain
    backend = a_pixelblaze("1.2.3.4")

    backend.upload_map({0: (0.0, 0.0, 0.0), 1: (1.0, 2.0, 4.0)})

    assert backend.pb.map_sent()[:2] == [[0, 1, 0], [1, 0, 1]], "filled"
    assert backend.pb.sent[-1] == {"mapperFit": 0, "save": True}


def test_a_map_the_pixelblaze_never_confirms_is_an_error(a_pixelblaze, fake_pixelblaze):
    fake_pixelblaze.takes_maps = False
    backend = a_pixelblaze("1.2.3.4")

    with pytest.raises(RuntimeError, match="didn't confirm"):
        backend.upload_map({0: (0.0, 0.0, 0.0)})

    assert {"savePixelMap": True} not in backend.pb.sent
    assert backend.pb.files == {}, "or a reboot would bring it in"


def test_a_map_that_can_not_be_saved_is_said_so(a_pixelblaze, fake_pixelblaze):
    fake_pixelblaze.saves_files = False
    backend = a_pixelblaze("1.2.3.4")

    with pytest.raises(RuntimeError, match="couldn't save it"):
        backend.upload_map({0: (0.0, 0.0, 0.0)})

    assert {"savePixelMap": True} not in backend.pb.sent


def test_a_custom_backend_can_ask_for_settings(tmp_path, monkeypatch):
    """As plain tuples, so a custom file needn't import marimapper: each is a
    box under Backend, and what's typed is handed to __init__ at Connect."""
    from marimapper.backends import backend_utils

    file = tmp_path / "my_rig.py"
    file.write_text("""
class Backend:
    settings = [("server", "Server", "4.3.2.1", "Its IP address."), ("leds", "LEDs", 50)]

    def __init__(self, server, leds):
        self.server, self.leds = server, leds

    def set_led(self, led_index, on):
        pass
""")
    monkeypatch.setattr(backend_utils, "BACKENDS", backend_utils.BACKENDS)
    monkeypatch.setattr(backend_utils, "BY_NAME", backend_utils.BY_NAME)

    named = backend_utils.use_custom_backend(file)
    spec = backend_utils.BY_NAME[named]

    assert [(s.name, s.label, s.default) for s in spec.settings] == [
        ("server", "Server", "4.3.2.1"),
        ("leds", "LEDs", 50),
    ]
    backend = spec.factory({"server": "10.0.0.2", "leds": 7})()
    assert (backend.server, backend.leds) == ("10.0.0.2", 7)


def test_a_custom_file_that_won_t_load_asks_for_nothing(tmp_path):
    """Connect is where its error is said, not startup."""
    from marimapper.backends.backend_utils import settings_of

    file = tmp_path / "broken.py"
    file.write_text("this isn't python")

    assert settings_of(file) == ()


# ------------------------- built-in drivers work just as custom ones do


def test_built_in_settings_are_read_off_the_class_like_a_custom_one():
    from marimapper.backends.backend_utils import BACKENDS
    from marimapper.backends.backend_utils import settings_of

    for spec in BACKENDS:
        assert spec.settings == settings_of(spec.driver), spec.name


def test_the_built_in_setting_names_saved_in_projects_stay_put():
    """Projects save what was typed in under these names: renaming one loses it."""
    from marimapper.backends.backend_utils import BY_NAME

    named = {name: [s.name for s in BY_NAME[name].settings] for name in BY_NAME}

    assert named["Pixelblaze"] == ["server"]
    assert named["FCMega"] == []
    assert named["WLED"] == ["server"]
    assert named["FadeCandy"] == ["server", "led_count"]
    assert named["ArtNet"] == [
        "fixture_count",
        "base_universe",
        "channels_per_fixture",
        "server",
        "broadcast",
    ]


def test_a_built_in_driver_is_checked_like_a_custom_one():
    from marimapper.backends.backend_utils import BackendSpec

    class Backend:
        def set_led(self, led_index):  # missing on
            pass

    with pytest.raises(RuntimeError, match="set_led"):
        BackendSpec("broken", Backend).factory({})()


def test_a_driver_that_fails_its_check_is_closed():
    """Built, it may already hold a port: failing the check must let it go."""
    from marimapper.backends import backend_utils as driver

    closed = []

    class Backend:
        def set_led(self, led_index):  # missing on
            pass

        def close(self):
            closed.append(True)

    with pytest.raises(RuntimeError, match="set_led"):
        driver.build(Backend)

    assert closed == [True]


def test_a_close_that_fails_after_a_failed_check_still_says_the_check():
    from marimapper.backends import backend_utils as driver

    class Backend:
        def set_led(self, led_index):
            pass

        def close(self):
            raise OSError("port already gone")

    with pytest.raises(RuntimeError, match="set_led"):
        driver.build(Backend)


def test_the_built_in_names_saved_in_projects_stay_put():
    """Each comes from its class's name: renaming one loses it from projects."""
    from marimapper.backends.backend_utils import BACKENDS

    assert [spec.name for spec in BACKENDS] == [
        "Pixelblaze",
        "FCMega",
        "WLED",
        "FadeCandy",
        "ArtNet",
    ]


def test_a_custom_file_can_name_itself(tmp_path, monkeypatch):
    from marimapper.backends import backend_utils

    file = tmp_path / "rig_v2_final.py"
    file.write_text("""
class Backend:
    name = "Ceiling rig"

    def set_led(self, led_index, on):
        pass
""")
    monkeypatch.setattr(backend_utils, "BACKENDS", backend_utils.BACKENDS)
    monkeypatch.setattr(backend_utils, "BY_NAME", backend_utils.BY_NAME)

    assert backend_utils.use_custom_backend(file) == "Ceiling rig"
