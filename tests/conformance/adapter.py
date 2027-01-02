"""Public, in-memory resources for the Falcon example's two loopback listeners."""

import asyncio
import json
import socket
from contextlib import asynccontextmanager

import uvicorn

from examples.falcon_app import http_app
from examples.falcon_http import (
    Resource,
    merge_patch,
    preconditions,
    refuse,
    select,
    send_error,
    send_read,
    validator,
)
from ikigai import RetryAfterError
from ikigai.range import parse_range

TEXT = "text/plain"
JSON = "application/json"
TRIPLES = "application/n-triples"
MERGE = "application/merge-patch+json"
BODY_LIMIT = 1024 * 1024


async def read_body(req, resp):
    chunks = []
    size = 0
    while True:
        chunk = await req.stream.read(min(65536, BODY_LIMIT + 1 - size))
        if not chunk:
            return b"".join(chunks)
        size += len(chunk)
        if size > BODY_LIMIT:
            refuse(resp, 413, f"Request body exceeds the {BODY_LIMIT} byte limit.")
            return None
        chunks.append(chunk)


def check_depth(data):
    depth = 0
    quoted = escaped = False
    for byte in data:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > 64:
                return False
        elif byte in (93, 125):
            depth -= 1
    return True


def reject_constant(value):
    raise ValueError("Invalid JSON constant")


class Policy:
    def __init__(self, cors):
        self.cors = cors

    async def process_request(self, req, resp):
        req.context.body = await read_body(req, resp)
        if req.context.body is None:
            resp.complete = True

    async def process_resource(self, req, resp, resource, params):
        if req.method in ("GET", "HEAD", "OPTIONS"):
            return
        origin = req.get_header("Origin")
        site = req.get_header("Sec-Fetch-Site")
        if origin is not None:
            allowed = origin == "https://door.example"
        elif site is not None:
            allowed = site in ("same-origin", "none")
        else:
            allowed = not req.get_header("Cookie") and not req.get_header("Authorization")
        if not allowed:
            refuse(resp, 403, "This origin cannot write to the resource.")
            resp.complete = True

    async def process_response(self, req, resp, resource, req_succeeded):
        if not self.cors:
            return
        resp.append_header("Vary", "Origin")
        if req.get_header("Origin") == "https://app.example":
            resp.set_header("Access-Control-Allow-Origin", "https://app.example")
            if (
                resource
                and req.method == "OPTIONS"
                and req.get_header("Access-Control-Request-Method")
            ):
                resp.set_header("Access-Control-Allow-Methods", resource.methods())


class Readable(Resource):
    async def on_get(self, req, resp):
        resp.set_header("Cache-Control", "no-store")
        send_read(req, resp, self.faces())

    async def on_head(self, req, resp):
        await self.on_get(req, resp)


class Faces(Readable):
    async def on_get(self, req, resp):
        resp.set_header("Cache-Control", "public, no-cache")
        send_read(
            req,
            resp,
            {
                TEXT: b"one",
                JSON: b'{"value":"one"}',
                "text/turtle": b'<urn:s> <urn:p> "one" .',
            },
        )


class RangeResource(Readable):
    data = b"0123456789abcdefghijklmnopqrstuvwxyz"

    async def on_get(self, req, resp):
        send_read(req, resp, {TEXT: self.data})
        resp.set_header("Accept-Ranges", "bytes")
        field = req.get_header("Range")
        if req.method != "GET" or not field or resp.data is None:
            return
        if req.get_header("If-Range") not in (None, resp.get_header("ETag")):
            return
        size = len(self.data)
        try:
            interval = parse_range(field).resolve(size)
        except ValueError:
            return  # Ignore malformed and multipart ranges.
        if interval is None:
            resp.data = None
            refuse(resp, 416, "The requested range is outside the resource.")
            resp.set_header("Content-Range", f"bytes */{size}")
        else:
            first, last = interval
            resp.status = 206
            resp.set_header("Content-Range", f"bytes {first}-{last}/{size}")
            resp.data = self.data[first : last + 1]


