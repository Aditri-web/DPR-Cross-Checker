"""Read the design claims in a TCS description or drawing title.

The schedule and the drawing title describe the same typical section in words.
This module turns both texts into the same small set of attributes so they can
be compared, and only compares attributes that both texts state explicitly:
an omission in one text is not a contradiction.
"""

from __future__ import annotations

import re
from typing import Any

# Words that sit in front of the feature name and can negate it.
_NEGATIONS = re.compile(r"\bWITHOUT\b|\bNO\b")

_WIDTH_BEFORE = re.compile(r"(\d+(?:\.\d+)?)\s*M(?:\.|\b)")

_SIDE_WORDS = (
    ("BOTH SIDES", "both"),
    ("BOTH SIDE", "both"),
    ("ONE SIDES", "one"),
    ("ONE SIDE", "one"),
    ("LHS", "lhs"),
    ("L.H.S", "lhs"),
    ("LEFT", "lhs"),
    ("RHS", "rhs"),
    ("R.H.S", "rhs"),
    ("RIGHT", "rhs"),
)

_EMBANKMENT = re.compile(
    r"EMBANKMENT(?:\s+HEIGHT)?\s*(<=|>=|=>|≤|≥|<|>)\s*(\d+(?:\.\d+)?)"
)

_OPERATORS = {
    "<=": "le",
    "≤": "le",
    "<": "lt",
    ">=": "ge",
    "≥": "ge",
    ">": "gt",
    "=>": "ge",
}

_FEATURES = {
    "connecting_road": "CONNECTING ROAD",
    "slip_road": "SLIP ROAD",
    "service_road": "SERVICE ROAD",
}

# After a feature name the side is read until the text moves on to something
# else, so "SLIP ROAD ON RHS & 2 LANE ... ON LHS" yields RHS, not LHS.
_SIDE_STOP = re.compile(r"\s*(?:&|\bAND\b|,|;|\bAT GRADE\b|\bCARRIAGEWAY\b)")
# The at-grade carriageway's side follows the word "carriageway", not precedes it.
_AT_GRADE_STOP = re.compile(r"\s*(?:&|\bAND\b|,|;)")


def normalise_text(text: str) -> str:
    """Upper-case and unify the abbreviations used in schedules and titles."""
    flat = " ".join(str(text).upper().split())
    flat = flat.replace("R.H.S", "RHS").replace("L.H.S", "LHS")
    return flat


def _side_of(text: str) -> str | None:
    for word, side in _SIDE_WORDS:
        if word in text:
            return side
    return None


def _feature(text: str, keyword: str) -> dict[str, Any] | None:
    """Describe one feature as this text presents it, or None if unmentioned."""
    index = text.find(keyword)
    if index < 0:
        return None
    before = text[max(0, index - 45) : index]
    after = text[index + len(keyword) : index + len(keyword) + 45]
    after = _SIDE_STOP.split(after)[0]

    if _NEGATIONS.search(before[-30:]):
        return {"present": False, "width_m": None, "side": None}

    width = None
    matches = _WIDTH_BEFORE.findall(before)
    if matches:
        width = float(matches[-1])

    return {"present": True, "width_m": width, "side": _side_of(before + " " + after)}


def parse_features(text: str) -> dict[str, Any]:
    """Return the comparable design claims stated in one TCS text."""
    flat = normalise_text(text)
    out: dict[str, Any] = {}
    for name, keyword in _FEATURES.items():
        value = _feature(flat, keyword)
        if value is not None:
            out[name] = value

    at_grade = flat.find("AT GRADE")
    if at_grade >= 0:
        trailing = _AT_GRADE_STOP.split(flat[at_grade + len("AT GRADE") :][:45])[0]
        side = _side_of(trailing)
        if side:
            out["at_grade"] = {"side": side}

    embankment = _EMBANKMENT.search(flat)
    if embankment:
        key = _OPERATORS.get(embankment.group(1))
        if key:
            out["embankment"] = {
                "operator": key,
                "height_m": float(embankment.group(2)),
            }
    return out


_SIDE_LABEL = {"lhs": "LHS", "rhs": "RHS", "both": "both sides", "one": "one side"}
_OPERATOR_LABEL = {
    "le": "less than or equal to",
    "lt": "less than",
    "ge": "greater than or equal to",
    "gt": "greater than",
}


def _feature_label(name: str) -> str:
    return name.replace("_", " ")


def compare_features(
    description: str, title: str
) -> list[dict[str, str]]:
    """Explicit contradictions between a schedule description and a drawing title.

    Each entry is ``{"feature", "aspect", "schedule", "title"}``; empty means the
    two texts either agree or one of them is silent.
    """
    a = parse_features(description)
    b = parse_features(title)
    diffs: list[dict[str, str]] = []

    for name in _FEATURES:
        fa, fb = a.get(name), b.get(name)
        if not fa or not fb:
            continue
        if fa["present"] != fb["present"]:
            diffs.append(
                {
                    "feature": name,
                    "aspect": f"the {_feature_label(name)}",
                    "schedule": "without" if not fa["present"] else "with",
                    "title": "without" if not fb["present"] else "with",
                }
            )
            continue
        if not fa["present"]:
            continue

        if fa["side"] and fb["side"] and fa["side"] != fb["side"]:
            diffs.append(
                {
                    "feature": name,
                    "aspect": f"the {_feature_label(name)} side",
                    "schedule": _SIDE_LABEL.get(fa["side"], fa["side"]),
                    "title": _SIDE_LABEL.get(fb["side"], fb["side"]),
                }
            )
        if fa["width_m"] and fb["width_m"] and fa["width_m"] != fb["width_m"]:
            diffs.append(
                {
                    "feature": name,
                    "aspect": f"the {_feature_label(name)} width",
                    "schedule": f"{fa['width_m']:g} m",
                    "title": f"{fb['width_m']:g} m",
                }
            )

    ga, gb = a.get("at_grade"), b.get("at_grade")
    if ga and gb and ga["side"] != gb["side"]:
        diffs.append(
            {
                "feature": "at_grade",
                "aspect": "the side of the at-grade carriageway",
                "schedule": _SIDE_LABEL.get(ga["side"], ga["side"]),
                "title": _SIDE_LABEL.get(gb["side"], gb["side"]),
            }
        )

    ea, eb = a.get("embankment"), b.get("embankment")
    if ea and eb and (ea["operator"] != eb["operator"] or ea["height_m"] != eb["height_m"]):
        diffs.append(
            {
                "feature": "embankment",
                "aspect": "the embankment height band",
                "schedule": f"{_OPERATOR_LABEL.get(ea['operator'], ea['operator'])} "
                f"{ea['height_m']:g} m",
                "title": f"{_OPERATOR_LABEL.get(eb['operator'], eb['operator'])} "
                f"{eb['height_m']:g} m",
            }
        )
    return diffs
