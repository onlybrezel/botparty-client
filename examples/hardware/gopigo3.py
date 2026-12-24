"""Dexter Industries GoPiGo3.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: the library from https://github.com/DexterInd/GoPiGo3
"""

from easygopigo3 import EasyGoPiGo3


def _turn(robot, direction):
    speed = robot.gpg.get_speed()
    robot.gpg.set_motor_dps(robot.gpg.MOTOR_LEFT, direction * speed)
    robot.gpg.set_motor_dps(robot.gpg.MOTOR_RIGHT, -direction * speed)


def setup(robot):
    robot.gpg = EasyGoPiGo3()


def stop(robot):
    robot.gpg.stop()


def forward(robot):
    robot.gpg.forward()


def backward(robot):
    robot.gpg.backward()


def left(robot):
    _turn(robot, -1)


def right(robot):
    _turn(robot, 1)
