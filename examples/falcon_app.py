"""Falcon face: bare ASGI resource classes over the ikigai wire client.

The pattern to notice: Falcon adds almost nothing between HTTP and the wire —
a resource class per route, ``req.get_param(..., required=True)`` as the whole
input contract (Falcon 400s a missing param), and the responder body is one
``kernel.source(...)``. Lifecycle is ASGI lifespan via middleware; error
mapping is ``add_error_handler`` (wire errors become the status of `examples.error_status`).

Run (direct, no Rust needed)::

    python -m examples.endpoints /tmp/py-examples.sock &
    IKIGAI_SOCKET=/tmp/py-examples.sock uvicorn examples.falcon_app:app
"""

from __future__ import annotations

import json
import os

import falcon
import falcon.asgi

from examples import error_status, retry_after_header
from examples.falcon_http import Resource, SecurityHeaders, send_error, send_read
from ikigai import ConnectionLost, EndpointError, aio, default_socket_path


def socket_path() -> str:
    return os.environ.get("IKIGAI_SOCKET") or str(default_socket_path())


class KernelConnection:
    """ASGI lifespan middleware: one connection for the app's lifetime."""

    def __init__(self):
        self.kernel = None

    async def process_startup(self, scope, event):
        self.kernel = await aio.connect(socket_path())

    async def process_shutdown(self, scope, event):
        if self.kernel is not None:
            await self.kernel.close()


def send_rep(req, resp, rep):
    send_read(req, resp, {rep.base_media_type: rep.data})
    if resp.data is not None:
        resp.content_type = rep.media_type
    resp.set_header("X-Ikigai-Cache", rep.cache_status.name)


class HelloResource(Resource):
    def __init__(self, conn: KernelConnection):
        self._conn = conn

    async def on_get(self, req, resp, who):
        send_rep(req, resp, await self._conn.kernel.source("urn:py:hello", who=who))

    on_head = on_get


class SourceResource(Resource):
    """One class serves both /upper and /reverse: the route only decides
    which resource IRI the ``text`` param is resolved against."""

    def __init__(self, conn: KernelConnection, iri: str):
        self._conn = conn
        self._iri = iri

    async def on_get(self, req, resp):
        text = req.get_param("text", required=True)  # Falcon 400s when absent
        send_rep(req, resp, await self._conn.kernel.source(self._iri, text=text))

    on_head = on_get


class CatalogResource(Resource):
    def __init__(self, conn: KernelConnection):
        self._conn = conn

    async def on_get(self, req, resp):
        entries = await self._conn.kernel.entries() or []
        data = json.dumps(
            [{"pattern": e.pattern, "endpoint": e.endpoint, "origin": e.origin} for e in entries]
        )
        send_read(req, resp, {falcon.MEDIA_JSON: data.encode()})

    on_head = on_get


async def endpoint_error(req, resp, exc: EndpointError, params, default_face="application/json"):
    # The typed taxonomy picks the status (wire v8): Denied→403, NotFound→404,
    # the rest per `examples.error_status` (Timeout→504, RetryAfter→429, Endpoint→500, …).
    resp.set_headers(retry_after_header(exc))
    send_error(req, resp, error_status(exc), exc.display(), default_face)


async def connection_lost(req, resp, exc: ConnectionLost, params):
    raise falcon.HTTPServiceUnavailable(description=f"{exc} — is the peer running?")


def http_app(middleware, default_error_face="application/json") -> falcon.asgi.App:
    async def handle_endpoint_error(req, resp, exc, params):
        await endpoint_error(req, resp, exc, params, default_error_face)

    app = falcon.asgi.App(middleware=[middleware, SecurityHeaders()])
    app.add_error_handler(EndpointError, handle_endpoint_error)
    app.add_error_handler(ConnectionLost, connection_lost)
    return app


def create_app() -> falcon.asgi.App:
    conn = KernelConnection()
    app = http_app(conn)
    app.add_route("/hello/{who}", HelloResource(conn))
    app.add_route("/upper", SourceResource(conn, "urn:py:upper"))
    app.add_route("/reverse", SourceResource(conn, "urn:py:reverse"))
    app.add_route("/catalog", CatalogResource(conn))
    return app


app = create_app()
