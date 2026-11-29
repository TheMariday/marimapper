import pytest
import tempfile
from pathlib import Path


def test_basic_usage():

    temp_backend_file = tempfile.NamedTemporaryFile(delete=False, suffix=".py")
    temp_backend_file.write(b"""
class Backend:

    def __init__(self):
        pass

    def get_led_count(self):
        return 1

    def set_led(self, led_index, on):
        pass
""")
    from marimapper.backends.custom.custom_backend import load_custom_backend

    temp_backend_file.close()
    backend = load_custom_backend(Path(temp_backend_file.name))

    assert backend.get_led_count() == 1


def test_invalid_backend_due_to_missing_function():
    temp_backend_file = tempfile.NamedTemporaryFile(delete=False, suffix=".py")
    temp_backend_file.write(b"""
class Backend:

        def __init__(self):
            pass

        def get_leds(self): # Should be get_led_count()
            return 1

        def set_led(self, led_index, on):
            pass
    """)
    temp_backend_file.close()

    from marimapper.backends.custom.custom_backend import load_custom_backend

    with pytest.raises(RuntimeError):
        load_custom_backend(Path(temp_backend_file.name))


def test_invalid_backend_due_to_missing_function_arguments():
    temp_backend_file = tempfile.NamedTemporaryFile(delete=False, suffix=".py")
    temp_backend_file.write(b"""
class Backend:

        def __init__(self):
            pass

        def get_led_count(self) -> int:
            return 1

        def set_led(self, led_index): # this is missing the on parameter
            pass
    """)
    temp_backend_file.close()

    from marimapper.backends.custom.custom_backend import load_custom_backend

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

    from marimapper.backends.fadecandy import fadecandy_backend

    server = OpcServer()
    try:
        backend = fadecandy_backend.Backend(server.address, 2)
        backend.set_led(1, True)
        backend.close()
        server.thread.join(timeout=5)
    finally:
        server.close()
    time.sleep(0)

    dark = bytes([0, 0, 0, 6]) + bytes(6)
    lit = bytes([0, 0, 0, 6]) + bytes(3) + bytes([255, 255, 255])
    # dark on connecting, then the LED lit, sent twice
    assert bytes(server.received) == dark + lit + lit
    assert backend.get_led_count() == 2


def test_fadecandy_counts_64_leds_unless_told():
    from marimapper.backends.fadecandy import fadecandy_backend

    server = OpcServer()
    try:
        assert fadecandy_backend.Backend(server.address).get_led_count() == 64
    finally:
        server.close()


def test_a_fadecandy_server_that_is_not_there_is_said_so():
    import socket

    from marimapper.backends.fadecandy import fadecandy_backend

    with socket.create_server(("127.0.0.1", 0)) as taken:
        free = taken.getsockname()[1]  # nothing listens once it is closed

    with pytest.raises(ConnectionError, match="fcserver"):
        fadecandy_backend.Backend(f"127.0.0.1:{free}")


@pytest.mark.parametrize("address", ["localhost", ":7890", "localhost:port"])
def test_a_fadecandy_address_needs_a_host_and_a_port(address):
    from marimapper.backends.fadecandy import fadecandy_backend

    with pytest.raises(RuntimeError, match="host:port"):
        fadecandy_backend.Backend(address)


def test_a_fadecandy_count_nobody_could_have_is_refused():
    from marimapper.backends.fadecandy import fadecandy_backend

    with pytest.raises(RuntimeError, match="LEDs"):
        fadecandy_backend.factory("localhost:7890", 0)()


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

    from marimapper.backends.wled import wled_backend

    wled_backend.Backend("1.2.3.4")

    with pytest.raises(RuntimeError):
        wled_backend.Backend("bananas")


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
    from marimapper.backends.wled import wled_backend

    driver = wled_backend.Backend("1.2.3.4")
    driver.set_led(0, True)
    driver.set_led(0, False)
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

    from marimapper.backends.fcmega import fcmega_backend

    backend = fcmega_backend.Backend()
    try:
        assert backend.get_led_count() == 24 * 400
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

    from marimapper.backends.fcmega.fcmega import FCMega

    FCMega()

    assert opened == ["/dev/ttyACM0"]


def test_pixelblaze(monkeypatch):

    from marimapper.backends.pixelblaze import pixelblaze_backend

    class PixelblazePatch:
        def __init__(self, _):
            pass

        def setActivePatternByName(self, _):
            pass

    monkeypatch.setattr(pixelblaze_backend, "client_class", lambda: PixelblazePatch)

    pixelblaze_backend.Backend("1.2.3.4")

    with pytest.raises(RuntimeError):
        pixelblaze_backend.Backend("bananas")


def test_dummy_backend():
    from marimapper.backends.dummy import dummy_backend

    dummy = dummy_backend.Backend()
    assert dummy.get_led_count() == 0


# --------------------------------- every driver can be built from its own spec


def test_every_backend_builds_from_its_declared_settings():
    """Each used to describe itself twice, and fadecandy's two disagreed:
    it asked for --server and then read args.uri, so it could never start."""
    from marimapper.backends.backend_utils import BACKENDS

    for spec in BACKENDS:
        factory = spec.factory({s.name: s.default for s in spec.settings})
        assert callable(factory), spec.name


