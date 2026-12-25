"""The questions of "botparty-robot setup"."""

from __future__ import annotations

import getpass
import os
import re
import shutil
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

from .config import (
    CameraConfig,
    ConfigError,
    HardwareConfig,
    RobotConfig,
    load_config,
    parse_config,
    voice_name,
)
from .config_file import has_camera_list, share_with_service, write_config
from .devices import Computer, Device

TOKEN = re.compile(r"[A-Za-z0-9_-]{20,}")
TEST_SENTENCE = "Hello, I am your robot."
L298N_PINS = {"left": [17, 18], "right": [22, 23]}
MOTOR_HAT_ADDRESS = 0x60


class Terminal(Protocol):
    def say(self, text: str = "") -> None: ...

    def ask(self, question: str) -> str: ...

    def secret(self, question: str) -> str: ...


class RealTerminal:
    def say(self, text: str = "") -> None:
        print(text, flush=True)

    def ask(self, question: str) -> str:
        return input(question)

    def secret(self, question: str) -> str:
        return getpass.getpass(question)


class Wizard:
    def __init__(self, path: Path, terminal: Terminal, computer: Computer) -> None:
        self.path = path
        self.terminal = terminal
        self.computer = computer
        self.config = RobotConfig()

    # Asking

    def yes(self, question: str, default: bool = True) -> bool:
        while True:
            answer = self.terminal.ask(f"{question} [{'Y/n' if default else 'y/N'}]: ")
            answer = answer.strip().lower()
            if not answer:
                return default
            if answer in {"y", "yes", "n", "no"}:
                return answer.startswith("y")
            self.terminal.say("Please answer y or n.")

    def choose(self, title: str, options: Sequence[str], default: int = 0) -> int:
        self.terminal.say(title)
        for number, option in enumerate(options, 1):
            self.terminal.say(f"  {number}) {option}")
        while True:
            answer = self.terminal.ask(f"Your choice [{default + 1}]: ").strip()
            if not answer:
                return default
            if answer.isdecimal() and 1 <= int(answer) <= len(options):
                return int(answer) - 1
            self.terminal.say(f"Please enter a number from 1 to {len(options)}.")

    def value(self, question: str, default: str, parse: Callable[[str], Any]) -> Any:
        while True:
            answer = self.terminal.ask(f"{question} [{default}]: ").strip() or default
            try:
                return parse(answer)
            except ValueError as exc:
                self.terminal.say(str(exc))

    # Steps

    def run(self) -> bool:
        """Returns whether the robot is ready to use."""

        self.terminal.say("This connects your robot to BotParty. Press Enter to accept [defaults].")
        if not self.read_old_file():
            return False
        self.config.path = self.path
        service = self.computer.has_service()
        was_running = service and self.computer.service_running()
        if was_running:
            self.terminal.say("The robot is stopped during setup.")
            self.computer.stop_service()  # frees the camera and the motors
        saved = False
        try:
            for step in (self.token, self.camera, self.motors, self.speaker, self.microphone):
                self.terminal.say()
                step()
            write_config(self.config, self.path)
            saved = True
        finally:
            if was_running and not saved:
                self.computer.start_service()
        self.terminal.say()
        self.terminal.say(f"Saved to {self.path}.")
        if service:
            return self.start()
        self.terminal.say(f"Start the robot with: botparty-robot --config {self.path}")
        return True

    def read_old_file(self) -> bool:
        if not self.path.exists():
            return True
        try:
            self.config = load_config(self.path)
            problems = self.config.problems
        except ConfigError as exc:
            self.terminal.say(str(exc))
            if not self.yes("Start again with a new file?", default=False):
                return False
            problems = [str(exc)]
        if problems:
            backup = self.path.with_name(self.path.name + ".old")
            shutil.copy2(self.path, backup)
            self.terminal.say(f"Your old settings stay in {backup}. What changes:")
            for problem in problems:
                self.terminal.say(f"  - {problem}")
        return True

    def token(self) -> None:
        old = self.config.server.claim_token
        if old:
            question = f"Connection code [keep the one ending in {old[-4:]}]: "
        else:
            self.terminal.say(
                "Copy the connection code from your robot's page on the website. If you no longer\n"
                "have it, create a new one there under Advanced."
            )
            question = "Paste it here (it stays hidden) and press Enter: "
        while True:
            answer = self.terminal.secret(question).strip().strip("\"'")
            if not answer and old:
                return
            if TOKEN.fullmatch(answer):
                break
            self.terminal.say("That is not a connection code. Copy the whole code and try again.")
        self.config.server.claim_token = answer
        self.terminal.say(f"Thanks. The code ends in {answer[-4:]}.")

    def camera(self) -> None:
        if has_camera_list(self.config):
            names = ", ".join(camera.label for camera in self.config.cameras)
            if self.yes(f"Keep your cameras ({names})?"):
                return
            self.config.cameras = []
            self.config.camera = CameraConfig()
        camera = self.config.camera
        current = camera.device
        while True:
            found = self.computer.cameras()
            if found:
                break
            self.terminal.say("No camera found.")
            if not self.yes("Plug it in now and search again?", default=current != "off"):
                camera.device = "off"
                self.terminal.say("Going on without video. Run setup again once you have a camera.")
                return
        values = [device.value for device in found]
        same = [os.path.realpath(value) == os.path.realpath(current) for value in values]
        default = same.index(True) if True in same else 0
        if current == "off":
            default = len(found)
        options = [*(device.label for device in found), "No camera"]
        if len(found) > 1:
            options.append("All of them")
        choice = self.choose("Camera:", options, default)
        if choice == len(found):
            camera.device = "off"
            return
        if choice > len(found):
            self.all_cameras(found[:8])
            return
        # A single camera is found again by itself, whatever port it is plugged into.
        camera.device = "auto" if len(found) == 1 else values[choice]
        self.test_picture(values[choice])

    def all_cameras(self, found: Sequence[Device]) -> None:
        main = found[self.choose("Main camera:", [device.label for device in found])]
        cameras: list[CameraConfig] = []

        def name(answer: str) -> CameraConfig:
            camera_id = re.sub(r"[^a-z0-9]+", "-", answer.lower()).strip("-")[:32]
            if not re.match("[a-z]", camera_id):
                raise ValueError("Start with a letter, for example Front.")
            if camera_id in {camera.id for camera in cameras}:
                raise ValueError("Another camera has this name.")
            return CameraConfig(id=camera_id, label=answer[:64])

        for device in (main, *(device for device in found if device is not main)):
            usual = ["Front", "Rear"][len(cameras)] if len(cameras) < 2 else ""
            question = f"Name for {device.label}"
            camera = self.value(question, usual or f"Camera {len(cameras) + 1}", name)
            camera.device = device.value
            if cameras:
                camera.width, camera.height = 640, 360
            cameras.append(camera)
            self.test_picture(device.value)
        self.config.cameras, self.config.camera = cameras, cameras[0]
        self.terminal.say(
            "The main camera sends a large picture and the others a small one, because cameras\n"
            "often share one USB connection. You can change this on the website under Advanced."
        )

    def test_picture(self, device: str) -> None:
        self.terminal.say("Taking a test picture ...")
        if self.computer.camera_works(device):
            self.terminal.say("The camera works.")
            return
        users = "" if device == "pi" else self.computer.device_users(device)
        if users:
            self.terminal.say(
                f"The camera is in use by another program ({users}). Stop that program."
            )
        else:
            self.terminal.say("No picture from this camera. Unplug it and plug it in again.")
        self.terminal.say("You can go on; the robot keeps trying to reach the camera.")

    def motors(self) -> None:
        kinds = ["none", "l298n", "serial", "motor_hat", "custom"]
        names = [
            "None, video only",
            "L298N motor driver on the GPIO pins",
            "Arduino or another USB board",
            "Adafruit Motor HAT",
            "Something else, with my own robot.py",
        ]
        current = self.config.hardware.type
        if current == "none" and not self.path.exists():
            if self.computer.serial_ports():
                current = "serial"
            elif self.computer.i2c_answers(MOTOR_HAT_ADDRESS):
                current = "motor_hat"
        kind = kinds[self.choose("Motors:", names, kinds.index(current))]
        if kind != self.config.hardware.type:
            pins = L298N_PINS if kind == "l298n" else {}
            usual = parse_config({"hardware": {"type": kind, **pins}})
            self.config.hardware = HardwareConfig(kind, dict(usual.hardware.options))
        options = self.config.hardware.options
        if kind == "none":
            return
        if kind == "l298n":
            self.pins(options)
        elif kind == "serial":
            self.serial_port(options)
        elif kind == "motor_hat":
            self.motor_hat()
        elif kind == "custom" and not self.robot_file(options):
            return
        self.motor_test()

    def pins(self, options: dict[str, Any]) -> None:
        def parse(answer: str) -> list[int]:
            numbers = [int(part) for part in re.findall(r"\d+", answer)]
            if len(numbers) != 4 or len(set(numbers)) != 4 or max(numbers) > 27:
                raise ValueError("Enter four different GPIO numbers, such as 17, 18, 22, 23.")
            return numbers

        usual = ", ".join(str(pin) for pin in (*options["left"], *options["right"]))
        pins = self.value("GPIO numbers of IN1, IN2, IN3, IN4", usual, parse)
        options["left"], options["right"] = pins[:2], pins[2:]

    def serial_port(self, options: dict[str, Any]) -> None:
        while not (ports := self.computer.serial_ports()):
            self.terminal.say("No USB board found.")
            if not self.yes("Plug it in now and search again?"):
                options["device"] = "auto"
                break
        if len(ports) == 1:
            options["device"] = "auto"
            self.terminal.say(f"Found the board on {ports[0]}.")
        elif ports:
            current = options["device"]
            default = ports.index(current) if current in ports else 0
            options["device"] = ports[self.choose("Which port?", ports, default)]

    def motor_hat(self) -> None:
        if self.computer.i2c_enabled():
            return
        if self.computer.enable_i2c():
            self.terminal.say("Switched on I2C for the HAT.")
        else:
            self.terminal.say(
                "I2C is off. Run: sudo raspi-config > Interface Options > I2C, then reboot."
            )

    def robot_file(self, options: dict[str, Any]) -> bool:
        path = self.path.parent / options["file"]
        if path.exists():
            self.terminal.say(f"Using {path}.")
            return True
        path.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
        path.write_bytes(robot_example().read_bytes())
        share_with_service(path)
        self.terminal.say(f"Created {path} as a starting point. Put your motor code there,")
        self.terminal.say("then run setup again to test it.")
        return False

    def motor_test(self) -> None:
        self.terminal.say()
        self.terminal.say("Motor test. Lift the robot so that the wheels turn freely.")
        answer = self.terminal.ask("Press Enter to turn the wheels, or type s to skip: ")
        if answer.strip():
            return
        try:
            self.turn_wheels()
        except Exception as exc:
            self.terminal.say(f"The motor test failed: {exc}")
            self.terminal.say("Fix this, then run setup again.")

    def move(self, command: str) -> None:
        with self.computer.motors(self.config) as motors:
            motors.move(command)

    def turn_wheels(self) -> None:
        kind = self.config.hardware.type
        options = self.config.hardware.options
        answers = [
            "None, both turned forward",
            "The left wheels",
            "The right wheels",
            "Both sides",
            "Nothing moved",
            "I missed it, turn them again",
        ]
        while True:
            self.move("forward")
            wrong = self.choose("Which wheels turned the wrong way?", answers)
            if wrong == 0:
                break
            if wrong == 5:
                continue
            if wrong == 4:
                self.terminal.say(_nothing_moved(kind, options))
                if self.yes("Try again?"):
                    continue
                return
            sides = {1: ["left"], 2: ["right"], 3: ["left", "right"]}[wrong]
            if kind != "l298n":
                self.terminal.say(_reverse_by_hand(kind, sides))
                if self.yes("Try again?"):
                    continue
                return
            for side in sides:
                options[side] = options[side][::-1]
            self.terminal.say("Changed. Testing again.")
        while True:
            self.move("left")
            if self.yes("Left turn: did the right wheels turn forward and the left ones back?"):
                self.terminal.say("The motors work.")
                return
            left, right = SIDES.get(kind, ("", ""))
            if not left:
                self.terminal.say("Swap left and right in your own code, then run setup again.")
                return
            options[left], options[right] = options[right], options[left]
            self.terminal.say("Swapped left and right. Testing again.")

    def speaker(self) -> None:
        found = self.computer.sound_devices("playback")
        tts = self.config.tts
        if not found:
            self.terminal.say("Speaker: none found, chat is not read aloud.")
            tts.enabled = False
            return
        default = _position(found, tts.speaker) if tts.enabled else 0
        while True:
            choice = self.choose(
                "Speaker that reads the chat aloud:",
                ["No speaker", *(device.label for device in found)],
                default,
            )
            tts.enabled = choice > 0
            if choice == 0:
                tts.speaker = "default"
                return
            tts.speaker = found[choice - 1].value
            try:
                self.computer.speak(self.config, TEST_SENTENCE)
            except Exception as exc:
                self.terminal.say(f"The speaker test failed: {exc}")
                default = 0
                continue
            if self.yes("Did you hear the robot speak?"):
                self.language()
                return
            self.terminal.say("Check the cable and the volume, or pick another one.")
            default = choice

    def language(self) -> None:
        def parse(answer: str) -> str:
            try:
                return voice_name(answer)
            except ValueError:
                raise ValueError("Enter a short language code, for example de.") from None

        tts = self.config.tts
        while True:
            heard = tts.voice
            tts.voice = self.value("Language of the chat, such as en, de or fr", heard, parse)
            if tts.voice == heard:
                return
            try:
                self.computer.speak(self.config, TEST_SENTENCE)
                return
            except Exception:
                self.terminal.say(f"There is no voice called {tts.voice}.")
                tts.voice = heard

    def microphone(self) -> None:
        found = self.computer.sound_devices("capture")
        if not found:
            self.terminal.say("Microphone: none found.")
            self.config.microphone = "off"
            return
        current = self.config.microphone
        default = 0 if current == "off" else _position(found, current)
        choice = self.choose(
            "Microphone that viewers hear:",
            ["No microphone", *(device.label for device in found)],
            default,
        )
        self.config.microphone = found[choice - 1].value if choice else "off"

    def start(self) -> bool:
        while True:
            self.terminal.say("Starting the robot ...")
            started = self.computer.start_service()
            state = self.computer.wait_until_online() if started else self.computer.service_state()
            if state.state == "online":
                self.terminal.say()
                self.terminal.say("Your robot is online.")
                self.terminal.say(f"Drive it from here: {self.config.server.url}/dashboard")
                return True
            if state.state != "rejected":
                break
            self.terminal.say(
                "BotParty rejected the connection code.\n"
                "Create a new one under Advanced on the robot's page."
            )
            self.config.server.claim_token = ""
            self.token()
            write_config(self.config, self.path)
        self.terminal.say("The robot is not online yet. Find out why: sudo botparty-robot check")
        return False


