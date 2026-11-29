"""The UI's single source of truth: widgets draw it and write back to it."""

from dataclasses import dataclass, field, fields, asdict, replace

from marimapper.database_populator import DEFAULT_CAMERA_MODEL
from marimapper.led import Detection
from marimapper.projection import AXIS_VIEWS
from marimapper.ui import movement

from marimapper.ui import ranges
from marimapper.ui.transform import Transform


# Project.flat_view: "none", or the axis flattened ("x", "y", "z")
NO_VIEW = "none"


# packed one line per scan, so the indented project file stays readable
DETECTION_SEPARATOR = ";"
DETECTION_PLACES = 6  # as many as the CSV exports have always written


def pack_detections(detections: list) -> str:
    return DETECTION_SEPARATOR.join(
        f"{d.led_id},{d.u:.{DETECTION_PLACES}f},{d.v:.{DETECTION_PLACES}f}"
        for d in detections
    )


def unpack_detections(packed: str) -> list:
    """The detections in a packed string, skipping anything malformed."""
    detections = []
    for row in packed.split(DETECTION_SEPARATOR):
        if not row:
            continue
        parts = row.split(",")
        try:
            detections.append(
                Detection(int(parts[0]), float(parts[1]), float(parts[2]))
            )
        except (IndexError, ValueError):
            continue
    return detections


@dataclass
class Scan:
    """One capture of the LEDs from one camera position, with what it saw."""

    view_id: int
    label: str = ""
    enabled: bool = True
    # what it set out to find, as typed: tells a missed LED from one never tried
    scan_range: str = ""
    detections: list = field(default_factory=list)
    # the webcam's size and format it was taken at; "" for a stream, or unknown
    taken_at: str = ""


# a webcam's capture format: Auto takes whatever it picks
AUTO = "Auto"
FOURCCS = (AUTO, "MJPG", "YUYV")


@dataclass
class CameraConfig:
    """The project's camera: what kind it is, where it is, and how it sees.

    One camera per project: every view is solved through one shared lens.
    """

    source: str = ""  # NO_CAMERA, WEBCAM or STREAM
    device: int | None = None  # the webcam's index, as the system numbers it
    address: str = ""  # the stream's address, once somebody has typed one
    label: str = ""
    exposure: int = -10  # units depend on the camera: -10 on one, 1000 on another
    threshold: int = 128  # how bright a pixel must be to count as an LED
    prepared: bool = False  # set by Configure's Done
    # what a webcam is asked to capture; a stream's is set where it comes from
    width: int = 640
    height: int = 480
    fourcc: str = AUTO
    # the scanning picture: focus fixed (0 is far on most webcams) unless
    # autofocus is on, and no gain, so only LEDs pass the threshold
    autofocus: bool = False
    focus: int = 0
    gain: int = 0

    def capture(self) -> tuple:
        """(resolution, fourcc) to ask a webcam for: (None, None) for a stream."""
        if self.source != WEBCAM:
            return None, None
        fourcc = None if self.fourcc == AUTO else self.fourcc
        return (int(self.width), int(self.height)), fourcc

    def taken_at(self) -> str:
        """What a scan records it was taken at: "640x480 Auto", or "" for a stream."""
        if self.source != WEBCAM:
            return ""
        return f"{int(self.width)}x{int(self.height)} {self.fourcc}"

    def dark_focus(self) -> int | None:
        """The focus a scan holds: None leaves it to autofocus."""
        return None if self.autofocus else int(self.focus)

    def opens(self) -> int | str | None:
        """The webcam's index, the stream's address, or None: nothing to open."""
        if self.source == WEBCAM:
            return self.device
        if self.source == STREAM:
            return self.address or None
        return None

    def chose(self, source: str, value=None) -> "CameraConfig":
        """This camera with another choice made. A stream keeps its address."""
        if source == WEBCAM:
            return replace(self, source=WEBCAM, device=value)
        if source == STREAM:
            return replace(self, source=STREAM, address=value or self.address)
        return replace(self, source=NO_CAMERA)


