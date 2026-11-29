# Architecture

What marimapper does, how it is laid out, and where to put new things.

## What it does

A strip of addressable LEDs is somewhere in a room and nobody knows where
each one is. marimapper finds out: it lights them one at a time, watches
with an ordinary webcam, and solves the 3D position of every LED from
several camera positions. What comes out is a map other software can use.

The whole thing is one page in a browser, served by the process itself and
bound to localhost. There is no account and nothing leaves the machine.

### A project

Everything belongs to a project: one `.marimapper` file holding the camera
settings, the driver, every scan and every detection in them. Projects live
in this platform's own data directory -- `%LOCALAPPDATA%` on Windows,
`~/Library/Application Support` on a Mac, `$XDG_DATA_HOME` on Linux --
which the splash prints so it can be found. They are made, opened, renamed
and deleted from the splash, saved as you go, and a directory of 2D CSVs
from an older version or somebody else's rig can be imported as one.

### Capture

| | |
|---|---|
| **Camera** | Choose from the cameras plugged in right now, by name, or a web stream by its address, and see what it sees. Choosing one opens it; "Choose your camera" puts it down. One camera for the life of a project: every view is solved through one shared lens, so a second would quietly corrupt the map -- once a project has scans, a warning above the dropdown says so. |
| **Backend** | Pick an LED driver -- a new project starts on "Choose your backend" -- and tell it what it needs: an IP, a port, a fixture count. Six are built in, `Dummy` among them for trying things without hardware; a seventh can be a Python file named on the command line. |
| **Configure** | Look through the camera at the exposure a scan will use, with one LED blinking, and say what counts as bright enough to be an LED. Done once per project; adjustable afterwards. Nothing scans until it has been done. |
| **Scan Control** | Say which LEDs to sweep — `0-600`, `0,45,100-200` — and watch a strip fill in: green where an LED was found, red where it was looked for and missed, with how many LEDs a second it is managing and roughly how long is left. Movement checking sweeps the first LED again at the end and warns, with how far, if it moved more than the chosen share of the picture's width (0.5% to 4%, 1% by default); turn it off for a rig that is meant to be moving. A scan that is stopped, or whose camera moved, asks whether to save what it found. |

A scan sweeps the range, lighting one LED and waiting for the camera to
look before moving on. Move the camera, scan again. Several views of the
same strip is what makes a reconstruction possible.

### Reconstruction

Scans are solved into 3D by colmap whenever the set of them changes -- a
scan finishing, being switched off, deleted or imported -- or a setting
feeding the map does. colmap decides whether it has enough to work with.
That is Auto-reconstruct, on by default and saved with the project; turned
off, nothing is rebuilt until Reconstruct now is pressed, which is quicker
for a run of edits on a big project. Opening a project always reconstructs,
since the map is never saved. The tab says Reconstructing or Done.

With Auto-reconstruct on, a scan is also reconstructed while it runs, so the
map grows as it goes. When to ask is `Mapping`'s (`ui/mapping.py`), which
also holds the map on show: `reconstruct_live` runs every tick and asks for one
once the last has landed, the Delay (s) box's seconds have passed (1 by
default), and the scan has found something new.

One reconstruction at a time is the pipeline's job (its `Reconstructor`,
`ui/reconstructor.py`), not the app's: a request
while one is in flight waits as the single pending one, the newest replacing
it, and goes when the result lands. Each request is a submit to a
one-worker `ProcessPoolExecutor` (`sfm_process.solver()`), so every one is
answered through its Future: colmap raising comes back as the exception,
and the worker dying as `BrokenProcessPool` -- both become `ReconstructFailed`,
and nothing is ever left waiting on a map that will not come. A failure
keeps the last map and says so. The lens model goes with each request, so
changing it needs no new process: the answer in flight, made through the
old lens, is dropped when it lands. `forget_reconstruction` drops whatever is
on its way, for a project that has just closed or a set with fewer than two
views; `clear_map` does that and empties the scene. Every reconstruction while a scan is in flight -- live, or because a
setting changed -- includes what it has found so far
(`leds_to_reconstruct`). Kept, it gets one last full reconstruction;
discarded, the map is rebuilt without it. Fewer
than two views is never handed to colmap, which cannot place anything from
one: the map is simply empty until a second scan. The Reconstruction tab lists every
scan with the strip it produced, and any of them can be switched off to see
what the map looks like without it, or deleted. Every strip there is drawn
across the same extent, so a scan that swept a tenth of what the others did
takes a tenth of the width rather than filling it; the row says which range
it swept. Scan Control keeps its own scale, because what is being typed into
it has nothing to do with what the finished scans cover. Gaps are filled by interpolating
along the strip, under two limits in Post-processing: Max gap fill, the most
missing LEDs in a row, and Max spacing error, how far the gap's ends may be
from where even spacing puts them (0.2 is within 20%). -1 is no limit for
either; the app turns it into a very large number on the way out, since the
gap filling itself would read -1 as "fill nothing".

