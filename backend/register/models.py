"""Pydantic data models for the chainage-anchored register."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


DocumentType = Literal[
    "technical_schedule",
    "report_chapter",
    "boq",
    "cost_estimate",
    "drawing",
    "survey_report",
]


class Document(BaseModel):
    id: str
    project_id: str
    name: str
    type: DocumentType
    version: str = "1"
    pages: int = 0
    has_text_layer: bool = True


class SourceRef(BaseModel):
    id: str
    document_id: str
    page: int
    table_ref: str = ""
    bbox: Optional[list[float]] = None


class ScheduleRow(BaseModel):
    id: str
    project_id: str
    schedule_type: str = "TCS"
    serial_no: Optional[int] = None
    ch_from_raw: str
    ch_to_raw: str
    ch_from_m: int
    ch_to_m: int
    length_m: int
    code_raw: str
    code_norm: str
    description_raw: str
    description_norm: str
    source_ref_id: str
    confidence: float = 1.0


class Asset(BaseModel):
    id: str
    project_id: str
    type: str
    ch_start_m: int
    ch_end_m: int
    attributes_json: dict[str, Any] = Field(default_factory=dict)
    canonical: bool = True


class AssetMention(BaseModel):
    id: str
    project_id: str
    asset_id: Optional[str] = None
    document_id: str
    type: str
    ch_start_m: int
    ch_end_m: int
    attributes_json: dict[str, Any] = Field(default_factory=dict)
    source_ref_id: str
    confidence: float = 1.0


class BoqItem(BaseModel):
    id: str
    project_id: str
    section: str = ""
    item_code: str
    description_raw: str
    description_norm: str
    unit: str
    quantity: float
    rate: float
    amount: float
    is_subtotal: bool = False
    is_grand_total: bool = False
    source_ref_id: str
    confidence: float = 1.0


class Fact(BaseModel):
    id: str
    project_id: str
    name: str
    value: str
    unit: str = ""
    source_ref_id: str
    confidence: float = 1.0


class OfficerDecision(BaseModel):
    id: str
    observation_id: str
    action: Literal["accept", "reject", "edit", "comment"]
    reason: str = ""
    comment: str = ""
    edited_severity: Optional[str] = None
    edited_summary: Optional[str] = None
    edited_action: Optional[str] = None
    officer: str = "officer"
    timestamp: str
