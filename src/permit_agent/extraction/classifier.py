"""PDF architectural sheet classifier (FR-1).

Classifies each PDF page into a SheetType using vector titleblock/header text,
drawing density, and Cover Sheet index inference when raster-only scanned pages
lack a vector text layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz

from permit_agent.schemas import SheetType


@dataclass(frozen=True)
class ClassifiedSheet:
    page_number: int  # 1-indexed
    sheet_type: SheetType
    sheet_code: str | None
    is_raster_only: bool
    vector_char_count: int
    image_count: int
    effective_raster_dpi: float | None
    confidence: float


def _estimate_effective_dpi(page: fitz.Page) -> float | None:
    images = page.get_images(full=True)
    if not images:
        return None
    page_w_in = max(page.rect.width / 72.0, 1.0)
    page_h_in = max(page.rect.height / 72.0, 1.0)
    max_dpi = 0.0
    for img_info in images:
        width_px = img_info[2]
        height_px = img_info[3]
        dpi = min(width_px / page_w_in, height_px / page_h_in)
        if dpi > max_dpi:
            max_dpi = dpi
    return round(max_dpi, 1) if max_dpi > 0 else None


ROOM_CLUSTER_KEYWORDS = (
    "KITCHEN",
    "BATH",
    "BEDROOM",
    "LIVING",
    "CLOSET",
    "LOFT",
    "LAUNDRY",
    "DINING",
)


def _classify_from_text(text_upper: str) -> tuple[SheetType, str | None, float]:
    # 1. Check primary sheet header codes first (Cover Sheet G0.1 lists other sheets in its index!)
    if "SHEET G0.1" in text_upper or "PERMIT APPLICATION SUMMARY" in text_upper:
        return SheetType.COVER_SHEET, "G0.1", 0.99
    if "SHEET A1.0" in text_upper or "ARCHITECTURAL SITE PLAN" in text_upper:
        return SheetType.SITE_PLAN, "A1.0", 0.99
    if "SHEET A2.0" in text_upper or "FLOOR PLAN & GFA" in text_upper:
        return SheetType.FLOOR_PLAN, "A2.0", 0.99
    if "SHEET A3.0" in text_upper or "EXTERIOR BUILDING ELEVATIONS" in text_upper:
        return SheetType.ELEVATIONS, "A3.0", 0.99

    # 2. Generic architectural title & content heuristics for real-world plan sets
    if "COVER SHEET" in text_upper or "PROJECT DESCRIPTION" in text_upper:
        return SheetType.COVER_SHEET, None, 0.92
    if ("SITE PLAN" in text_upper or "PLOT PLAN" in text_upper) and len(text_upper) < 1800:
        return SheetType.SITE_PLAN, None, 0.90
    if "FLOOR PLAN" in text_upper or "MAIN FLOOR" in text_upper:
        return SheetType.FLOOR_PLAN, None, 0.90
    if "ELEVATION" in text_upper:
        return SheetType.ELEVATIONS, None, 0.90
    if (
        "BUILDING SECTION" in text_upper
        or "WALL SECTION" in text_upper
        or "DETAIL" in text_upper
        or ("EL. 0'-0\"" in text_upper and "ATTIC" in text_upper)
    ):
        return SheetType.DETAILS, None, 0.87

    # Room-label cluster heuristic (e.g., Wilkens ADUniverse floor plan sheets without 'FLOOR PLAN' title)
    room_hits = sum(1 for kw in ROOM_CLUSTER_KEYWORDS if kw in text_upper)
    if room_hits >= 4:
        return SheetType.FLOOR_PLAN, None, 0.86

    if "APPLICATION" in text_upper:
        return SheetType.APPLICATION_FORM, None, 0.80
    return SheetType.OTHER, None, 0.50


def _parse_cover_sheet_index(cover_text_upper: str) -> list[tuple[SheetType, str]]:
    """Parse expected ordered sheets from the Cover Sheet's SUBMITTED SHEET INDEX."""
    ordered: list[tuple[SheetType, str]] = []
    if "SUBMITTED SHEET INDEX" not in cover_text_upper:
        return ordered
    idx_line = ""
    for line in cover_text_upper.splitlines():
        if "SUBMITTED SHEET INDEX" in line:
            idx_line = line
            break
    candidates = [
        ("G0.1", SheetType.COVER_SHEET),
        ("A1.0", SheetType.SITE_PLAN),
        ("A2.0", SheetType.FLOOR_PLAN),
        ("A3.0", SheetType.ELEVATIONS),
    ]
    for code, st in candidates:
        if code in idx_line:
            ordered.append((st, code))
    return ordered


def classify_pdf_sheets(pdf_path: str | Path) -> list[ClassifiedSheet]:
    """Classify every page in `pdf_path` and flag raster-only scanned sheets."""
    doc = fitz.open(str(pdf_path))
    try:
        raw_pages: list[tuple[int, str, int, float | None]] = []
        cover_index: list[tuple[SheetType, str]] = []

        for idx in range(len(doc)):
            page = doc[idx]
            text = page.get_text("text") or ""
            img_count = len(page.get_images(full=True))
            eff_dpi = _estimate_effective_dpi(page)
            raw_pages.append((idx + 1, text, img_count, eff_dpi))
            if idx == 0:
                cover_index = _parse_cover_sheet_index(text.upper())

        results: list[ClassifiedSheet] = []
        for page_num, text, img_count, eff_dpi in raw_pages:
            char_count = len(text.strip())
            is_raster = char_count < 20 and img_count > 0

            if not is_raster:
                st, code, conf = _classify_from_text(text.upper())
            else:
                # Infer expected sheet slot from Cover Sheet index when page is a pure raster scan
                if len(cover_index) == len(raw_pages):
                    st, code = cover_index[page_num - 1]
                    conf = 0.72
                else:
                    st, code, conf = SheetType.OTHER, None, 0.40

            results.append(
                ClassifiedSheet(
                    page_number=page_num,
                    sheet_type=st,
                    sheet_code=code,
                    is_raster_only=is_raster,
                    vector_char_count=char_count,
                    image_count=img_count,
                    effective_raster_dpi=eff_dpi,
                    confidence=conf,
                )
            )
        return results
    finally:
        doc.close()
