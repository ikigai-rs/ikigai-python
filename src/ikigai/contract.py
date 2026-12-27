"""The two identities an action has (ledger #948), mirroring ``ikigai_core::contract``.

An endpoint's id is not unique in a kernel: a mount surfaces a peer's endpoint under
the peer's id, and one endpoint can sit at two doors. So a manifold row and a catalog
contract node cannot be named after the id alone, which is what the retired
``urn:ikigai:endpoint:{id}:action:{verb}`` did. Core names them two ways instead:

- a **match IRI**, one per door and verb: ``urn:ikigai:match:{verb}:{pattern}``
  (:func:`match_iri`), which is what a host's ``urn:kernel:actions`` rows are;
- a **contract IRI**, one per verb's contract, CONTENT-ADDRESSED:
  ``urn:ikigai:contract:{id}:{verb}:b3:{hex}`` (:func:`contract_iri`), which is the
  ``ik:Action`` node a Meta turtle face and the catalog write. Identical contracts
  share a node; different ones never do.

The digest is BLAKE3 over core's prefix-free canonical form, so this module needs the
``blake3`` package (the reference binding, over the same Rust ``blake3`` crate core
hashes with): ``hashlib`` has no BLAKE3, and the IRI is only useful if it is
byte-for-byte the one a Rust kernel computes for the same contract. The vectors in
``tests/vectors/contract_vectors.json`` are a verbatim copy of ikigai-vocab's
``tests/vectors/contract_vectors.json``, which core computes and refuses to let drift,
and pin that (ledger #1106).

Lenient in, canonical out (ledger #1107): :func:`parse_match_iri` and
:func:`parse_contract_iri` accept every spelling core accepts, and anything this face
says back about an IRI it was handed goes through :func:`canonical_match_iri` /
:func:`canonical_contract_iri`. What it mints (:func:`match_iri`, :func:`contract_iri`)
is canonical by construction.

Contracts are taken in the serde (JSON) shape of ``ikigai_core::ActionSpec`` — the
shape a door's ``description_json`` carries and a Rust host deserializes when it
mounts this peer — so the digest here and the host's are computed from the same data.
"""

from __future__ import annotations

import ipaddress
import struct

import blake3

from .wire import Verb

#: The prefix of every match IRI: ``urn:ikigai:match:{verb}:{pattern}``.
MATCH_PREFIX = "urn:ikigai:match:"

#: The prefix of every content-addressed contract IRI:
#: ``urn:ikigai:contract:{id}:{verb}:b3:{hex}``.
CONTRACT_PREFIX = "urn:ikigai:contract:"

# The domain tag that opens the canonical form (core's CONTRACT_FORM). Core bumps it if
# the form ever changes, so a stale mirror computes digests that match nothing rather
# than digests that match the wrong thing.
_CONTRACT_FORM = "ikigai:contract:v1"

# The second form (ledger #1547), chosen BY CONTENT: a contract that uses any construct of
# the ArgSpec release (see `_uses_v2`) is digested under this tag, every other under v1, so
# no existing contract IRI moves.
_CONTRACT_FORM_V2 = "ikigai:contract:v2"

# Everything a Turtle IRIREF cannot carry literally.
_IRIREF_FORBIDDEN = frozenset('<>"{}|^`\\')


def _forbidden(c: str) -> bool:
    return c <= " " or c in _IRIREF_FORBIDDEN


def _percent(c: str) -> str:
    return "".join(f"%{byte:02X}" for byte in c.encode("utf-8"))


def escape_iri_fragment(s: str) -> str:
    """``ikigai_core::escape_iri_fragment``: percent-encode what a Turtle ``IRIREF``
    cannot carry, leaving ``%`` alone (so NOT injective, by core's design: authored
    IRIs may already carry escapes). Safe strings come back unchanged.

    Stops at the Turtle grammar: ``[``, ``]``, ``#``, ``?`` and the non-``ucschar``
    code points are left as they are here, because an authored IRI needs its brackets
    (an IPv6 host) and may carry a fragment. A NAME goes through :func:`encode_name`
    instead, which encodes all of them."""
    return "".join(_percent(c) if _forbidden(c) else c for c in s)


