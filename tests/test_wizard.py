from __future__ import annotations

import contextlib
import stat
from pathlib import Path

import pytest
import yaml

from botparty_robot.auth import TOKEN_REJECTED_MESSAGE
from botparty_robot.config import RobotConfig, load_config
from botparty_robot.devices import Device, ServiceState, read_service_state
from botparty_robot.wizard import Wizard

TOKEN = "a1b2c3d4" * 8
WEBCAM = Device("/dev/v4l/by-id/usb-C270-index0", "HD Webcam C270")
OTHER_CAMERA = Device("/dev/video4", "Endoscope")


class FakeTerminal:
    """Answers by a part of the question; everything else is Enter."""

    def __init__(self, answers: dict[str, list[str]] | None = None) -> None:
        self.answers = answers or {}
        self.text = ""

    def say(self, text: str = "") -> None:
        self.text += text + "\n"

    def ask(self, question: str) -> str:
        title = self.text.rstrip("\n").splitlines() if question.startswith("Your choice") else []
        while title and title[-1].startswith("  "):
            title.pop()
        shown = f"{title[-1] if title else ''} {question}"
        self.text += question + "\n"
        for part, replies in self.answers.items():
            if part in shown and replies:
                return replies.pop(0)
        return ""

    secret = ask


class FakeComputer:
    def __init__(self) -> None:
        self.found_cameras = [WEBCAM]
        self.ports: list[str] = []
        self.speakers: list[Device] = []
        self.microphones: list[Device] = []
        self.i2c = True
        self.hat = False
        self.picture = True
        self.users = ""
        self.service = True
        self.running = False
        self.states = [ServiceState("online")]
        self.log: list[object] = []

    def cameras(self) -> list[Device]:
        return self.found_cameras

    def camera_works(self, device: str) -> bool:
        self.log.append(("camera", device))
        return self.picture

    def device_users(self, _device: str) -> str:
        return self.users

    def serial_ports(self) -> list[str]:
        return self.ports

    def i2c_enabled(self) -> bool:
        return self.i2c

    def enable_i2c(self) -> bool:
        self.i2c = True
        return True

    def i2c_answers(self, _address: int) -> bool:
        return self.hat

    @contextlib.contextmanager
    def motors(self, config: RobotConfig):
        options = config.hardware.options
        self.log.append(("pins", options.get("left"), options.get("right")))
        yield self

    def move(self, command: str) -> None:
        self.log.append(command)

    def sound_devices(self, kind: str) -> list[Device]:
        return self.speakers if kind == "playback" else self.microphones

    def has_sound_device(self, name: str, kind: str) -> bool:
        return name == "default" or name in [d.value for d in self.sound_devices(kind)]

    def speak(self, config: RobotConfig, text: str) -> None:
        if config.tts.speaker == "Broken" or config.tts.voice == "xx":
            raise RuntimeError("no sound")
        self.log.append(("speak", config.tts.speaker, text))

    def has_service(self) -> bool:
        return self.service

    def service_running(self) -> bool:
        return self.running

    def stop_service(self) -> None:
        self.log.append("stop service")

    def start_service(self) -> bool:
        self.log.append("start service")
        return True

    def service_state(self) -> ServiceState:
        return self.states[0]

    def wait_until_online(self, _seconds: float = 60) -> ServiceState:
        return self.states.pop(0)


def run(
    path: Path, computer: FakeComputer, answers: dict[str, list[str]]
) -> tuple[bool, str, dict]:
    terminal = FakeTerminal(answers)
    done = Wizard(path, terminal, computer).run()
    return done, terminal.text, yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "config.yaml"


def test_a_camera_robot_needs_only_the_token(path: Path) -> None:
    done, text, saved = run(path, FakeComputer(), {"Paste it here": [TOKEN]})

    assert done
    assert saved == {"server": {"claim_token": TOKEN}}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "Your robot is online." in text
    assert TOKEN not in text


def test_a_wrong_token_is_asked_again(path: Path) -> None:
    computer = FakeComputer()
    computer.states = [ServiceState("rejected"), ServiceState("online")]
    second = "f" * 64
    done, text, saved = run(path, computer, {"Paste it here": ["short", TOKEN, second]})

    assert done
    assert "That is not a connection code" in text
    assert "BotParty rejected the connection code" in text
    assert saved == {"server": {"claim_token": second}}


def test_wheels_up_test_fixes_direction_and_sides(path: Path) -> None:
    computer = FakeComputer()
    _, _, saved = run(
        path,
        computer,
        {
            "Paste it here": [TOKEN],
            "Motors:": ["2"],
            "Which wheels": ["2", "1"],
            "Left turn": ["n", "y"],
        },
    )

    assert saved["hardware"] == {"type": "l298n", "left": [22, 23], "right": [18, 17]}
    moves = [entry for entry in computer.log if entry in ("forward", "left")]
    assert moves == ["forward", "forward", "left", "left"]


