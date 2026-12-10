"""Observation generator enforcing 'no citation, no observation'."""

from __future__ import annotations

from typing import Any

from backend.observations.schema import EvidenceItem, Observation
from backend.register.db import RegisterDB
from backend.rules.loader import Rule


def _resolve_evidence(db: RegisterDB, doc_names: dict[str, str], raw_ev: dict[str, Any] | None) -> EvidenceItem | None:
    if not raw_ev:
        return None
    ref_id = raw_ev.get("source_ref_id")
    if not ref_id:
        return None
    ref = db.get_source_ref(ref_id)
    if not ref:
        return None
    return EvidenceItem(
        file=doc_names.get(ref.document_id, ref.document_id),
        page=ref.page,
        table_ref=ref.table_ref,
        value=str(raw_ev.get("value", "")),
        bbox=ref.bbox,
    )


def generate_observations(
    db: RegisterDB,
    project_id: str,
    raw_results: list[tuple[Rule, dict[str, Any]]],
    persist: bool = True,
) -> tuple[list[Observation], list[dict[str, Any]]]:
    """Convert raw rule findings into validated Observations.

    Returns (observations, dropped_findings).
    """
    doc_names = {d.id: d.name for d in db.get_documents(project_id)}
    observations: list[Observation] = []
    dropped: list[dict[str, Any]] = []

    for idx, (rule, finding) in enumerate(raw_results, start=1):
        ev_a = _resolve_evidence(db, doc_names, finding.get("evidence_a"))
        if ev_a is None or not rule.reference.citation:
            dropped.append(
                {
                    "rule_id": rule.id,
                    "reason": "Missing source reference or requirement citation (no citation, no observation)",
                    "finding": finding,
                }
            )
            continue

        ev_b = _resolve_evidence(db, doc_names, finding.get("evidence_b"))
        tvars = finding.get("template_vars", {})
        summary = " ".join(rule.message_template.format(**tvars).split())
        suggested_action = " ".join(rule.suggested_action.format(**tvars).split())

        obs = Observation(
            id=f"OBS-{idx:04d}",
            project_id=project_id,
            rule_id=rule.id,
            severity=rule.severity,
            category=rule.category,
            location=finding["location"],
            summary=summary,
            evidence_a=ev_a,
            evidence_b=ev_b,
            requirement={
                "rule_id": rule.id,
                "type": rule.reference.type,
                "citation": rule.reference.citation,
            },
            suggested_action=suggested_action,
            confidence=finding.get("confidence", "High"),
            status="Open",
            label="Machine-generated, for officer review",
        )
        observations.append(obs)
        if persist:
            db.save_observation(obs.model_dump())

    return observations, dropped
