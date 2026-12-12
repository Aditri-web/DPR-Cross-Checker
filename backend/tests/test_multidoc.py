"""Tests for multi-document ingestion, classification and cross-document checks."""

from __future__ import annotations

import tempfile
from pathlib import Path

import openpyxl
import pymupdf
import pytest

from backend.engine.runner import run_rules_on_project
from backend.ingest.documents import classify_document, ingest_document
from backend.observations.generator import generate_observations
from backend.register.db import RegisterDB

PID = "multidoc-proj"


def _write_pdf(path: Path, lines: list[str]) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "\n".join(lines))
    doc.save(str(path))
    doc.close()


def _write_multi_page_pdf(path: Path, pages: list[list[str]]) -> None:
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page()
        page.insert_text((72, 72), "\n".join(lines))
    doc.save(str(path))
    doc.close()


def _schedule_pdf(path: Path) -> None:
    _write_pdf(
        path,
        ["1", "120+000", "120+500", "500", "TCS-1", "Four-Lane with paved shoulder"],
    )


def _report_pdf(path: Path) -> None:
    _write_pdf(
        path,
        [
            "Project Overview",
            "The project corridor carries two lanes at present and is to be widened.",
            "Design Chainage km 120+000 to km 121+000 in the State of Gujarat",
            "The design length of the proposed highway alignment is 1.000 km.",
            "This section includes TCS-1 and TCS-2 as described in the drawings.",
        ],
    )


def _drawing_pdf(path: Path) -> None:
    _write_pdf(
        path,
        [
            "TYPICAL CROSS SECTION",
            "TCS-1",
            "MEDIAN SHY PAVED SHOULDER CARRIAGEWAY",
            "7000 1500 1000 2H:1V CAMBER 2.5% 3.0%",
            "TCS-2",
            "MEDIAN PAVED SHOULDER CARRIAGEWAY 7000 2500",
        ],
    )


