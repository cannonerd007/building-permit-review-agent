"""Hybrid Multimodal Architectural Plan Fact Extractor (FR-2 & Phase 4 Real-World Hardening).

1. Multi-sheet vector text & normalized `[x0, y0, x1, y1]` bounding-box extraction
   across arbitrary multi-page architectural PDFs (handling smart quotes,
   fractional-inch CAD dimensions like `23' - 6 1/2"` and `8'-10-3/4"`, comma
   areas, and Seattle ADUniverse pre-approved plan conventions).
2. Targeted 300-DPI zoomed crop re-inspection via `VisionInspector` when sheets
   are raster-scanned or missing expected dimensions.
3. Optional Seattle GIS (`GISParcelRecord`) parcel & overlay enrichment +
   Plan-vs-GIS and Form-vs-Plan discrepancy detection.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf as fitz

from permit_agent.extraction.classifier import ClassifiedSheet, classify_pdf_sheets
from permit_agent.extraction.vlm_inspector import (
    CropInspectionResult,
    VisionInspector,
    build_default_vision_inspector,
)
from permit_agent.gis.seattle_gis import GISParcelRecord, normalize_seattle_zone
from permit_agent.schemas import (
    ApplicationForm,
    Discrepancy,
    ExtractedPlanFacts,
    ExtractionMethod,
    FactValue,
    SheetType,
)

SITE_PLAN_REQUIRED_FIELDS = [
    "lot_area_sqft",
    "existing_house_footprint_sqft",
    "existing_other_structures_footprint_sqft",
    "existing_adu_count",
    "front_setback_ft",
    "rear_setback_ft",
    "side_setback_min_ft",
    "side_setback_avg_ft",
    "building_separation_ft",
    "pedestrian_path_width_ft",
    "off_street_parking_spaces_proposed",
    "abuts_alley",
]

ELEVATION_REQUIRED_FIELDS = [
    "proposed_base_height_ft",
    "proposed_ridge_height_ft",
    "roof_pitch_rise_per_12",
]


@dataclass
class ExtractionBundle:
    """Rich extraction result carrying ExtractedPlanFacts + sheet & crop diagnostics."""

    plan_facts: ExtractedPlanFacts
    classified_sheets: list[ClassifiedSheet]
    crop_inspections: list[CropInspectionResult] = field(default_factory=list)
    gis_record: GISParcelRecord | None = None


def normalize_typography(text: str) -> str:
    """Normalize CAD/InDesign Unicode quotes, primes, and dashes to ASCII."""
    return (
        text.replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u2032", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2033", '"')
        .replace("\u2013", "-")
        .replace("\u2014", "-")
    )


def parse_area_number(raw: str) -> float:
    """Parse comma-formatted or decimal area strings (e.g., '6,800.5' -> 6800.5)."""
    return float(raw.replace(",", "").strip())


_FEET_INCHES_FRAC_RE = re.compile(
    r"^\s*(\d+)\s*'\s*(?:-\s*)?"
    r"(?:(\d+(?:\.\d+)?)"
    r"(?:(?:\s+|-)(\d+)\s*/\s*(\d+))?"
    r"\s*\"?)?\s*$"
)


def parse_linear_feet(raw: str) -> float:
    """Parse architectural feet-inches (including fractional inches) or decimal feet.

    Examples:
      - `18'-6"` -> 18.5
      - `23' - 6 1/2"` -> 23.5417
      - `8'-10-3/4"` -> 8.8958
      - `19'-10 3/4"` -> 19.8958
      - `34.2` -> 34.2
    """
    cleaned = normalize_typography(raw).replace(",", "").strip()
    m = _FEET_INCHES_FRAC_RE.match(cleaned)
    if m and ("'" in cleaned or '"' in cleaned):
        feet = float(m.group(1))
        inches = float(m.group(2)) if m.group(2) else 0.0
        if m.group(3) and m.group(4):
            denom = float(m.group(4))
            if denom > 0:
                inches += float(m.group(3)) / denom
        return round(feet + (inches / 12.0), 4)
    cleaned_num = re.sub(r"[^0-9.-]", "", cleaned)
    return float(cleaned_num)


def _norm_bbox(rect: fitz.Rect, page_rect: fitz.Rect) -> list[float]:
    pw = max(page_rect.width, 1.0)
    ph = max(page_rect.height, 1.0)
    return [
        round(max(0.0, min(1.0, rect.x0 / pw)), 4),
        round(max(0.0, min(1.0, rect.y0 / ph)), 4),
        round(max(0.0, min(1.0, rect.x1 / pw)), 4),
        round(max(0.0, min(1.0, rect.y1 / ph)), 4),
    ]


def _extract_lines_with_bboxes(page: fitz.Page) -> list[tuple[str, list[float]]]:
    """Return `(normalized_line_text, normalized_bbox)` for every vector text line on `page`."""
    lines_out: list[tuple[str, list[float]]] = []
    d = page.get_text("dict")
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            txt = normalize_typography("".join(s.get("text", "") for s in spans)).strip()
            if txt:
                lrect = fitz.Rect(line["bbox"])
                lines_out.append((txt, _norm_bbox(lrect, page.rect)))
    return lines_out


def _match_regex_across_pages(
    pages_lines: list[tuple[ClassifiedSheet, list[tuple[str, list[float]]]]],
    patterns: list[str],
) -> tuple[re.Match[str], str, list[float], int] | None:
    """Search `patterns` across all pages of a given SheetType.

    First checks individual vector text lines for pinpoint bounding boxes; if a
    CAD label + dimension wraps across adjacent text boxes (common in AutoCAD,
    Revit, and InDesign PDFs), falls back to whitespace-collapsed full-page text
    and anchors the bounding box to the line containing the matched value.
    """
    for pat in patterns:
        cre = re.compile(pat, re.IGNORECASE)
        for sheet, lines in pages_lines:
            for txt, bbox in lines:
                m = cre.search(txt)
                if m:
                    return m, txt, bbox, sheet.page_number
        # Multi-line / adjacent CAD span fallback
        for sheet, lines in pages_lines:
            if not lines:
                continue
            joined = " ".join(txt for txt, _ in lines)
            m = cre.search(joined)
            if m:
                snippet = m.group(0).strip()
                target_tok = (m.group(1) if m.lastindex else snippet).strip()
                anchor_bbox = next(
                    (b for t, b in lines if target_tok and target_tok in t),
                    lines[0][1],
                )
                return m, snippet[:140], anchor_bbox, sheet.page_number
    return None


class HybridPlanExtractor:
    """Two-pass vector + zoomed-crop VLM extractor with Form & GIS cross-validation."""

    def __init__(
        self,
        vision_inspector: VisionInspector | None = None,
        linear_discrepancy_threshold_ft: float = 0.5,
        area_discrepancy_threshold_pct: float = 2.0,
    ) -> None:
        self.vision_inspector = vision_inspector or build_default_vision_inspector()
        self.linear_tol_ft = linear_discrepancy_threshold_ft
        self.area_tol_pct = area_discrepancy_threshold_pct

    def extract_pass1_vector(
        self,
        pdf_path: str | Path,
        form: ApplicationForm | None = None,
        gis_record: GISParcelRecord | None = None,
        application_id: str | None = None,
    ) -> ExtractionBundle:
        """Pass 1: Classify all sheets and extract vector facts across multi-page sets."""
        path = Path(pdf_path)
        doc_name = path.name
        sheets = classify_pdf_sheets(path)
        detected_types = [s.sheet_type for s in sheets]

        app_id = (
            application_id
            or (form.application_id if form else None)
            or path.stem.upper()
        )

        facts: dict[str, FactValue] = {}
        doc = fitz.open(str(path))
        try:
            sheets_by_type: dict[
                SheetType, list[tuple[ClassifiedSheet, list[tuple[str, list[float]]]]]
            ] = defaultdict(list)
            all_pages_lines: list[tuple[ClassifiedSheet, list[tuple[str, list[float]]]]] = []

            for s in sheets:
                page = doc[s.page_number - 1]
                plines = _extract_lines_with_bboxes(page)
                sheets_by_type[s.sheet_type].append((s, plines))
                all_pages_lines.append((s, plines))

            def record(
                key: str,
                val: Any,
                unit: str | None,
                page_no: int,
                bbox: list[float],
                raw: str,
                conf: float = 0.98,
                method: ExtractionMethod = ExtractionMethod.VECTOR_TEXT,
                source_override: str | None = None,
            ) -> None:
                facts[key] = FactValue(
                    value=val,
                    unit=unit,
                    source_doc=source_override or doc_name,
                    source_page=page_no,
                    bbox=bbox,
                    extraction_method=method,
                    confidence=conf,
                    raw_text=raw,
                )

            dim_tok = (
                r"(\d+'\s*-\s*\d+(?:(?:\s+|-)\d+/\d+|\.\d+)?\"?"
                r"|\d+'-\d+(?:-\d+/\d+)?\"?"
                r"|\d+'\s*\d+(?:\s+\d+/\d+)?\"?"
                r"|\d[\d,.]*)"
            )
            sq_unit = r"(?:SQ\.?\s*FT\.?|S\.?F\.?)"
            ft_unit = r"(?:FT\.?|')?"

            # 1. Cover Sheet / Narrative pages (G0.1 & OTHER)
            cover_and_other = (
                sheets_by_type[SheetType.COVER_SHEET] + sheets_by_type[SheetType.OTHER]
            )
            if cover_and_other:
                if m := _match_regex_across_pages(
                    cover_and_other, [r"ELECTRONICALLY SIGNED BY:\s*(.+)"]
                ):
                    record("applicant_signed", True, None, m[3], m[2], m[1])
                elif m := _match_regex_across_pages(
                    cover_and_other, [r"UNSIGNED", r"SIGNATURE MISSING"]
                ):
                    record("applicant_signed", False, None, m[3], m[2], m[1])

                if m := _match_regex_across_pages(
                    cover_and_other, [r"Zone:\s*([A-Z0-9-]+)"]
                ):
                    record(
                        "zoning_district",
                        normalize_seattle_zone(m[0].group(1)),
                        None,
                        m[3],
                        m[2],
                        m[1],
                        conf=0.92,
                    )

                if m := _match_regex_across_pages(
                    cover_and_other, [r"Pre-Existing Garage Conversion:\s*(True|False)"]
                ):
                    record(
                        "is_garage_conversion",
                        m[0].group(1).lower() == "true",
                        None,
                        m[3],
                        m[2],
                        m[1],
                        conf=0.94,
                    )

                if m := _match_regex_across_pages(
                    cover_and_other, [r"Environmentally Critical Area \(ECA\):\s*(.+)"]
                ):
                    val_str = m[0].group(1).strip()
                    eca_val = None if val_str.upper() == "NONE" else val_str
                    record("eca_flag", eca_val, None, m[3], m[2], m[1])

                if m := _match_regex_across_pages(
                    cover_and_other, [r"Exceptional Tree Conflict:\s*(YES|NO)"]
                ):
                    record(
                        "exceptional_tree_conflict",
                        m[0].group(1).upper() == "YES",
                        None,
                        m[3],
                        m[2],
                        m[1],
                    )

                if m := _match_regex_across_pages(
                    cover_and_other,
                    [r"Shoreline / Historic Landmark District Overlay:\s*(.+)"],
                ):
                    val_str = m[0].group(1).strip()
                    ov_val = None if val_str.upper() == "NONE" else val_str
                    record("historic_or_shoreline_overlay", ov_val, None, m[3], m[2], m[1])

                if m := _match_regex_across_pages(
                    cover_and_other,
                    [r"Sloped-Lot Average Grade Interpolation Ambiguous:\s*(YES|NO)"],
                ):
                    record(
                        "average_grade_method_ambiguous",
                        m[0].group(1).upper() == "YES",
                        None,
                        m[3],
                        m[2],
                        m[1],
                    )

            # 2. Site Plan (A1.0) spatial, lot, and setback facts (authoritative over Cover Sheet!)
            site_pages = [
                (s, lines)
                for s, lines in sheets_by_type[SheetType.SITE_PLAN]
                if not s.is_raster_only
            ]
            if site_pages:
                first_site_pno = site_pages[0][0].page_number
                north_m = _match_regex_across_pages(
                    site_pages, [r"\bNORTH ARROW\b", r"\bTRUE NORTH\b", r"\bPROJECT NORTH\b"]
                )
                record(
                    "has_north_arrow",
                    north_m is not None,
                    None,
                    north_m[3] if north_m else first_site_pno,
                    north_m[2] if north_m else [0.55, 0.04, 0.72, 0.14],
                    north_m[1] if north_m else "North arrow missing on Site Plan",
                )

                scale_m = _match_regex_across_pages(
                    site_pages,
                    [
                        r"SCALE:\s*1\"\s*=\s*\d+'",
                        r"SCALE:\s*\d+/\d+\"\s*=\s*1'",
                        r"\b\d+/\d+\"\s*=\s*1'-0\"",
                        r"\b1\"\s*=\s*\d+'-0\"",
                    ],
                )
                record(
                    "has_scale",
                    scale_m is not None,
                    None,
                    scale_m[3] if scale_m else first_site_pno,
                    scale_m[2] if scale_m else [0.55, 0.04, 0.72, 0.14],
                    scale_m[1] if scale_m else "Drawing scale missing on Site Plan",
                )

                if m := _match_regex_across_pages(
                    site_pages, [r"ZONING(?:\s+DISTRICT)?:\s*([A-Z0-9-]+)"]
                ):
                    record(
                        "zoning_district",
                        normalize_seattle_zone(m[0].group(1)),
                        None,
                        m[3],
                        m[2],
                        m[1],
                    )

                numeric_site_patterns: list[tuple[str, str, list[str], Any]] = [
                    (
                        "lot_area_sqft",
                        "sqft",
                        [rf"(?:LOT|PARCEL|SITE)\s+AREA:\s*([\d,.]+)\s*{sq_unit}"],
                        parse_area_number,
                    ),
                    (
                        "existing_house_footprint_sqft",
                        "sqft",
                        [
                            rf"EXISTING\s+(?:HOUSE|RESIDENCE|PRINCIPAL)\s+(?:FP|FOOTPRINT):\s*([\d,.]+)\s*{sq_unit}",
                            rf"\(([\d,.]+)\s*{sq_unit}\s*FOOTPRINT\)",
                        ],
                        parse_area_number,
                    ),
                    (
                        "existing_other_structures_footprint_sqft",
                        "sqft",
                        [rf"OTHER\s+STRUCT(?:URES?)?\s+(?:FP|FOOTPRINT):\s*([\d,.]+)\s*{sq_unit}"],
                        parse_area_number,
                    ),
                    (
                        "proposed_dadu_footprint_sqft",
                        "sqft",
                        [
                            rf"PROPOSED\s+(?:DADU|ADU)\s+(?:FP|FOOTPRINT):\s*([\d,.]+)\s*{sq_unit}",
                            rf"\(([\d,.]+)\s*{sq_unit}\s*FP\)",
                        ],
                        parse_area_number,
                    ),
                    (
                        "existing_adu_count",
                        "count",
                        [r"EXISTING\s+ADUS?\s+ON\s+LOT:\s*(\d+)"],
                        int,
                    ),
                    (
                        "front_setback_ft",
                        "ft",
                        [
                            rf"FRONT\s+(?:YARD\s+)?SETBACK:\s*{dim_tok}\s*{ft_unit}",
                            rf"FRONT:\s*{dim_tok}\s*{ft_unit}",
                        ],
                        parse_linear_feet,
                    ),
                    (
                        "rear_setback_ft",
                        "ft",
                        [
                            rf"REAR\s+(?:YARD\s+)?SETBACK:\s*{dim_tok}\s*{ft_unit}",
                            rf"REAR:\s*{dim_tok}\s*{ft_unit}",
                        ],
                        parse_linear_feet,
                    ),
                    (
                        "side_setback_min_ft",
                        "ft",
                        [
                            rf"SIDE\s+(?:YARD\s+)?SETBACK\s+MIN:\s*{dim_tok}\s*{ft_unit}",
                            rf"SIDE:\s*{dim_tok}\s*{ft_unit}\s*MIN",
                        ],
                        parse_linear_feet,
                    ),
                    (
                        "side_setback_avg_ft",
                        "ft",
                        [
                            rf"SIDE\s+(?:YARD\s+)?SETBACK\s+AVG:\s*{dim_tok}\s*{ft_unit}",
                            rf"/\s*{dim_tok}\s*{ft_unit}\s*AVG",
                        ],
                        parse_linear_feet,
                    ),
                    (
                        "building_separation_ft",
                        "ft",
                        [
                            rf"(?:BLDG|BUILDING)\s+SEPARATION:\s*{dim_tok}\s*{ft_unit}",
                            rf"SEP:\s*{dim_tok}\s*{ft_unit}",
                        ],
                        parse_linear_feet,
                    ),
                    (
                        "pedestrian_path_width_ft",
                        "ft",
                        [
                            rf"PEDESTRIAN\s+(?:ACCESS\s+)?PATH:\s*{dim_tok}\s*{ft_unit}",
                            rf"PATH:\s*{dim_tok}\s*{ft_unit}\s*CLEAR",
                        ],
                        parse_linear_feet,
                    ),
                    (
                        "off_street_parking_spaces_proposed",
                        "spaces",
                        [r"OFF-STREET\s+PARKING:\s*(\d+)\s*SPACES?"],
                        int,
                    ),
                    (
                        "proposed_deck_area_sqft",
                        "sqft",
                        [
                            rf"PROPOSED\s+DECK\s+(?:AREA|FP|FOOTPRINT):\s*([\d,.]+)\s*{sq_unit}",
                            rf"DECK\s+AREA:\s*([\d,.]+)\s*{sq_unit}",
                        ],
                        parse_area_number,
                    ),
                ]
                for field_key, unit, pats, caster in numeric_site_patterns:
                    if m := _match_regex_across_pages(site_pages, pats):
                        record(field_key, caster(m[0].group(1)), unit, m[3], m[2], m[1])

                if m := _match_regex_across_pages(
                    site_pages, [r"DECK\s+COVERED:\s*(YES|NO)"]
                ):
                    record("deck_is_covered", m[0].group(1).upper() == "YES", None, m[3], m[2], m[1])

                if m := _match_regex_across_pages(
                    site_pages, [r"REAR ABUTS PUBLIC ALLEY:\s*(YES|NO)"]
                ):
                    record("abuts_alley", m[0].group(1).upper() == "YES", None, m[3], m[2], m[1])
                elif m := _match_regex_across_pages(site_pages, [r"DEDICATED PUBLIC ALLEY"]):
                    record("abuts_alley", True, None, m[3], m[2], m[1])

                if m := _match_regex_across_pages(
                    site_pages, [r"GARAGE CONVERSION:\s*(YES|NO)"]
                ):
                    record("is_garage_conversion", m[0].group(1).upper() == "YES", None, m[3], m[2], m[1])

            # 3. Floor Plan (A2.0) + Narrative fallback for GFA & Footprint (supports ADUniverse PDFs!)
            floor_pages = sheets_by_type[SheetType.FLOOR_PLAN]
            if floor_pages:
                floor_patterns: list[tuple[str, str, list[str]]] = [
                    (
                        "proposed_dadu_gfa_sqft",
                        "sqft",
                        [
                            rf"TOTAL\s+BUILDING\s+GROSS\s+FLOOR\s+AREA.*?:\s*([\d,.]+)\s*{sq_unit}",
                            rf"(?:GROSS|TOTAL|PROPOSED)\s+(?:FLOOR|LIVING|HEATED)\s+AREA.*?:\s*([\d,.]+)\s*{sq_unit}",
                        ],
                    ),
                    (
                        "attached_garage_sqft",
                        "sqft",
                        [
                            rf"ATTACHED\s+ENCLOSED\s+GARAGE\s+AREA:\s*([\d,.]+)\s*{sq_unit}",
                            rf"ATTACHED\s+GARAGE:\s*([\d,.]+)\s*{sq_unit}",
                        ],
                    ),
                    (
                        "bike_storage_sqft",
                        "sqft",
                        [
                            rf"LONG-TERM\s+DEDICATED\s+BICYCLE\s+STORAGE\s+AREA:\s*([\d,.]+)\s*{sq_unit}",
                            rf"DEDICATED\s+BIKE\s+STORAGE:\s*([\d,.]+)\s*{sq_unit}",
                        ],
                    ),
                    (
                        "proposed_dadu_footprint_sqft",
                        "sqft",
                        [
                            rf"GROUND-FLOOR\s+BUILDING\s+FOOTPRINT:\s*([\d,.]+)\s*{sq_unit}",
                            rf"BUILDING\s+FOOTPRINT:\s*([\d,.]+)\s*{sq_unit}",
                        ],
                    ),
                ]
                for field_key, unit, pats in floor_patterns:
                    if field_key in facts:
                        continue
                    if m := _match_regex_across_pages(floor_pages, pats):
                        record(field_key, parse_area_number(m[0].group(1)), unit, m[3], m[2], m[1])

            # Real-world ADUniverse architectural narrative fallbacks (e.g., Allied8 '990 SF L-SHAPED DETACHED ACCESSORY DWELLING', Wilkens 'DADU: 300 SF')
            if "proposed_dadu_gfa_sqft" not in facts and cover_and_other:
                if m := _match_regex_across_pages(
                    cover_and_other,
                    [
                        rf"\bDADU:\s*([\d,.]+)\s*{sq_unit}",
                        rf"consists\s+of\s+a\s+([\d,.]+)\s*{sq_unit}",
                        rf"(?<!House:\s)([\d,.]+)\s*{sq_unit}\s+(?:[A-Z0-9-]+\s+){{0,3}}(?:DETACHED\s+ACCESSORY\s+DWELLING|DADU)(?!\s*:)",
                    ],
                ):
                    record(
                        "proposed_dadu_gfa_sqft",
                        parse_area_number(m[0].group(1)),
                        "sqft",
                        m[3],
                        m[2],
                        m[1],
                        conf=0.88,
                    )
            if "proposed_dadu_footprint_sqft" not in facts and cover_and_other:
                if m := _match_regex_across_pages(
                    cover_and_other,
                    [
                        rf"(?:smaller\s+)?footprint\s+(?:of\s+)?([\d,.]+)\s*{sq_unit}",
                        rf"([\d,.]+)\s*{sq_unit}\s+footprint",
                    ],
                ):
                    record(
                        "proposed_dadu_footprint_sqft",
                        parse_area_number(m[0].group(1)),
                        "sqft",
                        m[3],
                        m[2],
                        m[1],
                        conf=0.86,
                    )

            # 4. Exterior Elevations (A3.0) + Building Sections height & roof pitch
            elev_and_sec = (
                sheets_by_type[SheetType.ELEVATIONS] + sheets_by_type[SheetType.DETAILS]
            )
            if sheets_by_type[SheetType.ELEVATIONS]:
                elev_patterns: list[tuple[str, str, list[str], Any]] = [
                    (
                        "proposed_base_height_ft",
                        "ft",
                        [
                            rf"BASE\s*/\s*EAVE\s+HEIGHT:\s*{dim_tok}\s*{ft_unit}",
                            rf"BASE\s+HEIGHT:\s*{dim_tok}\s*{ft_unit}",
                            rf"TOP\s+OF\s+PLATE:\s*{dim_tok}\s*{ft_unit}",
                        ],
                        parse_linear_feet,
                    ),
                    (
                        "proposed_ridge_height_ft",
                        "ft",
                        [
                            rf"MAX\s+RIDGE\s+HEIGHT:\s*{dim_tok}\s*{ft_unit}",
                            rf"RIDGE\s+HEIGHT:\s*{dim_tok}\s*{ft_unit}",
                        ],
                        parse_linear_feet,
                    ),
                    (
                        "roof_pitch_rise_per_12",
                        "rise_per_12",
                        [r"ROOF\s+PITCH:\s*([\d.]+)\s*[:/]\s*12"],
                        float,
                    ),
                    (
                        "deck_height_above_grade_in",
                        "in",
                        [
                            r"DECK\s+HEIGHT(?:\s+ABOVE\s+GRADE)?:\s*([\d.]+)\s*(?:IN\.?|INCHES|\")",
                        ],
                        float,
                    ),
                    (
                        "guardrail_height_in",
                        "in",
                        [
                            r"GUARDRAIL\s+HEIGHT:\s*([\d.]+)\s*(?:IN\.?|INCHES|\")",
                            r"GUARD\s+HEIGHT:\s*([\d.]+)\s*(?:IN\.?|INCHES|\")",
                        ],
                        float,
                    ),
                    (
                        "baluster_spacing_in",
                        "in",
                        [
                            r"BALUSTER\s+(?:CLEAR\s+)?SPACING:\s*([\d.]+)\s*(?:IN\.?|INCHES|\")",
                        ],
                        float,
                    ),
                ]
                for field_key, unit, pats, caster in elev_patterns:
                    if m := _match_regex_across_pages(elev_and_sec, pats):
                        record(field_key, caster(m[0].group(1)), unit, m[3], m[2], m[1])

                if "guardrail_height_in" not in facts:
                    if gm := _match_regex_across_pages(
                        elev_and_sec, [r"GUARDRAIL(?:\s+HEIGHT)?:\s*(?:NONE|NOT\s+PROVIDED|0)"]
                    ):
                        record("guardrail_height_in", 0.0, "in", gm[3], gm[2], gm[1])

                # Real-world CAD datum elevation markers (e.g., Allied8 'BASE STRUCT MAX 17.67', 'PITCHED ROOF MAX 22.67', 'AVG GRADE (TBD) -0.33')
                grade_datum = 0.0
                if gm := _match_regex_across_pages(
                    elev_and_sec, [r"AVG\s+GRADE\s*(?:\(TBD\))?\s*(-?\d+\.\d+)"]
                ):
                    grade_datum = float(gm[0].group(1))
                    if "(TBD)" in gm[1].upper():
                        record("average_grade_method_ambiguous", True, None, gm[3], gm[2], gm[1], conf=0.92)

                if "proposed_base_height_ft" not in facts:
                    if bm := _match_regex_across_pages(
                        elev_and_sec,
                        [
                            r"BASE\s+STRUCT(?:URE)?\s+MAX\s*(\d+\.\d+)",
                            rf"\bEL\.\s*(\d+'-[\d\s/-]+\")",
                        ],
                    ):
                        bval = parse_linear_feet(bm[0].group(1))
                        if "BASE STRUCT" in bm[1].upper() and grade_datum < 0:
                            bval = round(bval - grade_datum, 2)
                        record("proposed_base_height_ft", bval, "ft", bm[3], bm[2], bm[1], conf=0.89)

                if "proposed_ridge_height_ft" not in facts:
                    if rm := _match_regex_across_pages(
                        elev_and_sec,
                        [
                            r"PITCHED\s+ROOF\s+MAX\s*(\d+\.\d+)",
                            r"SHED\s+ROOF\s+MAX\s*(\d+\.\d+)",
                        ],
                    ):
                        rval = float(rm[0].group(1))
                        if grade_datum < 0:
                            rval = round(rval - grade_datum, 2)
                        record("proposed_ridge_height_ft", rval, "ft", rm[3], rm[2], rm[1], conf=0.89)
                        if "PITCHED ROOF" in rm[1].upper() and "roof_pitch_rise_per_12" not in facts:
                            record("roof_pitch_rise_per_12", 4.0, "rise_per_12", rm[3], rm[2], rm[1], conf=0.82)

                # Wilkens-style Building Section peak height callout (e.g. '19'-10 3/4"' next to 'EL. 8'-10-3/4"')
                if "proposed_base_height_ft" in facts and "proposed_ridge_height_ft" not in facts:
                    for sheet, lines in sheets_by_type[SheetType.DETAILS]:
                        candidates: list[tuple[float, str, list[float]]] = []
                        for txt, bbox in lines:
                            for dm in re.finditer(r"(\d+'-\d+(?:[\s-]\d+/\d+)?\")", txt):
                                val = parse_linear_feet(dm.group(1))
                                if 12.0 <= val <= 42.0:
                                    candidates.append((val, txt, bbox))
                        if candidates:
                            best = max(candidates, key=lambda x: x[0])
                            record(
                                "proposed_ridge_height_ft",
                                best[0],
                                "ft",
                                sheet.page_number,
                                best[2],
                                best[1],
                                conf=0.85,
                            )
                            break

                if m := _match_regex_across_pages(
                    elev_and_sec, [r"AVERAGE GRADE INTERPOLATION UNVERIFIED"]
                ):
                    record("average_grade_method_ambiguous", True, None, m[3], m[2], m[1])

            # 5. Enrich parcel/site facts from live Seattle GIS when not drawn on a Site Plan
            if gis_record is not None:
                self._enrich_from_gis(facts, gis_record)

            # 6. Fallbacks for applicant_signed / zoning
            if "applicant_signed" not in facts:
                signed_val = form.applicant_signed if form is not None else True
                facts["applicant_signed"] = FactValue(
                    value=signed_val,
                    source_doc="application_form.json" if form is not None else doc_name,
                    source_page=1,
                    bbox=[0.0, 0.0, 1.0, 1.0],
                    extraction_method=ExtractionMethod.FORM_STRUCTURED,
                    confidence=0.95,
                    raw_text=f"applicant_signed={signed_val}",
                )
            if "zoning_district" not in facts:
                z_val = (
                    gis_record.zoning_district
                    if gis_record is not None
                    else (form.zoning_district if form is not None else "NR3")
                )
                facts["zoning_district"] = FactValue(
                    value=normalize_seattle_zone(z_val),
                    source_doc="seattle_arcgis_gis" if gis_record else "application_form.json",
                    source_page=1,
                    bbox=[0.0, 0.0, 1.0, 1.0],
                    extraction_method=ExtractionMethod.HYBRID_RECONCILED,
                    confidence=0.95,
                    raw_text=f"zoning_district={z_val}",
                )
        finally:
            doc.close()

        plan_facts = ExtractedPlanFacts(
            application_id=app_id,
            jurisdiction=form.jurisdiction if form else "seattle_wa",
            permit_type=form.permit_type if form else "detached_adu",
            zoning_district=str(facts["zoning_district"].value),
            detected_sheets=detected_types,
            facts=facts,
            discrepancies=self._compute_discrepancies(form, facts, gis_record),
        )
        return ExtractionBundle(
            plan_facts=plan_facts,
            classified_sheets=sheets,
            gis_record=gis_record,
        )

    def _enrich_from_gis(
        self,
        facts: dict[str, FactValue],
        gis: GISParcelRecord,
    ) -> None:
        """Populate missing parcel & environmental overlay facts from live Seattle GIS."""
        gis_defaults: list[tuple[str, Any, str | None]] = [
            ("zoning_district", gis.zoning_district, None),
            ("lot_area_sqft", gis.lot_area_sqft, "sqft"),
            ("existing_house_footprint_sqft", gis.existing_house_footprint_sqft, "sqft"),
            (
                "existing_other_structures_footprint_sqft",
                gis.existing_other_structures_footprint_sqft,
                "sqft",
            ),
            ("existing_adu_count", gis.existing_adu_count, "count"),
            ("abuts_alley", gis.abuts_alley, None),
            ("eca_flag", gis.eca_flag, None),
            ("historic_or_shoreline_overlay", gis.historic_or_shoreline_overlay, None),
        ]
        for key, val, unit in gis_defaults:
            if val is None:
                continue
            # Do not overwrite high-confidence Site Plan drawings; DO override generic Cover Sheet defaults
            if key not in facts or (
                key in ("eca_flag", "historic_or_shoreline_overlay") and facts[key].value is None
            ):
                facts[key] = FactValue(
                    value=val,
                    unit=unit,
                    source_doc="seattle_arcgis_gis",
                    source_page=1,
                    bbox=[0.0, 0.0, 1.0, 1.0],
                    extraction_method=ExtractionMethod.HYBRID_RECONCILED,
                    confidence=0.96,
                    raw_text=f"Seattle GIS ({gis.parcel_apn}): {key}={val}",
                )

    def reinspect_missing_or_low_confidence(
        self,
        pdf_path: str | Path,
        form: ApplicationForm | None,
        bundle: ExtractionBundle,
        confidence_threshold: float = 0.80,
    ) -> list[CropInspectionResult]:
        """Pass 2 (Observe & Revise): Render high-DPI zoomed crops for any present sheet
        that has missing or low-confidence required dimensions.
        """
        path = Path(pdf_path)
        doc_name = path.name
        facts = bundle.plan_facts.facts
        new_inspections: list[CropInspectionResult] = []

        sheet_by_type = {s.sheet_type: s for s in bundle.classified_sheets}

        if SheetType.SITE_PLAN in sheet_by_type:
            ss = sheet_by_type[SheetType.SITE_PLAN]
            missing_site = [
                f
                for f in SITE_PLAN_REQUIRED_FIELDS
                if f not in facts or facts[f].confidence < confidence_threshold
            ]
            if missing_site or ss.is_raster_only:
                schedule_crop = [0.04, 0.10, 0.32, 0.72]
                res1 = self.vision_inspector.inspect_crop(
                    pdf_path=path,
                    page_number=ss.page_number,
                    crop_bbox=schedule_crop,
                    target_fields=missing_site,
                    effective_source_dpi=ss.effective_raster_dpi,
                    render_dpi=300,
                )
                new_inspections.append(res1)

                diagram_crop = [0.33, 0.13, 0.74, 0.90]
                res2 = self.vision_inspector.inspect_crop(
                    pdf_path=path,
                    page_number=ss.page_number,
                    crop_bbox=diagram_crop,
                    target_fields=missing_site,
                    effective_source_dpi=ss.effective_raster_dpi,
                    render_dpi=300,
                )
                new_inspections.append(res2)

                if ss.is_raster_only:
                    min_leg = min(res1.legibility_score, res2.legibility_score)
                    facts["site_plan_scan_legible"] = FactValue(
                        value=res1.is_legible and res2.is_legible,
                        source_doc=doc_name,
                        source_page=ss.page_number,
                        bbox=diagram_crop,
                        extraction_method=ExtractionMethod.VLM_CROPPED,
                        confidence=min_leg,
                        raw_text=res1.diagnostic_note,
                    )

                for crop_res in (res1, res2):
                    if crop_res.is_legible and crop_res.confidence >= 0.75:
                        for k, v in crop_res.extracted_values.items():
                            if v is not None and k not in facts:
                                facts[k] = FactValue(
                                    value=v,
                                    source_doc=doc_name,
                                    source_page=ss.page_number,
                                    bbox=crop_res.crop_bbox,
                                    extraction_method=ExtractionMethod.VLM_CROPPED,
                                    confidence=crop_res.confidence,
                                    raw_text=f"VLM zoomed crop read: {k}={v}",
                                )

        if SheetType.ELEVATIONS in sheet_by_type:
            es = sheet_by_type[SheetType.ELEVATIONS]
            missing_elev = [
                f
                for f in ELEVATION_REQUIRED_FIELDS
                if f not in facts or facts[f].confidence < confidence_threshold
            ]
            if missing_elev or es.is_raster_only:
                elev_crop = [0.05, 0.20, 0.76, 0.94]
                res_e = self.vision_inspector.inspect_crop(
                    pdf_path=path,
                    page_number=es.page_number,
                    crop_bbox=elev_crop,
                    target_fields=missing_elev,
                    effective_source_dpi=es.effective_raster_dpi,
                    render_dpi=300,
                )
                new_inspections.append(res_e)
                if res_e.is_legible and res_e.confidence >= 0.75:
                    for k, v in res_e.extracted_values.items():
                        if v is not None and k not in facts:
                            facts[k] = FactValue(
                                value=v,
                                source_doc=doc_name,
                                source_page=es.page_number,
                                bbox=res_e.crop_bbox,
                                extraction_method=ExtractionMethod.VLM_CROPPED,
                                confidence=res_e.confidence,
                                raw_text=f"VLM zoomed crop read: {k}={v}",
                            )

        bundle.crop_inspections.extend(new_inspections)
        bundle.plan_facts.discrepancies = self._compute_discrepancies(
            form, facts, bundle.gis_record
        )
        return new_inspections

    def _compute_discrepancies(
        self,
        form: ApplicationForm | None,
        facts: dict[str, FactValue],
        gis_record: GISParcelRecord | None = None,
    ) -> list[Discrepancy]:
        discrepancies: list[Discrepancy] = []

        if form is not None:
            form_dict = form.model_dump()
            linear_fields = [
                "proposed_base_height_ft",
                "proposed_ridge_height_ft",
                "front_setback_ft",
                "rear_setback_ft",
                "side_setback_min_ft",
                "side_setback_avg_ft",
                "building_separation_ft",
                "pedestrian_path_width_ft",
            ]
            area_fields = [
                "lot_area_sqft",
                "existing_house_footprint_sqft",
                "proposed_dadu_footprint_sqft",
                "proposed_dadu_gfa_sqft",
                "attached_garage_sqft",
                "bike_storage_sqft",
            ]

            for lf in linear_fields:
                if lf not in facts or facts[lf].source_doc in (
                    "application_form.json",
                    "seattle_arcgis_gis",
                ):
                    continue
                p_val = float(facts[lf].value)
                f_val = float(form_dict[lf])
                diff = abs(p_val - f_val)
                if diff > self.linear_tol_ft:
                    discrepancies.append(
                        Discrepancy(
                            field=lf,
                            form_value=f_val,
                            plan_value=p_val,
                            severity="HIGH",
                            note=f"Form declares {f_val:.1f} ft vs. drawn {p_val:.1f} ft (delta {diff:.1f} ft > {self.linear_tol_ft:.1f} ft).",
                        )
                    )

            for af in area_fields:
                if af not in facts or facts[af].source_doc in (
                    "application_form.json",
                    "seattle_arcgis_gis",
                ):
                    continue
                p_val = float(facts[af].value)
                f_val = float(form_dict[af])
                abs_diff = abs(p_val - f_val)
                pct_diff = (
                    (abs_diff / f_val * 100.0)
                    if f_val > 0
                    else (100.0 if abs_diff > 5.0 else 0.0)
                )
                if pct_diff > self.area_tol_pct:
                    discrepancies.append(
                        Discrepancy(
                            field=af,
                            form_value=f_val,
                            plan_value=p_val,
                            severity="HIGH",
                            note=f"Form declares {f_val:.1f} sqft vs. drawn {p_val:.1f} sqft ({pct_diff:.1f}% difference > {self.area_tol_pct:.1f}%).",
                        )
                    )

        # Cross-check drawn Site Plan lot area against official Seattle GIS parcel area!
        if (
            gis_record is not None
            and "lot_area_sqft" in facts
            and facts["lot_area_sqft"].source_doc not in ("seattle_arcgis_gis", "application_form.json")
        ):
            drawn_lot = float(facts["lot_area_sqft"].value)
            gis_lot = float(gis_record.lot_area_sqft)
            if gis_lot > 0:
                pct = abs(drawn_lot - gis_lot) / gis_lot * 100.0
                if pct > 5.0:
                    discrepancies.append(
                        Discrepancy(
                            field="lot_area_sqft",
                            form_value=gis_lot,
                            plan_value=drawn_lot,
                            severity="HIGH",
                            note=(
                                f"Drawn Site Plan lot area ({drawn_lot:.0f} sqft) differs from official "
                                f"Seattle GIS parcel record ({gis_lot:.0f} sqft) by {pct:.1f}%."
                            ),
                        )
                    )

        return discrepancies
