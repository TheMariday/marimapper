"""A short sound when a scan ends, so a long scan doesn't have to be watched.

It plays on the computer running marimapper, in the background so nothing
waits for it.
"""

import sys
import threading

# (frequency in Hz, duration in ms)
DONE_TONES = [(880, 150), (1320, 250)]  # rising: the scan found LEDs
FAILED_TONES = [(330, 600)]  # one low tone: it found nothing or was cut short


def play(tones) -> None:
    """The tones on Windows' speaker, anywhere else the terminal's bell."""
    try:
        import winsound

        for frequency, duration in tones:
            winsound.Beep(frequency, duration)
        return
    except (ImportError, RuntimeError):
        pass
    sys.stdout.write("\a")
    sys.stdout.flush()


def scan_ended(found_leds: bool) -> None:
    """Rising tones if the scan found LEDs, a low one if not."""
    tones = DONE_TONES if found_leds else FAILED_TONES
    threading.Thread(target=play, args=(tones,), daemon=True).start()
