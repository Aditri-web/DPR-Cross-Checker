"""Observation schema matching PRD section 6.6 and AGENTS.md section 6."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel


class EvidenceItem(BaseModel):
    file: str
    page: int
    table_ref: str
    value: str
    bbox: Optional[list[float]] = None


class Observation(BaseModel):
    id: str
    project_id: str
    rule_id: str
    severity: Literal["Critical", "Major", "Minor", "Advisory"]
    category: str
    location: str
    summary: str
    evidence_a: EvidenceItem
    evidence_b: Optional[EvidenceItem] = None
    requirement: dict[str, str]
    suggested_action: str
    confidence: Literal["High", "Medium", "Low"]
    status: Literal["Open", "Accepted", "Rejected", "Edited", "Resolved"] = "Open"
    label: str = "Machine-generated, for officer review"
