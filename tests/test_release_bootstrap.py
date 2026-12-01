from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def rendered_bootstrap(tmp_path: Path) -> Path:
    signers = tmp_path / "allowed-signers"
    signers.write_text(
        "release ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestReleaseKey\n",
        encoding="utf-8",
    )
    output = tmp_path / "install-botparty.sh"
    commit = "a" * 40
    digest = "b" * 64
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/render-release-bootstrap.py"),
            "--template",
            str(ROOT / "scripts/bootstrap-install.sh"),
            "--output",
            str(output),
            "--ref",
            commit,
            "--allowed-signers",
            str(signers),
            "--bundle",
            f"amd64,https://example.com/bundle.zip,{digest}",
        ],
        check=True,
    )
    return output


def test_rendered_bootstrap_contains_release_defaults(rendered_bootstrap: Path) -> None:
    rendered = rendered_bootstrap.read_text(encoding="utf-8")
    assert "a" * 40 in rendered
    assert "https://example.com/bundle.zip" not in rendered
    assert "__BOTPARTY_RELEASE_REF__" not in rendered
    encoded_bundles = re.search(r'^EMBEDDED_BUNDLES="([^"]+)"$', rendered, re.MULTILINE)
    assert encoded_bundles is not None
    assert base64.b64decode(encoded_bundles.group(1)).decode() == (
        f"amd64\thttps://example.com/bundle.zip\t{'b' * 64}"
    )
    assert rendered_bootstrap.stat().st_mode & 0o111
    subprocess.run(["bash", "-n", str(rendered_bootstrap)], check=True)


def test_rendered_bootstrap_rejects_incompatible_python_before_checkout(
    rendered_bootstrap: Path, tmp_path: Path
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for name, body in {"uname": "echo x86_64", "python3": "exit 1", "sudo": "exit 99"}.items():
        stub = fake_bin / name
        stub.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        stub.chmod(0o755)
    source = tmp_path / "installation" / "source"
    result = subprocess.run(
        [str(rendered_bootstrap)],
        env={
            "PATH": f"{fake_bin}:{os.defpath}",
            "BOTPARTY_INSTALL_SOURCE_DIR": str(source),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "This offline release requires Python 3.12 as python3" in result.stderr
    assert not source.parent.exists()
