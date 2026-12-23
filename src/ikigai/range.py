"""RFC 9110 client helpers for Range, Content-Range, and If-Range.

Positions are inclusive unsigned 64-bit integers. Date validators must be
established as strong by the caller before being sent in If-Range.
"""

import re
from dataclasses import dataclass
from datetime import UTC
from email.utils import format_datetime, parsedate_to_datetime

_MAX = 2**64 - 1


class RangeError(ValueError):
    """A stable parse failure that does not contain the field value."""

    def __init__(self, code: str):
        """Store the stable error code."""
        self.code = code
        super().__init__(code)


def _field(value: str) -> str:
    if len(value.encode("utf-8")) > 16384:
        raise RangeError("too-large")
    if any(ord(c) == 127 or (ord(c) < 32 and c != "\t") for c in value):
        raise RangeError("invalid")
    return value.strip(" \t")


def _number(value: str) -> int:
    if not value or not value.isascii() or not value.isdigit():
        raise RangeError("invalid")
    # Avoid Python's integer conversion digit limit on untrusted field values.
    digits = value.lstrip("0") or "0"
    if len(digits) > 20 or (len(digits) == 20 and digits > str(_MAX)):
        raise RangeError("overflow")
    return int(digits)


def _unit(value: str) -> None:
    if value.lower() != "bytes" or not value.isascii():
        raise RangeError("unsupported-unit")


@dataclass(frozen=True)
class ByteRange:
    """A closed, open, or suffix byte range."""

    first: int | None
    last: int | None

    def __str__(self) -> str:
        """Return the canonical field representation."""
        first = "" if self.first is None else str(self.first)
        last = "" if self.last is None else str(self.last)
        return f"{first}-{last}"

    def resolve(self, length: int) -> tuple[int, int] | None:
        """Resolve to an inclusive interval, or None if unsatisfiable."""
        if not 0 <= length <= _MAX:
            raise ValueError("length must be an unsigned 64-bit integer")
        if length == 0:
            return None
        if self.first is None:
            if not self.last:
                return None
            return max(0, length - self.last), length - 1
        if self.first >= length:
            return None
        return self.first, min(self.last if self.last is not None else length - 1, length - 1)


@dataclass(frozen=True)
class Range:
    """A nonempty ordered set of byte ranges."""

    ranges: tuple[ByteRange, ...]

    def __str__(self) -> str:
        """Return the canonical field representation."""
        return "bytes=" + ", ".join(map(str, self.ranges))

    def resolve(self, length: int) -> tuple[int, int] | None:
        """Resolve a single-member range; multipart callers resolve each member."""
        if len(self.ranges) != 1:
            raise ValueError("resolve requires one range")
        return self.ranges[0].resolve(length)


def parse_range(value: str) -> Range:
    """Parse a Range field value."""
    value = _field(value)
    if "=" not in value:
        raise RangeError("invalid")
    unit, members = value.split("=", 1)
    _unit(unit)
    parts = members.split(",")
    if len(parts) > 128:
        raise RangeError("too-large")
    result = []
    for part in parts:
        part = part.strip(" \t")
        if not part:
            continue
        if "-" not in part:
            raise RangeError("invalid")
        first, last = part.split("-", 1)
        if not first:
            result.append(ByteRange(None, _number(last)))
        else:
            start = _number(first)
            end = _number(last) if last else None
            if end is not None and start > end:
                raise RangeError("invalid")
            result.append(ByteRange(start, end))
    if not result:
        raise RangeError("invalid")
    return Range(tuple(result))


@dataclass(frozen=True)
class ContentRange:
    """A response interval and its optional complete length."""

    interval: tuple[int, int] | None
    complete_length: int | None

    def __str__(self) -> str:
        """Return the canonical field representation."""
        interval = "*" if self.interval is None else f"{self.interval[0]}-{self.interval[1]}"
        length = "*" if self.complete_length is None else str(self.complete_length)
        return f"bytes {interval}/{length}"


def parse_content_range(value: str) -> ContentRange:
    """Parse a Content-Range field value."""
    value = _field(value)
    if " " not in value:
        raise RangeError("invalid")
    unit, value = value.split(" ", 1)
    _unit(unit)
    if "/" not in value:
        raise RangeError("invalid")
    interval, length = value.split("/", 1)
    if interval == "*":
        return ContentRange(None, _number(length))
    if "-" not in interval:
        raise RangeError("invalid")
    first, last = interval.split("-", 1)
    start, end = _number(first), _number(last)
    total = None if length == "*" else _number(length)
    if start > end or (total is not None and end >= total):
        raise RangeError("invalid")
    return ContentRange((start, end), total)


@dataclass(frozen=True)
class IfRange:
    """A strong entity tag or HTTP-date validator."""

    value: str

    def __str__(self) -> str:
        """Return the canonical field representation."""
        return self.value


_DATE = re.compile(
    r"(?:[A-Z][a-z]{2}, [0-9]{2} [A-Z][a-z]{2} [0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
    r"|[A-Z][a-z]+, [0-9]{2}-[A-Z][a-z]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
    r"|[A-Z][a-z]{2} [A-Z][a-z]{2} (?: [0-9]|[0-9]{2}) [0-9]{2}:[0-9]{2}:[0-9]{2} [0-9]{4})"
)


def parse_if_range(value: str) -> IfRange:
    """Parse an If-Range field value."""
    value = _field(value)
    if value.startswith('W/"'):
        raise RangeError("weak-validator")
    if value.startswith('"'):
        if (
            len(value) < 2
            or not value.endswith('"')
            or any(
                not (ord(c) == 33 or 35 <= ord(c) <= 126 or 128 <= ord(c) <= 255)
                for c in value[1:-1]
            )
        ):
            raise RangeError("invalid")
        return IfRange(value)
    if not _DATE.fullmatch(value):
        raise RangeError("invalid")
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        return IfRange(format_datetime(date, usegmt=True))
    except (ValueError, TypeError, OverflowError):
        raise RangeError("invalid") from None
