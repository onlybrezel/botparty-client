"""Sends the commands to an MQTT broker.

Not tested recently. Save this file as robot.py next to config.yaml and set
hardware type: custom. Your own settings, all optional:

hardware:
  type: custom
  host: localhost
  topic: botparty/robot/command
  username: robot
  password: secret

Needs: sudo /opt/botparty/current/bin/pip install paho-mqtt (again after each update)
"""

import paho.mqtt.client as mqtt


def _send(robot, text):
    message = robot.mqtt.publish(robot.topic, text, qos=1)
    message.wait_for_publish(timeout=1)
    if not message.is_published():
        raise RuntimeError("the MQTT broker did not answer")


def setup(robot):
    host = robot.options.get("host", "localhost")
    robot.topic = robot.options.get("topic", "botparty/robot/command")
    robot.mqtt = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "botparty-robot")
    robot.mqtt.will_set(robot.topic, "stop", qos=1)  # sent by the broker if we disappear
    if "username" in robot.options:
        robot.mqtt.username_pw_set(robot.options["username"], robot.options.get("password"))
    local = host in ("localhost", "127.0.0.1")
    if not local:
        robot.mqtt.tls_set()
    robot.mqtt.connect(host, 1883 if local else 8883)
    robot.mqtt.loop_start()


def stop(robot):
    _send(robot, "stop")


def forward(robot):
    _send(robot, "forward")


def backward(robot):
    _send(robot, "backward")


def left(robot):
    _send(robot, "left")


def right(robot):
    _send(robot, "right")


def speed(robot, value):  # one function like this for each slider or extra button
    _send(robot, f"speed:{value}")


def close(robot):
    robot.mqtt.loop_stop()
    robot.mqtt.disconnect()
