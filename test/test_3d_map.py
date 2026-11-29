from marimapper.file_tools import leds_3d_csv, leds_3d_ply
from marimapper.led import LedMap


def test_a_3d_csv_has_a_row_per_led_with_its_normal_and_error():
    led_map = LedMap.of(
        {0: (0, 0, 0), 3: (1, 2, 3)}, normals={3: (1, 1, 1)}, errors={3: 1.0}
    )

    lines = leds_3d_csv(led_map).splitlines()

    assert lines[0].split(",") == ["index", "x", "y", "z", "xn", "yn", "zn", "error"]
    assert [float(v) for v in lines[2].split(",")] == [3, 1, 2, 3, 1, 1, 1, 1]
    assert len(lines) == 3


def test_a_ply_has_a_vertex_per_index_with_the_unplaced_at_the_origin():
    lines = leds_3d_ply(LedMap.of({0: (1, 1, 1), 2: (2, 2, 2)})).splitlines()

    assert "element vertex 3" in lines
    vertices = lines[lines.index("end_header") + 1 :]
    assert [[float(v) for v in vertex.split()] for vertex in vertices] == [
        [1, 1, 1],
        [0, 0, 0],
        [2, 2, 2],
    ]
