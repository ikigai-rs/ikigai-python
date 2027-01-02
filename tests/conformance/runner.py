"""Replay ikigai-web v2 against two HTTP/1.1 listeners, independent of the adapter."""

import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).parent
CASES = HERE.parent / "vectors" / "cases.json"
LIST_FIELDS = {"allow", "accept-patch", "vary", "cache-control", "access-control-allow-methods"}


def unique_fields(pairs):
    fields = dict(pairs)
    assert len(fields) == len(pairs), "duplicate JSON field"
    return fields


def load(path, key):
    raw = path.read_bytes()
    assert raw.isascii() and b"\r" not in raw, f"{path} must be ASCII with LF line endings"
    doc = json.loads(raw, object_pairs_hook=unique_fields)
    assert doc.keys() == {"version", key}, f"invalid top-level fields in {path}"
    assert type(doc["version"]) is int and doc["version"] == 2, f"{path} must use version 2"
    assert isinstance(doc[key], list)
    return doc[key]


def strings(values):
    return isinstance(values, list) and all(isinstance(v, str) for v in values)


def declarations(entries):
    known = {}
    for entry in entries:
        assert entry.keys() == {"id", "rule", "behavior", "reason"}
        for key in ("id", "rule", "reason"):
            assert isinstance(entry[key], str) and entry[key].strip(), entry
        assert entry["reason"].splitlines() == [entry["reason"]], entry
        name, parts = entry["id"], entry["behavior"]
        assert name not in known, f"duplicate deviation for {name}"
        assert parts and parts.keys() <= {"status", "headers", "forbidden", "body"}, entry
        if "status" in parts:
            assert type(parts["status"]) is int and 100 <= parts["status"] <= 599
        if "headers" in parts:
            assert isinstance(parts["headers"], dict) and parts["headers"]
            assert all(k.strip() and strings(v) for k, v in parts["headers"].items())
        if "forbidden" in parts:
            assert parts["forbidden"] and strings(parts["forbidden"])
        if "body" in parts:
            assert isinstance(parts["body"], str)
        known[name] = entry
    return known


def describe(parts):
    words = []
    if "status" in parts:
        words.append(f"status {parts['status']}")
    for name, values in parts.get("headers", {}).items():
        listed = ", ".join(json.dumps(value) for value in values)
        words.append(f"{name} is {listed or 'missing'}")
    if "forbidden" in parts:
        words.append("forbidden headers present " + ", ".join(parts["forbidden"]))
    if "body" in parts:
        words.append("body " + json.dumps(parts["body"]))
    return ", ".join(words)


def outcome(actual, declared):
    if declared is None:
        if actual:
            return f"undeclared departure, got {describe(actual)}"
    elif not actual:
        return f"stale deviation, now passes despite declaring {describe(declared)}"
    elif actual != declared:
        return f"declared {describe(declared)}, got {describe(actual)}"
    return None


def expand(value, tags):
    for name, tag in tags.items():
        value = value.replace("${" + name + "}", tag)
    assert "${" not in value, f"unknown ETag in {value}"
    return value


@dataclass
class Response:
    status: int
    headers: dict[str, list[str]]
    body: str


async def request(address, method, path, headers=None, body=""):
    payload = body.encode()
    lines = [
        f"{method} {path} HTTP/1.1",
        f"Host: {address[0]}:{address[1]}",
        "Connection: close",
        f"Content-Length: {len(payload)}",
    ]
    lines.extend(f"{k}: {v}" for k, v in (headers or {}).items())
    async with asyncio.timeout(10):
        reader, writer = await asyncio.open_connection(*address)
        try:
            writer.write(("\r\n".join(lines) + "\r\n\r\n").encode() + payload)
            await writer.drain()
            # Read even bytes after HEAD that a conventional HTTP client would discard.
            head, data = (await reader.read()).split(b"\r\n\r\n", 1)
        finally:
            writer.close()
            await writer.wait_closed()
    status, *fields = head.decode().split("\r\n")
    received = {}
    for field in fields:
        name, value = field.split(":", 1)
        received.setdefault(name.strip().lower(), []).append(value.strip())
    assert "transfer-encoding" not in received, "expected an unchunked response"
    return Response(int(status.split()[1]), received, data.decode())


