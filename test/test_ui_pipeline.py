"""Tests for the UI/pipeline seam that need no camera.

What a camera-loop message means is translate()'s, tested on its own. The
pipeline is built from stand-in loops handed to it, so what it does with
them is tested without starting anything real.
"""

import time

import pytest

from marimapper.led import LED2D, Point2D
from marimapper.processes.queues import DetectionControlEnum, FrameQueue, Moved
from marimapper.ui.commands import CommandQueue, describe
from marimapper.ui.pipeline import Pipeline, translate
from marimapper.ui.pipeline_events import (
    Reconstructed,
    CameraSpec,
    Detected,
    Frame,
    PipelineError,
    ScanFailed,
    ScanFinished,
)


def poll_until(pipeline, count=1, timeout=5.0):
    """Poll until `count` events have arrived, collecting them all.

    A multiprocessing queue hands items to a feeder thread, so empty() can
    briefly lag a put, and two puts can land in different polls. The app loop
    simply picks them up on its next tick; a test has to keep polling rather
    than assume one is enough.
    """
    events = []
    deadline = time.time() + timeout
    while time.time() < deadline and len(events) < count:
        events.extend(pipeline.poll())
        time.sleep(0.01)
    return events


def test_command_queue_drains_in_order():
    done = []
    commands = CommandQueue()
    commands.later(done.append, "first")
    commands.later(done.append, "second")

    calls = commands.drain()
    assert [describe(call) for call in calls] == ["append", "append"]

    for call in calls:
        call()
    assert done == ["first", "second"]
    assert commands.drain() == []


def test_a_hit_carries_where_it_was_seen():
    """The scene draws the scan as it happens, so the point has to survive."""
    found = translate(
        DetectionControlEnum.DETECT,
        LED2D(led_id=4, view_id=2, point=Point2D(0.25, 0.75)),
    )

    assert found == Detected(4, found=True, view_id=2, point=(0.25, 0.75))


def test_a_miss_has_no_point_to_carry():
    assert translate(DetectionControlEnum.SKIP, 5) == Detected(5, found=False)


@pytest.mark.parametrize(
    "control, data, finished",
    [
        (DetectionControlEnum.DONE, 2, ScanFinished(view_id=2, kept=True)),
        (DetectionControlEnum.DELETE, 2, ScanFinished(view_id=2, kept=False)),
        (DetectionControlEnum.STOPPED, 2, ScanFinished(2, kept=True, stopped=True)),
        (
            DetectionControlEnum.MOVED,
            Moved(2, distance=0.03),
            ScanFinished(2, kept=True, moved=True, moved_by=0.03),
        ),
    ],
)
def test_every_way_a_scan_ends_is_told_apart(control, data, finished):
    assert translate(control, data) == finished


def test_a_failure_comes_with_a_message():
    failed = translate(DetectionControlEnum.FAIL, None)

    assert isinstance(failed, ScanFailed)
    assert failed.message


def test_a_failure_part_way_through_says_why():
    """An LED that would not go out names itself, rather than the check before
    the scan."""
    why = "LED 4 was still lit after being turned off 3 times, so the scan stopped."

    assert translate(DetectionControlEnum.FAIL, why).message == why


def test_a_lost_camera_says_why():
    from marimapper.ui.pipeline_events import CameraLost

    lost = translate(DetectionControlEnum.LOST, "Failed to read image")

    assert lost == CameraLost("Failed to read image")


def test_a_message_nobody_knows_is_not_quietly_dropped():
    with pytest.raises(ValueError):
        translate("something new", None)


class Speaks:
    """A camera loop that hands back the queue it was told to report into."""

    output = None

    @classmethod
    def open(cls, **_kwargs):
        return cls()

    def add_output_queue(self, output):
        Speaks.output = output

    def start(self):
        pass

    def is_alive(self):
        return True

    def stop(self):
        pass

    def join(self, timeout=None):
        pass


