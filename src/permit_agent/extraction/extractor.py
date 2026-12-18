"""Hybrid Multimodal Architectural Plan Fact Extractor (FR-2).

1. Extracts exact vector text & normalized `[x0, y0, x1, y1]` bounding boxes from
   classified architectural sheets (`SITE_PLAN`, `FLOOR_PLAN`, `ELEVATIONS`,
   `COVER_SHEET`).
2. Performs targeted 300-DPI zoomed crop re-inspection via `VisionInspector` when
   sheets are raster-scanned or missing expected vector dimensions.
3. Reconciles and cross-validates `ApplicationForm` declarations against drawn
   architectural plans, recording material discrepancies (`> 0.5 ft` linear or
   `> 2.0%` area).
"""

from __future__ import annotations

import re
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


def parse_area_number(raw: str) -> float:
    """Parse comma-formatted or decimal area strings (e.g., '6,800.5' -> 6800.5)."""
    return float(raw.replace(",", "").strip())


_FEET_INCHES_RE = re.compile(
    r"^\s*(\d+)\s*'\s*(?:-\s*)?(?:(\d+(?:\.\d+)?)\s*\"?)?\s*$"
)


def parse_linear_feet(raw: str) -> float:
    """Parse architectural feet-inches (`18'-6\"`, `4'-9\"`, `5'-0\"`) or decimal feet (`18.5`)."""
    cleaned = raw.replace(",", "").strip()
    m = _FEET_INCHES_RE.match(cleaned)
    if m and ("'" in cleaned or '"' in cleaned):
        feet = float(m.group(1))
        inches = float(m.group(2)) if m.group(2) else 0.0
        return round(feet + (inches / 12.0), 4)
    cleaned_num = re.sub(r"[^0-9.]", "", cleaned)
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
    """Return `(line_text, normalized_bbox)` for every vector text line on `page`."""
    lines_out: list[tuple[str, list[float]]] = []
    d = page.get_text("dict")
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            txt = "".join(s.get("text", "") for s in spans).strip()
            if txt:
                lrect = fitz.Rect(line["bbox"])
                lines_out.append((txt, _norm_bbox(lrect, page.rect)))
    return lines_out


def _match_regex_on_lines(
    lines: list[tuple[str, list[float]]],
    patterns: list[str],
) -> tuple[re.Match[str], str, list[float]] | None:
    for pat in patterns:
        cre = re.compile(pat, re.IGNORECASE)
        for txt, bbox in lines:
            m = cre.search(txt)
            if m:
                return m, txt, bbox
    return None


