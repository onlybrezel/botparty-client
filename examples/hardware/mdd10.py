"""Cytron MDD10 motor driver.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom.

Needs: sudo apt install python3-rpi-lgpio
"""

import RPi.GPIO as GPIO

PWM_LEFT, PWM_RIGHT, DIR_LEFT, DIR_RIGHT = 12, 13, 26, 24  # AN1, AN2, DIG1, DIG2


def _drive(robot, left, right):
    GPIO.output(DIR_LEFT, left)
    GPIO.output(DIR_RIGHT, right)
    for pwm in robot.pwm:
        pwm.ChangeDutyCycle(robot.speed)


def setup(robot):
    robot.speed = 60
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    GPIO.setup([PWM_LEFT, PWM_RIGHT, DIR_LEFT, DIR_RIGHT], GPIO.OUT, initial=GPIO.LOW)
    robot.pwm = [GPIO.PWM(PWM_LEFT, 100), GPIO.PWM(PWM_RIGHT, 100)]
    for pwm in robot.pwm:
        pwm.start(0)


def stop(robot):
    for pwm in robot.pwm:
        pwm.ChangeDutyCycle(0)


def forward(robot):
    _drive(robot, 0, 0)


def backward(robot):
    _drive(robot, 1, 1)


def left(robot):
    _drive(robot, 0, 1)


def right(robot):
    _drive(robot, 1, 0)


def speed(robot, value):  # slider from 0 to 100
    robot.speed = max(0, min(100, value))


def close(robot):
    for pwm in robot.pwm:
        pwm.stop()
    GPIO.cleanup()