The 3D view shows the solved LEDs, a camera frustum for each view carrying
the picture that view saw, a floor grid for scale, and a handle on the whole
map for turning it the right way up. Cameras the reconstruction could not
place are parked in a row rather than hidden, so a scan that failed is
visible as a scan that failed.

The View chosen under File → Export is drawn as a shadow, so what the 2D map
export writes is what you see. X, Y or Z flattens that axis onto a wall
standing clear of the map -- the side wall, the floor, the back wall -- as
the handle has the map turned. Each wall has a grid of its own as big as its
shadow, so nothing is cut to the floor grid however big the map is or
wherever it is dragged. None draws nothing.

### Getting the map out

Exports are downloaded by the browser; nothing is written beside the project.

- **2D scans** — a zip, one `index,u,v` CSV per enabled scan
- **2D map ‹view›** — the map flattened to the View chosen beside it, as one
  `index,u,v` CSV from 0 to 1, along X, Y or Z with its shape kept.
  Greyed out on None
- **3D map** — `index,x,y,z` with normals and per-LED error, as a CSV or
  as a PLY point cloud with one vertex per LED index
- **‹Driver› map** — one per LED driver that has its own map file, whichever
  driver is in use: today a Pixelblaze pixel map

A driver whose controller takes a map can also have it sent straight there,
from File → Upload: shown when the chosen driver offers it, usable once it
is connected and there is a map.

The 3D exports come out turned the way the handle has the map turned: what
you straightened is what you get. The 2D scans are not, because a detection
is where a camera saw it, not where the map sits. The 2D map along an axis
is turned, being a view of the map as shown.

## The shape of it

marimapper lights one LED at a time, watches where a camera sees it, and
solves the 3D positions from several views. That is three jobs with very
different speeds, so they run in three places.

```
                 browser (viser)
                        │
            clicks ─────┼───── widgets
                        │
    ┌───────────────────▼────────────────────┐
    │  MarimapperUI.tick()   ~30Hz           │   the loop
    │                                        │   one thread
    │  jobs.collect() → commands.drain()     │   owns all state
    │    → pipeline.poll() → draw → render   │   and every widget
    └──┬──────────────┬──────────────┬───────┘
       │              │              │
   CameraLoop ──▶ BackendLoop     colmap
   (thread)       (thread)     (process pool)
   drives a scan:  owns the        colmap
   asks for each   driver; does
   LED, waits      what it's asked
```

**The loop** (`ui/app.py`) is the only thread allowed to touch state or build
widgets. It does one pass every ~33ms and never blocks.

**CameraLoop and BackendLoop** (`processes/`) are threads. Each owns a device
that cannot be opened twice. Everything they block on — OpenCV, serial, the
network — releases the GIL, so a thread each is enough.

**colmap** (`processes/sfm_process.py`) runs in a one-worker process pool.
It is the one genuinely CPU-bound part, and not worth taking the UI down
with.

**A scan is one loop on the camera's thread** (`CameraLoop.run_scan`): ask
the backend to go dark, check nothing is lit, then for each LED ask for it
lit, look, ask for it out, see it go dark, record. Each ask is
`BackendLoop.call()` -- run on the backend's thread, waited on, and given up
after `CALL_TIMEOUT_SECONDS` (5s) -- so the driver is still only ever
touched by the one thread that owns it, and the LED is on before anyone
looks. A backend that hangs or fails mid-scan ends the scan with
`UNANSWERED`, which the pipeline turns into `PipelineStopped` and answers by
dropping the backend without waiting on it. A backend thread found dead
between scans is dropped the same way, and only it: the camera stays open.
The backend thread itself survives a driver raising while it blinks the
Configure LED; it logs it once and tries again.

## The layout

About 9,300 lines of production code in three groups, and 15,200 lines of
tests. The split is the point: `ui/` is where the thinking is, `processes/`
is where the waiting is, and the root is the maths and the hardware.

### `marimapper/ui/` — the loop and everything it owns

