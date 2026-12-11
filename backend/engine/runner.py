"""Rule engine runner: executes active rules against a project's register."""

from __future__ import annotations

from typing import Any

from backend.engine.checks import CHECK_REGISTRY
from backend.register.db import RegisterDB
from backend.rules.loader import Rule, load_rules


def run_rules_on_project(
    db: RegisterDB,
    project_id: str,
    rules: list[Rule] | None = None,
) -> list[tuple[Rule, dict[str, Any]]]:
    """Run all active rules against the register for project_id.

    Returns a list of (Rule, raw_finding) pairs.
    """
    active_rules = rules if rules is not None else load_rules(active_only=True)
    schedule_rows = db.get_schedule_rows(project_id)
    boq_items = db.get_boq_items(project_id)
    asset_mentions = db.get_asset_mentions(project_id)
    facts = db.get_facts(project_id)
    source_refs = db.get_source_refs(project_id)
    documents = {d.id: d for d in db.get_documents(project_id)}

    results: list[tuple[Rule, dict[str, Any]]] = []
    for rule in active_rules:
        if rule.status != "active":
            continue
        fn = CHECK_REGISTRY.get(rule.logic)
        if fn is None:
            continue
        raw_findings = fn(
            rows=schedule_rows,
            boq_items=boq_items,
            asset_mentions=asset_mentions,
            facts=facts,
            source_refs=source_refs,
            documents=documents,
            rule=rule,
        )
        for finding in raw_findings:
            results.append((rule, finding))
    return results
