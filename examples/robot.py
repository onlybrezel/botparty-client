"""Your own robot. Save this file as robot.py next to config.yaml and set:

hardware:
  type: custom
  speed: 50        # your own settings, read them with robot.options

Every function is a command. A button "horn" on the website calls horn(robot).
Sliders and XY pads also send a value: a number, or {"x": 10, "y": -20}.

While a button is held, the command repeats. When it is released, or when the
connection is lost, stop(robot) is called. This works for names such as forward, left,
turn_left or arm_up, so give everything that moves a name like that.
"""


def setup(robot):  # optional: runs once at the start
    robot.speed = robot.options.get("speed", 50)


def stop(robot):  # required: switch off everything that moves
    robot.log.info("stop")


def forward(robot):
    robot.log.info("forward with speed %s", robot.speed)


def backward(robot):
    robot.log.info("backward")


def left(robot):
    robot.log.info("left")


def right(robot):
    robot.log.info("right")


def speed(robot, value):
    robot.speed = value


def horn(robot):
    robot.log.info("horn on")
    robot.sleep(0.5)  # like time.sleep, but ends at once when the robot is stopped
    robot.log.info("horn off")


def close(robot):  # optional: runs once at the end, after stop
    pass