| file | |
|---|---|
| `app.py` | The loop. Every verb the sidebar and dialogs can ask for is a one-line method here, grouped under the module that does the work. Events from the pipeline go through `_handlers` to the part they are about. |
| `mapping.py` | The map on show, and when to ask for another: auto, live, delay, fewer than two views. Moving it (the transform handle) too. |
| `led_backend.py` | The backend's lifecycle, the counterpart of `cameras.py`: choosing a driver, connecting, the LED lit by hand, uploading. What is typed into a driver's settings is kept per driver in `Project.backend_settings` and filled back in when it is chosen again. |
| `pipeline.py` | The seam to capture: opens the camera and the backend, runs scans across both, polls them for events. |
| `reconstructor.py` | The solver pool, one request in flight and the newest waiting. |
| `state.py` | `MMState` = `Project` (saved: the project file) + `Session` (what the app is doing now, never saved). Also `why_not_scan` / `why_not_configure` / `why_not_upload` / `why_not_export_2d`: when an action is allowed. `chosen_view()` is the flat view to draw and export: `flat_view` if it is an axis, else none. |
| `sidebar.py` | Builds the tabs and writes the state back out to them: `render()` draws its panels too, so there is one drawing path. |
| `scan_control.py` | The Scan Control folder: Start/Stop, the LEDs box, the scan strip and speed, movement tolerance. |
| `reconstruction_panel.py` | The Reconstruction tab: auto and delay, statistics and the status strip, post-processing, lens distortion, orientation. |
| `dialogs.py` | The splash and the naming dialogue, built per client. |
| `custom_ui_elements.py` | Progress strips, confirmations, notifications, and `PerBrowser`: a dialog, and the browsers it is up in. |
| `ranges.py` | `0-600,45` ↔ a list of LED ids, with a ceiling on how far it reaches. |
| `configure.py` | The dark-exposure dialogue: its widgets, what opening, Done and Cancel do, and what its LED, exposure and threshold boxes change. Its widgets queue its own methods. |
| `camera_panel.py` | Which camera, and what it can see. |
| `cameras.py` | The camera's lifecycle, as the UI sees it: choosing, opening, exposure, threshold, dark, what is plugged in, reopening a project's saved camera, and losing it. |
| `scene_feed.py` | What the 3D scene is drawn from, gathered from `Mapping` and `Scanning`, at most ten times a second: the shadow of the view chosen too. |
| `flat_views.py` | The View dropdown under Export: none, X, Y or Z, and the name the 2D map button gives it. |
| `projects.py` | The open project's life: opening, starting, switching, importing somebody else's 2D CSVs as scans, renaming, and when to save. |
| `controls.py` | Every button, wired to the command queue and nothing else. |
| `scan_list.py` | One row per scan, rebuilt only when the scans change. |
| `exports.py` | Project → zip, CSV, pixel map, flat 2D map. In memory; nothing is written. `build(kind, …)` picks the builder a button names; `strip_length` is how many LEDs a driver's file must have room for. |
| `scans.py` | What a scan is and which LEDs it saw. |
| `capture.py` | The scan in flight, from Start Scan until it is kept or let go. |
| `scanning.py` | What happens to it: started, fed detections, kept, discarded, or asked about. Editing and deleting kept scans too. |
| `transform.py` | Where somebody has put the map, and applying it to one. |
| `jobs.py` | Runs one slow thing at a time per device, off the loop; the job names the session's busy flags are read from. |
| `project.py` | Projects on disk: where they live, saving, renaming, deleting. |
| `ui_style.py` | Colours and theme. |
| `commands.py` | `later(verb, args)` → a queue the loop drains. |
| `backends.py` | The driver picker, built from each driver's own description. |

### `marimapper/processes/` — the parts that wait

| file | |
|---|---|
| `camera_loop.py` | Owns the camera, and drives a scan start to finish: `sweep_order()`, `run_scan()`. A thread. |
| `backend_loop.py` | Owns the LED driver; does what it is asked, one thing at a time (`call()`, `light()`, `put_out()`, `go_dark()`). A thread. |
| `sfm_process.py` | `reconstruct()`, the pure function a map is made by, and the process pool it runs in. |
| `queues.py` | The queues the two threads report through: frames, and events. |

### The root — maths, hardware, files

| file | |
|---|---|
| `led.py` | `Detection` and `LED2D`, what a camera saw; `LedMap`, a solved map as arrays, and the steps that make one: merging, rescaling, gap filling, recentring, normals. |
| `events.py` | What crosses the seam to capture: `CameraSpec`, `PipelineError`, and every event `poll()` returns (`Event`). The camera thread makes them. |
| `scene.py` | Draws a map into viser: points, frustums, grid, the handle, and the chosen view's shadow. |
| `projection.py` | The map flattened to 2D along an axis, and scaled to 0 to 1. |
| `detector.py` | Finds the bright spot in a frame. |
| `database_populator.py` | Builds the colmap database a reconstruction is solved from. |
| `camera.py` | OpenCV, exposure, and the awkwardness of webcams. |
| `camera_list.py` | The cameras plugged in right now, asked of the system, and a thread that keeps asking. |
| `file_tools.py` | Reading and writing 2D and 3D CSVs. |
| `sfm.py` | The colmap call itself. |
| `utils.py` | Odds and ends; `Same`, a cache key that is one particular object. |
| `model.py` | Reading back what colmap solved. |
| `timeout_controller.py` | How long to wait for an LED to appear: learned from how fast they have been, never below `MIN_TIMEOUT_SECONDS` (0.25s). |

### `marimapper/backends/` — the LED drivers

