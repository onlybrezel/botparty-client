"""Your own robot: every function in robot.py is a command.

def forward(robot): ...
def speed(robot, value): ...
def stop(robot): ...          # required
def setup(robot): ...         # optional, runs once at the start
def close(robot): ...         # optional, runs once at the end
"""

from __future__ import annotations

import importlib.util
import inspect
import logging
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

from ..config import EXAMPLES_URL, RobotConfig
from ..safety import HardwareCommandCancelled
from .base import BaseHardware, HardwareError
from .common import canonical_command, normalize_command


class Robot:
    """The first argument of every function. Store your own things on it."""

    def __init__(self, options: dict[str, Any], log: logging.Logger, sleep: Any) -> None:
        self.options = options  # everything under hardware: in config.yaml
        self.log = log
        self.sleep = sleep  # like time.sleep, but ends when the robot is stopped
        self.context: dict[str, Any] = {}  # who sent the command

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(f"robot.{name} is not set. Set it in setup(robot).")


def _takes_value(function: Callable[..., Any]) -> bool:
    kinds = [parameter.kind for parameter in inspect.signature(function).parameters.values()]
    positional = {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
    return (
        inspect.Parameter.VAR_POSITIONAL in kinds or sum(kind in positional for kind in kinds) > 1
    )


class HardwareAdapter(BaseHardware):
    profile_name = "custom"

    def __init__(self, config: RobotConfig) -> None:
        super().__init__(config)
        folder = config.path.parent if config.path else Path.cwd()
        self.file = folder / Path(self.options.get("file", "robot.py")).expanduser()
        self.robot = Robot(self.options, self.log, self.sleep)
        module = self._load()
        self.functions = {
            normalize_command(name): function
            for name, function in vars(module).items()
            if inspect.isfunction(function)
            and function.__module__ == module.__name__
            and not name.startswith("_")
        }
        self.setup_function = self.functions.pop("setup", None)
        self.close_function = self.functions.pop("close", None)
        if "stop" not in self.functions:
            raise HardwareError(f"{self.file.name} needs a function stop(robot).")

    def _load(self) -> ModuleType:
        if not self.file.is_file():
            old = self.file.with_name("hardware_custom.py")
            hint = (
                "hardware_custom.py is no longer used: make each command a function in robot.py. "
                if old.is_file()
                else ""
            )
            raise HardwareError(f"Cannot find {self.file}. {hint}Examples: {EXAMPLES_URL}")
        spec = importlib.util.spec_from_file_location("botparty_custom_robot", self.file)
        if spec is None or spec.loader is None:
            raise HardwareError(f"{self.file.name} must be a Python file ending in .py.")
        module = importlib.util.module_from_spec(spec)
        folder = str(self.file.parent)  # robot.py can import other files next to it
        if folder not in sys.path:
            sys.path.append(folder)
        self._guard(spec.loader.exec_module, module)
        return module

    def _guard(self, function: Callable[..., Any], *arguments: Any) -> None:
        """Run code from robot.py and say in which line it failed."""
        name = self.file.name
        try:
            function(*arguments)
        except (HardwareCommandCancelled, HardwareError):
            raise
        except ModuleNotFoundError as exc:
            raise HardwareError(
                f'{name} needs the Python library "{exc.name}", which is not installed. '
                f"The first lines of the file or its documentation say how to install it."
            ) from exc
        except SyntaxError as exc:
            raise HardwareError(f"{name} line {exc.lineno}: {exc.msg}") from exc
        except Exception as exc:
            lines = [
                frame.lineno
                for frame in traceback.extract_tb(exc.__traceback__)
                if frame.filename == str(self.file)
            ]
            where = f" line {lines[-1]}" if lines else ""
            raise HardwareError(f"{name}{where}: {type(exc).__name__}: {exc}") from exc

    def _find(self, command: str) -> Callable[..., Any] | None:
        return self.functions.get(normalize_command(command)) or self.functions.get(
            canonical_command(command)
        )

    def setup(self) -> None:
        if self.setup_function is not None:
            self._guard(self.setup_function, self.robot)

    def supports_command(self, command: str) -> bool:
        return self._find(command) is not None

    def on_command(self, command: str, value: Any = None) -> None:
        function = self._find(command)
        if function is None:
            raise ValueError(f"unsupported hardware command: {command}")
        self.robot.context = self.context
        self._guard(function, self.robot, *([value] if _takes_value(function) else []))

    def emergency_stop(self) -> None:
        stop = self.functions["stop"]
        self._guard(stop, self.robot, *([None] if _takes_value(stop) else []))

    def release(self) -> None:
        if self.close_function is not None:
            self._guard(self.close_function, self.robot)
