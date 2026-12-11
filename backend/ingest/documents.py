"""Classify an uploaded file and dispatch it to the matching extractor.

The upload endpoint accepts any file a reviewer has: a technical schedule, a
drawings set, a report chapter or a cost workbook. Classification decides which
extractor runs, so a report is never parsed as if it were a chainage schedule.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from backend.ingest.boq_xlsx import ingest_boq_workbook
from backend.ingest.drawings import ingest_drawing_pdf
from backend.ingest.report_facts import ingest_report_pdf
from backend.ingest.tcs_schedule import ingest_tcs_schedule
from backend.register.db import RegisterDB

SCHEDULE = "technical_schedule"
DRAWING = "drawing"
REPORT = "report_chapter"
SURVEY = "survey_report"
BOQ = "boq"

_CHAINAGE_LINE = re.compile(r"^\d{1,3}\+\d{3}(?:\.\d+)?$")
_CODE = re.compile(r"\bTCS[\s\-]*\d{1,2}[A-C]?\b", re.IGNORECASE)
_SURVEY_HINTS = ("traffic volume count", "axle load survey", "traffic survey", "pcu")
_PROSE_WORDS = (" the ", " of ", " and ", " shall ", " is ", " are ", " to be ", " provided ")


def _sample_pdf(path: Path, pages: int = 8) -> tuple[int, str]:
    with pymupdf.open(str(path)) as pdf:
        total = len(pdf)
        text = "\n".join(pdf[i].get_text("text") for i in range(min(pages, total)))
    return total, text


def classify_document(path: str | Path) -> str:
    """Return the document kind: technical_schedule, drawing, report, survey or boq."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in {".xlsx", ".xlsm", ".xls"}:
        return BOQ
    if suffix != ".pdf":
        raise ValueError(f"Unsupported file type: {suffix or 'unknown'}")

    _, text = _sample_pdf(p)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    total_lines = max(len(lines), 1)
    # A schedule row is: serial number, From chainage, To chainage, ...
    row_hits = sum(
        1
        for i in range(len(lines) - 2)
        if lines[i].isdigit()
        and _CHAINAGE_LINE.match(lines[i + 1])
        and _CHAINAGE_LINE.match(lines[i + 2])
    )
    row_density = row_hits / total_lines
    codes = len({m.group(0).upper().replace(" ", "") for m in _CODE.finditer(text)})
    flat = " ".join(text.split()).lower()
    words = max(len(flat.split()), 1)
    prose_ratio = sum(flat.count(w) for w in _PROSE_WORDS) / words

    # A technical schedule is dominated by chainage rows. A report may contain a
    # few schedule-shaped tables, so density matters as much as the count.
    if row_hits >= 20 or (
        row_hits >= 1 and row_density >= 0.10 and prose_ratio < 0.02
    ):
        return SCHEDULE
    # CAD sheets carry a TCS code per sheet but are labels and dimensions, not prose.
    if codes >= 2 and prose_ratio < 0.01:
        return DRAWING
    # A survey report is recognised by its own title plus survey vocabulary.
    survey_hits = sum(flat.count(hint) for hint in _SURVEY_HINTS)
    if survey_hits >= 8 and "traffic" in p.stem.lower():
        return SURVEY
    return REPORT


def ingest_document(
    path: str | Path,
    db: RegisterDB,
    project_id: str,
    doc_id: str | None = None,
    name: str | None = None,
    doc_kind: str | None = None,
) -> dict:
    """Classify (unless told) and ingest one document, committing once at the end."""
    with db.transaction():
        return _ingest_document(path, db, project_id, doc_id, name, doc_kind)


def _ingest_document(
    path: str | Path,
    db: RegisterDB,
    project_id: str,
    doc_id: str | None = None,
    name: str | None = None,
    doc_kind: str | None = None,
) -> dict:
    """Classify (unless told) and ingest one document. Returns an ingestion summary."""
    p = Path(path)
    kind = doc_kind or classify_document(p)

    if kind == SCHEDULE:
        rows = ingest_tcs_schedule(p, db, project_id=project_id, doc_id=doc_id, name=name)
        with pymupdf.open(str(p)) as pdf:
            pages = len(pdf)
        return {
            "document_id": doc_id or f"doc-{p.stem}",
            "doc_type": SCHEDULE,
            "pages": pages,
            "rows": rows,
            "summary": f"{rows} schedule row(s) ingested from {pages} page(s)",
        }
    if kind == BOQ:
        result = ingest_boq_workbook(p, db, project_id=project_id, doc_id=doc_id, name=name)
        result["summary"] = (
            f"{result['sheets']} sheets, {result['schedule_mentions']} schedule row(s), "
            f"{result['boq_items']} BOQ item(s), {result['error_cells']} error cell(s)"
        )
        return result
    if kind == DRAWING:
        result = ingest_drawing_pdf(p, db, project_id=project_id, doc_id=doc_id, name=name)
        result["summary"] = f"{len(result['sheets'])} sheet(s), codes {', '.join(result['codes'])}"
        return result

    result = ingest_report_pdf(
        p,
        db,
        project_id,
        doc_id=doc_id,
        doc_type=kind,
        name=name,
    )
    result["summary"] = (
        f"{result['pages']} pages, {len(result['codes'])} TCS code(s) mentioned, "
        f"{len(result['lengths'])} length statement(s)"
    )
    return result
