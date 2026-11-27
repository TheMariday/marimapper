import math
import os
from marimapper.led import MAX_LED_ID, Point2D, LED3D, LED2D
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

        leds.append(LED2D(index, view_id, Point2D(u, v)))

    return leds


def leds_2d_csv(leds: list[LED2D]) -> str:
    lines = ["index,u,v"]

    for led in sorted(leds, key=lambda led_t: led_t.led_id):
        lines.append(f"{led.led_id},{led.point.u():f},{led.point.v():f}")

    return "\n".join(lines)


def leds_3d_ply(leds: list[LED3D]) -> str:

    vertices = [(0.0, 0.0, 0.0)] * (max(led.led_id for led in leds) + 1)
    for led in leds:
        vertices[led.led_id] = led.point.position

    lines = f"""ply
format ascii 1.0
comment Generated from indexed CSV
element vertex {len(vertices)}
property float x
property float y
property float z
end_header
"""
    for x, y, z in vertices:
        lines += f"{x} {y} {z}\n"

    return lines


def leds_3d_csv(leds: list[LED3D]) -> str:
    lines = ["index,x,y,z,xn,yn,zn,error"]

    for led in sorted(leds, key=lambda led_t: led_t.led_id):
        lines.append(
            f"{led.led_id},"
            f"{led.point.position[0]:f},"
            f"{led.point.position[1]:f},"
            f"{led.point.position[2]:f},"
            f"{led.point.normal[0]:f},"
            f"{led.point.normal[1]:f},"
            f"{led.point.normal[2]:f},"
            f"{led.point.error:f}"
        )

    return "\n".join(lines)
