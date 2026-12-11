"""SQLite persistence for the chainage-anchored register, observations, and decisions."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from backend.register.models import (
    Asset,
    AssetMention,
    BoqItem,
    Document,
    Fact,
    OfficerDecision,
    ScheduleRow,
    SourceRef,
)


class RegisterDB:
    """SQLite-backed store for DPR documents, register entities, observations, and decisions."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._tx_depth = 0
        self._init_schema()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Batch many writes into one commit.

        Ingestion inserts thousands of rows; committing each one individually is
        dominated by fsync rather than by work. Nested use is safe.
        """
        self._tx_depth += 1
        try:
            yield
        finally:
            self._tx_depth -= 1
            if self._tx_depth == 0:
                with self._lock:
                    self.conn.commit()

    def _commit(self) -> None:
        """Commit unless a surrounding transaction will commit later."""
        if self._tx_depth == 0:
            self.conn.commit()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self.conn.cursor()
            cur.executescript(
                """
            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                version TEXT NOT NULL,
                pages INTEGER NOT NULL,
                has_text_layer INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS source_refs (
                id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL,
                page INTEGER NOT NULL,
                table_ref TEXT NOT NULL,
                bbox_json TEXT
            );

            CREATE TABLE IF NOT EXISTS schedule_rows (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                schedule_type TEXT NOT NULL,
                serial_no INTEGER,
                ch_from_raw TEXT NOT NULL,
                ch_to_raw TEXT NOT NULL,
                ch_from_m INTEGER NOT NULL,
                ch_to_m INTEGER NOT NULL,
                length_m INTEGER NOT NULL,
                code_raw TEXT NOT NULL,
                code_norm TEXT NOT NULL,
                description_raw TEXT NOT NULL,
                description_norm TEXT NOT NULL,
                source_ref_id TEXT NOT NULL,
                confidence REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS assets (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                type TEXT NOT NULL,
                ch_start_m INTEGER NOT NULL,
                ch_end_m INTEGER NOT NULL,
                attributes_json TEXT NOT NULL,
                canonical INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS asset_mentions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                asset_id TEXT,
                document_id TEXT NOT NULL,
                type TEXT NOT NULL,
                ch_start_m INTEGER NOT NULL,
                ch_end_m INTEGER NOT NULL,
                attributes_json TEXT NOT NULL,
                source_ref_id TEXT NOT NULL,
                confidence REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS boq_items (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                section TEXT NOT NULL,
                item_code TEXT NOT NULL,
                description_raw TEXT NOT NULL,
                description_norm TEXT NOT NULL,
                unit TEXT NOT NULL,
                quantity REAL NOT NULL,
                rate REAL NOT NULL,
                amount REAL NOT NULL,
                is_subtotal INTEGER NOT NULL,
                is_grand_total INTEGER NOT NULL,
                source_ref_id TEXT NOT NULL,
                confidence REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS facts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                name TEXT NOT NULL,
                value TEXT NOT NULL,
                unit TEXT NOT NULL,
                source_ref_id TEXT NOT NULL,
                confidence REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS observations (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                rule_id TEXT NOT NULL,
                severity TEXT NOT NULL,
                category TEXT NOT NULL,
                location TEXT NOT NULL,
                summary TEXT NOT NULL,
                evidence_a_json TEXT NOT NULL,
                evidence_b_json TEXT,
                requirement_json TEXT NOT NULL,
                suggested_action TEXT NOT NULL,
                confidence TEXT NOT NULL,
                status TEXT NOT NULL,
                label TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS decisions (
                id TEXT PRIMARY KEY,
                observation_id TEXT NOT NULL,
                action TEXT NOT NULL,
                reason TEXT NOT NULL,
                comment TEXT NOT NULL,
                edited_severity TEXT,
                edited_summary TEXT,
                edited_action TEXT,
                officer TEXT NOT NULL,
                timestamp TEXT NOT NULL
            );
            """
            )
            self._commit()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    # --- Insert helpers ---

    def add_document(self, doc: Document) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO documents (id, project_id, name, type, version, pages, has_text_layer)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc.id,
                    doc.project_id,
                    doc.name,
                    doc.type,
                    doc.version,
                    doc.pages,
                    int(doc.has_text_layer),
                ),
            )
            self._commit()

    def add_source_ref(self, ref: SourceRef) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO source_refs (id, document_id, page, table_ref, bbox_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    ref.id,
                    ref.document_id,
                    ref.page,
                    ref.table_ref,
                    json.dumps(ref.bbox) if ref.bbox else None,
                ),
            )
            self._commit()

    def add_schedule_row(self, row: ScheduleRow) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO schedule_rows (
                    id, project_id, schedule_type, serial_no, ch_from_raw, ch_to_raw,
                    ch_from_m, ch_to_m, length_m, code_raw, code_norm,
                    description_raw, description_norm, source_ref_id, confidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row.id,
                    row.project_id,
                    row.schedule_type,
                    row.serial_no,
                    row.ch_from_raw,
                    row.ch_to_raw,
                    row.ch_from_m,
                    row.ch_to_m,
                    row.length_m,
                    row.code_raw,
                    row.code_norm,
                    row.description_raw,
                    row.description_norm,
                    row.source_ref_id,
                    row.confidence,
                ),
            )
            self._commit()

    def add_asset(self, asset: Asset) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO assets (id, project_id, type, ch_start_m, ch_end_m, attributes_json, canonical)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asset.id,
                    asset.project_id,
                    asset.type,
                    asset.ch_start_m,
                    asset.ch_end_m,
                    json.dumps(asset.attributes_json),
                    int(asset.canonical),
                ),
            )
            self._commit()

    def add_asset_mention(self, mention: AssetMention) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO asset_mentions (
                    id, project_id, asset_id, document_id, type, ch_start_m, ch_end_m,
                    attributes_json, source_ref_id, confidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mention.id,
                    mention.project_id,
                    mention.asset_id,
                    mention.document_id,
                    mention.type,
                    mention.ch_start_m,
                    mention.ch_end_m,
                    json.dumps(mention.attributes_json),
                    mention.source_ref_id,
                    mention.confidence,
                ),
            )
            self._commit()

    def add_boq_item(self, item: BoqItem) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO boq_items (
                    id, project_id, section, item_code, description_raw, description_norm,
                    unit, quantity, rate, amount, is_subtotal, is_grand_total,
                    source_ref_id, confidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.id,
                    item.project_id,
                    item.section,
                    item.item_code,
                    item.description_raw,
                    item.description_norm,
                    item.unit,
                    item.quantity,
                    item.rate,
                    item.amount,
                    int(item.is_subtotal),
                    int(item.is_grand_total),
                    item.source_ref_id,
                    item.confidence,
                ),
            )
            self._commit()

    def add_fact(self, fact: Fact) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO facts (id, project_id, name, value, unit, source_ref_id, confidence)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fact.id,
                    fact.project_id,
                    fact.name,
                    fact.value,
                    fact.unit,
                    fact.source_ref_id,
                    fact.confidence,
                ),
            )
            self._commit()

    def add_decision(self, decision: OfficerDecision) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO decisions (
                    id, observation_id, action, reason, comment,
                    edited_severity, edited_summary, edited_action, officer, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.id,
                    decision.observation_id,
                    decision.action,
                    decision.reason,
                    decision.comment,
                    decision.edited_severity,
                    decision.edited_summary,
                    decision.edited_action,
                    decision.officer,
                    decision.timestamp,
                ),
            )
            self._commit()

    # --- Query helpers ---

    @staticmethod
    def _obs_row_to_dict(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": r["id"],
            "project_id": r["project_id"],
            "rule_id": r["rule_id"],
            "severity": r["severity"],
            "category": r["category"],
            "location": r["location"],
            "summary": r["summary"],
            "evidence_a": json.loads(r["evidence_a_json"]),
            "evidence_b": json.loads(r["evidence_b_json"])
            if r["evidence_b_json"]
            else None,
            "requirement": json.loads(r["requirement_json"]),
            "suggested_action": r["suggested_action"],
            "confidence": r["confidence"],
            "status": r["status"],
            "label": r["label"],
        }

    def get_source_ref(self, ref_id: str) -> SourceRef | None:
        row = self.conn.execute(
            "SELECT * FROM source_refs WHERE id = ?", (ref_id,)
        ).fetchone()
        if not row:
            return None
        return SourceRef(
            id=row["id"],
            document_id=row["document_id"],
            page=row["page"],
            table_ref=row["table_ref"],
            bbox=json.loads(row["bbox_json"]) if row["bbox_json"] else None,
        )

    def get_source_refs(self, project_id: str) -> dict[str, SourceRef]:
        """All source references belonging to a project's documents, keyed by id."""
        rows = self.conn.execute(
            """
            SELECT sr.* FROM source_refs sr
            JOIN documents d ON d.id = sr.document_id
            WHERE d.project_id = ?
            """,
            (project_id,),
        ).fetchall()
        return {
            r["id"]: SourceRef(
                id=r["id"],
                document_id=r["document_id"],
                page=r["page"],
                table_ref=r["table_ref"],
                bbox=json.loads(r["bbox_json"]) if r["bbox_json"] else None,
            )
            for r in rows
        }

    def get_documents(self, project_id: str) -> list[Document]:
        rows = self.conn.execute(
            "SELECT * FROM documents WHERE project_id = ?", (project_id,)
        ).fetchall()
        return [
            Document(
                id=r["id"],
                project_id=r["project_id"],
                name=r["name"],
                type=r["type"],
                version=r["version"],
                pages=r["pages"],
                has_text_layer=bool(r["has_text_layer"]),
            )
            for r in rows
        ]

    def get_schedule_rows(self, project_id: str) -> list[ScheduleRow]:
        rows = self.conn.execute(
            "SELECT * FROM schedule_rows WHERE project_id = ? ORDER BY ch_from_m ASC",
            (project_id,),
        ).fetchall()
        return [ScheduleRow(**dict(r)) for r in rows]

    def get_boq_items(self, project_id: str) -> list[BoqItem]:
        rows = self.conn.execute(
            "SELECT * FROM boq_items WHERE project_id = ?", (project_id,)
        ).fetchall()
        return [
            BoqItem(
                **{
                    **dict(r),
                    "is_subtotal": bool(r["is_subtotal"]),
                    "is_grand_total": bool(r["is_grand_total"]),
                }
            )
            for r in rows
        ]

    def get_facts(self, project_id: str) -> list[Fact]:
        rows = self.conn.execute(
            "SELECT * FROM facts WHERE project_id = ?", (project_id,)
        ).fetchall()
        return [Fact(**dict(r)) for r in rows]

    def get_asset_mentions(self, project_id: str) -> list[AssetMention]:
        rows = self.conn.execute(
            "SELECT * FROM asset_mentions WHERE project_id = ?", (project_id,)
        ).fetchall()
        return [
            AssetMention(
                **{
                    **dict(r),
                    "attributes_json": json.loads(r["attributes_json"]),
                }
            )
            for r in rows
        ]

    def get_observation(self, obs_id: str) -> dict[str, Any] | None:
        """Return a single observation by id, or None if not present."""
        row = self.conn.execute(
            "SELECT * FROM observations WHERE id = ?", (obs_id,)
        ).fetchone()
        if not row:
            return None
        return self._obs_row_to_dict(row)

    def save_observation(self, obs: dict[str, Any]) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO observations (
                    id, project_id, rule_id, severity, category, location, summary,
                    evidence_a_json, evidence_b_json, requirement_json,
                    suggested_action, confidence, status, label
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    obs["id"],
                    obs["project_id"],
                    obs["rule_id"],
                    obs["severity"],
                    obs["category"],
                    obs["location"],
                    obs["summary"],
                    json.dumps(obs["evidence_a"]),
                    json.dumps(obs["evidence_b"]) if obs.get("evidence_b") else None,
                    json.dumps(obs["requirement"]),
                    obs["suggested_action"],
                    obs["confidence"],
                    obs["status"],
                    obs["label"],
                ),
            )
            self._commit()

    def get_observations(
        self,
        project_id: str,
        severity: str | None = None,
        category: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM observations WHERE project_id = ?"
        params: list[Any] = [project_id]
        if severity:
            query += " AND severity = ?"
            params.append(severity)
        if category:
            query += " AND category = ?"
            params.append(category)
        if status:
            query += " AND status = ?"
            params.append(status)
        rows = self.conn.execute(query, params).fetchall()
        return [self._obs_row_to_dict(r) for r in rows]

    def update_observation_status(self, obs_id: str, status: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE observations SET status = ? WHERE id = ?", (status, obs_id)
            )
            self._commit()
