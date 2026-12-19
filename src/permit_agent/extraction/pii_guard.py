"""PII Isolation & Redaction Guardrail for External LLM/VLM Calls (PRD Section 9).

Ensures applicant personal contact details (personal email addresses, phone numbers,
SSNs, and Owner/Applicant contact blocks in architectural title blocks) are masked
both in text prompts and in rendered image crops before leaving the municipal boundary
to external Vision/LLM APIs, without obscuring architectural dimensions or parcel APNs.
"""

from __future__ import annotations

from pathlib import Path
import re

from PIL import Image, ImageDraw
import pymupdf as fitz

EMAIL_PII_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_PII_RE = re.compile(
    r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)"
)
SSN_PII_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
OWNER_CONTACT_LINE_RE = re.compile(
    r"\b(?:OWNER|APPLICANT\s+NAME|HOMEOWNER|CONTACT\s+PERSON|CLIENT)\s*:\s*([A-Z][A-Za-z ,.'-]{2,50})",
    re.IGNORECASE,
)


def sanitize_text_for_external_llm(text: str) -> tuple[str, int]:
    """Redact applicant PII from free text prior to external LLM prompt construction."""
    count = 0

    def _repl_tag(tag: str):
        def _inner(_m: re.Match[str]) -> str:
            nonlocal count
            count += 1
            return tag

        return _inner

    out = SSN_PII_RE.sub(_repl_tag("[PII_SSN_MASKED]"), text)
    out = EMAIL_PII_RE.sub(_repl_tag("[PII_EMAIL_MASKED]"), out)
    out = PHONE_PII_RE.sub(_repl_tag("[PII_PHONE_MASKED]"), out)

    def _repl_owner(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        prefix = m.group(0).split(":", 1)[0]
        return f"{prefix}: [PII_APPLICANT_MASKED]"

    out = OWNER_CONTACT_LINE_RE.sub(_repl_owner, out)
    return out, count


def detect_pdf_page_pii_bboxes(pdf_path: str | Path, page_number: int) -> list[list[float]]:
    """Detect normalized `[x0, y0, x1, y1]` bounding boxes containing applicant PII on a PDF page."""
    doc = fitz.open(str(pdf_path))
    try:
        if page_number < 1 or page_number > len(doc):
            return []
        page = doc[page_number - 1]
        pw, ph = max(page.rect.width, 1.0), max(page.rect.height, 1.0)
        bboxes: list[list[float]] = []

        text_dict = page.get_text("dict")
        for block in text_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                spans = line.get("spans", [])
                line_text = "".join(s.get("text", "") for s in spans).strip()
                if not line_text:
                    continue
                if (
                    EMAIL_PII_RE.search(line_text)
                    or PHONE_PII_RE.search(line_text)
                    or SSN_PII_RE.search(line_text)
                    or OWNER_CONTACT_LINE_RE.search(line_text)
                ):
                    lb = line.get("bbox")
                    if lb and len(lb) == 4:
                        bboxes.append(
                            [
                                max(0.0, lb[0] / pw),
                                max(0.0, lb[1] / ph),
                                min(1.0, lb[2] / pw),
                                min(1.0, lb[3] / ph),
                            ]
                        )
        return bboxes
    finally:
        doc.close()


def apply_pii_mask_to_crop(
    img: Image.Image,
    crop_bbox: list[float],
    page_pii_bboxes: list[list[float]],
) -> tuple[Image.Image, int]:
    """Paint solid blackout rectangles over any PII bounding boxes overlapping `crop_bbox`."""
    if not page_pii_bboxes:
        return img, 0

    cx0, cy0, cx1, cy1 = crop_bbox
    cw = max(cx1 - cx0, 1e-6)
    ch = max(cy1 - cy0, 1e-6)
    w_px, h_px = img.size

    masked = img.copy()
    draw = ImageDraw.Draw(masked)
    masked_count = 0

    for px0, py0, px1, py1 in page_pii_bboxes:
        ix0 = max(cx0, px0)
        iy0 = max(cy0, py0)
        ix1 = min(cx1, px1)
        iy1 = min(cy1, py1)
        if ix1 <= ix0 or iy1 <= iy0:
            continue
        rx0 = int(((ix0 - cx0) / cw) * w_px)
        ry0 = int(((iy0 - cy0) / ch) * h_px)
        rx1 = int(((ix1 - cx0) / cw) * w_px)
        ry1 = int(((iy1 - cy0) / ch) * h_px)
        draw.rectangle([rx0, ry0, rx1, ry1], fill=(15, 23, 42))
        masked_count += 1

    return (masked if masked_count > 0 else img), masked_count
