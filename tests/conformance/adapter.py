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


class Policy:
    def __init__(self, cors):
        self.cors = cors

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
        body = await req.stream.read()
        async with self.lock:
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

    def faces(self):
        data = json.dumps(self.value, separators=(",", ":")).encode()
        views = {JSON: data}
        if isinstance(self.value, dict) and isinstance(self.value.get("value"), str):
            views[TEXT] = self.value["value"].encode()
        return views

    def write(self, value):
        self.writes += 1
        self.value = value
        return self.faces()[JSON]

    async def on_put(self, req, resp):
        patch = req.method == "PATCH"
        if (req.content_type or "").partition(";")[0].lower() != (MERGE if patch else JSON):
            resp.set_header("Accept-Patch", MERGE)
            refuse(
                resp, 415, "Use application/merge-patch+json for PATCH or application/json for PUT."
            )
            return
        try:
            value = json.loads(await req.stream.read())
        except ValueError:
            refuse(resp, 400, "Send a valid JSON document.")
            return
        # No suspension between selecting the current view and committing the write.
        views = self.faces()
        selected = select(req, resp, views)
        if selected is None or not preconditions(req, resp, validator(selected, views[selected])):
            return
        resp.content_type = JSON
        resp.data = self.write(merge_patch(self.value, value) if patch else value)

    on_post = on_patch = on_put


class Graph(Readable):
    data = b""

    def faces(self):
        return {TRIPLES: self.data}

    async def on_put(self, req, resp):
        self.data = await req.stream.read()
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
                req, resp, 412, "This resource cannot be read, so If-Match cannot be checked."
            )
            return
        resp.content_type = TEXT
        resp.text = self.invoke(req.method)

    on_put = on_post


def app(document, send, cors):
    app = http_app(Policy(cors))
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
