from __future__ import annotations

import pytest

from botparty_robot.process_group import run_program


def test_helper_programs_do_not_get_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOTPARTY_CLAIM_TOKEN", "canary")
    result = run_program("env", timeout=3)
    assert result.returncode == 0
    assert "PATH=" in result.stdout and "canary" not in result.stdout


def test_missing_and_hanging_programs_count_as_failed() -> None:
    assert run_program("no-such-program", timeout=1).returncode != 0
    assert run_program("sleep", "5", timeout=0.1).returncode != 0
