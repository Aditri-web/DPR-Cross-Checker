"""Unit tests for reading design claims out of TCS descriptions and titles."""

from __future__ import annotations

import pytest

from backend.engine.features import compare_features, parse_features


def test_reads_width_and_side() -> None:
    features = parse_features("RS Wall Approach with 5.5m Connecting Road on RHS")

    assert features["connecting_road"] == {"present": True, "width_m": 5.5, "side": "rhs"}


def test_reads_negation() -> None:
    features = parse_features(
        "4-LANE CARRIAGEWAY VUP APPROACH WITH FULL HEIGHT RE WALL WITHOUT CONNECTING ROAD"
    )

    assert features["connecting_road"]["present"] is False


def test_reads_both_sides_and_one_side() -> None:
    assert parse_features("RS Wall Approach with 7.5m Slip Roads Both Sides")[
        "slip_road"
    ]["side"] == "both"
    assert parse_features("Four-Lane with 7.50m Service Road on One Side")[
        "service_road"
    ]["side"] == "one"


def test_reads_embankment_band() -> None:
    assert parse_features("Four-Lane with Depressed Median and Embankment Height < 3.0m")[
        "embankment"
    ] == {"operator": "lt", "height_m": 3.0}
    assert parse_features("Cutting in Existing Alignment") == {}


def test_opposite_connecting_road_wording_is_a_contradiction() -> None:
    diffs = compare_features(
        "RS Wall Approach with 5.5m Connecting Road on RHS",
        "4-LANE VUP APPROACH WITH FULL HEIGHT RE WALL WITHOUT CONNECTING ROAD",
    )

    assert [d["feature"] for d in diffs] == ["connecting_road"]
    assert diffs[0]["schedule"] == "with"
    assert diffs[0]["title"] == "without"


def test_omitted_feature_is_not_a_contradiction() -> None:
    # The title says nothing about a service road; that is not a disagreement.
    diffs = compare_features(
        "Built-up Section with 5.50m Service Road on Both Side",
        "4-LANE CARRIAGEWAY WITH NJCB IN MEDIAN - BUILT-UP SECTION",
    )

    assert diffs == []


def test_width_and_side_differences_are_both_reported() -> None:
    diffs = compare_features(
        "Two-Lane Flyover with 5.50m Slip Road on LHS and Two-Lane at Grade Carriageway on RHS",
        "2-LANE FLYOVER WITH 7.5 M. SLIP ROAD ON R.H.S & 2 LANE AT GRADE "
        "CARRIAGEWAY ON R.H.S",
    )

    aspects = {d["aspect"] for d in diffs}
    assert "the slip road side" in aspects
    assert "the slip road width" in aspects
    # The at-grade carriageway is on the RHS in both texts.
    assert "the side of the at-grade carriageway" not in aspects


@pytest.mark.parametrize(
    ("description", "title"),
    [
        (
            "RS Wall Approach with 7.5m Slip Roads Both Sides",
            "FOUR LANE VUP APPROACH WITH FULL HEIGHT RE WALL WITH 7.5 M WIDE SLIP ROAD ON BOTH SIDE",
        ),
        (
            "Four-Lane with 7.5m Service Road on Both Side",
            "4-LANE CARRIAGEWAY WITH NJCB IN MEDIAN AND 7.5 M SERVICE ROAD ON BOTH SIDES",
        ),
    ],
)
def test_matching_texts_produce_no_finding(description: str, title: str) -> None:
    assert compare_features(description, title) == []
