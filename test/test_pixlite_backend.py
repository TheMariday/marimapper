"""The PixLite Mk3 backend against a stand-in for the controller's JSON API.

From James Walton's V3 tests (PR #99), driven through V4's light(led_id).
"""

from contextlib import contextmanager
from hashlib import sha256
import json
import logging
import socket
from threading import Thread
from unittest.mock import Mock

import pytest
from websockets.sync.server import serve

from marimapper.backends import pixlite
from marimapper.backends.pixlite import Backend, PixLiteRequestError

ALL = (0, 0)  # port and pixel zero: every pixel on every port
FULL = {setting[0]: setting[2] for setting in Backend.settings}["brightness"]
A_CERTIFICATE = b"a certificate"
ITS_FINGERPRINT = sha256(A_CERTIFICATE).hexdigest()


@pytest.fixture
def fingerprints(monkeypatch, tmp_path):
    """The file they are kept in, not there yet."""
    file = tmp_path / "marimapper" / "pixlite_fingerprints.txt"
    monkeypatch.setattr(pixlite, "FINGERPRINTS", file)
    return file


@pytest.fixture
def opened(monkeypatch, fingerprints):
    """Every address connected to, and every login sent; none of it real."""
    said = {"addresses": [], "logins": []}

    def open_socket(url):
        said["addresses"].append(url.geturl())
        return Mock(**{"getpeercert.return_value": A_CERTIFICATE})

    def connect(uri, **_options):
        said["logins"].append(uri)
        return Mock()

    monkeypatch.setattr(pixlite, "open_socket", open_socket)
    monkeypatch.setattr(pixlite, "connect", connect)
    return said


@pytest.fixture
def controller(monkeypatch, opened):
    state = {"mode": "live", "commands": [], "counts": [2, 0, 3, 0]}

    def read_version(self):
        if state.get("https_only") and self.base_url.startswith("http://"):
            raise pixlite.Unreachable("No answer over plain HTTP")
        self._open()
        return {"authReqd": state.get("password", False)}

    def request(self, name, params=None):
        state.setdefault("requests", []).append(name)
        if name == "constantRead":
            return {
                "constant": {
                    "dev": {"pixPorts": state.get("pix_ports", 2)},
                }
            }
        if name == "configRead":
            return {
                "config": {
                    "pix": {
                        "expand": state.get("expanded", True),
                        "colorType": state.get("color_type", "RGBW"),
                    },
                    "pixPort": {
                        "pixCount": state["counts"],
                        "nullPix": state.get("null_pixels", [0, 0, 0, 0]),
                        "group": state.get("groups", [1, 1, 1, 1]),
                    },
                }
            }
        if name == "modeTestData":
            if state.get("reject"):
                raise PixLiteRequestError("unauthorized")
            state["commands"].append(params)
            state["mode"] = "testData"
            if state.get("timeout"):
                raise RuntimeError("response lost")
        elif name == "modeLive":
            state["mode"] = "live"
        else:
            assert name == "statusRead"
            if state.get("refuse_login"):
                raise RuntimeError("refused the password")
        return {"status": {"mode": state["mode"]}}

    monkeypatch.setattr(Backend, "_read_version", read_version)
    monkeypatch.setattr(Backend, "_request", request)
    return state


def sent(controller) -> list:
    """(port, pixel, lit) of every test-data command, in order."""
    return [
        (c["pixPortNum"], c["pixNum"], any(c["color"])) for c in controller["commands"]
    ]


def test_expanded_port_mapping_and_all_out(controller):
    backend = Backend("pixlite.local")
    assert backend.led_count == 5
    backend.light(1)
    backend.light(2)
    backend.light(None)
    with pytest.raises(IndexError):
        backend.light(5)

    assert sent(controller) == [
        (*ALL, False),  # whatever was showing before
        (1, 2, True),
        (*ALL, False),  # the LED before put out
        (3, 1, True),  # port 2 has none, so LED 2 is port 3's first
        (*ALL, False),
    ]
    assert [c["color"] for c in controller["commands"]] == [
        [0] * 4,
        [FULL, FULL, FULL, 0],
        [0] * 4,
        [FULL, FULL, FULL, 0],
        [0] * 4,
    ]
    backend.close()
    assert controller["mode"] == "live"


