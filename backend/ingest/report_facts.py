"""Extract declared facts and TCS code mentions from report-style PDFs.

Everything here is provenance-first: each value keeps the PDF page it came
from, so an observation built on it can cite page and exact wording.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from backend.register.db import RegisterDB
from backend.register.models import AssetMention, Document, Fact, SourceRef

# Each pattern is anchored on a phrase that actually asserts a project length, so
# component lengths ("total length of realignment", "less than 100 km") are not
# mistaken for the corridor length.
_LENGTH_PATTERNS = [
    re.compile(
        r"total length of the (?:project|corridor)[^.]{0,40}?"
        r"(\d{1,3}(?:\.\d{1,3})?)\s*(?:km|Km|KM)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"design length of (?:the )?(?:proposed )?"
        r"(?:highway alignment|project|corridor|road)[^.]{0,30}?"
        r"(\d{1,3}(?:\.\d{1,3})?)\s*(?:km|Km|KM)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:design|existing) length of road\s*=\s*(\d{1,3}(?:\.\d{1,3})?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"road length\s+(\d{1,3}(?:\.\d{1,3})?)\s*(?:km|Km|KM)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"existing length,?\s*km\s+(\d{1,3}(?:\.\d{1,3})?)\s*(?:km|Km|KM)\b",
        re.IGNORECASE,
    ),
]

_CODE_RE = re.compile(r"\bTCS[\s\-]*(\d{1,2}[A-Z]?)\b", re.IGNORECASE)
_DESIGN_LIMITS_RE = re.compile(
    r"design\s+chainage[^0-9]{0,40}?"
    r"(\d{1,3})\s*\+\s*(\d{3})\s*(?:km)?\s*(?:to|TO|-|–)\s*(?:km)?\s*"
    r"(\d{1,3})\s*\+\s*(\d{3})",
    re.IGNORECASE,
)


def _chainage_m(km: str, m: str) -> int:
    return int(km) * 1000 + int(m)


def ingest_report_pdf(
    pdf_path: str | Path,
    db: RegisterDB,
    project_id: str,
    doc_id: str | None = None,
    doc_type: str = "report_chapter",
    name: str | None = None,
) -> dict:
    """Extract length/limit facts and code mentions from a report PDF.

    Returns a summary dict of what was found.
    """
    path = Path(pdf_path)
    doc_id = doc_id or f"doc-{path.stem}"
    doc_name = name or path.name
    pdf = pymupdf.open(str(path))

    db.add_document(
        Document(
            id=doc_id,
            project_id=project_id,
            name=doc_name,
            type=doc_type,  # type: ignore[arg-type]
            pages=len(pdf),
            has_text_layer=True,
        )
    )

    lengths: list[dict] = []
    limits: list[dict] = []
    codes: dict[str, int] = {}
    fact_seq = 0

    def add_fact(pid: str, page: int, fact_name: str, value: str, unit: str) -> None:
        nonlocal fact_seq
        fact_seq += 1
        ref_id = f"{doc_id}-p{page}-f{fact_seq}"
        db.add_source_ref(
            SourceRef(id=ref_id, document_id=doc_id, page=page, table_ref=f"Page {page}")
        )
        db.add_fact(
            Fact(
                id=f"fact-{doc_id}-p{page}-{fact_seq}",
                project_id=project_id,
                name=fact_name,
                value=value,
                unit=unit,
                source_ref_id=ref_id,
            )
        )

    for page_idx, page in enumerate(pdf, start=1):
        text = page.get_text("text")
        flat = " ".join(text.split())

        # Declared project lengths, only from sentences that assert a corridor length.
        seen_values: set[tuple[str, str]] = set()
        for pattern in _LENGTH_PATTERNS:
            for match in pattern.finditer(flat):
                value = match.group(1)
                if (value, match.group(0)[:40]) in seen_values:
                    continue
                seen_values.add((value, match.group(0)[:40]))
                context = flat[max(0, match.start() - 80) : match.end() + 20]
                lengths.append(
                    {"page": page_idx, "km": value, "context": " ".join(context.split())}
                )
                add_fact("project_length_km", page_idx, "project_length_km", value, "km")

        # Design chainage limits.
        for match in _DESIGN_LIMITS_RE.finditer(flat):
            start = _chainage_m(match.group(1), match.group(2))
            end = _chainage_m(match.group(3), match.group(4))
            limits.append({"page": page_idx, "start_m": start, "end_m": end})
            add_fact("chainage_start_m", page_idx, "chainage_start_m", str(start), "m")
            add_fact("chainage_end_m", page_idx, "chainage_end_m", str(end), "m")

        # TCS code mentions.
        for match in _CODE_RE.finditer(text):
            code = f"TCS-{match.group(1).upper()}"
            first_page = codes.setdefault(code, page_idx)
            if first_page == page_idx:
                ref_id = f"{doc_id}-p{page_idx}-{code}"
                db.add_source_ref(
                    SourceRef(
                        id=ref_id,
                        document_id=doc_id,
                        page=page_idx,
                        table_ref=f"Page {page_idx}, {code} mention",
                    )
                )
                db.add_asset_mention(
                    AssetMention(
                        id=f"am-{doc_id}-p{page_idx}-{code}",
                        project_id=project_id,
                        asset_id=code,
                        document_id=doc_id,
                        type="tcs_section",
                        ch_start_m=0,
                        ch_end_m=0,
                        attributes_json={
                            "doc_kind": doc_type,
                            "has_chainage": False,
                            "mention_page": page_idx,
                        },
                        source_ref_id=ref_id,
                    )
                )

    return {
        "document_id": doc_id,
        "doc_type": doc_type,
        "pages": len(pdf),
        "lengths": lengths,
        "limits": limits,
        "codes": sorted(codes),
    }
