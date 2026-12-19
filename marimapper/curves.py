"""The curve a gap is filled along: a cubic Bezier leaving one end of the
gap and arriving at the other the way the strip runs either side of it,
as long as the strip it fills. Only geometry: see led.fill_gaps."""

import numpy as np

# points along a curve, for measuring it and spacing its LEDs along it
CURVE_SAMPLES = 200
# halvings in the search for the handles that fit a curve to its length
CURVE_SEARCH_STEPS = 24
# the longest a curve's handles are stretched to, in LED spacings: a curve
# only guesses a gap with one bend in it, and a long gap between ends close
# together otherwise stretched one out of the model to make up its length
CURVE_MAX_REACH = 8.0
# a gap whose strip runs within this of its chord either side is a straight
# strip's: its ends only look too close from where they were placed, and
# stretching a curve between them would fold it back on itself
STRAIGHT_ENOUGH_DEG = 10.0


def _handled(start, end, from_start, from_end) -> tuple:
    """Which way a curve leaves start and runs into end: along the chord for a
    side with no strip to go by."""
    chord = end - start
    from_start = unit(chord) if from_start is None else from_start
    from_end = unit(-chord) if from_end is None else from_end
    return from_start, from_end


def _curve(start, end, from_start, from_end, reach) -> tuple:
    """A cubic Bezier from start to end with handles this long, and how far
    along it each of its CURVE_SAMPLES is."""
    controls = (start, start + from_start * reach, end + from_end * reach, end)
    points = _bezier(controls, np.linspace(0.0, 1.0, CURVE_SAMPLES))
    steps = np.linalg.norm(np.diff(points, axis=0), axis=1)
    return controls, np.concatenate([[0.0], np.cumsum(steps)])


def curve_between(start, end, from_start, from_end, fractions, length) -> np.ndarray:
    """LEDs these fractions of the way along a cubic Bezier from start to end,
    which runs into the gap from either end the way the strip does, or along
    the chord where there is no strip to go by. Its handles are as long as
    makes the steps from start to each LED to end add up to the strip it
    fills, length: its LEDs would bunch up or spread out otherwise. They are
    a third of the chord where the strip runs straight through the gap, as
    nothing says which way it would bow, or where the ends are already as
    far apart as the strip, as the wire ran long between them round a
    panel's corner. Never so long that the curve folds back on itself, nor
    past CURVE_MAX_REACH spacings: a long gap between ends close together is
    left short, and refused, rather than stretched out of the model."""
    from_start, from_end = _handled(start, end, from_start, from_end)
    s = np.linspace(0.0, 1.0, CURVE_SAMPLES)

    def placed(reach) -> tuple:
        """The LEDs evenly along the curve with handles this long, and how
        far it is from start to each of them to end."""
        controls, run = _curve(start, end, from_start, from_end, reach)
        leds = _bezier(controls, np.interp(fractions * run[-1], run, s))
        steps = np.linalg.norm(np.diff(np.vstack([start, leds, end]), axis=0), axis=1)
        return leds, steps.sum()

    chord = np.linalg.norm(end - start)
    across = unit(end - start)
    # how far each handle points across the gap at the other end
    toward = np.dot(from_start, across), -np.dot(from_end, across)
    if chord >= length or min(toward) > np.cos(np.radians(STRAIGHT_ENOUGH_DEG)):
        return placed(chord / 3)[0]
    low, high = 0.0, CURVE_MAX_REACH * length / (len(fractions) + 1)
    if min(toward) > 0:
        # handles pointing at each other stop short of folding it back
        high = min(high, folds_beyond(chord, *toward))
    for _ in range(CURVE_SEARCH_STEPS):
        middle = (low + high) / 2
        low, high = (middle, high) if placed(middle)[1] < length else (low, middle)
    return placed(high)[0]


def folds_beyond(chord: float, start_toward: float, end_toward: float) -> float:
    """The longest handles a cubic Bezier can have, pointing these shares of
    their length at each other along its chord, before it runs backwards
    along that chord: folds back on itself. Its speed along the chord is a
    quadratic in its control points that stays at or above zero while
    chord - (a + c) * reach >= -sqrt(a * c) * reach."""
    a, c = start_toward, end_toward
    return chord / (a + c - np.sqrt(a * c))


def _bezier(controls, s: np.ndarray) -> np.ndarray:
    b0, b1, b2, b3 = controls
    s = s[:, None]
    return (
        (1 - s) ** 3 * b0
        + 3 * (1 - s) ** 2 * s * b1
        + 3 * (1 - s) * s**2 * b2
        + s**3 * b3
    )


def unit(vector) -> np.ndarray:
    length = np.linalg.norm(vector)
    return vector / length if length > 0 else np.zeros(3)
