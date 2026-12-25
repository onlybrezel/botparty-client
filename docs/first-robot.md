# Build your first robot

## What you need

- A Raspberry Pi 3, 4, 5 or Zero 2 W.
- An SD card with 16 GB or more. Write it with
  [Raspberry Pi Imager](https://www.raspberrypi.com/software/): choose **Raspberry Pi OS (64-bit)** and
  enter your Wi-Fi and a user name in the settings of the Imager.
- A USB webcam or a Pi camera.
- A chassis with two or four motors, a motor driver and a battery for the motors.
- A power bank or power supply just for the Pi. If the Pi shares the motor battery, it often restarts
  when the motors start.

Without motors you can start with the camera only and skip the wiring.

## Wire the motors

Switch everything off first. Pick one of these three.

### L298N

Leave the two jumpers on ENA and ENB in place.

| L298N | connect to |
| --- | --- |
| IN1 | GPIO 17 (pin 11) |
| IN2 | GPIO 18 (pin 12) |
| IN3 | GPIO 22 (pin 15) |
| IN4 | GPIO 23 (pin 16) |
| GND | GND of the Pi (pin 14) **and** minus of the motor battery |
| 12V | plus of the motor battery |
| OUT1, OUT2 | left motor |
| OUT3, OUT4 | right motor |

Do not connect the 5V terminal of the L298N to the Pi. With four motors, connect both motors of a
side to the same two terminals.

Other GPIO pins work too; setup asks for them. If a side runs the wrong way, setup corrects that.

### Arduino

This is for an Arduino Uno or Nano with an L298N. Remove the two jumpers on ENA and ENB.

| L298N | connect to |
| --- | --- |
| ENA, IN1, IN2 | Arduino pins 5, 7, 8 |
| ENB, IN3, IN4 | Arduino pins 6, 9, 10 |
| GND | GND of the Arduino **and** minus of the motor battery |
| 12V, OUT1 to OUT4 | as in the table above |

1. Open [botparty.ino](../examples/arduino/botparty/botparty.ino) in the Arduino IDE and upload it.
2. Connect the Arduino to the Pi with a USB **data** cable. Some cables only charge.

The sketch receives one word per line, such as `forward` or `stop`, and stops the motors by itself when
nothing arrives for a second. Your own buttons arrive the same way, so you can add them at the marked
place. A sketch of your own should use `Serial.begin(115200)`.

### Adafruit Motor HAT

Push the HAT onto the Pi and connect the motor battery to its terminals. Connect the left motors to M1
and M2 and the right motors to M3 and M4. Setup switches on I2C for you.

Any other hardware works with a [robot.py of your own](custom-robot.md).

## Create the robot on the website

Sign in on [botparty.live](https://botparty.live), open the [dashboard](https://botparty.live/dashboard) and
create a robot. Copy its connection code. It connects your Pi with this robot, so keep it to yourself.

## Install

Connect to the Pi with `ssh` or open a terminal on it, and run:

```bash
curl -fsSL https://github.com/onlybrezel/botparty-client/releases/latest/download/install.sh | sudo sh
```

This takes a few minutes. Then the questions start:

| Question | What to do |
| --- | --- |
| Connection code | Paste it and press Enter. You do not see it while you paste. |
| Camera | Press Enter to take the camera it found. With several cameras you can choose **All of them** and name each one. |
| Motors | Pick how your motors are connected. With an L298N, press Enter if you used the pins above. |
| Speaker | Pick one if the robot should read the chat aloud. It says a test sentence and asks for the language of the chat. |
| Microphone | Pick one if viewers should hear what the robot hears. |

Setup skips the speaker or microphone if there is none.

Did you close the window too early? Run `sudo botparty-robot setup`. You can also run it at any later time
to change something; it keeps what you do not change.

## Test with the wheels up

Before the motors turn, setup asks you to lift the robot. Put it on a box so that the wheels turn
freely. The wheels then turn for a moment and setup asks what you saw. If a side turned the wrong way, or
left and right are mixed up, it corrects the pins of an L298N and tests again. For an Arduino or a Motor HAT
it tells you which wires to swap.

## Drive

Setup ends with "Your robot is online." Open the dashboard and drive a little yourself. Then press the
emergency stop once and check that the robot stops. After an emergency stop only you or a
moderator can allow driving again.

Nobody else sees the robot until you make it public in the dashboard. Before that you have to tick that you
tested the emergency stop.

A robot can fall down stairs or run over a cable. Leave it alone only where nothing can happen, and keep
the switch of the motor battery within reach.

## If something fails

```bash
sudo botparty-robot check
```

It lists what works and how to fix the rest. [Troubleshooting](troubleshooting.md) has more.
