"""The bench test's custom backend: it loads as one, and does what the steps expect."""

import json
from pathlib import Path

import pytest

from marimapper.backends.custom.custom_backend import (
    load_custom_backend,
    load_custom_class,
    settings_of,
)

BENCH_BACKEND = Path(__file__).parent.parent / "docs" / "bench" / "bench_backend.py"


class FakeFCMega:
    """The FCMega without one plugged in."""

    def __init__(self):
        self.off, self.closed = [], False

    def get_led_count(self):
        return 9600

    def set_led(self, led_index, on):
        if not on:
            self.off.append(led_index)

    def close(self):
        self.closed = True


@pytest.fixture
def connect(tmp_path, monkeypatch):
    """Connect it as the boxes would, to a pretend FCMega, saving into tmp_path."""
    module = load_custom_class(BENCH_BACKEND).__init__.__globals__
    monkeypatch.setitem(module, "FCMega", FakeFCMega)
    monkeypatch.setitem(module, "UPLOADED", tmp_path / "uploaded.json")

    def connect(**values):
        return load_custom_backend(BENCH_BACKEND, values)

    return connect


def test_its_faults_are_boxes_under_backend():
    named = [setting.name for setting in settings_of(BENCH_BACKEND)]

    assert named == ["skip_first_off", "never_off", "fail_connect"]


def test_it_is_a_custom_backend_with_every_extra(connect):
    backend = connect()

    assert backend.get_led_count() == 9600  # the FCMega's
    for extra in ("blackout", "close", "upload_map", "download_map"):
        assert callable(getattr(backend, extra))


def test_it_says_each_call(connect, capsys):
    backend = connect()
    backend.set_led(3, True)
    backend.blackout(3)
    backend.close()

    assert backend.inner.off == [3] and backend.inner.closed
    said = capsys.readouterr().out
    for call in ("__init__", "set_led(3, True)", "blackout(3)", "close()"):
        assert call in said


def test_no_fault_by_default(connect, capsys):
    backend = connect()
    backend.blackout(10)

    assert "ignored it" not in capsys.readouterr().out


def test_the_first_off_can_go_missing_once(connect, capsys):
    backend = connect(skip_first_off=10)

    backend.blackout(10)
    backend.blackout(10)

    assert capsys.readouterr().out.count("ignored it") == 1
    assert backend.inner.off == [10], "out the second time"


def test_an_led_can_never_go_out(connect, capsys):
    backend = connect(never_off=10)

    for _ in range(3):
        backend.blackout(10)
    backend.blackout(11)

    assert capsys.readouterr().out.count("ignored it") == 3


def test_connect_can_fail_with_a_message(connect):
    with pytest.raises(RuntimeError, match="test: no controller"):
        connect(fail_connect="test: no controller")


def test_its_maps(connect, tmp_path):
    backend = connect()
    positions = {0: (1.0, 2.0, 3.0), 4: (0.0, 0.5, 1.0)}

    backend.upload_map(positions)
    assert json.loads((tmp_path / "uploaded.json").read_text())["4"] == [0, 0.5, 1]

    name, body = type(backend).download_map(positions, 30)
    assert name == "bench_map.json"
    assert json.loads(body)["led_count"] == 30
