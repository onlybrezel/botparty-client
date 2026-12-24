from __future__ import annotations

import json

from botparty_robot.redaction import SECRET_PLACEHOLDER, redact_structure, redact_text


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