def test_what_the_camera_reports_comes_out_of_poll_in_order():
    pipeline = Pipeline(camera_loop=Speaks)
    pipeline.open_camera(CameraSpec(device=0))

    Speaks.output.put(DetectionControlEnum.SKIP, 5)
    Speaks.output.put(DetectionControlEnum.DONE, 0)

    assert poll_until(pipeline, count=2) == [
        Detected(5, found=False),
        ScanFinished(view_id=0, kept=True),
    ]


def test_poll_is_empty_when_nothing_happened():
    assert Pipeline().poll() == []


def test_frame_queue_keeps_only_the_newest():
    frames = FrameQueue()
    frames.put(b"first")
    frames.put(b"second")  # dropped rather than queued behind the first

    pipeline = Pipeline()
    pipeline._frames = frames

    assert poll_until(pipeline) == [Frame(b"first")]
    assert frames.empty()


# -------------------------------------------- a backend with no camera yet


class Alive:
    def is_alive(self):
        return True


class Dead:
    def is_alive(self):
        return False


def test_a_backend_with_no_camera_is_connected_but_not_running():
    """You light LEDs to aim a camera, so the backend has to work first."""
    pipeline = Pipeline()
    pipeline._backend = Alive()

    assert pipeline.connected() is True
    assert pipeline.running() is False


def test_nothing_was_lost_when_no_camera_was_opened():
    pipeline = Pipeline()

    assert pipeline.camera_alive() is True  # vacuously, and that is the point


def test_a_dead_camera_is_noticed():
    pipeline = Pipeline()
    pipeline._camera = Dead()

    assert pipeline.camera_alive() is False


def test_a_live_camera_is_the_one_that_was_opened():
    pipeline = Pipeline()
    pipeline._camera = Alive()
    pipeline._device = 3

    assert pipeline.live_device() == 3


def test_a_dead_camera_is_not_live():
    pipeline = Pipeline()
    pipeline._camera = Dead()
    pipeline._device = 3

    assert pipeline.live_device() is None


def test_scanning_without_a_camera_says_what_is_missing():
    pipeline = Pipeline()
    pipeline._backend = Alive()

    with pytest.raises(PipelineError, match="No camera"):
        pipeline.start_scan([0, 1], view_id=0)


# ------------------------------- the camera and the backend, opened separately


class Stoppable(Alive):
    """A process that notices being asked to stop."""

    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True

    def join(self, timeout=None):
        pass


def test_stopping_the_backend_leaves_the_camera_open():
    pipeline = Pipeline()
    pipeline._backend, pipeline._camera = Stoppable(), Alive()
    pipeline._device = 2

    pipeline.stop_backend()

    assert pipeline.connected() is False
    assert pipeline.live_device() == 2


def test_stopping_the_camera_leaves_the_backend_connected():
    pipeline = Pipeline()
    pipeline._backend, pipeline._camera = Alive(), Stoppable()

    pipeline.stop_camera()

    assert pipeline.live_device() is None
    assert pipeline.connected() is True


def test_a_closed_camera_takes_its_unread_detections_with_it():
    """One arriving late would be filed against whichever view scans next."""
    pipeline = Pipeline(camera_loop=Speaks)
    pipeline.open_camera(CameraSpec(device=0))
    Speaks.output.put(DetectionControlEnum.DETECT, LED2D(0, 0, Point2D(0.5, 0.5)))

    pipeline.stop_camera()

    assert poll_until(pipeline, count=1, timeout=0.5) == []


def test_a_camera_closing_is_not_the_pipeline_falling_over():
    """Cameras are swapped while connected now; that is not a failure."""
    pipeline = Pipeline()
    pipeline._backend = Alive()

    assert pipeline.poll() == []


# ---------------------------------------- connecting does not reopen the camera


class FakeDriver:
    """An LED driver that opened, as backend_factory() returns."""

    def get_led_count(self):
        return 42