NO_CAMERA = ""
WEBCAM = "webcam"
STREAM = "stream"


@dataclass
class Project:
    """Everything saved with a project."""

    name: str = ""
    backend: str = ""  # none chosen yet
    # driver name -> {setting: value}, so switching drivers keeps what was typed
    backend_settings: dict = field(default_factory=dict)
    scan_range: str = "0-9"  # "0-600", "0,45,100-200"
    camera: CameraConfig = field(default_factory=CameraConfig)
    map_transform: Transform = field(default_factory=Transform)
    # which 2D view the scene shows as a shadow and the 2D map export writes:
    # "none", or "x", "y", "z": the axis flattened
    flat_view: str = "none"
    test_led: int = 0
    led_fill: int = 5  # as V3's; -1 is no limit
    camera_model: str = DEFAULT_CAMERA_MODEL
    check_movement: bool = True
    # how far the first LED may move during a scan, of the picture's width
    movement_tolerance: float = movement.NORMAL
    auto_reconstruct: bool = True
    reconstruct_delay: float = 1.0  # seconds between live reconstructions
    interpolation_max_error: float = 0.2  # of the LED spacing; -1 is no limit
    scans: list[Scan] = field(default_factory=list)

    def active_scans(self) -> list:
        return [scan for scan in self.scans if scan.enabled]


@dataclass
class Session:
    """What the app is doing right now. Never saved."""

    backend_connected: bool = False
    backend_leds: int = 0  # how many the connected backend reports
    scanning: bool = False
    # the chosen driver's name if it takes a map upload, else empty
    upload_to: str = ""
    # these four are the loop's to write (MarimapperUI.settle), from the
    # pipeline and the jobs: copies, kept so a change asks for a redraw
    uploading_map: bool = False
    scan_undecided: bool = False  # stopped or moved, waiting on Save or Discard
    scan_stopping: bool = False  # Stop pressed; ends after the LED in hand
    connecting: bool = False
    camera_opening: bool = False  # from Connect until its first picture
    camera_closing: bool = False
    # ((index, name), ...) of the cameras plugged in
    available_cameras: tuple = ()
    camera_controls_exposure: bool = True
    # a camera has been asked for (it may still be opening)
    camera_connected: bool = False
    # held at scanning exposure, while Configure is open
    camera_dark: bool = False
    reconstructing: bool = False
    reconstructed_count: int = 0
    # of those: filled in between neighbours, and placed twice and merged
    gap_filled_count: int = 0
    merged_count: int = 0
    # counts projects created, opened or imported: each one shows Capture
    projects_opened: int = 0

    def mid_scan(self) -> bool:
        """A scan is running, or waiting on Save or Discard."""
        return self.scanning or self.scan_undecided


_FLAGS = ("_dirty", "_project_changed")
_SAVED = frozenset(f.name for f in fields(Project))


