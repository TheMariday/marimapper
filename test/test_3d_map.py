from marimapper.file_tools import leds_3d_csv
from marimapper.led import LedMap


def test_a_3d_csv_has_a_row_per_led_with_its_normal_and_error():
    led_map = LedMap.of(
        {0: (0, 0, 0), 3: (1, 2, 3)}, normals={3: (1, 1, 1)}, errors={3: 1.0}
    )

    lines = leds_3d_csv(led_map).splitlines()

    assert lines[0].split(",") == ["index", "x", "y", "z", "xn", "yn", "zn", "error"]
    assert [float(v) for v in lines[2].split(",")] == [3, 1, 2, 3, 1, 1, 1, 1]
    assert len(lines) == 3