One directory each: `dummy` (simulated, offered as "Dummy"), `wled`, `pixelblaze`,
`fadecandy`, `artnet`, `fcmega`, and `custom` for a Python file somebody
wrote. `backend_utils.py` is the registry: a driver is a row in `BACKENDS`
saying what it is called and what settings it needs, and the sidebar builds
its widgets from that description.

A driver only has to offer `get_led_count` and `set_led`. `close` is
optional and asked for with `try/except AttributeError` — which is why adding
one touches nothing else.

Two more are optional, for a controller that keeps a map of its own:

| Method | Kind | Does |
|---|---|---|
| `upload_map(self, positions)` | instance | Sends the map to the connected controller. Raises with a reason a person can read |
| `download_map(positions, led_count) -> (filename, bytes)` | `@staticmethod` | The map as the controller's own file, with nothing connected |

`positions` is `{led_id: (x, y, z)}` for the placed LEDs, as the map is shown
(`exports.map_positions`): plain numbers, so a driver knows nothing of
marimapper's LEDs. What its controller wants made of them -- padding to the
strip, a placeholder for the unplaced -- is the driver's business; the
Pixelblaze driver keeps one `coordinates()` for both, so the file and the
upload cannot differ. The registry asks what a driver offers from its class
(`BackendSpec.driver`, `offers()`), so the buttons are there before anything
connects; a custom driver's class is read from its file without building it.

An upload goes the way of everything else that touches a driver: through
the backend thread's one queue. `LedBackend.upload_map` starts a background
job that calls `Pipeline.upload_map`, which waits on `BackendLoop.call()`;
the job's result, or the controller's reason for refusing, comes back to
`LedBackend.uploaded` on the loop. A scan's steps use the same `call()`, and
the LED under test is `submit()`ted without waiting. A new thing to ask of a
driver is a method on `BackendLoop` that does one of those two.

Nothing asks a driver to black out the whole strip. `backend_black` turns off
one LED through `set_led` -- the last one the loop lit -- because the loop
only ever lights one at a time. A driver should come up dark; one that starts
out showing something of its own will still be showing it when a scan begins,
and the camera's dark check will refuse the scan.

## The one rule

> Only the loop touches state or widgets.

viser fires callbacks on its own threads. Two of those rebuilding the same
widget list is a bad afternoon. So a callback does one of two things:

- **writes to `MMState`** — for settings. `MMState.__setattr__` sets a dirty
  flag and nothing else; the loop notices and redraws once per tick.
- **queues a call** — for anything else. `commands.later(app.verb, args)` puts
  a `partial` on a queue; the loop runs it in `apply()`.

`MarimapperUI.render()` raises if called off the loop. That check is there
because this has been got wrong before.

And on the loop, **only `render()` writes to the sidebar.** A verb changes
the state, or the scan in flight, and the next render draws it. The scan in
flight is not the state, so it is handed to `MarimapperSidebar.render`
alongside it, which passes it on to `ScanControl` and the reconstruction strip: the progress strip and the speed line are drawn from the
`Capture` while there is one, and from `state.last_sweep` -- what it found,
left behind when it ends -- once there isn't. Changing the capture is not an
assignment to the state, so whatever does it calls `state.ask_for_redraw()`.

## Where new things go

### A new LED driver

1. Write `marimapper/backends/yours/yours_backend.py` with a `Backend` class
   exposing `get_led_count()` and `set_led(id, on)`, and a module-level
   `factory(**settings)` returning a `partial`.
2. Add one row to `BACKENDS` in `backends/backend_utils.py`, naming its
   `Setting`s.

That is all. The sidebar builds the widgets from the `Setting`s — a `bool`
default gives a checkbox, an `int` a number box, anything else a text field.
A `Setting`'s `name` is the keyword its `factory` takes, and a test asserts
every factory builds from its own declared defaults.

Don't add an argparse parser or a UI class. Both used to exist, drifted apart,
and left four drivers unreachable.

### A new export format

Everything is in `ui/exports.py`. Add a function returning a `Download`
(a filename and bytes):

```python
MY_FORMAT = "Thing file"


def my_format(leds_3d: list) -> Download:
    if not leds_3d:
        raise NothingToExport("Nothing has been reconstructed yet.")
    return Download("thing.json", ...)
```

Then a branch in `exports.build`, a button in `sidebar.py` and one line
in `controls.py`. Exports return bytes and go to the browser via
`client.send_file_download`; nothing is written on the server.

A format belonging to one controller is not an export here: it is that
driver's `download_map`, and gets its button from the registry.

### A new sidebar setting that is just a setting

Add the field to `MMState`, add the widget in `MarimapperSidebar.__init__`,
and call `self.bind(handle, "field_name")`. The loop writes it back out in
`render()`. No command, no verb.

If it should not be saved with the project, put it on `Session` instead of
`Project`. Which class a field is in decides whether it is saved.

### A new button that does something

