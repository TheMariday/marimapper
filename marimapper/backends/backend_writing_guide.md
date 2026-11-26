# So you want to contribute a new backend?

Here are a few things you'll need:

# Step 1:
Create a new folder with the name of your backend in the backends directory and stick an empty `__init__.py` in that bad boy.

Next, add a file like `my_backend.py`

Let's look at what we need in said file:

# Step 2: Creating the basic backend file

Firstly, we need the meat of the backend, you can find details on how to do that [here](../../docs/backends/custom.md)

The class is called `Backend`, the same as a custom one, but this time it gets told things, like where to find your LEDs.

```python
class Backend:

    def __init__(self, fruit_1, fruit_2):
        pass

    def get_led_count(self) -> int:
        pass

    def set_led(self, led_index: int, on: bool) -> None:
        pass
```

`upload_map`, `download_map`, `close` and `blackout` work here too, see the extra credit in the custom backend guide.

The only thing you'll need to do extra is add the dependencies to the `pyproject.toml` file

# Step 3: Add the factory

Next we need the backend factory.
This seems a bit tricky, but we are just packaging our backend constructor with all the settings it needs to be created later.

```python
from functools import partial


def factory(fruit_1, fruit_2):
    return partial(Backend, fruit_1, fruit_2)
```

Keep the factory to just that. If a setting might be wrong, like an IP address that isn't one, check it in your
`Backend`'s `__init__` and raise a `RuntimeError` saying what's wrong. That'll pop up in the browser when someone
presses **Connect**.

# Step 4: Adding it to the list of known backends

In `marimapper/backends/backend_utils.py` there's a tuple called `BACKENDS`, add yours to it

```python
from marimapper.backends.my_backend import my_backend

BACKENDS = (
    ...
    BackendSpec(
        "MyBackend",
        my_backend.factory,
        (
            Setting("fruit_1", "Fruit 1", "bananas", "The first fruit."),
            Setting("fruit_2", "Fruit 2", "oranges", "The second fruit."),
        ),
        driver=my_backend.Backend,
    ),
)
```

Each `Setting` is one box in the browser, and the project remembers what was typed in it:

- The first bit is the name of the factory's argument it gets passed to
- Then the label people see, and its default
- The default decides the box. `True`/`False` gets a checkbox, a whole number gets a number box, anything else gets text
- The last bit is the hint that pops up when you hover over it

No settings at all? Leave the tuple out, like FCMega.

The first bit of the `BackendSpec` is the name in the dropdown, and it's saved in people's projects,
so pick a good one, it's there for keeps!

# Step 5: Test it!

Run the tests with `uv run pytest`. `test/test_backend.py` already checks that every backend in `BACKENDS`
has a factory that takes its settings and that it's in the dropdown, so yours gets that for free!

# Step 6: Add the docs!

Add a new readme to the docs/backends folder and link it in the main README.md

# Step 7: Have a cuppa, you've earned it!

Congrats! you've now added a custom backend, now get that PR raised and let's get it supported!
