import asyncio
import json

import pytest

from . import runner


def test_refused_documents_preserve_old_value():
    from .adapter import Document, Send, app, listener

    async def check():
        async with listener(app(Document(), Send(), False)) as address:
            for method, content_type in (
                ("PUT", "application/json"),
                ("PATCH", "application/merge-patch+json"),
            ):
                for body in (
                    '{"value":"\\ud800"}',
                    "[" * 65 + "0" + "]" * 65,
                    "[" * 3000 + "0" + "]" * 3000,
                    "NaN",
                    "Infinity",
                    # A JSON number that Python reads as infinity, which JSON cannot write.
                    '{"value":1e999}',
                ):
                    response = await runner.request(
                        address, method, "/test/json", {"Content-Type": content_type}, body
                    )
                    assert response.status == 400, (method, body[:40], response)
                    stored = await runner.request(address, "GET", "/test/json")
                    assert json.loads(stored.body) == {"value": "one", "keep": True}
            response = await runner.request(
                address,
                "PUT",
                "/test/json",
                {"Content-Type": " Application/JSON ; charset=utf-8"},
                json.dumps({"value": "]" * 100 + '"\\[' + "[" * 100}),
            )
            assert response.status == 200
            response = await runner.request(
                address,
                "PUT",
                "/test/json",
                {"Content-Type": "application/json"},
                "[" * 64 + "0" + "]" * 64,
            )
            assert response.status == 200

    asyncio.run(check())


@pytest.mark.parametrize(
    "path,body,content_type",
    [
        ("/test/graph", "<s> <p> <o> .", "application/n-triples"),
        ("/test/race?expected=initial", "changed", "text/plain"),
    ],
)
def test_conditional_writes(path, body, content_type):
    from .adapter import Document, Send, app, listener

    async def check():
        async with listener(app(Document(), Send(), False)) as address:
            read_path = path.split("?")[0]
            current = await runner.request(address, "GET", read_path)
            tag = current.headers["etag"][0]
            for header, value in [("If-Match", '"stale"'), ("If-None-Match", tag)]:
                response = await runner.request(
                    address, "PUT", path, {"Content-Type": content_type, header: value}, body
                )
                assert response.status == 412
                assert (await runner.request(address, "GET", read_path)).body == current.body

    asyncio.run(check())


def test_body_limit():
    from .adapter import Document, Send, app, listener

    async def check():
        async with listener(app(Document(), Send(), False)) as address:
            response = await runner.request(
                address,
                "PUT",
                "/test/graph",
                {"Content-Type": "application/n-triples"},
                "x" * (1024 * 1024 + 1),
            )
            assert response.status == 413
            assert "1048576" in response.body
            assert (await runner.request(address, "GET", "/test/graph")).body == ""

    asyncio.run(check())


def test_graph_media_type():
    from .adapter import Document, Send, app, listener

    async def check():
        async with listener(app(Document(), Send(), False)) as address:
            response = await runner.request(
                address, "PUT", "/test/graph", {"Content-Type": "text/plain"}, "wrong"
            )
            assert response.status == 415
            response = await runner.request(
                address,
                "PUT",
                "/test/graph",
                {"Content-Type": " Application/N-TRIPLES ; charset=utf-8"},
                "valid",
            )
            assert response.status == 200

    asyncio.run(check())


@pytest.mark.parametrize("accept", ["", ", ,", "unreadable"])
def test_empty_accept_is_absent(accept):
    from .adapter import Document, Send, app, listener

    async def check():
        async with listener(app(Document(), Send(), False)) as address:
            result = await runner.request(address, "GET", "/test/faces", {"Accept": accept})
            assert result.status == 200

    asyncio.run(check())


def test_chunked_body_limit_and_boundary():
    from .adapter import Document, Send, app, listener

    async def check():
        async with listener(app(Document(), Send(), False)) as address:
            ok = await runner.request(
                address,
                "PUT",
                "/test/graph",
                {"Content-Type": "application/n-triples"},
                "x" * (1024 * 1024),
            )
            assert ok.status == 200
            reader, writer = await asyncio.open_connection(*address)
            writer.write(
                b"PUT /test/graph HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n"
                b"Content-Type: application/n-triples\r\nTransfer-Encoding: chunked\r\n\r\n"
            )
            chunk = b"x" * 65536
            for _ in range(16):
                writer.write(b"10000\r\n" + chunk + b"\r\n")
            writer.write(b"1\r\nx\r\n")
            await writer.drain()
            response = await reader.read()
            writer.close()
            await writer.wait_closed()
            assert response.startswith(b"HTTP/1.1 413 ")
            assert len((await runner.request(address, "GET", "/test/graph")).body) == 1024 * 1024

    asyncio.run(check())
