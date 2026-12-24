"""Address and retry rules of the control connection."""

import pytest

from botparty_robot.gateway import websocket_url


@pytest.mark.parametrize(
    ("server", "expected"),
    [
        ("https://botparty.live", "wss://botparty.live/ws"),
        ("http://127.0.0.1:4000", "ws://127.0.0.1:4000/ws"),
    ],
)
def test_websocket_address(server: str, expected: str) -> None:
    assert websocket_url(server) == expected
