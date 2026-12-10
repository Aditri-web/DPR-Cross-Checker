"""Unit tests for chainage, code, and text normalisation."""

import pytest

from backend.register.chainage import (
    format_chainage,
    normalise_code,
    normalise_text,
    parse_chainage_m,
)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("116+670", 116670),
        ("Km 116+670", 116670),
        ("116.670", 116670),
        ("116/670", 116670),
        ("Ch. 120+620", 120620),
        ("0+050", 50),
    ],
)
def test_parse_chainage_m(raw: str, expected: int) -> None:
    assert parse_chainage_m(raw) == expected


def test_parse_chainage_invalid() -> None:
    with pytest.raises(ValueError):
        parse_chainage_m("not-a-chainage")


def test_format_chainage() -> None:
    assert format_chainage(116670) == "116+670"
    assert format_chainage(50) == "0+050"


def test_normalise_code() -> None:
    assert normalise_code("TCS-7(A)") == "TCS-7A"
    assert normalise_code("tcs 7a") == "TCS-7A"
    assert normalise_code("  TCS-7A  ") == "TCS-7A"


def test_normalise_text() -> None:
    norm, logs = normalise_text("  Embankment ≤ 3.0m  with   shoulder ")
    assert norm == "embankment <= 3.0 m with shoulder"
    assert "unified_inequality_symbols" in logs
    assert "unified_metre_units" in logs
