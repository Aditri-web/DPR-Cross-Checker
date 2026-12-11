"""Observation generator enforcing 'no citation, no observation'."""

from __future__ import annotations

import hashlib
from typing import Any

from backend.observations.schema import EvidenceItem, Observation
from backend.register.db import RegisterDB
from backend.rules.loader import Rule


def _resolve_evidence(
    db: RegisterDB, doc_names: dict[str, str], raw_ev: dict[str, Any] | None
) -> EvidenceItem | None:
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


def _obs_id(rule_id: str, finding: dict[str, Any]) -> str:
    """Deterministic, content-based observation id.

    Derived from the rule id, location, and both evidence values so that
    re-running the same checks on unchanged data produces identical ids and
    lets us carry over existing officer decisions instead of overwriting them.
    """
    ev_a = finding.get("evidence_a", {}) or {}
    ev_b = finding.get("evidence_b", {}) or {}
    payload = f"{rule_id}|{finding.get('location', '')}|{ev_a.get('value', '')}|{ev_b.get('value', '')}"
    return f"OBS-{hashlib.sha1(payload.encode()).hexdigest()[:12]}"


def generate_observations(
    db: RegisterDB,
    project_id: str,
    raw_results: list[tuple[Rule, dict[str, Any]]],
    persist: bool = True,
) -> tuple[list[Observation], list[dict[str, Any]]]:
    """Convert raw rule findings into validated Observations.

    Returns (observations, dropped_findings).

    Decision carry-over: when an observation with the same content fingerprint
    already exists and its status is not ``Open`` (i.e. an officer has already
    Accepted/Rejected/Edited it), the existing record is preserved unchanged so
    re-running checks never wipes officer decisions.
    """
    doc_names = {d.id: d.name for d in db.get_documents(project_id)}
    observations: list[Observation] = []
    dropped: list[dict[str, Any]] = []
    emitted: set[str] = set()

    for rule, finding in raw_results:
        obs_id = _obs_id(rule.id, finding)
        # Two findings with the same id are the same observation (e.g. a
        # document ingested twice); keep one.
        if obs_id in emitted:
            continue
        emitted.add(obs_id)

        # Preserve existing officer decisions on unchanged findings.
        existing = db.get_observation(obs_id) if persist else None
        if existing is not None and existing.get("status") != "Open":
            observations.append(Observation(**existing))
            continue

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
            id=obs_id,
            project_id=project_id,
            rule_id=rule.id,
            # A rule may cover one family of comparisons at different grades
            # (e.g. a wording contradiction vs a boundary rounding); the finding
            # states its own severity when the rule's default is too strong.
            severity=finding.get("severity", rule.severity),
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