# --- ikigai_core::Iri::parse ------------------------------------------------------------
#
# Core validates an IRI with `oxiri::Iri::parse` (oxiri 0.2.11, the version core's lock
# holds): RFC 3987, absolute form. What follows is that parser's CHECKED path with no
# base, state for state (`parse_scheme_start` through `parse_fragment` in oxiri's
# `IriParser`), keeping only the accept/refuse answer. It is a port, not an IRI
# grammar of this face's own: where oxiri is stricter or looser than the RFC, so is
# this, because the only thing that matters is answering exactly as core does.

_SUB_DELIMS_AND_UNRESERVED = frozenset("!$&'()*+,-.;=_~")

# The ucschar ranges oxiri's `is_iunreserved_or_sub_delims` admits beyond ASCII.
_UCSCHAR = (
    (0xA0, 0xD7FF),
    (0xF900, 0xFDCF),
    (0xFDF0, 0xFFEF),
    *((plane, plane + 0xFFFD) for plane in range(0x10000, 0xE0000, 0x10000)),
    (0xE1000, 0xEFFFD),
)

# The iprivate ranges a query (only) may also carry.
_IPRIVATE = ((0xE000, 0xF8FF), (0xF0000, 0xFFFFD), (0x100000, 0x10FFFD))


def _in_ranges(c: str, ranges) -> bool:
    o = ord(c)
    return any(lo <= o <= hi for lo, hi in ranges)


def _ascii_alnum(c: str) -> bool:
    return c.isascii() and c.isalnum()


def _unreserved_or_sub_delims(c: str) -> bool:
    return _ascii_alnum(c) or c in _SUB_DELIMS_AND_UNRESERVED


def _iunreserved_or_sub_delims(c: str) -> bool:
    return _unreserved_or_sub_delims(c) or _in_ranges(c, _UCSCHAR)


def _pchar(c: str) -> bool:
    return _iunreserved_or_sub_delims(c) or c in ":@"


def _query_char(c: str) -> bool:
    return _pchar(c) or c in "/?" or _in_ranges(c, _IPRIVATE)


def _fragment_char(c: str) -> bool:
    return _pchar(c) or c in "/?"


def _userinfo_char(c: str) -> bool:
    return _iunreserved_or_sub_delims(c) or c == ":"


def _ascii_hex(c: str | None) -> bool:
    return c is not None and c in "0123456789abcdefABCDEF"


def _ipv6(ip: str) -> bool:
    # Rust's `Ipv6Addr::from_str`: hex groups, one `::`, an optional trailing IPv4. The
    # stdlib parser agrees on that grammar but also takes a `%zone`, which Rust does not.
    if "%" in ip:
        return False
    try:
        ipaddress.IPv6Address(ip)
    except ValueError:
        return False
    return True


def _ip_v_future(ip: str) -> bool:
    # IPvFuture = "v" 1*HEXDIG "." 1*( unreserved / sub-delims / ":" ), as oxiri checks it.
    if not ip or ip[0] not in "vV":
        return False
    version, dot, rest = ip[1:].partition(".")
    if not version or not all(_ascii_hex(c) for c in version):
        return False
    if not dot or not rest:
        return False
    return all(_unreserved_or_sub_delims(c) or c == ":" for c in rest)


