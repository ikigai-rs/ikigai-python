# REST faces over the ikigai wire client

Three small web apps, one pattern: **a framework handler is a thin face over
`kernel.source(...)`**. The framework does HTTP (routing, parameter
validation, status codes); ikigai does resolution (naming, arguments,
caching, self-description). The demo endpoints are humble — hello / upper /
reverse — because the point is the wiring, not the endpoints.

| module | framework | the face it shows |
| --- | --- | --- |
| `litestar_app.py` | [Litestar](https://litestar.dev) | typed handlers — the signature is the contract, the closest Python analog to an ArgSpec |
| `falcon_app.py` | [Falcon](https://falcon.readthedocs.io) | the minimal end — bare ASGI resource classes, `get_param(required=True)` |
| `fasthtml_app.py` | [FastHTML](https://fastht.ml) | the hypermedia face — server-driven HTML + htmx, a form per endpoint, an HTML catalog |

Every app serves the same surface:

- `GET /hello/{who}` → resolves `urn:py:hello`
- `GET /upper?text=…` → resolves `urn:py:upper`
- `GET /reverse?text=…` → resolves `urn:py:reverse`
- `GET /catalog` → `kernel.entries()` as JSON (HTML in FastHTML) — the app
  *discovers* what it can reach instead of hard-coding it
- a typed wire error picks its HTTP status (the wire v7 payoff, shared as
  `examples.error_status`): `DeniedError` → **403**, `NotFoundError` →
  **404**, `ConflictError` (wire v8: the thing's current state refuses the
  request) → **409**, `MissingArgumentError`/`InvalidArgumentError` → **400**,
  `UnavailableError` → **503**, `TimeoutError` → **504**, `RetryAfterError` →
  **429** with `Retry-After` (seconds, rounded up, never 0), `OverBudgetError` →
  **422**, `RefusedError` → **502**, `UnsupportedError` → **405** (names a verb)
  or **501**, `UnresolvedError` → **404**, anything else (a handler fault,
  `DepthExceededError`) → **500** — each carrying the endpoint's own message; a `ConnectionLost` → **503** ("is the peer
  running?")

`examples/endpoints.py` is the endpoint set they resolve: three
`@endpoint`-decorated pure functions, `cacheable=True`, ArgSpecs declared.

## Setup

```sh
pip install -e '.[dev,examples]'
```

Each app reads the kernel socket path from `IKIGAI_SOCKET`, defaulting to
`ikigai.client.default_socket_path()` — the Rust CLI's per-user socket.

## Run mode 1: direct (pure Python, no Rust)

Point an app straight at a served Python space:

```sh
python -m examples.endpoints /tmp/py-examples.sock &
IKIGAI_SOCKET=/tmp/py-examples.sock uvicorn examples.litestar_app:app
# …or examples.falcon_app:app, or examples.fasthtml_app:app
curl localhost:8000/hello/Ada          # Hello, Ada!
curl 'localhost:8000/upper?text=roc'   # ROC   (X-Ikigai-Cache: MISS every time)
curl localhost:8000/catalog
```

There is no cache in this mode: the Python peer computes every request and
`X-Ikigai-Cache` stays `MISS` (`cacheable=True` only *marks* the result).

## Run mode 2: through the kernel (the same call, plus caching)

Put a Rust kernel in the middle and let IT own the topology — the REST call
then traverses **Python app → Rust kernel → mount → Python peer**. The kernel
never caches a mounted answer (ikigai-cli 0.1.64 onward); the peer's own cache
still serves the pure results:

```sh
python -m examples.endpoints /tmp/py-examples.sock &
ikigai serve /tmp/kernel.sock --prefer urn:py:=/tmp/py-examples.sock &
IKIGAI_SOCKET=/tmp/kernel.sock uvicorn examples.litestar_app:app
curl -i 'localhost:8000/upper?text=roc'   # X-Ikigai-Cache: MISS
curl -i 'localhost:8000/upper?text=roc'   # X-Ikigai-Cache: MISS — a mounting kernel does not cache
```

Nothing in the app changed — same code, same IRIs; only `IKIGAI_SOCKET`
moved. `/catalog` now lists the kernel's whole space (`urn:iki:fn:*`,
`urn:kernel:*`, …) with the `urn:py:*` entries composed in. The Litestar app
surfaces the cache verdict as an `X-Ikigai-Cache` response header (Falcon
too); the FastHTML app prints it in each result fragment.

### Falcon HTTP response changes

Falcon negotiates the offered media type: `/hello/Ada` now returns 406 for
`Accept: application/json` or `text/html`, and `/catalog` returns 406 for
`Accept: text/plain` or `text/html`. These requests previously returned 200.
A JSON rate-limit error description now starts with `retry after 1500 ms: `
when the retry interval is 1500 ms. Kernel errors with no Accept or `*/*`
continue to use JSON. The conformance adapter uses plain text for the shared
`rate-limit` and `unreadable` cases, which explicitly require it.

## Connection lifecycle

Each app opens **one** wire connection at startup (Litestar `lifespan`,
Falcon lifespan middleware, FastHTML lifespan) and closes it at shutdown —
never per request. A single `ikigai.aio.AsyncClient` serializes concurrent
requests internally (the wire is strictly call/reply per connection); that is
a deliberate simplification at example scale — a pool would be the next step,
not a different pattern.

## The other direction: a stateful family (`tictactoe_store.py`)

The apps above are faces OVER the client. `tictactoe_store.py` is the
opposite: Python serving a resource for a Rust host to mount — the ikigai
book's tic-tac-toe atom, `urn:iki:tutorial:ttt:stored:{x}:{y}`, one templated
family answering Source, Sink and Delete over in-memory state (see "Families
and verbs" in the top-level README). It needs no extras:

```sh
python -m examples.tictactoe_store /tmp/ttt.sock
ikigai --override urn:iki:tutorial:ttt:stored:=/tmp/ttt.sock \
    -c 'sink urn:iki:tutorial:ttt:stored:1:1 X' \
    -c 'source urn:iki:tutorial:ttt:stored:1:1'
```

`tests/test_tictactoe_store.py` pins its contract against the Rust original's
messages; `tests/test_integration.py` drives it through the installed host.

## The board, rendered in Python (`tictactoe_app.py`)

`tictactoe_app.py` puts the two directions together: a standard-library web
app that renders the book's tic-tac-toe board from `ttt-host`'s resources
over IPC, with the game's state optionally in `tictactoe_store.py` under the
host. It needs no extras. See "Tic-tac-toe, all in Python except the middle"
in the top-level README for the three commands and the two limits;
`tests/test_tictactoe_app.py` checks its output byte-for-byte against the
host's own views, which are ikigai-fn templates the app fills itself, and
runs the template language's cases from `tests/ttt_template_cases.txt` — the
tutorial README's `template-cases` block, verbatim, compared byte for byte with
the Rust and Deno copies (copy a new block over it; never edit it by hand).
`static/` holds the vendored htmx 2.0.4 (0BSD), `conflict.js` (tutorial commit
`2721fc6`: it swaps a refused move, a 409, into the status region) and the stylesheets, as
ikigai-tutorial commit `89677bc` (the `ttt-host` build the parity tests ran
against; unchanged since `4d9440a`) has them; the test pins their digests. Re-vendor
with `git show <commit>:<path>` from the commit a new host is built from,
never from a working tree.

## Tests

`tests/test_examples_*.py` smoke-test each app with its framework's own test
client against an in-process `ikigai.serve` space on a temp socket — the
whole stack (HTTP → handler → wire → served space) is pure Python, so it
runs on CI with no Rust binary. The tests skip themselves when the
`examples` extras are not installed.
