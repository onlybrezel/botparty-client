from __future__ import annotations

import os
import sys
import termios
import threading
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from botparty_robot.config import parse_config
from botparty_robot.hardware import HardwareError, create_hardware
from botparty_robot.hardware import serial as serial_adapter
from botparty_robot.hardware.common import canonical_command, is_movement
from botparty_robot.safety import HardwareCommandCancelled

EXAMPLES = Path(__file__).parent.parent / "examples"


def _create(folder: Path = Path(), **hardware: object):
    return create_hardware(parse_config({"hardware": hardware}, folder / "config.yaml"))


class Permit:
    """Allows a command until stopped is set."""

    def __init__(self) -> None:
        self.stopped = threading.Event()

    def ensure_active(self) -> None:
        if self.stopped.is_set():
            raise HardwareCommandCancelled("stopped")

    def wait(self, seconds: float) -> None:
        self.stopped.wait(seconds)
        self.ensure_active()


@pytest.fixture
def gpio(monkeypatch):
    levels: dict[int, int] = {}
    module = MagicMock(LOW=0, HIGH=1)

    def output(pins, level):
        for pin in pins if isinstance(pins, list) else [pins]:
            levels[pin] = int(level)

    module.output.side_effect = output
    module.levels = levels
    package = ModuleType("RPi")
    package.GPIO = module
    monkeypatch.setitem(sys.modules, "RPi", package)
    monkeypatch.setitem(sys.modules, "RPi.GPIO", module)
    return module


def test_movement_names_are_recognised():
    for name in ("forward", "F", "turn-left", "Arm Up", "strafe_right", "drive"):
        assert is_movement(name), name
    for name in ("horn", "speed", "stop", "lights_on", "startup"):
        assert not is_movement(name), name
    assert canonical_command(" Reverse ") == "backward"


def test_none_accepts_every_command():
    robot = _create()
    robot.execute(Permit(), "horn", 3)
    robot.close()


def test_l298n_standard_wiring(gpio):
    robot = _create(type="l298n", left=[17, 18], right=[22, 23])
    levels = gpio.levels
    assert list(levels.values()) == [0, 0, 0, 0]
    expected = {
        "forward": [1, 0, 1, 0],
        "backward": [0, 1, 0, 1],
        "left": [0, 1, 1, 0],
        "right": [1, 0, 0, 1],
        "stop": [0, 0, 0, 0],
    }
    for command, states in expected.items():
        robot.execute(Permit(), command)
        assert [levels[pin] for pin in (17, 18, 22, 23)] == states
    with pytest.raises(ValueError, match="unsupported"):
        robot.execute(Permit(), "horn")

    robot.execute(Permit(), "forward")
    robot.close()
    robot.close()
    assert not any(levels.values())
    gpio.cleanup.assert_called_once()


def test_missing_gpio_library_gives_one_sentence(monkeypatch):
    monkeypatch.setitem(sys.modules, "RPi", None)
    with pytest.raises(HardwareError, match="sudo apt install python3-rpi-lgpio"):
        _create(type="l298n", left=[17, 18], right=[22, 23])


@pytest.fixture
def board(monkeypatch):
    """A pseudo terminal in place of the Arduino."""
    controller, device = os.openpty()
    os.set_blocking(controller, False)
    path = os.ttyname(device)
    monkeypatch.setattr(serial_adapter, "usb_ports", lambda: [path])
    monkeypatch.setattr(serial_adapter, "BOOT_SECONDS", 0)

    def read() -> list[str]:
        time.sleep(0.02)
        return os.read(controller, 4096).decode().splitlines()

    yield SimpleNamespace(read=read, path=path)
    os.close(controller)
    os.close(device)


