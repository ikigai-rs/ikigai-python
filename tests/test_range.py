"""Client range rules against ikigai-http's shared vectors."""

import json
from pathlib import Path

import pytest

from ikigai import range as ranges

VECTORS = json.loads((Path(__file__).parent / "vectors" / "range_vectors.json").read_text())


def cases(section):
    return [pytest.param(case, id=case["name"]) for case in VECTORS[section]]


def test_every_section_is_run():
    assert set(VECTORS) == {
        "version",
        "source",
        "numeric_encoding",
        "notes",
        "range",
        "content_range",
        "if_range",
        "resolve",
    }
    assert VECTORS["version"] == 2


@pytest.mark.parametrize(
    ("section", "case"),
    [
        pytest.param(section, case, id=f"{section}-{case['name']}")
        for section in ("range", "content_range", "if_range")
        for case in VECTORS[section]
    ],
)
def test_parsers(section, case):
    parse = getattr(ranges, "parse_" + section)
    if "error" in case:
        with pytest.raises(ranges.RangeError) as error:
            parse(case["input"])
        assert error.value.code == case["error"]
    else:
        assert str(parse(case["input"])) == case["canonical"]
        assert str(parse(case["canonical"])) == case["canonical"]


@pytest.mark.parametrize("case", cases("resolve"))
def test_resolve(case):
    result = ranges.parse_range(case["range"]).resolve(int(case["length"]))
    assert result == (tuple(map(int, case["expect"])) if case["expect"] is not None else None)


def test_limits_and_multipart_resolution():
    with pytest.raises(ranges.RangeError, match="too-large"):
        ranges.parse_range("bytes=" + "," * 128 + "0-1")
    with pytest.raises(ranges.RangeError, match="too-large"):
        ranges.parse_if_range('"' + "a" * 16384 + '"')
    parsed = ranges.parse_range("bytes=0-1, -2")
    assert [item.resolve(10) for item in parsed.ranges] == [(0, 1), (8, 9)]
    with pytest.raises(ValueError):
        parsed.resolve(10)
    with pytest.raises(ValueError):
        parsed.ranges[0].resolve(-1)
    with pytest.raises(ranges.RangeError, match="overflow"):
        ranges.parse_range("bytes=" + "9" * 5000 + "-")


def test_errors_do_not_echo_field_values():
    secret = "bytes=secret\r\n"
    with pytest.raises(ranges.RangeError) as error:
        ranges.parse_range(secret)
    assert secret not in str(error.value) + repr(error.value)


@pytest.mark.parametrize(
    "value",
    [
        "Mon, 06 Nov 1994 08:49:37 GMT",
        "Xyz, 06 Nov 1994 08:49:37 GMT",
        "Mon Nov  6 08:49:37 1994",
        "Sun, 06 Nov 0094 08:49:37 GMT",
        "Wed, 31 Dec 1969 23:59:59 GMT",
        "Sun, 06-Nov-94 08:49:37 GMT",
        "Sunday, 06-Nov-69 08:49:37 GMT",
    ],
)
def test_invalid_dates(value):
    with pytest.raises(ranges.RangeError, match="invalid"):
        ranges.parse_if_range(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Wednesday, 06-Nov-69 08:49:37 GMT", "Wed, 06 Nov 2069 08:49:37 GMT"),
        ("Thu, 01 Jan 1970 00:00:00 GMT", "Thu, 01 Jan 1970 00:00:00 GMT"),
        ("Fri, 31 Dec 9999 23:59:59 GMT", "Fri, 31 Dec 9999 23:59:59 GMT"),
    ],
)
def test_valid_dates(value, expected):
    assert str(ranges.parse_if_range(value)) == expected


@pytest.mark.parametrize(
    "parse", [ranges.parse_range, ranges.parse_content_range, ranges.parse_if_range]
)
def test_surrogate_does_not_escape_or_chain(parse):
    with pytest.raises(ranges.RangeError) as error:
        parse("bytes=0-1\ud800")
    assert error.value.code == "invalid"
    assert error.value.__suppress_context__
    assert error.value.__cause__ is None


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("bytes=9-1,0-18446744073709551616", "overflow"),
        ("bytes=x," + "0-1," * 130, "invalid"),
        ("bytes=18446744073709551616-," + "0-1," * 130, "overflow"),
        ("bytes=9-1," + "0-1," * 130, "too-large"),
        ("bytes=9-1", "invalid"),
    ],
)
def test_range_error_precedence(value, code):
    with pytest.raises(ranges.RangeError) as error:
        ranges.parse_range(value)
    assert error.value.code == code


def test_constructor_validation():
    assert ranges.ByteRange(9, 1).resolve(20) is None
    for args in [(None, None), (-1, None), (None, 2**64)]:
        with pytest.raises(ranges.RangeError):
            ranges.ByteRange(*args)
    for members in [(), (ranges.ByteRange(9, 1),)]:
        with pytest.raises(ranges.RangeError, match="invalid"):
            ranges.Range(members)
    with pytest.raises(ranges.RangeError, match="too-large"):
        ranges.Range((ranges.ByteRange(0, 1),) * 129)
    for args in [((5, 4), 3), ((0, 3), 3), (None, None), ((-1, 0), None), (None, 2**64)]:
        with pytest.raises(ranges.RangeError):
            ranges.ContentRange(*args)
    with pytest.raises(ranges.RangeError):
        ranges.IfRange("a\r\nX: b")


def test_error_messages_and_exports():
    messages = {
        "invalid": "Check the syntax and byte positions of the HTTP range field.",
        "overflow": "Use byte positions and lengths no greater than 18446744073709551615.",
        "unsupported-unit": "Use bytes as the range unit.",
        "too-large": "Limit the field to 16384 bytes and the range list to 128 entries.",
        "weak-validator": "Use a strong entity tag for If-Range.",
    }
    for code, message in messages.items():
        assert str(ranges.RangeError(code)) == f"{code}: {message}"
    assert set(ranges.__all__) == {
        "ByteRange",
        "Range",
        "ContentRange",
        "IfRange",
        "RangeError",
        "parse_range",
        "parse_content_range",
        "parse_if_range",
    }


def test_range_documentation():
    root = Path(__file__).parent.parent
    readme = (root / "README.md").read_text()
    accessibility = (root / "ACCESSIBILITY.md").read_text()
    for code in ("invalid", "overflow", "unsupported-unit", "too-large", "weak-validator"):
        assert code in ranges.RangeError.__doc__
        assert f"`{code}`" in readme
    for limit in ("16384", "128"):
        assert limit in ranges.RangeError.__doc__
        assert limit in readme
    assert "U+00FF" in ranges.parse_if_range.__doc__
    assert "13.1.5" in ranges.parse_if_range.__doc__
    assert "RangeError" in accessibility
    assert "Range refusal words and input exclusion | Pass" in accessibility
    assert "Screen reader | Blocked" in accessibility