class _IriParser:
    """oxiri's `IriParser::<_, false>` without an output buffer: each method is the
    oxiri state of the same name, and returns whether the rest of the input parses."""

    def __init__(self, iri: str):
        self.iri = iri
        self.pos = 0
        self.scheme_end = 0  # index just past the scheme's ':' (input_scheme_end)

    def _next(self) -> str | None:
        if self.pos >= len(self.iri):
            return None
        c = self.iri[self.pos]
        self.pos += 1
        return c

    def _front(self) -> str | None:
        return self.iri[self.pos] if self.pos < len(self.iri) else None

    def _codepoint_or_echar(self, c: str, valid) -> bool:
        if valid(c):
            return True
        if c == "%":
            return _ascii_hex(self._next()) and _ascii_hex(self._next())
        return False

    def scheme_start(self) -> bool:
        c = self._front()
        if c is not None and c.isascii() and c.isalpha():
            return self.scheme()
        # ':' first is NoScheme; anything else is a relative reference, which parses or
        # not but is never ABSOLUTE, and `Iri::parse` refuses it either way.
        return False

    def scheme(self) -> bool:
        while True:
            c = self._next()
            if c is not None and (_ascii_alnum(c) or c in "+-."):
                continue
            if c == ":":
                self.scheme_end = self.pos
                if self._front() == "/":
                    self._next()
                    return self.path_or_authority()
                return self.path()
            return False  # a relative reference: never absolute

    def path_or_authority(self) -> bool:
        if self._front() == "/":
            self._next()
            return self.authority()
        return self.path()

    def authority(self) -> bool:
        while True:
            c = self._next()
            if c == "@":
                return self.host()
            if c is None or c in "[/?#":
                self.pos = self.scheme_end + 2  # no userinfo: rescan as the host
                return self.host()
            if not self._codepoint_or_echar(c, _userinfo_char):
                return False

    def host(self) -> bool:
        if self._front() == "[":
            start = self.pos
            while (c := self._next()) is not None:
                if c == "]":
                    ip = self.iri[start + 1 : self.pos - 1]
                    if ip[:1] in ("v", "V"):
                        if not _ip_v_future(ip):
                            return False
                    elif not _ipv6(ip):
                        return False
                    c = self._next()
                    if c == ":":
                        return self.port()
                    if c is None or c in "/?#":
                        return self.path_start(c)
                    return False
            return False  # an unclosed '['
        while True:
            c = self._next()
            if c == ":":
                return self.port()
            if c is None or c in "/?#":
                return self.path_start(c)
            if not self._codepoint_or_echar(c, _iunreserved_or_sub_delims):
                return False

    def port(self) -> bool:
        while True:
            c = self._next()
            if c is None or c in "/?#":
                return self.path_start(c)
            if not (c.isascii() and c.isdigit()):
                return False

    def path_start(self, c: str | None) -> bool:
        if c is None:
            return True
        if c == "?":
            return self.query()
        if c == "#":
            return self.fragment()
        if c == "/":
            return self.path()
        return self._codepoint_or_echar(c, _pchar) and self.path()

    def path(self) -> bool:
        while True:
            c = self._next()
            if c is None:
                return True
            if c == "/":
                continue
            if c == "?":
                return self.query()
            if c == "#":
                return self.fragment()
            if not self._codepoint_or_echar(c, _pchar):
                return False

    def query(self) -> bool:
        while (c := self._next()) is not None:
            if c == "#":
                return self.fragment()
            if not self._codepoint_or_echar(c, _query_char):
                return False
        return True

    def fragment(self) -> bool:
        while (c := self._next()) is not None:
            if not self._codepoint_or_echar(c, _fragment_char):
                return False
        return True


def is_iri(s: str) -> bool:
    """Whether ``ikigai_core::Iri::parse`` accepts ``s``: an absolute IRI by RFC 3987,
    as core's ``oxiri`` (0.2.11) checks it. Ported from oxiri's parser, not written from
    the RFC, so this face accepts and refuses exactly what core does.

    >>> is_iri("urn:cap:core:read"), is_iri("urn:cls:a%3E%20b")
    (True, True)
    >>> is_iri("not%20a%20class")  # no scheme
    False
    >>> is_iri("http://ok%3E%20.%20%3Curn:z")  # a "port" that is not digits
    False
    """
    return _IriParser(s).scheme_start()


def _is_non_ucschar(c: str) -> bool:
    """``ikigai_core::iri::is_non_ucschar``: DEL, and every non-ASCII code point RFC 3987
    leaves out of ``ucschar`` (the C1 controls, private use, the noncharacters, the
    specials block, and the tags and variation-selector plane E0000 to E0FFF). A code
    point a Turtle ``IRIREF`` carries but the IRI grammar does not admit in a path
    segment, so a NAME holding one has to be encoded for its IRI to parse (ledger
    #1361). ``escape_iri_fragment`` stops at the Turtle grammar and leaves them alone."""
    cp = ord(c)
    if cp < 0x80:
        # The rest of ASCII is the escapers' business, never this predicate's.
        return cp == 0x7F
    return not _in_ranges(c, _UCSCHAR)


def _must_encode_name(c: str) -> bool:
    """Core's ``must_encode``: what a NAME cannot carry in an IRI position."""
    return (
        c == "%"  # so the encoding is injective and inverts exactly
        or _forbidden(c)  # what a Turtle IRIREF cannot carry
        or c in "[]"  # an IRI admits them only around an IP-literal host
        or c in "#?"  # a name is one path segment; either would end it here
        or _is_non_ucschar(c)
    )


