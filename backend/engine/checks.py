"""Pure check functions for the deterministic rule engine."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from backend.engine.features import compare_features
from backend.register.chainage import format_chainage
from backend.register.models import AssetMention, BoqItem, Document, Fact, ScheduleRow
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
    """The same description and unit listed twice inside one estimate section.

    Different sections (sub-estimates) legitimately restate the same item, so
    the section is part of the key.
    """
    seen: dict[tuple[str, str, str], BoqItem] = {}
    findings: list[RawFinding] = []
    for item in boq_items:
        if item.is_subtotal or item.is_grand_total:
            continue
        key = (item.section, item.description_norm, item.unit.strip().lower())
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


def _doc_type_of(mention: AssetMention, documents: dict[str, Document]) -> str:
    doc = documents.get(mention.document_id)
    return doc.type if doc else "unknown"


def _code_family(code: str) -> str:
    """'TCS-7A' -> 'TCS-7'. Drawings label a family; schedules split it by letter."""
    match = re.match(r"(TCS-\d+)", code.upper().replace(" ", ""))
    return match.group(1) if match else code.upper().replace(" ", "")


def _covers(code: str, codes: set[str]) -> bool:
    """True when `codes` accounts for `code`, in either direction.

    Drawings label a family (TCS-11) while a schedule may split it (TCS-11A,
    TCS-11B); either way the family is represented.
    """
    if code in codes or _code_family(code) in codes:
        return True
    family = _code_family(code)
    return any(_code_family(c) == family for c in codes)


def check_asset_presence(
    asset_mentions: list[AssetMention],
    documents: dict[str, Document],
    rule: Rule,
    **_: Any,
) -> list[RawFinding]:
    """A TCS code used by one supplied document but absent from another type.

    Only runs when at least two of the required document types were actually
    ingested: a document that was never uploaded is not a discrepancy.
    """
    required_types = rule.params.get("required_doc_types", [])
    if not required_types or not asset_mentions:
        return []

    present: dict[str, set[str]] = defaultdict(set)
    for m in asset_mentions:
        if m.asset_id:
            present[_doc_type_of(m, documents)].add(m.asset_id)

    compared_types = [t for t in required_types if present.get(t)]
    if len(compared_types) < 2:
        return []

    all_codes = sorted({m.asset_id for m in asset_mentions if m.asset_id})
    findings: list[RawFinding] = []
    for asset_id in all_codes:
        for req_type in compared_types:
            if _covers(asset_id, present[req_type]):
                continue
            rep = next(
                (
                    m
                    for m in asset_mentions
                    if m.asset_id == asset_id
                    and _doc_type_of(m, documents) != req_type
                ),
                None,
            )
            if rep is None:
                continue
            doc = documents.get(rep.document_id)
            present_doc_name = doc.name if doc else rep.document_id
            has_ch = bool(rep.ch_start_m or rep.ch_end_m)
            loc = (
                f"Ch {format_chainage(rep.ch_start_m)} to {format_chainage(rep.ch_end_m)}"
                if has_ch
                else f"page {rep.source_ref_id}"
            )
            findings.append(
                {
                    "location": f"{asset_id}, {loc}",
                    "evidence_a": {
                        "source_ref_id": rep.source_ref_id,
                        "value": f"{asset_id} appears in {present_doc_name} "
                        f"({len(present[req_type])} {req_type} code(s) found)",
                    },
                    "evidence_b": {
                        "source_ref_id": rep.source_ref_id,
                        "value": f"No {asset_id} (or family {_code_family(asset_id)}) "
                        f"in any {req_type} document",
                    },
                    "template_vars": {
                        "asset_type": "TCS section",
                        "asset_id": asset_id,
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
    documents: dict[str, Document],
    rule: Rule,
    **_: Any,
) -> list[RawFinding]:
    """One TCS code covering a different chainage range in two documents."""
    tol = int(rule.params.get("tolerance_m", 50))
    by_code_doc: dict[tuple[str, str], list[AssetMention]] = defaultdict(list)
    for m in asset_mentions:
        if not m.asset_id or not (m.ch_start_m or m.ch_end_m):
            continue
        by_code_doc[(m.asset_id, m.document_id)].append(m)

    # A code that recurs at several places (a typical section used many times)
    # has no single chainage, so its min/max extent is not comparable.
    by_code: dict[str, list[tuple[str, int, int, AssetMention]]] = defaultdict(list)
    for (code, doc_id), mentions in by_code_doc.items():
        if len(mentions) != 1:
            continue
        only = mentions[0]
        by_code[code].append((doc_id, only.ch_start_m, only.ch_end_m, only))

    findings: list[RawFinding] = []
    for code, entries in sorted(by_code.items()):
        if len(entries) < 2:
            continue
        doc_a, start_a, end_a, rep_a = entries[0]
        for doc_b, start_b, end_b, rep_b in entries[1:]:
            diff = max(abs(start_a - start_b), abs(end_a - end_b))
            if diff <= tol:
                continue
            ch_a = f"{format_chainage(start_a)} to {format_chainage(end_a)}"
            ch_b = f"{format_chainage(start_b)} to {format_chainage(end_b)}"
            name_a = documents[doc_a].name if doc_a in documents else doc_a
            name_b = documents[doc_b].name if doc_b in documents else doc_b
            findings.append(
                {
                    "location": f"{code}, Ch {ch_a} vs {ch_b}",
                    "evidence_a": {
                        "source_ref_id": rep_a.source_ref_id,
                        "value": f"{code} at {ch_a} in {name_a}",
                    },
                    "evidence_b": {
                        "source_ref_id": rep_b.source_ref_id,
                        "value": f"{code} at {ch_b} in {name_b}",
                    },
                    "template_vars": {
                        "asset_type": f"TCS section {code}",
                        "ch_a": ch_a,
                        "ch_b": ch_b,
                        "diff_m": diff,
                    },
                    "confidence": _confidence_from_scores(
                        rep_a.confidence, rep_b.confidence
                    ),
                }
            )
            break
    return findings


def _code_lengths_by_source(
    asset_mentions: list[AssetMention], documents: dict[str, Document]
) -> dict[str, dict[str, dict[str, Any]]]:
    """Per TCS code, the length each (document, sheet) source claims for it."""
    grouped: dict[tuple[str, str, str], list[AssetMention]] = defaultdict(list)
    for m in asset_mentions:
        attrs = m.attributes_json or {}
        length = attrs.get("length_m")
        if not m.asset_id or isinstance(length, bool):
            continue
        if not isinstance(length, (int, float)):
            continue
        grouped[(m.asset_id, m.document_id, str(attrs.get("sheet", "")))].append(m)

    out: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for (code, doc_id, sheet), mentions in grouped.items():
        totals = [
            m for m in mentions if (m.attributes_json or {}).get("row_kind") == "summary_total"
        ]
        chosen = totals or mentions
        length = sum(float(m.attributes_json["length_m"]) for m in chosen)
        doc = documents.get(doc_id)
        label = f"{doc.name if doc else doc_id}" + (f" [{sheet}]" if sheet else "")
        out[code][label] = {
            "document_id": doc_id,
            "length_m": round(length),
            "source_ref_id": chosen[0].source_ref_id,
        }
    return out


def _source_extents(
    asset_mentions: list[AssetMention], documents: dict[str, Document]
) -> dict[str, tuple[int, int] | None]:
    """Chainage extent of each (document, sheet) source, keyed like length labels.

    ``None`` means the source carries no chainage at all (a summary sheet), which
    is treated as covering the whole project.
    """
    grouped: dict[tuple[str, str], list[AssetMention]] = defaultdict(list)
    for m in asset_mentions:
        attrs = m.attributes_json or {}
        length = attrs.get("length_m")
        if isinstance(length, bool) or not isinstance(length, (int, float)):
            continue
        grouped[(m.document_id, str(attrs.get("sheet", "")))].append(m)

    out: dict[str, tuple[int, int] | None] = {}
    for (doc_id, sheet), mentions in grouped.items():
        doc = documents.get(doc_id)
        label = f"{doc.name if doc else doc_id}" + (f" [{sheet}]" if sheet else "")
        chained = [m for m in mentions if (m.ch_start_m or m.ch_end_m)]
        if not chained:
            out.setdefault(label, None)
            continue
        start = min(m.ch_start_m for m in chained)
        end = max(m.ch_end_m for m in chained)
        prev = out.get(label)
        out[label] = (min(start, prev[0]), max(end, prev[1])) if prev else (start, end)
    return out


def check_code_length_mismatch(
    asset_mentions: list[AssetMention],
    documents: dict[str, Document],
    rule: Rule,
    **_: Any,
) -> list[RawFinding]:
    """The same TCS code has a different total length in two documents/sheets.

    Totals are only comparable between sources that cover the same stretch of
    corridor, and only across documents: two sheets of one workbook are a
    roll-up of each other, so a sheet that covers part of the corridor will
    never match the workbook summary and that shortfall is reported by the
    coverage check instead.
    """
    tol = int(rule.params.get("tolerance_m", 5))
    extents = _source_extents(asset_mentions, documents)
    known = [e for e in extents.values() if e]
    full = (min(e[0] for e in known), max(e[1] for e in known)) if known else None

    def _partial(extent: tuple[int, int] | None) -> bool:
        if extent is None or full is None:
            return False
        return extent[0] - full[0] > tol or full[1] - extent[1] > tol

    findings: list[RawFinding] = []
    for code, sources in sorted(_code_lengths_by_source(asset_mentions, documents).items()):
        if len(sources) < 2:
            continue
        items = list(sources.items())
        label_a, a = items[0]
        for label_b, b in items[1:]:
            if a["document_id"] == b["document_id"]:
                continue
            diff = abs(a["length_m"] - b["length_m"])
            if diff <= tol:
                continue
            if _partial(extents.get(label_a)) or _partial(extents.get(label_b)):
                continue
            findings.append(
                {
                    "location": f"{code}, {a['length_m']} m vs {b['length_m']} m",
                    "evidence_a": {
                        "source_ref_id": a["source_ref_id"],
                        "value": f"{code} total {a['length_m']} m in {label_a}",
                    },
                    "evidence_b": {
                        "source_ref_id": b["source_ref_id"],
                        "value": f"{code} total {b['length_m']} m in {label_b}",
                    },
                    "template_vars": {
                        "code": code,
                        "length_a": a["length_m"],
                        "length_b": b["length_m"],
                        "diff_m": diff,
                        "source_a": label_a,
                        "source_b": label_b,
                    },
                    "confidence": "High",
                }
            )
            break
    return findings


def check_declared_length_mismatch(
    facts: list[Fact],
    documents: dict[str, Document],
    source_refs: dict[str, Any],
    rule: Rule,
    **_: Any,
) -> list[RawFinding]:
    """Two documents state different total project lengths."""
    tol = float(rule.params.get("tolerance_km", 0.001))
    per_doc: dict[str, list[Fact]] = defaultdict(list)
    for f in facts:
        if f.name != "project_length_km":
            continue
        ref = source_refs.get(f.source_ref_id)
        per_doc[ref.document_id if ref else "unknown"].append(f)

    entries: list[dict[str, Any]] = []
    for doc_id, items in per_doc.items():
        doc = documents.get(doc_id)
        values = sorted({float(f.value) for f in items})
        lowest = next(f for f in items if float(f.value) == values[0])
        highest = next(f for f in items if float(f.value) == values[-1])
        if len(values) > 1:
            entries.append(
                {
                    "label": doc.name if doc else doc_id,
                    "km": values[0],
                    "other_km": values[-1],
                    "fact": lowest,
                    "fact_b": highest,
                    "one_doc": True,
                }
            )
        else:
            entries.append(
                {
                    "label": doc.name if doc else doc_id,
                    "km": values[0],
                    "fact": lowest,
                    "one_doc": False,
                }
            )

    findings: list[RawFinding] = []
    for entry in entries:
        if entry["one_doc"]:
            diff = abs(entry["km"] - entry["other_km"])
            if diff <= tol:
                continue
            findings.append(
                {
                    "location": "Project length",
                    "evidence_a": {
                        "source_ref_id": entry["fact"].source_ref_id,
                        "value": f"{entry['km']:.3f} km stated in {entry['label']}",
                    },
                    "evidence_b": {
                        "source_ref_id": entry["fact_b"].source_ref_id,
                        "value": f"{entry['other_km']:.3f} km stated in the same document",
                    },
                    "template_vars": {
                        "length_a": f"{entry['km']:.3f}",
                        "length_b": f"{entry['other_km']:.3f}",
                        "diff_km": f"{diff:.3f}",
                        "doc_a": entry["label"],
                        "doc_b": "the same document",
                    },
                    "confidence": "Medium",
                }
            )

    if len(entries) < 2:
        return findings

    first = entries[0]
    for other in entries[1:]:
        diff = abs(first["km"] - other["km"])
        if diff <= tol:
            continue
        findings.append(
            {
                "location": "Project length",
                "evidence_a": {
                    "source_ref_id": first["fact"].source_ref_id,
                    "value": f"{first['km']:.3f} km stated in {first['label']}",
                },
                "evidence_b": {
                    "source_ref_id": other["fact"].source_ref_id,
                    "value": f"{other['km']:.3f} km stated in {other['label']}",
                },
                "template_vars": {
                    "length_a": f"{first['km']:.3f}",
                    "length_b": f"{other['km']:.3f}",
                    "diff_km": f"{diff:.3f}",
                    "doc_a": first["label"],
                    "doc_b": other["label"],
                },
                "confidence": "Medium",
            }
        )
    return findings


def check_schedule_coverage(
    asset_mentions: list[AssetMention],
    facts: list[Fact],
    documents: dict[str, Document],
    rule: Rule,
    **_: Any,
) -> list[RawFinding]:
    """A chainage-bearing schedule does not cover the declared project limits."""
    tol = int(rule.params.get("tolerance_m", 10))

    declared: dict[str, Fact] = {}
    for f in facts:
        if f.name in ("chainage_start_m", "chainage_end_m") and f.name not in declared:
            declared[f.name] = f
    if len(declared) < 2:
        return []
    project_start = int(float(declared["chainage_start_m"].value))
    project_end = int(float(declared["chainage_end_m"].value))
    declared_total = project_end - project_start
    if declared_total <= 0:
        return []

    per_doc: dict[str, list[AssetMention]] = defaultdict(list)
    for m in asset_mentions:
        if m.ch_start_m or m.ch_end_m:
            per_doc[m.document_id].append(m)
    if not per_doc:
        return []

    findings: list[RawFinding] = []
    for doc_id, mentions in per_doc.items():
        start = min(m.ch_start_m for m in mentions)
        end = max(m.ch_end_m for m in mentions)
        gaps: list[tuple[int, int]] = []
        if start - project_start > tol:
            gaps.append((project_start, start))
        if project_end - end > tol:
            gaps.append((end, project_end))
        if not gaps:
            continue
        doc = documents.get(doc_id)
        label = doc.name if doc else doc_id
        covered = end - start
        findings.append(
            {
                "location": f"{label}, Ch {format_chainage(start)} to {format_chainage(end)}",
                "evidence_a": {
                    "source_ref_id": mentions[0].source_ref_id,
                    "value": f"{label} covers Ch {format_chainage(start)} to "
                    f"{format_chainage(end)} ({covered} m)",
                },
                "evidence_b": {
                    "source_ref_id": declared["chainage_start_m"].source_ref_id,
                    "value": f"Project limits declared as "
                    f"{format_chainage(project_start)} to {format_chainage(project_end)} "
                    f"({declared_total} m)",
                },
                "template_vars": {
                    "doc": label,
                    "covered_m": covered,
                    "declared_m": declared_total,
                    "missing_m": declared_total - covered,
                    "gaps": "; ".join(
                        f"{format_chainage(a)} to {format_chainage(b)}" for a, b in gaps
                    ),
                },
                "confidence": "High",
            }
        )
    return findings


def check_boq_error_cells(
    facts: list[Fact],
    documents: dict[str, Document],
    source_refs: dict[str, Any],
    rule: Rule,
    **_: Any,
) -> list[RawFinding]:
    """Cost workbooks that still contain spreadsheet error values.

    One observation per workbook: an officer needs to know the estimate was
    issued with broken formulas, not see 30 rows about it.
    """
    by_doc: dict[str, list[Fact]] = defaultdict(list)
    for f in facts:
        if f.name != "boq_error_cell":
            continue
        ref = source_refs.get(f.source_ref_id)
        doc_id = ref.document_id if ref else "unknown"
        by_doc[doc_id].append(f)
    if not by_doc:
        return []

    findings: list[RawFinding] = []
    for doc_id, items in by_doc.items():
        per_sheet: dict[str, list[Fact]] = defaultdict(list)
        for f in items:
            per_sheet[f.value.split("!", 1)[0]].append(f)
        worst = sorted(per_sheet.items(), key=lambda kv: -len(kv[1]))[:5]
        doc = documents.get(doc_id)
        label = doc.name if doc else doc_id
        breakdown = ", ".join(f"{sheet} ({len(rows)})" for sheet, rows in worst)
        sample = ", ".join(f.value.split("=", 1)[0] for f in items[:3])
        findings.append(
            {
                "location": f"{label}, {len(per_sheet)} sheet(s)",
                "evidence_a": {
                    "source_ref_id": items[0].source_ref_id,
                    "value": f"{len(items)} spreadsheet error cell(s) across "
                    f"{len(per_sheet)} sheet(s): {breakdown}",
                },
                "evidence_b": {
                    "source_ref_id": items[0].source_ref_id,
                    "value": f"First error cells: {sample}",
                },
                "template_vars": {
                    "sheet": breakdown,
                    "count": len(items),
                    "sample": sample,
                },
                "confidence": "High",
            }
        )
    return findings


def check_description_vs_title(
    asset_mentions: list[AssetMention],
    documents: dict[str, Document],
    rule: Rule,
    **_: Any,
) -> list[RawFinding]:
    """The schedule's description and the drawing's title contradict each other.

    Both texts describe the same typical section. Only explicit contradictions
    are reported: a feature the drawing title omits is not a contradiction, but
    "with" against "without", a different side, a different width or a different
    embankment band is.
    """
    descriptions: dict[str, AssetMention] = {}
    for m in asset_mentions:
        attrs = m.attributes_json or {}
        if attrs.get("doc_kind") == "technical_schedule" and attrs.get("description"):
            descriptions.setdefault(m.asset_id, m)

    titles: dict[str, list[AssetMention]] = defaultdict(list)
    for m in asset_mentions:
        attrs = m.attributes_json or {}
        if attrs.get("doc_kind") == "drawing" and attrs.get("title"):
            titles[m.asset_id].append(m)

    findings: list[RawFinding] = []
    for code, described in sorted(descriptions.items()):
        sheets = titles.get(code)
        confidence = "High"
        if not sheets:
            # A drawing may label only the family while the schedule splits it.
            sheets = titles.get(_code_family(code))
            confidence = "Medium"
        if not sheets:
            continue
        description = str(described.attributes_json["description"])
        for sheet in sheets:
            title = str(sheet.attributes_json["title"])
            diffs = compare_features(description, title)
            if not diffs:
                continue
            aspects = "; ".join(
                f"{d['aspect']} (schedule: {d['schedule']}, title: {d['title']})"
                for d in diffs
            )
            severity = (
                "Minor" if all(d["feature"] == "embankment" for d in diffs) else "Major"
            )
            sheet_page = sheet.attributes_json.get("sheet_page")
            has_ch = bool(described.ch_start_m or described.ch_end_m)
            location = (
                f"{code}, Ch {format_chainage(described.ch_start_m)} to "
                f"{format_chainage(described.ch_end_m)}"
                if has_ch
                else code
            )
            findings.append(
                {
                    "location": location,
                    "severity": severity,
                    "evidence_a": {
                        "source_ref_id": described.source_ref_id,
                        "value": f'{code} description in the schedule: "{description}"',
                    },
                    "evidence_b": {
                        "source_ref_id": sheet.source_ref_id,
                        "value": f'Title block of the {code} sheet '
                        f"(page {sheet_page}): \"{title}\"",
                    },
                    "template_vars": {
                        "code": code,
                        "description": description,
                        "title": title,
                        "aspects": aspects,
                    },
                    "confidence": confidence,
                }
            )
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
    "code_length_mismatch": check_code_length_mismatch,
    "declared_length_mismatch": check_declared_length_mismatch,
    "schedule_coverage": check_schedule_coverage,
    "boq_error_cells": check_boq_error_cells,
    "description_vs_title": check_description_vs_title,
}
