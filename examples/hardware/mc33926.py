"""Pololu dual MC33926 motor driver.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: the library from https://github.com/pololu/dual-mc33926-motor-driver-rpi
"""

from dual_mc33926_rpi import motors

SPEED = 180  # up to 480


# The second motor is mounted the other way round. Swap the signs if yours is not.
def setup(robot):
    motors.enable()


def stop(robot):
    motors.setSpeeds(0, 0)


def forward(robot):
    motors.setSpeeds(SPEED, -SPEED)


def backward(robot):
    motors.setSpeeds(-SPEED, SPEED)


def left(robot):
    motors.setSpeeds(-SPEED, -SPEED)


def right(robot):
    motors.setSpeeds(SPEED, SPEED)


def close(robot):
    motors.disable()
