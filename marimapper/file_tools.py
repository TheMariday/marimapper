import math
import os
import numpy as np

from marimapper.led import MAX_LED_ID, LED2D, LedMap
import typing
from pathlib import Path


def load_detections(filename: Path, view_id) -> typing.Optional[list[LED2D]]:

    if not os.path.exists(filename):
        return None

    if not filename.suffix == ".csv":
        return None

    # utf-8-sig: a spreadsheet saving it puts a byte-order mark before "index"
    with open(filename, "r", encoding="utf-8-sig") as f:
        lines = f.readlines()

    if not lines:
        return None

    headings = [heading.strip() for heading in lines[0].strip().split(",")]

    if headings != ["index", "u", "v"]:
        return None

    leds = []

    for i in range(1, len(lines)):
        line = lines[i].strip().split(",")

        try:
            index = int(line[0])
            u = float(line[1])
            v = float(line[2])
        except (IndexError, ValueError):
            continue

        # skip rows nobody could have scanned, and positions that aren't numbers
        if not 0 <= index <= MAX_LED_ID:
            continue
        if not (math.isfinite(u) and math.isfinite(v)):
            continue

        leds.append(LED2D(index, view_id, u, v))

    return leds


def leds_2d_csv(leds: list) -> str:
    """index,u,v for anything with led_id, u and v: a scan's, or a flat map's."""
    lines = ["index,u,v"]

    for led in sorted(leds, key=lambda led_t: led_t.led_id):
        lines.append(f"{led.led_id},{led.u:f},{led.v:f}")

    return "\n".join(lines)


def leds_3d_ply(led_map: LedMap) -> str:
    """A point cloud with a vertex per LED index, from 0 to the highest
    placed: an LED never placed is at the origin, so vertex n is LED n."""
    vertices = np.zeros((int(led_map.ids.max()) + 1, 3))
    vertices[led_map.ids] = led_map.positions

    lines = f"""ply
format ascii 1.0
comment Generated from indexed CSV
element vertex {len(vertices)}
property float x
property float y
property float z
end_header
"""
    return lines + "".join(f"{x} {y} {z}\n" for x, y, z in vertices)


def leds_3d_csv(led_map: LedMap) -> str:
    lines = ["index,x,y,z,xn,yn,zn,error"]
    rows = zip(
        led_map.ids, led_map.positions, led_map.normals, led_map.errors, strict=True
    )
    for led_id, (x, y, z), (xn, yn, zn), error in rows:
        lines.append(f"{led_id},{x:f},{y:f},{z:f},{xn:f},{yn:f},{zn:f},{error:f}")

    return "\n".join(lines)
