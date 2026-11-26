"""The colmap database every view is reconstructed from.

Every view comes from the same camera moved around, so they all share one
set of lens parameters for colmap to solve."""

import sqlite3

import pytest

from marimapper.database_populator import populate_database
from utils import SCANS, get_all_2d_led_maps, get_test_dir


@pytest.fixture
def leds():
    return get_all_2d_led_maps(get_test_dir(SCANS))


def cameras_and_images(db_path):
    connection = sqlite3.connect(db_path)
    try:
        cameras = connection.execute("SELECT camera_id FROM cameras").fetchall()
        images = connection.execute("SELECT name, camera_id FROM images").fetchall()
    finally:
        connection.close()

    return [row[0] for row in cameras], {name: camera for name, camera in images}


def test_one_shared_camera_by_default(tmp_path, leds):
    db_path = tmp_path / "shared.db"
    populate_database(db_path, leds)

    cameras, images = cameras_and_images(db_path)

    assert len(cameras) == 1
    assert len(set(images.values())) == 1


def test_every_view_shares_the_one_camera(tmp_path, leds):
    db_path = tmp_path / "shared.db"
    populate_database(db_path, leds)

    cameras, images = cameras_and_images(db_path)
    views = sorted({led.view_id for led in leds})

    assert len(cameras) == 1
    assert len(images) == len(views)
    assert set(images.values()) == {cameras[0]}


def test_the_field_of_view_sets_the_starting_focal_length(tmp_path, leds):
    def params(fov):
        db_path = tmp_path / f"fov{fov}.db"
        populate_database(db_path, leds, fov_in_degrees=fov)
        connection = sqlite3.connect(db_path)
        try:
            return connection.execute("SELECT params FROM cameras").fetchall()
        finally:
            connection.close()

    narrow, wide = params(40), params(90)

    # a narrower field of view means a longer focal length
    assert len(narrow) == 1 and len(wide) == 1
    assert narrow[0][0] != wide[0][0]