def matches_header(name, values, expected):
    if name == "content-type":
        return len(values) == 1 and values[0].split(";")[0].strip().lower() == expected.lower()
    if name in LIST_FIELDS:
        actual = {s.strip().lower() for v in values for s in v.split(",")}
        wanted = {s.strip().lower() for s in expected.split(",")}
        return wanted <= actual if name == "vary" else wanted == actual
    return values == [expected]


def matches_body(predicate, body):
    if isinstance(predicate, dict):
        assert len(predicate) == 1, f"expected a single body predicate, got {predicate}"
    match predicate:
        case "nonempty":
            return bool(body)
        case {"exact": text}:
            return body == text
        case {"line": text}:
            return body.strip() == text
        case {"contains": parts}:
            return all(part in body for part in parts)
        case "problem" | {"json": _}:
            try:
                value = json.loads(body)
            except ValueError:
                return False
            if predicate == "problem":
                return (
                    isinstance(value, dict)
                    and isinstance(value.get("type"), str)
                    and ":" in value["type"]
                    and isinstance(value.get("title"), str)
                    and any(c.isalpha() for c in value["title"])
                )
            # Python equality alone equates true with 1, even inside an object.
            return json.dumps(value, sort_keys=True) == json.dumps(
                predicate["json"], sort_keys=True
            )
        case _:
            raise ValueError(f"unknown body predicate {predicate}")


def differences(case, response, tags):
    parts = {}
    if response.status != case["status"]:
        parts["status"] = response.status
    for name, expected in case["required"].items():
        values = response.headers.get(name.lower(), [])
        if not matches_header(name.lower(), values, expand(expected, tags)):
            parts.setdefault("headers", {})[name] = values
    present = [name for name in case["forbidden"] if name.lower() in response.headers]
    if present:
        parts["forbidden"] = present
    if not matches_body(case["body"], response.body):
        parts["body"] = response.body
    return parts


async def run(address, cors_address, counters, deviations=HERE / "deviations.json"):
    cases = load(CASES, "cases")
    assert cases
    known = declarations(load(deviations, "deviations"))
    print(f"Declared deviations ({len(known)})")
    for name, entry in known.items():
        print(f"{name} ({entry['rule']}) {describe(entry['behavior'])}. {entry['reason']}")
    tags = {}
    seen = set()
    failures = []
    for case in cases:
        name = case["id"]
        assert name not in seen and name and case["spec"], name
        seen.add(name)
        assert case.keys() <= {
            "id",
            "spec",
            "request",
            "configuration",
            "required",
            "forbidden",
            "status",
            "body",
            "capture",
            "writes",
            "calls",
        }, name
        target = address
        if "configuration" in case:
            assert case["configuration"] == "cors", f"{name} has unknown configuration"
            target = cors_address
        req = case["request"].copy()
        req["headers"] = {k: expand(v, tags) for k, v in req["headers"].items()}
        response = await request(target, **req)
        actual = differences(case, response, tags)
        if "capture" in case:
            values = response.headers.get("etag", [])
            assert len(values) == 1 and re.fullmatch(r'"[!#-~]*"', values[0]), (
                f"{name} expected a strong ETag, got {values}"
            )
            assert case["capture"] not in tags
            tags[case["capture"]] = values[0]
        for key, count in zip(("writes", "calls"), counters(), strict=True):
            if key in case:
                assert case[key] == count, f"{name} expected {case[key]} {key}, got {count}"
        entry = known.pop(name, None)
        if entry:
            assert entry["rule"] == case["spec"], f"{name} has the wrong rule"
        problem = outcome(actual, entry["behavior"] if entry else None)
        if problem:
            failures.append(f"{name} ({case['spec']}) {problem}")
    failures.extend(f"{name} has a stale deviation for a removed case" for name in known)
    assert not failures, "\n".join(failures)


async def race(address):
    expected = "initial"
    for turn in range(100):
        path = f"/test/race?expected={expected}"
        values = (f"a{turn}", f"b{turn}")
        responses = await asyncio.gather(
            *(request(address, "PUT", path, {"Content-Type": "text/plain"}, v) for v in values)
        )
        statuses = [r.status for r in responses]
        assert sorted(statuses) == [200, 409], f"round {turn} got {statuses}"
        expected = values[statuses.index(200)]
        stored = await request(address, "GET", "/test/race")
        assert (stored.status, stored.body) == (200, expected), f"round {turn} got {stored}"