1. A method on the part that owns the work -- `Scanning` for a scan,
   `Mapping` for the map, `LedBackend` for the driver, `Projects` for the
   project, `Configure` for the dialogue. Only something that spans parts
   goes on `MarimapperUI` (`choose_camera` closes Configure, then chooses).
2. If it fights over the camera, decorate it `@needs_the_camera` — the loop
   refuses to run it while a slow job holds the camera.
3. In `controls.py`: `self._commands.later(self._app.scanning.your_verb, arg)`.
4. If it is only allowed sometimes, write the rule once as a `why_not_...`
   on `MMState`, returning the reason or "". `sidebar.render` greys the
   button out by it and the verb raises `PipelineError` with it, so the two
   cannot drift apart -- they had: Start Scan was greyed out for an
   unconfigured camera that a queued click would have scanned with anyway.

`test_controls.py` has a stand-in for each part, listing every method a
control may queue, and a test asserting each exists on the real part.
Add yours to both.

### Something new drawn in the 3D scene

`scene.py` owns it, including whether anything has changed.
`SceneFeed.draw` (`ui/scene_feed.py`) hands `SceneRenderer.render(leds_3d, unplaced,
seen)` everything it is drawn from, at most ten times a second, and keeps
no idea of its own about what is on screen. Handing it everything is cheap:
a kept scan's points are worked out once (`Scanning.kept_points`), the scan
in flight keeps its own (`Capture.points`), and the cameras a map places are
worked out once a map, in the app and in the scene alike.

Inside `render`, each node is sent only when what it is drawn from has
changed: `SceneRenderer._put(path, key, draw)` keeps the key it was last
drawn with. A camera's key is its pose, label and how many detections it
carries; the map's is the map itself (`Same(map)`), a new one each time.
A key on an object rather than its contents is always a `Same`: it holds
the object, so its id can't be reused by another while it is cached.
During a scan that means only the camera in flight is re-sent -- redrawing
every picture and the whole map per detection cost 33ms on eight scans, now
about 3. **Something new drawn needs a key that changes whenever it should**:
that key is the only place the scene's "has it changed?" is answered.

A thing drawn as several nodes that come and go together -- the shadow is
dots, strips and a grid on a wall -- is `_put` under one root path, whose
draw records the parts it made. When the root itself changes (another
wall, or none), the old parts are taken down and the
root's key forgotten, or choosing it again would find it "already drawn"
(`take_shadow_down`).

**Saving** is `Projects`' (`ui/projects.py`), and nothing has to ask for it.
Assigning any `Project` field marks the project changed
(`MMState.take_project_changed`), and `Projects.tick` saves within two
seconds of the first change however many more follow -- a dragged slider was
a full save per event. `Projects.save()` writes at once, for the few moments
that should not wait: keeping a scan, switching project, quitting.

