# Custom backend instructions

Your backend isn't listed? You've your own LED driver? Well check you out clever-clogs!

Luckily, writing your own custom backend is super simple with a dash of Python!

## 1. Write it

Open a new python file called `my_backend.py` and copy the below stub into it.

```python
class Backend:
    def __init__(self):
        self.some_led_library.connect()

    def light(self, led_id: int | None) -> None:
        # Light the LED at led_id and turn every other one off.
        # led_id is None when they should all be off.
        # For example:
        self.some_led_library.clear()
        if led_id is not None:
            self.some_led_library.set_led(led_id, (255, 255, 255))
```

Got a backend from Marimapper V3 with `set_led(self, led_index, on)`? It still works as it is.

## 2. Run it

Start Marimapper with your new custom backend:

`marimapper --custom-backend my_backend.py`

Your backend is now at the top of the **Backend type** dropdown, named after your file, so `my_backend`.
Want a different name? Add `name = "Ceiling rig"` to your class.
Pick it and press **Connect**. If something's not right in your file, this is where you'll hear about it.

## 3. Check it

Once you've selected your camera and new backend, 
press **Configure** and your chosen LED should blink. If it does, you're ready to scan!

## Need an IP address or something?

Add a class variable called `settings`, each one gets a box under **Backend**. Whatever's typed in is saved with the
project and handed to your `__init__` when **Connect** is pressed:

```python
class Backend:
    settings = [
        ("server", "Server", "4.3.2.1", "Your controller's IP address."),
    ]

    def __init__(self, server):
        do_something_with(server)
```

## But my backend requires a library! Like `requests`! What do?

UV: `uv tool install --python 3.12 git+https://github.com/TheMariday/marimapper --with requests`

## Want more?

Uploading your map to your controller, saving it as a file, more settings,
or getting your backend built into Marimapper: it's all in the [advanced guide](../../marimapper/backends/backend_writing_guide.md).
