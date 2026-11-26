import signal
from multiprocessing import Process, Event, get_logger
from marimapper.led import (
    rescale,
    recenter,
    LED3D,
    fill_gaps,
    LED2D,
)
from marimapper.sfm import sfm
from marimapper.database_populator import CAMERA_MODELS, DEFAULT_CAMERA_MODEL
from marimapper.processes.queues import (
    QueueReconstruct,
    ReconstructRequest,
    Queue3D,
    ReconstructFailure,
)
import numpy as np
import time

logger = get_logger()


# Estimate each LED's normal as the direction from the LED towards the average
# position of the cameras that observed it: the surface faces the cameras.
def add_normals(leds: list[LED3D]):

    for led in leds:
        views = [view.position for view in led.views]
        if not views:
            continue

        normal = np.average(views, axis=0) - led.point.position

        norm = np.linalg.norm(normal)
        if norm > 0:
            led.point.normal = normal / norm


def reconstruct(
    leds_2d: list[LED2D],
    camera_model: str = DEFAULT_CAMERA_MODEL,
    camera_fov: int = 60,
    interpolation_max_fill: int = 5,
    interpolation_max_error: float = 0.2,
) -> list[LED3D]:
    """Turn a set of 2D detections into a 3D map: a pure function of its inputs."""
    leds_3d = sfm(leds_2d, camera_model=camera_model, camera_fov=camera_fov)

    if not leds_3d:
        return []

    rescale(leds_3d)

    fill_gaps(
        leds_3d,
        min_distance=1 - interpolation_max_error,
        max_distance=1 + interpolation_max_error,
        max_missing=interpolation_max_fill,
    )

    recenter(leds_3d)

    add_normals(leds_3d)

    return leds_3d


class SFM(Process):
    """Reconstructs whatever 2D set it is handed; it holds no detections itself."""

    def __init__(
        self,
        camera_model: str = DEFAULT_CAMERA_MODEL,
        camera_fov: int = 60,
    ):
        super().__init__()
        self._input_queue = QueueReconstruct()
        self._output_queues: list[Queue3D] = []
        self._exit_event = Event()

        assert camera_model in CAMERA_MODELS, f"Cannot find camera model {camera_model}"

        self._camera_model = camera_model
        self._camera_fov = camera_fov
        self.daemon = True

    def add_output_queue(self, queue: Queue3D):
        self._output_queues.append(queue)

    def reconstruct(self, request: ReconstructRequest) -> None:
        self._input_queue.put(request)

    def stop(self):
        """Called from the process that made it: a request still on its way is
        dropped rather than waited on, or that process could never exit."""
        self._input_queue.let_go_on_exit()
        self._exit_event.set()

    def run(self):
        # Ctrl-C reaches every process on the console. The one that started
        # this stops it, so here it would only print a KeyboardInterrupt.
        signal.signal(signal.SIGINT, signal.SIG_IGN)

        while not self._exit_event.is_set():

            if self._input_queue.empty():
                time.sleep(0.1)
                continue

            # only the newest request matters: earlier ones are already superseded
            request = None
            while not self._input_queue.empty():
                request = self._input_queue.get()

            leds_2d = request.leds_2d

            start_time = time.time()
            try:
                result = reconstruct(
                    leds_2d,
                    camera_model=self._camera_model,
                    camera_fov=self._camera_fov,
                    interpolation_max_fill=request.interpolation_max_fill,
                    interpolation_max_error=request.interpolation_max_error,
                )
            except Exception as failure:  # one bad set must not end the process
                logger.exception("reconstruction failed")
                result = ReconstructFailure(f"{type(failure).__name__}: {failure}")
            else:
                seconds = time.time() - start_time
                logger.debug(
                    f"reconstructed {len(result)} leds from {len(leds_2d)} "
                    f"detections in {seconds:.2f} seconds"
                )

            for queue in self._output_queues:
                queue.put(result)

        # told to stop: whoever reads the answers may already have
        for queue in self._output_queues:
            queue.let_go_on_exit()
