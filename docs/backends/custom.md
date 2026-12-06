# Custom Backend Instructions

Your backend isn't listed? You've your own LED driver? Well check you out clever-clogs!

Luckily, writing your own custom backend is super simple with a dash of Python!

Open a new python file called `my_backend.py` and copy the below stub into it.

```python
class Backend:
    def __init__(self):
        # connect to some device here!
        pass

    def get_led_count(self) -> int:
        # return the number of leds your system can control here
        return 0

    def set_led(self, led_index: int, on: bool) -> None:
        # Write your code for controlling your LEDs here
        # It should turn on or off the LED at the led_index depending on the "on" variable
        # For example:
        # if on:
        #     some_led_library.set_led(led_index, (255, 255, 255))
        # else:
        #     some_led_library.set_led(led_index, (0, 0, 0))
        pass
```

Fill out the blanks and start marimapper with it:

`marimapper --custom-backend my_backend.py`

Your backend is now at the top of the **Backend Type** dropdown, named after your file, so `my_backend`.
Pick it and press **Connect**. If something's not right in your file, this is where you'll hear about it.

Then press **Configure** and your chosen LED should blink. If it does, you're ready to scan!

## Map results

If your controller supports uploading a completed 3D map, add the following function.

This adds an **Upload map** button under **File** → **Backend export** when your backend is picked, for when your map is complete.

```python
    def upload_map(self, positions: dict) -> None:
        # positions come in as {led_index: (x, y, z)}
        # It's down to you how you upload this to your controller
        pass
```

You can also add a function to handle exporting the 3D map as a file.

This is useful if you cannot upload the map directly, and adds a **Download map** button under **File** → **Backend export** when your backend is picked.

```python
    @staticmethod
    def download_map(positions: dict, led_count: int) -> tuple[str, bytes]:
        # positions come in as {led_index: (x, y, z)}
        # led_count is how many LEDs the file needs room for, some may not have a position
        # do something with it and return a filename and byte data.
        return "some_kinda_map.something", b"somekindabytedata"
```

The map comes out the way it's turned in the 3D view, so line it up under **Orientation** first.

## Extra credit

Add either of these to your `Backend` and marimapper will pick them up:

```python
class Backend:
    ...

    def close(self) -> None:
        # Let go of any ports or threads, this is called when you press Disconnect
        pass

    def blackout(self, last_lit) -> None:
        # Turn everything off! Every time marimapper turns an LED off, it comes through here
        # last_lit is the only LED marimapper could have lit, so turning off just that one is fine
        # It's None when marimapper doesn't know, like the first time after connecting,
        # when your controller might still be playing its own show. Then, turn off the lot
        # Without this, marimapper uses set_led(last_lit, False) instead, or LED 0 when it's None
        pass
```

## Settings boxes

Need to be told something, like an IP address? Ask for it with `settings`, and each one gets a box under
**Backend**. Whatever's typed in is saved with the project and handed to your `__init__` when **Connect** is pressed:

```python
class Backend:
    settings = [
        ("server", "Server", "4.3.2.1", "Your controller's IP address."),
        ("brightness", "Brightness", 100),
    ]

    def __init__(self, server, brightness):
        # server and brightness are whatever's in the boxes
        pass
```

Each one is `(name, label, default, hint)`, the hint being optional. The name is the `__init__` argument it's
handed to, and the default decides the box: `True`/`False` gets a checkbox, a whole number gets a number box,
anything else gets text. The boxes are greyed out while connected, so press **Disconnect** to change them.

## But my backend requires a library! Like `requests`! What do?

Pip: `pip install requests`

PipX: `pipx inject marimapper requests`

UV: `uv tool install git+https://github.com/TheMariday/marimapper --with requests`

If you think others would find your backend useful (behave), please drop me a Github Issue,
find me on Telegram or open a pull request so we can add it into marimapper!

There's a guide for that [here](../../marimapper/backends/backend_writing_guide.md)
