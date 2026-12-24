"""Faces on a MAX7219 LED matrix.
No motors: copy it into your own robot.py if you need both.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: SPI switched on in raspi-config and: sudo apt install python3-spidev
"""

import spidev

FACES = {
    "off": [0x00] * 8,
    "full": [0xFF] * 8,
    "smiley": [0x00, 0x00, 0x24, 0x00, 0x42, 0x3C, 0x00, 0x00],
    "sad": [0x00, 0x00, 0x24, 0x00, 0x00, 0x3C, 0x42, 0x00],
    "tongue": [0x00, 0x00, 0x24, 0x00, 0x42, 0x3C, 0x0C, 0x00],
    "surprised": [0x00, 0x00, 0x24, 0x00, 0x18, 0x24, 0x24, 0x18],
}


def _show(robot, face):
    for row, bits in enumerate(FACES[face], start=1):
        robot.spi.xfer([row, bits])


def setup(robot):
    robot.spi = spidev.SpiDev()
    robot.spi.open(0, 0)
    robot.spi.max_speed_hz = 1_000_000
    # no decoding, medium brightness, 8 rows, on, no test picture
    for register, value in ((0x09, 0), (0x0A, 3), (0x0B, 7), (0x0C, 1), (0x0F, 0)):
        robot.spi.xfer([register, value])


def stop(robot):
    _show(robot, "off")


def led_off(robot):
    _show(robot, "off")


def led_full(robot):
    _show(robot, "full")


def led_smiley(robot):
    _show(robot, "smiley")


def led_sad(robot):
    _show(robot, "sad")


def led_tongue(robot):
    _show(robot, "tongue")


def led_surprised(robot):
    _show(robot, "surprised")


def led_brightness(robot, value):  # slider from 0 to 15
    robot.spi.xfer([0x0A, max(0, min(15, int(value)))])


def close(robot):
    robot.spi.close()
