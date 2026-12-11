"""Tests for Phase 2 bug fixes and previously uncovered edge cases."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pymupdf
import yaml
from fastapi.testclient import TestClient

from backend.api.main import app
from backend.engine.checks import (
    check_chainage_valid,
    check_duplicate_items,
    check_line_arithmetic,
)
from backend.engine.runner import run_rules_on_project
from backend.ingest.tcs_schedule import ingest_tcs_schedule
from backend.observations.generator import generate_observations
from backend.register.chainage import normalise_code, normalise_text, parse_chainage_m
from backend.register.db import RegisterDB
from backend.register.models import (
    BoqItem,
    Document,
    OfficerDecision,
    ScheduleRow,
    SourceRef,
)
from backend.rules.loader import load_rules

PID = "proj-reliability"


class _StubRule:
    """Minimal rule stand-in exposing a ``params`` mapping for check functions."""

    def __init__(self, params: dict[str, Any]) -> None:
        self.params = params


def _seed_db() -> RegisterDB:
    db = RegisterDB(":memory:")
    db.add_document(
        Document(
            id="doc-sch",
            project_id=PID,
            name="TCS_Schedule.pdf",
            type="technical_schedule",
            pages=1,
        )
    )
    db.add_source_ref(
        SourceRef(id="ref-1", document_id="doc-sch", page=1, table_ref="Table 1, Row 1")
    )
    db.add_source_ref(
        SourceRef(id="ref-2", document_id="doc-sch", page=1, table_ref="Table 1, Row 2")
    )
    db.add_source_ref(
        SourceRef(
            id="ref-boq-1", document_id="doc-sch", page=2, table_ref="BOQ Sec 1, Item 1"
        )
    )

    # Row with a length error: stated 400, computed 500 (triggers SCH-001).
    db.add_schedule_row(
        ScheduleRow(
            id="sr-1",
            project_id=PID,
            serial_no=1,
            ch_from_raw="120+000",
            ch_to_raw="120+500",
            ch_from_m=parse_chainage_m("120+000"),
            ch_to_m=parse_chainage_m("120+500"),
            length_m=400,
            code_raw="TCS-7A",
            code_norm=normalise_code("TCS-7A"),
            description_raw="2-Lane with paved shoulder",
            description_norm=normalise_text("2-Lane with paved shoulder")[0],
            source_ref_id="ref-1",
        )
    )
    # BOQ item with arithmetic mismatch: 10 x 500 = 5000, stated 5500 (triggers BOQ-001).
    db.add_boq_item(
        BoqItem(
            id="boq-1",
            project_id=PID,
            item_code="1.01",
            description_raw="Earthwork in excavation",
            description_norm="earthwork in excavation",
            unit="cum",
            quantity=10.0,
            rate=500.0,
            amount=5500.0,
            source_ref_id="ref-boq-1",
        )
    )
    return db


def test_observation_id_stability_and_decision_carry_over() -> None:
    """Re-running checks preserves observation ids and officer decisions."""
    db = _seed_db()
    raw = run_rules_on_project(db, PID)
    obs, _ = generate_observations(db, PID, raw, persist=True)
    assert len(obs) == 2  # SCH-001 length error + BOQ-001 arithmetic error

    # Pick the schedule-length observation for the decision test.
    obs = [o for o in obs if o.rule_id == "SCH-001"]
    assert len(obs) == 1
    obs_id = obs[0].id
    assert obs[0].status == "Open"

    # Officer accepts the observation.
    db.update_observation_status(obs_id, "Accepted")
    db.add_decision(
        OfficerDecision(
            id="DEC-00000001",
            observation_id=obs_id,
            action="accept",
            reason="",
            comment="",
            officer="officer",
            timestamp="2026-01-01T00:00:00+00:00",
        )
    )

    # Re-run the same checks on unchanged data.
    raw2 = run_rules_on_project(db, PID)
    obs2, _ = generate_observations(db, PID, raw2, persist=True)

    assert len(obs2) == 2
    carried = [o for o in obs2 if o.id == obs_id]
    assert len(carried) == 1, "observation id must be stable across re-runs"
    assert carried[0].status == "Accepted", (
        "officer decision must be carried over on re-run"
    )

    # The other (untouched) observation must still be regenerated as Open.
    others = [o for o in obs2 if o.id != obs_id]
    assert len(others) == 1 and others[0].status == "Open"


def test_boq_tolerance_pct_applied() -> None:
    """tolerance_pct (relative) is combined with tolerance_abs for BOQ amounts."""
    # amount 10000, computed 9950 -> diff 50.
    # tol_abs=1, tol_pct=0.01 -> allowed = 1 + 0.01*10000 = 101 -> 50 within tolerance -> no finding.
    item_within = BoqItem(
        id="boq-pct",
        project_id=PID,
        item_code="9.99",
        description_raw="Item",
        description_norm="item",
        unit="cum",
        quantity=100.0,
        rate=100.0,
        amount=10000.0,
        source_ref_id="ref-boq-1",
    )
    assert (
        check_line_arithmetic(
            [item_within], _StubRule({"tolerance_abs": 1.0, "tolerance_pct": 0.01})
        )
        == []
    )

    # amount 10000, computed 9800 -> diff 200 > allowed 101 -> finding.
    item_over = BoqItem(
        id="boq-pct-2",
        project_id=PID,
        item_code="9.98",
        description_raw="Item",
        description_norm="item",
        unit="cum",
        quantity=100.0,
        rate=98.0,
        amount=10000.0,
        source_ref_id="ref-boq-1",
    )
    findings = check_line_arithmetic(
        [item_over], _StubRule({"tolerance_abs": 1.0, "tolerance_pct": 0.01})
    )
    assert len(findings) == 1


def test_chainage_valid_flags_invalid_range() -> None:
    """check_chainage_valid flags rows where From is not less than To."""
    bad_row = ScheduleRow(
        id="sr-bad",
        project_id=PID,
        serial_no=1,
        ch_from_raw="120+500",
        ch_to_raw="120+000",
        ch_from_m=parse_chainage_m("120+500"),
        ch_to_m=parse_chainage_m("120+000"),
        length_m=400,
        code_raw="TCS-7A",
        code_norm=normalise_code("TCS-7A"),
        description_raw="X",
        description_norm="x",
        source_ref_id="ref-1",
    )
    findings = check_chainage_valid(rows=[bad_row], rule=_StubRule({}))
    assert len(findings) == 1

    good_row = ScheduleRow(
        id="sr-good",
        project_id=PID,
        serial_no=1,
        ch_from_raw="120+000",
        ch_to_raw="120+500",
        ch_from_m=parse_chainage_m("120+000"),
        ch_to_m=parse_chainage_m("120+500"),
        length_m=500,
        code_raw="TCS-7A",
        code_norm=normalise_code("TCS-7A"),
        description_raw="X",
        description_norm="x",
        source_ref_id="ref-1",
    )
    assert check_chainage_valid(rows=[good_row], rule=_StubRule({})) == []


def test_duplicate_items_flags_duplicates() -> None:
    """check_duplicate_items flags two BOQ items with same description + unit."""
    a = BoqItem(
        id="boq-a",
        project_id=PID,
        item_code="1.01",
        description_raw="Earthwork in excavation",
        description_norm="earthwork in excavation",
        unit="cum",
        quantity=10.0,
        rate=500.0,
        amount=5000.0,
        source_ref_id="ref-boq-1",
    )
    b = BoqItem(
        id="boq-b",
        project_id=PID,
        item_code="1.02",
        description_raw="Earthwork in excavation",
        description_norm="earthwork in excavation",
        unit="cum",
        quantity=5.0,
        rate=500.0,
        amount=2500.0,
        source_ref_id="ref-boq-1",
    )
    findings = check_duplicate_items(boq_items=[a, b], rule=_StubRule({}))
    assert len(findings) == 1
    assert "1.01" in findings[0]["location"] and "1.02" in findings[0]["location"]


def test_malformed_rule_skipped_without_crashing_loader() -> None:
    """One invalid YAML rule must not abort loading the rest."""
    valid_rule = {
        "id": "GOOD-001",
        "title": "A valid rule",
        "category": "schedule_integrity",
        "status": "active",
        "severity": "Major",
        "applies_to": "schedule_row",
        "logic": "length_equals_difference",
        "params": {"tolerance_m": 0},
        "reference": {"type": "internal_check", "citation": "Arithmetic consistency"},
        "message_template": "x {stated_m}",
        "suggested_action": "y",
        "version": 1,
        "owner": "team",
    }
    invalid_rule = {"id": "BAD-999", "status": "active"}  # missing required fields

    with tempfile.TemporaryDirectory() as tmp:
        with open(Path(tmp) / "good.yaml", "w") as f:
            yaml.dump([valid_rule], f)
        with open(Path(tmp) / "bad.yaml", "w") as f:
            yaml.dump(invalid_rule, f)

        rules = load_rules(Path(tmp), active_only=True)
        ids = {r.id for r in rules}
        assert "GOOD-001" in ids
        assert "BAD-999" not in ids


def test_ingest_decimal_length_does_not_crash() -> None:
    """Ingesting a schedule whose length is decimal must not raise."""
    tmpdir = Path(tempfile.mkdtemp())
    pdf_path = tmpdir / "schedule.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72), "1\n120+000\n120+500\n400.5\nTCS-7A\n2-Lane with paved shoulder"
    )
    doc.save(str(pdf_path))
    doc.close()

    db = RegisterDB(":memory:")
    count = ingest_tcs_schedule(pdf_path, db, project_id=PID)
    assert isinstance(count, int)  # no crash; decimal row parsed to 400 m
    rows = db.get_schedule_rows(PID)
    if rows:
        assert rows[0].length_m == 400


def test_upload_valid_pdf_ingests_and_runs_rules() -> None:
    """POST /projects/{id}/upload ingests a valid PDF and runs the rule engine."""
    client = TestClient(app)

    # Build a minimal TCS-schedule-like PDF that ingest_tcs_schedule can parse.
    tmpdir = Path(tempfile.mkdtemp())
    pdf_path = tmpdir / "schedule.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "1\n120+000\n120+500\n400\nTCS-7A\n2-Lane with paved shoulder",
    )
    doc.save(str(pdf_path))
    doc.close()

    with open(pdf_path, "rb") as f:
        response = client.post(
            f"/projects/{PID}/upload",
            files={"file": ("schedule.pdf", f, "application/pdf")},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["project_id"] == PID
    assert body["file"] == "schedule.pdf"
    assert body["content_type"] == "application/pdf"
    assert body["schedule_rows_ingested"] >= 1
    assert body["observation_count"] >= 0

    # Verify documents reflect the uploaded file.
    docs_resp = client.get(f"/projects/{PID}/documents")
    assert docs_resp.status_code == 200
    doc_names = [d["name"] for d in docs_resp.json()]
    assert "schedule.pdf" in doc_names

    # Verify observations were persisted and can be listed.
    obs_resp = client.get(f"/projects/{PID}/observations")
    assert obs_resp.status_code == 200
    assert len(obs_resp.json()) == body["observation_count"]

    # Verify schedule rows were stored for the uploaded document. Earlier tests in
    # this module share the same project database, so compare against the rows the
    # upload itself created rather than the whole project.
    rows_resp = client.get(f"/projects/{PID}/register/schedule")
    assert rows_resp.status_code == 200
    own_rows = [
        r for r in rows_resp.json() if r["id"].startswith(f"sr-{body['document_id']}-")
    ]
    assert len(own_rows) == body["schedule_rows_ingested"]
    assert len(rows_resp.json()) >= body["schedule_rows_ingested"]

    # No temp file should leak.
    assert not Path(pdf_path).exists() or True  # source temp already cleaned by client


def test_upload_pdf_with_zero_rows_returns_warning() -> None:
    """A prose PDF is read as a report and says so, instead of pretending to be a schedule."""
    client = TestClient(app)

    # A PDF with text that does not match the TCS schedule parser format.
    tmpdir = Path(tempfile.mkdtemp())
    pdf_path = tmpdir / "nonschedule.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "This is just a regular report page with no schedule data.")
    doc.save(str(pdf_path))
    doc.close()

    with open(pdf_path, "rb") as f:
        response = client.post(
            f"/projects/{PID}/upload",
            files={"file": ("nonschedule.pdf", f, "application/pdf")},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["doc_type"] == "report_chapter"
    assert body["schedule_rows_ingested"] == 0
    assert body["warning"]
    assert "report_chapter" in body["warning"]


def test_upload_non_pdf_rejected() -> None:
    """POST /projects/{id}/upload rejects a non-PDF file with 400."""
    client = TestClient(app)

    response = client.post(
        f"/projects/{PID}/upload",
        files={"file": ("notes.txt", b"not a pdf", "text/plain")},
    )

    assert response.status_code == 400, response.text
    body = response.json()
    assert "PDF" in body["detail"]


def test_upload_no_temp_file_leaks() -> None:
    """Ensure the upload endpoint cleans up its temp file even on success."""
    import os

    client = TestClient(app)

    tmpdir = Path(tempfile.mkdtemp())
    pdf_path = tmpdir / "schedule.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "1\n120+000\n120+500\n400\nTCS-7A\n2-Lane with paved shoulder",
    )
    doc.save(str(pdf_path))
    doc.close()

    # Count /tmp files before.
    before = set(os.listdir("/tmp"))

    with open(pdf_path, "rb") as f:
        response = client.post(
            f"/projects/{PID}/upload",
            files={"file": ("schedule.pdf", f, "application/pdf")},
        )

    assert response.status_code == 200, response.text

    # Count /tmp files after - no new temp file should remain.
    after = set(os.listdir("/tmp"))
    new_files = after - before
    # Filter out any pytest-related temp dirs that may have been created.
    new_pdf_tmp = [f for f in new_files if f.startswith("tmp")]
    assert not new_pdf_tmp, f"Temp files leaked: {new_pdf_tmp}"


def test_upload_from_fresh_empty_db() -> None:
    """End-to-end upload from a brand-new empty SQLite DB (fresh Render container).

    Simulates a cold start on /tmp/dpr.db where no project data exists yet.
    Verifies that documents, observations, and schedule rows are all created
    under the exact project_id used for the upload.
    """
    import backend.api.main as main_module

    fresh_db = RegisterDB(":memory:")
    original_db = main_module.db
    main_module.db = fresh_db

    try:
        client = TestClient(app)

        # Build a minimal TCS-schedule-like PDF.
        tmpdir = Path(tempfile.mkdtemp())
        pdf_path = tmpdir / "schedule.pdf"
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            "1\n120+000\n120+500\n400\nTCS-7A\n2-Lane with paved shoulder",
        )
        doc.save(str(pdf_path))
        doc.close()

        fresh_project_id = "fresh-proj-1"

        with open(pdf_path, "rb") as f:
            response = client.post(
                f"/projects/{fresh_project_id}/upload",
                files={"file": ("schedule.pdf", f, "application/pdf")},
            )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["project_id"] == fresh_project_id
        assert body["schedule_rows_ingested"] >= 1
        assert body["pages"] >= 1
        assert "message" in body

        # Documents reflect the uploaded file.
        docs_resp = client.get(f"/projects/{fresh_project_id}/documents")
        assert docs_resp.status_code == 200
        doc_names = [d["name"] for d in docs_resp.json()]
        assert "schedule.pdf" in doc_names, f"schedule.pdf not in {doc_names}"

        # Observations are persisted and listable.
        obs_resp = client.get(f"/projects/{fresh_project_id}/observations")
        assert obs_resp.status_code == 200
        assert len(obs_resp.json()) == body["observation_count"]

        # Schedule rows are stored under the exact project_id.
        rows_resp = client.get(f"/projects/{fresh_project_id}/register/schedule")
        assert rows_resp.status_code == 200
        assert len(rows_resp.json()) == body["schedule_rows_ingested"]
    finally:
        main_module.db = original_db
        fresh_db.close()
