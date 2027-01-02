# Working on the client

## Run it from the source code

```bash
sudo apt install python3-venv ffmpeg alsa-utils espeak-ng
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/botparty-robot --config my-robot.yaml setup
.venv/bin/botparty-robot --config my-robot.yaml
```

A server on your own computer needs `url: http://localhost:3001` and `allow_insecure: true` under `server:`.
`BOTPARTY_LOG_LEVEL=DEBUG` shows more. `BOTPARTY_CONFIG`, `BOTPARTY_CLAIM_TOKEN` and `BOTPARTY_STATE_DIR` replace
the settings file, the token and the state folder.

`scripts/check.sh` runs all checks: formatting, lint, types, links in the docs and tests.
Every pull request runs them on GitHub with Python 3.11 and 3.13.

## Where things are

| File | Job |
| --- | --- |
| `config.py`, `config_file.py` | read and write the settings |
| `client.py` | signs in, keeps the connection and starts everything else |
| `control.py` | commands, the time limit for movements and the emergency stop |
| `gateway.py`, `ws_protocol.py` | messages from and to the website |
| `hardware/` | motor drivers |
| `camera.py`, `audio.py`, `client_media.py` | camera and microphone, sent to the video server |
| `speech.py` | reads the chat aloud |
| `wizard.py`, `check.py`, `report.py` | the commands `setup`, `check` and `report` |
| `devices.py` | finds cameras, ports and sound devices, controls the service |
| `scripts/install.sh` | install, update and go back |

A movement has to end by itself. The client stops the motors when no new command arrives for one second,
when the connection is lost and on an emergency stop. Only an emergency stop stays until the owner allows
driving again.

## On the robot

| Path | Content |
| --- | --- |
| `/etc/botparty` | `config.yaml` and `robot.py`; root writes, the service reads |
| `/var/lib/botparty` | key of this device |
| `/opt/botparty/VERSION` | one folder for each version; `current` and `previous` are links |

The service runs as the user `botparty`. An update that does not keep running for 15 seconds is undone by
the install script.

## Release

1. Set the version in `botparty_robot/__init__.py` and write its changes into `CHANGELOG.md`. To update the
   dependencies, run `uv pip compile pyproject.toml --universal --generate-hashes -o requirements.txt`.
2. Run `scripts/check.sh`.
3. Run `scripts/release.sh`. It puts the wheel, `requirements.txt` and `install.sh` into `dist/`.
4. Test on a Pi: copy `dist/` there, run `python3 -m http.server -d dist` and in a second terminal
   `curl -fsSL localhost:8000/install.sh | sudo BOTPARTY_URL=http://localhost:8000 sh`. Drive, then go back
   once with `--back`.
5. Commit, then publish:

   ```bash
   git tag v0.4.0
   git push origin main v0.4.0
   gh release create v0.4.0 dist/* --generate-notes
   ```

The install command always fetches the newest release, so do not mark it as a prerelease.

## Android app

The app in `android/` talks to the server like the Python client; the two have to change together. It needs JDK 21 and
an Android SDK:

```bash
cd android
./gradlew :app:testDebugUnitTest :app:lintDebug :app:assembleDebug
```

| Package | Job |
| --- | --- |
| `net` | sign-in, control connection and reports, as in `client.py` and `gateway.py` |
| `control` | commands, the time limit for movements and the emergency stop, as in `control.py` |
| `board` | boards on USB and Bluetooth; every command is one line of text |
| `media` | camera, video server, efficiency mode and heat |
| `ui` | the screens. All visible texts are in `Texts.kt` |

Debug builds also accept servers without encryption and a board on the network. This sends every line to a program on
your computer that listens on port 18650:

```bash
adb reverse tcp:18650 tcp:18650
adb shell am start -n live.botparty.robot/.MainActivity --es board 127.0.0.1:18650
```

The debug app from GitHub is only for testing. Every run signs it with another key, so Android does not install it over
an older one.

For a release, set `versionCode` and `versionName` in `android/app/build.gradle.kts` and run the workflow **Android** by
hand. It needs these secrets and leaves the signed app out without them: `ANDROID_KEYSTORE_BASE64` (the keystore file
as base64), `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD`. Keep the keystore safe: without
it nobody can update an installed app any more.

## iPhone app

The app is in `ios/` and behaves like the client for the Raspberry Pi. You need a Mac with Xcode 26.

| Folder | Job |
| --- | --- |
| `RobotKit/` | connection, commands, safety and all texts, without anything from iOS |
| `App/Sources/` | camera, video, Bluetooth, keychain |
| `App/Screens/` | what people see |
| `App/Simulation/` | a test picture and boards in software, only in the app for the simulator |
| `Tests/` | tests for the simulator and a small BotParty server for them |

`project.yml` describes the Xcode project. `sh scripts/get-xcodegen.sh` makes it. Then open
`BotPartyRobot.xcodeproj` and run `RobotSimulation` in the simulator or `BotPartyRobot` on an iPhone.

`swift test --package-path RobotKit` also works on Linux, in the container `swift:6.3`. Every pull request that
changes `ios/` runs all tests on GitHub, keeps screenshots, and builds `BotParty-Robot.ipa` without a signature.

`LineWriter` in `Board.swift` decides what goes to the board next. A stop overtakes everything that waits.
