"""FastAPI backend for the Chainage-Anchored DPR Cross-Checker."""

from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from backend.engine.runner import run_rules_on_project
from backend.observations.generator import generate_observations
from backend.observations.pdf_report import build_project_pdf_report
from backend.register.db import RegisterDB
from backend.register.models import OfficerDecision
from backend.rules.loader import load_rules

# Ensure the SQLite database's parent directory exists at import time so that
# RegisterDB can open/create the file (e.g. /data/dpr.db on Railway).
DB_PATH = os.environ.get("DPR_DB_PATH", "dpr_register.db")
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
db = RegisterDB(DB_PATH)

# Frontend build output (populated by the Docker multi-stage build).
# __file__ = <root>/backend/api/main.py -> three parents up = <root>.
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
FRONTEND_ASSETS = FRONTEND_DIST / "assets"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Re-ensure the data directory exists on every startup (defensive for
    # ephemeral filesystems / volume re-attachment).
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(
    title="DPR Cross-Checker API",
    description="Chainage-Anchored DPR Cross-Checker backend (NHAI Hackathon 8.0)",
    version="0.1.0",
    lifespan=lifespan,
)

_default_cors_origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
_cors_env = os.environ.get("CORS_ALLOW_ORIGINS", "").strip()
allow_origins = [
    o.strip() for o in _cors_env.split(",") if o.strip()
] or _default_cors_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve built frontend static assets (JS/CSS) at /assets.
# Registered as a route (before the SPA catch-all) so asset requests take
# priority over the fallback.
if FRONTEND_ASSETS.is_dir():

    @app.get("/assets/{file_path:path}")
    def serve_asset(file_path: str) -> Response:
        file = FRONTEND_ASSETS / file_path
        if file.is_file():
            return FileResponse(file)
        raise HTTPException(status_code=404)


class DecisionRequest(BaseModel):
    action: Literal["accept", "reject", "edit", "comment"]
    reason: str = ""
    comment: str = ""
    edited_severity: str | None = None
    edited_summary: str | None = None
    edited_action: str | None = None
    officer: str = "officer"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/rules")
def list_rules(active_only: bool = True) -> list[dict[str, Any]]:
    return [r.model_dump() for r in load_rules(active_only=active_only)]


@app.get("/projects/{project_id}/documents")
def list_documents(project_id: str) -> list[dict[str, Any]]:
    return [d.model_dump() for d in db.get_documents(project_id)]


@app.get("/projects/{project_id}/register/schedule")
def list_schedule_rows(project_id: str) -> list[dict[str, Any]]:
    return [r.model_dump() for r in db.get_schedule_rows(project_id)]


@app.get("/projects/{project_id}/register/boq")
def list_boq_items(project_id: str) -> list[dict[str, Any]]:
    return [b.model_dump() for b in db.get_boq_items(project_id)]


@app.post("/projects/{project_id}/run")
def run_checks(project_id: str) -> dict[str, Any]:
    raw_results = run_rules_on_project(db, project_id)
    observations, dropped = generate_observations(
        db, project_id, raw_results, persist=True
    )
    return {
        "project_id": project_id,
        "observation_count": len(observations),
        "dropped_count": len(dropped),
        "observations": [o.model_dump() for o in observations],
    }


@app.get("/projects/{project_id}/observations")
def list_observations(
    project_id: str,
    severity: str | None = None,
    category: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    return db.get_observations(
        project_id, severity=severity, category=category, status=status
    )


@app.post("/observations/{observation_id}/decision")
def record_decision(observation_id: str, req: DecisionRequest) -> dict[str, Any]:
    status_map = {
        "accept": "Accepted",
        "reject": "Rejected",
        "edit": "Edited",
    }
    decision = OfficerDecision(
        id=f"DEC-{uuid.uuid4().hex[:8]}",
        observation_id=observation_id,
        action=req.action,
        reason=req.reason,
        comment=req.comment,
        edited_severity=req.edited_severity,
        edited_summary=req.edited_summary,
        edited_action=req.edited_action,
        officer=req.officer,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    db.add_decision(decision)
    if req.action in status_map:
        db.update_observation_status(observation_id, status_map[req.action])
    return decision.model_dump()


@app.get("/projects/{project_id}/report.pdf")
def download_pdf_report(project_id: str) -> Response:
    pdf_bytes = build_project_pdf_report(db, project_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{project_id}_audit_report.pdf"'
        },
    )


# --- SPA fallback -----------------------------------------------------------
# Any route not matched by an API endpoint or the /assets mount is served the
# built React index.html so client-side routing works. This route is registered
# LAST so all API routes take precedence.
@app.get("/{full_path:path}")
def spa_fallback(full_path: str) -> Response:
    # Never intercept static asset requests; let the /assets mount handle them.
    if full_path.startswith("assets/"):
        raise HTTPException(status_code=404)
    index_path = FRONTEND_DIST / "index.html"
    if not index_path.exists():
        raise HTTPException(
            status_code=404, detail="Frontend not built. Run `npm run build` first."
        )
    return FileResponse(index_path)
