# Your own robot.py

Servos, relays, LEDs, another motor driver: whatever you can switch from Python, viewers can switch from
the website.

1. Run `sudo botparty-robot setup` and choose "Something else, with my own robot.py". This creates
   `/etc/botparty/robot.py`.
2. Edit it: `sudo nano /etc/botparty/robot.py`
3. Run setup again to test it. After later changes, `sudo systemctl restart botparty-robot` is enough.
4. Create the buttons: open the robot on the website, then **Controls** and **Add button**. The command is the
   name of the function.

Every function is a command. A button with the command `horn` calls `horn(robot)`:

```python
from gpiozero import Motor  # sudo apt install python3-gpiozero

left_motor = Motor(17, 18)
right_motor = Motor(22, 23)


def forward(robot):
    left_motor.forward()
    right_motor.forward()


def left(robot):
    left_motor.backward()
    right_motor.forward()


def stop(robot):  # required
    left_motor.stop()
    right_motor.stop()


def horn(robot):
    robot.log.info("honk")


def close(robot):  # frees the pins when the motors are started again
    left_motor.close()
    right_motor.close()


def speed(robot, value):  # a slider or an XY pad sends a value
    robot.speed = value
```

- **`stop` is required.** It runs when a button is released, when the connection is lost and on an
  emergency stop. It must switch off everything that moves.
- Movement commands switch the motors on and return. The client calls `stop` one second after the last
  command arrived.
- Names such as `forward`, `left`, `turn_left` or `arm_up` count as movement. Give everything that moves a
  name like that, so that it also stops by itself. On the website the driver can hold such a button.
- An XY pad sends `{"x": 10, "y": -20}`.
- `setup(robot)` runs once at the start and `close(robot)` once at the end. Both are optional.
- A function that is not a command, only a helper for the others, needs a name that starts with `_`.
- Wait with `robot.sleep(0.5)` instead of `time.sleep`. It ends at once when the robot is stopped.
- `robot.py` can import other files that are next to it.
- Your own settings under `hardware:` in `config.yaml` are in `robot.options`.

## Finished examples

[examples/hardware](../examples/hardware) has files for more boards, among them servo drivers, MQTT and the
OWI robot arm. Save one as `/etc/botparty/robot.py`. The first lines of each file say what it needs.

If a file needs another Python library, install it for the client:

```bash
sudo /opt/botparty/current/bin/pip install --target /etc/botparty NAME
```

It then lies next to your `robot.py` and stays there after an update.