def encode_name(s: str) -> str:
    """``ikigai_core::encode_name``: percent-encode a NAME for an IRI position,
    injectively — the one spelling of every name this face mints an IRI from (a door
    pattern, an endpoint id, an input name). Everything else, ordinary Unicode
    included, is written as it is.

    >>> encode_name("toUpper")
    'toUpper'
    >>> encode_name("naïve")
    'naïve'
    >>> encode_name("50% off")
    '50%25%20off'
    >>> encode_name("http://[::1]/x")  # a name's brackets are encoded, an IRI's are not
    'http://%5B::1%5D/x'
    >>> encode_name("a\\x7fb\\x85c")  # DEL, NEL: no IRI carries them raw
    'a%7Fb%C2%85c'
    >>> encode_name("\\ue000\\uffff")  # private use, a noncharacter
    '%EE%80%80%EF%BF%BF'
    >>> encode_name("a#b?c")  # would start a fragment or a query
    'a%23b%3Fc'
    """
    return "".join(_percent(c) if _must_encode_name(c) else c for c in s)


_HEX = frozenset(b"0123456789abcdefABCDEF")


def _hex_byte(pair: bytes) -> int | None:
    """One escape's two bytes after ``%``: exactly two ASCII hex digits (RFC 3986
    ``pct-encoded``), else ``None``. A sign is refused, as core refuses it since 0.1.94
    (ledger #1096): before, ``%+1`` decoded to the same byte as ``%01``. Python's
    ``int`` is only called on checked digits, since it would also take a sign,
    whitespace and ``_``."""
    if len(pair) != 2 or any(b not in _HEX for b in pair):
        return None
    return int(pair.decode("ascii"), 16)


def _decode_segment(s: str) -> str | None:
    out = bytearray()
    i = 0
    raw = s.encode("utf-8")
    while i < len(raw):
        if raw[i] == 0x25:  # '%'
            pair = _hex_byte(raw[i + 1 : i + 3])
            if pair is None:
                return None
            out.append(pair)
            i += 3
        else:
            out.append(raw[i])
            i += 1
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _verb_segment(verb: Verb) -> str:
    return verb.name.lower()


def _parse_verb_segment(name: str) -> Verb | None:
    if name != name.lower():
        return None
    try:
        return Verb[name.upper()]
    except KeyError:
        return None


def match_iri(verb: Verb, pattern: str) -> str:
    """The match IRI of one door and verb: ``urn:ikigai:match:{verb}:{pattern}``, the
    pattern percent-encoded injectively (a template's braces become ``%7B``/``%7D``).

    >>> match_iri(Verb.SOURCE, "urn:py:echo/{message}")
    'urn:ikigai:match:source:urn:py:echo/%7Bmessage%7D'
    """
    return f"{MATCH_PREFIX}{_verb_segment(verb)}:{encode_name(pattern)}"


def parse_match_iri(iri: str) -> tuple[Verb, str] | None:
    """A match IRI's verb and door pattern; ``None`` if ``iri`` is not one."""
    if not iri.startswith(MATCH_PREFIX):
        return None
    verb, sep, pattern = iri[len(MATCH_PREFIX) :].partition(":")
    parsed_verb = _parse_verb_segment(verb) if sep else None
    decoded = _decode_segment(pattern) if parsed_verb is not None else None
    return None if decoded is None else (parsed_verb, decoded)


def canonical_match_iri(iri: str) -> str | None:
    """The canonical spelling of a match IRI, ``match_iri(*parse_match_iri(iri))``, or
    ``None`` if ``iri`` is not one (core's ``canonical_match_iri``).

    Lenient in, canonical out (ledger #1107): the parse accepts every spelling that
    decodes to the same door (lower-case hex, an unnecessary escape, a raw brace), and
    an IRI taken from a caller is said back in this spelling, never verbatim.

    >>> canonical_match_iri("urn:ikigai:match:source:urn:%66ile:%7bpath}")
    'urn:ikigai:match:source:urn:file:%7Bpath%7D'
    >>> canonical_match_iri("urn:ikigai:match:source:%+1") is None
    True
    """
    parsed = parse_match_iri(iri)
    return None if parsed is None else match_iri(*parsed)


# -- the canonical form ------------------------------------------------------


def _feed_str(h, s: str) -> None:
    b = s.encode("utf-8")
    h.update(struct.pack("<Q", len(b)))
    h.update(b)


def _feed_u64(h, v: int) -> None:
    h.update(struct.pack("<Q", v))


def _feed_u8(h, v: int) -> None:
    h.update(bytes([v]))


