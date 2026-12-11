"""Unit tests for the SQLite register, rule engine, observation generator, and FastAPI."""

from fastapi.testclient import TestClient

from backend.api.main import app
from backend.engine.runner import run_rules_on_project
from backend.observations.generator import generate_observations
from backend.register.chainage import normalise_code, normalise_text, parse_chainage_m
from backend.register.db import RegisterDB
from backend.register.models import BoqItem, Document, ScheduleRow, SourceRef


def _seed_sample_db() -> RegisterDB:
    db = RegisterDB(":memory:")
    pid = "proj-1"
    db.add_document(
        Document(
            id="doc-sch",
            project_id=pid,
            name="TCS_Schedule.pdf",
            type="technical_schedule",
            pages=5,
        )
    )
    db.add_document(
        Document(id="doc-boq", project_id=pid, name="BOQ.pdf", type="boq", pages=10)
    )
    db.add_source_ref(
        SourceRef(id="ref-1", document_id="doc-sch", page=1, table_ref="Table 1, Row 1")
    )
    db.add_source_ref(
        SourceRef(id="ref-2", document_id="doc-sch", page=1, table_ref="Table 1, Row 2")
    )
    db.add_source_ref(
        SourceRef(
            id="ref-boq-1", document_id="doc-boq", page=2, table_ref="BOQ Sec 1, Item 1"
        )
    )

    # Row 1: 120+000 to 120+500, stated length 400 (error: should be 500 -> SCH-001)
    db.add_schedule_row(
        ScheduleRow(
            id="sr-1",
            project_id=pid,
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
    # Row 2: starts at 120+600 (gap of 100 m -> SCH-002)
    db.add_schedule_row(
        ScheduleRow(
            id="sr-2",
            project_id=pid,
            serial_no=2,
            ch_from_raw="120+600",
            ch_to_raw="121+000",
            ch_from_m=parse_chainage_m("120+600"),
            ch_to_m=parse_chainage_m("121+000"),
            length_m=400,
            code_raw="TCS-7(A)",
            code_norm=normalise_code("TCS-7(A)"),
            description_raw="2-Lane without paved shoulder",
            description_norm=normalise_text("2-Lane without paved shoulder")[0],
            source_ref_id="ref-2",
        )
    )

    # BOQ item with arithmetic mismatch (10 * 500 = 5000, stated 5500 -> BOQ-001)
    db.add_boq_item(
        BoqItem(
            id="boq-1",
            project_id=pid,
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


def test_rule_engine_and_observations() -> None:
    db = _seed_sample_db()
    raw_results = run_rules_on_project(db, "proj-1")
    observations, dropped = generate_observations(
        db, "proj-1", raw_results, persist=True
    )

    assert len(dropped) == 0
    rule_ids = {o.rule_id for o in observations}
    assert "SCH-001" in rule_ids
    assert "SCH-002" in rule_ids
    assert "SCH-005" in rule_ids
    assert "BOQ-001" in rule_ids
    for obs in observations:
        assert obs.label == "Machine-generated, for officer review"
        assert obs.evidence_a.file in {"TCS_Schedule.pdf", "BOQ.pdf"}


def test_api_health_and_rules() -> None:
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    rules_resp = client.get("/rules")
    assert rules_resp.status_code == 200
    assert len(rules_resp.json()) >= 6
