from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

import pytest

from botparty_robot.faults import FaultRegistry
from botparty_robot.redaction import SECRET_PLACEHOLDER, redact_structure, redact_text

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str) -> ModuleType:
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_evidence_checker(
    tmp_path: Path, script: str, payload: object, *arguments: str
) -> subprocess.CompletedProcess[str]:
    evidence = tmp_path / f"{script}.json"
    evidence.write_text(json.dumps(payload), encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), str(evidence), *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _iso(delta: dt.timedelta) -> str:
    return (dt.datetime.now(dt.timezone.utc) + delta).isoformat().replace("+00:00", "Z")


def test_offline_commission_report_has_stable_non_moving_phases(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    report = tmp_path / "commission.json"
    config.write_text(
        "server:\n"
        "  claim_token: test-claim-token\n"
        "hardware:\n"
        "  type: none\n"
        "video:\n"
        "  type: none\n"
        "tts:\n"
        "  enabled: false\n"
        "  type: none\n",
        encoding="utf-8",
    )
    config.chmod(0o600)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "botparty_robot",
            "--config",
            str(config),
            "commission",
            "--output",
            str(report),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    payload = json.loads(report.read_text(encoding="utf-8"))
    phases = {phase["id"]: phase for phase in payload["phases"]}

    assert result.returncode == 0
    expected = {
        "host",
        "service",
        "data_processing",
        "motion_guard",
        "claim",
        "control",
        "media",
    }
    assert expected <= set(phases)
    assert phases["motion_guard"]["status"] == "passed"
    assert phases["claim"]["status"] == "skipped"


def test_privacy_corpus_is_redacted_in_text_and_nested_structures() -> None:
    corpus = [
        "AK" + "IA1234567890ABCDEF",
        "gh" + "p_abcdefghijklmnopqrstuvwxyz1234567890",
        "xox" + "b-1234567890-abcdefghijklmnop",
        "ey" + "Jabcdefgh.ijklmnop.qrstuvwx",
    ]
    for secret in corpus:
        assert secret not in redact_text(f"credential={secret} payload={secret}")
    nested = {
        "server": {"claim-token": corpus[3]},
        "items": [{"clientSecret": corpus[1]}],
        "url": "https://robot:credential@example.com/path",
        "safe": "camera-front",
    }
    redacted = redact_structure(nested)
    encoded = json.dumps(redacted)
    assert all(secret not in encoded for secret in corpus)
    assert redacted["server"]["claim-token"] == SECRET_PLACEHOLDER
    assert redacted["safe"] == "camera-front"
    assert "robot:credential" not in redacted["url"]


def test_fault_registry_is_bounded_stable_and_redacted(monkeypatch) -> None:
    monkeypatch.setattr("botparty_robot.faults.time.time", lambda: 1234.9)
    registry = FaultRegistry(capacity=2)
    registry.record("camera_failed", "media", retryable=True, safe_detail="token=secret-value")
    registry.record("gateway_failed", "control", retryable=True)
    registry.record("stop_failed", "safety", retryable=False)
    snapshot = registry.snapshot()
    assert [fault["code"] for fault in snapshot] == ["gateway_failed", "stop_failed"]
    assert all(fault["occurred_at"] == 1234 for fault in snapshot)
    with pytest.raises(ValueError):
        registry.record("Not Stable", "media", retryable=False)


def test_secret_scanner_positive_fixtures_and_allow_marker() -> None:
    module = _load_script("check-secrets.py")
    provider_fixture = "claim_token=" + "abcdefghijklmnopqrstuvwxyz1234"
    assert module.scan_text(provider_fixture, "fixture") == ["fixture:1: provider API key"]
    assert not module.scan_text(
        "claim_token=abcdefghijklmnopqrstuvwxyz1234 # secret-scan: allow-test-fixture", "fixture"
    )
    assert module.scan_text(
        "value='aB3dE5fG7hJ9kL2mN4pQ6rS8tU0vW1xY'",  # secret-scan: allow-test-fixture
        "fixture",
    ) == ["fixture:1: generic high-entropy value"]


def test_document_checker_rejects_missing_anchor_and_external_404(tmp_path) -> None:
    module = _load_script("check-doc-links.py")
    target = tmp_path / "target.md"
    source = tmp_path / "source.md"
    target.write_text("# Present\n", encoding="utf-8")
    source.write_text("[missing](target.md#absent)\n", encoding="utf-8")
    assert module.main([str(source)]) == 1

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self) -> None:
            self.send_response(404)
            self.end_headers()

        def log_message(self, _format: str, *_args: object) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        error = module.check_external(f"http://127.0.0.1:{server.server_port}/missing", timeout=1.0)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert error == "external HTTP 404"


def test_operator_help_and_doctor_support_german_without_changing_json_contract(
    tmp_path: Path,
) -> None:
    config = tmp_path / "config.yaml"
    config.write_bytes((ROOT / "config.example.yaml").read_bytes())
    config.chmod(0o600)
    environment = dict(os.environ)
    environment["BOTPARTY_CLAIM_TOKEN"] = "locale-test-placeholder"
    help_result = subprocess.run(
        [sys.executable, "-m", "botparty_robot", "--locale", "de", "--help"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert "Konfiguration prüfen oder übertragen" in help_result.stdout

    outputs: list[object] = []
    for locale in ("en", "de"):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "botparty_robot",
                "--locale",
                locale,
                "--config",
                str(config),
                "doctor",
                "--json",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            env=environment,
        )
        assert result.returncode in {0, 1}
        outputs.append(json.loads(result.stdout))
    assert outputs[0] == outputs[1]


def test_secret_scanner_ignores_only_obvious_low_entropy_fixtures() -> None:
    module = _load_script("check-secrets.py")
    assert module.scan_text('claim_token: "fixture_token_words_only"', "fixture") == []
    allowed_fixture = "aws_access_key_id = " + "AK" + "IAAAAAAAAAAAAAAAAA"
    assert module.scan_text(allowed_fixture, "fixture") == []
    findings = module.scan_text(
        'claim_token: "aB9dE2gH4jK6mN8pQ1sT"',  # secret-scan: allow-test-fixture
        "config",
    )
    assert findings == ["config:1: provider API key"]
