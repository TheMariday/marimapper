"""The FCMega: a serial board driving 24 outputs of 400 LEDs."""

import logging
import struct
import threading
import time

import serial
import serial.tools.list_ports

logger = logging.getLogger(__name__)

# how long a write or the one-byte answer may take before the board is gone
SERIAL_TIMEOUT_SECONDS = 1.0


class FCMega:
    DATA_MODE = 1
    UPDATE_MODE = 2

    def __init__(self, port=None):

        self.serial = None

        if port is None:
            port = self._get_port()
            if port is None:
                raise RuntimeError("Cannot find FCMega")

        self.serial = serial.Serial(
            port, timeout=SERIAL_TIMEOUT_SECONDS, write_timeout=SERIAL_TIMEOUT_SECONDS
        )
        if not self.serial.is_open:
            raise RuntimeError("Cannot open port")

    def close(self):
        """Let go of the serial port, so something else can have it."""
        if self.serial is not None and self.serial.is_open:
            self.serial.close()

    def _get_port(self):
        for device in serial.tools.list_ports.comports():
            if device.serial_number and device.serial_number.startswith("FCM"):
                # the path, not the name: on Linux the name is ttyACM0, which
                # serial cannot open; on Windows both are COM3
                logger.info(f"found port {device.device}")
                return device.device

        return None

    def set_pixels(self, pixels, offset=0):
        update_buffer = struct.pack("<BHH", self.DATA_MODE, offset, len(pixels))
        for led in pixels:
            update_buffer += struct.pack("BBB", led[0], led[1], led[2])
        self.serial.write(update_buffer)
        return self._answer() == 1

    def update(self):

        self.serial.write(struct.pack("<B", self.UPDATE_MODE))
        return self._answer() == 1

    def _answer(self) -> int:
        """The board's one-byte reply; nothing within the timeout is a board gone."""
        reply = self.serial.read(1)
        if len(reply) != 1:
            raise ConnectionError("The FCMega stopped answering")
        return struct.unpack("<B", reply)[0]


# Long enough for a write and a read of the reply to finish; the loop sleeps
# 0.02 between passes.
STOP_SECONDS = 2.0
# 24 outputs of 400 LEDs
LED_COUNT = 24 * 400


class Backend:
    # saved in projects: never rename it
    name = "FCMega"

    def __init__(self):
        self.fc_mega = FCMega()
        self.leds = [(0, 0, 0) for _ in range(LED_COUNT)]
        self.lit = None  # the one LED lit; the thread sends the rest dark
        self.running = True
        # why the update thread stopped, said by the next light(): a pulled
        # cable otherwise left every LED unlit and every scan finding nothing
        self.failure = None
        self.update_thread = threading.Thread(target=self._run, daemon=True)
        self.update_thread.start()

    def light(self, led_id: int | None) -> None:
        if self.failure is not None:
            raise ConnectionError(f"The FCMega has stopped: {self.failure}")
        if led_id is not None and not 0 <= led_id < LED_COUNT:
            raise IndexError(f"the FCMega has no LED {led_id}")
        if self.lit is not None:
            self.leds[self.lit] = (0, 0, 0)
        if led_id is not None:
            self.leds[led_id] = (100, 100, 100)
        self.lit = led_id

    def close(self):
        self.running = False
        self.update_thread.join(timeout=STOP_SECONDS)
        self.fc_mega.close()

    def _run(self):
        try:
            while self.running:
                self.fc_mega.set_pixels(self.leds)
                self.fc_mega.update()
                time.sleep(0.02)
        except Exception as failure:  # unplugged, or a port that went away
            self.failure = str(failure) or type(failure).__name__
            self.running = False
