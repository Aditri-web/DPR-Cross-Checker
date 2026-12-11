"""Ingest a digital TCS Schedule PDF into RegisterDB and run checks."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pymupdf

from backend.engine.runner import run_rules_on_project
from backend.observations.generator import generate_observations
from backend.register.chainage import normalise_code, normalise_text, parse_chainage_m
from backend.register.db import RegisterDB
from backend.register.models import AssetMention, Document, ScheduleRow, SourceRef

logger = logging.getLogger(__name__)

_CHAINAGE_LINE_RE = re.compile(r"^\d+\+\d+(?:\.\d+)?$")


def _parse_length(raw: str) -> int | None:
    """Parse a schedule length into integer metres.

    Accepts integer or decimal values (e.g. ``"400"`` or ``"400.5"``). Returns
    ``None`` when the value cannot be parsed so the caller can skip the row.
    """
    try:
        return round(float(raw))
    except (TypeError, ValueError):
        logger.warning("Skipping schedule row with unparseable length: %r", raw)
        return None


def ingest_tcs_schedule(
    pdf_path: str | Path,
    db: RegisterDB,
    project_id: str = "NH-753B",
    doc_id: str | None = None,
    name: str | None = None,
) -> int:
    """Parse TCS schedule rows from pdf_path into db. Returns number of rows ingested."""
    path = Path(pdf_path)
    doc_id = doc_id or f"doc-{path.stem}"
    pdf = pymupdf.open(str(path))

    db.add_document(
        Document(
            id=doc_id,
            project_id=project_id,
            name=name or path.name,
            type="technical_schedule",
            pages=len(pdf),
            has_text_layer=True,
        )
    )

    count = 0
    for page_idx, page in enumerate(pdf, start=1):
        lines = [ln.strip() for ln in page.get_text("text").splitlines() if ln.strip()]
        i = 0
        while i + 5 < len(lines):
            if (
                lines[i].isdigit()
                and _CHAINAGE_LINE_RE.match(lines[i + 1])
                and _CHAINAGE_LINE_RE.match(lines[i + 2])
            ):
                serial_no = int(lines[i])
                ch_from_raw = lines[i + 1]
                ch_to_raw = lines[i + 2]
                length_m = _parse_length(lines[i + 3])
                if length_m is None:
                    i += 1
                    continue
                code_raw = lines[i + 4]
                desc_raw = lines[i + 5]

                ref_id = f"{doc_id}-p{page_idx}-r{serial_no}"
                db.add_source_ref(
                    SourceRef(
                        id=ref_id,
                        document_id=doc_id,
                        page=page_idx,
                        table_ref=f"Page {page_idx}, Row {serial_no}",
                    )
                )
                db.add_schedule_row(
                    ScheduleRow(
                        id=f"sr-{doc_id}-{serial_no}",
                        project_id=project_id,
                        serial_no=serial_no,
                        ch_from_raw=ch_from_raw,
                        ch_to_raw=ch_to_raw,
                        ch_from_m=parse_chainage_m(ch_from_raw),
                        ch_to_m=parse_chainage_m(ch_to_raw),
                        length_m=length_m,
                        code_raw=code_raw,
                        code_norm=normalise_code(code_raw),
                        description_raw=desc_raw,
                        description_norm=normalise_text(desc_raw)[0],
                        source_ref_id=ref_id,
                    )
                )
                db.add_asset_mention(
                    AssetMention(
                        id=f"am-{doc_id}-p{page_idx}-r{serial_no}",
                        project_id=project_id,
                        asset_id=normalise_code(code_raw),
                        document_id=doc_id,
                        type="tcs_section",
                        ch_start_m=parse_chainage_m(ch_from_raw),
                        ch_end_m=parse_chainage_m(ch_to_raw),
                        attributes_json={
                            "doc_kind": "technical_schedule",
                            "page": page_idx,
                            "row": serial_no,
                            "length_m": length_m,
                            "has_chainage": True,
                            "description": desc_raw,
                        },
                        source_ref_id=ref_id,
                    )
                )
                count += 1
                i += 6
            else:
                i += 1
    return count


if __name__ == "__main__":
    sample_pdf = Path(
        "Typical Cross Sections-20261008T112503Z-1-001/Typical Cross Sections/TCS Schedule NH-753B (02-09-2026).pdf"
    )
    db = RegisterDB("dpr_register.db")
    rows = ingest_tcs_schedule(sample_pdf, db, project_id="NH-753B")
    raw = run_rules_on_project(db, "NH-753B")
    obs, dropped = generate_observations(db, "NH-753B", raw, persist=True)
    total_len = sum(r.length_m for r in db.get_schedule_rows("NH-753B"))
    print(f"Ingested {rows} rows (total length: {total_len} m)")
    print(f"Observations: {len(obs)}, Dropped: {len(dropped)}")
    for o in obs[:10]:
        print(f"  [{o.severity}] {o.rule_id} | {o.location} | {o.summary}")
