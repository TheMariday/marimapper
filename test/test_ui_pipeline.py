"""Tests for the UI/pipeline seam that need no camera.

The pipeline is built from stand-in loops handed to it, so what it does
with them is tested without starting anything real. What each way a scan
ends is said as is the camera loop's, in test_camera_loop.py.
"""

import time
from concurrent.futures import Future

import pytest

from marimapper.workers.camera_loop import FrameQueue
from marimapper.ui.commands import CommandQueue, describe
from marimapper.ui.pipeline import Pipeline
from marimapper.workers.sfm_process import ReconstructRequest, Solution
from marimapper.events import (
    Reconstructed,
    CameraSpec,
    Detected,
    Frame,
    PipelineError,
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

    Speaks.output.put(Detected(5, found=False))
    Speaks.output.put(ScanFinished(view_id=0, kept=True))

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
    Speaks.output.put(Detected(0, found=True, view_id=0, point=(0.5, 0.5)))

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
    from marimapper.events import PipelineStopped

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

    Speaks.output.put(
        PipelineStopped(
            "The LED backend stopped answering mid-scan: no answer within 5s."
        )
    )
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


class Pool:
    """A stand-in solver pool: records what was submitted, answers when told."""

    instances: list = []

    def __init__(self):
        self.sent = []  # (request, camera model)
        self.solved_before = []  # each one's kept solve, or None
        self.futures = []
        self.shut = False
        Pool.instances.append(self)

    def submit(self, _fn, request, camera_model, _fov=None, solved_before=None):
        future = Future()
        self.sent.append((request, camera_model))
        self.solved_before.append(solved_before)
        self.futures.append(future)
        return future

    def shutdown(self, wait=True, cancel_futures=False):
        self.shut = True


def asked(name: str, **settings) -> ReconstructRequest:
    """A request told apart by name: its one 'detection'."""
    return ReconstructRequest([name], **settings)


def requests(pool) -> list:
    return [request.leds_2d[0] for request, _model in pool.sent]


@pytest.fixture
def solving():
    Pool.instances = []
    return Pipeline(solver=Pool)


def answer(pipeline, result) -> list:
    """The one in flight lands with this result (or exception), and is polled."""
    future = Pool.instances[-1].futures[-1]
    if isinstance(result, BaseException):
        future.set_exception(result)
    else:
        request, _model = Pool.instances[-1].sent[-1]
        future.set_result(Solution(result, f"colmap's {request.leds_2d[0]}"))
    return pipeline.poll()


def test_a_request_while_one_is_in_flight_waits(solving):
    solving.reconstruct(asked("first"))
    solving.reconstruct(asked("second"))
    solving.reconstruct(asked("third"))

    assert requests(Pool.instances[0]) == ["first"]
    assert solving.reconstructing()


def test_the_newest_waiting_one_goes_when_the_last_lands(solving):
    solving.reconstruct(asked("first"))
    solving.reconstruct(asked("second"))
    solving.reconstruct(asked("third"))

    assert answer(solving, []) == [Reconstructed([])]
    assert requests(Pool.instances[0]) == ["first", "third"], "second was out of date"
    assert solving.reconstructing()


def test_one_pool_serves_every_request(solving):
    """Starting colmap's process for every scan would be seconds of nothing."""
    solving.reconstruct(asked("first"), camera_model="OPENCV")
    answer(solving, [])
    solving.reconstruct(asked("second"), camera_model="SIMPLE_PINHOLE")

    assert len(Pool.instances) == 1


def test_each_request_goes_with_its_camera_model(solving):
    solving.reconstruct(asked("first"), camera_model="SIMPLE_RADIAL")

    assert Pool.instances[0].sent == [(asked("first"), "SIMPLE_RADIAL")]


def test_changing_the_camera_model_drops_the_old_models_map(solving):
    """Landing late, the old lens's map would be shown as the new one's."""
    solving.reconstruct(asked("first"), camera_model="SIMPLE_RADIAL")
    solving.reconstruct(asked("second"), camera_model="OPENCV")

    assert answer(solving, ["old lens"]) == []
    assert Pool.instances[0].sent[-1] == (asked("second"), "OPENCV")
    assert answer(solving, ["new lens"]) == [Reconstructed(["new lens"])]


def test_a_failure_is_reported_rather_than_waited_on_forever(solving):
    from marimapper.events import ReconstructFailed

    solving.reconstruct(asked("first"))

    assert answer(solving, ValueError("no")) == [ReconstructFailed("ValueError: no")]
    assert not solving.reconstructing()


def test_a_process_that_dies_mid_reconstruction_is_reported(solving):
    from concurrent.futures.process import BrokenProcessPool

    from marimapper.events import ReconstructFailed

    solving.reconstruct(asked("first"))

    (event,) = answer(solving, BrokenProcessPool("killed"))

    assert isinstance(event, ReconstructFailed)
    assert not solving.reconstructing()


def test_the_next_request_after_a_death_gets_a_new_pool(solving):
    from concurrent.futures.process import BrokenProcessPool

    solving.reconstruct(asked("first"))
    answer(solving, BrokenProcessPool("killed"))

    solving.reconstruct(asked("second"))

    assert len(Pool.instances) == 2
    assert requests(Pool.instances[1]) == ["second"]


def test_a_reconstruction_nobody_wants_any_more_is_dropped(solving):
    solving.reconstruct(asked("first"))
    solving.reconstruct(asked("second"))

    solving.forget_reconstruction()

    assert not solving.reconstructing()
    assert answer(solving, []) == [], "an unwanted map was handed on"
    assert requests(Pool.instances[0]) == ["first"], "the forgotten one was sent"


def test_asking_again_after_forgetting_sends_once_it_lands(solving):
    solving.reconstruct(asked("first"))
    solving.forget_reconstruction()
    solving.reconstruct(asked("fresh"))

    assert solving.reconstructing()
    assert answer(solving, []) == [], "first was still out of date"
    assert requests(Pool.instances[0]) == ["first", "fresh"]


def test_closing_puts_the_pool_down(solving):
    solving.reconstruct(asked("first"))

    solving.close()

    assert Pool.instances[0].shut


def test_filling_gaps_again_sends_the_solve_back(solving):
    """colmap is most of the time a map takes: the same detections through
    the same camera aren't solved again just to fill their gaps differently."""
    solving.reconstruct(asked("scans", interpolation_max_fill=0), "OPENCV")
    answer(solving, [])
    solving.reconstruct(asked("scans", gap_shape="curved"), "OPENCV")

    assert Pool.instances[0].solved_before == [None, "colmap's scans"]


@pytest.mark.parametrize(
    "then",
    [(asked("more scans"), "OPENCV"), (asked("scans"), "SIMPLE_RADIAL")],
    ids=["other detections", "another camera model"],
)
def test_what_colmap_is_given_changing_solves_again(solving, then):
    solving.reconstruct(asked("scans"), "OPENCV")
    answer(solving, [])
    solving.reconstruct(*then)

    assert Pool.instances[0].solved_before == [None, None]


def test_a_failure_keeps_the_solve_before_it(solving):
    solving.reconstruct(asked("scans"))
    answer(solving, [])
    solving.reconstruct(asked("bad scans"))
    answer(solving, ValueError("no"))
    solving.reconstruct(asked("scans"))

    assert Pool.instances[0].solved_before[-1] == "colmap's scans"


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
    from marimapper.workers.backend_loop import BackendGone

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
    from marimapper.events import PipelineStopped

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