class FakeProcess:
    """Records how it was built and what it was asked to do."""

    built: list = []

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.requests: list = []
        self.dark: list = []
        type(self).built.append(self)

    @classmethod
    def open(cls, **kwargs):
        """Stands in for a camera that opened, as CameraLoop.open does."""
        return cls(**kwargs)

    def start(self):
        pass

    def is_alive(self):
        return True

    def stop(self):
        pass

    def join(self, timeout=None):
        pass

    def add_output_queue(self, queue):
        pass

    def set_dark(self, on):
        self.dark.append(on)

    def scan(self, *args):
        self.requests.append(args)

    def stop_scan(self):
        self.stopped_scan = True


@pytest.fixture
def fakes():
    class FakeCamera(FakeProcess):
        built: list = []

    class FakeBackend(FakeProcess):
        built: list = []

    return FakeCamera, FakeBackend


def piped(fakes, **more) -> Pipeline:
    """A pipeline built from the stand-in loops."""
    camera, backend = fakes
    return Pipeline(camera_loop=camera, backend_loop=backend, **more)


def test_connecting_leaves_the_camera_that_is_already_open(fakes):
    """The whole point: opening a camera is slow, and once is enough."""
    camera, backend = fakes
    pipeline = piped(fakes)
    pipeline.open_camera(CameraSpec(device=0))
    opened = pipeline._camera

    pipeline.start(backend_factory=FakeDriver)

    assert len(camera.built) == 1, "the camera was opened again to connect"
    assert pipeline._camera is opened
    assert len(backend.built) == 1
    assert pipeline.running() is True


def test_the_camera_drives_the_scan_and_is_handed_the_backend(fakes):
    """One side runs the sweep; the backend is only ever asked."""
    camera, backend = fakes
    pipeline = piped(fakes)
    pipeline.open_camera(CameraSpec(device=0))
    pipeline.start(backend_factory=FakeDriver, check_movement=False)

    pipeline.start_scan([0, 1, 2], view_id=7)

    assert camera.built[0].requests == [([0, 1, 2], 7, False, backend.built[0], 0.01)]
    assert backend.built[0].requests == [], "the backend was told to sweep too"


def test_stop_scan_goes_to_the_camera_driving_it(fakes):
    pipeline = piped(fakes)
    pipeline.open_camera(CameraSpec(device=0))

    pipeline.abort_scan()

    assert pipeline._camera.stopped_scan is True


def test_stop_scan_with_no_camera_is_quiet():
    Pipeline().abort_scan()


def test_a_backend_that_stops_answering_mid_scan_is_put_down_without_waiting():
    """It may be stuck in its driver for good; joining it would hang the UI."""
    from marimapper.ui.pipeline_events import PipelineStopped

    class Stuck:
        """A backend loop whose driver never comes back."""

        def __init__(self, _driver):
            self.stopped = False

        def start(self):
            pass

        def is_alive(self):
            return True

        def stop(self):
            self.stopped = True

        def join(self, timeout=None):
            raise AssertionError("it waited on a stuck backend")

    pipeline = Pipeline(camera_loop=Speaks, backend_loop=Stuck)
    pipeline.open_camera(CameraSpec(device=0))
    pipeline.start(backend_factory=FakeDriver)
    stuck = pipeline._backend

    Speaks.output.put(DetectionControlEnum.UNANSWERED, "no answer within 5s")
    events = poll_until(pipeline)

    assert events == [
        PipelineStopped(
            "The LED backend stopped answering mid-scan: no answer within 5s."
        )
    ]
    assert stuck.stopped, "it was not told to stop"
    assert pipeline.connected() is False
    assert pipeline.live_device() == 0, "the camera was put down with it"


def test_a_camera_can_be_swapped_without_dropping_the_backend(fakes):
    camera, backend = fakes
    pipeline = piped(fakes)
    pipeline.open_camera(CameraSpec(device=0))
    pipeline.start(backend_factory=FakeDriver)

    pipeline.open_camera(CameraSpec(device=1))

    assert len(camera.built) == 2
    assert pipeline.live_device() == 1
    assert pipeline.connected() is True