def _cost_workbook(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TCS Schedule"
    ws.append(["TCS SCHEDULE"])
    ws.append(["Sr. No.", "Chainage (km)", "", "Length (m)", "TCS No."])
    ws.append(["", "From", "To", "", ""])
    ws.append([1, 120000, 120500, 500, "TCS-1"])

    lane = wb.create_sheet("Lane Configuration")
    lane.append(["Sr No.", "TCS", "Total length", "Length (m)"])
    lane.append([1, "TCS-1", 700, 700])

    abstract = wb.create_sheet("Abs-Test")
    abstract.append(["Sr. No.", "Quantity", "Unit.", "Description of Items", "Rate", "Amount"])
    abstract.append([1, 10, "Cum", "Excavation in soil for roadway", 100, 1000])
    abstract.append([2, 5, "Cum", "Embankment construction with approved material", 200, 900])
    abstract.append(["", "", "", "", "#REF!", ""])

    wb.save(str(path))


@pytest.fixture()
def tmpdir() -> Path:
    return Path(tempfile.mkdtemp())


def test_classifier_separates_document_kinds(tmpdir: Path) -> None:
    schedule = tmpdir / "schedule.pdf"
    report = tmpdir / "report.pdf"
    drawing = tmpdir / "drawing.pdf"
    boq = tmpdir / "cost.xlsx"
    _schedule_pdf(schedule)
    _report_pdf(report)
    _drawing_pdf(drawing)
    _cost_workbook(boq)

    assert classify_document(schedule) == "technical_schedule"
    assert classify_document(report) == "report_chapter"
    assert classify_document(drawing) == "drawing"
    assert classify_document(boq) == "boq"


def test_report_is_not_ingested_as_a_schedule(tmpdir: Path) -> None:
    db = RegisterDB(":memory:")
    report = tmpdir / "report.pdf"
    _report_pdf(report)

    result = ingest_document(report, db, project_id=PID)

    assert result["doc_type"] == "report_chapter"
    assert db.get_schedule_rows(PID) == []
    docs = db.get_documents(PID)
    assert [d.type for d in docs] == ["report_chapter"]
    db.close()


def test_per_code_length_mismatch_is_reported(tmpdir: Path) -> None:
    """TCS-1 is 500 m in the schedule but 700 m in the workbook's summary."""
    db = RegisterDB(":memory:")
    _schedule_pdf(tmpdir / "schedule.pdf")
    _cost_workbook(tmpdir / "cost.xlsx")
    ingest_document(tmpdir / "schedule.pdf", db, project_id=PID, doc_id="doc-schedule")
    ingest_document(tmpdir / "cost.xlsx", db, project_id=PID, doc_id="doc-cost")

    raw = run_rules_on_project(db, PID)
    observations, dropped = generate_observations(db, PID, raw, persist=False)
    observed = {o.rule_id: o for o in observations}

    assert not dropped
    assert "XDC-005" in observed
    finding = observed["XDC-005"]
    assert finding.severity == "Major"
    assert "500" in finding.summary and "700" in finding.summary
    assert finding.evidence_a is not None and finding.evidence_b is not None
    assert finding.evidence_a.file in {"schedule.pdf", "cost.xlsx"}
    db.close()


def test_schedule_coverage_gap_is_reported(tmpdir: Path) -> None:
    """The schedule stops at 120+500 while the project is declared to 121+000."""
    db = RegisterDB(":memory:")
    _schedule_pdf(tmpdir / "schedule.pdf")
    _report_pdf(tmpdir / "report.pdf")
    ingest_document(tmpdir / "schedule.pdf", db, project_id=PID, doc_id="doc-schedule")
    ingest_document(tmpdir / "report.pdf", db, project_id=PID, doc_id="doc-report")

    raw = run_rules_on_project(db, PID)
    observations, _ = generate_observations(db, PID, raw, persist=False)
    observed = {o.rule_id: o for o in observations}

    assert "XDC-004" in observed
    finding = observed["XDC-004"]
    assert "500" in finding.summary
    assert "121+000" in finding.evidence_b.value
    db.close()


def test_boq_arithmetic_duplicates_and_error_cells(tmpdir: Path) -> None:
    db = RegisterDB(":memory:")
    _cost_workbook(tmpdir / "cost.xlsx")
    ingest_document(tmpdir / "cost.xlsx", db, project_id=PID, doc_id="doc-cost")

    raw = run_rules_on_project(db, PID)
    observations, _ = generate_observations(db, PID, raw, persist=False)
    ids = {o.rule_id for o in observations}

    # 5 x 200 = 1000, the workbook says 900.
    arithmetic = [o for o in observations if o.rule_id == "BOQ-001"]
    assert arithmetic
    assert any("900" in o.summary for o in arithmetic)
    # One observation per workbook, not one per broken cell.
    assert len([o for o in observations if o.rule_id == "BOQ-005"]) == 1
    assert "BOQ-001" in ids
    db.close()


def test_workbook_sheets_alone_do_not_produce_per_code_lengths(tmpdir: Path) -> None:
    """A workbook's own summary and detail sheets are not cross-document sources.

    The estimate's TCS Schedule sheet covers only part of the corridor, so its
    per-code totals cannot be compared with the workbook's own lane summary;
    that shortfall belongs to the coverage check, not to a length mismatch.
    """
    db = RegisterDB(":memory:")
    _cost_workbook(tmpdir / "cost.xlsx")
    ingest_document(tmpdir / "cost.xlsx", db, project_id=PID, doc_id="doc-cost")

    raw = run_rules_on_project(db, PID)
    observations, _ = generate_observations(db, PID, raw, persist=False)

    assert [o for o in observations if o.rule_id == "XDC-005"] == []
    db.close()


def test_blank_report_contributes_nothing_but_is_registered(tmpdir: Path) -> None:
    db = RegisterDB(":memory:")
    blank = tmpdir / "blank.pdf"
    _write_pdf(blank, ["Cover page only."])

    result = ingest_document(blank, db, project_id=PID)

    assert result["doc_type"] == "report_chapter"
    assert result["codes"] == []
    assert result["lengths"] == []
    assert len(db.get_documents(PID)) == 1
    db.close()


def _rs_wall_schedule(path: Path) -> None:
    _write_pdf(
        path,
        [
            "1",
            "120+000",
            "120+300",
            "300",
            "TCS-9A",
            "RS Wall Approach without Slip Roads",
            "2",
            "120+300",
            "120+700",
            "400",
            "TCS-9B",
            "RS Wall Approach with 5.5m Connecting Road on RHS",
        ],
    )


def _rs_wall_drawings(path: Path) -> None:
    _write_multi_page_pdf(
        path,
        [
            [
                "TYPICAL CROSS SECTION",
                "RE WALL",
                "TCS-9A",
                "TCS TITLE :",
                "NOTES :",
                "TCS LOCATION:",
                "09",
                "4-LANE CARRIAGEWAY VUP APPROACH WITH FULL",
                "HEIGHT RE WALL WITHOUT SLIP ROAD",
            ],
            [
                "TYPICAL CROSS SECTION",
                "RE WALL",
                "TCS-9B",
                "TCS TITLE :",
                "NOTES :",
                "TCS LOCATION:",
                "09",
                "4-LANE CARRIAGEWAY VUP APPROACH WITH FULL",
                "HEIGHT RE WALL WITHOUT CONNECTING ROAD",
            ],
        ],
    )


def test_drawing_title_contradicting_schedule_is_reported(tmpdir: Path) -> None:
    """The schedule gives TCS-9B a connecting road; the drawing title says none."""
    db = RegisterDB(":memory:")
    _rs_wall_schedule(tmpdir / "schedule.pdf")
    _rs_wall_drawings(tmpdir / "drawings.pdf")
    ingest_document(tmpdir / "schedule.pdf", db, project_id=PID, doc_id="doc-schedule")
    ingest_document(tmpdir / "drawings.pdf", db, project_id=PID, doc_id="doc-drawings")

    raw = run_rules_on_project(db, PID)
    observations, dropped = generate_observations(db, PID, raw, persist=False)
    reported = [o for o in observations if o.rule_id == "XDC-006"]

    assert not dropped
    assert len(reported) == 1, [o.summary for o in reported]
    finding = reported[0]
    assert finding.severity == "Major"
    assert "TCS-9B" in finding.location
    assert "Connecting Road on RHS" in finding.summary
    assert "WITHOUT CONNECTING ROAD" in finding.summary
    assert finding.evidence_a is not None and finding.evidence_b is not None
    assert finding.evidence_a.file == "schedule.pdf"
    assert finding.evidence_b.file == "drawings.pdf"
    assert "page 2" in finding.evidence_b.table_ref
    db.close()


def test_matching_drawing_title_is_not_reported(tmpdir: Path) -> None:
    """Same sheet drawn with the connecting road the schedule asks for: no finding."""
    db = RegisterDB(":memory:")
    _write_pdf(
        tmpdir / "schedule.pdf",
        [
            "1",
            "120+300",
            "120+700",
            "400",
            "TCS-9B",
            "RS Wall Approach with 5.5m Connecting Road on RHS",
        ],
    )
    _write_multi_page_pdf(
        tmpdir / "drawings.pdf",
        [
            [
                "TYPICAL CROSS SECTION",
                "TCS-9B",
                "TCS TITLE :",
                "NOTES :",
                "TCS LOCATION:",
                "09",
                "4-LANE VUP APPROACH WITH 5.5 M",
                "CONNECTING ROAD ON RHS",
            ]
        ],
    )
    ingest_document(tmpdir / "schedule.pdf", db, project_id=PID, doc_id="doc-schedule")
    ingest_document(tmpdir / "drawings.pdf", db, project_id=PID, doc_id="doc-drawings")

    raw = run_rules_on_project(db, PID)
    observations, _ = generate_observations(db, PID, raw, persist=False)

    assert [o for o in observations if o.rule_id == "XDC-006"] == []
    db.close()
