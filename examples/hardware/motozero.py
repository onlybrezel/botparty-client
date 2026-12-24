"""MotoZero board with four motors.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: sudo apt install python3-rpi-lgpio
"""

import RPi.GPIO as GPIO

# A, B and enable pin of motors 1 to 4
MOTORS = [(24, 25, 12), (27, 17, 13), (6, 5, 18), (22, 23, 19)]
PINS = [pin for motor in MOTORS for pin in motor]


def _drive(*sides):
    """One letter for each motor: which of its pins, A or B, is switched on."""
    for (a, b, enable), side in zip(MOTORS, sides, strict=True):
        GPIO.output(a, side == "A")
        GPIO.output(b, side == "B")
        GPIO.output(enable, 1)


def setup(robot):
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(PINS, GPIO.OUT, initial=GPIO.LOW)


def stop(robot):
    GPIO.output(PINS, 0)


def forward(robot):
    _drive("B", "B", "A", "B")


def backward(robot):
    _drive("A", "A", "B", "A")


def left(robot):
    _drive("A", "B", "B", "B")


def right(robot):
    _drive("B", "A", "A", "A")


def close(robot):
    GPIO.cleanup()
