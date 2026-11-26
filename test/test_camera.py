import threading
import time
from argparse import ArgumentTypeError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy
import pytest
from unittest.mock import Mock
from marimapper.camera import Camera, is_network_stream, parse_device
from utils import get_test_dir


def test_valid_device():

    cam = Camera(
        get_test_dir("MariMapper-Test-Data/9_point_box/cam_0/capture_%04d.png")
    )

    image = cam.read()

    assert image.shape[0] == 480
    assert image.shape[1] == 640
    assert image.shape[2] >= 3


def test_invalid_device():

    with pytest.raises(RuntimeError):
        Camera(device_id="bananas")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("0", 0),
        ("1", 1),
        (" 2 ", 2),
        ("http://192.168.1.20:8080/mjpegfeed", "http://192.168.1.20:8080/mjpegfeed"),
        (" http://phone.local:4747/video ", "http://phone.local:4747/video"),
        ("http://[fe80::1]:4747/video", "http://[fe80::1]:4747/video"),
        ("rtsp://camera.local/stream", "rtsp://camera.local/stream"),
        ("RTMP://camera.local/live", "RTMP://camera.local/live"),
    ],
)
def test_parse_device(text, expected):
    assert parse_device(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "-1", "192.168.1.20:4747", "http://", "ftp://camera.local/x", "not a device"],
)
def test_parse_device_rejects_garbage(text):
    with pytest.raises(ArgumentTypeError):
        parse_device(text)


def test_is_network_stream():
    assert is_network_stream("http://192.168.1.20:4747/video")
    assert is_network_stream("RTSP://camera.local/stream")
    assert not is_network_stream(0)
    assert not is_network_stream("capture_%04d.png")


class _FakeStream(BaseHTTPRequestHandler):
    """Serves an MJPEG stream on /video, the way many IP cameras and phone apps do."""

    jpeg = b""

    def do_GET(self):
        if self.path != "/video":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()
        header = b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n"
        try:
            while True:
                self.wfile.write(header % len(self.jpeg) + self.jpeg + b"\r\n")
                time.sleep(0.02)
        except OSError:
            pass  # the camera disconnected

    def log_message(self, *args):
        pass


@pytest.fixture
def fake_stream():
    picture = numpy.zeros((480, 640, 3), dtype=numpy.uint8)
    picture[200:280, 300:380] = 255  # a bright square, like a lit LED
    _FakeStream.jpeg = cv2.imencode(".jpg", picture)[1].tobytes()

    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeStream)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def test_network_device(fake_stream):

    cam = Camera(parse_device(f"http://127.0.0.1:{fake_stream}/video"))

    image = cam.read()

    assert image.shape[0] == 480
    assert image.shape[1] == 640
    assert image.shape[2] >= 3
    assert image[240, 340].min() > 200  # the bright square made it through
    assert image[10, 10].max() < 50  # and so did the dark background


def test_unreachable_network_device(monkeypatch):
    from marimapper import camera as camera_module

    # nothing listens on port 1, so there is nothing to wait five seconds for
    monkeypatch.setattr(camera_module, "NETWORK_TIMEOUT_MS", 500)

    with pytest.raises(RuntimeError, match="Failed to connect to stream"):
        Camera(parse_device("http://127.0.0.1:1/video"))


# -------------------------------------- a webcam, with its capture faked


class FakeCapture:
    """A cv2.VideoCapture whose settings take, or not, as told."""

    refuses = set()  # properties it will not set
    opens = True
    frames = True

    def __init__(self, device, method=None, params=None):
        self.device, self.method = device, method
        self.values = {
            cv2.CAP_PROP_AUTOFOCUS: 1,
            cv2.CAP_PROP_FOCUS: 20,
            cv2.CAP_PROP_AUTO_EXPOSURE: 3,
            cv2.CAP_PROP_EXPOSURE: -5,
            cv2.CAP_PROP_GAIN: 64,
        }
        self.set_calls = []

    def isOpened(self):
        return FakeCapture.opens

    def get(self, prop):
        return self.values.get(prop, 0)

    def set(self, prop, value):
        self.set_calls.append((prop, value))
        if prop in FakeCapture.refuses:
            return False
        self.values[prop] = value
        return True

    def read(self):
        if not FakeCapture.frames:
            return False, None
        return True, numpy.zeros((4, 4, 3), dtype=numpy.uint8)


