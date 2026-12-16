# Backends: the advanced guide

# Part 1: Everything a backend can do

## The rules

- The class is called `Backend`
- `light(self, led_id: int | None)` lights that LED and turns every other one off. `light(None)` turns them all off.
  Marimapper checks it takes exactly one argument when you press **Connect**
- `light(None)` can come more than once in a row, as Marimapper asks again when an LED doesn't go out.
  Send it again each time, don't skip it because you think everything's already off
- Got a V3 backend with `set_led(self, led_index, on)` instead? That still works, Marimapper turns
  `light` into `set_led` calls for you. Anything your controller was already showing stays lit though,
  as it only turns off LEDs it lit itself
- Any settings go in a `settings` list on the class, see [Settings](#settings)
- Want a nicer name in the dropdown than your file's? Give the class one: `name = "Ceiling rig"`
- Marimapper doesn't know how many LEDs you've got, so it lights whatever's typed in the LEDs box.
  Making sure your controller has them is down to you
- Something wrong in `__init__`, like a controller that isn't there? Raise an exception saying what's wrong,
  like a `RuntimeError` or `ConnectionError`, and its message will pop up in the browser when someone presses **Connect**

## Uploading a map

If your controller supports uploading a completed 3D map, add `upload_map`.

This turns on the **Upload my_backend Map** button under **File** → **Backend export**, for when your map is complete.
Without it, the button reads **Upload my_backend Map (not implemented)**. Uploads get 30 seconds to finish.

```python
    def upload_map(self, positions: dict) -> None:
        # positions come in as {led_index: (x, y, z)}
        # It's down to you how you upload this to your controller
        # raise if the controller refuses it, and the reason will be shown
        pass
```

## Downloading a map

Can't upload it directly? Add `download_map` to export the map as a file instead.
This turns on the **Download my_backend Map** button under **File** → **Backend export**.

Keep the `@staticmethod`! It works without anything connected, so it doesn't get a `self`.

```python
    @staticmethod
    def download_map(positions: dict) -> tuple[str, bytes]:
        # positions come in as {led_index: (x, y, z)}, only the LEDs that got a position
        # do something with it and return a filename and byte data.
        return "some_kinda_map.something", b"somekindabytedata"
```

## Closing

Holding a serial port or running a thread? Add `close` and let go of it, this is called when you press **Disconnect**.

```python
    def close(self) -> None:
        pass
```

## Settings

Each setting is `(name, label, default, hint, choices)`:

- The name is the `__init__` argument it's handed to
- The label is what people see next to the box
- The default decides the box. `True`/`False` gets a checkbox, a whole number gets a number box, anything else gets text
- The hint pops up when you hover over it, and it's optional
- The choices are optional too. A `range` gets a slider, so `range(1, 256)` slides from 1 to 255, and a tuple gets a
  dropdown. The default should be one of them, or it starts on the first

```python
class Backend:
    settings = [
        ("server", "Server", "4.3.2.1", "Your controller's IP address."),
        ("brightness", "Brightness", 100, "How bright the lit LED is.", range(1, 256)),
        ("rgbw", "RGBW", False, "Tick if your LEDs have a white channel."),
    ]

    def __init__(self, server, brightness, rgbw):
        do_something_with(server)
        do_something_with(brightness)
        do_something_with(rgbw)
```

# Part 2: Getting it built into Marimapper

A built-in backend is the exact same `Backend` class as a custom one, settings and all. Marimapper reads,
builds and checks both the same way. The only difference is that yours lives in Marimapper instead of in a
file named on the command line.

## Step 1: Add a file

Add a file like `marimapper/backends/my_backend.py` and put your `Backend` class in it, just as you would for a
custom one, but this time with a `name`:

```python
class Backend:
    name = "MyBackend"
    settings = [
        ("fruit_1", "Fruit 1", "bananas", "The first fruit."),
        ("fruit_2", "Fruit 2", "oranges", "The second fruit."),
    ]

    def __init__(self, fruit_1, fruit_2):
        pass

    def light(self, led_id: int | None) -> None:
        pass
```

The name is what's in the **Backend type** dropdown. It and the setting names are saved in people's projects,
so pick good ones, they're there for keeps!

## Step 2: Dependencies

Need a library? Add it to `dependencies` in `pyproject.toml`, with a comment saying which backend needs it,
like `pyserial` and `requests` have.

## Step 3: Adding it to the list of known backends

In `marimapper/backends/backend_utils.py` there's a list of backends making up the dropdown, add yours to it:

```python
from marimapper.backends import artnet, fadecandy, fcmega, my_backend, pixelblaze, wled

BACKENDS = tuple(
    BackendSpec(driver.name, driver)
    for driver in (
        ...
        my_backend.Backend,
    )
)
```

## Step 4: Test it!

Run the tests with `uv run pytest`. `test/test_backend.py` already checks that every backend in `BACKENDS`
takes its settings and that it's in the dropdown, so yours gets that for free!

Add your name to `test_the_built_in_names_saved_in_projects_stay_put` and your setting names to
`test_the_built_in_setting_names_saved_in_projects_stay_put` while you're there, so nobody renames them by accident.

## Step 5: Add the docs!

Add a new readme to the `docs/backends` folder and link it in the backends list in the main `README.md`.

Each one there has a status, 🟢 Tested, 🟠 Community tested or 🔴 Experimental, so start yours at:

```markdown
- 🔴 [MyBackend](docs/backends/MyBackend.md) - Experimental
```

## Step 6: Have a cuppa, you've earned it!

Congrats! Now get that PR raised and let's get it supported!

Not sure about any of it? Drop me a [GitHub issue](https://github.com/TheMariday/marimapper/issues)
or find me on [Telegram](https://t.me/themariday).
