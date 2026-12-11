"""Extract TCS sheet identifiers and title-block text from drawing PDFs."""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from backend.register.db import RegisterDB
from backend.register.models import AssetMention, Document, SourceRef

# "TCS-7", "TCS 7A", "TCS- 9 (A)" all name the same sheet family member.
_CODE_RE = re.compile(r"\bTCS[\s\-]*(\d{1,2})\s*\(?([A-C])?\)?", re.IGNORECASE)
# Labels around the title in the drawing frame; never part of the title itself.
_LABEL_LINE = re.compile(
    r"^(TYPICAL CROSS SECTION|NOTES|TCS LOCATION|SCALE|SIZE|REV|DATE|CLIENT|"
    r"PROJECT|TITLE|DRAWING NO|CHECKED BY|DRAWN BY|DESIGNED BY|DPR CONSULTANT|"
    r"NATIONAL HIGHWAYS|N\.?T\.?S\.?$)",
    re.IGNORECASE,
)


def code_family(code: str) -> str:
    """'TCS-7A' -> 'TCS-7'. Used because drawings label a family, schedules split it."""
    match = re.match(r"(TCS-\d+)", code.upper().replace(" ", ""))
    return match.group(1) if match else code.upper().replace(" ", "")


def _title_like(line: str) -> bool:
    """A title line is a phrase, not a dimension, a label or a person's initials."""
    return len(line) >= 8 and len(line.split()) >= 2 and not line.endswith(":")


def extract_title(lines: list[str]) -> str:
    """Reconstruct the TCS title from a drawing frame.

    Two layouts occur in practice: the label and the title on one line
    (``: 4-LANE CARRIAGEWAY WITH ...``) and the label on its own line with the
    title further down, separated by the location/sheet-number fields.
    """
    for i, line in enumerate(lines):
        match = re.match(r"^:\s*(\S.*)$", line)
        if match and _title_like(match.group(1)):
            parts = [match.group(1).strip()]
            for following in lines[i + 1 :]:
                if _title_like(following) and not _LABEL_LINE.match(following):
                    parts.append(following.strip())
                else:
                    break
            return " ".join(parts)

    for i, line in enumerate(lines):
        match = re.match(r"^TCS\s*TITLE\s*:?\s*(.*)$", line, re.IGNORECASE)
        if not match:
            continue
        inline = match.group(1).strip()
        if _title_like(inline):
            return inline
        parts: list[str] = []
        for following in lines[i + 1 :]:
            if _title_like(following) and not _LABEL_LINE.match(following):
                parts.append(following.strip())
            elif parts:
                break
        if parts:
            return " ".join(parts)
    return ""


def ingest_drawing_pdf(
    pdf_path: str | Path,
    db: RegisterDB,
    project_id: str,
    doc_id: str | None = None,
    name: str | None = None,
) -> dict:
    """Register the TCS codes and title-block text that each drawing sheet carries.

    Drawing location tables are frequently images in CAD-exported PDFs, so no
    chainage is claimed here: mentions carry ``has_chainage: False`` and the
    chainage checks skip them.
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
            type="drawing",
            pages=len(pdf),
            has_text_layer=True,
        )
    )

    sheets: list[dict] = []
    for page_idx, page in enumerate(pdf, start=1):
        text = page.get_text("text")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        codes = sorted(
            {
                f"TCS-{m.group(1)}{(m.group(2) or '').upper()}"
                for m in _CODE_RE.finditer(text)
            }
        )
        if not codes:
            continue
        title = extract_title(lines)
        sheets.append({"page": page_idx, "codes": codes, "title": title})
        for code in codes:
            ref_id = f"{doc_id}-p{page_idx}-{code}"
            db.add_source_ref(
                SourceRef(
                    id=ref_id,
                    document_id=doc_id,
                    page=page_idx,
                    table_ref=f"Sheet {code} (page {page_idx}), title block",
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
                        "doc_kind": "drawing",
                        "has_chainage": False,
                        "sheet_page": page_idx,
                        "title": title,
                    },
                    source_ref_id=ref_id,
                )
            )

    return {
        "document_id": doc_id,
        "doc_type": "drawing",
        "pages": len(pdf),
        "sheets": sheets,
        "codes": sorted({c for s in sheets for c in s["codes"]}),
    }
