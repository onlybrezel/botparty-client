"""Command line: run the robot, setup, check and report."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

from . import __version__
from .config import (
    DEFAULT_PATH,
    NO_TOKEN,
    ConfigError,
    RobotConfig,
    config_path,
    default_state_directory,
    load_config,
)
from .device_state import DeviceStateError, load_or_create_device_key

logger = logging.getLogger("botparty")
SHUTDOWN_TIMEOUT_SECONDS = 15.0


def _start_logging() -> None:
    level = os.environ.get("BOTPARTY_LOG_LEVEL", "INFO").strip().upper()
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="botparty-robot",
        description="Connects your robot to BotParty. Without a command it runs the robot.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", metavar="FILE", help=f"settings file (default: {DEFAULT_PATH})")
    commands = parser.add_subparsers(dest="command", title="commands")
    commands.add_parser("setup", help="set up the robot step by step")
    commands.add_parser("check", help="find out what is wrong")
    report = commands.add_parser(
        "report", help="save a ZIP for a bug report, without your connection code"
    )
    report.add_argument("--output", metavar="FILE", type=Path, default=Path("botparty-report.zip"))
    return parser


async def _run_robot(config: RobotConfig) -> int:
    from .client import BotPartyClient

    client = BotPartyClient(config)
    logger.info("BotParty robot client %s, server %s", __version__, config.server.url)
    loop = asyncio.get_running_loop()
    main_task = asyncio.current_task()
    assert main_task is not None
    shutdown_task: asyncio.Task[None] | None = None

    async def shut_down() -> None:
        try:
            await asyncio.wait_for(client.shutdown(), timeout=SHUTDOWN_TIMEOUT_SECONDS)
        except TimeoutError:
            logger.error("Shutdown took longer than %.0f seconds", SHUTDOWN_TIMEOUT_SECONDS)
            main_task.cancel()

    def request_shutdown() -> None:
        nonlocal shutdown_task
        if shutdown_task is None or shutdown_task.done():
            shutdown_task = asyncio.create_task(shut_down())

    for caught in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(caught, request_shutdown)
    try:
        await client.run()
    except asyncio.CancelledError:
        if shutdown_task is None or not shutdown_task.done():
            raise
    if shutdown_task is not None:
        await shutdown_task
    return 0


def _run(path: Path) -> int:
    _start_logging()
    try:
        config = load_config(path)
        if not config.server.claim_token:
            raise ConfigError(NO_TOKEN)
        for text in config.problems:
            logger.warning("%s: %s", path.name, text)
        config.server.device_key, _ = load_or_create_device_key(default_state_directory())
        return asyncio.run(_run_robot(config))
    except (ConfigError, DeviceStateError) as exc:
        logger.error("%s", exc)
        return 2


def _setup(path: Path) -> int:
    from .devices import Computer
    from .wizard import RealTerminal, Wizard

    # A closed terminal must not leave the wheels turning or the robot switched off.
    for caught in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(caught, signal.default_int_handler)
    try:
        return 0 if Wizard(path, RealTerminal(), Computer()).run() else 1
    except (EOFError, KeyboardInterrupt):
        print("\nSetup cancelled. Start it again with: sudo botparty-robot setup")
        return 130


def _check(path: Path) -> int:
    from .check import run_check
    from .devices import Computer

    results = run_check(path, Computer())
    print("\n".join(str(result) for result in results))
    return 0 if all(result.ok for result in results) else 1


def _report(path: Path, output: Path) -> int:
    from .devices import Computer
    from .report import write_report

    write_report(path, output, Computer())
    print(f"Saved {output.absolute()}. Attach it to your bug report.")
    print("It does not contain your connection code.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    path = config_path(args.config)
    if args.command is None:
        return _run(path)
    if path == DEFAULT_PATH and os.geteuid() != 0:
        print(f"Please run: sudo botparty-robot {args.command}", file=sys.stderr)
        return 1
    if args.command == "setup":
        return _setup(path)
    if args.command == "check":
        return _check(path)
    return _report(path, args.output)


if __name__ == "__main__":
    raise SystemExit(main())