def test_the_dropdown_offers_every_backend():
    from marimapper.backends.backend_utils import BACKENDS
    from marimapper.ui.backends import names

    assert names() == [spec.name for spec in BACKENDS]
    assert len(names()) == 6, "the drivers that need no file beyond their own"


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

    def get_led_count(self):
        return 4

    def close(self):
        self.closed = True


class Simple:
    """A driver that is not. Most of them: a socket the OS tidies up."""

    def get_led_count(self):
        return 4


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

    def get_led_count(self):
        return 4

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

    assert offers.pop("PixelBlaze") == (True, True)
    assert set(offers.values()) == {(False, False)}


def test_every_driver_offering_a_download_is_listed():
    from marimapper.backends import backend_utils

    assert [spec.download_label() for spec in backend_utils.downloads()] == [
        "PixelBlaze map",
    ]
    assert backend_utils.by_download_label("PixelBlaze map").name == "PixelBlaze"
    assert backend_utils.by_download_label("nonsense") is None


def test_a_custom_driver_can_offer_a_download_too(tmp_path, monkeypatch):
    from marimapper.backends import backend_utils

    written = tmp_path / "my_rig.py"
    written.write_text(
        "class Backend:\n"
        "    def get_led_count(self):\n"
        "        return 1\n"
        "    def set_led(self, led_id, on):\n"
        "        pass\n"
        "    @staticmethod\n"
        "    def download_map(positions, led_count):\n"
        "        return 'rig.txt', b'hello'\n"
    )
    monkeypatch.setattr(backend_utils, "BACKENDS", backend_utils.BACKENDS)
    monkeypatch.setattr(backend_utils, "BY_NAME", backend_utils.BY_NAME)

    backend_utils.use_custom_backend(written)

    assert "my_rig map" in [spec.download_label() for spec in backend_utils.downloads()]


def test_a_custom_file_that_will_not_load_offers_nothing(tmp_path):
    from marimapper.backends.backend_utils import BackendSpec

    spec = BackendSpec("broken", lambda: None, driver=lambda: 1 / 0)

    assert spec.driver_class() is None
    assert not spec.offers("download_map")


# ------------------------------------------ PixelBlaze, with its client faked


class FakePixelblaze:
    """What the pixelblaze client is asked to do, written down."""

    pixels = 6
    missing_pattern = False
    map_refused = False

    def __init__(self, ip):
        self.ip = ip
        self.variables = []
        self.maps = []
        self.sent = []

    def setActivePatternByName(self, name):
        if FakePixelblaze.missing_pattern:
            # what the client raises when the pattern list has no such name
            raise TypeError("object of type 'NoneType' has no len()")

    def getPixelCount(self):
        return FakePixelblaze.pixels

    def setActiveVariables(self, variables):
        self.variables.append(variables)

    def setMapCoordinates(self, pixelmap):
        self.maps.append(pixelmap)
        return not FakePixelblaze.map_refused

    def wsSendJson(self, message):
        self.sent.append(message)


@pytest.fixture
def a_pixelblaze(monkeypatch):
    from marimapper.backends.pixelblaze import pixelblaze_backend

    FakePixelblaze.missing_pattern = False
    FakePixelblaze.map_refused = False
    monkeypatch.setattr(pixelblaze_backend, "client_class", lambda: FakePixelblaze)
    return pixelblaze_backend.Backend


def test_a_pixelblaze_without_the_pattern_says_to_upload_it(a_pixelblaze):
    FakePixelblaze.missing_pattern = True

    with pytest.raises(RuntimeError, match="marimapper.epe"):
        a_pixelblaze("1.2.3.4")


def test_a_pixelblaze_lights_one_led_through_the_pattern_s_variables(a_pixelblaze):
    backend = a_pixelblaze("1.2.3.4")

    backend.set_led(3, True)
    backend.set_led(3, False)

    assert backend.get_led_count() == 6
    assert backend.pb.variables == [
        {"pixel_to_light": 3, "turn_on": True},
        {"pixel_to_light": 3, "turn_on": False},
    ]


def test_an_uploaded_map_runs_the_length_of_the_strip_and_is_fitted(a_pixelblaze):
    backend = a_pixelblaze("1.2.3.4")

    backend.upload_map({1: (1.0, 2.0, 3.0)})

    (sent,) = backend.pb.maps
    assert len(sent) == 6, "padded to the strip, not to the last LED placed"
    assert sent[1] == [1.0, 2.0, 3.0]
    assert sent[0] == [0.0, 0.0, 0.0]
    assert backend.pb.sent == [{"mapperFit": 0}]


def test_a_map_the_pixelblaze_refuses_is_an_error(a_pixelblaze):
    FakePixelblaze.map_refused = True
    backend = a_pixelblaze("1.2.3.4")

    with pytest.raises(RuntimeError, match="failed to upload"):
        backend.upload_map({0: (0.0, 0.0, 0.0)})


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

    def get_led_count(self):
        return self.leds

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
    assert (backend.server, backend.get_led_count()) == ("10.0.0.2", 7)


def test_a_custom_file_that_won_t_load_asks_for_nothing(tmp_path):
    """Connect is where its error is said, not startup."""
    from marimapper.backends.custom.custom_backend import settings_of

    file = tmp_path / "broken.py"
    file.write_text("this isn't python")

    assert settings_of(file) == ()
