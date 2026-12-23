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
        "range",
        "content_range",
        "if_range",
        "resolve",
    }
    assert VECTORS["version"] == 1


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
