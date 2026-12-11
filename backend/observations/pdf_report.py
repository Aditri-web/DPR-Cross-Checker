"""Generate a full PDF audit report for a project using PyMuPDF."""

from __future__ import annotations

import textwrap
from collections import Counter

import pymupdf

from backend.register.db import RegisterDB


def build_project_pdf_report(db: RegisterDB, project_id: str) -> bytes:
    """Render a multi-page PDF report of coverage, counts, observations, and passed checks."""
    docs = db.get_documents(project_id)
    schedule_rows = db.get_schedule_rows(project_id)
    boq_items = db.get_boq_items(project_id)
    observations = db.get_observations(project_id)

    sev_counts = Counter(o["severity"] for o in observations)
    cat_counts = Counter(o["category"] for o in observations)

    pdf = pymupdf.open()
    page = pdf.new_page(width=595, height=842)  # A4
    y = 50
    margin_x = 45
    max_y = 790

    def write_line(
        text: str, fontsize: int = 10, bold: bool = False, gap: int = 14
    ) -> None:
        nonlocal page, y
        fontname = "helv" if not bold else "hebo"
        for wrapped in textwrap.wrap(text, width=92) or [""]:
            if y > max_y:
                page = pdf.new_page(width=595, height=842)
                y = 50
            page.insert_text(
                (margin_x, y), wrapped, fontsize=fontsize, fontname=fontname
            )
            y += gap

    write_line(
        f"DPR Cross-Checker Audit Report — {project_id}", fontsize=15, bold=True, gap=20
    )
    write_line("Machine-generated, for officer review", fontsize=10, bold=True, gap=18)

    write_line("1. Coverage Summary", fontsize=12, bold=True, gap=16)
    write_line(f"Documents ingested: {len(docs)}")
    for d in docs:
        write_line(
            f"  - {d.name} ({d.type}, {d.pages} pages, {'digital' if d.has_text_layer else 'scanned'})"
        )
    total_len = sum(r.length_m for r in schedule_rows)
    write_line(f"Schedule rows: {len(schedule_rows)} (total length: {total_len:,} m)")
    write_line(f"BOQ items: {len(boq_items)}", gap=18)

    write_line("2. Observation Counts", fontsize=12, bold=True, gap=16)
    write_line(
        f"By Severity: Critical={sev_counts.get('Critical', 0)}, "
        f"Major={sev_counts.get('Major', 0)}, "
        f"Minor={sev_counts.get('Minor', 0)}, "
        f"Advisory={sev_counts.get('Advisory', 0)}"
    )
    cat_str = ", ".join(f"{k}={v}" for k, v in sorted(cat_counts.items())) or "None"
    write_line(f"By Category: {cat_str}", gap=18)

    write_line("3. Observations", fontsize=12, bold=True, gap=16)
    if not observations:
        write_line("No discrepancies found by the active deterministic checks.", gap=16)
    else:
        for o in observations:
            write_line(
                f"[{o['severity']}] {o['id']} ({o['rule_id']}) — {o['location']} [{o['status']}]",
                fontsize=10,
                bold=True,
                gap=14,
            )
            write_line(f"Summary: {o['summary']}")
            ev_a = o["evidence_a"]
            write_line(
                f"Evidence A: {ev_a['file']} (p.{ev_a['page']}, {ev_a['table_ref']}): {ev_a['value']}"
            )
            if o.get("evidence_b"):
                ev_b = o["evidence_b"]
                write_line(
                    f"Evidence B: {ev_b['file']} (p.{ev_b['page']}, {ev_b['table_ref']}): {ev_b['value']}"
                )
            req = o["requirement"]
            write_line(
                f"Requirement: {req['rule_id']} ({req['type']}) — {req['citation']}"
            )
            write_line(f"Suggested Action: {o['suggested_action']}", gap=18)

    return pdf.tobytes()
