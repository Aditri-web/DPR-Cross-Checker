"""FastAPI backend for the Chainage-Anchored DPR Cross-Checker."""

from __future__ import annotations

import hashlib
import os
import tempfile
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from backend.engine.runner import run_rules_on_project
from backend.ingest.documents import ingest_document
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


@app.get("/version")
def version() -> dict[str, str]:
    """Report which commit this instance is running, for deploy verification.

    Render injects RENDER_GIT_COMMIT at build time; values fall back to
    "unknown" when running outside that platform (e.g. locally).
    """
    return {
        "commit": os.environ.get("RENDER_GIT_COMMIT", "unknown"),
        "branch": os.environ.get("RENDER_GIT_BRANCH", "unknown"),
        "service": os.environ.get("RENDER_SERVICE_NAME", "local"),
        "api_version": app.version,
    }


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


MAX_UPLOAD_SIZE_MB = 50
MAX_UPLOAD_SIZE_BYTES = MAX_UPLOAD_SIZE_MB * 1024 * 1024

_ALLOWED_SUFFIXES = (".pdf", ".xlsx", ".xlsm")


def _doc_id_for(filename: str, digest: str) -> str:
    """Stable document id from the original name plus content hash.

    Re-uploading an identical file replaces the same document instead of
    creating a duplicate, while a changed file gets its own record.
    """
    stem = Path(filename).stem
    slug = "".join(c if c.isalnum() or c in "-_" else "-" for c in stem).strip("-") or "document"
    return f"doc-{slug[:60]}-{digest[:8]}"


@app.post("/projects/{project_id}/upload")
def upload_project_document(
    project_id: str, file: UploadFile = File(...)  # noqa: B008
) -> dict[str, Any]:
    """Upload any DPR document, classify it, extract what it states, then re-run checks.

    Supported: TCS schedule PDFs, drawing PDFs, report PDFs and cost-estimate
    workbooks (.xlsx/.xlsm). The file is classified first so a report is never
    parsed as if it were a chainage schedule. Extraction is provenance-first:
    every claim keeps the page or sheet it came from. After ingestion the
    deterministic rule engine runs across everything uploaded for the project.
    """
    content_type = file.content_type or ""
    filename = file.filename or ""
    suffix = Path(filename).suffix.lower()
    if suffix not in _ALLOWED_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail=(
                "Unsupported file type. Upload a PDF (.pdf) or an Excel "
                "workbook (.xlsx/.xlsm)."
            ),
        )

    tmp_path: str | None = None
    try:
        safe_name = "".join(c for c in filename if c.isalnum() or c in ".-_") or "upload"
        digest = hashlib.sha256()
        with tempfile.NamedTemporaryFile(
            suffix=suffix,
            delete=False,
            dir=tempfile.gettempdir(),
            prefix="dpr-upload-",
        ) as tmp:
            tmp_path = tmp.name
            total = 0
            while True:
                chunk = file.file.read(1024 * 1024)  # 1 MiB chunks
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_UPLOAD_SIZE_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File too large. Maximum size is {MAX_UPLOAD_SIZE_MB} MB.",
                    )
                digest.update(chunk)
                tmp.write(chunk)

        if total == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        doc_id = _doc_id_for(safe_name, digest.hexdigest())

        try:
            result = ingest_document(
                tmp_path,
                db,
                project_id=project_id,
                doc_id=doc_id,
                name=filename,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Could not extract any content from {filename}: {exc}",
            ) from exc

        # Re-run every check over everything uploaded for this project.
        raw_results = run_rules_on_project(db, project_id)
        observations, dropped = generate_observations(
            db, project_id, raw_results, persist=True
        )

        doc_type = result.get("doc_type", "unknown")
        summary = result.get("summary", "")
        open_total = len(observations)

        contributed = bool(
            result.get("rows")
            or result.get("schedule_mentions")
            or result.get("lane_mentions")
            or result.get("boq_items")
            or result.get("codes")
            or result.get("sheets")
            or result.get("lengths")
        )
        message = (
            f"Uploaded {filename} ({total / 1024:.0f} KB) as {doc_type}: {summary}. "
            f"{open_total} observation(s) now open across this project."
        )

        return {
            "project_id": project_id,
            "file": filename,
            "document_id": doc_id,
            "doc_type": doc_type,
            "content_type": content_type,
            "size_bytes": total,
            "pages": result.get("pages", result.get("sheets", 0)),
            "schedule_rows_ingested": result.get("rows", result.get("schedule_mentions", 0)),
            "boq_items_ingested": result.get("boq_items", 0),
            "observation_count": open_total,
            "dropped_count": len(dropped),
            "message": message,
            "warning": None if contributed else (
                f"{filename} was stored as {doc_type}, but the checker found nothing "
                "in it it can compare: no chainage rows, no TCS codes and no stated "
                "lengths. Upload the documents you want cross-checked (TCS schedule, "
                "drawings, report, cost estimate) so the checks have something to work with."
            ),
            "ingestion": result,
        }
    finally:
        if tmp_path and Path(tmp_path).exists():
            Path(tmp_path).unlink(missing_ok=True)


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
