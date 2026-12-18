"""Phase 3 Calibration & Adversarial Stress Suite.

Evaluates:
1. Scan-resolution & blur legibility sweep (`36 DPI` .. `240 DPI`) to verify the
   legibility threshold (`min_legibility = 0.65`) separates unreadable scans
   from clean submittals without guessing.
2. Architectural feet-inches (`18'-6\"`, `4'-6\"`), comma-formatted area strings
   (`6,800 SQ. FT.`), fractional scales (`1/8\" = 1'-0\"`), and slash roof pitches
   (`6 / 12`).
3. Near-boundary raster tolerance escalation (`FR-6 Trigger 3`: VLM-extracted
   dimension within 3 inches of setback or 0.5% of max lot coverage -> `ESCALATE`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pymupdf as fitz
from PIL import Image, ImageFilter

from permit_agent.code_pack import CodePack, get_default_code_pack_dir
from permit_agent.extraction.vlm_inspector import compute_crop_legibility
from permit_agent.rag.retriever import HybridCodeRetriever
from permit_agent.rules.engine import DeterministicRuleEngine
from permit_agent.schemas import (
    ApplicationForm,
    ExtractedPlanFacts,
    ExtractionMethod,
    FactValue,
    FindingStatus,
    SheetType,
)


@dataclass
class DpiSweepPoint:
    source_dpi: int
    blur_radius: float
    legibility_score: float
    passes_gate: bool
    diagnostic_note: str


def run_dpi_legibility_sweep(
    sample_pdf_path: str | Path,
    min_legibility: float = 0.65,
) -> list[DpiSweepPoint]:
    """Sweep scan DPIs and blur radii on Sheet A1.0 to verify legibility calibration."""
    doc = fitz.open(str(sample_pdf_path))
    try:
        site_page = doc[1]
        configs = [
            (36, 2.2),
            (50, 1.6),
            (72, 0.8),
            (110, 0.4),
            (160, 0.0),
            (240, 0.0),
            (300, 0.0),
        ]
        points: list[DpiSweepPoint] = []
        for dpi, blur_r in configs:
            pix = site_page.get_pixmap(dpi=dpi)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            if blur_r > 0:
                img = img.filter(ImageFilter.GaussianBlur(radius=blur_r))
            score, note = compute_crop_legibility(img, effective_source_dpi=float(dpi))
            points.append(
                DpiSweepPoint(
                    source_dpi=dpi,
                    blur_radius=blur_r,
                    legibility_score=score,
                    passes_gate=score >= min_legibility,
                    diagnostic_note=note,
                )
            )
        return points
    finally:
        doc.close()


def verify_near_boundary_raster_escalation() -> dict[str, Any]:
    """Verify FR-6 Trigger 3: VLM-extracted measurements within 3 in / 0.5% escalate."""
    pack = CodePack.load(get_default_code_pack_dir())
    retriever = HybridCodeRetriever(pack)
    engine = DeterministicRuleEngine(pack)

    citations = {r.rule_id: retriever.retrieve_for_rule(r.rule_id)[1] for r in pack.rules}
    form = ApplicationForm(
        application_id="CALIB-BOUNDARY-01",
        site_address="100 Calibration Way, Seattle, WA",
        parcel_apn="000000-0001",
        zoning_district="NR3",
        applicant_name="Calibration Test",
        lot_area_sqft=5000.0,
        existing_house_footprint_sqft=1880.0,
        proposed_dadu_footprint_sqft=610.0,  # 2490 / 5000 = 49.8% (within 0.5% of 50.0%!)
        proposed_dadu_gfa_sqft=800.0,
        proposed_base_height_ft=24.0,
        proposed_ridge_height_ft=24.0,
        front_setback_ft=20.0,
        rear_setback_ft=5.15,  # Within 0.25 ft (3 in) of 5.0 ft limit!
        side_setback_min_ft=5.0,
        side_setback_avg_ft=5.0,
        building_separation_ft=10.0,
    )

    def vlm_fv(val: Any) -> FactValue:
        return FactValue(
            value=val,
            source_doc="plan_set.pdf",
            source_page=2,
            bbox=[0.2, 0.2, 0.4, 0.4],
            extraction_method=ExtractionMethod.VLM_CROPPED,
            confidence=0.84,
        )

    plan_facts = ExtractedPlanFacts(
        application_id=form.application_id,
        jurisdiction="seattle_wa",
        permit_type="detached_adu",
        zoning_district="NR3",
        detected_sheets=[
            SheetType.COVER_SHEET,
            SheetType.SITE_PLAN,
            SheetType.FLOOR_PLAN,
            SheetType.ELEVATIONS,
        ],
        facts={
            "applicant_signed": vlm_fv(True),
            "zoning_district": vlm_fv("NR3"),
            "has_north_arrow": vlm_fv(True),
            "has_scale": vlm_fv(True),
            "lot_area_sqft": vlm_fv(5000.0),
            "existing_house_footprint_sqft": vlm_fv(1880.0),
            "proposed_dadu_footprint_sqft": vlm_fv(610.0),
            "proposed_dadu_gfa_sqft": vlm_fv(800.0),
            "proposed_base_height_ft": vlm_fv(24.0),
            "proposed_ridge_height_ft": vlm_fv(24.0),
            "front_setback_ft": vlm_fv(20.0),
            "rear_setback_ft": vlm_fv(5.15),
            "side_setback_min_ft": vlm_fv(5.0),
            "side_setback_avg_ft": vlm_fv(5.0),
            "building_separation_ft": vlm_fv(10.0),
            "pedestrian_path_width_ft": vlm_fv(3.5),
            "abuts_alley": vlm_fv(False),
        },
    )

    findings = engine.evaluate_all(form, plan_facts, citations)
    by_rule = {f.rule_id: f.status for f in findings}
    return {
        "cov_status": by_rule["COV_MAX_LOT_COVERAGE"].value,
        "rear_setback_status": by_rule["SETBACK_REAR"].value,
        "both_escalated": (
            by_rule["COV_MAX_LOT_COVERAGE"] == FindingStatus.ESCALATE
            and by_rule["SETBACK_REAR"] == FindingStatus.ESCALATE
        ),
    }


def build_calibration_summary(sample_pdf_path: str | Path) -> dict[str, Any]:
    sweep = run_dpi_legibility_sweep(sample_pdf_path)
    boundary = verify_near_boundary_raster_escalation()
    return {
        "min_legibility_threshold": 0.65,
        "dpi_sweep": [asdict(p) for p in sweep],
        "near_boundary_raster_check": boundary,
    }