def _feed_option(h, value: str | None) -> None:
    if value is None:
        _feed_u8(h, 0)
    else:
        _feed_u8(h, 1)
        _feed_str(h, value)


def _sorted_set(values) -> list[str]:
    # Rust sorts Strings by UTF-8 bytes; Python sorts str by code point. UTF-8
    # preserves code-point order, so the two agree.
    return sorted(set(values))


def _feed_set(h, values) -> None:
    items = _sorted_set(values)
    _feed_u64(h, len(items))
    for v in items:
        _feed_str(h, v)


def group_segment(group: dict) -> str:
    """``InputGroup::node_segment``: the group node's segment under its contract IRI,
    ``group:{kind}:{m1},{m2}``, each member a NAME (:func:`encode_name`, with ``,`` encoded
    as ``%2C`` too so the list is unambiguous), sorted and deduplicated. Also the ``path``
    of a group violation in the shared validation vectors."""
    members = _sorted_set(encode_name(m).replace(",", "%2C") for m in group.get("members") or ())
    return f"group:{group['kind']}:{','.join(members)}"


def _input_key(arg: dict) -> tuple:
    # Core's `input_key`, field for field: name, summary, required, is-binding, class,
    # default, one_of (already canonical). An Option orders None before Some.
    def opt(value):
        return (0, "") if value is None else (1, value)

    return (
        arg["name"],
        arg.get("summary", ""),
        bool(arg.get("required", True)),
        arg.get("source", "argument") == "binding",
        opt(arg.get("class")),
        opt(arg.get("default")),
        tuple(_sorted_set(arg.get("one_of") or ())),
    )


def _source_append_only(action: dict) -> bool:
    return action.get("append_only") is True and action["verb"].upper() == Verb.SOURCE.name


def _source_sharing(action: dict) -> bool:
    return action.get("sharing") == "scope-set" and action["verb"].upper() == Verb.SOURCE.name


def _uses_v2(action: dict) -> bool:
    """Core's ``uses_v2``: whether the contract uses a construct v1 cannot carry."""
    return bool(
        _source_append_only(action)
        or _source_sharing(action)
        or action.get("resend") is not None
        or action.get("failures") is not None
        or action.get("existence_sensitive", False)
        or action.get("groups")
        or action.get("arguments")
        or action.get("output_from") is not None
        or any(
            arg.get("needs")
            or arg.get("requires")
            or arg.get("list") is not None
            or arg.get("values")
            or arg.get("examples")
            or arg.get("fixed") is not None
            or arg.get("reads_body", False)
            or ("one_of" in arg and not arg["one_of"])
            for arg in action.get("inputs") or ()
        )
    )


def _canon_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("<Q", len(b)) + b


def _canon_option(value: str | None) -> bytes:
    return b"\x00" if value is None else b"\x01" + _canon_str(value)


def _canon_set(values) -> bytes:
    items = _sorted_set(values)
    return struct.pack("<Q", len(items)) + b"".join(_canon_str(v) for v in items)


def _input_v2(arg: dict) -> bytes:
    """Core's ``input_v2``: one input encoded whole, v1's fields then the additions."""
    out = _canon_str(arg["name"]) + _canon_str(arg.get("summary", ""))
    out += bytes([1 if arg.get("required", True) else 0])
    out += bytes([1 if arg.get("source", "argument") == "binding" else 0])
    out += _canon_option(arg.get("class")) + _canon_option(arg.get("default"))
    out += _canon_set(arg.get("one_of") or ())
    out += _canon_set(arg.get("needs") or ())
    out += _canon_option(arg.get("list"))
    values = arg.get("values") or {}
    out += struct.pack("<Q", len(values))
    for value in sorted(values):  # a BTreeMap: by UTF-8 bytes
        note = values[value]
        out += _canon_str(value) + _canon_str(note.get("summary", ""))
        out += _canon_set(note.get("tags") or ()) + _canon_set(note.get("needs") or ())
    out += bytes([1 if "one_of" in arg and not arg["one_of"] else 0])
    out += _canon_set(arg.get("examples") or ())
    return out


def _group_v2(group: dict) -> bytes:
    return (
        _canon_str(group["kind"])
        + _canon_set(group.get("members") or ())
        + _canon_option(group.get("pipe"))
    )


