"""Pure check functions for the deterministic rule engine."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from typing import Any

from backend.register.chainage import format_chainage
from backend.register.models import AssetMention, BoqItem, Document, ScheduleRow
from backend.rules.loader import Rule

RawFinding = dict[str, Any]


def _confidence_from_scores(*scores: float) -> str:
    low = min(scores) if scores else 1.0
    if low >= 0.85:
        return "High"
    if low >= 0.6:
        return "Medium"
    return "Low"


def check_length_equals_difference(
    rows: list[ScheduleRow], rule: Rule, **_: Any
) -> list[RawFinding]:
    tol = int(rule.params.get("tolerance_m", 0))
    findings: list[RawFinding] = []
    for row in rows:
        computed = row.ch_to_m - row.ch_from_m
        if abs(row.length_m - computed) > tol:
            findings.append(
                {
                    "location": f"{row.code_raw}, Ch {row.ch_from_raw} to {row.ch_to_raw}",
                    "evidence_a": {
                        "source_ref_id": row.source_ref_id,
                        "value": f"Stated length: {row.length_m} m",
                    },
                    "evidence_b": {
                        "source_ref_id": row.source_ref_id,
                        "value": f"Computed (To - From): {computed} m ({row.ch_to_raw} - {row.ch_from_raw})",
                    },
                    "template_vars": {
                        "stated_m": row.length_m,
                        "computed_m": computed,
                        "ch_from": row.ch_from_raw,
                        "ch_to": row.ch_to_raw,
                    },
                    "confidence": _confidence_from_scores(row.confidence),
                }
            )
    return findings


def check_contiguity(rows: list[ScheduleRow], rule: Rule, **_: Any) -> list[RawFinding]:
    tol = int(rule.params.get("tolerance_m", 0))
    ordered = sorted(rows, key=lambda r: (r.ch_from_m, r.ch_to_m))
    findings: list[RawFinding] = []
    for i in range(1, len(ordered)):
        prev_row = ordered[i - 1]
        curr_row = ordered[i]
        diff = curr_row.ch_from_m - prev_row.ch_to_m
        if abs(diff) > tol:
            relation = "gap" if diff > 0 else "overlap"
            findings.append(
                {
                    "location": f"Ch {prev_row.ch_to_raw} to {curr_row.ch_from_raw}",
                    "evidence_a": {
                        "source_ref_id": prev_row.source_ref_id,
                        "value": f"Row {prev_row.serial_no or i} ends at {prev_row.ch_to_raw}",
                    },
                    "evidence_b": {
                        "source_ref_id": curr_row.source_ref_id,
                        "value": f"Row {curr_row.serial_no or i + 1} starts at {curr_row.ch_from_raw}",
                    },
                    "template_vars": {
                        "relation": relation,
                        "diff_m": abs(diff),
                        "prev_to": prev_row.ch_to_raw,
                        "curr_from": curr_row.ch_from_raw,
                    },
                    "confidence": _confidence_from_scores(
                        prev_row.confidence, curr_row.confidence
                    ),
                }
            )
    return findings


def check_code_description_consistent(
    rows: list[ScheduleRow], rule: Rule, **_: Any
) -> list[RawFinding]:
    by_code: dict[str, list[ScheduleRow]] = defaultdict(list)
    for row in rows:
        by_code[row.code_norm].append(row)

    findings: list[RawFinding] = []
    for code, group in by_code.items():
        first = group[0]
        for other in group[1:]:
            if other.description_norm != first.description_norm:
                findings.append(
                    {
                        "location": f"{code}, Ch {other.ch_from_raw} to {other.ch_to_raw}",
                        "evidence_a": {
                            "source_ref_id": first.source_ref_id,
                            "value": f"{first.code_raw}: {first.description_raw}",
                        },
                        "evidence_b": {
                            "source_ref_id": other.source_ref_id,
                            "value": f"{other.code_raw}: {other.description_raw}",
                        },
                        "template_vars": {
                            "code": code,
                            "desc_a": first.description_raw,
                            "desc_b": other.description_raw,
                        },
                        "confidence": _confidence_from_scores(
                            first.confidence, other.confidence
                        ),
                    }
                )
                break
    return findings


def check_chainage_valid(
    rows: list[ScheduleRow], rule: Rule, **_: Any
) -> list[RawFinding]:
    findings: list[RawFinding] = []
    for row in rows:
        if row.ch_from_m >= row.ch_to_m:
            findings.append(
                {
                    "location": f"{row.code_raw}, Ch {row.ch_from_raw} to {row.ch_to_raw}",
                    "evidence_a": {
                        "source_ref_id": row.source_ref_id,
                        "value": f"From: {row.ch_from_raw} ({row.ch_from_m} m)",
                    },
                    "evidence_b": {
                        "source_ref_id": row.source_ref_id,
                        "value": f"To: {row.ch_to_raw} ({row.ch_to_m} m)",
                    },
                    "template_vars": {
                        "ch_from": row.ch_from_raw,
                        "ch_to": row.ch_to_raw,
                    },
                    "confidence": _confidence_from_scores(row.confidence),
                }
            )
    return findings


def check_line_arithmetic(
    boq_items: list[BoqItem], rule: Rule, **_: Any
) -> list[RawFinding]:
    tol_abs = float(rule.params.get("tolerance_abs", 1.0))
    tol_pct = float(rule.params.get("tolerance_pct", 0.0))
    findings: list[RawFinding] = []
    for item in boq_items:
        if item.is_subtotal or item.is_grand_total:
            continue
        computed = round(item.quantity * item.rate, 2)
        # Combined absolute + relative tolerance so large amounts aren't
        # flagged purely because of a fixed absolute threshold.
        allowed = tol_abs + tol_pct * abs(item.amount)
        if abs(computed - item.amount) > allowed:
            findings.append(
                {
                    "location": f"BOQ Item {item.item_code}",
                    "evidence_a": {
                        "source_ref_id": item.source_ref_id,
                        "value": f"Stated amount: {item.amount}",
                    },
                    "evidence_b": {
                        "source_ref_id": item.source_ref_id,
                        "value": f"Computed ({item.quantity} x {item.rate}): {computed}",
                    },
                    "template_vars": {
                        "item_code": item.item_code,
                        "quantity": item.quantity,
                        "rate": item.rate,
                        "computed_amount": computed,
                        "stated_amount": item.amount,
                    },
                    "confidence": _confidence_from_scores(item.confidence),
                }
            )
    return findings


def check_duplicate_items(
    boq_items: list[BoqItem], rule: Rule, **_: Any
) -> list[RawFinding]:
    seen: dict[tuple[str, str], BoqItem] = {}
    findings: list[RawFinding] = []
    for item in boq_items:
        if item.is_subtotal or item.is_grand_total:
            continue
        key = (item.description_norm, item.unit.strip().lower())
        if key in seen:
            first = seen[key]
            findings.append(
                {
                    "location": f"BOQ Items {first.item_code} & {item.item_code}",
                    "evidence_a": {
                        "source_ref_id": first.source_ref_id,
                        "value": f"{first.item_code}: {first.description_raw} ({first.unit})",
                    },
                    "evidence_b": {
                        "source_ref_id": item.source_ref_id,
                        "value": f"{item.item_code}: {item.description_raw} ({item.unit})",
                    },
                    "template_vars": {
                        "unit": item.unit,
                        "item_a": first.item_code,
                        "item_b": item.item_code,
                    },
                    "confidence": _confidence_from_scores(
                        first.confidence, item.confidence
                    ),
                }
            )
        else:
            seen[key] = item
    return findings


def check_asset_presence(
    asset_mentions: list[AssetMention],
    documents: dict[str, Document],
    rule: Rule,
    **_: Any,
) -> list[RawFinding]:
    required_types = rule.params.get("required_doc_types", [])
    if not required_types or not asset_mentions:
        return []

    by_asset: dict[str, list[AssetMention]] = defaultdict(list)
    for m in asset_mentions:
        if m.asset_id:
            by_asset[m.asset_id].append(m)

    findings: list[RawFinding] = []
    for asset_id, mentions in by_asset.items():
        present_types = {
            documents[m.document_id].type
            for m in mentions
            if m.document_id in documents
        }
        for req_type in required_types:
            if req_type not in present_types:
                rep = mentions[0]
                present_doc_name = (
                    documents[rep.document_id].name
                    if rep.document_id in documents
                    else rep.document_id
                )
                loc = f"Ch {format_chainage(rep.ch_start_m)} to {format_chainage(rep.ch_end_m)}"
                findings.append(
                    {
                        "location": f"{rep.type} ({asset_id}), {loc}",
                        "evidence_a": {
                            "source_ref_id": rep.source_ref_id,
                            "value": f"{rep.type} at {loc} in {present_doc_name}",
                        },
                        "evidence_b": {
                            "source_ref_id": rep.source_ref_id,
                            "value": f"Not found in any {req_type} document",
                        },
                        "template_vars": {
                            "asset_type": rep.type,
                            "location": loc,
                            "present_doc": present_doc_name,
                            "missing_doc_type": req_type,
                        },
                        "confidence": _confidence_from_scores(rep.confidence),
                    }
                )
    return findings


def check_asset_chainage_match(
    asset_mentions: list[AssetMention],
    rule: Rule,
    **_: Any,
) -> list[RawFinding]:
    tol = int(rule.params.get("tolerance_m", 50))
    by_asset: dict[str, list[AssetMention]] = defaultdict(list)
    for m in asset_mentions:
        if m.asset_id:
            by_asset[m.asset_id].append(m)

    findings: list[RawFinding] = []
    for asset_id, mentions in by_asset.items():
        if len(mentions) < 2:
            continue
        first = mentions[0]
        for other in mentions[1:]:
            diff_start = abs(first.ch_start_m - other.ch_start_m)
            diff_end = abs(first.ch_end_m - other.ch_end_m)
            max_diff = max(diff_start, diff_end)
            if max_diff > tol:
                ch_a = f"{format_chainage(first.ch_start_m)} to {format_chainage(first.ch_end_m)}"
                ch_b = f"{format_chainage(other.ch_start_m)} to {format_chainage(other.ch_end_m)}"
                findings.append(
                    {
                        "location": f"{first.type} ({asset_id}), {ch_a}",
                        "evidence_a": {
                            "source_ref_id": first.source_ref_id,
                            "value": f"Chainage: {ch_a}",
                        },
                        "evidence_b": {
                            "source_ref_id": other.source_ref_id,
                            "value": f"Chainage: {ch_b}",
                        },
                        "template_vars": {
                            "asset_type": first.type,
                            "ch_a": ch_a,
                            "ch_b": ch_b,
                            "diff_m": max_diff,
                        },
                        "confidence": _confidence_from_scores(
                            first.confidence, other.confidence
                        ),
                    }
                )
                break
    return findings


CHECK_REGISTRY: dict[str, Callable[..., list[RawFinding]]] = {
    "length_equals_difference": check_length_equals_difference,
    "contiguity": check_contiguity,
    "code_description_consistent": check_code_description_consistent,
    "chainage_valid": check_chainage_valid,
    "line_arithmetic": check_line_arithmetic,
    "duplicate_items": check_duplicate_items,
    "asset_presence": check_asset_presence,
    "asset_chainage_match": check_asset_chainage_match,
}
