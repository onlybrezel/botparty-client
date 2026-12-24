"""Makeblock MegaPi with tracks, arm and gripper.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: sudo /opt/botparty/current/bin/pip install megapi (again after each update)
"""

from megapi import MegaPi

ARM, LEFT, RIGHT, GRIPPER = 1, 2, 3, 4  # motor ports
DRIVE_SPEED, ARM_SPEED = 150, 50


def _drive(robot, left, right):
    robot.bot.motorRun(LEFT, left)
    robot.bot.motorRun(RIGHT, right)


def _step(robot, port, speed):
    robot.bot.motorRun(port, speed)
    robot.sleep(0.2)
    robot.bot.motorRun(port, 0)


def setup(robot):
    robot.bot = MegaPi()
    robot.bot.start()


def stop(robot):
    for port in (ARM, LEFT, RIGHT, GRIPPER):
        robot.bot.motorRun(port, 0)


def forward(robot):
    _drive(robot, -DRIVE_SPEED, DRIVE_SPEED)


def backward(robot):
    _drive(robot, DRIVE_SPEED, -DRIVE_SPEED)


def left(robot):
    _drive(robot, DRIVE_SPEED, DRIVE_SPEED)


def right(robot):
    _drive(robot, -DRIVE_SPEED, -DRIVE_SPEED)


def arm_up(robot):
    _step(robot, ARM, ARM_SPEED)


def arm_down(robot):
    _step(robot, ARM, -ARM_SPEED)


def gripper_open(robot):
    _step(robot, GRIPPER, ARM_SPEED)


def gripper_close(robot):
    _step(robot, GRIPPER, -ARM_SPEED)


def close(robot):
    robot.bot.close()
