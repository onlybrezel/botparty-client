from __future__ import annotations

import socket
import ssl
import zipfile
from pathlib import Path

import pytest
from test_wizard import OTHER_CAMERA, TOKEN, WEBCAM, FakeComputer

from botparty_robot import __main__, check
from botparty_robot.config import CameraConfig
from botparty_robot.devices import Device, ServiceState
from botparty_robot.report import write_report


@pytest.fixture(autouse=True)
def network(monkeypatch) -> None:
    monkeypatch.setattr(check, "check_network", lambda url: check.ok(f"Network: {url}"))


def results(tmp_path: Path, text: str, computer: FakeComputer | None = None) -> str:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return "\n".join(map(str, check.run_check(path, computer or FakeComputer())))


def problems(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("PROBLEM")]


SERVER = f"server:\n  claim_token: {TOKEN}\n"


def test_a_working_robot_shows_only_ok(tmp_path: Path) -> None:
    text = results(tmp_path, SERVER)
    assert not problems(text)
    assert "OK       Network: https://botparty.live" in text
    assert "OK       Camera: HD Webcam C270" in text
    assert "OK       Robot: online" in text


def test_the_network_is_checked_even_without_a_usable_file(tmp_path: Path) -> None:
    missing = "\n".join(map(str, check.run_check(tmp_path / "config.yaml", FakeComputer())))
    assert "Run: sudo botparty-robot setup" in missing
    assert "Network: https://botparty.live" in missing

    tabs = results(tmp_path, "server:\n\tclaim_token: x\n")
    assert "config.yaml line 2: use spaces, not tabs." in tabs
    assert "Network: https://botparty.live" in tabs


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("server:\n  claim_token: PASTE_YOUR_CLAIM_TOKEN_HERE\n", "No connection code set."),
        (SERVER + "hardwear: {type: none}\n", 'Did you mean "hardware"?'),
        (SERVER + "camera: {device: /dev/nothing}\n", f"Found: {WEBCAM.value} (HD Webcam C270)"),
        (SERVER + "hardware: {type: custom}\n", "cannot read"),
    ],
)
def test_common_mistakes_have_a_plain_message(tmp_path: Path, text: str, expected: str) -> None:
    output = results(tmp_path, text)
    assert len(problems(output)) == 1
    assert expected in output


def test_camera_in_use_names_the_program(tmp_path: Path) -> None:
    computer = FakeComputer()
    computer.users = "motion, PID 812"
    assert "in use by another program (motion, PID 812)" in results(tmp_path, SERVER, computer)


def test_missing_camera_and_two_cameras() -> None:
    computer = FakeComputer()
    computer.found_cameras = []
    assert not check._check_camera(CameraConfig(), computer).ok
    assert "ribbon cable" in check._check_camera(CameraConfig(device="pi"), computer).fix
    computer.found_cameras = [OTHER_CAMERA, Device("pi", "Pi camera")]
    assert check._check_camera(CameraConfig(device="pi"), computer).text.endswith("Pi camera")


def test_motor_problems(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(check.importlib.util, "find_spec", lambda _name: object())
    computer = FakeComputer()
    computer.ports = ["/dev/ttyACM0"]
    serial = SERVER + "hardware: {type: serial, device: /dev/ttyUSB9}\n"
    text = results(tmp_path, serial, computer)
    assert "nothing on /dev/ttyUSB9" in text and "Found: /dev/ttyACM0" in text

    computer.i2c = False
    text = results(tmp_path, SERVER + "hardware: {type: motor_hat}\n", computer)
    assert "I2C is switched off" in text and "raspi-config" in text

    monkeypatch.setattr(check.importlib.util, "find_spec", lambda _name: None)
    assert "library for serial is missing" in results(tmp_path, serial, computer)


def test_robot_file_problems_name_the_line(tmp_path: Path) -> None:
    file = tmp_path / "robot.py"
    file.write_text("def forward(robot):\n    pass\n", encoding="utf-8")
    assert "no stop function" in check._check_robot_file(file).text
    file.write_text("def stop(robot)\n    pass\n", encoding="utf-8")
    assert "line 1" in check._check_robot_file(file).text
    file.write_text("def stop(robot):\n    pass\n", encoding="utf-8")
    assert check._check_robot_file(file).ok


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (ServiceState("rejected"), "BotParty rejected the connection code."),
        (ServiceState("stopped", "It broke."), "The last message was: It broke."),
        (ServiceState("offline", "No answer."), "No answer."),
        (ServiceState("online", motors="robot.py line 3: oops"), "Motors: robot.py line 3: oops"),
    ],
)
def test_service_problems(tmp_path: Path, state: ServiceState, expected: str) -> None:
    computer = FakeComputer()
    computer.states = [state]
    assert expected in results(tmp_path, SERVER, computer)