Scene constants (colours, sizes, the parked-camera row, the floor grid, the
shadows' margin and brightness) live at the top of `scene.py`. Quaternions
there are **wxyz**, as viser wants; pycolmap hands them over **xyzw** and
`model.py` converts.

The handle only appears once there is a map to turn. `show_handle` switches
its axes, sliders and rings off rather than making it invisible: the handle
is the map's root node, and hiding it would hide the parked cameras under it.

The scene is **y up**; colmap's world is its first camera's, which is y down
the image. `model.py` gives everything a half turn about x (`UPRIGHT`) as it
reads the reconstruction, so the map, the cameras and the exports all come
out the right way up. Do it there and only there -- a turn in the scene alone
would leave the exports upside down, and a flip of the detections on the way
into colmap would leave the camera images upside down on their planes.

A detection drawn on a camera's image plane is drawn in the frame's own
coordinates, untouched, because that is what `database_populator` hands colmap.
The two have to agree: turn one over and the picture is a half turn out from
the model it produced. `test_the_plane_and_the_reconstruction_agree` holds
them together.

### A new slow operation

Anything taking more than a frame goes through `Jobs`:

```python
self.jobs.start("Opening the thing", lambda: slow(spec), self._finished)
```

`work` runs on a worker thread and must touch no state. `then(result, error)`
is called by the loop, where writing state is legal. One job at a time, on
purpose — they all want the same camera.

### A new Configure setting

`configure.py` builds the widget inside the dialogue, a field on
`CameraConfig` holds it, and the camera thread hears about it through
`_settings`, which is already a key/value channel: `("dark", True)` is the
pattern to copy. If it changes what counts as a detection, it ends up in
`detector.find_led`.

The dialogue is built from `client.gui`, not `server.gui`, so its widgets
belong to one browser. Its state lives on the app, not in the modal.

### A new step in the scan sequence

The whole sweep is `CameraLoop.run_scan`, in the order it happens. Add the
step there. If it needs the driver to do something, add a method to
`BackendLoop` that wraps it in `call()`, as `light()` and `put_out()` do: the
camera thread waits for it, and a driver that hangs or raises becomes
`BackendGone`, which `run_scan` already turns into an `UNANSWERED` ending.

`test_a_real_sweep.py` runs real loops against a simulated strip and camera;
a new step should leave it passing.

### A new thing the capture side reports

1. Add an event dataclass to `events.py` and to its `Event` union.
2. `CameraLoop.emit` it.
3. Handle it in `MarimapperUI._handlers`; a test asserts every event has one.

The UI never touches a queue; `poll()` is the whole surface.

`Pipeline` keeps no record of what the app believes -- whether a scan is
running, whether the backend counts as connected. Those live on `Session`,
each with one writer, set from the events `poll()` returns. Four only mirror
what the pipeline and the jobs know -- `reconstructing`, `connecting`,
`uploading_map`, `camera_closing` -- and `MarimapperUI.settle` copies them in
once a tick, when they change: copies, so a change asks for a redraw like any
other assignment, and with one writer, so they can't disagree. Logic that
needs the truth mid-tick asks the pipeline, not the state. The pipeline
only knows what its threads are doing. It is built from `camera_loop`,
`backend_loop` and `solver`, so a test hands it stand-ins instead of
patching modules or filling its queues.

### A new piece of saved project state

Add it to `Project` in `state.py`: every field there is saved, and none on
`Session` is. `to_json` builds
field by field; nested dataclasses need a line (see `camera`). `Scan` has its
own pair, `_scan_to_json` / `_scan_from_json`, because detections are packed
into one string per scan to keep the indented JSON readable.

Old project files are tolerated, not migrated: `_scan_from_json` drops keys it
has no field for, and absent keys keep their defaults. **Do not add migration
code.** It was all removed on purpose — a migration that reads a file that has
gone loses data silently.

Projects live in one directory, `project.projects_directory()`, which is this
platform's own place for application data unless `--projects` says otherwise.
Nothing else decides where a project goes: every function in `project.py`
takes a `directory=` only so the tests can point it at a `tmp_path`, and the
splash prints the directory in use so it can be found without being hunted
for. A project's name is both its filename and a field inside it, so anything
that changes one changes the other -- see `project.rename`.

## The seams, and why they are there

| Seam | Why |
|---|---|
| `commands.CommandQueue` | viser's threads cannot touch state |
| `Pipeline` | the UI never touches a multiprocessing queue, never blocks |
| `Jobs` | slow work off the loop, results applied by the loop |
| The app as collaborator | every part (`Cameras`, `Scanning`, `Mapping`, `LedBackend`, `Projects`, `Configure`, `SceneFeed`) is handed the app and reaches back for what is not its own. Each looks `app.pipeline` up rather than keeping it, so a test can swap in a fake in one place. `test_ui_camera.py` hands `Cameras` a namespace with only what it reaches for |
| `signature()`/`rebuild()` | rebuilding a viser widget loses focus and drag state |
| `exports.Download` | an export is bytes, so a test can point it anywhere |

`reconstruct()` is a pure function of its inputs. The same 2D set always gives
the same map, which is what lets a scan be switched off and the whole thing
re-run.

## Testing

`pytest test/`. About 1,170 tests, a little over a minute. No hardware
needed: the real `ViserServer` starts on port 0 (the `app` fixture in
`conftest.py`, shared by every test that wants the whole app), and the dummy
backend pretends to have however many LEDs you ask for.

Patterns worth copying:

- `test_controls.py` — a click queues work and does nothing else
- `test_app_events.py` — real `MarimapperUI`, events in, state out
- `test_backend_loop.py` — a real `BackendLoop` thread against a driver stand-in
- `test_camera_loop.py` — a real `CameraLoop` thread against a fake camera,
  asserting the exposure it leaves the hardware in
- `test_configure.py` — the dialogue, against a stand-in for one client
- `test_app_events.py` — the loop: every panel it owns gets drawn, every
  callback it relies on is actually subscribed. Panel tests drive `render()`
  themselves and so cannot notice that the app never does
- `test_ui_pipeline.py` — fake loops and a fake solver pool whose Futures
  the test resolves, asserting what was built and asked for
- `test_reconstruction.py` — real colmap on real fixtures, 1% accuracy

Before committing: `pytest test/`, `ruff check .` and `ruff format .` --
the lint workflow checks both, at the version in `uv.lock`; the rules are
in `pyproject.toml` under `[tool.ruff]`.

## Things that will bite you

**A `partial`, not a lambda.** Queued calls keep the method they will make,
which is how work is logged, how a test says what a click asked for, and how
`needs_the_camera` works.

**`camera_loop.py` and `backend_loop.py` are threads.** The package is still
called `processes` because the reconstruction runs in one. A thread cannot be killed — `stop()`
sets an Event and `join()` waits.

**A crash in a driver takes the session with it.** That is the price of
threads: a driver that segfaults or hangs its thread is not contained. One
that raises is -- every call into it is caught, and so is every part of the
loop's tick (`MarimapperUI.safely`), so a failure is logged or shown rather
than ending the process. A save that fails is said once and retried, and
switching project refuses rather than leave unsaved changes behind.

**Hardware opens before its thread starts.** `CameraLoop.open()` and
`backend_factory()` run on the caller's thread so a failure raises with the
reason the hardware gave. Don't move construction back into `run()`.

**The movement check re-lights the first LED.** `sweep_order` appends it, and
`CameraLoop` deliberately does not emit a detection for that last step.

**The dark check comes after go_dark has returned.** `go_dark()` waits for
the backend to put the strip out, so a lit pixel seen next is a stray, not an
LED; and nothing is lit until `light()` is asked for. A stray fails the scan
there, before any LED is lit.

**Scanning waits for Configure.** `CameraConfig.prepared` is the only gate
on Start Scan, and only `Configure.done` -- the Done button -- sets it. Every
other way the dialogue goes away calls `Configure.stop`, which puts the
camera back and says nothing about whether anyone looked. It is set once per
project and survives a disconnect: it means somebody set the thresholds, not
that the hardware is up.

**Not every camera lets its exposure be set.** `CameraLoop.open` already
switches to dark and back as a check; it keeps whether `set_exposure` was
accepted as `controls_exposure`, and a network stream is never counted as
accepting it. The pipeline hands that on, `Cameras` records it as
`camera_controls_exposure` once the camera opens, and Configure shows a note
saying to darken the picture another way instead of an exposure box that
would change nothing. It is reset when the camera is put down: the next one
may well be able to.

**Configure applies as you go; Cancel takes it back.** Exposure, threshold
and the blinking LED reach the camera the moment they change, so you can see
what they do. `Configure.start` notes what they were (`_before`),
and `Configure.cancel` closes the dialogue and puts those back -- after
closing, so restoring the exposure doesn't take the camera dark again. Done
keeps them. Any other close (the hardware going) keeps them too.

**A dialog shown per browser keeps a `PerBrowser`.** Modals are built in
one browser at a time, but the loop has to know where each of its dialogs
is up: to take them all down, to not show one twice in a browser, and to
forget one whose browser has gone. `PerBrowser` does that once --
Configure keeps one limited to a single browser, the Save / Discard question
one with no limit -- so a new dialog gets the same behaviour by keeping one
rather than its own idea of who has it open.

**Whether the dialogue is open is a question, not a flag.** Ask
`Configure.is_open()`; nothing writes it down alongside. A flag raised on the
way in and cleared on only some of the ways out is this codebase's most
repeated bug, and it always ends the same way -- a button disabled for the
rest of the session by state nothing can clear.

**The dialogue belongs to one browser, so the app listens for that browser
leaving.** `on_client_disconnect` reaches `browser_left`, which puts the
camera back. Without it a refreshed page leaves the camera dark and an LED
blinking with no way to stop either.

**Choosing a camera is connecting it.** There is no Connect button: the
dropdown's `choose_camera(source, value)` opens a webcam by index or a stream
by address, and `NO_CAMERA` ("Choose your camera") puts it down.
`CameraConfig` keeps the kind (`source`) apart from where it is (`device` for
a webcam, `address` for a stream), so each field means one thing; `opens()` is
what they come to, and is None for a stream with no address yet -- chosen,
but nothing to open until the box under the dropdown holds one. Switching to
a webcam and back keeps the address. The
list is what `camera_list.CameraWatcher` last heard from the system -- asked
every two seconds, never by opening anything, and not at all mid-scan, when
the dropdown is greyed out. It names cameras; it does not recognise them.
Which one is right is for whoever is scanning to say.

Opening and starting a project both end in `Projects.switched`, which drops
what the session knew about the last one (`Session.forget_project`: the
strip's last sweep, the export note), clears the map, and picks the
project's backend and camera.

Opening a project reopens the camera it was last using if that index is
still plugged in, or its stream (`Cameras.reopen_saved`); otherwise it is back
to "Choose your camera". A camera that will not open goes back there too, and
so does one that stops answering: `CameraLoop` catches the failure, lets the
backend go if a scan was running, and reports `LOST`, which reaches the app
as `CameraLost` -- the scan stops, the dropdown resets, and you are told. The
backend still has its own Connect button, and changing project still puts it
down.

**Whether the camera should be dark travels in `CameraSpec`**, beside
exposure and threshold, so a camera reopened on a corrected device number
comes back the way it went rather than quietly light while the state still
says dark.

**A map is never changed in place.** Each step -- rescale, fill, recentre,
normals, the handle's transform -- returns a new `LedMap`, so the map on
show is never moved under the scene, and an export can't move the map it
came from. Its rows are LED ids ascending and unique, so the next LED on
the strip is the next row; its cameras are one `View` each, in `cameras`,
moved once with the map rather than once per LED that saw them.

**Imported scans are numbered by order, not by filename.** `led_map_2d_5.csv`
and `led_map_2d_9.csv` come in as views 0 and 1, counting only the files that
were maps. A number in somebody else's filename is their numbering; a
project's own ids run from zero without gaps.

**The scan in flight is a `Capture`.** `ui/capture.py` holds everything
about it -- its view id, name, what it is sweeping, what it has reached and
found, how much the last live reconstruction carried -- and which stage it
is at: `RUNNING`, or `UNDECIDED` while it waits on Save / Discard.
`ui/scanning.py` is what happens to it: `Scanning` holds one or `None`
(`app.capture` reads through to it), starts a sweep, feeds it detections,
and keeps, discards or asks about it as it ends, including the per-browser
Save / Discard modals. Kept, it becomes a `Scan` through `as_scan`; let go,
it is dropped. Anything new to know about a scan in flight goes on the
`Capture`, and anything new that happens to one goes on `Scanning` -- not on
the app: that is how ten loose fields and two lost-scan bugs came about.

**A scan is named for when it started.** `Scanning.begin` stamps the
`Capture`'s `name`, and that is what the camera in the scene, the discard
notice and the kept row all call it -- never "Scan N", which only a project
saved before scans had names still shows. An import has no start to go by,
so it takes the time its CSV was written.

**A stopped or moved scan is asked about, not decided.** The camera ends one
with `STOPPED` or `MOVED`, which arrive as `ScanFinished(stopped=True)` or
`(moved=True)`. Its `Capture` moves to `UNDECIDED` -- still drawn, since
what it found is what is being decided -- and `dialogs.ask_to_keep_a_scan` puts
Save / Discard to every browser, tracked by a `PerBrowser`. The first answer
reaches `Scanning.decide`; `stop_asking` takes the rest down. A browser leaving
takes only its own copy. A browser that connects meanwhile is
asked too (`browser_arrived`), or a refresh would leave the question with
nobody to answer it, and `Scanning.begin` refuses until somebody has. Saved
stopped, `scan_range` is cut to the LEDs it reached -- the rest were never
tried, not missed. Only a scan that found nothing is discarded unasked.
`abandon_capture` drops the question too, and a scan the app has already
given up on is not brought back by its ending arriving afterwards. The
hardware falling over -- a scan that failed, a camera lost, a backend gone
or disconnected -- goes through `Scanning.halt(reason)`, the one place a scan
is stopped from outside. It clears `scanning`; a scan that had found
something is asked about the same way, saying why it ended, and saved it is
cut to what it reached as a stopped one is -- one LED that would not go out
at the end of an hour's sweep used to throw the hour away. One that found
nothing is dropped. An undecided scan is left alone: it had finished, and
everything it found is already in the app. Only `Scanning` writes `scanning`. A camera lost (`Cameras.lost`) and a backend
gone (`LedBackend.gone`) both start with `app.hardware_lost(reason)`, which halts
the scan and closes Configure; each then puts down its own part.

**The project cannot change mid-scan.** `MMState.mid_scan()` is true while a
scan runs and while one waits on Save / Discard (`scan_undecided`). Load,
New and Import refuse (`Projects.refuse_while_scanning`), and the File tab's project
buttons and Start Scan are disabled -- swapping the project out would take
the scan with it.

**`scan_range` records what was swept, not what was typed.** A range can name
LEDs the strip hasn't got; recording those would call them missed rather than
never tried.

**One camera for the life of a project.** `populate_database` gives every view
one shared colmap camera and bundle adjustment solves that single lens from
all of them, which is why so few detections reconstruct. Scans from a second
camera would corrupt the map without erroring. `CameraConfig.device` is only
where the OS is keeping that camera today -- an index can move as cameras
come and go -- and choosing again corrects it; everything else on it
describes the camera and survives the change. Nothing checks that the
camera chosen is the one the scans were taken with: that was tried, and
every way of recognising a camera had a platform it fails on.

## Known gaps

- **No scan has yet detected a real LED.** The path from detection to
  reconstruction is unproven against hardware. Everything here is tested
  against dummy backends and fakes.
- Opening a webcam takes ~60s on at least one Windows machine. That is
  `cv2.VideoCapture`, not anything here.
- Point selection has no UI.
- `Jobs.start` spawns a daemon thread and only the tests join it. One app is
  safe because `busy()` guards it; two overlapping is not, and two of those
  opening a camera at once corrupts the heap inside cv2. See
  `Jobs.wait()`, and the test fixtures that call it. Work runs one at a time
  per lane: the camera and the LED driver are different devices and do not
  queue behind each other.
- Nothing stops a driver except the loop that owns it. If a driver is ever
  built somewhere other than `pipeline.start_backend`, it needs a
  `backend_close` on the way out or it keeps its port and its thread.