def _feed_items(h, items) -> None:
    # Core's `Canon::feed_items`: sorted and deduplicated by encoding, count-prefixed,
    # each length-prefixed.
    unique = sorted(set(items))
    _feed_u64(h, len(unique))
    for item in unique:
        _feed_u64(h, len(item))
        h.update(item)


def _contract_id_v2(endpoint_id: str, action: dict, verb: Verb) -> str:
    h = blake3.blake3()
    _feed_str(h, _CONTRACT_FORM_V2)
    _feed_str(h, endpoint_id)
    _feed_str(h, _verb_segment(verb))
    _feed_str(h, action.get("summary", ""))
    _feed_items(h, (_input_v2(arg) for arg in action.get("inputs") or ()))
    _feed_set(h, action.get("outputs") or ())
    _feed_set(h, action.get("requires") or ())
    _feed_items(h, (_group_v2(g) for g in action.get("groups") or ()))
    arguments = action.get("arguments")
    if not arguments:
        _feed_u8(h, 0)
    elif "open" in arguments:
        _feed_u8(h, 1)
        _feed_str(h, arguments["open"])
    else:
        _feed_u8(h, 2)
        _feed_str(h, arguments["envelope"])
    output_from = action.get("output_from")
    if output_from is None:
        _feed_u8(h, 0)
    elif output_from == "origin":
        _feed_u8(h, 2)
    else:
        _feed_u8(h, 1)
        _feed_str(h, output_from["input"])
    # Stated failure classes (ledger #1546) follow output_from only when stated: an empty list
    # ("only the implied ones") is stated, an absent key feeds nothing.
    failures = action.get("failures")
    if failures is not None:
        _feed_u8(h, 1)
        _feed_items(h, (_canon_str(word) for word in failures))
    # Core 0.2.2: sensitivity follows the failure classes, only when set. The distinct
    # tag preserves every unflagged digest, including contracts with stated failures.
    if action.get("existence_sensitive", False):
        _feed_u8(h, 2)
    # Body readers follow sensitivity and precede named request inputs. Only the
    # flagged names form this tail; absent/false flags preserve existing digests.
    readers = [arg["name"] for arg in action.get("inputs") or () if arg.get("reads_body", False)]
    if readers:
        _feed_u8(h, 3)
        _feed_set(h, readers)
    # Named request inputs are a tail, not part of _input_v2: unfixed contracts
    # keep their existing digest (core's contract_id_v2, ledger #2512).
    fixed = [
        arg["name"] + "\0" + arg["fixed"]
        for arg in action.get("inputs") or ()
        if arg.get("fixed") is not None
    ]
    if fixed:
        _feed_u8(h, 4)
        _feed_set(h, fixed)
    # Resend declarations follow the fixed-input tail only when present.
    resend = action.get("resend")
    if resend is not None:
        _feed_u8(h, 5)
        _feed_u8(h, 0 if resend == "safe" else 2 if resend == "unsafe" else 1)
        if isinstance(resend, dict):
            _feed_str(h, resend["key"])
    # Core reserves tag 6 for resend windows. Only an asserted Source adds tag 7.
    if _source_append_only(action):
        _feed_u8(h, 7)
    # Core feeds sharing before input scopes, despite the numeric tag order.
    if _source_sharing(action):
        _feed_u8(h, 9)
        _feed_u8(h, 0)
    gated = [
        f"{arg['name']}\0{scope}"
        for arg in action.get("inputs") or ()
        for scope in arg.get("requires") or ()
    ]
    if gated:
        _feed_u8(h, 8)
        _feed_set(h, gated)
    return "b3:" + h.hexdigest()


