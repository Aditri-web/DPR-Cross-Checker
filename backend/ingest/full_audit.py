"""Full dataset inventory and cross-check audit script for NH-753B."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pymupdf

from backend.engine.runner import run_rules_on_project
from backend.ingest.tcs_schedule import ingest_tcs_schedule
from backend.observations.generator import generate_observations
from backend.register.chainage import normalise_code
from backend.register.db import RegisterDB

DATASET_ROOTS = [
    "PATSC Documents-20261008T112013Z-1-001",
    "Plan & Profile & Alignment Data-20261008T112617Z-1-001",
    "Reports-20261008T112311Z-1-001",
    "Typical Cross Sections-20261008T112503Z-1-001",
]

TCS_CODE_RE = re.compile(r"\bTCS[-\s]*\d+[A-Z]?\b", re.IGNORECASE)


def inventory_files() -> list[dict]:
    items = []
    for root in DATASET_ROOTS:
        p_root = Path(root)
        if not p_root.exists():
            continue
        for f in sorted(p_root.rglob("*")):
            if not f.is_file():
                continue
            entry: dict = {
                "name": f.name,
                "path": str(f),
                "size_mb": round(f.stat().st_size / (1024 * 1024), 2),
                "ext": f.suffix.lower(),
                "pages": None,
                "has_text_layer": None,
            }
            if f.suffix.lower() == ".pdf" and f.stat().st_size < 50 * 1024 * 1024:
                doc = pymupdf.open(str(f))
                entry["pages"] = len(doc)
                sample_text = "".join(
                    doc[i].get_text("text") for i in range(min(3, len(doc)))
                )
                entry["has_text_layer"] = len(sample_text.strip()) > 50
            elif f.suffix.lower() == ".pdf":
                doc = pymupdf.open(str(f))
                entry["pages"] = len(doc)
                entry["has_text_layer"] = "skipped_large_file"
            items.append(entry)
    return items


def extract_tcs_codes_from_drawings(pdf_path: Path) -> set[str]:
    doc = pymupdf.open(str(pdf_path))
    codes: set[str] = set()
    for page in doc:
        text = page.get_text("text")
        for m in TCS_CODE_RE.findall(text):
            codes.add(normalise_code(m))
    return codes


def main() -> None:
    inv = inventory_files()
    db = RegisterDB(":memory:")
    tcs_pdf = Path(
        "Typical Cross Sections-20261008T112503Z-1-001/Typical Cross Sections/TCS Schedule NH-753B (02-09-2026).pdf"
    )
    tcs_drawings = Path(
        "Typical Cross Sections-20261008T112503Z-1-001/Typical Cross Sections/NH 753B TCS -02-09-2026.pdf"
    )

    row_count = ingest_tcs_schedule(tcs_pdf, db, project_id="NH-753B")
    rows = db.get_schedule_rows("NH-753B")
    total_len = sum(r.length_m for r in rows)
    used_codes = {r.code_norm for r in rows}

    raw = run_rules_on_project(db, "NH-753B")
    obs, dropped = generate_observations(db, "NH-753B", raw, persist=True)

    drawing_codes = (
        extract_tcs_codes_from_drawings(tcs_drawings)
        if tcs_drawings.exists()
        else set()
    )
    missing_in_drawings = sorted(used_codes - drawing_codes)
    unused_in_schedule = sorted(drawing_codes - used_codes)

    report = {
        "inventory": inv,
        "schedule_summary": {
            "rows": row_count,
            "total_length_m": total_len,
            "start_chainage": rows[0].ch_from_raw if rows else None,
            "end_chainage": rows[-1].ch_to_raw if rows else None,
            "unique_tcs_codes_used": sorted(used_codes),
        },
        "tcs_drawings_cross_check": {
            "codes_found_in_drawings_text": sorted(drawing_codes),
            "used_in_schedule_missing_in_drawings": missing_in_drawings,
            "defined_in_drawings_unused_in_schedule": unused_in_schedule,
        },
        "observations": [o.model_dump() for o in obs],
        "dropped_count": len(dropped),
    }

    Path("audit_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Inventory: {len(inv)} files")
    print(
        f"Schedule: {row_count} rows, {total_len} m ({rows[0].ch_from_raw} to {rows[-1].ch_to_raw})"
    )
    print(f"Rule Engine Observations: {len(obs)} (Dropped: {len(dropped)})")
    print(f"TCS codes used in schedule ({len(used_codes)}): {sorted(used_codes)}")
    print(f"TCS codes in drawings text ({len(drawing_codes)}): {sorted(drawing_codes)}")
    print(f"Used but missing in drawings text: {missing_in_drawings}")
    print(f"In drawings text but unused in schedule: {unused_in_schedule}")


if __name__ == "__main__":
    main()
