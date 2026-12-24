"""PiBorg ThunderBorg.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: ThunderBorg3.py from https://www.piborg.org, I2C switched on in raspi-config
"""

import ThunderBorg3

SPEED = 1.0  # up to 1.0


def _drive(robot, one, two):
    robot.board.SetMotor1(one)
    robot.board.SetMotor2(two)


def setup(robot):
    robot.board = ThunderBorg3.ThunderBorg()
    robot.board.Init()
    if not robot.board.foundChip:
        raise RuntimeError("no ThunderBorg found")


def stop(robot):
    robot.board.MotorsOff()


def forward(robot):
    _drive(robot, -SPEED, SPEED)


def backward(robot):
    _drive(robot, SPEED, -SPEED)


def left(robot):
    _drive(robot, SPEED, SPEED)


def right(robot):
    _drive(robot, -SPEED, -SPEED)
