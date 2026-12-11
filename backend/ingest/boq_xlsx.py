"""Extract schedule rows, per-code lengths, BOQ items and error cells from a cost workbook.

The sample cost estimate is one workbook with many sheets: a TCS schedule, a lane
configuration summary, per-item measurement/abstract sheets and a recap. Each is
treated as a source of claims about the same project, tagged with the sheet name
so cross-sheet disagreements can be reported.

The workbook is read once in read-only mode and each sheet's rows are kept in
memory, because re-opening cells sheet-by-sheet is roughly ten times slower.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter

from backend.register.db import RegisterDB
from backend.register.models import AssetMention, BoqItem, Document, Fact, SourceRef

_ERROR_VALUES = ("#REF!", "#N/A", "#DIV/0!", "#VALUE!", "#NAME?", "#NUM!", "#NULL!")


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace(",", "").strip()
    if not text or text in _ERROR_VALUES:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _looks_like_code(value: Any) -> str | None:
    text = _clean(value).upper()
    match = re.match(r"(TCS[\s\-]*\d+[A-C]?)\b", text)
    if not match:
        return None
    return match.group(1).replace(" ", "-")


def _find_header(
    rows: list[list[Any]], required: list[str], max_scan: int = 15
) -> tuple[int, dict[str, int]] | None:
    """Locate a header row and map every column name -> index (0-based).

    All header cells are mapped (not only the required ones) so callers can
    also read columns such as ``from``/``to`` that they did not require.
    """
    for row_idx, row in enumerate(rows[:max_scan], start=1):
        lowered = [str(c).strip().lower() if c is not None else "" for c in row]
        if not all(any(req in cell for cell in lowered) for req in required):
            continue
        mapping: dict[str, int] = {}
        for col_idx, cell in enumerate(lowered):
            if not cell:
                continue
            for part in re.split(r"[\n/]", cell):
                name = " ".join(part.split())
                if name and name not in mapping:
                    mapping[name] = col_idx
            if cell not in mapping:
                mapping[cell] = col_idx
        return row_idx, mapping
    return None


def _col(cols: dict[str, int], *names: str) -> int | None:
    """First column index whose header starts with (or contains) one of names."""
    for name in names:
        if name in cols:
            return cols[name]
    for name in names:
        for header, idx in cols.items():
            if header.startswith(name):
                return idx
    return None


def ingest_boq_workbook(
    xlsx_path: str | Path,
    db: RegisterDB,
    project_id: str,
    doc_id: str | None = None,
    name: str | None = None,
) -> dict:
    """Parse a road-works cost estimate workbook into the register."""
    path = Path(xlsx_path)
    doc_id = doc_id or f"doc-{path.stem}"
    doc_name = name or path.name
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)

    db.add_document(
        Document(
            id=doc_id,
            project_id=project_id,
            name=doc_name,
            type="boq",
            pages=len(wb.sheetnames),
            has_text_layer=True,
        )
    )

    def add_ref(ref_id: str, sheet: str, row: int) -> None:
        db.add_source_ref(
            SourceRef(
                id=ref_id,
                document_id=doc_id,
                page=0,
                table_ref=f"Sheet '{sheet}', row {row}",
            )
        )

    tcs_sheets: list[str] = []
    lane_sheets: list[str] = []
    boq_items = 0
    error_cells = 0
    by_sheet_errors: dict[str, int] = {}
    fact_seq = 0

    schedule_mentions = 0
    lane_mentions = 0

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        lowered = sheet_name.strip().lower()

        # 1. Chainage-keyed TCS schedule sheets ("TCS Schedule", "Old TCS", ...).
        header = _find_header(rows, ["chainage", "length", "tcs"])
        if header or ("tcs" in lowered and "schedule" in lowered):
            header = header or _find_header(rows, ["from", "to", "length"])
            if header:
                start_row, cols = header
                fr_idx = _col(cols, "from")
                to_idx = _col(cols, "to")
                len_idx = _col(cols, "length")
                code_idx = _col(cols, "tcs no", "tcs no.", "tcs", "tcs number")
                data_start = start_row + 1
                # Two-row header: a merged "Chainage" cell with From/To beneath it.
                if (fr_idx is None or to_idx is None) and start_row < len(rows):
                    sub_names = [
                        str(c).strip().lower() if c is not None else ""
                        for c in rows[start_row]
                    ]
                    if "from" in sub_names and "to" in sub_names:
                        fr_idx = sub_names.index("from")
                        to_idx = sub_names.index("to")
                        data_start = start_row + 2
                if None not in (fr_idx, to_idx, len_idx) and code_idx is not None:
                    tcs_sheets.append(sheet_name)
                    for offset, values in enumerate(rows[data_start - 1 :]):
                        row_idx = data_start + offset
                        width = len(values)
                        if max(fr_idx, to_idx, len_idx, code_idx) >= width:
                            continue
                        fr = _as_float(values[fr_idx])
                        to = _as_float(values[to_idx])
                        length = _as_float(values[len_idx])
                        code = _looks_like_code(values[code_idx])
                        if not code and width > 4:
                            code = _looks_like_code(values[4])
                        if fr is None or to is None or length is None or not code:
                            continue
                        # A chainage pair is metres (six digits) and ascending.
                        if fr < 1000 or to <= fr:
                            continue
                        ref_id = f"{doc_id}-{sheet_name}-r{row_idx}"
                        add_ref(ref_id, sheet_name, row_idx)
                        db.add_asset_mention(
                            AssetMention(
                                id=f"am-{doc_id}-{sheet_name}-r{row_idx}",
                                project_id=project_id,
                                asset_id=code,
                                document_id=doc_id,
                                type="tcs_section",
                                ch_start_m=round(fr),
                                ch_end_m=round(to),
                                attributes_json={
                                    "doc_kind": "boq",
                                    "sheet": sheet_name,
                                    "row": row_idx,
                                    "length_m": round(length),
                                    "has_chainage": True,
                                },
                                source_ref_id=ref_id,
                            )
                        )
                        schedule_mentions += 1

        # 2. Lane-configuration summaries: one length per TCS code.
        if "lane config" in lowered:
            header = _find_header(rows, ["tcs", "length"])
            if header:
                start_row, cols = header
                code_idx = _col(cols, "tcs no", "tcs no.", "tcs", "tcs number")
                total_idx = _col(cols, "total length")
                len_idx = _col(cols, "length", "length (km)")
                if code_idx is not None and (len_idx is not None or total_idx is not None):
                    lane_sheets.append(sheet_name)
                    for offset, values in enumerate(rows[start_row:]):
                        row_idx = start_row + 1 + offset
                        width = len(values)
                        if code_idx >= width:
                            continue
                        code = _looks_like_code(values[code_idx])
                        if not code:
                            continue
                        total = None
                        for idx in (total_idx, len_idx):
                            if idx is None or idx >= width:
                                continue
                            total = _as_float(values[idx])
                            if total:
                                break
                        if not total:
                            continue
                        ref_id = f"{doc_id}-{sheet_name}-r{row_idx}-total"
                        add_ref(ref_id, sheet_name, row_idx)
                        db.add_asset_mention(
                            AssetMention(
                                id=f"am-{doc_id}-{sheet_name}-r{row_idx}-total",
                                project_id=project_id,
                                asset_id=code,
                                document_id=doc_id,
                                type="tcs_section",
                                ch_start_m=0,
                                ch_end_m=0,
                                attributes_json={
                                    "doc_kind": "boq",
                                    "sheet": sheet_name,
                                    "row": row_idx,
                                    "length_m": round(total),
                                    "has_chainage": False,
                                    "row_kind": "summary_total",
                                },
                                source_ref_id=ref_id,
                            )
                        )
                        lane_mentions += 1

        # 3. Measurement/abstract sheets: quantity x rate = amount.
        if lowered.startswith(("abs", "mes")):
            header = _find_header(rows, ["quantity", "rate", "amount"])
            if header:
                start_row, cols = header
                qty_idx = _col(cols, "quantity")
                rate_idx = _col(cols, "rate")
                amt_idx = _col(cols, "amount")
                unit_idx = _col(cols, "unit", "unit.")
                if None not in (qty_idx, rate_idx, amt_idx):
                    for offset, values in enumerate(rows[start_row:]):
                        row_idx = start_row + 1 + offset
                        width = len(values)
                        if max(qty_idx, rate_idx, amt_idx) >= width:
                            continue
                        qty = _as_float(values[qty_idx])
                        rate = _as_float(values[rate_idx])
                        amount = _as_float(values[amt_idx])
                        if qty is None or rate is None or amount is None:
                            continue
                        # Header rows are often repeated column numbers ("1","2","3");
                        # an item line always has a real description.
                        desc_idx = next(
                            (
                                i
                                for i, v in enumerate(values)
                                if isinstance(v, str)
                                and len(v) > 15
                                and not v.strip().startswith("#")
                            ),
                            None,
                        )
                        if desc_idx is None:
                            continue
                        description = _clean(values[desc_idx])
                        ref_id = f"{doc_id}-{sheet_name}-r{row_idx}-item"
                        add_ref(ref_id, sheet_name, row_idx)
                        boq_items += 1
                        db.add_boq_item(
                            BoqItem(
                                id=f"bi-{doc_id}-{sheet_name}-r{row_idx}",
                                project_id=project_id,
                                section=sheet_name,
                                item_code=f"{sheet_name}!r{row_idx}",
                                description_raw=description,
                                description_norm=description.lower(),
                                unit=(
                                    _clean(values[unit_idx])
                                    if unit_idx is not None and unit_idx < width
                                    else ""
                                ),
                                quantity=qty,
                                rate=rate,
                                amount=amount,
                                source_ref_id=ref_id,
                            )
                        )

        # 4. Error cells anywhere in the workbook.
        for row_idx, values in enumerate(rows, start=1):
            for col_idx, cell in enumerate(values):
                if not (isinstance(cell, str) and cell.strip() in _ERROR_VALUES):
                    continue
                error_cells += 1
                by_sheet_errors[sheet_name] = by_sheet_errors.get(sheet_name, 0) + 1
                fact_seq += 1
                column = get_column_letter(col_idx + 1)
                ref_id = f"{doc_id}-{sheet_name}-{column}{row_idx}-err"
                add_ref(ref_id, sheet_name, row_idx)
                db.add_fact(
                    Fact(
                        id=f"fact-{doc_id}-err-{fact_seq}",
                        project_id=project_id,
                        name="boq_error_cell",
                        value=f"{sheet_name}!{column}{row_idx}={cell.strip()}",
                        unit="",
                        source_ref_id=ref_id,
                    )
                )

    wb.close()

    return {
        "document_id": doc_id,
        "doc_type": "boq",
        "sheets": len(wb.sheetnames),
        "tcs_schedule_sheets": tcs_sheets,
        "lane_config_sheets": lane_sheets,
        "schedule_mentions": schedule_mentions,
        "lane_mentions": lane_mentions,
        "boq_items": boq_items,
        "error_cells": error_cells,
        "error_cells_by_sheet": by_sheet_errors,
    }
