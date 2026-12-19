"""Colours for viser's lit meshes that come out on screen as asked.

viser lights a mesh by the scene's ambient light and passes what it gives
through three.js's ACES filmic tone mapping, which neither marimapper nor
viser's Python side can turn off. A mesh's colour is read as linear, too, not
sRGB. Sent as they are, colours came out washed out: white at 204, a dark
grey's 16 at 37, and saturated colours paler.

That pipeline is run backwards here, so a colour sent through `shown_as`
lands on the colour asked for. ACES can't make every colour: one past what it
reaches, a strong yellow's blue going below about 120, gets the nearest it
can. Measured against viser 1.1 and three.js 0.186: if either changes how it
lights or tone maps, colours drift, and test_tone says how.
"""

import functools

import numpy as np

# the scene's ambient light, which the meshes drawn through this are lit by:
# a standard material's diffuse is it over pi, so this makes 1.5 of the colour
AMBIENT_LIGHT = 1.5 * np.pi
LIT = AMBIENT_LIGHT / np.pi
EXPOSURE = 1.0  # react-three-fiber's toneMappingExposure

# three.js's ACESFilmicToneMapping, its matrices row by row
ACES_IN = np.array(
    [
        [0.59719, 0.35458, 0.04823],
        [0.07600, 0.90834, 0.01566],
        [0.02840, 0.13383, 0.83777],
    ]
)
ACES_OUT = np.array(
    [
        [1.60475, -0.53108, -0.07367],
        [-0.10208, 1.10813, -0.00605],
        [-0.00327, -0.07276, 1.07602],
    ]
)
NEWTON_STEPS = 40


def _to_linear(srgb: np.ndarray) -> np.ndarray:
    s = np.asarray(srgb, dtype=float) / 255
    return np.where(s <= 0.04045, s / 12.92, ((s + 0.055) / 1.055) ** 2.4)


def _to_srgb(linear: np.ndarray) -> np.ndarray:
    lin = np.clip(linear, 0.0, 1.0)
    return 255 * np.where(
        lin <= 0.0031308, 12.92 * lin, 1.055 * lin ** (1 / 2.4) - 0.055
    )


def _fit(v: np.ndarray) -> np.ndarray:
    """ACES's RRT and ODT, as three.js fits them."""
    return (v * (v + 0.0245786) - 0.000090537) / (
        v * (0.983729 * v + 0.4329510) + 0.238081
    )


def _unfit(y: np.ndarray) -> np.ndarray:
    """What _fit was given to give y: the positive root of its quadratic."""
    a = 1 - 0.983729 * y
    b = 0.0245786 - 0.432951 * y
    c = -(0.000090537 + 0.238081 * y)
    return (-b + np.sqrt(b * b - 4 * a * c)) / (2 * a)


def on_screen(sent) -> np.ndarray:
    """The sRGB colour, 0 to 255, a mesh of this colour shows."""
    lit = np.asarray(sent, dtype=float) / 255 * LIT * EXPOSURE / 0.6
    return _to_srgb(ACES_OUT @ _fit(ACES_IN @ lit))


@functools.lru_cache(maxsize=256)
def _sent_for(wanted: tuple) -> tuple:
    """The colour to send for this one, the nearest it can be to it."""
    target = np.asarray(wanted, dtype=float)
    # run backwards, then held to what can be sent and nudged nearer from there
    reachable = np.clip(np.linalg.solve(ACES_OUT, _to_linear(target)), 0, 0.99)
    lit = np.linalg.solve(ACES_IN, _unfit(reachable)) * 0.6 / EXPOSURE
    sent = np.clip(lit / LIT * 255, 0, 255)
    for _ in range(NEWTON_STEPS):
        step = 1e-2
        slope = np.column_stack(
            [
                (on_screen(sent + d) - on_screen(sent - d)) / (2 * step)
                for d in np.eye(3) * step
            ]
        )
        miss = on_screen(sent) - target
        sent = np.clip(sent - 0.5 * np.linalg.lstsq(slope, miss, rcond=None)[0], 0, 255)
    return tuple(int(c) for c in np.round(sent))


def shown_as(colors) -> np.ndarray:
    """(n, 3) uint8 to send for meshes to show these sRGB colours."""
    colors = np.asarray(colors, dtype=np.uint8).reshape(-1, 3)
    unique, which = np.unique(colors, axis=0, return_inverse=True)
    sent = np.array([_sent_for(tuple(int(c) for c in color)) for color in unique])
    return sent.reshape(-1, 3)[which.reshape(-1)].astype(np.uint8)