def test_a_backend_that_will_not_open_says_what_went_wrong(fakes):
    """It used to time out behind a queue and blame the wiring."""

    def refuses():
        raise RuntimeError("no device on COM7")

    pipeline = piped(fakes)

    with pytest.raises(PipelineError, match="no device on COM7"):
        pipeline.start(backend_factory=refuses)

    assert pipeline.connected() is False


def test_a_backend_that_cannot_count_its_leds_is_not_connected(fakes):
    class Mute:
        def get_led_count(self):
            raise OSError("the strip is not answering")

    pipeline = piped(fakes)

    with pytest.raises(PipelineError, match="not answering"):
        pipeline.start(backend_factory=Mute)

    assert pipeline.connected() is False


def test_a_camera_that_will_not_open_says_why():
    """The camera's own reason reaches the browser, such as the size it gave."""

    def refuses(**_kwargs):
        raise RuntimeError("Requested camera resolution 3840x2160, received 640x480")

    class Refuses:
        open = staticmethod(refuses)

    pipeline = Pipeline(camera_loop=Refuses)

    with pytest.raises(
        PipelineError, match="Could not open camera 9: Requested .* received 640x480"
    ):
        pipeline.open_camera(CameraSpec(device=9))
    assert pipeline.live_device() is None


def test_a_webcam_is_opened_at_the_size_and_format_asked_for():
    asked = {}

    class Records:
        @staticmethod
        def open(**kwargs):
            asked.update(kwargs)
            raise RuntimeError("enough")

    pipeline = Pipeline(camera_loop=Records)

    with pytest.raises(PipelineError):
        pipeline.open_camera(
            CameraSpec(device=0, resolution=(1920, 1080), fourcc="MJPG")
        )

    assert (asked["resolution"], asked["fourcc"]) == ((1920, 1080), "MJPG")


def test_dark_mode_reaches_the_camera(fakes):
    camera, _backend = fakes
    pipeline = piped(fakes)
    pipeline.open_camera(CameraSpec(device=0))

    pipeline.set_dark(True)

    assert camera.built[0].dark == [True]


def test_dark_mode_with_no_camera_is_quiet(fakes):
    """The panel can ask before one is open without having to check."""
    piped(fakes).set_dark(True)


def test_a_driver_that_fails_to_start_is_still_put_down(fakes):
    """It may already hold a port and a thread, and after this nothing has
    a reference to it: if it is not closed here it is never closed."""

    class HalfOpen:
        closed = False

        def get_led_count(self):
            raise RuntimeError("no strip on the other end")

        def close(self):
            HalfOpen.closed = True

    pipeline = piped(fakes)

    with pytest.raises(PipelineError, match="no strip"):
        pipeline.start(backend_factory=HalfOpen)

    assert HalfOpen.closed, "the driver was dropped while still holding things"


def test_a_driver_that_cannot_even_be_built_says_so(fakes):
    """Nothing to close: it never got far enough to hold anything."""

    def explodes():
        raise RuntimeError("no such device")

    pipeline = piped(fakes)

    with pytest.raises(PipelineError, match="no such device"):
        pipeline.start(backend_factory=explodes)


# --------------------------------- settings that change what is produced


def test_a_scan_is_swept_with_the_movement_check_it_was_given(fakes):
    """Asked per scan, so turning it off applies to the next scan rather
    than to the next time the backend is connected."""
    camera, backend = fakes
    pipeline = piped(fakes)
    pipeline.open_camera(CameraSpec(device=0))
    pipeline.start(backend_factory=FakeDriver)

    pipeline.start_scan([0, 1], view_id=0, check_movement=False)

    assert pipeline._camera.requests[-1][2] is False


def test_a_scan_is_swept_with_the_movement_tolerance_it_was_given(fakes):
    pipeline = piped(fakes)
    pipeline.open_camera(CameraSpec(device=0))
    pipeline.start(backend_factory=FakeDriver)

    pipeline.start_scan([0, 1], view_id=0, movement_tolerance=0.04)
    pipeline.start_scan([0, 1], view_id=1)

    assert pipeline._camera.requests[-2][4] == 0.04
    assert pipeline._camera.requests[-1][4] == 0.04, "kept when not told"