def test_serial_finds_the_board_and_passes_everything_on(board):
    robot = _create(type="serial")
    assert board.read() == ["stop"]
    for command, value in (
        ("forward", None),
        ("speed", 75.0),
        ("arm", {"x": 10, "y": -20.5}),
        ("say", "two\nlines"),
    ):
        robot.execute(Permit(), command, value)
    assert board.read() == ["forward", "speed 75", "arm 10 -20.5", "say two lines"]
    robot.close()
    assert board.read() == ["stop"]


def test_serial_reconnects_after_the_cable_was_pulled(board):
    robot = _create(type="serial")
    robot.port.close()
    with pytest.raises(HardwareError, match="connection to the board was lost"):
        robot.execute(Permit(), "forward")
    board.read()
    robot.execute(Permit(), "forward")
    assert board.read() == ["forward"]
    unplugged = MagicMock(side_effect=termios.error(5, "Input/output error"))
    robot.port.reset_input_buffer = unplugged
    with pytest.raises(HardwareError, match="connection to the board was lost"):
        robot.emergency_stop()
    robot.emergency_stop()
    assert board.read() == ["stop"]
    robot.close()


def test_serial_names_the_board_it_found(board):
    with pytest.raises(HardwareError, match=f"Nothing on /dev/ttyUSB99. Found: {board.path}."):
        _create(type="serial", device="/dev/ttyUSB99")


class FakePCA9685:
    """Keeps the register values like the chip does."""

    def __init__(self, bus: int) -> None:
        self.registers = [0] * 256

    def write_byte_data(self, address, register, value):
        assert address == 0x60
        self.registers[register] = value
        if register == 0xFD:
            for channel in range(16):
                self.registers[0x09 + 4 * channel] = value

    def write_i2c_block_data(self, address, register, data):
        self.registers[register : register + len(data)] = data

    def close(self):
        pass

    def level(self, channel: int) -> int:
        _, on_high, off_low, off_high = self.registers[6 + 4 * channel : 10 + 4 * channel]
        if off_high & 0x10:
            return 0
        return 4096 if on_high & 0x10 else off_low + (off_high << 8)


def test_motor_hat_turns_the_right_motors(monkeypatch):
    monkeypatch.setattr("smbus2.SMBus", FakePCA9685)
    robot = _create(type="motor_hat", left_motors=[1], right_motors=[3], speed=50, turn_speed=100)
    level = robot.bus.level
    assert (robot.bus.registers[0xFE], robot.bus.registers[0]) == (3, 0x20)

    robot.execute(Permit(), "forward")
    assert [level(channel) for channel in (8, 9, 10)] == [2048, 4096, 0]
    assert [level(channel) for channel in (2, 3, 4)] == [2048, 4096, 0]
    robot.execute(Permit(), "left")
    assert [level(channel) for channel in (8, 9, 10)] == [4096, 0, 4096]
    assert [level(channel) for channel in (2, 3, 4)] == [4096, 4096, 0]
    robot.emergency_stop()
    assert not any(level(channel) for channel in range(16))


def test_a_slider_changes_the_speed_of_the_motor_hat(monkeypatch):
    monkeypatch.setattr("smbus2.SMBus", FakePCA9685)
    robot = _create(type="motor_hat", left_motors=[1], right_motors=[3], speed=80, turn_speed=40)
    robot.execute(Permit(), "speed", 50)
    robot.execute(Permit(), "forward")
    assert robot.bus.level(8) == 2048
    robot.execute(Permit(), "left")
    assert robot.bus.level(8) == 1024  # turns stay half as fast
    robot.execute(Permit(), "speed", 500)
    robot.execute(Permit(), "forward")
    assert robot.bus.level(8) == 4096
    with pytest.raises((TypeError, ValueError)):
        robot.execute(Permit(), "speed", "fast")


def test_motor_hat_explains_disabled_i2c(monkeypatch):
    monkeypatch.setattr("smbus2.SMBus", MagicMock(side_effect=FileNotFoundError))
    with pytest.raises(HardwareError, match="I2C is disabled"):
        _create(type="motor_hat")