def contract_id(endpoint_id: str, action: dict) -> str:
    """One verb's contract, content-addressed: ``b3:{hex}`` (core's
    ``ActionSpec::contract_id``).

    ``action`` is the serde shape of ``ikigai_core::ActionSpec`` (``verb`` as its
    wire name — ``"Source"`` — plus ``summary``, ``inputs``, ``outputs`` and
    ``requires``, each optional). The canonical form: the domain tag, the endpoint id,
    the verb's lower-case name, the summary; the inputs sorted (by name, then every
    other field) and deduplicated, each as name, summary, required, source, class,
    default and its sorted, deduplicated ``one_of``; the outputs and the required
    scopes, each sorted and deduplicated. Every variable-length field is
    length-prefixed (u64, little-endian). So declaration ORDER never changes the
    identity, and two contracts that would render differently never share one.

    A contract that uses any construct of the ArgSpec release (an input's ``needs``, ``requires``,
    ``list``, ``values``, ``examples``, ``fixed``, ``reads_body: true`` or an empty ``one_of``;
    an action's ``groups``,
    open or envelope ``arguments``, ``output_from``, stated ``failures`` (even an empty
    list), ``resend``, ``existence_sensitive: true``, or a Source's ``append_only: true``
    or ``sharing: scope-set``) is digested under ``ikigai:contract:v2``
    instead (:func:`_contract_id_v2`; byte layout in core's ``tests/vectors/README.md``),
    so every contract that uses none keeps its v1 digest.
    """
    verb = Verb[action["verb"].upper()]
    if action.get("sharing") not in (None, "scope-set"):
        raise ValueError("Unknown sharing level. Use 'scope-set' or omit sharing.")
    if _uses_v2(action):
        return _contract_id_v2(endpoint_id, action, verb)
    h = blake3.blake3()
    _feed_str(h, _CONTRACT_FORM)
    _feed_str(h, endpoint_id)
    _feed_str(h, _verb_segment(verb))
    _feed_str(h, action.get("summary", ""))
    keys: list[tuple] = []
    for key in sorted(_input_key(arg) for arg in action.get("inputs") or ()):
        if not keys or keys[-1] != key:
            keys.append(key)
    _feed_u64(h, len(keys))
    for name, summary, required, binding, cls, default, one_of in keys:
        _feed_str(h, name)
        _feed_str(h, summary)
        _feed_u8(h, 1 if required else 0)
        _feed_u8(h, 1 if binding else 0)
        _feed_option(h, cls[1] if cls[0] else None)
        _feed_option(h, default[1] if default[0] else None)
        _feed_set(h, one_of)
    _feed_set(h, action.get("outputs") or ())
    _feed_set(h, action.get("requires") or ())
    return "b3:" + h.hexdigest()


def contract_iri(endpoint_id: str, action: dict) -> str:
    """One verb's contract IRI, ``urn:ikigai:contract:{id}:{verb}:b3:{hex}`` (core's
    ``ActionSpec::contract_iri``): the ``ik:Action`` node of a Meta turtle face and a
    catalog, and what a manifold row's ``ik:contract`` points at."""
    return _contract_iri_of(
        endpoint_id, Verb[action["verb"].upper()], contract_id(endpoint_id, action)
    )


def _contract_iri_of(endpoint_id: str, verb: Verb, digest: str) -> str:
    # A contract IRI from its parts, in the one canonical spelling (core's
    # `contract_iri_of`): the id encoded, the digest as given (``b3:`` + lower hex).
    return f"{CONTRACT_PREFIX}{encode_name(endpoint_id)}:{_verb_segment(verb)}:{digest}"


def parse_contract_iri(iri: str) -> tuple[str, Verb, str] | None:
    """A contract IRI's endpoint id, verb and ``b3:{hex}`` digest; ``None`` if ``iri``
    is not one. Parsed from the right, because an id may carry colons of its own."""
    if not iri.startswith(CONTRACT_PREFIX):
        return None
    head, sep, hex_digest = iri[len(CONTRACT_PREFIX) :].rpartition(":b3:")
    # ContentId::parse: 32 bytes of hex in either case, rendered back lower-case.
    if (
        not sep
        or len(hex_digest) != 64
        or any(c not in "0123456789abcdefABCDEF" for c in hex_digest)
    ):
        return None
    endpoint_id, sep, verb = head.rpartition(":")
    parsed_verb = _parse_verb_segment(verb) if sep else None
    decoded = _decode_segment(endpoint_id) if parsed_verb is not None else None
    return None if decoded is None else (decoded, parsed_verb, "b3:" + hex_digest.lower())


def canonical_contract_iri(iri: str) -> str | None:
    """The canonical spelling of a contract IRI, its parsed id, verb and digest written
    back as :func:`contract_iri` writes them (id encoded, digest in lower-case hex), or
    ``None`` if ``iri`` is not one (core's ``canonical_contract_iri``; see
    :func:`canonical_match_iri` for the rule).

    >>> iri = canonical_contract_iri("urn:ikigai:contract:%66ile:source:b3:" + "AB" * 32)
    >>> iri == "urn:ikigai:contract:file:source:b3:" + "ab" * 32
    True
    """
    parsed = parse_contract_iri(iri)
    return None if parsed is None else _contract_iri_of(*parsed)