class Limited(Readable):
    async def on_get(self, req, resp):
        raise RetryAfterError(1500, "quota reached")


class Race(Readable):
    def __init__(self):
        self.value = b"initial"
        self.lock = asyncio.Lock()

    def faces(self):
        return {TEXT: self.value}

    async def on_put(self, req, resp):
        expected = req.get_param("expected", required=True).encode()
        body = req.context.body
        async with self.lock:
            if not preconditions(req, resp, validator(TEXT, self.value)):
                return
            if self.value != expected:
                refuse(resp, 409, "The value changed. Read it again before retrying.")
                return
            self.value = body
            resp.content_type = TEXT
            resp.data = self.value


class Document(Readable):
    patch_type = MERGE

    def __init__(self):
        self.value = {"value": "one", "keep": True}
        self.writes = 0

    def faces(self, value=...):
        if value is ...:
            value = self.value
        data = json.dumps(value, separators=(",", ":"), allow_nan=False).encode()
        views = {JSON: data}
        if isinstance(value, dict) and isinstance(value.get("value"), str):
            views[TEXT] = value["value"].encode()
        return views

    def write(self, value, faces):
        self.value = value
        self.writes += 1
        return faces[JSON]

    async def on_put(self, req, resp):
        patch = req.method == "PATCH"
        if (req.content_type or "").partition(";")[0].strip().lower() != (MERGE if patch else JSON):
            resp.set_header("Accept-Patch", MERGE)
            refuse(
                resp, 415, "Use application/merge-patch+json for PATCH or application/json for PUT."
            )
            return
        body = req.context.body
        try:
            if not check_depth(body):
                raise ValueError("JSON is too deeply nested")
            value = json.loads(body, parse_constant=reject_constant)
            value = merge_patch(self.value, value) if patch else value
            new_faces = self.faces(value)
        except (ValueError, UnicodeError, RecursionError):
            refuse(resp, 400, "Send a valid JSON document.")
            return
        # No suspension between selecting the current view and committing the write.
        views = self.faces()
        selected = select(req, resp, views)
        if selected is None or not preconditions(req, resp, validator(selected, views[selected])):
            return
        resp.content_type = JSON
        resp.data = self.write(value, new_faces)

    on_post = on_patch = on_put


class Graph(Readable):
    data = b""

    def faces(self):
        return {TRIPLES: self.data}

    async def on_put(self, req, resp):
        if (req.content_type or "").partition(";")[0].strip().lower() != TRIPLES:
            refuse(resp, 415, "Use application/n-triples to replace the graph.")
            return
        body = req.context.body
        if not preconditions(req, resp, validator(TRIPLES, self.data)):
            return
        self.data = body
        resp.content_type = TRIPLES
        resp.data = self.data

    on_post = on_put

    async def on_patch(self, req, resp):
        refuse(resp, 415, "Use PUT to replace the graph with N-Triples.")


class Send(Resource):
    calls = 0

    def invoke(self, method):
        self.calls += 1
        if method not in ("POST", "PUT"):
            raise AssertionError("The write-only endpoint received a read.")
        return "sent"

    async def on_post(self, req, resp):
        if req.if_match:
            send_error(
                req,
                resp,
                412,
                "This resource cannot be read, so If-Match cannot be checked.",
                default_face="text/plain",
            )
            return
        resp.content_type = TEXT
        resp.text = self.invoke(req.method)

    on_put = on_post


def app(document, send, cors):
    app = http_app(Policy(cors), default_error_face="text/plain")
    app.add_route("/test/range", RangeResource())
    app.add_route("/test/race", Race())
    app.add_route("/test/faces", Faces())
    app.add_route("/test/json", document)
    app.add_route("/test/graph", Graph())
    app.add_route("/test/limited", Limited())
    app.add_route("/test/send", send)
    return app


@asynccontextmanager
async def listener(application):
    config = uvicorn.Config(application, http="h11", ws="none", lifespan="off", log_level="error")
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("The HTTP server stopped before startup.")
                    await asyncio.sleep(0.01)
            yield sock.getsockname()
        finally:
            server.should_exit = True
            await task