ROBOT = """
import time
from time import sleep

def setup(robot):
    robot.seen = [robot.options["speed"]]

def forward(robot):
    robot.seen.append("forward")

def horn_on(robot):
    robot.seen.append("horn")

def speed(robot, value):
    robot.seen.append(value)

def slow(robot):
    robot.seen.append("slow")
    try:
        robot.sleep(5)
    finally:
        robot.seen.append("motor on")

def broken(robot):
    robot.nothing.go()

def _private(robot): ...

def stop(robot):
    robot.seen.append("stop")

def close(robot):
    robot.seen.append("close")
"""


def test_every_function_in_robot_py_is_a_command(tmp_path):
    (tmp_path / "robot.py").write_text(ROBOT)
    robot = _create(tmp_path, type="custom", speed=50)
    for command, value in (("F", None), ("Horn On", 1), ("speed", 75)):
        assert robot.supports_command(command)
        robot.execute(Permit(), command, value)
    for command in ("setup", "close", "_private", "sleep", "missing"):
        assert not robot.supports_command(command)
    assert robot.is_motion_command("forward")
    with pytest.raises(HardwareError, match=r"robot.py line 25: .*robot.nothing is not set"):
        robot.execute(Permit(), "broken")
    robot.close()
    assert robot.robot.seen == [50, "stop", "forward", "horn", 75, "stop", "close"]


def test_a_stop_during_a_command_wins(tmp_path):
    (tmp_path / "robot.py").write_text(ROBOT)
    robot = _create(tmp_path, type="custom", speed=50)
    permit = Permit()
    errors: list[BaseException] = []

    def run():
        try:
            robot.execute(permit, "slow")
        except HardwareCommandCancelled as exc:
            errors.append(exc)

    worker = threading.Thread(target=run)
    worker.start()
    while "slow" not in robot.robot.seen:
        time.sleep(0.001)
    permit.stopped.set()
    robot.emergency_stop()
    worker.join(2)
    assert errors
    # The function switched something on after the first stop, so it is stopped once more.
    assert robot.robot.seen[-2:] == ["motor on", "stop"]


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (None, "Cannot find"),
        ("def forward(robot): ...", r"needs a function stop\(robot\)"),
        ("def stop(robot):\nx", "robot.py line 2"),
        ("import not_there_at_all", 'needs the Python library "not_there_at_all"'),
        ("x = 1 / 0", "robot.py line 1: ZeroDivisionError"),
    ],
)
def test_mistakes_in_robot_py_are_explained(tmp_path, source, message):
    if source is not None:
        (tmp_path / "robot.py").write_text(source)
    with pytest.raises(HardwareError, match=message):
        _create(tmp_path, type="custom")


def test_robot_py_can_import_a_file_next_to_it(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", [*sys.path])
    (tmp_path / "my_servo_board.py").write_text("LEFT = 1")
    (tmp_path / "robot.py").write_text("import my_servo_board\ndef stop(robot): ...")
    _create(tmp_path, type="custom")


@pytest.mark.parametrize(
    "file", ["robot.py", *(f"hardware/{f.name}" for f in EXAMPLES.glob("hardware/*.py"))]
)
def test_examples_start_and_run_every_command(monkeypatch, file):
    """Only proves that they load and call something, not that the hardware moves."""
    libraries = (
        *("RPi", "RPi.GPIO", "easygopigo3", "maestro", "spidev", "dual_mc33926_rpi", "megapi"),
        *("pololu_drv8835_rpi", "usb", "usb.core", "ThunderBorg3", "smbus2"),
        *("paho", "paho.mqtt", "paho.mqtt.client"),
    )
    for name in libraries:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    monkeypatch.setattr("botparty_robot.hardware.base.time.sleep", lambda _seconds: None)
    robot = _create(type="custom", file=str(EXAMPLES / file))
    assert len(robot.functions) >= 5
    for command in robot.functions:
        robot.execute(Permit(), command, 5)
    robot.close()