def test_all_out_is_sent_every_time_it_is_asked_for(controller):
    """Marimapper asks again when an LED doesn't go out: an "off" can be lost."""
    backend = Backend("pixlite.local")
    backend.light(0)
    backend.light(None)
    backend.light(None)
    assert sent(controller)[1:] == [(1, 1, True), (*ALL, False), (*ALL, False)]


def test_an_led_after_all_out_is_one_request(controller):
    """As a scan does it: nothing more is sent than it needs."""
    backend = Backend("pixlite.local")
    backend.light(None)
    backend.light(0)
    assert sent(controller) == [(*ALL, False), (1, 1, True)]


def test_an_led_that_may_have_lit_is_put_out_before_another(controller):
    """Its reply was lost, so nothing here knows whether it did."""
    backend = Backend("pixlite.local")
    backend.light(None)
    controller["timeout"] = True
    with pytest.raises(RuntimeError, match="response lost"):
        backend.light(0)
    controller["timeout"] = False
    backend.light(1)
    assert sent(controller)[-2:] == [(*ALL, False), (1, 2, True)]


def test_lighting_the_lit_led_again_puts_nothing_out(controller):
    backend = Backend("pixlite.local")
    backend.light(3)
    backend.light(3)
    assert sent(controller)[1:] == [(3, 2, True), (3, 2, True)]


def test_brightness_applies_to_on_and_all_out_remains_zero(controller):
    backend = Backend("pixlite.local", brightness=200)
    backend.light(0)
    assert controller["commands"][-1]["color"] == [200, 200, 200, 0]
    backend.light(None)
    assert controller["commands"][-1]["color"] == [0, 0, 0, 0]
    backend.close()


@pytest.mark.parametrize("brightness", [0, -1, 256])
def test_brightness_out_of_range(controller, brightness):
    with pytest.raises(ValueError, match="brightness"):
        Backend("pixlite.local", brightness=brightness)
    assert controller["commands"] == []


def test_restores_live_mode_if_test_response_is_lost(controller):
    backend = Backend("pixlite.local")
    controller["timeout"] = True
    with pytest.raises(RuntimeError, match="response lost"):
        backend.light(0)
    backend.close()
    assert controller["mode"] == "live"


def test_refuses_to_interrupt_playback(controller):
    backend = Backend("pixlite.local")
    controller["mode"] = "playback"
    with pytest.raises(RuntimeError, match="live mode"):
        backend.light(None)
    backend.close()
    assert controller["mode"] == "playback"
    assert controller["commands"] == []


def test_playback_is_refused_on_connect(controller):
    """Not left for the first LED to say, which Configure only logs."""
    controller["mode"] = "playback"
    with pytest.raises(RuntimeError, match="it is in playback mode"):
        Backend("pixlite.local")
    assert controller["mode"] == "playback"


def test_a_controller_left_in_test_mode_is_picked_up_again(controller):
    """By a lost reply on Disconnect, or Marimapper closed without one."""
    controller["mode"] = "testData"
    backend = Backend("pixlite.local")
    backend.light(0)
    backend.close()
    # an LED that scan left lit is put out first
    assert sent(controller) == [(*ALL, False), (1, 1, True)]
    assert controller["mode"] == "live"


def test_disconnecting_unlit_still_takes_it_out_of_test_mode(controller):
    controller["mode"] = "testData"
    Backend("pixlite.local").close()
    assert controller["mode"] == "live"


def test_does_not_restore_mode_after_initial_rejection(controller):
    backend = Backend("pixlite.local")
    controller["reject"] = True
    with pytest.raises(PixLiteRequestError, match="unauthorized"):
        backend.light(0)
    controller["mode"] = "playback"
    backend.close()
    assert controller["mode"] == "playback"