def test_a_scan_keeps_the_last_answer_when_not_told(fakes):
    camera, backend = fakes
    pipeline = piped(fakes)
    pipeline.open_camera(CameraSpec(device=0))
    pipeline.start(backend_factory=FakeDriver)

    pipeline.start_scan([0, 1], view_id=0, check_movement=False)
    pipeline.start_scan([0, 1], view_id=1)

    assert pipeline._camera.requests[-1][2] is False


def test_changing_the_camera_model_puts_the_old_reconstruction_down(fakes):
    """The model is fixed when the process is spawned, so it has to go."""

    class FakeSFM:
        stopped = False
        alive = True

        def __init__(self, **kwargs):
            FakeSFM.built.append(kwargs.get("camera_model"))

        built: list = []

        def add_output_queue(self, _q):
            pass

        def start(self):
            pass

        def is_alive(self):
            return FakeSFM.alive

        def stop(self):
            FakeSFM.stopped = True

        def join(self, timeout=None):
            pass

        def reconstruct(self, _request):
            pass

    pipeline = piped(fakes, solver=FakeSFM)
    pipeline.reconstruct(request=object(), camera_model="SIMPLE_RADIAL")
    assert FakeSFM.built == ["SIMPLE_RADIAL"]

    pipeline.reconstruct(request=object(), camera_model="OPENCV")

    assert FakeSFM.stopped, "the old process was left running the old model"
    assert FakeSFM.built == ["SIMPLE_RADIAL", "OPENCV"]


def test_reconstructing_again_with_the_same_model_keeps_the_process(fakes):
    """Respawning colmap for every scan would be minutes of nothing."""

    class FakeSFM:
        built: list = []

        def __init__(self, **kwargs):
            FakeSFM.built.append(kwargs.get("camera_model"))

        def add_output_queue(self, _q):
            pass

        def start(self):
            pass

        def is_alive(self):
            return True

        def stop(self):
            raise AssertionError("it put down a process it could have kept")

        def reconstruct(self, _request):
            pass

    pipeline = piped(fakes, solver=FakeSFM)
    pipeline.reconstruct(request=object(), camera_model="OPENCV")
    pipeline.reconstruct(request=object(), camera_model="OPENCV")

    assert FakeSFM.built == ["OPENCV"]


# ------------------------------------------ one reconstruction at a time


class Solver:
    """A stand-in reconstruction process: records requests, answers none."""

    instances: list = []

    def __init__(self, **kwargs):
        self.sent = []
        self.alive = True
        Solver.instances.append(self)

    def add_output_queue(self, _queue):
        pass

    def start(self):
        pass

    def is_alive(self):
        return self.alive

    def stop(self):
        self.alive = False

    def join(self, timeout=None):
        pass

    def reconstruct(self, request):
        self.sent.append(request)


@pytest.fixture
def solving():
    Solver.instances = []
    return Pipeline(solver=Solver)


def answer(pipeline, result, timeout=5.0):
    """The solver sends a result back, and the pipeline is polled for it.

    A shorter timeout for an answer that should come to nothing: waiting
    the full five seconds to see nothing arrive proves no more than half one.
    """
    pipeline._reconstructor._leds_3d.put(result)
    return poll_until(pipeline, timeout=timeout)


def test_a_request_while_one_is_in_flight_waits(solving):
    solving.reconstruct("first")
    solving.reconstruct("second")
    solving.reconstruct("third")

    assert Solver.instances[0].sent == ["first"]
    assert solving.reconstructing()


def test_the_newest_waiting_one_goes_when_the_last_lands(solving):
    solving.reconstruct("first")
    solving.reconstruct("second")
    solving.reconstruct("third")

    assert answer(solving, []) == [Reconstructed([])]
    assert Solver.instances[0].sent == ["first", "third"], "second was out of date"
    assert solving.reconstructing()


