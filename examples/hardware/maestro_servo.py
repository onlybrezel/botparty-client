"""Two continuous rotation servos on a Pololu Maestro.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: maestro.py from https://github.com/FRC4564/Maestro. The PyPI package "Maestro" is
something else.
"""

import maestro

LEFT, RIGHT = 0, 1  # channels
CENTER, FORWARD, BACKWARD = 6000, 8000, 4000  # quarter microseconds


def _drive(robot, left, right):
    robot.servo.setTarget(LEFT, left)
    robot.servo.setTarget(RIGHT, right)


def setup(robot):
    robot.servo = maestro.Controller()
    robot.servo.setAccel(LEFT, 4)
    robot.servo.setAccel(RIGHT, 4)


def stop(robot):
    _drive(robot, CENTER, CENTER)


def forward(robot):
    _drive(robot, FORWARD, FORWARD)


def backward(robot):
    _drive(robot, BACKWARD, BACKWARD)


def left(robot):
    _drive(robot, BACKWARD, FORWARD)


def right(robot):
    _drive(robot, FORWARD, BACKWARD)


def close(robot):
    robot.servo.close()
