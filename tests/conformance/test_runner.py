"""Exercise the same failure path as the socket run with a single synthetic case."""

import asyncio
import json

import pytest

from . import runner

CASE = {
    "id": "read",
    "spec": "RFC 9110 9.3.1",
    "request": {"method": "GET", "path": "/", "headers": {}},
    "status": 200,
    "required": {"X-Test": "one"},
    "forbidden": ["X-A", "X-B"],
    "body": {"exact": "one"},
}
OK = runner.Response(200, {"x-test": ["one"]}, "one")
OTHER = runner.Response(404, {"x-test": ["one", "two"], "x-b": [""], "x-a": [""]}, "missing")
ACTUAL = {
    "body": "missing",
    "forbidden": ["X-A", "X-B"],
    "headers": {"X-Test": ["one", "two"]},
    "status": 404,
}
ENTRY = {"id": "read", "rule": CASE["spec"], "reason": "The route is absent.", "behavior": ACTUAL}


@pytest.fixture
def replay(monkeypatch, tmp_path):
    cases = tmp_path / "cases.json"
    deviations = tmp_path / "deviations.json"
    monkeypatch.setattr(runner, "CASES", cases)

    def check(response, *entries, case=CASE):
        async def request(address, **kwargs):
            return response

        monkeypatch.setattr(runner, "request", request)
        cases.write_text(json.dumps({"version": 2, "cases": [case]}))
        deviations.write_text(json.dumps({"version": 2, "deviations": entries}))
        asyncio.run(runner.run(None, None, lambda: (0, 0), deviations))

    return check


def test_undeclared_departure_fails(replay):
    with pytest.raises(AssertionError, match="undeclared departure"):
        replay(OTHER)


@pytest.mark.parametrize(
    "wrong",
    [
        {"status": 405},
        {"headers": {"X-Test": ["two", "one"]}},
        {"forbidden": ["X-B", "X-A"]},
        {"body": "changed"},
    ],
)
def test_wrong_declaration_fails(replay, wrong):
    with pytest.raises(AssertionError, match="declared status 4.*got status 404"):
        replay(OTHER, ENTRY | {"behavior": ACTUAL | wrong})


def test_stale_declaration_fails(replay):
    with pytest.raises(AssertionError, match="stale deviation"):
        replay(OK, ENTRY)
    with pytest.raises(AssertionError, match="removed case"):
        replay(OK, ENTRY | {"id": "removed"})


def test_exact_declaration_prints_rule_differences_and_reason(replay, capsys):
    replay(OTHER, ENTRY)
    summary = capsys.readouterr().out
    for text in (
        "read",
        CASE["spec"],
        "status 404",
        "X-Test",
        "X-A, X-B",
        "missing",
        ENTRY["reason"],
    ):
        assert text in summary
    assert "\x1b" not in summary


@pytest.mark.parametrize(
    "change",
    [
        {"rule": "wrong"},
        {"reason": " "},
        {"reason": "two\nlines"},
        {"extra": True},
        {"behavior": {}},
        {"behavior": {"body": None}},
        {"behavior": {"writes": 1}},
        {"behavior": {"headers": {"X-Test": "one"}}},
    ],
)
def test_invalid_declaration_fails(replay, change):
    with pytest.raises(AssertionError):
        replay(OTHER, ENTRY | change)


def test_duplicate_declaration_fails(replay):
    with pytest.raises(AssertionError, match="duplicate deviation"):
        replay(OTHER, ENTRY, ENTRY)


@pytest.mark.parametrize(
    "extra", [{"writes": 1}, {"calls": 1}, {"capture": "tag"}, {"configuration": "unknown"}]
)
def test_declarations_cannot_waive_mandatory_checks(replay, extra):
    with pytest.raises(AssertionError):
        replay(OTHER, ENTRY, case=CASE | extra)


def test_comparisons():
    assert runner.matches_header("content-type", ["Text/Plain; charset=UTF-8"], "text/plain")
    assert runner.matches_header("vary", ["origin", "accept"], "Accept")
    assert runner.matches_header("allow", ["head, get", "OPTIONS"], "GET, HEAD, OPTIONS")
    assert not runner.matches_header("allow", ["GET, POST"], "GET")
    assert not runner.matches_header("etag", ['"a"', '"a"'], '"a"')
    assert runner.matches_body({"json": {"a": True, "b": 2}}, '{"b":2, "a":true}')
    assert not runner.matches_body({"json": {"a": True}}, '{"a":1}')
    assert not runner.matches_body("problem", '{"type":"about:blank","title":"429"}')


def test_head_reads_stray_bytes_to_eof():
    async def check():
        async def reply(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\nstray")
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        async with await asyncio.start_server(reply, "127.0.0.1", 0) as server:
            response = await runner.request(server.sockets[0].getsockname(), "HEAD", "/")
            assert response.body == "stray"

    asyncio.run(check())


@pytest.mark.parametrize(
    "raw",
    [
        b'{"version":1,"deviations":[]}',
        b'{"version":2,"deviations":[], "extra":0}',
        b'{"version":2,"deviations":[],"deviations":[]}',
        b'{"version":2,"deviations":[]}\r\n',
        b'{"version":2,"deviations":["\xc3\xa9"]}',
    ],
)
def test_invalid_suite_file_fails(tmp_path, raw):
    path = tmp_path / "deviations.json"
    path.write_bytes(raw)
    with pytest.raises(AssertionError):
        runner.load(path, "deviations")


def test_header_name_whitespace_is_stripped():
    async def check():
        async def reply(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 200 OK\r\nX-A : value\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        async with await asyncio.start_server(reply, "127.0.0.1", 0) as server:
            response = await runner.request(server.sockets[0].getsockname(), "GET", "/")
            assert runner.differences(CASE, response, {})["forbidden"] == ["X-A"]

    asyncio.run(check())
