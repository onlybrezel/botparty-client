"""Starts and ends helper programs together with everything they start."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shlex
import signal
import subprocess
import threading
from pathlib import Path
from typing import Any

DEFAULT_CHILD_OUTPUT_LIMIT = 64 * 1024
DEFAULT_CHILD_TERMINATE_TIMEOUT = 2.0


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
        env=credential_minimized_environment(),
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


def credential_minimized_environment(source: dict[str, str] | None = None) -> dict[str, str]:
    """Return the small non-secret environment allowed for media and TTS children."""

    environment = os.environ if source is None else source
    exact = {
        "PATH",
        "LANG",
        "LANGUAGE",
        "TZ",
        "XDG_RUNTIME_DIR",
        "PULSE_SERVER",
        "PULSE_COOKIE",
        "ALSA_CONFIG_PATH",
        "ALSA_CARD",
        "LIBCAMERA_LOG_LEVELS",
    }
    return {
        name: value
        for name, value in environment.items()
        if name in exact or name.startswith("LC_")
    }


def _terminate_process_group(
    process: subprocess.Popen[bytes],
    *,
    timeout: float = DEFAULT_CHILD_TERMINATE_TIMEOUT,
) -> None:
    """Terminate a child session and synchronously reap its leader."""

    if process.poll() is not None:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=timeout)
        return
    except subprocess.TimeoutExpired:
        pass
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=timeout)


def _read_bounded_stream(stream: Any, target: bytearray, limit: int) -> None:
    """Drain a pipe completely while retaining at most ``limit`` bytes."""

    try:
        while True:
            chunk = stream.read(8192)
            if not chunk:
                return
            remaining = limit - len(target)
            if remaining > 0:
                target.extend(chunk[:remaining])
    finally:
        stream.close()


def run_sandboxed(
    command: list[str],
    *,
    timeout: float,
    check: bool = False,
    capture_output: bool = False,
    text: bool = False,
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    output_limit: int = DEFAULT_CHILD_OUTPUT_LIMIT,
) -> subprocess.CompletedProcess[Any]:
    """Run a bounded, credential-minimized child in its own process session."""

    if not command or any(not isinstance(argument, str) for argument in command):
        raise ValueError("child command must be a non-empty string argument list")
    if timeout <= 0:
        raise ValueError("child timeout must be positive")
    if output_limit < 0:
        raise ValueError("child output limit must not be negative")

    stdout_pipe = subprocess.PIPE if capture_output else subprocess.DEVNULL
    stderr_pipe = subprocess.PIPE if capture_output else subprocess.DEVNULL
    process = subprocess.Popen(
        command,
        shell=False,
        start_new_session=True,
        stdout=stdout_pipe,
        stderr=stderr_pipe,
        cwd=cwd,
        env=credential_minimized_environment() if env is None else env,
    )
    stdout = bytearray()
    stderr = bytearray()
    readers: list[threading.Thread] = []
    if capture_output:
        assert process.stdout is not None
        assert process.stderr is not None
        readers = [
            threading.Thread(
                target=_read_bounded_stream,
                args=(process.stdout, stdout, output_limit),
                daemon=True,
            ),
            threading.Thread(
                target=_read_bounded_stream,
                args=(process.stderr, stderr, output_limit),
                daemon=True,
            ),
        ]
        for reader in readers:
            reader.start()

    try:
        return_code = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _terminate_process_group(process)
        for reader in readers:
            reader.join(timeout=DEFAULT_CHILD_TERMINATE_TIMEOUT)
        raise subprocess.TimeoutExpired(command, timeout, bytes(stdout), bytes(stderr)) from exc
    finally:
        if process.poll() is not None:
            for reader in readers:
                reader.join(timeout=DEFAULT_CHILD_TERMINATE_TIMEOUT)

    stdout_bytes = bytes(stdout)
    stderr_bytes = bytes(stderr)
    stdout_value: bytes | str = stdout_bytes
    stderr_value: bytes | str = stderr_bytes
    if text:
        stdout_value = stdout_bytes.decode("utf-8", errors="replace")
        stderr_value = stderr_bytes.decode("utf-8", errors="replace")
    result = subprocess.CompletedProcess(command, return_code, stdout_value, stderr_value)
    if check and return_code != 0:
        raise subprocess.CalledProcessError(
            return_code,
            command,
            output=stdout_value,
            stderr=stderr_value,
        )
    return result
