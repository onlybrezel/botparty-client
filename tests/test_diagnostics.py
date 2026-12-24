from __future__ import annotations

import asyncio
import logging
from typing import Any

from botparty_robot.diagnostics import BATCH_LINES, BUFFER_LINES, LogStream


def test_log_stream_sends_batches_without_secrets_and_repeats_lost_ones() -> None:
    stream = LogStream(("my-claim-token",))
    logger = logging.getLogger("test.log_stream")
    logger.propagate = False
    logger.setLevel(logging.INFO)
    logger.addHandler(stream)
    sent: list[dict[str, Any]] = []
    answers = [False, True, True]

    async def post(body: dict[str, Any]) -> bool:
        sent.append(body)
        return answers.pop(0)

    async def scenario() -> None:
        logger.info("token my-claim-token and Authorization: Bearer abc")
        for index in range(BATCH_LINES):
            logger.info("line %d", index)
        await stream.upload(post)
        assert sent == []  # nobody is looking

        stream.enable(60)
        for _ in range(4):
            await stream.upload(post)
        assert sent[0] == sent[1]
        assert set(sent[0]) == {"lines"}
        assert [len(body["lines"]) for body in sent] == [BATCH_LINES, BATCH_LINES, 1]
        assert "my-claim-token" not in sent[0]["lines"][0]
        assert "abc" not in sent[0]["lines"][0]

        for index in range(BUFFER_LINES + 10):
            logger.info("line %d", index)
        assert len(stream._lines) == BUFFER_LINES

    asyncio.run(scenario())
    logger.removeHandler(stream)
