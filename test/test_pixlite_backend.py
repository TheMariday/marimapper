"""The PixLite Mk3 backend against a stand-in for the controller's JSON API.

From James Walton's V3 tests (PR #99), driven through V4's light(led_id).
"""

from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import logging
import ssl
from threading import Thread
from unittest.mock import Mock

import pytest
import requests
import urllib3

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
def asked_for_certificate(monkeypatch, fingerprints):
    """Where a certificate was asked for; there is one wherever that is."""
    asked = []

    def certificate(address, timeout):
        asked.append(address)
        return ssl.DER_cert_to_PEM_cert(A_CERTIFICATE)

    monkeypatch.setattr(ssl, "get_server_certificate", certificate)
    return asked


@pytest.fixture
def controller(monkeypatch, asked_for_certificate):
    state = {"mode": "live", "commands": [], "counts": [2, 0, 3, 0]}

    def request(self, name, params=None):
        state.setdefault("requests", []).append(name)
        if name == "version":
            if state.get("https_only") and self.base_url.startswith("http://"):
                raise pixlite.Unreachable("No answer over plain HTTP")
            return {
                "prodFamilyName": "PixLite Mk3",
                "apiVer": [{"maj": "v1", "min": [0, 9]}],
                "authReqd": state.get("password", False),
            }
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
                raise RuntimeError("PixLite statusRead returned HTTP 400")
        return {"status": {"mode": state["mode"]}}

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
    ["", "ftp://pixlite.local", "http://admin@pixlite.local", "pixlite.local/x"],
)
def test_refuses_what_is_not_a_controller_address(controller, server):
    with pytest.raises(ValueError, match="IP address should be"):
        Backend(server)


@pytest.fixture
def password(controller, monkeypatch):
    """The controller has one, and it's set."""
    monkeypatch.setenv("PIXLITE_PASSWORD", "hunter2")
    controller["password"] = True


def trusted_by(backend) -> str:
    """The one fingerprint its connections will accept."""
    adapter = backend.session.get_adapter(backend.base_url)
    pool = urllib3.HTTPSConnectionPool("pixlite.local")
    adapter.cert_verify(pool, backend.base_url, True, None)
    return pool.assert_fingerprint


@pytest.mark.parametrize(
    "server", ["192.168.0.50", " 192.168.0.50/ ", "http://192.168.0.50"]
)
def test_without_a_password_it_stays_on_plain_http(
    controller, asked_for_certificate, fingerprints, server
):
    backend = Backend(server)
    assert backend.base_url == "http://192.168.0.50"
    assert not fingerprints.exists()
    assert asked_for_certificate == []


@pytest.mark.parametrize(
    ("server", "url"),
    [
        ("192.168.0.50", "https://192.168.0.50:4443"),
        ("192.168.0.50:8080", "https://192.168.0.50:4443"),  # that one is HTTP's
        ("https://192.168.0.50", "https://192.168.0.50:4443"),
        ("https://192.168.0.50:8443", "https://192.168.0.50:8443"),
        ("[fe80::1]", "https://[fe80::1]:4443"),
    ],
)
def test_a_password_moves_it_to_https(password, server, url):
    """Where its hash is sent, and nowhere else."""
    assert Backend(server).api_url == (
        f"{url}/v1.9/?user=admin&auth=9S-9MrKzuG_4jvbEkGKChfSCrxXdyylUH5S89Saj9sc"
    )


def test_https_is_tried_when_plain_http_is_turned_off(controller):
    controller["https_only"] = True
    assert Backend("pixlite.local").base_url == "https://pixlite.local:4443"


def test_nothing_at_either_says_so_of_the_address_typed(controller, monkeypatch):
    controller["https_only"] = True
    monkeypatch.setattr(ssl, "get_server_certificate", Mock(side_effect=OSError))
    with pytest.raises(RuntimeError, match="No answer over plain HTTP"):
        Backend("pixlite.local")


def test_a_password_that_is_not_set_says_where_to(password, monkeypatch):
    monkeypatch.delenv("PIXLITE_PASSWORD")
    with pytest.raises(RuntimeError, match="Set the PIXLITE_PASSWORD"):
        Backend("pixlite.local")


def test_connecting_asks_for_everything_once(password, controller):
    """Each is a third of a second over HTTPS."""
    Backend("pixlite.local")
    assert sorted(controller["requests"]) == [
        "configRead",
        "constantRead",
        "statusRead",
        "version",
    ]


def test_a_wrong_password_is_called_one(password, controller, fingerprints):
    """The controller only says HTTP 400, or hangs up."""
    controller["refuse_login"] = True
    with pytest.raises(RuntimeError, match="refused the password"):
        Backend("pixlite.local")
    assert not fingerprints.exists(), "nothing to remember it for yet"


def test_a_certificate_is_remembered_by_its_address(
    password, fingerprints, asked_for_certificate
):
    backend = Backend("pixlite.local")
    assert trusted_by(backend) == ITS_FINGERPRINT
    assert fingerprints.read_text() == f"pixlite.local:4443 {ITS_FINGERPRINT}\n"
    assert asked_for_certificate == [("pixlite.local", 4443)]

    Backend("pixlite.local")
    assert len(fingerprints.read_text().splitlines()) == 1, "once is enough"
    Backend("other.local")
    assert list(pixlite.read_fingerprints()) == [
        "pixlite.local:4443",
        "other.local:4443",
    ]


