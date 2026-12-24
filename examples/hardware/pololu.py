"""Pololu DRV8835 motor driver.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: the library from https://github.com/pololu/drv8835-motor-driver-rpi
"""

from pololu_drv8835_rpi import motors

SPEED = 200  # up to 480


def stop(robot):
    motors.setSpeeds(0, 0)


def forward(robot):
    motors.setSpeeds(SPEED, SPEED)


def backward(robot):
    motors.setSpeeds(-SPEED, -SPEED)


def left(robot):
    motors.setSpeeds(-SPEED, SPEED)


def right(robot):
    motors.setSpeeds(SPEED, -SPEED)
