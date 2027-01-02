# BotParty robot client

This program runs on your robot. It sends the camera picture to [botparty.live](https://botparty.live)
and lets visitors drive the robot and make it talk.

## You need

- A Raspberry Pi 3, 4, 5 or Zero 2 W with **Raspberry Pi OS (64-bit)**, version Bookworm or newer.
  A PC with Debian 12 or newer, or Ubuntu 24.04, works too.
- A USB webcam or a Pi camera.
- For driving: motors with an L298N driver, an Arduino or an Adafruit Motor HAT.
- A robot in your [dashboard](https://botparty.live/dashboard) and its connection code.

## Install

Run this on the robot:

```bash
curl -fsSL https://github.com/onlybrezel/botparty-client/releases/latest/download/install.sh | sudo sh
```

It installs everything and then asks for the connection code, the camera, the motors and the speaker. Press
Enter wherever the suggestion fits. At the end it says "Your robot is online."

[Build your first robot](docs/first-robot.md) shows the wiring and every step.

## Or use an iPhone

An iPhone can be the robot too, with a board on Bluetooth for the motors. See [Your iPhone as a robot](docs/iphone.md).

## Everyday use

The robot starts by itself when it is switched on.

| I want to | Run |
| --- | --- |
| change something | `sudo botparty-robot setup` |
| find out what is wrong | `sudo botparty-robot check` |
| update | the install command again |
| go back to the version before | the install command, but ending in `sudo sh -s -- --back` |

## More

- [All settings](docs/configuration.md)
- [Any other hardware with your own robot.py](docs/custom-robot.md)
- [If something does not work](docs/troubleshooting.md)
- [Working on the client](docs/development.md) and the [changelog](CHANGELOG.md)

Still stuck? Open an [issue](https://github.com/onlybrezel/botparty-client/issues) and attach the file
from `sudo botparty-robot report`. It does not contain your connection code.

[MIT License](LICENSE)