def test_a_failure_is_reported_rather_than_waited_on_forever(solving):
    from marimapper.processes.queues import ReconstructFailure
    from marimapper.ui.pipeline_events import ReconstructFailed

    solving.reconstruct("first")

    assert answer(solving, ReconstructFailure("ValueError: no")) == [
        ReconstructFailed("ValueError: no")
    ]
    assert not solving.reconstructing()


def test_a_process_that_dies_mid_reconstruction_is_reported(solving):
    from marimapper.ui.pipeline_events import ReconstructFailed

    solving.reconstruct("first")
    Solver.instances[0].alive = False

    (event,) = solving.poll()

    assert isinstance(event, ReconstructFailed)
    assert not solving.reconstructing()


def test_the_next_request_after_a_death_gets_a_new_process(solving):
    solving.reconstruct("first")
    Solver.instances[0].alive = False
    solving.poll()

    solving.reconstruct("second")

    assert len(Solver.instances) == 2
    assert Solver.instances[1].sent == ["second"]


def test_a_reconstruction_nobody_wants_any_more_is_dropped(solving):
    solving.reconstruct("first")
    solving.reconstruct("second")

    solving.forget_reconstruction()

    assert not solving.reconstructing()
    solving._reconstructor._leds_3d.put([])
    time.sleep(0.2)  # the feeder thread
    assert solving.poll() == [], "an unwanted map was handed on"
    assert Solver.instances[0].sent == ["first"], "the forgotten one was sent"


def test_asking_again_after_forgetting_sends_once_it_lands(solving):
    solving.reconstruct("first")
    solving.forget_reconstruction()
    solving.reconstruct("fresh")

    assert solving.reconstructing()
    assert answer(solving, [], timeout=0.5) == [], "first was still out of date"
    assert Solver.instances[0].sent == ["first", "fresh"]


# --------------------------------------------- a map, sent to the controller


class Uploads(Alive):
    """A backend loop whose driver takes a map."""

    def __init__(self, offers=True):
        super().__init__()
        self._offers = offers
        self.sent = []

    def offers(self, method):
        return self._offers

    def upload_map(self, positions):
        self.sent.append(positions)


def test_nothing_connected_takes_no_map():
    assert Pipeline().can_upload_map() is False


def test_a_driver_that_takes_no_map_is_refused():
    pipeline = Pipeline()
    pipeline._backend = Uploads(offers=False)

    assert not pipeline.can_upload_map()
    with pytest.raises(PipelineError):
        pipeline.upload_map({0: (0.0, 0.0, 0.0)})


def test_a_map_goes_to_the_backend_loop():
    pipeline = Pipeline()
    pipeline._backend = Uploads()

    pipeline.upload_map({0: (1.0, 2.0, 3.0)})

    assert pipeline._backend.sent == [{0: (1.0, 2.0, 3.0)}]


def test_a_controller_that_refuses_the_map_says_why():
    from marimapper.processes.backend_loop import BackendGone

    class Refuses(Uploads):
        def upload_map(self, positions):
            raise BackendGone("have you uploaded marimapper.epe?")

    pipeline = Pipeline()
    pipeline._backend = Refuses()

    with pytest.raises(PipelineError, match="marimapper.epe"):
        pipeline.upload_map({0: (1.0, 2.0, 3.0)})


class DiedOnItsOwn(Dead):
    """A backend loop whose thread has ended without being asked to."""

    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True

    def join(self, timeout=None):
        pass


def test_a_backend_that_dies_on_its_own_is_reported_once():
    from marimapper.ui.pipeline_events import PipelineStopped

    pipeline = Pipeline()
    backend = pipeline._backend = DiedOnItsOwn()

    first, second = pipeline.poll(), pipeline.poll()

    assert first == [PipelineStopped("The LED backend stopped unexpectedly")]
    assert second == [], "said again on the next tick"
    assert backend.stopped, "what was left of it was not put down"
    assert pipeline.connected() is False


def test_a_backend_still_being_built_is_not_reported_as_dead():
    """Half-built is not the same as broken."""
    pipeline = Pipeline()
    pipeline._backend = DiedOnItsOwn()
    pipeline._backend_changing = True

    assert pipeline.poll() == []