class HybridPlanExtractor:
    """Two-pass vector + zoomed-crop VLM extractor with form-vs-plan cross-validation."""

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
        form: ApplicationForm,
    ) -> ExtractionBundle:
        """Pass 1: Classify sheets and extract all vector text facts with exact bounding boxes."""
        path = Path(pdf_path)
        doc_name = path.name
        sheets = classify_pdf_sheets(path)
        detected_types = [s.sheet_type for s in sheets]

        facts: dict[str, FactValue] = {}
        doc = fitz.open(str(path))
        try:
            sheet_map: dict[SheetType, tuple[ClassifiedSheet, list[tuple[str, list[float]]]]] = {}
            for s in sheets:
                page = doc[s.page_number - 1]
                sheet_map[s.sheet_type] = (s, _extract_lines_with_bboxes(page))

            def record(
                key: str,
                val: Any,
                unit: str | None,
                page_no: int,
                bbox: list[float],
                raw: str,
                conf: float = 0.98,
                method: ExtractionMethod = ExtractionMethod.VECTOR_TEXT,
            ) -> None:
                facts[key] = FactValue(
                    value=val,
                    unit=unit,
                    source_doc=doc_name,
                    source_page=page_no,
                    bbox=bbox,
                    extraction_method=method,
                    confidence=conf,
                    raw_text=raw,
                )

            # 1. Extract Cover Sheet (G0.1) disclosures & signature verification
            if SheetType.COVER_SHEET in sheet_map:
                cs, clines = sheet_map[SheetType.COVER_SHEET]
                if m := _match_regex_on_lines(clines, [r"ELECTRONICALLY SIGNED BY:\s*(.+)"]):
                    record("applicant_signed", True, None, cs.page_number, m[2], m[1])
                elif m := _match_regex_on_lines(clines, [r"UNSIGNED", r"SIGNATURE MISSING"]):
                    record("applicant_signed", False, None, cs.page_number, m[2], m[1])

                if m := _match_regex_on_lines(clines, [r"Zone:\s*([A-Z0-9-]+)"]):
                    record("zoning_district", m[0].group(1).upper(), None, cs.page_number, m[2], m[1], conf=0.92)

                if m := _match_regex_on_lines(clines, [r"Pre-Existing Garage Conversion:\s*(True|False)"]):
                    record("is_garage_conversion", m[0].group(1).lower() == "true", None, cs.page_number, m[2], m[1], conf=0.94)

                if m := _match_regex_on_lines(clines, [r"Environmentally Critical Area \(ECA\):\s*(.+)"]):
                    val_str = m[0].group(1).strip()
                    eca_val = None if val_str.upper() == "NONE" else val_str
                    record("eca_flag", eca_val, None, cs.page_number, m[2], m[1])

                if m := _match_regex_on_lines(clines, [r"Exceptional Tree Conflict:\s*(YES|NO)"]):
                    record("exceptional_tree_conflict", m[0].group(1).upper() == "YES", None, cs.page_number, m[2], m[1])

                if m := _match_regex_on_lines(clines, [r"Shoreline / Historic Landmark District Overlay:\s*(.+)"]):
                    val_str = m[0].group(1).strip()
                    ov_val = None if val_str.upper() == "NONE" else val_str
                    record("historic_or_shoreline_overlay", ov_val, None, cs.page_number, m[2], m[1])

                if m := _match_regex_on_lines(clines, [r"Sloped-Lot Average Grade Interpolation Ambiguous:\s*(YES|NO)"]):
                    record("average_grade_method_ambiguous", m[0].group(1).upper() == "YES", None, cs.page_number, m[2], m[1])

            # 2. Extract Site Plan (A1.0) spatial, lot, and setback facts (authoritative over Cover Sheet!)
            if SheetType.SITE_PLAN in sheet_map:
                ss, slines = sheet_map[SheetType.SITE_PLAN]
                pno = ss.page_number

                if not ss.is_raster_only:
                    north_m = _match_regex_on_lines(slines, [r"NORTH ARROW"])
                    record(
                        "has_north_arrow",
                        north_m is not None,
                        None,
                        pno,
                        north_m[2] if north_m else [0.55, 0.04, 0.72, 0.14],
                        north_m[1] if north_m else "North arrow missing on Site Plan",
                    )

                    scale_m = _match_regex_on_lines(
                        slines,
                        [r"SCALE:\s*1\"\s*=\s*\d+'", r"SCALE:\s*\d+/\d+\"\s*=\s*1'"],
                    )
                    record(
                        "has_scale",
                        scale_m is not None,
                        None,
                        pno,
                        scale_m[2] if scale_m else [0.55, 0.04, 0.72, 0.14],
                        scale_m[1] if scale_m else "Drawing scale missing on Site Plan",
                    )

                    if m := _match_regex_on_lines(slines, [r"ZONING:\s*([A-Z0-9-]+)"]):
                        record("zoning_district", m[0].group(1).upper(), None, pno, m[2], m[1])

                    dim_tok = r"(\d+'\s*-\s*\d+(?:\.\d+)?\"|\d+'-\d+\"|\d[\d,.]*)"
                    sq_unit = r"(?:SQ\.?\s*FT\.?|SF)"
                    ft_unit = r"(?:FT\.?|')?"

                    numeric_site_patterns: list[tuple[str, str, list[str], Any]] = [
                        ("lot_area_sqft", "sqft", [rf"LOT AREA:\s*([\d,.]+)\s*{sq_unit}"], parse_area_number),
                        ("existing_house_footprint_sqft", "sqft", [rf"EXISTING HOUSE FP:\s*([\d,.]+)\s*{sq_unit}", rf"\(([\d,.]+)\s*{sq_unit}\s*FOOTPRINT\)"], parse_area_number),
                        ("existing_other_structures_footprint_sqft", "sqft", [rf"OTHER STRUCT FP:\s*([\d,.]+)\s*{sq_unit}"], parse_area_number),
                        ("proposed_dadu_footprint_sqft", "sqft", [rf"PROPOSED DADU FP:\s*([\d,.]+)\s*{sq_unit}", rf"\(([\d,.]+)\s*{sq_unit}\s*FP\)"], parse_area_number),
                        ("existing_adu_count", "count", [r"EXISTING ADUS ON LOT:\s*(\d+)"], int),
                        ("front_setback_ft", "ft", [rf"FRONT SETBACK:\s*{dim_tok}\s*{ft_unit}", rf"FRONT:\s*{dim_tok}\s*{ft_unit}"], parse_linear_feet),
                        ("rear_setback_ft", "ft", [rf"REAR SETBACK:\s*{dim_tok}\s*{ft_unit}", rf"REAR:\s*{dim_tok}\s*{ft_unit}"], parse_linear_feet),
                        ("side_setback_min_ft", "ft", [rf"SIDE SETBACK MIN:\s*{dim_tok}\s*{ft_unit}", rf"SIDE:\s*{dim_tok}\s*{ft_unit}\s*MIN"], parse_linear_feet),
                        ("side_setback_avg_ft", "ft", [rf"SIDE SETBACK AVG:\s*{dim_tok}\s*{ft_unit}", rf"/\s*{dim_tok}\s*{ft_unit}\s*AVG"], parse_linear_feet),
                        ("building_separation_ft", "ft", [rf"BLDG SEPARATION:\s*{dim_tok}\s*{ft_unit}", rf"SEP:\s*{dim_tok}\s*{ft_unit}"], parse_linear_feet),
                        ("pedestrian_path_width_ft", "ft", [rf"PEDESTRIAN PATH:\s*{dim_tok}\s*{ft_unit}", rf"PATH:\s*{dim_tok}\s*{ft_unit}\s*CLEAR"], parse_linear_feet),
                        ("off_street_parking_spaces_proposed", "spaces", [r"OFF-STREET PARKING:\s*(\d+)\s*SPACES"], int),
                    ]
                    for field_key, unit, pats, caster in numeric_site_patterns:
                        if m := _match_regex_on_lines(slines, pats):
                            record(field_key, caster(m[0].group(1)), unit, pno, m[2], m[1])

                    if m := _match_regex_on_lines(slines, [r"REAR ABUTS PUBLIC ALLEY:\s*(YES|NO)"]):
                        record("abuts_alley", m[0].group(1).upper() == "YES", None, pno, m[2], m[1])
                    elif m := _match_regex_on_lines(slines, [r"DEDICATED PUBLIC ALLEY"]):
                        record("abuts_alley", True, None, pno, m[2], m[1])

                    if m := _match_regex_on_lines(slines, [r"GARAGE CONVERSION:\s*(YES|NO)"]):
                        record("is_garage_conversion", m[0].group(1).upper() == "YES", None, pno, m[2], m[1])

            # 3. Extract Floor Plan (A2.0) GFA & exclusion breakdown
            if SheetType.FLOOR_PLAN in sheet_map:
                fs, flines = sheet_map[SheetType.FLOOR_PLAN]
                pno = fs.page_number
                sq_unit = r"(?:SQ\.?\s*FT\.?|SF)"
                floor_patterns: list[tuple[str, str, list[str]]] = [
                    ("proposed_dadu_gfa_sqft", "sqft", [rf"TOTAL BUILDING GROSS FLOOR AREA.*?:\s*([\d,.]+)\s*{sq_unit}"]),
                    ("attached_garage_sqft", "sqft", [rf"ATTACHED ENCLOSED GARAGE AREA:\s*([\d,.]+)\s*{sq_unit}", rf"ATTACHED GARAGE:\s*([\d,.]+)\s*{sq_unit}"]),
                    ("bike_storage_sqft", "sqft", [rf"LONG-TERM DEDICATED BICYCLE STORAGE AREA:\s*([\d,.]+)\s*{sq_unit}", rf"DEDICATED BIKE STORAGE:\s*([\d,.]+)\s*{sq_unit}"]),
                    ("proposed_dadu_footprint_sqft", "sqft", [rf"GROUND-FLOOR BUILDING FOOTPRINT:\s*([\d,.]+)\s*{sq_unit}"]),
                ]
                for field_key, unit, pats in floor_patterns:
                    if field_key in facts:
                        continue
                    if m := _match_regex_on_lines(flines, pats):
                        record(field_key, parse_area_number(m[0].group(1)), unit, pno, m[2], m[1])

            # 4. Extract Exterior Elevations (A3.0) height & roof pitch
            if SheetType.ELEVATIONS in sheet_map:
                es, elines = sheet_map[SheetType.ELEVATIONS]
                pno = es.page_number
                dim_tok = r"(\d+'\s*-\s*\d+(?:\.\d+)?\"|\d+'-\d+\"|\d[\d,.]*)"
                ft_unit = r"(?:FT\.?|')?"
                elev_patterns: list[tuple[str, str, list[str], Any]] = [
                    ("proposed_base_height_ft", "ft", [rf"BASE / EAVE HEIGHT:\s*{dim_tok}\s*{ft_unit}", rf"BASE HEIGHT:\s*{dim_tok}\s*{ft_unit}"], parse_linear_feet),
                    ("proposed_ridge_height_ft", "ft", [rf"MAX RIDGE HEIGHT:\s*{dim_tok}\s*{ft_unit}", rf"RIDGE HEIGHT:\s*{dim_tok}\s*{ft_unit}"], parse_linear_feet),
                    ("roof_pitch_rise_per_12", "rise_per_12", [r"ROOF PITCH:\s*([\d.]+)\s*[:/]\s*12"], float),
                ]
                for field_key, unit, pats, caster in elev_patterns:
                    if m := _match_regex_on_lines(elines, pats):
                        record(field_key, caster(m[0].group(1)), unit, pno, m[2], m[1])

                if m := _match_regex_on_lines(elines, [r"AVERAGE GRADE INTERPOLATION UNVERIFIED"]):
                    record("average_grade_method_ambiguous", True, None, pno, m[2], m[1])

            # Fallback for applicant_signed / zoning if Cover Sheet missing
            if "applicant_signed" not in facts:
                facts["applicant_signed"] = FactValue(
                    value=form.applicant_signed,
                    source_doc="application_form.json",
                    source_page=1,
                    bbox=[0.0, 0.0, 1.0, 1.0],
                    extraction_method=ExtractionMethod.FORM_STRUCTURED,
                    confidence=0.95,
                    raw_text=f"applicant_signed={form.applicant_signed}",
                )
            if "zoning_district" not in facts:
                facts["zoning_district"] = FactValue(
                    value=form.zoning_district,
                    source_doc="application_form.json",
                    source_page=1,
                    bbox=[0.0, 0.0, 1.0, 1.0],
                    extraction_method=ExtractionMethod.FORM_STRUCTURED,
                    confidence=0.90,
                    raw_text=f"zoning_district={form.zoning_district}",
                )
        finally:
            doc.close()

        plan_facts = ExtractedPlanFacts(
            application_id=form.application_id,
            jurisdiction=form.jurisdiction,
            permit_type=form.permit_type,
            zoning_district=facts["zoning_district"].value if "zoning_district" in facts else form.zoning_district,
            detected_sheets=detected_types,
            facts=facts,
            discrepancies=self._compute_discrepancies(form, facts),
        )
        return ExtractionBundle(plan_facts=plan_facts, classified_sheets=sheets)

    def reinspect_missing_or_low_confidence(
        self,
        pdf_path: str | Path,
        form: ApplicationForm,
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

        # Check Site Plan completeness / confidence
        if SheetType.SITE_PLAN in sheet_by_type:
            ss = sheet_by_type[SheetType.SITE_PLAN]
            missing_site = [
                f
                for f in SITE_PLAN_REQUIRED_FIELDS
                if f not in facts or facts[f].confidence < confidence_threshold
            ]
            if missing_site or ss.is_raster_only:
                # Zoomed Crop 1: Site Plan Data Schedule region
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

                # Zoomed Crop 2: Scaled Parcel & Setback Callout Diagram region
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

                # Record site-plan legibility diagnostic fact for downstream escalation logic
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

                # Merge any high-confidence VLM-recovered values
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

        # Check Elevations completeness / confidence (only if ELEVATIONS sheet exists)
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
        bundle.plan_facts.discrepancies = self._compute_discrepancies(form, facts)
        return new_inspections

    def _compute_discrepancies(
        self,
        form: ApplicationForm,
        facts: dict[str, FactValue],
    ) -> list[Discrepancy]:
        discrepancies: list[Discrepancy] = []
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
            if lf not in facts or facts[lf].source_doc == "application_form.json":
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
            if af not in facts or facts[af].source_doc == "application_form.json":
                continue
            p_val = float(facts[af].value)
            f_val = float(form_dict[af])
            abs_diff = abs(p_val - f_val)
            pct_diff = (abs_diff / f_val * 100.0) if f_val > 0 else (100.0 if abs_diff > 5.0 else 0.0)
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

        return discrepancies