def test_pins_are_checked_while_typing(path: Path) -> None:
    _, text, saved = run(
        path,
        FakeComputer(),
        {
            "Paste it here": [TOKEN],
            "Motors:": ["2"],
            "GPIO numbers": ["5, 6", "5 6 6 7", "5,6,12,13"],
            "Press Enter to turn": ["s"],
        },
    )

    assert text.count("four different GPIO numbers") == 2
    assert saved["hardware"] == {"type": "l298n", "left": [5, 6], "right": [12, 13]}


def test_a_connected_arduino_is_preselected_and_needs_no_port(path: Path) -> None:
    computer = FakeComputer()
    computer.ports = ["/dev/ttyACM0"]
    _, text, saved = run(path, computer, {"Paste it here": [TOKEN]})

    assert "Found the board on /dev/ttyACM0." in text
    assert saved["hardware"] == {"type": "serial"}


def test_i2c_is_switched_on_for_the_motor_hat(path: Path) -> None:
    computer = FakeComputer()
    computer.i2c = False
    _, text, saved = run(path, computer, {"Paste it here": [TOKEN], "Motors:": ["4"]})

    assert "Switched on I2C" in text
    assert saved["hardware"] == {"type": "motor_hat"}


def test_own_robot_starts_from_the_example(path: Path) -> None:
    _, text, saved = run(path, FakeComputer(), {"Paste it here": [TOKEN], "Motors:": ["5"]})

    assert saved["hardware"] == {"type": "custom"}
    assert "def stop(" in (path.parent / "robot.py").read_text(encoding="utf-8")
    assert "run setup again to test it" in text


def test_speaker_and_microphone_are_saved_by_name(path: Path) -> None:
    computer = FakeComputer()
    computer.speakers = [Device("USB Audio Device", "USB Audio Device")]
    computer.microphones = [Device("HD Webcam C270", "HD Webcam C270")]
    _, _, saved = run(
        path, computer, {"Paste it here": [TOKEN], "Speaker": ["2"], "Microphone": ["2"]}
    )

    assert saved["tts"] == {"enabled": True, "speaker": "USB Audio Device"}
    assert saved["microphone"] == "HD Webcam C270"
    assert ("speak", "USB Audio Device", "Hello, I am your robot.") in computer.log


def test_another_speaker_can_be_picked_after_silence(path: Path) -> None:
    computer = FakeComputer()
    computer.speakers = [Device("vc4hdmi", "vc4-hdmi"), Device("Device", "USB Audio Device")]
    _, _, saved = run(
        path,
        computer,
        {"Paste it here": [TOKEN], "Speaker": ["2", "3"], "Did you hear": ["n", "y"]},
    )
    assert saved["tts"] == {"enabled": True, "speaker": "Device"}


def test_a_failed_speaker_test_goes_back_to_the_list(path: Path) -> None:
    computer = FakeComputer()
    computer.speakers = [Device("Broken", "vc4-hdmi")]
    _, text, saved = run(path, computer, {"Paste it here": [TOKEN], "Speaker": ["2"]})
    assert "The speaker test failed: no sound" in text
    assert "Did you hear" not in text and "Language" not in text
    assert "tts" not in saved


def test_the_language_is_asked_once_the_speaker_works(path: Path) -> None:
    computer = FakeComputer()
    computer.speakers = [Device("Device", "USB Audio Device")]
    answers = {"Paste it here": [TOKEN], "Speaker": ["2"], "Language": ["1", "xx", "de"]}
    _, text, saved = run(path, computer, answers)
    assert "Enter a short language code" in text and "There is no voice called xx." in text
    assert saved["tts"]["voice"] == "de"


def test_running_setup_again_keeps_everything(path: Path) -> None:
    computer = FakeComputer()
    computer.found_cameras = [OTHER_CAMERA, WEBCAM]
    computer.speakers = [Device("Headphones", "Headphones"), Device("Device", "USB Audio")]
    computer.running = True
    before = {
        "server": {"claim_token": TOKEN},
        "camera": {"device": WEBCAM.value, "width": 640, "height": 480},
        "microphone": "off",
        "hardware": {"type": "l298n", "left": [5, 6], "right": [13, 19]},
        "tts": {"enabled": True, "voice": "de", "speaker": "USB Audio", "blocked_senders": ["x"]},
        "safety": {"max_run_time_ms": 500},
    }
    path.write_text(yaml.safe_dump(before), encoding="utf-8")
    done, text, saved = run(path, computer, {})

    del before["microphone"]
    before["tts"]["speaker"] = "Device"  # the same one under its lasting name
    assert done and saved == before
    assert f"ending in {TOKEN[-4:]}" in text
    assert computer.log[0] == "stop service"


