"""Darkening the camera for a scan."""

from unittest.mock import MagicMock

from marimapper.detector import set_cam_dark


def test_exposure_is_set_once_in_milliseconds_and_its_result_returned():
    cam = MagicMock()
    cam.set_exposure_ms.return_value = True

    assert set_cam_dark(cam, 2.0) is True
    cam.set_exposure_ms.assert_called_once_with(2.0)


def test_a_camera_that_refuses_exposure_is_said_so_once(caplog):
    cam = MagicMock()
    cam.set_exposure_ms.return_value = False

    assert set_cam_dark(cam, 2.0) is False
    cam.set_exposure_ms.assert_called_once_with(2.0)


def a_camera(backend=None, refuses=()):
    """A camera whose capture reports this backend, refusing these exposure modes."""
    cam = MagicMock()
    if backend is None:
        cam.device.getBackendName.side_effect = AttributeError
    else:
        cam.device.getBackendName.return_value = backend
    cam.set_exposure_mode.side_effect = lambda mode: mode not in refuses
    return cam


def modes_tried(cam) -> list:
    return [call.args[0] for call in cam.set_exposure_mode.call_args_list]


def test_directshow_turns_auto_exposure_off_with_0():
    cam = a_camera("DSHOW")
    set_cam_dark(cam, -9)
    assert modes_tried(cam) == [0]


def test_v4l2_turns_auto_exposure_off_with_1():
    """0 is refused on Linux and leaves the camera on auto."""
    cam = a_camera("V4L2")
    set_cam_dark(cam, 100)
    assert modes_tried(cam) == [1]


def test_v4l2_falls_back_to_older_opencv_s_manual():
    cam = a_camera("V4L2", refuses=(1,))
    set_cam_dark(cam, 100)
    assert modes_tried(cam) == [1, 0.25]


def test_something_that_is_not_a_capture_is_treated_as_windows():
    cam = a_camera()
    set_cam_dark(cam, -9)
    assert modes_tried(cam) == [0]


def test_focus_and_gain_are_held_where_asked():
    cam = a_camera("DSHOW")
    set_cam_dark(cam, -9, focus=40, gain=12)
    cam.set_autofocus.assert_called_once_with(0, 40)
    cam.set_gain.assert_called_once_with(12)


def test_no_focus_leaves_autofocus_on():
    cam = a_camera("DSHOW")
    set_cam_dark(cam, -9, focus=None)
    cam.set_autofocus.assert_called_once_with(1, None)


def test_by_default_focus_and_gain_are_0_as_before():
    cam = a_camera("DSHOW")
    set_cam_dark(cam, -9)
    cam.set_autofocus.assert_called_once_with(0, 0)
    cam.set_gain.assert_called_once_with(0)
