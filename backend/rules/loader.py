"""YAML rule loader and validator."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)


class RuleReference(BaseModel):
    type: Literal[
        "internal_check", "IRC_clause", "MoRTH_spec", "circular", "RFP_checklist"
    ]
    citation: str


class Rule(BaseModel):
    id: str
    title: str
    category: Literal[
        "schedule_integrity",
        "cross_document",
        "boq",
        "completeness",
        "typo",
        "compliance",
    ]
    status: Literal["active", "draft", "disabled"]
    severity: Literal["Critical", "Major", "Minor", "Advisory"]
    applies_to: str
    logic: str
    params: dict[str, Any] = Field(default_factory=dict)
    reference: RuleReference
    message_template: str
    suggested_action: str
    version: int = 1
    owner: str = "team"


DEFAULT_RULES_DIR = Path(__file__).parent / "definitions"


def load_rules(
    rules_dir: Path | str = DEFAULT_RULES_DIR, active_only: bool = True
) -> list[Rule]:
    """Load and validate all YAML rules from rules_dir.

    A single malformed rule file no longer aborts the entire load: invalid
    rules are skipped with a logged warning and the remaining valid rules are
    returned.
    """
    path = Path(rules_dir)
    if not path.exists():
        return []

    rules: list[Rule] = []
    for yaml_file in sorted(path.glob("*.yaml")):
        try:
            with yaml_file.open("r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except OSError as exc:
            logger.warning("Could not read rule file %s: %s", yaml_file, exc)
            continue
        except yaml.YAMLError as exc:
            logger.warning("Invalid YAML in rule file %s: %s", yaml_file, exc)
            continue
        if not data:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            try:
                rule = Rule(**item)
            except ValidationError as exc:
                logger.warning("Skipping invalid rule in %s: %s", yaml_file, exc)
                continue
            if active_only and rule.status != "active":
                continue
            rules.append(rule)
    return rules
