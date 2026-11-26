"""Which LEDs to scan, as text.

0-600                every LED from 0 to 600, both ends included
0,45,100-200         one, another, and a run
100-300,400-404,6    any mixture; duplicates and overlaps are harmless
"""

from typing import Iterable

from marimapper.led import MAX_LED_ID

SEPARATOR = ","
SPAN = "-"


class BadRange(ValueError):
    """The text isn't a range, with a reason worth showing someone."""


def parse(text: str) -> list:
    """The LED ids this text asks for, each once, in order. Raises BadRange."""
    leds = set()

    for part in text.split(SEPARATOR):
        part = part.strip()
        if not part:
            continue
        leds.update(_parse_part(part))

    return sorted(leds)


def _parse_part(part: str) -> Iterable:
    if SPAN not in part:
        return [_parse_led(part, part)]

    first, span, last = part.partition(SPAN)
    first, last = first.strip(), last.strip()

    if not first or not last:
        raise BadRange(f"'{part}' is missing one end of the range")
    if SPAN in last:
        raise BadRange(f"'{part}' has too many dashes")

    start = _parse_led(first, part)
    end = _parse_led(last, part)

    if end < start:
        raise BadRange(f"'{part}' counts backwards; write it as {end}-{start}")

    return range(start, end + 1)


def _parse_led(value: str, part: str) -> int:
    try:
        led = int(value)
    except ValueError:
        raise BadRange(f"'{part}' is not a number or a range of them") from None

    if led < 0:
        raise BadRange(f"'{part}' asks for a negative LED")

    # a range is held id by id, so a stray zero would be gigabytes
    if led > MAX_LED_ID:
        raise BadRange(
            f"'{part}' goes past LED {MAX_LED_ID:,}, the most Marimapper will scan"
        )

    return led


EXAMPLES = "Try `0-99`, `0,5,10` or `0-49,100-149`."


def problem(text: str, available: int = None) -> str:
    """Why these LEDs can't be scanned, or "" when they can.

    available: how many LEDs the backend reports, when one is connected.
    """
    try:
        leds = parse(text)
    except BadRange as wrong:
        return str(wrong)

    if not leds:
        return "No LEDs selected"
    if available is not None and leds[-1] >= available:
        if available == 0:
            return "This backend reports no LEDs"
        return f"LEDs only go up to {available - 1} on this backend"
    return ""


def describe(text: str, available: int = None) -> str:
    """The line under the LEDs box: what is selected, or what is wrong with it."""
    written_wrong = problem(text)
    if written_wrong:
        return f"**{written_wrong}.** {EXAMPLES}"
    too_far = problem(text, available)
    if too_far:
        return f"**{too_far}.**"

    leds = parse(text)
    if len(leds) == 1:
        return f"_LED {leds[0]}_"

    return f"_{len(leds)} LEDs, {leds[0]} to {leds[-1]}_"


def selection(text: str, available: int = None) -> list:
    """The LEDs this text asks for, or none while it is half typed or reaches
    past the backend's last LED."""
    if problem(text, available):
        return []
    return parse(text)


def bounds(text: str):
    """The lowest and highest LED asked for, or None, without building the list."""
    lowest = highest = None

    for part in text.split(SEPARATOR):
        part = part.strip()
        if not part:
            continue
        try:
            ids = _parse_part(part)
        except BadRange:
            return None

        first, last = ids[0], ids[-1]
        lowest = first if lowest is None else min(lowest, first)
        highest = last if highest is None else max(highest, last)

    return None if lowest is None else (lowest, highest)


def to_text(leds: list) -> str:
    """The text that asks for exactly these LEDs, runs collapsed."""
    ids = sorted(set(leds))
    if not ids:
        return ""

    parts = []
    start = previous = ids[0]

    for led in ids[1:] + [None]:
        if led == previous + 1:
            previous = led
            continue
        parts.append(str(start) if start == previous else f"{start}{SPAN}{previous}")
        start = previous = led

    return SEPARATOR.join(parts)
