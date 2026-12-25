# Settings

`sudo botparty-robot setup` writes `/etc/botparty/config.yaml` for you. You only need this page for settings
that setup does not ask for.

```bash
sudo nano /etc/botparty/config.yaml
sudo systemctl restart botparty-robot
sudo botparty-robot check
```

Only the connection code is required. Leave out everything that should stay as it is. Indent with spaces, not tabs.
A wrong or unknown setting does not stop the robot; `check` tells you about it.

```yaml
server:
  claim_token: "..."    # the connection code from the website

camera:
  device: auto          # auto, pi (Pi camera), a path such as /dev/video2, or off
  width: 1280
  height: 720
  fps: 25
  bitrate: 1200         # kbit/s; lower it if the picture stutters
  rotate: 0             # 180 if the camera is mounted upside down

microphone: off         # off, default, or the name of the device

hardware:
  type: none            # none, l298n, serial, motor_hat or custom

tts:                    # reads the chat aloud
  enabled: false
  voice: en             # language, such as de, fr or es
  volume: 80            # 0 to 100
  speaker: default      # default or the name of the device
  allow_anonymous: true # also read messages of people without an account
  blocked_senders: []   # names that are never read
```

`arecord -l` lists microphones and `aplay -l` lists speakers. Use the name in square brackets.

## Motors

```yaml
hardware:
  type: l298n
  left: [17, 18]        # IN1, IN2 as GPIO numbers; swap them if the side runs backwards
  right: [22, 23]       # IN3, IN4
```

```yaml
hardware:
  type: serial          # Arduino or another USB board
  device: auto          # or a path such as /dev/ttyUSB0
  baud_rate: 115200     # the number from Serial.begin() in the sketch
```

```yaml
hardware:
  type: motor_hat
  address: 0x60
  left_motors: [1, 2]
  right_motors: [3, 4]
  speed: 70             # percent
  turn_speed: 70        # percent, the same as speed if you leave it out
```

A slider with the command `speed` and the range 1 to 100 changes the speed of the Motor HAT while driving.

```yaml
hardware:
  type: custom
  file: robot.py        # next to config.yaml
```

See [your own robot.py](custom-robot.md) for the last one.

## Several cameras

List them instead of the `camera` block. The first one is the main camera. Each entry can have the same
settings as `camera`, and what you leave out comes from the `camera` block.

```yaml
cameras:
  - id: front
    device: /dev/video0
  - id: rear
    label: Rear view
    device: /dev/video2
    width: 640
    height: 480
```

On the website, **Advanced** can choose the picture of each camera. Such a choice replaces `width`, `height`,
`fps` and `bitrate` from this file until you set it back to "As set on the robot". There you can also send
only one camera.

## Rarely needed

| Setting | Default | Meaning |
| --- | --- | --- |
| `server.url` | `https://botparty.live` | address of your own BotParty server |
| `server.allow_insecure` | `false` | allows `http://` for a test server at home |
| `camera.fourcc` | automatic | picture format of the webcam, such as `MJPG` |
| `camera.encoder` | `auto` | video encoder of FFmpeg, for example `h264_v4l2m2m` to save CPU on a Pi 4 |
| `safety.max_run_time_ms` | `1000` | stops the motors after this time without a new command |

## Buttons for the speaker

Add these on the website like any other button. "Only me" keeps a button for yourself.

| Command | What it does |
| --- | --- |
| `tts:mute` | stops reading the chat aloud |
| `tts:unmute` | reads it aloud again |
| `tts:volume` | a slider from 0 to 100 sets the volume |
| `say:Hello` | says "Hello", or whatever follows the colon |

## What is sent where

With the efficiency mode, the camera and the microphone rest while nobody is watching. It is on by default and can
be turned off on the website under **Advanced**. The picture, and the sound if a microphone is on, go to the BotParty server and from there to the viewers.
The client also sends its version, the state of the camera and values such as the processor load. Speech is
made on the robot itself. The log is only sent for a limited time after you ask for it in the dashboard.