@pytest.fixture
def webcam(monkeypatch):
    from marimapper import camera as camera_module

    FakeCapture.refuses, FakeCapture.opens, FakeCapture.frames = set(), True, True
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", FakeCapture)
    return Camera


def test_a_webcam_is_opened_by_the_first_method_that_works(webcam):
    cam = webcam(0)

    assert cam.device.method == cv2.CAP_DSHOW


def test_a_webcam_that_will_not_open_says_which(webcam):
    FakeCapture.opens = False

    with pytest.raises(RuntimeError, match="camera 3"):
        webcam(3)


def test_settings_reach_the_capture_and_reset_puts_them_back(webcam):
    """What a scan changes on the way in, reset() undoes on the way out."""
    cam = webcam(0)

    cam.set_autofocus(0, 0)
    cam.set_exposure_mode(1)
    cam.set_gain(0)
    assert cam.set_exposure(-11) is True
    assert cam.get_exposure() == -11 and cam.get_gain() == 0

    cam.reset()

    assert (cam.get_af_mode(), cam.get_focus()) == (1, 20)
    assert (cam.get_exposure_mode(), cam.get_exposure(), cam.get_gain()) == (3, -5, 64)


def test_a_camera_that_ignores_exposure_says_so_rather_than_failing(webcam):
    """A network stream, or a webcam that keeps its own: noted, not fatal."""
    FakeCapture.refuses = {cv2.CAP_PROP_EXPOSURE, cv2.CAP_PROP_GAIN}
    cam = webcam(0)

    assert cam.set_exposure(-11) is False
    cam.set_gain(0)  # refused too, and only logged


def test_a_camera_with_no_frame_to_give_raises(webcam):
    cam = webcam(0)
    FakeCapture.frames = False

    with pytest.raises(Exception, match="Failed to read image"):
        cam.read()


def test_eating_reads_and_throws_away(webcam):
    cam = webcam(0)

    cam.eat(5)  # nothing to check but that it reads without complaint


# ------------------------------- asking a webcam for a size and format (PR 99)


@pytest.fixture
def mock_capture(monkeypatch):
    device = Mock()
    device.isOpened.return_value = True
    device.get.return_value = 0
    device.set.return_value = True
    device.read.return_value = (True, numpy.zeros((1080, 1920, 3), numpy.uint8))
    monkeypatch.setattr(cv2, "VideoCapture", lambda *args: device)
    return device


def test_requested_resolution_checks_actual_frame(mock_capture):
    cam = Camera(1, resolution=(1920, 1080), fourcc="MJPG")
    assert cam.read().shape == (1080, 1920, 3)
    assert mock_capture.set.call_args_list == [
        ((cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG")),),
        ((cv2.CAP_PROP_FRAME_WIDTH, 1920),),
        ((cv2.CAP_PROP_FRAME_HEIGHT, 1080),),
    ]


def test_resolution_fallback_is_rejected_and_camera_released(mock_capture):
    with pytest.raises(RuntimeError, match="3840x2160.*1920x1080"):
        Camera(1, resolution=(3840, 2160))
    mock_capture.release.assert_called_once()


def test_capture_format_rejection_releases_camera(mock_capture):
    mock_capture.set.return_value = False
    with pytest.raises(RuntimeError, match="capture format"):
        Camera(1, fourcc="MJPG")
    mock_capture.release.assert_called_once()


def test_requested_resolution_requires_readable_frame(mock_capture):
    mock_capture.read.return_value = (False, None)
    with pytest.raises(Exception, match="Failed to read image"):
        Camera(1, resolution=(1920, 1080))
    mock_capture.release.assert_called_once()


@pytest.mark.parametrize("resolution", [(0, 1080), (1920, -1), (1920,)])
def test_invalid_resolution(resolution):
    with pytest.raises(ValueError, match="resolution"):
        Camera(1, resolution=resolution)


def test_network_stream_resolution_must_be_set_at_source():
    with pytest.raises(ValueError, match="local webcam"):
        Camera("http://camera.local/video", resolution=(1920, 1080))