def robot_example() -> Path:
    installed = Path(sys.prefix) / "share/botparty/robot.py"
    return installed if installed.exists() else Path(__file__).parents[1] / "examples/robot.py"


SIDES = {"l298n": ("left", "right"), "motor_hat": ("left_motors", "right_motors")}


def _position(found: list[Device], current: str) -> int:
    """The number of the device in the list, or the first one if it is gone."""
    for number, device in enumerate(found, 1):
        if current in (device.value, device.label):
            return number
    return 1


def _nothing_moved(kind: str, options: dict[str, Any]) -> str:
    hints = {
        "l298n": "Is the motor battery on? Is GND of the L298N connected to GND of the Pi?",
        "serial": "Is the motor battery on? Is the sketch on the board, "
        f"with Serial.begin({options.get('baud_rate')})?",
        "motor_hat": "Is the motor battery on the HAT connected and switched on?",
    }
    return hints.get(kind, "Check forward() in your robot.py and the motor battery.")


def _reverse_by_hand(kind: str, sides: list[str]) -> str:
    where = " and ".join(sides)
    if kind == "motor_hat":
        return f"Swap the two wires of each {where} motor on the HAT."
    if kind == "serial":
        return f"Reverse the {where} side in your sketch, or swap the two motor wires there."
    return f"Reverse the {where} side in robot.py."
