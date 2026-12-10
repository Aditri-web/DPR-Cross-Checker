"""Chainage, code, and text normalisation utilities with audit logging."""

from __future__ import annotations

import re

_CHAINAGE_RE = re.compile(
    r"^\s*(?:km|ch\.?|chainage)?\s*(\d+)\s*[+./]\s*(\d+(?:\.\d+)?)\s*$",
    re.IGNORECASE,
)


def parse_chainage_m(raw: str) -> int:
    """Convert a chainage string (e.g. '116+670', 'Km 116+670', '116.670', '116/670') to integer metres.

    Raises ValueError if the string cannot be parsed.
    """
    if not isinstance(raw, str):
        raise ValueError(f"Chainage must be a string, got {type(raw).__name__}")
    match = _CHAINAGE_RE.match(raw)
    if not match:
        raise ValueError(f"Unrecognised chainage format: {raw!r}")
    km = int(match.group(1))
    m_part = float(match.group(2))
    return int(round(km * 1000 + m_part))


def format_chainage(metres: int) -> str:
    """Format integer metres as 'KKK+MMM' (e.g. 116670 -> '116+670')."""
    km = metres // 1000
    rem = metres % 1000
    return f"{km}+{rem:03d}"


def normalise_code(raw: str) -> str:
    """Normalise a TCS or item code: uppercase, trim, unify separators.

    Examples: 'TCS-7(A)', 'TCS 7A', 'TCS-7A' -> 'TCS-7A'.
    """
    s = raw.strip().upper()
    # Remove parentheses around suffix letters like TCS-7(A) -> TCS-7A
    s = re.sub(r"\(([A-Z0-9]+)\)", r"\1", s)
    # Collapse spaces/underscores/hyphens into a single hyphen
    s = re.sub(r"[\s_]+", "-", s)
    s = re.sub(r"-{2,}", "-", s)
    return s


def normalise_text(raw: str) -> tuple[str, list[str]]:
    """Normalise description text for comparison, returning (normalised_text, normalisation_log)."""
    logs: list[str] = []
    s = raw.strip().lower()
    if s != raw:
        logs.append("trimmed_and_lowercased")

    # Unify comparison symbols
    if "≤" in s or "≥" in s:
        s = s.replace("≤", "<=").replace("≥", ">=")
        logs.append("unified_inequality_symbols")

    # Unify metre unit variants
    s_new = re.sub(r"\b(\d+(?:\.\d+)?)\s*(?:metres?|meters?|m)\b", r"\1 m", s)
    if s_new != s:
        s = s_new
        logs.append("unified_metre_units")

    # Collapse whitespace
    s_new = re.sub(r"\s+", " ", s).strip()
    if s_new != s:
        s = s_new
        logs.append("collapsed_whitespace")

    return s, logs