def test_a_robot_that_just_started_gets_a_moment(tmp_path: Path) -> None:
    computer = FakeComputer()
    computer.states = [ServiceState("starting"), ServiceState("online")]
    computer.wait_until_online = lambda _seconds: computer.states[1]  # type: ignore[method-assign]
    assert "OK       Robot: online" in results(tmp_path, SERVER, computer)


def test_the_configured_sound_devices_must_exist(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(check.shutil, "which", lambda name: name)
    text = results(tmp_path, SERVER)
    assert "OK       Speaker: off" in text and "OK       Microphone: off" in text
    computer = FakeComputer()
    computer.speakers = [Device("Device", "USB Audio Device")]
    sound = SERVER + "tts: {enabled: true, speaker: Device}\nmicrophone: C270\n"
    text = results(tmp_path, sound, computer)
    assert "OK       Speaker: USB Audio Device" in text
    assert "PROBLEM  Microphone: none found." in text
    computer.microphones = [Device("Other", "Other webcam")]
    text = results(tmp_path, sound, computer)
    assert 'Microphone: "C270" was not found.' in text and "Found: Other webcam." in text


def test_file_that_the_service_cannot_read(tmp_path: Path) -> None:
    file = tmp_path / "config.yaml"
    file.write_text(SERVER, encoding="utf-8")
    file.chmod(0o600)
    assert "cannot read config.yaml" in next(check._check_permissions(file)).text
    file.chmod(0o644)
    assert "Everyone on this computer" in next(check._check_permissions(file)).text


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (socket.gaierror(-2, "unknown"), "was not found"),
        (ConnectionRefusedError(111, "Connection refused"), "does not answer"),
        (TimeoutError(), "does not answer"),
    ],
)
def test_network_problems(monkeypatch, error: Exception, expected: str) -> None:
    monkeypatch.undo()

    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(socket, "create_connection", fail)
    assert expected in check.check_network("https://robots.example").text


def test_a_wrong_clock_is_named(monkeypatch) -> None:
    monkeypatch.undo()
    error = ssl.SSLCertVerificationError(1, "certificate is not yet valid")
    error.verify_code = 9

    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(socket, "create_connection", fail)
    assert "the clock of this computer is wrong" in check.check_network("https://x.example").text


def test_report_has_no_secrets(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(SERVER + "hardware: {type: custom, wifi_password: hunter22}\n")
    computer = FakeComputer()
    computer.service_log = lambda: f"started\ntoken {TOKEN}\nkey {'ab' * 32}\n"  # type: ignore[attr-defined]
    output = tmp_path / "report.zip"
    write_report(path, output, computer)

    with zipfile.ZipFile(output) as archive:
        files = {name: archive.read(name).decode() for name in archive.namelist()}
    assert set(files) == {"check.txt", "config.yaml", "log.txt", "system.txt"}
    everything = "\n".join(files.values())
    assert TOKEN not in everything and "ab" * 32 not in everything
    assert "hunter22" not in everything
    assert "started" in files["log.txt"]


def test_commands_need_sudo_for_the_installed_file(monkeypatch, capsys) -> None:
    monkeypatch.delenv("BOTPARTY_CONFIG", raising=False)
    monkeypatch.setattr(__main__.os, "geteuid", lambda: 1000)
    assert __main__.main(["check"]) == 1
    assert "sudo botparty-robot check" in capsys.readouterr().err


def test_running_without_a_token_stops_with_code_2(tmp_path: Path, caplog) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("server: {}\n", encoding="utf-8")
    assert __main__.main(["--config", str(path)]) == 2
    assert "No connection code set" in caplog.text
