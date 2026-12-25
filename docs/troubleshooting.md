# If something does not work

Start with this. It lists every problem it finds and how to fix it:

```bash
sudo botparty-robot check
```

## Installing

| Message | What to do |
| --- | --- |
| "needs a 64-bit system" | Write the SD card again and choose Raspberry Pi OS (64-bit) in Raspberry Pi Imager. |
| "This system is too old" | Write the SD card again with the current Raspberry Pi OS. |
| "Download failed" | Check the internet connection with `ping botparty.live` and run the command again. |
| "does not start on this robot" | The version before keeps running. Please send us a report, see below. |

If the setup questions did not appear, run `sudo botparty-robot setup`.

## The robot is not online

- **BotParty rejected the connection code:** create a new one under **Advanced** on the robot's page and run
  `sudo botparty-robot setup`. A new SD card or another Pi also needs a new code.
- **A moderator took this robot offline:** a new code does not help. Write to the operators of the website.
- **The clock is wrong:** a Pi has no battery for its clock and needs the internet to set it. Run
  `sudo timedatectl set-ntp true` and wait a minute.
- **It goes offline again and again:** usually the Wi-Fi is weak, or the power supply is. A lightning bolt
  on the screen of the Pi means that it does not get enough power.

## No picture

- **The picture is upside down:** set `rotate: 180` for this camera in the [settings](configuration.md).
- **Two cameras changed places:** choose them again in setup. Two equal webcams are told apart by their USB
  socket, so leave each one in its own.
- **Webcam:** try another USB port. Only one program can use the camera at a time.
- **Pi camera:** `rpicam-hello --list-cameras` must show it. If not, switch the Pi off and push the ribbon
  cable in firmly on both ends.
- **The picture stutters:** open the robot on the website, then **Advanced**. It shows how many pictures per
  second arrive and lets you choose a smaller picture. The usual reasons:
  - Two USB cameras share one connection. On a Raspberry Pi 4 this is true for all four sockets.
  - The room is dark. Many webcams then expose longer and deliver only 15 to 20 pictures per second.
  - The upload is too slow for the bitrate.

## The motors do not move

- Is the motor battery on? Is GND of the motor driver connected to GND of the Pi?
- Has somebody pressed the emergency stop? Only you or a moderator can allow driving
  again, on the robot's page.
- **A wheel turns the wrong way:** run setup again. The motor test corrects the pins of an L298N. For
  other drivers it tells you which wires to swap.
- **The Pi restarts when the motors start:** give the Pi its own power supply.
- **Arduino:** close the Serial Monitor of the Arduino IDE. The sketch must use `Serial.begin(115200)`, or set
  the same `baud_rate` in the [settings](configuration.md#motors).
- **Motor HAT:** I2C must be on. Run `sudo raspi-config`, then Interface Options > I2C.

## The robot does not talk

Run `sudo botparty-robot setup` and choose the speaker. The robot then says a test sentence. Links are never
read, and only five messages a minute from the same person.

## Follow the log

```bash
journalctl -u botparty-robot -f
```

## Ask for help

```bash
sudo botparty-robot report
```

This saves `botparty-report.zip` with the settings, the check and the last log lines, but without your
connection code. To copy the file from a Pi without a screen, run this on your own computer:

```bash
scp USER@raspberrypi.local:botparty-report.zip .
```

Attach it to an [issue](https://github.com/onlybrezel/botparty-client/issues) and describe what you
expected and what happened.

## Remove the client

```bash
sudo systemctl disable --now botparty-robot
sudo rm -rf /opt/botparty /etc/botparty /var/lib/botparty
sudo rm -f /etc/systemd/system/botparty-robot.service /usr/local/bin/botparty-robot
sudo userdel botparty
```
