# ikigai-python

A **pure-Python** client and servable peer for the
[ikigai](https://github.com/ikigai-rs) wire protocol over Unix domain sockets,
with **one** runtime dependency, [`blake3`](https://pypi.org/project/blake3/)
(see [Install](#install) for why), and an optional **QUIC** client for a
remote door (the `quic` extra, see [QUIC](#quic-a-remote-door)).
This is **L0** of the polyglot ladder: zero Rust, zero core changes — a Python
process can *drive* a running ikigai kernel, and a Python process can *be*
resources that a Rust host mounts.

A binding = client + servable peer space; the module mechanism IS
mount-over-wire.

Wire protocol version: **9** (`ikigai.PROTOCOL_VERSION`), backward
compatible down to **7** (`ikigai.MIN_PROTOCOL_VERSION`): the connection
opens with a version hello each way — REQUIRED since v7 (the pre-v6
tolerances are gone) — and failures cross the wire **typed** (see the
wire-protocol notes below). v9 adds `IssueWith` and five typed errors (see
[the v9 release notes](#release-notes-wire-v9-issuewith-ledger-1914-1546));
v8 added `Conflict`. A v7 host (ikigai-cli 0.1.29 and earlier) still talks
to this package in both directions. A v6 peer still fails cleanly: the hello itself names both
versions.

## Install

The distribution is named `ikigai-python`. The import stays `import ikigai`.
`pip install ikigai` installs a different project from PyPI. This package is not
on PyPI yet. Run one of these commands from the root of this checkout:

```sh
python -m pip install .          # base client (blake3)
python -m pip install '.[quic]'  # base client plus QUIC (aioquic and cryptography)
```

If you installed an older version from a checkout or Git URL, run
`python -m pip uninstall ikigai` **before** installing the renamed distribution.
Installing `ikigai-python` alongside it leaves two distributions that both
provide the `ikigai` import package.

To check the active environment, run `python -m pip show ikigai ikigai-python`.
After upgrading, expect `Name: ikigai-python` and a warning that `ikigai` was
not found. If both names appear, uninstall the old one and reinstall the
renamed one using the checkout command above to restore any shared files.

**No longer stdlib-only.** The codec and transport still are
(socket/asyncio/struct), but since core 0.1.91 a served door names each verb's
contract by its CONTENT: `urn:ikigai:contract:{id}:{verb}:b3:{hex}`, a BLAKE3
digest of core's canonical form, so identical contracts share one node and
different ones never merge. `hashlib` has no BLAKE3, and the IRI is
only worth emitting if it is byte-for-byte the one a Rust kernel computes for the
same contract, so this package depends on
[`blake3`](https://github.com/oconnor663/blake3-py), the reference binding (by a
BLAKE3 co-designer, over the same Rust crate core hashes with), pinned
`>=1.0,<2`. It ships wheels for every Python this package supports, so installing
needs no Rust toolchain.

Dev setup: `pip install -e '.[dev,examples,quic]'`, then `just gates` (or
`scripts/gates.sh`), which runs `ruff check .`, `ruff format --check .`,
`pytest`, and finally the packaging gate — `python -m build` (sdist + wheel)
then `twine check` on both, which is what renders this README the way PyPI
will. It never uploads: publishing is Brian's. The integration tests drive the
real `ikigai` binary and skip themselves when it is not on `PATH`.

### You also need a host, and it must be recent enough

This package only speaks to a running kernel; it binds nothing itself. Every
example below names resources in the **`urn:iki:`** namespace, which the Rust
host adopted in **`ikigai-cli` 0.1.18**. So:

> **Requires `ikigai-cli` >= 0.1.18.** Nothing mechanical checks this — Python
> packaging cannot express a floor on a Rust binary — so it is stated here
> instead. On an older host every example in this README fails with
> `no endpoint resolved for urn:iki:fn:toUpper`, and *that message is the only
> symptom*: the name is simply unknown there. Older hosts used `urn:fn:`.

```sh
cargo install ikigai-cli --locked     # NOT `cargo install ikigai` — that is an
                                      # unrelated crate by another author; ours
                                      # publishes as `ikigai-cli` and installs a
                                      # binary named `ikigai`.
ikigai -c 'source urn:iki:fn:toUpper in="hi"'    # HI  ⇒ your host is new enough
```

0.1.18 also aliases the old spelling, so `urn:fn:toUpper` still resolves there
— but the alias **canonicalizes before anything observes the name**. A request
for `urn:fn:nope` comes back as `no endpoint resolved for urn:iki:fn:nope`, and
trace events report `urn:iki:fn:toUpper` whichever spelling you sent. Code that
matches on returned IRIs must expect the canonical form.

## Client (the notebook front door)

```python
import ikigai

k = ikigai.connect()          # default socket path, same as the Rust CLI
rep = k.source("urn:iki:fn:toUpper", **{"in": "hi"})
rep.text                      # "HI"
rep.media_type                # "text/plain;charset=utf-8"
rep.cache_status              # how the server's cache answered (HIT/MISS/UNCACHEABLE)
k.sink("urn:file:notes.txt", "content goes as the `content` arg")
k.exists("urn:file:notes.txt")  # "true" — the file the sink just wrote
# NB exists still routes through the endpoint, so a function endpoint wants its
# required args: k.exists("urn:iki:fn:toUpper", **{"in": "hi"})
k.meta("urn:iki:fn:toUpper")      # self-description, text/turtle by default
k.describe("urn:iki:fn:toUpper")  # the JSON Meta face, parsed — ArgSpecs and all
k.entries()                   # the catalog: [SpaceEntry(pattern, endpoint, origin)]
k.children("urn:file:talks")  # a directory's child IRIs: ["urn:file:talks/a.md", …]
k.is_cached("urn:iki:fn:toUpper", **{"in": "hi"})
k.source_traced("urn:iki:fn:toUpper", **{"in": "hi"})   # (rep, [TraceEvent…])
k.close()                     # or use it as a context manager
```

`children(container)` is `source(container, as="text/uri-list")` read as a list of IRIs,
the listing face ikigai-fs gives a `urn:file:` directory (named without a trailing `/`).
`ikigai.resources.KernelResources(k)` puts `get(iri) -> bytes | None` and
`list(container) -> [iri, …]` over a client, the shape lectern's `KernelSource` reads a
deck through, so lectern can render a deck the kernel serves. It asks for a `urn:file:` IRI
in ikigai-fs's canonical percent-encoding (`q&a.md` as `q%26a.md`). Absent is `None`, and so
is a container; a denial is a `DeniedError` naming the IRI. ikigai-python never imports
lectern.

Notes:

- `in` is a Python keyword, so pass it as `**{"in": ...}` (or name your own
  endpoint arguments something friendlier).
- `connect(capability=ikigai.Capability.scoped([...]))` sends requests as
  `Call::IssueAs` under that capability; the server clamps it to the
  principal the channel authenticated.
- Errors surface **typed** (wire v7): the server's failure crosses with its
  taxonomy intact and is raised as the matching subclass of
  `ikigai.EndpointError` — `UnresolvedError`, `MissingArgumentError`,
  `InvalidArgumentError` (with `.name`/`.detail`), `DeniedError`,
  `NotFoundError`, `ikigai.TimeoutError` (also a `builtins.TimeoutError`),
  `UnavailableError`, and `ConflictError` (wire v8: the thing exists and its
  current state refuses the request — permanent, an HTTP 409; a v7 server
  sends the same failure as a plain `EndpointError("conflict: …")`).
  `.message` (and `str(e)`) is the endpoint's own message, bare, because
  that is what the wire carries; `.display()` renders the error the way the
  Rust kernel's `Display` does (`denied: …`, `not found: …`,
  `endpoint error: …`), for a person to read. `.transient`
  is `True` only for Timeout/Unavailable (re-issuing may succeed — what
  retry/failover logic gates on). A plain `except ikigai.EndpointError`
  still catches everything. A dead socket raises `ikigai.ConnectionLost`; a
  hung server trips the read deadline (default 300 s — long resolutions are
  silent, so silence is not proof of death; same rationale as the Rust
  client).

`ikigai.aio` exposes the same surface as `async` methods over asyncio
streams, sharing the same codec:

```python
from ikigai import aio

k = await aio.connect()
rep = await k.source("urn:iki:fn:toUpper", **{"in": "hi"})
await k.close()
```

For web apps, `aio.lifespan(path)` packages the connect/publish/close cycle
as an ASGI-style lifespan — one kernel connection for the app's lifetime,
published on `app.state.kernel`. It is usable directly by Litestar
(`lifespan=[aio.lifespan(path)]`) and adapts in one line for
FastHTML/Starlette and Falcon; the docstring carries a snippet per
framework.

## QUIC: a remote door

`ikigai.quic` speaks to a door across the network the way ikigai-cli's
`ikigai-quic` does: QUIC with mutually pinned certificates, no CA. It is an
optional `quic` extra of the `ikigai-python` distribution
(install it from the checkout with `python -m pip install '.[quic]'`, which pulls
[aioquic](https://github.com/aiortc/aioquic) `>=1.2,<2`); nothing else in the
package imports it, so the socket client above never needs it. No Rust
toolchain is needed on this side.

```python
from ikigai import quic

with quic.connect("quic://door.example:4434", cert_dir="~/.ikigai/layers-client/me") as k:
    k.server_version                       # 8 (or 7 against an older door)
    k.fingerprint                          # this certificate's id, as the door enrolls it
    k.source("urn:layers:me", **{"as": "application/json"}).text
```

The client is the same surface as `ikigai.Client` (it is one: the five verbs,
`describe`, `entries`, `is_cached`, `source_traced`, typed errors), and
`quic.connect_async(...)` is the awaitable twin of `ikigai.aio`.

- **The cert dir** is the layout `ikigai cert generate --dir DIR` writes:
  `server.crt` (the door's certificate, to pin), `client.crt` and `client.key`
  (this client's identity). A `server.key` there is never read.
  `quic.CertSet.from_dir(DIR, server_cert=…, client_cert=…, client_key=…)`
  replaces single files, as the cli's `--server-cert` and friends do.
- **The wire** is the socket's codec with different framing: one
  bidirectional stream per call, carrying the postcard `Call` and `Reply`
  each ended by the stream's FIN, with no length header and no hello. The
  ALPN id is the version: the client offers `ikigai/8` then `ikigai/7`, and
  refuses a door that negotiates neither.
- **Trust.** The server's leaf certificate must equal `server.crt` byte for
  byte (no chain is built, no host name checked; the TLS name sent is
  `ikigai`, as the Rust client's). The check runs as the handshake completes,
  before any call, so an unpinned server hears nothing. The door pins the
  client's certificate the same way and then maps its fingerprint
  (`quic.fingerprint`: lowercase hex SHA-256 of the DER) to a grant.
- **Every refusal names its cause**: `quic.PinMismatchError` (not the pinned
  door; both fingerprints named), `quic.ClientRefusedError` (the door's TLS
  refused this certificate: not in its trust list), `quic.NotEnrolledError`
  (the door trusts it but holds no grant for it; `.fingerprint` is what its
  operator enrolls — this one arrives at the first call, since TLS 1.3 lets
  the client finish before the door has judged it), `quic.CertSetError` (a
  file missing or unusable on this side, named), `ProtocolError` (no common
  wire version) and `ikigai.ConnectionLost` (unreachable, or silent past a
  deadline).
- **Liveness and deadlines** are the Rust client's: a ping every 5 s, a dead
  door found within 15 s, while a call may stay silent for its own deadline
  (`timeout`, 300 s; 30 s for `meta`/`entries`). A connection the door ended
  (doors bound connection age) is redialed at the next call. A read whose
  reply was lost in that moment is sent again; a `sink` or `delete` never is,
  and raises `ConnectionLost` for its caller to decide.

The Rust interop suite (`tests/test_quic_interop.py`) starts a scratch
`ikigai serve quic://127.0.0.1:0` with a scratch cert set and drives it with
this client, including both refusals; CI runs it against ikigai-cli built
with its `quic` feature.

## Serve (the peer-module seed)

```python
from ikigai import serve, endpoint

@endpoint("urn:py:hello", summary="Greet someone")
def hello(who: str, greeting: str = "Hello") -> str:
    return f"{greeting}, {who}!"

serve([hello], "/tmp/py.sock")   # blocks; speaks the wire protocol
```

**The contract shape of core 0.1.105.** `ArgSpec` also takes `needs=[…]` (inputs that must
be given with this one), `list="comma"` (one argument carrying a list; repeats are joined,
`one_of` applies per item), `values={…}` (value notes), `examples=[…]` and `one_of=[]` (an
enumeration that accepts nothing). `endpoint(...)` and each family verb take
`groups=[InputGroup.exactly_one("a", "b", pipe="a")]`, `arguments={"open": "…"}` or
`{"envelope": "content"}`, and `output_from="origin"` or an input name. A served call breaks
a group, a dependency or an envelope rule and is refused with `InvalidArgument` before the
handler runs; `ikigai.check.check` is the whole pre-flight, pinned to core's
`validation_vectors.json`. A contract using any of these is digested under
`ikigai:contract:v2`; every other keeps its v1 digest.

**The signature is the contract.** With no `args=` list the ArgSpecs are
derived from the function signature:

- `who: str` → required, `xsd:string`; `greeting: str = "Hello"` → optional
  with that default. `int` → `xsd:integer`, `float` → `xsd:double`, `bool` →
  `xsd:boolean`, `bytes` → accepted with no class (raw bytes).
- Incoming wire text is **coerced back to the annotated type** before the
  handler runs (`times="3"` arrives as `int` 3, `loud="true"` as `True` —
  the REPL's `true`/`false` convention); a value that will not coerce is an
  endpoint error, not a handler crash.
- `typing.Literal["fast", "slow"]` → `one_of` (enforced at invocation).
- `Optional[T]` / `T | None` → optional; absent without a default, the
  handler receives `None`.
- `Annotated[str, "the name to greet"]` → the per-argument summary.
- A trailing underscore maps a reserved word onto the wire: `def rev(in_:
  str)` declares and receives the argument `in` (PEP 8's own convention) —
  no `**kwargs` workaround needed.
- Unannotated parameters are accepted with no class — gradual typing,
  gradually rewarded; annotations are never *required*.

An explicit `args=` list of spec dicts still works unchanged and wins
wholesale over the signature (no merging; handlers then receive the wire
text uncoerced, exactly as before). A name mismatch between the explicit
list and the signature raises at decoration time.

Then from a Rust host:

```sh
ikigai --mount urn:py:=/tmp/py.sock -c 'source urn:py:hello who=Ada'
# Hello, Ada!
ikigai --mount urn:py:=/tmp/py.sock -c list
# urn:py:hello  → hello   [/tmp/py.sock]
```

Or run the packaged demo: `python -m ikigai.demo [socket-path]`.

What a served endpoint gets for free, because its describe face is real:

- **Named-arg routing**: the host engine fetches the JSON Meta face and
  routes `who=Ada` by the declared ArgSpecs — names, `required`/optional,
  `class` (XSD datatype or rdfs:Class IRI), `default`, `one_of`.
- **Catalog membership**: `list` on the host shows the Python endpoints with
  their mount origin.
- **Cacheability, stated honestly**: declare `cacheable=True` on a pure
  function and the representation crosses the wire with `Expiry::Never`. A
  Rust host that MOUNTS this peer still holds every mounted read as
  `Expiry::Always` (ikigai-cli 0.1.64 onward, `as_held_here`): this peer could change
  an answer without the host hearing of it, so the host never answers HIT for
  it and each read is a round trip (this peer keeps no cache; `IsCached`
  answers false).
- **Tracing**: a traced resolution through the mount gets a span for the
  Python invocation stitched into the host's execution tree.
- Meta faces: `text/turtle` (default — skolemized `ik:` graph, no blank
  nodes), `text/plain`, `application/json`. The turtle face is
  `ikigai_vocab::to_turtle` byte for byte: each verb's `ik:Action` node is its
  content-addressed contract IRI and owns its inputs under that IRI.
  `tests/test_contract.py` pins it against core's own shared vectors,
  `tests/vectors/contract_vectors.json`: a verbatim copy of ikigai-vocab's
  `tests/vectors/contract_vectors.json`, which carries this face's doors and
  ikigai-deno's. To pick up new vectors, copy that file again, unedited.
- **HTML escaping and URL rules**: `ikigai.html` mirrors `ikigai_fn::html`
  (stdlib only): `html_text` and `attr` (element text and quoted attributes; a C0
  control other than tab/LF/CR becomes U+FFFD), `url_segment` (one path segment
  or query value, RFC 3986 unreserved kept), `safe_href` (the trimmed target, or
  `None` unless it is `http://`, `https://` or a single-slash path) and
  `json_attr` (htmx's `hx-vals`), and the strict decoders `percent_decode` (text)
  and `percent_decode_bytes`, which raise `PercentDecodeError` (kind
  `malformed_escape` with the byte offset, or `invalid_utf8`) where
  `urllib.parse.unquote` would keep or replace. `form_pairs(text)` parses a complete
  form body or query into ordered name/value tuples, keeping duplicate and empty names.
  It splits at literal `&` and the first `=`, skips empty fields, and decodes each
  component once with `+` as space. A `FormPairsError` gives the decode `kind`, the
  byte `offset` in the original input (also for invalid UTF-8), and the underlying
  `PercentDecodeError` as `source` and `__cause__`. `tests/test_html.py` runs every case in
  `tests/vectors/html_vectors.json`, a verbatim copy of ikigai-fn's file at
  commit aebf30a (after PR 35); to pick up new vectors, copy that file again, unedited. The
  tic-tac-toe example's `$h` escape goes through `html_text`.
- **Authorization headers and base64**: `ikigai.auth` mirrors `ikigai_http::auth`
  (stdlib only): `basic` (RFC 7617), `bearer` (RFC 6750) and `scheme` (RFC 9110),
  with the stable refusal codes `basic-user-id-colon`, `basic-user-id-control`,
  `basic-password-control` and `bearer-token-syntax` on `AuthError.code`. An
  `Authorization` shows only its scheme in `repr`; the value is `as_str()`. No
  credential is in a repr or exception text. `ikigai.base64` is the one base64
  with `encode`/`decode` (standard alphabet, padding required) and
  `encode_url`/`decode_url` (RFC 4648 section 5, URL-safe `-` and `_`, no padding).
  Both require canonical unused bits and refuse whitespace; errors carry code
  `base64-invalid`, never input. URL-safe errors also name the broken rule. `tests/test_auth.py` runs every case in
  `tests/vectors/auth_vectors.json`, a verbatim copy of ikigai-http's file at
  commit 064e474 (0.7.2); to pick up new vectors, copy that file again, unedited.
- **HTTP byte ranges**: `ikigai.range` parses and canonicalizes `Range`, `Content-Range`
  and `If-Range` values with `parse_range`, `parse_content_range` and `parse_if_range`.
  Resolve each `ByteRange` in `Range.ranges` against a representation length; an
  unsatisfiable range returns `None`. Dates used in `If-Range` must be established as
  strong validators by the caller. Errors omit input and have a stable `RangeError.code`:
  `invalid`, `overflow`, `unsupported-unit`, `too-large`, or `weak-validator`.
  Fields are limited to 16384 bytes and range lists to 128 entries.
  `tests/vectors/range_vectors.json` is copied verbatim from ikigai-http main at commit
  `ea78fc9a5e17b4bbe22f8e8bf7dd1506b3083815`, SHA-256
  `c5366c600bdd76899e4b7237534899037c9ec496c497ea7de76a176e6c377b6f`.
- **Match and contract IRIs**: `ikigai.contract` mirrors core's
  `match_iri`/`parse_match_iri` (`urn:ikigai:match:{verb}:{pattern}`, the row a
  host's `urn:kernel:actions` gives one door and verb) and
  `contract_iri`/`parse_contract_iri`; a door's `action_matches()` lists both for
  each of its verbs. The match IRI is the stable one to quote: a contract IRI
  changes with every edit to the contract. Lenient in, canonical out, as core:
  a parse accepts any spelling core accepts (`%7b`, `%41`, a raw `{`, an
  upper-case digest, but never a signed escape such as `%+1`), and
  `canonical_match_iri`/`canonical_contract_iri` give the one spelling to say
  back.

### Families and verbs

One door can answer a whole **family** of names, and more than one **verb**.
`family()` declares a URI template; each verb gets its own handler and its
own contract (core's per-verb `ActionSpec` form):

```python
from ikigai import family, serve, NotFoundError

cell = family("urn:iki:tutorial:ttt:stored:{x}:{y}", id="ttt-stored")
marks = {}

@cell.source(cacheable=True)
def read(x: int, y: int) -> str:
    if (x, y) not in marks:
        raise NotFoundError(f"nothing has been played at {x},{y}")
    return marks[(x, y)]

@cell.sink
def play(x: int, y: int, content: str) -> str:
    marks[(x, y)] = content.strip()
    return "ok"

@cell.delete
def clear(x: int, y: int) -> str:
    marks.pop((x, y), None)
    return "ok"

serve([cell], "/tmp/ttt.sock")
```

- **Templates** mirror `ikigai_core::UriTemplate` exactly (`ikigai.UriTemplate`;
  the rule is in `src/ikigai/template.py`). Level 1 `{var}` only; a variable
  captures up to the *leftmost* occurrence of the literal after it, a trailing
  one takes the rest, and every capture is non-empty. The **first declared door
  that matches wins**, as in an `EndpointSpace` — declare the specific before the
  general (a door an earlier template swallows is unreachable, as in Rust; the
  same pattern declared twice is refused).
  `@endpoint` takes a template too, for a Source-only family.
- **Bindings** arrive as the handler parameters of the same name, typed by
  their annotations, and are described as `ik:source "binding"` inputs of every
  action. The catalog lists the **template**, so the host's `list`, topology
  and selection see the family. A binding is part of the resource's *name*, so
  an `int` binding accepts one spelling per integer: `01`, `+1`, `-0` are
  `InvalidArgument` (two spellings would be two cache entries and two golden
  threads over one piece of state).
- **Verbs**: `.source`, `.sink`, `.delete`, `.exists`, bare or with
  `(summary=…, args=…, output=…, requires=…)`. A Sink's body arrives as
  `content` — the host engine routes every piped or trailing value there, so
  every Sink declares a required `content` even if its handler does not ask.
  `source`/`exists` may be `cacheable=True`; a Sink or Delete answer never is.
  **Exists** defaults to "Source would succeed" (`NotFoundError` → `false`,
  cacheable exactly when Source is); a family with no Source refuses it.
  An undeclared verb is refused, naming the verbs the door does answer.
- **Invalidation is the host's**: a Rust host (ikigai-core ≥ 0.1.73) cuts the
  target's golden thread after every Sink or Delete it forwards, so the cached
  read above needs no code here. `tests/test_integration.py` proves it
  through the installed host.
- **Mount a family at its own prefix**: `ikigai --override
  urn:iki:tutorial:ttt:stored:=/tmp/ttt.sock`, or an alias `--mount` at that
  deeper prefix (ikigai-cli PR 630 onward), both forward IRIs unchanged. An
  alias `--mount` at the first segment (`--mount urn:iki:=…`) strips it — see
  below.

`examples/tictactoe_store.py` is the ikigai book's tic-tac-toe atom served
this way — the Rust `stored_cell`'s contract, message for message — for a
Rust host to mount under everything else the game computes.

### Alias mounts strip a first-segment prefix (important)

`--mount urn:py:=<socket>` is an **alias** mount: the host rewrites
`urn:py:hello` → `urn:hello` before forwarding, and re-prefixes catalog
patterns coming back. This server therefore answers **both** the declared IRI
and its alias-stripped form (`urn:py:echo/{m}` also answers as `urn:echo/{m}`).
It strips exactly the first segment, the only prefix a peer can guess, since
the hello says THAT the mount aliases but not at which prefix.

An alias mount whose prefix is **deeper than one segment** forwards the IRI
**unchanged** (ikigai-cli PR 630 onward). "Deeper" means that after `urn:`,
with trailing colons removed, the prefix still contains a colon:
`urn:quakes:near:` is deeper; `urn:quakes:`, `urn:quakes-py:` and `urn:` are
not. So a peer mounted at `urn:quakes:near:` receives
`urn:quakes:near:37.5:137.2`, the same name the reader used, and a template
written against the full name (`urn:quakes:near:{lat}:{lon}`) answers it.
Such a connection's hello is `verbatim`, so the catalog lists full names,
which the mount lists unchanged. A first-segment mount keeps the stripping
above. Each connection's hello declares its mount mode
(the hello is required since wire v7), and `entries` answers accordingly
*per connection*: an alias mount sees the stripped patterns, a verbatim
client (plain `--connect`, `--override`, `--prefer`) sees the declared IRIs
— from the same server, at the same time. The `strip_alias` constructor
default now only governs direct `Space.entries()` calls. Either way
invocation always works — only the catalog view is affected.

### Handlers

- Return `str` or `bytes` (encoded with the endpoint's declared `output`
  media type), a `(value, media_type)` tuple, or a full
  `ikigai.Representation`.
- Failures cross the wire **typed** (wire v7): an unknown IRI is
  `Unresolved`, a missing required argument `MissingArgument`, an unusable
  value `InvalidArgument`, and a raised exception an `Endpoint` error —
  never a hang, and the host rebuilds the same variant natively.
- A handler may **raise the taxonomy deliberately** — `raise
  ikigai.NotFoundError("no such row")`, `DeniedError`, `TimeoutError`,
  `UnavailableError`, `ConflictError` — and the variant crosses intact: the
  far side's HTTP face answers 404/403/503/409 instead of a blanket 502, and
  transient failures stay transient for retry/failover logic. A v7 peer
  cannot receive `Conflict`, so the server sends it that one as
  `Endpoint("conflict: …")` — byte-identical to what v7 saw before.
- Arguments arrive utf-8-decoded (bytes if not valid utf-8). By-reference
  arguments (`ArgRef::Reference`/`Content`) are refused loudly (as
  `InvalidArgument`): an L0 peer has no back-channel to the host to
  dereference them.

## Tic-tac-toe, all in Python except the middle

The ikigai book builds tic-tac-toe as resources (the tutorial's
`crates/tic-tac-toe`), and ships its HTML as **template resources** so that
any host in any language can render the same board. This package plays both
ends of that game around a Rust kernel:

- **the state**: `examples/tictactoe_store.py` serves the stored cell,
  `urn:iki:tutorial:ttt:stored:{x}:{y}` — the only state the game has;
- **the rendering**: `examples/tictactoe_app.py` is a standard-library web
  app (`http.server`) that fills the game's templates, in Python, from the
  host's raw resources — `template:{name}`, `cell:{x}:{y}`, `winner`,
  `turn` — and serves the page, the vendored htmx and the book's stylesheet.
  The templates are written in ikigai-fn's template language (`$h{…}`,
  `$r{…}` and `$a{…}` markers, `{x}` arguments, `urn:iki:fn:conditional`);
  the app implements the subset the tutorial's README states, and the
  templates, not the app, choose which square or status to show;
- **the middle**: `ttt-host` (the tutorial's `crates/ttt-host`) holds the
  rules, the lines, the board and the turn, and does the resolution, the
  composition, the caching and the invalidation.

```sh
python -m examples.tictactoe_store /tmp/ttt/store.sock &
ttt-host --socket /tmp/ttt/host.sock --game py=/tmp/ttt/store.sock &
python -m examples.tictactoe_app --socket /tmp/ttt/host.sock
# open http://127.0.0.1:8072/game/py/
```

(Keep socket paths short: macOS allows 104 bytes. `ttt-host` also serves the
same board itself on port 8070; the Deno face's app uses 8071, this one
8072.)

The app's fragments are byte-for-byte the host's own `view:board` and
`view:status`: `tests/test_tictactoe_app.py` plays one game through the app
and a twin game through the Rust views and compares every board, status and
reply, through a won game, refusals and a draw — and the page and its four
static files against `ttt-host`'s own HTTP face. The test needs `ttt-host` built
from the ikigai-tutorial commit CI pins (`TTT_HOST_REV` in
`.github/workflows/ci.yml`); the `ikigai-cli` pin does not cover it, because
`ttt-host` is the tutorial's binary, not the cli. It looks at `$TTT_HOST`, then
`~/.local/ttt-host/bin/ttt-host`, then `PATH`:

```sh
cargo install --git https://github.com/ikigai-rs/ikigai-tutorial \
  --rev <TTT_HOST_REV> --locked ttt-host --root ~/.local/ttt-host
```

Without one it skips locally; CI's interop job builds it and runs the test
under `--require-interop`, where a missing `ttt-host` fails. A move the rules refuse as a `Conflict` (a taken square, a finished
game, the wrong mark) is a 409 with the text/plain body `conflict: {message}`, as
`ttt-host` answers it; the page's `conflict.js` swaps it into the status region, and
the next successful play restores the status. Every other request to a view is answered as `ttt-host`
answers it, status and body: a trailing slash, an unknown game, a wrong
method, a coordinate spelled `01` or `+1`, a malformed percent-escape. The test asks both of them the
same table of edge requests (ikigai-deno's rows, with this face's added) and
requires the same status, body, Content-Type and `Allow`. A path that is not
a view gets `404 not found`, because the app is not a proxy for the host's
other names. The filler is the template language's scanner, its three
splices and `conditional`, and it runs the README's template cases (the ones
the tutorial runs through ikigai-fn's own compose). It keeps no state and caches nothing: for a
game the host keeps in memory, every read it makes is a cache hit in the host until a move cuts
it. A game over a peer store, as above, is cached nowhere: a mount's answers are uncacheable in
the host (`ikigai-resolve` 0.1.64 and later, since a cut on the peer never crosses back), so
every read of the board asks the store.

Two honest limits, both about the kernel in the middle:

- **Always write through the host.** The app Sinks the host's `move:{x}:{y}`
  and `reset`, never the store: the host's rules (the turn, a taken square, a
  finished game) are applied there, and the host cuts a stored cell's golden
  thread when ITS kernel issues the write. A write straight to the Python store
  (another client of that socket) skips the rules. It is seen on the next read
  only because the host caches nothing it reads over a mount; there is no
  golden thread over the wire yet.
- **Render from raw resources, never compute the game.** The app asks the
  host for `winner` rather than working it out from the cells. A Python
  composite that read the cells back through the host and decided the winner
  itself would be a traccessor: an answer built from reads the host never saw
  it make, so the host could not track its dependencies or ever cut it.

## Examples: REST faces over the client

`examples/` shows three web frameworks built on this client — Litestar
(typed handlers), Falcon (bare ASGI), FastHTML (hypermedia/htmx) — each a
thin face over `kernel.source(...)`, with a browsable catalog and the wire's
typed errors mapped onto HTTP statuses: `DeniedError`→403,
`NotFoundError`→404, `ConflictError`→409,
`MissingArgumentError`/`InvalidArgumentError`→400,
`UnavailableError`→503, `TimeoutError`→504, `RetryAfterError`→429,
`OverBudgetError`→422, `RefusedError`→502, `UnsupportedError`→405/501, anything
else→500, and `ConnectionLost`→503. They run pure-Python against
`python -m examples.endpoints`, or through a Rust kernel to pick up its
caching unchanged. See `examples/README.md`; install with
`pip install -e '.[dev,examples]'`.

### HTTP conformance suite

From the repository root, run the following commands to replay the shared
[ikigai-web cases](tests/vectors/README.md) and print each declared difference.

```sh
python -m pip install -e '.[dev,examples]'
python -m pytest -q -s tests/conformance/test_http.py
```

We chose Falcon because its ASGI resources can share the example's response
helpers and handle concurrent writes on Uvicorn. The test mounts seven in-memory
resources on two temporary loopback listeners. One keeps CORS closed and one
allows `https://app.example`. No external peer is needed. CI runs the same
tests through `scripts/gates.sh`.

The runner sends all 47 version 2 cases in order, opening a fresh HTTP/1.1
connection each time. It then races two conditional writes for 100 rounds and
reads back each winner. The Falcon example negotiates responses, handles HEAD
and OPTIONS, and checks strong ETags. The writable JSON fixture uses the
example's Merge Patch helper.

[Ten declared differences](tests/conformance/deviations.json) remain.

- At equal quality, Falcon picks the first offered type. In `specific` the
  wildcard selects plain text ahead of the explicit Turtle choice.
- Six cases reflect missing JSON Patch support. OPTIONS and the 415 response
  advertise only Merge Patch. The test, remove and replace requests return
  415, so the next read still returns the merged value.
- Three cases reflect missing SPARQL Update support. The graph advertises no
  patch format, rejects the insert with 415 and stays empty.

Each declaration pins only the fields that differ. An unexpected difference,
a changed response or a stale declaration fails the test. ETag captures and
invocation counts always have to match.

## Security posture

Over QUIC, trust is the pinned certificate pair (see [QUIC](#quic-a-remote-door)):
the door decides what a certificate may do, and the client never widens it.

A UDS peer trusts its connections: the socket is `0600`, and both the Python
server and the Rust server refuse peers whose kernel-verified UID (SO_PEERCRED
/ LOCAL_PEERCRED) differs from their own.

**Declared = enforced.** A served door runs its own declared-capability floor
on every call, before its handler is entered, with the same rule a Rust kernel
applies — so a host that mounts this peer (and memoizes its contract) can rely
on the peer refusing what the contract does not admit:

- `IssueAs`, `IssueTraced` and `IssueWith` resolve under the capability they carry. A plain
  `Issue` resolves under root, as the Rust IPC door's does: the socket admits
  only its owner, whose entitlement is root.
- A declared verb needs its own `requires` (a per-verb `requires=` on a family
  replaces the flat one, never adds to it); an undeclared `Exists` needs what
  `Source` needs; any other undeclared verb needs everything the door declares;
  `Meta` is never gated.
- Coverage is core's: a plain scope must be held exactly, an exclusion
  (`urn:cap:fs:read:-/secret`) is never granted by being held, and a trailing
  `*` (`urn:cap:net:*`) is satisfied by any held scope under its prefix.
  `Capability.satisfies(scope)` asks the same question.
- A refusal crosses typed as `DeniedError`, with core's text
  (``capability does not grant `urn:cap:x` (declared by `urn:py:x`)``).
- An **existence-sensitive** door (`existence_sensitive=True` on `@endpoint`, or
  on one family verb) hides itself from a caller the floor refuses: the refusal
  crosses as `UnresolvedError` naming the target, the same answer, byte for byte,
  as for a name bound nowhere. A marked verb conceals its own refusals; an
  undeclared verb conceals whenever anything is marked; `Meta` conceals from a
  caller who passes the floor of no declared verb. An explicit verb left unmarked
  beside a marked one is still refused with `DeniedError`. This is core's rule
  (ikigai-core 0.2.2), pinned by its capability vectors.

The floor is coarse. For a path or host ACL, a handler can read
`ikigai.serve.current_caller()`: its `is_root`, `scopes` (a frozenset, or
`None` for root), `principal()`, `allows(scope)`, `satisfies(scope)` and
`under(prefix)` expose the effective capability without issuing requests. The
accessor raises `LookupError` outside a served call. Use
`with_caller(Capability.scoped([...]))` to run a handler directly in a test.

- Decide before you look: check the ACL before reading the target. If the door
  must hide existence, raise `NotFoundError` for an ACL refusal.
- The host may cache an answer according to its expiry. Its cache key includes
  the capability fingerprint, so an ACL-dependent answer can be cached when it
  depends only on the capability, arguments and what the handler reads.

## Wire-protocol notes (for implementors)

`ikigai.wire` mirrors `ikigai-wire` (Rust) field-for-field; its docstrings
record the layout. Highlights that a public ABI document should state:

- Framing: `u32` **big-endian** length + [postcard](https://postcard.jamesmunns.com)
  payload; 64 MiB frame cap, checked before allocation. Over QUIC there is no
  length header and no hello: each call is one bidirectional stream, the
  stream's FIN ends each message, and the negotiated ALPN id (`ikigai/9`,
  `ikigai/8`, `ikigai/7`) is the version.
- **Version hello (since v6, REQUIRED since v7).** The first frame each way
  is `b"IKWH"` + `u32` big-endian version + `u8` mode — deliberately *not*
  postcard, because the codec whose version is being negotiated must not be
  needed to negotiate it. Readers ignore trailing bytes; that is the
  extension mechanism. The mode byte (0 = verbatim, 1 = alias mount) tells a
  served peer how its mounter addresses it. A version mismatch is a clean
  error naming both sides instead of garbled postcard. The v6 one-version
  tolerances are gone: a server that hangs up on the hello is refused with
  the pre-v6 diagnosis (no legacy reconnect) — while a server that is merely
  *silent* is reported as hung or overloaded, never misdiagnosed as ancient
  — and a first frame without the magic is refused by the server. This
  package speaks v9 (`ikigai.PROTOCOL_VERSION`) and still raises
  `ProtocolError` naming its version on any undecodable message.
- **Backward compatibility (since v8).** This package accepts a hello of v7, v8 or
  v9 (`MIN_PROTOCOL_VERSION`..=`PROTOCOL_VERSION`); anything else is refused
  as before, naming both versions. The server answers an accepted hello
  **with the peer's own version** (a v7 client requires a v7 answer) and the
  connection remembers it: a reply to a v7 peer downgrades `Conflict(msg)`
  to `Endpoint("conflict: {msg}")`, the Rust core's rendering of it and
  byte-identical to what v7 received before. A client that dials a v7
  server gets `7` back and a hang-up (that is how a v7 server refuses a
  newer version), so it redials once offering 7; the offer only steps down,
  never below the floor. `Client.server_version` says which version a connection
  speaks.
- **Typed errors (since v7).** A failure crosses as `Reply::ErrorTyped`
  (postcard discriminant 5) carrying the `WireError` enum — the original
  variants 0–8 in declaration order: `Unresolved(iri)`, `MissingArgument(name)`,
  `InvalidArgument{name, detail}`, `Endpoint(message)`, `Denied(message)`,
  `NotFound(message)`, `Timeout(message)`, `Unavailable(message)`, and
  since v8 `Conflict(message)` — an append-only, wire-local mirror of
  `ikigai_core::Error` (a taxonomy addition is a wire-version event).
  Reference vectors: `Denied("x")` is `05 04 01 78`, `Conflict("x")` is
  `05 08 01 78`. Timeout/Unavailable are transient; the rest (Conflict
  included) permanent. An unknown future variant degrades to the base
  `EndpointError`, loudly named. The flat `Reply::Error` string (variant 3)
  remains decodable but is no longer sent. The five v9 additions (tags 9–13)
  and their downgrade behavior are described in the v9 release notes below.
- Enum discriminants are the **declaration index** as a varint —
  `Verb::Source` is `0` on the wire even though it is declared
  `#[repr(u8)] Source = 1` (those codes are only for identity hashing).
- `ContentId` crosses as the *string* `b3:<hex>` (serde `into = "String"`),
  not 32 raw bytes.
- `Representation.threads` (golden threads) is `#[serde(skip)]` — cache
  provenance never crosses the wire; `expiry` does, and drives host caching.
- Map/set order is Rust `BTreeMap`/`BTreeSet` order: lexicographic over
  UTF-8 bytes.

## Release notes: wire v9, `IssueWith` (ledger #1914, #1546)

`ikigai.PROTOCOL_VERSION` is **9** (`MIN_PROTOCOL_VERSION` stays 7; negotiation is
unchanged, so v7 and v8 peers still work).

- **`Call::IssueWith`** (variant 5): Request, Capability, then `IssueWith{trace,
  retries, time_left_ms}`, each optional, exactly where `IssueTraced` puts its
  `TraceContext`. Vectors: `{None,None,None}` = `00 00 00`; `{None,2,1500}` =
  `00 01 02 01 dc 0b`; `{{7,None},2,1500}` = `01 07 00 01 02 01 dc 0b`.
- **The time-left rule.** The deadline crosses as TIME LEFT in whole milliseconds, never
  an absolute instant: a server adds it to its OWN now (`time.monotonic()`), so the two
  clocks never meet. A server exposes the retry pool and the deadline to a served
  endpoint as `ikigai.current_run()` (`RunContext.retries`, `.deadline`,
  `.time_left()`, `.expired()`); a peer that sends none gets `retries=None`, no deadline.
- **Client.** `Client.retries` and `Client.deadline` (a `time.monotonic()` instant; also
  on the async and QUIC clients) say what the run carries. `IssueWith` is sent only to a
  peer that negotiated 9, and only when one of them is set; otherwise the bytes are
  exactly the pre-v9 `Issue`/`IssueAs`/`IssueTraced`. A QUIC redial onto an older door
  downgrades an `IssueWith` before it is encoded.
- **Errors.** Tags 9-13 are sent to a v9 peer; to a v7/v8 peer the five new errors
  downgrade to `Endpoint(display)`.

## Release notes: the core 0.1.108 failure classes (ledger #1896, #1546)

Each of these is a behavior change; the shared vectors
(`tests/vectors/failure_class_vectors.json`, `contract_vectors.json`, verbatim copies
of ikigai-vocab 0.1.108's) pin them.

- **New error types**, all `EndpointError` subclasses: `DepthExceededError(depth,
  target)`, `RetryAfterError(delay_ms, detail)` (`delay_ms` may be `None`;
  `retry_after_seconds()` is the header value, rounded up, never 0), `OverBudgetError`,
  `RefusedError` and `UnsupportedError(detail, verb=None)`. Each has a `kind` word.
- **`failure_class()`** on every error returns one of the seven classes: `transient`,
  `retry-after`, `over-budget`, `denied`, `refused`, `permanent`, `unknown`.
  `transient` keeps its meaning (Timeout, Unavailable); **`RetryAfterError` is NOT
  transient**, so code gated on `transient` treats a rate limit as permanent.
- **Wire.** Error tags 9-13 (depth-exceeded, retry-after, over-budget, refused,
  unsupported) decode to the types above instead of the generic `unknown wire error
  variant` `EndpointError`; an unknown tag still decodes to `EndpointError`. Since
  wire v9 (below) this face also sends them, to a v9 peer; a v7/v8 peer still receives
  `Endpoint(display)`, byte-identical to before.
- **Example edge statuses** (`examples.error_status`): Timeout 503 -> **504**; plain
  `EndpointError` **502 -> 500**; `UnresolvedError` 502 -> **404**; new: RetryAfter 429
  with `Retry-After`, OverBudget 422, Refused 502, DepthExceeded 500, Unsupported 405
  with a verb and 501 without.
- **Contract digests.** An action's stated `failures` (class words) put it in the
  `ikigai:contract:v2` form, fed last and only when stated (an empty list is stated).
  No existing contract IRI moves. `to_turtle` writes `ik:mayFail`, flat and per verb.

## License

MIT OR Apache-2.0, at your option.

## Accessibility

[ACCESSIBILITY.md](https://github.com/ikigai-rs/ikigai-python/blob/main/ACCESSIBILITY.md) says
what this package and its examples emit that people read (error messages, the plain-text
description, the examples' pages), the rules that output follows, what is tested, the known
limitations, and how to report a barrier.
