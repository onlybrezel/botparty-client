"""Starts and ends helper programs such as ffmpeg."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shlex
import signal
import subprocess


def helper_environment() -> dict[str, str]:
    """Helper programs do not need the claim token."""

    return {name: value for name, value in os.environ.items() if not name.startswith("BOTPARTY_")}


def run_program(*command: str, timeout: float) -> subprocess.CompletedProcess[str]:
    """Run a program to its end. A missing or hanging one counts as failed."""

    try:
        return subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            env=helper_environment(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(command, 1, "", str(exc))


async def spawn_pipeline(
    commands: list[list[str]], output_buffer: int = 1 << 16
) -> asyncio.subprocess.Process:
    """Start one command, or several joined by pipes, as one process group."""

    arguments = commands[0]
    if len(commands) > 1:
        arguments = ["sh", "-c", " | ".join(shlex.join(command) for command in commands)]
    return await asyncio.create_subprocess_exec(
        *arguments,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=helper_environment(),
        start_new_session=True,
        pipesize=output_buffer,
        limit=output_buffer,
    )


async def stop_process(process: asyncio.subprocess.Process, grace: float = 1.0) -> None:
    """End a process from ``spawn_pipeline`` and everything it started."""

    try:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(process.wait(), grace)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    await process.wait()