@pytest.mark.parametrize(
    ("count", "null_pixels", "group", "expected", "scan_points"),
    [
        (8, 2, 4, 2, [1, 2]),
        (10, 2, 4, 2, [1, 2]),
        (8, 2, 1, 6, [1, 2, 3, 4, 5, 6]),
        (8, 0, 4, 2, [1, 2]),
        (8, 8, 1, 0, []),
        (8, 2, 60, 1, [1]),  # a group longer than its port
    ],
)
def test_logical_pixel_count_and_port_boundary(
    controller, count, null_pixels, group, expected, scan_points
):
    controller["counts"] = [count, 0, 2, 0]
    controller["null_pixels"] = [null_pixels, 0, 0, 0]
    controller["groups"] = [group, 0, 1, 0]
    backend = Backend("pixlite.local")

    assert backend.led_count == expected + 2
    for index in range(expected):
        backend.light(index)
    lit = [(port, pixel) for port, pixel, on in sent(controller) if on]
    assert lit == [(1, point) for point in scan_points]
    backend.light(expected)
    assert sent(controller)[-1] == (3, 1, True)
    if expected:
        # the last LED on port 1 put out before port 3's first is lit
        assert sent(controller)[-2] == (*ALL, False)
    backend.close()


@pytest.mark.parametrize("physical_ports", [4, 16], ids=["A4", "E16"])
@pytest.mark.parametrize("expanded", [False, True], ids=["normal", "expanded"])
@pytest.mark.parametrize("color_type", ["RGB", "RGBW", "RGBWX"])
def test_every_port_and_pixel(controller, physical_ports, expanded, color_type):
    port_count = physical_ports * (2 if expanded else 1)
    # Exercise unused, all-null and partial-group ports on both device layouts.
    layouts = [(3, 0, 1, 3), (0, 0, 1, 0), (4, 4, 1, 0), (8, 2, 4, 2)]
    active_layouts = [layouts[index % 4] for index in range(port_count)]
    controller.update(
        pix_ports=physical_ports,
        expanded=expanded,
        color_type=color_type,
        counts=[row[0] for row in active_layouts],
        null_pixels=[row[1] for row in active_layouts],
        groups=[row[2] for row in active_layouts],
    )
    if not expanded:
        # Some firmware includes inactive expanded entries in config responses.
        controller["counts"] += [99] * physical_ports
        controller["null_pixels"] += [0] * physical_ports
        controller["groups"] += [1] * physical_ports

    backend = Backend("pixlite.local")
    channels = {"RGB": 3, "RGBW": 4, "RGBWX": 5}[color_type]
    assert backend.led_count == 5 * (port_count // 4)
    led_index = 0
    for port, (_, _, _, count) in enumerate(active_layouts, start=1):
        for local_index in range(count):
            backend.light(led_index)
            command = controller["commands"][-1]
            assert (command["pixPortNum"], command["pixNum"]) == (port, local_index + 1)
            assert command["colorRes"] == "8Bit"
            assert command["color"] == [FULL] * 3 + [0] * (channels - 3)
            backend.light(None)
            assert controller["commands"][-1]["color"] == [0] * channels
            led_index += 1
    with pytest.raises(IndexError):
        backend.light(led_index)
    backend.close()
    assert controller["mode"] == "live"


def test_a_color_type_it_does_not_know_is_named(controller):
    controller["color_type"] = "CCT"
    with pytest.raises(RuntimeError, match="color type CCT is not supported"):
        Backend("pixlite.local")
    assert controller["commands"] == []


def test_rejects_invalid_settings_on_last_expanded_port(controller):
    controller.update(
        pix_ports=16, counts=[8] * 32, null_pixels=[0] * 32, groups=[1] * 31 + [0]
    )
    with pytest.raises(RuntimeError, match="port 32 has invalid pixel settings"):
        Backend("pixlite.local")
    assert controller["commands"] == []


def test_rejects_missing_expanded_port_entries(controller):
    controller.update(pix_ports=4, counts=[8] * 4)
    with pytest.raises(RuntimeError, match="incomplete pixel port configuration"):
        Backend("pixlite.local")


@pytest.mark.parametrize(
    "server",
    [
        "",
        "ftp://pixlite.local",
        "http://admin@pixlite.local",
        "pixlite.local/x",
        "pixlite.local:port",
        "[pixlite.local",
    ],
)
def test_refuses_what_is_not_a_controller_address(controller, server):
    with pytest.raises(ValueError, match="IP address should be"):
        Backend(server)


@pytest.fixture
def password(controller, monkeypatch):
    """The controller has one, and it's set."""
    monkeypatch.setenv("PIXLITE_PASSWORD", "hunter2")
    controller["password"] = True


@pytest.mark.parametrize(
    "server", ["192.168.0.50", " 192.168.0.50/ ", "http://192.168.0.50"]
)
def test_without_a_password_nothing_is_secure(opened, controller, fingerprints, server):
    Backend(server)
    assert opened["addresses"] == ["http://192.168.0.50"] * 2
    assert opened["logins"] == ["ws://192.168.0.50/v1.9?user=admin"]
    assert not fingerprints.exists()


@pytest.mark.parametrize(
    ("server", "host"),
    [
        ("192.168.0.50", "192.168.0.50:4443"),
        ("192.168.0.50:8080", "192.168.0.50:4443"),  # that one is HTTP's
        ("https://192.168.0.50", "192.168.0.50:4443"),
        ("https://192.168.0.50:8443", "192.168.0.50:8443"),
        ("[fe80::1]", "[fe80::1]:4443"),
    ],
)
def test_a_password_is_sent_securely_and_once(password, opened, server, host):
    Backend(server)
    assert opened["addresses"][-1] == f"https://{host}"
    assert opened["logins"] == [
        f"ws://{host}/v1.9?user=admin&auth=9S-9MrKzuG_4jvbEkGKChfSCrxXdyylUH5S89Saj9sc"
    ]


def test_https_is_tried_when_plain_http_is_turned_off(controller):
    controller["https_only"] = True
    assert Backend("pixlite.local").base_url == "https://pixlite.local:4443"


def test_nothing_at_either_says_so_of_the_address_typed(controller, monkeypatch):
    controller["https_only"] = True
    nothing = Mock(side_effect=pixlite.Unreachable("No answer over HTTPS"))
    monkeypatch.setattr(pixlite, "open_socket", nothing)
    with pytest.raises(RuntimeError, match="No answer over plain HTTP"):
        Backend("pixlite.local")


def test_a_password_that_is_not_set_says_where_to(password, monkeypatch):
    monkeypatch.delenv("PIXLITE_PASSWORD")
    with pytest.raises(RuntimeError, match="Set the PIXLITE_PASSWORD"):
        Backend("pixlite.local")


def test_a_failed_login_remembers_nothing_and_hangs_up(
    password, controller, fingerprints, monkeypatch
):
    websocket = Mock()
    monkeypatch.setattr(pixlite, "connect", Mock(return_value=websocket))
    controller["refuse_login"] = True
    with pytest.raises(RuntimeError, match="refused the password"):
        Backend("pixlite.local")
    assert not fingerprints.exists(), "nothing to remember it for yet"
    websocket.close.assert_called_once()


def test_a_certificate_is_remembered_by_its_address(password, fingerprints):
    Backend("pixlite.local")
    assert fingerprints.read_text() == f"pixlite.local:4443 {ITS_FINGERPRINT}\n"

    Backend("pixlite.local")
    assert len(fingerprints.read_text().splitlines()) == 1, "once is enough"
    Backend("other.local")
    assert list(pixlite.read_fingerprints()) == [
        "pixlite.local:4443",
        "other.local:4443",
    ]


def test_a_changed_certificate_is_refused_until_its_line_is_deleted(
    password, fingerprints, opened
):
    other = f"other.local:4443 {'cd' * 32}"
    fingerprints.parent.mkdir()
    fingerprints.write_text(f"pixlite.local:4443 {'ab' * 32}\n{other}\n")
    before = fingerprints.read_text()

    for _ in range(3):
        with pytest.raises(RuntimeError, match="delete the line for") as refused:
            Backend("pixlite.local")
        assert str(fingerprints) in str(refused.value), "where to look"
    assert fingerprints.read_text() == before
    assert opened["logins"] == [], "refused before the password is sent"

    fingerprints.write_text(other)  # as an editor may leave it: no last newline
    Backend("pixlite.local")
    assert pixlite.read_fingerprints() == {
        "other.local:4443": "cd" * 32,
        "pixlite.local:4443": ITS_FINGERPRINT,
    }


def test_a_file_saved_by_notepad_is_still_read(password, fingerprints):
    """With a byte order mark, its line endings, and a blank line."""
    fingerprints.parent.mkdir()
    line = f"pixlite.local:4443 {'AB' * 32}\r\n\r\n"
    fingerprints.write_bytes(b"\xef\xbb\xbf" + line.encode())
    with pytest.raises(RuntimeError, match="different certificate"):
        Backend("pixlite.local")


def test_a_file_that_can_t_be_read_is_not_taken_for_an_empty_one(
    password, fingerprints
):
    fingerprints.mkdir(parents=True)  # a directory, so opening it fails
    with pytest.raises(OSError):
        Backend("pixlite.local")


# From here on, against a controller that really listens, on this computer


@contextmanager
def listening(answer=None, version=None, status=200):
    """Its address. `answer` is given each request, and the connection."""
    if version is None:
        version = {
            "prodFamilyName": "PixLite Mk3",
            "apiVer": [{"maj": "v1", "min": [0, 9]}],
            "authReqd": False,
        }

    def get_version(connection, request):
        if request.path == "/ver":
            return connection.respond(status, json.dumps({"result": version}))
        return None

    def talk(websocket):
        for message in websocket:
            request = json.loads(message)
            assert next(iter(request)) == "req", "the document says it's first"
            answer(websocket, request)

    with serve(talk, "127.0.0.1", 0, process_request=get_version) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        host, port = server.socket.getsockname()
        yield f"{host}:{port}"
        server.shutdown()


def reply(websocket, request, **body):
    websocket.send(json.dumps({"resp": request["req"], "id": request["id"], **body}))


def works(websocket, request):
    """As a PixLite with one port of three pixels answers."""
    modes = {"modeTestData": "testData"}
    result = {
        "constantRead": {"constant": {"dev": {"pixPorts": 1}}},
        "configRead": {
            "config": {
                "pix": {"expand": False, "colorType": "RGB"},
                "pixPort": {"pixCount": [3], "nullPix": [0], "group": [1]},
            }
        },
    }.get(request["req"])
    if result is None:
        result = {"status": {"mode": modes.get(request["req"], "live")}}
    reply(websocket, request, result=result)


def test_everything_goes_down_one_connection():
    heard = []

    def answer(websocket, request):
        heard.append((websocket.id, request["req"], request["id"]))
        works(websocket, request)

    with listening(answer) as address:
        backend = Backend(address)
        backend.light(None)
        backend.light(2)
        backend.light(None)
        backend.close()

    connections, names, ids = zip(*heard, strict=True)
    assert len(set(connections)) == 1
    assert list(ids) == list(range(1, len(heard) + 1))
    assert names == (
        "statusRead",
        "configRead",
        "constantRead",
        "statusRead",  # it may have changed since Connect
        "modeTestData",
        "modeTestData",
        "modeTestData",
        "modeLive",
    )


def test_news_and_late_replies_are_not_taken_for_the_answer():
    def answer(websocket, request):
        websocket.send(json.dumps({"notify": "statusChange", "params": {}}))
        late = {"resp": request["req"], "id": request["id"] - 1, "result": {}}
        websocket.send(json.dumps(late))
        works(websocket, request)

    with listening(answer) as address:
        backend = Backend(address)
        assert backend.led_count == 3
        backend.close()


def test_a_dropped_connection_is_made_again_for_the_next_request():
    """Configure logs a failed blink and tries again, so it has to be able to;
    and Disconnect is no use if it can't put it back to live mode."""
    connections, heard = [], []

    def answer(websocket, request):
        if websocket not in connections:
            connections.append(websocket)
        heard.append(request["req"])
        works(websocket, request)

    def drop():
        connections[-1].close()
        backend.websocket.recv_events_thread.join(5)  # until it has noticed

    with listening(answer) as address:
        backend = Backend(address)
        backend.light(0)
        drop()
        backend.light(1)
        drop()
        backend.close()

    assert len(connections) == 3
    assert heard[-1] == "modeLive"


def test_a_password_changed_meanwhile_is_said_on_connecting_again():
    def answer(websocket, request):
        if len(logins) > 1:
            websocket.close(pixlite.BAD_PASSWORD)
        else:
            works(websocket, request)

    logins = []
    with listening(answer) as address:
        backend = Backend(address)
        logins += ["first", "second"]
        with pytest.raises(RuntimeError, match="refused the password"):
            backend.light(0)
        with pytest.raises(RuntimeError, match="refused the password"):
            backend.light(0)  # and again, rather than that it's closed


def failing(answer):
    """What a request says went wrong, once connected."""

    def works_at_first(websocket, request):
        if request["req"] == "modeTestData":
            answer(websocket, request)
        else:
            works(websocket, request)

    with listening(works_at_first) as address:
        backend = Backend(address)
        with pytest.raises(RuntimeError) as raised:
            backend.light(None)
        backend._hang_up()
    return raised.value


def test_a_rejection_is_told_from_a_failure():
    said = failing(lambda ws, request: reply(ws, request, err={"code": 10}))
    assert isinstance(said, PixLiteRequestError)
    assert "rejected modeTestData (code 10)" in str(said)


def test_no_reply_is_given_up_on(monkeypatch):
    monkeypatch.setattr(pixlite, "TIMEOUT_SECONDS", 0.5)
    assert "No answer from a PixLite" in str(failing(lambda *_args: None))


def test_being_put_off_by_the_controller_says_why():
    def too_many(websocket, _request):
        params = {"reason": {"code": 0, "msg": "Too many clients."}}
        websocket.send(json.dumps({"notify": "disconnect", "params": params}))
        websocket.close()

    assert "disconnected Marimapper: Too many clients." in str(failing(too_many))


def test_a_connection_that_closes_says_so():
    assert "closed the connection" in str(failing(lambda ws, _request: ws.close()))


@pytest.mark.parametrize("message", ["<html>", "[]"])
def test_an_answer_that_is_not_json_says_so(message):
    said = failing(lambda ws, _request: ws.send(message))
    assert "modeTestData returned invalid JSON" in str(said)


def test_the_connection_is_put_down_even_if_live_mode_is_not_reached():
    def answer(websocket, request):
        if request["req"] == "modeLive":
            reply(websocket, request, err={"code": 10})
        else:
            works(websocket, request)

    with listening(answer) as address:
        backend = Backend(address)
        backend.light(None)
        with pytest.raises(PixLiteRequestError):
            backend.close()
        assert backend.websocket.close_code == 1000


def test_a_wrong_password_is_called_one_and_kept_out_of_the_log(caplog, monkeypatch):
    """The controller lets it connect, then hangs up with a code of its own."""
    monkeypatch.setenv("PIXLITE_PASSWORD", "hunter2")
    logins = []

    def answer(websocket, _request):
        logins.append(websocket.request.path)
        websocket.close(pixlite.BAD_PASSWORD)

    # the stand-in's own log, which isn't Marimapper's
    caplog.set_level(logging.INFO, logger="websockets.server")
    caplog.set_level(logging.DEBUG)  # last, as each sets what is captured
    with listening(answer) as address:
        backend = Backend.__new__(Backend)
        backend.base_url, backend.last_id = f"http://{address}", 0
        with pytest.raises(RuntimeError, match="refused the password") as raised:
            backend._log_in({"authReqd": True})
        backend._hang_up()

    digest = logins[0].partition("auth=")[2]
    assert digest.startswith("9S-9MrKz")
    assert digest not in caplog.text
    assert digest not in str(raised.value)


@pytest.mark.parametrize(
    "answers",
    [
        {"status": 404},
        {"version": {"fwVer": "1"}},
        {"version": ["a router's"]},
        {"version": {"prodFamilyName": "PixLite Mk2", "apiVer": []}},
    ],
)
def test_something_else_at_the_address_is_said_to_be(answers, monkeypatch):
    # nor is there anything where HTTPS would be
    monkeypatch.setattr(pixlite, "TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(pixlite, "SECURE_PORT", a_port_with_nothing_on_it())
    with listening(**answers) as address:
        with pytest.raises(RuntimeError, match="isn't a PixLite Mk3"):
            Backend(address)


def a_port_with_nothing_on_it() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_nothing_at_the_address_is_not_something_else(monkeypatch):
    monkeypatch.setattr(pixlite, "TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(pixlite, "SECURE_PORT", a_port_with_nothing_on_it())
    with pytest.raises(RuntimeError, match="No answer from a PixLite at http://127"):
        Backend(f"127.0.0.1:{a_port_with_nothing_on_it()}")


def test_an_address_that_is_not_secure_says_so():
    """HTTPS typed for a port that only speaks HTTP."""
    with listening() as address:
        with pytest.raises(RuntimeError, match="Could not make a secure connection"):
            Backend(f"https://{address}")


def test_is_driven_by_light_not_through_set_led():
    """V4 drives a backend with light() directly when it has one."""
    from marimapper.backends.backend_utils import check
    from marimapper.workers.backend_loop import lightable

    backend = Backend.__new__(Backend)
    check(backend)
    assert lightable(backend) is backend