def test_an_old_configuration_is_translated_and_kept_as_a_copy(path: Path) -> None:
    old = {
        "server": {"api_url": "https://robots.example", "claim_token": TOKEN},
        "hardware": {"type": "serial_board", "options": {"device": "/dev/ttyUSB3"}},
        "ota": {"enabled": False},
    }
    path.write_text(yaml.safe_dump(old), encoding="utf-8")
    computer = FakeComputer()
    computer.ports = ["/dev/ttyACM0", "/dev/ttyUSB3"]
    _, text, saved = run(path, computer, {})

    assert saved == {
        "server": {"claim_token": TOKEN, "url": "https://robots.example"},
        "hardware": {"type": "serial", "device": "/dev/ttyUSB3"},
    }
    assert yaml.safe_load(path.with_name("config.yaml.old").read_text()) == old
    assert "server.api_url is now called server.url" in text


def test_several_cameras_stay_as_they_are(path: Path) -> None:
    before = {
        "server": {"claim_token": TOKEN},
        "cameras": [
            {"id": "front", "device": "/dev/video0"},
            {"id": "rear", "device": "/dev/video2", "fps": 10},
        ],
    }
    path.write_text(yaml.safe_dump(before), encoding="utf-8")
    _, _, saved = run(path, FakeComputer(), {})
    assert saved == before


def test_all_cameras_get_a_name_and_only_the_main_one_a_large_picture(path: Path) -> None:
    computer = FakeComputer()
    computer.found_cameras = [WEBCAM, OTHER_CAMERA]
    answers = {
        "Paste it here": [TOKEN],
        "Main camera": ["2"],
        "Camera:": ["4"],
        "Name for HD Webcam": ["2nd", "front", "Left Arm"],
    }
    _, text, _ = run(path, computer, answers)
    config = load_config(path)
    assert [(c.id, c.label, c.device, c.width) for c in config.cameras] == [
        ("front", "Front", OTHER_CAMERA.value, 1280),
        ("left-arm", "Left Arm", WEBCAM.value, 640),
    ]
    assert not config.problems
    assert "Start with a letter" in text and "Another camera has this name" in text
    assert [entry for entry in computer.log if entry[0] == "camera"] == [
        ("camera", OTHER_CAMERA.value),
        ("camera", WEBCAM.value),
    ]
    # Going back to one camera
    computer = FakeComputer()
    run(path, computer, {"Keep your cameras (Front, Left Arm)": ["n"]})
    assert len(load_config(path).cameras) == 1


def test_no_camera_means_off_and_a_cancelled_setup_restarts_the_robot(path: Path) -> None:
    computer = FakeComputer()
    computer.found_cameras = []
    _, _, saved = run(path, computer, {"Paste it here": [TOKEN], "search again": ["n"]})
    assert saved["camera"] == {"device": "off"}
    assert load_config(path).cameras == []

    content = path.read_text(encoding="utf-8")
    computer.running = True
    computer.log.clear()
    terminal = FakeTerminal()
    terminal.secret = lambda _question: (_ for _ in ()).throw(KeyboardInterrupt)  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        Wizard(path, terminal, computer).run()
    assert computer.log == ["stop service", "start service"]
    assert path.read_text(encoding="utf-8") == content


@pytest.mark.parametrize(
    ("active", "status", "state"),
    [
        ("active", "Connected", "online"),
        ("active", "Connecting", "starting"),
        ("active", "Connection lost, reconnecting", "offline"),
        ("active", TOKEN_REJECTED_MESSAGE, "rejected"),
        ("failed", "", "stopped"),
        ("inactive", "Connected", "stopped"),
    ],
)
def test_service_status_tells_whether_the_robot_is_online(
    active: str, status: str, state: str
) -> None:
    assert read_service_state(active, status, "").state == state


def test_the_client_reports_the_status_that_setup_waits_for() -> None:
    client = (Path(__file__).parents[1] / "botparty_robot/client.py").read_text(encoding="utf-8")
    assert "STATUS=Connected" in client and "STATUS=Connecting" in client


def test_a_stopped_service_shows_its_last_message() -> None:
    log = "2026-01-01 10:00:00 [ERROR] botparty: No connection code set."
    assert read_service_state("failed", "", log).detail == "No connection code set."


def test_motors_that_did_not_start_are_named_until_they_are_ready() -> None:
    log = (
        "2026-01-01 10:00:00 [ERROR] botparty.client: The motors could not be started: No board.\n"
    )
    assert read_service_state("active", "Connected", log).motors == "No board."
    log += "2026-01-01 10:00:09 [INFO] botparty.client: The motors are ready\n"
    assert read_service_state("active", "Connected", log).motors == ""
