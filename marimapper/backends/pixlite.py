"""Advatek PixLite Mk3, through its test-data mode: one logical pixel lit at a
time, the controller's saved configuration left as it was.

Originally written by James Walton for V3 (PR #99), ported to V4's backends.
"""

from base64 import urlsafe_b64encode
from hashlib import sha256
import logging
from multiprocessing import get_logger
import os
import re
import ssl
from urllib.parse import SplitResult, urlsplit

import requests
from requests.adapters import HTTPAdapter

from marimapper.ui.project import data_directory

logger = get_logger()

# what a pixel of each color type is sent: red, green and blue, then any whites
COLOR_CHANNELS = {"RGB": 3, "RGBW": 4, "RGBWX": 5}

# in place of the lit LED: before the first command, or after one that failed
UNKNOWN = -1

# where a PixLite listens for HTTPS
SECURE_PORT = 4443

# the certificate trusted at each address, a line each: address, fingerprint.
# For every project, and a line deleted by hand is a certificate forgotten
FINGERPRINTS = data_directory().parent / "pixlite_fingerprints.txt"


def hide_auth(record: logging.LogRecord) -> bool:
    """Every URL requested is logged with --verbose, and a PixLite's holds its
    password's hash, which is as good as the password."""
    record.msg = re.sub(r"([?&]auth=)[^&\s]+", r"\1(hidden)", record.getMessage())
    record.args = ()
    return True


# where requests' URLs are logged from
logging.getLogger("urllib3.connectionpool").addFilter(hide_auth)


def read_fingerprints() -> dict:
    """{address: fingerprint}. A file that is there but can't be read is an
    error: taken for an empty one, anything would be trusted."""
    try:
        text = FINGERPRINTS.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    lines = (line.split() for line in text.splitlines())
    return {line[0]: line[-1].lower() for line in lines if line}


class TrustOnly(HTTPAdapter):
    """Trust the one certificate with this fingerprint, and no other.

    A PixLite's own certificate can't pass the usual checks, whoever is
    trusted: it doesn't hold its address, or say it is for a web server."""

    def __init__(self, fingerprint: str):
        super().__init__()
        self.fingerprint = fingerprint

    def cert_verify(self, conn, url, verify, cert) -> None:
        conn.assert_fingerprint = self.fingerprint
        conn.cert_reqs = "CERT_NONE"  # the fingerprint is checked in its place


class PixLiteRequestError(RuntimeError):
    """The controller explicitly rejected a request."""


class Unreachable(RuntimeError):
    """Nothing to talk to at that address, or nothing that can be trusted."""