@dataclass
class MMState(Project, Session):
    """The project and the session: the one object the UI draws."""

    def __setattr__(self, name, value):
        """Note that a redraw is owed, and a save if a saved field changed.

        Only noted: the loop acts on it, on the one thread allowed to.
        """
        super().__setattr__(name, value)
        if name in _FLAGS:
            return
        super().__setattr__("_dirty", True)
        if name in _SAVED:
            super().__setattr__("_project_changed", True)

    def take_project_changed(self) -> bool:
        """Whether a saved field changed since last asked. Atomic: viser assigns too."""
        return self.__dict__.pop("_project_changed", False)

    def ask_for_redraw(self) -> None:
        super().__setattr__("_dirty", True)

    def dirty(self) -> bool:
        return getattr(self, "_dirty", False)

    def redrawn(self) -> None:
        super().__setattr__("_dirty", False)

    def camera_up(self) -> bool:
        return self.camera_connected and not self.camera_opening

    # Each says why an action is not allowed, or "" when it is: the sidebar
    # greys its button out by it and the action refuses by it.

    def why_not_configure(self) -> str:
        if self.scanning:
            return "Wait for the scan to finish before configuring"
        if not self.backend_connected:
            return "Connect to a backend before configuring"
        if not self.camera_up():
            return "No camera. Connect one under Camera to configure it."
        return ""

    def why_not_scan(self) -> str:
        return self.why_not_ready_to_scan() or ranges.problem(
            self.scan_range, self.backend_leds if self.backend_connected else None
        )

    def why_not_ready_to_scan(self) -> str:
        """Every reason but the LEDs asked for: while there is one, the LEDs box
        is greyed out too."""
        if self.scan_undecided:
            return "Save or discard the last scan first"
        if self.scanning:
            return "A scan is already running"
        if not self.backend_connected:
            return "Connect to a backend before scanning"
        if not self.camera_up():
            return "No camera. Connect one under Camera to scan with it."
        if not self.camera.prepared:
            return "Configure the camera before scanning"
        if self.uploading_map:
            return "Wait for the map upload to finish"
        return ""

    def chosen_view(self) -> str:
        """The flat view chosen, or none for anything that is not an axis (a
        project saved by an older version, say)."""
        return self.flat_view if self.flat_view in AXIS_VIEWS else NO_VIEW

    def why_not_export_2d(self) -> str:
        if self.reconstructed_count == 0:
            return "Nothing has been reconstructed yet."
        if self.chosen_view() == NO_VIEW:
            return "Choose a view to export first."
        return ""

    def why_not_upload(self) -> str:
        if self.uploading_map:
            return "The map is already on its way"
        if self.mid_scan():
            return "Finish the scan before uploading the map"
        if not self.backend_connected:
            return f"Connect the {self.backend} backend first"
        if self.reconstructed_count == 0:
            return "Nothing has been reconstructed yet."
        return ""

    def to_json(self) -> dict:
        data = {f.name: getattr(self, f.name) for f in fields(Project)}
        data["scans"] = [_scan_to_json(scan) for scan in self.scans]
        data["camera"] = asdict(self.camera)
        data["map_transform"] = asdict(self.map_transform)
        return data

    def load_json(self, data: dict) -> None:
        """Load the saved fields from data, all or nothing. Absent keys keep defaults."""
        changes = {}

        for f in fields(Project):
            if f.name not in data:
                continue
            value = data[f.name]
            if f.name == "scans":
                value = [_scan_from_json(scan) for scan in value]
            if f.name == "camera":
                value = _camera_from_json(value)
            if f.name == "map_transform":
                value = _transform_from_json(value)
            changes[f.name] = value

        for name, value in changes.items():
            setattr(self, name, value)


def _camera_from_json(data) -> "CameraConfig":
    """The camera as saved, tolerating null and unknown keys."""
    if not data:
        return CameraConfig()

    known = {f.name for f in fields(CameraConfig)}
    return CameraConfig(**{k: v for k, v in data.items() if k in known})


def _transform_from_json(data) -> Transform:
    """Where the map was left; nothing saved means never moved."""
    if not data:
        return Transform()

    known = {f.name for f in fields(Transform)}
    return Transform(**{k: v for k, v in data.items() if k in known})


def _scan_to_json(scan: Scan) -> dict:
    data = asdict(scan)
    data["detections"] = pack_detections(scan.detections)
    return data


def _scan_from_json(data: dict) -> Scan:
    """A scan as saved, tolerating absent and unknown keys."""
    data = {k: v for k, v in data.items() if k in {f.name for f in fields(Scan)}}
    packed = data.get("detections", "")
    scan = Scan(**{k: v for k, v in data.items() if k != "detections"})
    scan.detections = unpack_detections(packed) if isinstance(packed, str) else []
    return scan
