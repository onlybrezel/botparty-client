"""RC car with servo steering and a motor controller on an Adafruit PCA9685 board.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: I2C switched on in raspi-config. The library is already installed.
"""

import time

from smbus2 import SMBus

ADDRESS = 0x40
DRIVE, STEER, AUX = 0, 1, 2  # channels
NEUTRAL, FAST_FORWARD, FAST_BACKWARD = 335, 445, 270  # pulse length, 4096 is a full cycle
LEFT, STRAIGHT, RIGHT = 300, 400, 500


def _set(robot, channel, pulse):
    data = [0, 0, pulse & 0xFF, pulse >> 8]
    robot.bus.write_i2c_block_data(ADDRESS, 0x06 + 4 * channel, data)


def _drive(robot, steer, pulse):
    _set(robot, STEER, steer)
    _set(robot, DRIVE, pulse)


def setup(robot):
    robot.bus = SMBus(1)
    robot.bus.write_byte_data(ADDRESS, 0x00, 0x10)  # sleep
    robot.bus.write_byte_data(ADDRESS, 0xFE, 101)  # 60 Hz
    robot.bus.write_byte_data(ADDRESS, 0x00, 0x20)  # awake
    time.sleep(0.005)


def stop(robot):
    _drive(robot, STRAIGHT, NEUTRAL)


def forward(robot):
    _drive(robot, STRAIGHT, FAST_FORWARD)


def backward(robot):
    _drive(robot, STRAIGHT, FAST_BACKWARD)


def left(robot):
    _drive(robot, LEFT, FAST_FORWARD)


def right(robot):
    _drive(robot, RIGHT, FAST_FORWARD)


def backward_left(robot):
    _drive(robot, LEFT, FAST_BACKWARD)


def backward_right(robot):
    _drive(robot, RIGHT, FAST_BACKWARD)


def servo_low(robot):
    _set(robot, AUX, 300)


def servo_high(robot):
    _set(robot, AUX, 400)


def close(robot):
    robot.bus.close()
