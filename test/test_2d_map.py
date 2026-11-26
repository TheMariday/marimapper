import tempfile
from pathlib import Path
from marimapper.file_tools import load_detections
from marimapper.led import MAX_LED_ID
from utils import get_led


def test_partially_valid_data():
    temp_led_map_file = tempfile.NamedTemporaryFile(delete=False, suffix=".csv")
    temp_led_map_file.write(b"""index,u,v
0,0.379490,0.407710
2,0,0
2.2,0,0
bananas,apples,grapes
""")
    temp_led_map_file.close()

    led_map = load_detections(Path(temp_led_map_file.name), 0)

    assert led_map is not None

    assert len(led_map) == 2

    assert get_led(led_map, 0).point.position[0] == 0.379490
    assert get_led(led_map, 0).point.position[1] == 0.407710
    assert get_led(led_map, 2).point.position[0] == 0
    assert get_led(led_map, 2).point.position[1] == 0


def test_missing_headers():
    temp_led_map_file = tempfile.NamedTemporaryFile(delete=False, suffix=".csv")
    temp_led_map_file.write(b"""index,v,u
0,0.379490,0.407710""")

    temp_led_map_file.close()

    led_map = load_detections(Path(temp_led_map_file.name), 0)

    assert led_map is None, "led map successfully loaded without correct headers"


def test_invalid_path():

    led_map = load_detections(Path("doesnt-exist-i-hope"), 0)
    assert led_map is None, "led map successfully loaded from invalid file"


def written(tmp_path, body: str) -> Path:
    path = tmp_path / "led_map_2d_0.csv"
    path.write_text(body)
    return path


def test_an_led_id_nobody_could_have_scanned_is_skipped(tmp_path):
    """The id becomes a strip width further on, so it cannot be arbitrary."""
    path = written(tmp_path, f"index,u,v\n0,0.1,0.1\n{MAX_LED_ID + 1},0.2,0.2\n")

    leds = load_detections(path, view_id=0)

    assert [led.led_id for led in leds] == [0]


def test_the_highest_led_there_is_is_still_read(tmp_path):
    path = written(tmp_path, f"index,u,v\n{MAX_LED_ID},0.2,0.2\n")

    assert [led.led_id for led in load_detections(path, view_id=0)] == [MAX_LED_ID]


def test_a_negative_led_id_is_skipped(tmp_path):
    path = written(tmp_path, "index,u,v\n-1,0.1,0.1\n2,0.2,0.2\n")

    assert [led.led_id for led in load_detections(path, view_id=0)] == [2]


def test_a_position_that_is_not_a_number_is_skipped(tmp_path):
    """float() takes these happily, and they poison the reconstruction."""
    path = written(tmp_path, "index,u,v\n0,inf,0.1\n1,0.1,nan\n2,0.2,0.2\n")

    assert [led.led_id for led in load_detections(path, view_id=0)] == [2]
