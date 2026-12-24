"""Command names."""

from __future__ import annotations

import re

COMMAND_ALIASES = {
    "forward": {"f", "forwards"},
    "backward": {"b", "back", "backwards", "reverse"},
    "left": {"l"},
    "right": {"r"},
    "stop": {"s"},
}
MOTION_COMMANDS = frozenset({"forward", "backward", "left", "right"})
MOVEMENT = re.compile(
    r"(^|_)(forwards?|backwards?|back|reverse|left|right|up|down|drive|move|turn|rotate|spin"
    r"|strafe|steer|throttle|joystick|go|run)(_|$)"
)


def normalize_command(command: str) -> str:
    return re.sub(r"[\s-]+", "_", command.strip().lower())


def canonical_command(command: str) -> str:
    name = normalize_command(command)
    for canonical, aliases in COMMAND_ALIASES.items():
        if name in aliases:
            return canonical
    return name


def is_movement(command: str) -> bool:
    """True for names such as forward, turn_left or arm_up. They stop by themselves."""
    return MOVEMENT.search(canonical_command(command)) is not None
