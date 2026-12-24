from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts" / name)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_secret_scanner_finds_tokens_and_respects_the_allow_marker() -> None:
    scan = _load_script("check-secrets.py").scan_text
    token = "claim_token=" + "abcdefghijklmnopqrstuvwxyz1234"
    assert scan(token, "fixture") == ["fixture:1: provider API key"]
    assert not scan(token + " # secret-scan: allow-test-fixture", "fixture")
    assert scan("value='" + "aB3dE5fG7hJ9kL2m" + "N4pQ6rS8tU0vW1xY'", "fixture") == [
        "fixture:1: generic high-entropy value"
    ]
    assert not scan('claim_token: "fixture_token_words_only"', "fixture")
    assert not scan("aws_access_key_id = " + "AK" + "IAAAAAAAAAAAAAAAAA", "fixture")


def test_link_checker_finds_missing_files_and_headings(tmp_path: Path) -> None:
    check = _load_script("check-doc-links.py").main
    (tmp_path / "target.md").write_text("# Present\n", encoding="utf-8")
    source = tmp_path / "source.md"
    source.write_text("[ok](target.md#present)\n", encoding="utf-8")
    assert check([str(source)]) == 0
    source.write_text("[missing](target.md#absent)\n", encoding="utf-8")
    assert check([str(source)]) == 1
    source.write_text("[missing](nothing.md)\n", encoding="utf-8")
    assert check([str(source)]) == 1


def test_all_places_show_the_same_install_command() -> None:
    command = (
        "curl -fsSL https://github.com/onlybrezel/botparty-client/releases/latest/download/"
        "install.sh | sudo sh"
    )
    for name in ("README.md", "docs/first-robot.md", "scripts/install.sh"):
        assert command in (ROOT / name).read_text(encoding="utf-8"), name


def test_install_script_is_valid_and_refuses_unknown_options() -> None:
    script = ROOT / "scripts" / "install.sh"
    assert subprocess.run(["sh", "-n", str(script)]).returncode == 0
    result = subprocess.run(["sh", str(script), "--nope"], capture_output=True, text=True)
    assert result.returncode == 1
    assert "sudo" in result.stderr or "Unknown option" in result.stderr
