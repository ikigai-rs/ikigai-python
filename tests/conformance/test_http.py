import asyncio

import pytest

from . import runner


def test_falcon_http():
    pytest.importorskip("falcon")
    pytest.importorskip("uvicorn")
    from .adapter import Document, Send, app, listener

    async def replay():
        document, send = Document(), Send()
        async with (
            listener(app(document, send, cors=False)) as address,
            listener(app(document, send, cors=True)) as cors_address,
        ):
            await runner.run(address, cors_address, lambda: (document.writes, send.calls))
            await runner.race(address)

    asyncio.run(replay())