class Backend:
    """Use PixLite Mk3 test-data mode to illuminate one logical pixel at a time."""

    # saved in projects: never rename it
    name = "PixLite"
    settings = [
        (
            "server",
            "IP address",
            "192.168.0.50",
            "The PixLite's IP address or host name. If it has a password, set the "
            "PIXLITE_PASSWORD environment variable before starting Marimapper.",
        ),
        (
            "brightness",
            "Brightness",
            64,
            "How bright the lit LED is. Set it before you connect. Only for "
            "scanning: the controller's saved intensity is left alone.",
            range(1, 256),
        ),
    ]

    def __init__(self, server: str, brightness: int = 64):
        if not 1 <= brightness <= 255:
            raise ValueError("PixLite brightness must be between 1 and 255")
        self.brightness = brightness
        self.lit = UNKNOWN  # the one LED lit, or None once all are out
        self.in_test_mode = False
        self.new_fingerprint = ""  # a line for the file, if there is one to add
        # for the certificate it trusts: a PixLite hangs up after every reply, so
        # this can't save connecting again for each request
        self.session = requests.Session()
        url = self._read_address(str(server).strip())
        try:
            mode = self._log_in(self._find(url))
            self._remember()
            # said on Connect, rather than by an LED that never lights
            self._check_mode(mode)
            self._read_layout()
        except Exception:
            self.session.close()
            raise

    @staticmethod
    def _read_address(server: str) -> SplitResult:
        """An IP address or host name, or a whole URL."""
        url = urlsplit(server if "://" in server else f"http://{server}")
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or url.path not in ("", "/")
            or url.query
            or url.fragment
        ):
            raise ValueError(
                "IP address should be the PixLite's IP address or host name, "
                "such as 192.168.0.50"
            )
        return url

    def _find(self, url: SplitResult) -> dict:
        """The controller's version, and from here on the way to talk to it:
        HTTPS if it has a password, or only answers there.

        Nothing vouches for what plain HTTP says, but the password is only ever
        sent over HTTPS, to a certificate that is trusted."""
        version = no_plain = None
        if url.scheme == "http":
            self.base_url = f"http://{url.netloc}"
            try:
                version = self._read_version()
                if not version["authReqd"]:
                    return version
            except RuntimeError as failure:
                no_plain = failure

        host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
        port = url.port if url.scheme == "https" and url.port else SECURE_PORT
        self.base_url = f"https://{host}:{port}"
        try:
            fingerprint = self._read_fingerprint()
        except RuntimeError as failure:
            # nothing there either: what was asked for is what to say
            raise (no_plain or failure) from None
        self._trust(f"{host}:{port}", fingerprint)
        return version or self._read_version()

    def _read_version(self) -> dict:
        """Raises if what answers isn't a PixLite this can drive."""
        try:
            version = self._request("version")
            if version["prodFamilyName"] == "PixLite Mk3" and any(
                api["maj"] == "v1" and api["min"][0] <= 9 <= api["min"][1]
                for api in version["apiVer"]
            ):
                return version
        except Unreachable:
            raise
        except (RuntimeError, LookupError, TypeError):
            pass  # a router's web page, say
        raise RuntimeError(
            f"What answered at {self.base_url} isn't a PixLite Mk3 with API v1.9"
        )

    def _trust(self, address: str, fingerprint: str) -> None:
        """Only this certificate from here on, unless another was remembered."""
        before = read_fingerprints().get(address)
        if before not in (None, fingerprint):
            raise RuntimeError(
                f"The PixLite at {address} has a different certificate from last time, "
                "so this may not be your PixLite. If you know why it changed, delete "
                f"the line for {address} from {FINGERPRINTS} and connect again"
            )
        if before is None:
            self.new_fingerprint = f"{address} {fingerprint}\n"
        self.session.mount("https://", TrustOnly(fingerprint))

    def _remember(self) -> None:
        """A certificate seen for the first time, once it has proved any use."""
        if not self.new_fingerprint:
            return
        FINGERPRINTS.parent.mkdir(parents=True, exist_ok=True)
        with FINGERPRINTS.open("a+", encoding="utf-8") as file:
            file.seek(0)
            before = file.read()
            if before and not before.endswith("\n"):
                file.write("\n")  # edited by hand, its last line has no end
            file.write(self.new_fingerprint)

    def _read_mode(self) -> str:
        return self._request("statusRead", {"path": ["mode"]})["status"]["mode"]

    def _log_in(self, version: dict) -> str:
        """Returns the mode it is in, asked for to see the password accepted."""
        # The E16-S rejects modeTestData for the operator account.
        self.api_url = f"{self.base_url}/v1.9/?user=admin"
        if version["authReqd"]:
            password = os.environ.get("PIXLITE_PASSWORD")
            if not password:
                raise RuntimeError(
                    "This PixLite has a password. Set the PIXLITE_PASSWORD "
                    "environment variable, then start Marimapper again"
                )
            digest = urlsafe_b64encode(sha256(password.encode("utf-8")).digest())
            # Mk3 expects the Base64URL hash without URL escaping.
            self.api_url += f"&auth={digest.decode('ascii').rstrip('=')}"
        try:
            return self._read_mode()
        except RuntimeError:
            if not version["authReqd"]:
                raise
            # it has just answered without one, so this is the password: a wrong
            # one gets HTTP 400, or no reply at all
            raise RuntimeError(
                "The PixLite refused the password in PIXLITE_PASSWORD. Check it "
                "is the admin password, then set it and start Marimapper again"
            ) from None

    def _check_mode(self, mode: str) -> None:
        """Refuse to interrupt playback, or anything else but live mode.

        Test mode is let through, and put back to live on Disconnect: it is
        where a scan that never got to disconnect leaves the controller."""
        if mode not in ("live", "testData"):
            raise RuntimeError(
                f"PixLite must be in live mode before scanning, but it is in {mode} mode"
            )
        self.in_test_mode = mode == "testData"

    def _read_layout(self) -> None:
        """The color type, and how many logical LEDs are on each port."""
        config = self._request(
            "configRead",
            {
                "path": [
                    "pix.colorType",
                    "pix.expand",
                    "pixPort.pixCount",
                    "pixPort.nullPix",
                    "pixPort.group",
                ]
            },
        )["config"]
        constants = self._request("constantRead", {"path": ["dev.pixPorts"]})[
            "constant"
        ]
        pixel = config["pix"]
        color_type = pixel["colorType"]
        if color_type not in COLOR_CHANNELS:
            raise RuntimeError(
                f"PixLite color type {color_type} is not supported, "
                f"only {', '.join(COLOR_CHANNELS)}"
            )
        self.color_channels = COLOR_CHANNELS[color_type]
        # The config arrays can include entries for inactive expanded ports.
        port_count = constants["dev"]["pixPorts"] * (2 if pixel["expand"] else 1)
        ports = config["pixPort"]
        if any(
            len(ports[key]) < port_count for key in ("pixCount", "nullPix", "group")
        ):
            raise RuntimeError(
                "PixLite returned an incomplete pixel port configuration"
            )

        # Keep empty entries so list position still identifies the physical port.
        self.counts = []
        for index in range(port_count):
            count = ports["pixCount"][index]
            if count == 0:
                self.counts.append(0)
                logger.info("PixLite port %d: unused", index + 1)
                continue
            null = ports["nullPix"][index]
            group = ports["group"][index]
            if not 0 <= null <= count or group < 1:
                raise RuntimeError(
                    f"PixLite port {index + 1} has invalid pixel settings"
                )
            # Null pixels consume physical positions but do not belong to a group.
            # Round up so a short group at the end still gets an LED index, as
            # does a group longer than its port.
            logical_count = (count - null + group - 1) // group
            self.counts.append(logical_count)
            logger.info(
                "PixLite port %d: %d physical, %d null, group %d, %d logical LEDs",
                index + 1,
                count,
                null,
                group,
                logical_count,
            )
        if not self.led_count:
            raise RuntimeError("PixLite has no scannable pixels")
        logger.info(
            "PixLite: %d output ports, %s, %d LEDs total",
            port_count,
            color_type,
            self.led_count,
        )

    def _read_fingerprint(self) -> str:
        """Of whatever certificate is there, sending it nothing."""
        url = urlsplit(self.base_url)
        try:
            certificate = ssl.get_server_certificate(
                (url.hostname, url.port), timeout=3
            )
        except ssl.SSLError:
            raise Unreachable(
                f"Could not make a secure connection to {self.base_url}"
            ) from None
        except (OSError, ValueError):
            raise Unreachable(f"No answer from a PixLite at {self.base_url}") from None
        return sha256(ssl.PEM_cert_to_DER_cert(certificate)).hexdigest()

    def _request(self, name: str, params: dict | None = None) -> dict:
        # The URL holds the password's hash, so no message repeats what requests says.
        try:
            if name == "version":
                response = self.session.get(
                    f"{self.base_url}/ver", timeout=3, allow_redirects=False
                )
            else:
                payload = {"req": name, "id": 1}
                if params is not None:
                    payload["params"] = params
                response = self.session.post(
                    self.api_url, json=payload, timeout=3, allow_redirects=False
                )
        except requests.exceptions.SSLError:
            self._read_fingerprint()  # raises if the certificate isn't the trouble
            raise Unreachable(
                f"The certificate at {self.base_url} changed while connected, so this "
                "may not be your PixLite"
            ) from None
        except (requests.RequestException, ValueError):
            raise Unreachable(f"No answer from a PixLite at {self.base_url}") from None
        if response.status_code != 200:
            raise RuntimeError(f"PixLite {name} returned HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError:
            raise RuntimeError(f"PixLite {name} returned invalid JSON") from None
        if (
            not isinstance(body, dict)
            or body.get("resp") != name
            or (name != "version" and body.get("id") != 1)
        ):
            raise RuntimeError(f"PixLite returned an invalid {name} reply")
        error = body.get("err")
        # HTTP 200 confirms delivery. A controller rejection is in the JSON body.
        if isinstance(error, dict):
            raise PixLiteRequestError(
                f"PixLite rejected {name} (code {error.get('code')})"
            )
        if not isinstance(body.get("result"), dict):
            raise RuntimeError(f"PixLite returned no result for {name}")
        return body["result"]

    @property
    def led_count(self) -> int:
        """Logical LEDs on every port, for numbering them across ports."""
        return sum(self.counts)

    def _set_color(self, port: int, pixel: int, brightness: int) -> None:
        was_in_test_mode = self.in_test_mode
        if not was_in_test_mode:
            # it may have changed since Connect
            self._check_mode(self._read_mode())
            # A request can take effect even if its response is lost.
            self.in_test_mode = True

        color = [brightness] * 3 + [0] * (self.color_channels - 3)
        try:
            result = self._request(
                "modeTestData",
                {
                    "op": "setColor",
                    "color": color,
                    "colorRes": "8Bit",
                    "pixPortNum": port,
                    "pixNum": pixel,
                },
            )
        except PixLiteRequestError:
            # An explicit rejection of the first command leaves live mode intact.
            self.in_test_mode = was_in_test_mode
            raise
        if result["status"]["mode"] != "testData":
            raise RuntimeError("PixLite did not enter test-data mode")

    def _light_one(self, led_index: int) -> None:
        """Translate a global zero-based LED index to a port and local pixel."""
        if not 0 <= led_index < self.led_count:
            raise IndexError(f"PixLite LED index out of range: {led_index}")
        for port, count in enumerate(self.counts, start=1):
            if led_index < count:
                # Management Guide V20260618, section 7.1: test mode applies
                # null pixels, grouping, zigzag and reverse on the controller.
                # Send the one-based logical index without remapping it here.
                self._set_color(port, led_index + 1, self.brightness)
                return
            led_index -= count

    def _blackout(self) -> None:
        # Zero selects every port and pixel in test-data mode.
        self._set_color(0, 0, 0)

    def light(self, led_id: int | None) -> None:
        """That LED lit and every other one out; None: all out.

        All out is one request for the whole controller, sent every time it is
        asked for, as an "off" can be lost on its way."""
        was_lit, self.lit = self.lit, UNKNOWN  # until every command is through
        if led_id is None or was_lit not in (None, led_id):
            self._blackout()
        if led_id is not None:
            self._light_one(led_id)
        self.lit = led_id

    def close(self) -> None:
        """Back to live mode, on Disconnect."""
        try:
            if self.in_test_mode:
                result = self._request("modeLive")
                if result["status"]["mode"] != "live":
                    raise RuntimeError("PixLite did not return to live mode")
                self.in_test_mode = False
        finally:
            self.session.close()
