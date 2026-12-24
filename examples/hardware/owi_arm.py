"""OWI robotic arm on USB.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: sudo /opt/botparty/current/bin/pip install pyusb (again after each update)
"""

import usb.core


def _send(robot, motors, base=0):
    robot.arm.ctrl_transfer(0x40, 6, 0x100, 0, [motors, base, robot.light], 3)


def _step(robot, motors, base=0):
    _send(robot, motors, base)
    robot.sleep(0.15)
    _send(robot, 0)


def setup(robot):
    robot.light = 0
    robot.arm = usb.core.find(idVendor=0x1267, idProduct=0x0000)
    if robot.arm is None:
        raise RuntimeError("no OWI arm found on USB")


def stop(robot):
    _send(robot, 0)


def left(robot):
    _step(robot, 0, base=2)


def right(robot):
    _step(robot, 0, base=1)


def forward(robot):
    _step(robot, 64)


def backward(robot):
    _step(robot, 128)


def lift_up(robot):
    _step(robot, 16)


def lift_down(robot):
    _step(robot, 32)


def head_up(robot):
    _step(robot, 4)


def head_down(robot):
    _step(robot, 8)


def gripper_open(robot):
    _step(robot, 2)


def gripper_close(robot):
    _step(robot, 1)


def light_on(robot):
    robot.light = 1
    _send(robot, 0)


def light_off(robot):
    robot.light = 0
    _send(robot, 0)
