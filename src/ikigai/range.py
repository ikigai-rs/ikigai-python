"""RFC 9110 client helpers for Range, Content-Range, and If-Range.

Positions are inclusive unsigned 64-bit integers. Date validators must be
established as strong by the caller before being sent in If-Range.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import format_datetime

__all__ = [
    "ByteRange",
    "ContentRange",
    "IfRange",
    "Range",
    "RangeError",
    "parse_content_range",
    "parse_if_range",
    "parse_range",
]

_MAX = 2**64 - 1
_MESSAGES = {
    "invalid": "Check the syntax and byte positions of the HTTP range field.",
    "overflow": "Use byte positions and lengths no greater than 18446744073709551615.",
    "unsupported-unit": "Use bytes as the range unit.",
    "too-large": "Limit the field to 16384 bytes and the range list to 128 entries.",
    "weak-validator": "Use a strong entity tag for If-Range.",
}


class RangeError(ValueError):
    """An input-free failure with a stable code and recovery sentence.

    Codes are invalid, overflow, unsupported-unit, too-large and weak-validator.
    Fields are limited to 16384 bytes and range lists to 128 entries.
    """

    def __init__(self, code: str):
        """Store the stable error code."""
        self.code = code
        super().__init__(f"{code}: {_MESSAGES[code]}")


def _field(value: str) -> str:
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise RangeError("invalid") from None
    if size > 16384:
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

    def __post_init__(self) -> None:
        """Validate the constructed value."""
        if self.first is None and self.last is None:
            raise RangeError("invalid")
        for position in (self.first, self.last):
            if position is not None and not 0 <= position <= _MAX:
                raise RangeError("invalid")

    def __str__(self) -> str:
        """Return the canonical field representation."""
        first = "" if self.first is None else str(self.first)
        last = "" if self.last is None else str(self.last)
        return f"{first}-{last}"

    def resolve(self, length: int) -> tuple[int, int] | None:
        """Resolve to an inclusive interval, or None if unsatisfiable."""
        if not 0 <= length <= _MAX:
            raise ValueError("length must be an unsigned 64-bit integer")
        if self.first is not None and self.last is not None and self.first > self.last:
            return None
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

    def __post_init__(self) -> None:
        """Validate the constructed value."""
        if not self.ranges or any(
            r.first is not None and r.last is not None and r.first > r.last for r in self.ranges
        ):
            raise RangeError("invalid")
        if len(self.ranges) > 128:
            raise RangeError("too-large")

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
    result = []
    for index, part in enumerate(parts):
        if index >= 128:
            raise RangeError("too-large")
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
            result.append(ByteRange(start, end))
    if not result:
        raise RangeError("invalid")
    return Range(tuple(result))


@dataclass(frozen=True)
class ContentRange:
    """A response interval and its optional complete length."""

    interval: tuple[int, int] | None
    complete_length: int | None

    def __post_init__(self) -> None:
        """Validate the constructed value."""
        if self.complete_length is not None and not 0 <= self.complete_length <= _MAX:
            raise RangeError("invalid")
        if self.interval is None:
            if self.complete_length is None:
                raise RangeError("invalid")
        else:
            start, end = self.interval
            if not 0 <= start <= end <= _MAX or (
                self.complete_length is not None and end >= self.complete_length
            ):
                raise RangeError("invalid")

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

    def __post_init__(self) -> None:
        """Validate the constructed value."""
        object.__setattr__(self, "value", _parse_if_range(self.value))

    def __str__(self) -> str:
        """Return the canonical field representation."""
        return self.value


_DATE = re.compile(
    r"(?:[A-Z][a-z]{2}, [0-9]{2} [A-Z][a-z]{2} [0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
    r"|[A-Z][a-z]+, [0-9]{2}-[A-Z][a-z]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
    r"|[A-Z][a-z]{2} [A-Z][a-z]{2} (?: [0-9]|[0-9]{2}) [0-9]{2}:[0-9]{2}:[0-9]{2} [0-9]{4})"
)


def parse_if_range(value: str) -> IfRange:
    """Parse an If-Range value.

    Entity tags are limited to characters up to U+00FF because HTTP field
    values are octets. The caller must establish that a date is a strong
    validator (RFC 9110 section 13.1.5).
    """
    return IfRange(value)


def _parse_if_range(value: str) -> str:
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
        return value
    if not _DATE.fullmatch(value):
        raise RangeError("invalid")
    weekdays = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    full_weekdays = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    try:
        if "," in value:
            weekday, rest = value.split(", ", 1)
            if "-" in rest:
                day_month_year, time, _ = rest.split(" ")
                day, month, year = day_month_year.split("-")
                year = int(year) + (2000 if int(year) < 70 else 1900)
                weekday_index = full_weekdays.index(weekday)
            else:
                day, month, year, time, _ = rest.split(" ")
                year = int(year)
                weekday_index = weekdays.index(weekday)
        else:
            weekday, month, day, time, year = value.split()
            year = int(year)
            weekday_index = weekdays.index(weekday)
        if year < 1970:
            raise ValueError
        hour, minute, second = map(int, time.split(":"))
        date = datetime(year, months.index(month) + 1, int(day), hour, minute, second, tzinfo=UTC)
        if date.weekday() != weekday_index:
            raise ValueError
        return format_datetime(date, usegmt=True)
    except (ValueError, TypeError, OverflowError):
        raise RangeError("invalid") from None
