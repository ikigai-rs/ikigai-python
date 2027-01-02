# Changelog

## Unreleased

- Run the shared HTTP suite against the Falcon example over loopback sockets
  (ledger #4238). The example now handles negotiation, HEAD, OPTIONS, ETags
  and conditional reads. The suite exercises Merge Patch and records the
  remaining differences in JSON Patch and SPARQL Update. Falcon now returns 406
  for `/hello/Ada` when Accept requests JSON or HTML and for `/catalog` when
  Accept requests plain text or HTML. The JSON rate-limit description now
  starts with `retry after 1500 ms: ` for a 1500 ms retry. The conformance
  adapter limits bodies to 1 MiB and refuses invalid JSON without changing state.

- **0.1.4** (ledger #5286). Contract digests now include `"sharing": "scope-set"` on
  Source actions and the scopes each input requires. Unknown sharing levels raise
  `ValueError`. Turtle lists required scopes on each input. The HTTP range tests now
  run version 2 of the shared vectors, including the fixed year split at 70.

- Add HTTP client range parsing, canonicalization and resolution, pinned by the shared
  ikigai-http range vectors (ledger #4240).

- **The distribution is now `ikigai-python`** (ledger #4777). The import package is still
  `ikigai`, and the `dev`, `examples`, and `quic` extras keep their names. `pip install ikigai`
  installs a different project from PyPI. This package is not on PyPI yet.
  **Upgrade:** No older version was published. If you installed the old `ikigai` distribution
  from a checkout or Git URL, run `python -m pip uninstall ikigai` before installing
  `ikigai-python`. Installing both leaves two distributions that own the same import files.
  Run `python -m pip show ikigai ikigai-python` to see which is installed in your environment.

- **List a container, and read a lectern deck from the kernel** (ledger #4469, after ledger
  #4149; 0.1.3, a patch release). `Client.children(container)` answers the IRIs directly under a container through
  the listing face ikigai-fs already serves, `Source <dir> as=text/uri-list`; no new kernel
  resource. `tests/vectors/listing_vectors.json` pins that face's exact bytes for a sample
  tree and how a body parses (RFC 2483), for the TypeScript face to share, and the interop job
  holds the live kernel to it. `ikigai.resources.KernelResources` adapts a client to
  lectern's `get`/`list` protocol without importing lectern: absent is `None`, and a denial is
  a `DeniedError` that names the IRI, never "file not found". `get` puts a `urn:file:` IRI
  into ikigai-fs's canonical percent-encoding first (`canonical_file_iri`: lectern leaves
  sub-delims such as `(`, `+`, `&` and `'` literal, and ikigai-fs refuses that spelling), so
  `q&a.md` reads from the kernel as from disk; `list` answers child IRIs under the container as
  the caller spelled it. `get` answers `None` for a container, as a disk source does for a
  directory, instead of the directory's listing. The vectors' `canonical` cases pin the
  spelling. `tests/test_resources_interop.py` renders
  lectern's sample deck from a kernel and from disk and requires the same output; it runs
  where lectern 0.2 is installed and `LECTERN_SAMPLE_DECK` names the deck, as shipped and with
  a slide and a partial renamed to sub-delim names; it skips otherwise, and fails instead when
  `IKIGAI_REQUIRE_LECTERN` is set. `tests/lectern-requirements.txt` hash-locks lectern's own
  dependencies for the interop job.

- **Design note: the caller's capability in a served handler** (ledger #1584),
  `docs/design/handler-capability.md`. It covers both this face and ikigai-ts. A new test,
  `tests/test_handler_capability.py`, reproduces the gap (a handler cannot read the
  capability its call resolves under) and proves a path ACL over the existing wire. No
  change to `src/`.

- **A floor denial carries its missing scopes** (ledger #3842, ikigai-core 0.4.0).
  `DeniedError.lacking` is every scope the declared-capability floor found missing, in
  declaration order: a tuple, empty for an endpoint's own refusal. `EndpointError.from_json`
  reads an optional `"lacking"` list on a `denied` error, and `to_json` writes it only when
  it is not empty, so a plain denial's JSON face is unchanged. A served `Space`'s floor now
  fills it. The binary wire still carries the message alone. The shared failure-class
  vectors are synced verbatim with ikigai-core df867e4, including the new
  `denied-by-the-floor` row.

- Add `ikigai.base64.encode_url` and `decode_url`: canonical RFC 4648 section 5
  base64url without padding, using only the standard library. Refuse padding,
  non-URL-safe characters, impossible lengths and nonzero unused bits with
  `Base64Error` (`base64-invalid`), with reason text that never echoes input.
  Sync the shared auth vectors verbatim with ikigai-http 0.7.2 (commit 064e474)
  and run every URL-safe round-trip and refusal case.

- **The integration tests no longer read this machine's ikigai config** (ledger #3172). The
  `rust_server` fixture, the version probe, the `--prefer` door in `tests/test_issue_with.py`
  and every `ikigai -c` the integration tests run now start `ikigai` with a scratch
  `--config-home` and `--files` (`tests/rust_door.isolated`), as the QUIC door already did.
  Before, a `config.toml` under `$XDG_CONFIG_HOME/ikigai` or `~/.config/ikigai` reached them:
  one naming a missing arrangement stopped `ikigai serve` starting, so every test using
  `rust_server` errored. `test_the_rust_server_reads_no_config_home_of_the_machines` plants that
  config and drives the fixture's door.
- **The served floor conceals an existence-sensitive door** (ledger #2889). A refused caller
  of a door marked `existence_sensitive` now gets exactly the miss a name bound nowhere gets,
  `UnresolvedError` naming the target (the same bytes on the wire), never `DeniedError`, so it
  cannot learn that the name exists: the leak ikigai-core 0.2.2 closed in the kernel (ledger
  #2176). The rule is core's `Floor::conceals`, mirrored as `ikigai.serve.conceals`: a
  declared verb conceals when its own action is marked (an explicit action's flag replaces the
  flat one), an undeclared verb whenever anything is marked, and `Meta` when the caller passes
  the floor of no declared verb. `@endpoint` and the family verb decorators take
  `existence_sensitive=True`, which reaches the JSON Meta face, the contract digest and the
  Turtle (`ik:existenceSensitive true`). `tests/vectors/capability_vectors.json` is core main's
  file (ikigai-rs/ikigai-core PR 295), verbatim: its 23 `sensitive-*` denial rows, 12 of them
  concealed, failed nine ways here before this change.
- **CI `interop` job pins `IKIGAI_CLI_VERSION` 0.2.8**, the current cli, up from 0.1.67, so CI
  tests the door people run (ledger #2857; ikigai-deno made the same move). The whole suite
  under `--require-interop` passed unchanged locally against cli 0.2.3 with its `quic` feature
  and a `ttt-host` built at `TTT_HOST_REV`: no test asserted a 0.1.x behavior the 0.2 door
  changed. The `DIGESTS` comment in `tests/test_tictactoe_app.py` now names `TTT_HOST_REV` as
  the commit the vendored files match, not tutorial 89677bc, and counts four files, not three.
- **The tic-tac-toe parity test runs in CI** (ledger #2856). It drives ikigai-tutorial's
  `ttt-host`, not the `ikigai` cli, and no CI job had one, so it skipped there whatever the cli
  pin. The `interop` job now builds `ttt-host` at a pinned ikigai-tutorial commit
  (`TTT_HOST_REV`, cached by that commit and the runner OS) and names it as `TTT_HOST`, and
  under `--require-interop` a missing `ttt-host`, or one speaking another wire version, FAILS
  with a sentence saying how to build one. The host is found as the Deno face finds it:
  `$TTT_HOST`, then `~/.local/ttt-host/bin/ttt-host`, then `PATH`.
- **One stale assertion fixed, on the face's side.** Against `ttt-host` at that commit, the
  all-in-Python-but-the-middle test asserted that a second board read was answered from the
  host's cache. Since `ikigai-resolve` 0.1.64 a mount's answers are uncacheable in the host (a
  cut on the peer never crosses back), so a game over a peer store caches nothing there; the
  test now asserts the store is asked again, and the README and the app's docstring say so.
  The refused-play `Conflict`, the off-board text and the strict `{id}` route were already up
  to date.
- `ikigai.html.percent_decode` (text) and `percent_decode_bytes`: strict percent decoders
  mirroring `ikigai_fn::html` 0.9.0. Each `%XX` decodes exactly once in either hex case, `+` is
  a space only when asked, and `%2B` stays a plus. A malformed escape raises
  `PercentDecodeError` (kind `malformed_escape`, with its input byte offset) from both; decoded
  bytes that are not UTF-8 raise it (kind `invalid_utf8`) from the text form only.
  `tests/vectors/html_vectors.json` is ikigai-fn's file at v0.9.0, verbatim, and every
  `percent_decode` case and the `url_segment` round trip in both plus modes run (ledger #2837).
