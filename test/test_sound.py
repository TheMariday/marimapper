"""The sound at the end of a scan: which one, and when there is none."""

import sys
import types

from marimapper import sound


def test_windows_plays_the_tones(monkeypatch):
    beeps = []
    fake = types.SimpleNamespace(Beep=lambda f, d: beeps.append((f, d)))
    monkeypatch.setitem(sys.modules, "winsound", fake)

    sound.play(sound.DONE_TONES)

    assert beeps == sound.DONE_TONES


def test_without_winsound_it_rings_the_bell(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "winsound", None)  # import fails

    sound.play(sound.FAILED_TONES)

    assert capsys.readouterr().out == "\a"


def test_a_speaker_that_isnt_there_falls_back_to_the_bell(monkeypatch, capsys):
    def broken(_f, _d):
        raise RuntimeError("no sound device")

    monkeypatch.setitem(sys.modules, "winsound", types.SimpleNamespace(Beep=broken))

    sound.play(sound.DONE_TONES)

    assert capsys.readouterr().out == "\a"


def test_scan_ended_picks_the_tones_without_waiting(monkeypatch):
    started = []

    class Thread:
        def __init__(self, target, args, daemon):
            assert daemon, "the app must not wait for a sound to end"
            started.append(args[0])

        def start(self):
            pass

    monkeypatch.setattr(sound.threading, "Thread", Thread)

    sound.scan_ended(True)
    sound.scan_ended(False)

    assert started == [sound.DONE_TONES, sound.FAILED_TONES]