def test_a_changed_certificate_is_refused_until_its_line_is_deleted(
    password, fingerprints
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

    fingerprints.write_text(other)  # as an editor may leave it: no last newline
    assert trusted_by(Backend("pixlite.local")) == ITS_FINGERPRINT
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


@pytest.fixture
def unconnected():
    """A backend that has sent nothing, with a stand-in for its connection."""
    backend = Backend.__new__(Backend)
    backend.base_url = "https://pixlite.local:4443"
    backend.api_url = f"{backend.base_url}/v1.9/?user=admin&auth=secret"
    backend.session = Mock(spec=requests.Session)
    return backend


def test_http_success_can_contain_a_controller_rejection(unconnected):
    response = unconnected.session.post.return_value
    response.status_code = 200
    response.json.return_value = {"resp": "modeTestData", "id": 1, "err": {"code": 10}}

    with pytest.raises(PixLiteRequestError, match="modeTestData.*code 10"):
        unconnected._request("modeTestData")


@pytest.mark.parametrize(
    ("failure", "said"),
    [
        (requests.ConnectTimeout, "No answer from a PixLite at https://pixlite.local"),
        (requests.ConnectionError, "No answer from a PixLite at https://pixlite.local"),
    ],
)
def test_no_connection_says_where_and_never_the_password(unconnected, failure, said):
    unconnected.session.post.side_effect = failure(unconnected.api_url)

    with pytest.raises(RuntimeError, match=said) as raised:
        unconnected._request("statusRead")
    assert "secret" not in str(raised.value)


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (404, None),
        (200, ValueError("a router's web page")),
        (200, {"a": 1}),
        (200, {"resp": "version", "result": {"fwVer": "1"}}),
        (
            200,
            {
                "resp": "version",
                "result": {"prodFamilyName": "PixLite Mk2", "apiVer": []},
            },
        ),
    ],
)
def test_something_else_at_the_address_is_said_to_be(unconnected, status, body):
    response = unconnected.session.get.return_value
    response.status_code = status
    response.json.side_effect = [body]

    with pytest.raises(RuntimeError, match="isn't a PixLite Mk3"):
        unconnected._read_version()


def test_nothing_at_the_address_is_not_something_else(unconnected):
    unconnected.session.get.side_effect = requests.ConnectTimeout
    with pytest.raises(RuntimeError, match="No answer"):
        unconnected._read_version()


def test_another_certificate_than_the_one_trusted_is_refused(
    unconnected, asked_for_certificate
):
    unconnected.session.post.side_effect = requests.exceptions.SSLError

    with pytest.raises(RuntimeError, match="may not be your PixLite"):
        unconnected._request("statusRead")


@pytest.mark.parametrize(
    ("failure", "said"),
    [(ssl.SSLError, "Could not make a secure connection"), (OSError, "No answer")],
)
def test_no_certificate_to_read_says_why(unconnected, monkeypatch, failure, said):
    monkeypatch.setattr(ssl, "get_server_certificate", Mock(side_effect=failure))

    with pytest.raises(RuntimeError, match=said):
        unconnected._read_fingerprint()


def test_the_password_s_hash_is_kept_out_of_the_verbose_log(unconnected, caplog):
    """Through a real request, as it is urllib3 that logs the URL."""

    class Refuses(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_error(404)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Refuses)
    Thread(target=server.handle_request, daemon=True).start()
    unconnected.api_url = (
        f"http://127.0.0.1:{server.server_port}/v1.9/?user=admin&auth=secret"
    )
    unconnected.session = requests.Session()

    with caplog.at_level(logging.DEBUG), unconnected.session, server:
        with pytest.raises(RuntimeError, match="HTTP 404"):
            unconnected._request("statusRead")

    assert "user=admin&auth=(hidden)" in caplog.text, "the URL is still logged"
    assert "secret" not in caplog.text


def test_an_answer_that_is_not_json_says_so(unconnected):
    response = unconnected.session.post.return_value
    response.status_code = 200
    response.json.side_effect = requests.JSONDecodeError("no", "<html>", 0)

    with pytest.raises(RuntimeError, match="statusRead returned invalid JSON"):
        unconnected._request("statusRead")


def test_the_connection_is_put_down_even_if_live_mode_is_not_reached(unconnected):
    unconnected.in_test_mode = True
    unconnected.session.post.side_effect = requests.ConnectionError

    with pytest.raises(RuntimeError, match="No answer"):
        unconnected.close()
    unconnected.session.close.assert_called_once()


def test_is_driven_by_light_not_through_set_led():
    """V4 drives a backend with light() directly when it has one."""
    from marimapper.backends.backend_utils import check
    from marimapper.workers.backend_loop import lightable

    backend = Backend.__new__(Backend)
    check(backend)
    assert lightable(backend) is backend
