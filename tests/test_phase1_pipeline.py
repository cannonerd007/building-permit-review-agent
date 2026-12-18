"""Comprehensive unit and end-to-end tests for the Phase 1 Permit Review Agent."""

from pathlib import Path

import pytest

from permit_agent.agent.orchestrator import PermitReviewOrchestrator
from permit_agent.code_pack import CodePack, get_default_code_pack_dir
from permit_agent.eval.cli import load_benchmark_cases
from permit_agent.eval.metrics import evaluate_predictions
from permit_agent.extraction.classifier import classify_pdf_sheets
from permit_agent.rag.retriever import CitationValidationError, HybridCodeRetriever
from permit_agent.rules.engine import (
    calc_chargeable_gfa,
    calc_lot_coverage,
    check_height_limits,
    check_setback,
)
from permit_agent.schemas import (
    ApplicationForm,
    CodeCitation,
    ComplianceFinding,
    FindingStatus,
    ReviewOutput,
    RuleCategory,
    SheetType,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1"


def test_sheet_classifier_identifies_all_pages_and_raster_scans() -> None:
    # Standard 4-sheet vector package
    c03 = classify_pdf_sheets(BENCH_DIR / "cases" / "CASE-003" / "plan_set.pdf")
    assert [s.sheet_type for s in c03] == [
        SheetType.COVER_SHEET,
        SheetType.SITE_PLAN,
        SheetType.FLOOR_PLAN,
        SheetType.ELEVATIONS,
    ]
    assert all(not s.is_raster_only for s in c03)

    # 3-sheet incomplete package (missing Elevations)
    c22 = classify_pdf_sheets(BENCH_DIR / "cases" / "CASE-022" / "plan_set.pdf")
    assert [s.sheet_type for s in c22] == [
        SheetType.COVER_SHEET,
        SheetType.SITE_PLAN,
        SheetType.FLOOR_PLAN,
    ]

    # Raster-degraded Page 2 package
    c28 = classify_pdf_sheets(BENCH_DIR / "cases" / "CASE-028" / "plan_set.pdf")
    assert [s.sheet_type for s in c28] == [
        SheetType.COVER_SHEET,
        SheetType.SITE_PLAN,
        SheetType.FLOOR_PLAN,
        SheetType.ELEVATIONS,
    ]
    assert c28[1].is_raster_only is True
    assert c28[1].effective_raster_dpi is not None and c28[1].effective_raster_dpi < 60.0


def test_deterministic_math_and_geometry_tools() -> None:
    # Garage exclusion caps at 250 sqft, bike caps at 35 sqft
    gfa_ok = calc_chargeable_gfa(1260.0, attached_garage_sqft=230.0, bike_storage_sqft=30.0)
    assert gfa_ok["chargeable_gfa_sqft"] == 1000.0
    assert gfa_ok["verdict"] == "PASS"

    gfa_overflow = calc_chargeable_gfa(1420.0, attached_garage_sqft=350.0, bike_storage_sqft=0.0)
    assert gfa_overflow["applied_garage_exclusion_sqft"] == 250.0
    assert gfa_overflow["chargeable_gfa_sqft"] == 1170.0
    assert gfa_overflow["verdict"] == "FAIL"

    # Lot coverage 50% cap
    cov_ok = calc_lot_coverage([1350.0, 0.0, 600.0], lot_area_sqft=4000.0, max_pct=50.0)
    assert cov_ok["computed_coverage_pct"] == 48.75
    assert cov_ok["verdict"] == "PASS"

    # Pitched roof >= 4:12 grants +5 ft ridge bonus (to 37 ft), but base still capped at 32 ft
    h_pitched_ok = check_height_limits(30.5, 35.5, roof_pitch_rise_per_12=6.0)
    assert h_pitched_ok["max_allowed_ridge_ft"] == 37.0
    assert h_pitched_ok["verdict"] == "PASS"

    h_flat_fail = check_height_limits(34.0, 34.0, roof_pitch_rise_per_12=0.0)
    assert h_flat_fail["max_allowed_ridge_ft"] == 32.0
    assert h_flat_fail["verdict"] == "FAIL"

    h_base_fail = check_height_limits(33.5, 36.5, roof_pitch_rise_per_12=5.0)
    assert h_base_fail["verdict"] == "FAIL"

    # Setbacks
    sb = check_setback(0.0, 0.0, "rear", "Public alley exception")
    assert sb["verdict"] == "PASS"


def test_hybrid_rag_retrieval_and_citation_gate() -> None:
    pack = CodePack.load(get_default_code_pack_dir())
    retriever = HybridCodeRetriever(pack)

    hits_alley = retriever.search("rear yard setback public alley 0 feet exception", top_k=3)
    assert any(h.section_id == "SMC 23.44.014.B" for h in hits_alley)

    hits_gfa = retriever.search("attached garage 250 square feet bicycle storage gross floor area", top_k=3)
    assert hits_gfa[0].section_id == "SMC 23.42.022.B.1"

    bad_finding = ComplianceFinding(
        finding_id="F-999",
        rule_id="SETBACK_REAR",
        category=RuleCategory.SETBACKS,
        status=FindingStatus.FAIL,
        summary="Test bogus citation",
        citation=CodeCitation(
            section_id="SMC 23.44.041.OLD",
            title="Bogus",
            excerpt="Bogus",
        ),
    )
    with pytest.raises(CitationValidationError):
        retriever.validate_finding_citations([bad_finding])


def test_orchestrator_zoomed_reinspection_and_full_28_case_benchmark() -> None:
    pack = CodePack.load(get_default_code_pack_dir())
    orchestrator = PermitReviewOrchestrator(code_pack=pack)
    gts = load_benchmark_cases(BENCH_DIR)

    predictions: dict[str, ReviewOutput] = {}
    for gt in gts:
        cdir = BENCH_DIR / "cases" / gt.case_id
        form = ApplicationForm.model_validate_json(
            (cdir / "application_form.json").read_text(encoding="utf-8")
        )
        artifact = orchestrator.review_application(form=form, pdf_path=cdir / "plan_set.pdf")
        predictions[gt.case_id] = artifact.review_output

        # Verify bounded audit trail and zoomed crop loop trigger on CASE-028
        states = [e.state for e in artifact.audit_trail]
        if gt.case_id == "CASE-028":
            assert "ACT_REINSPECT_ZOOMED_CROPS" in states
            assert len(artifact.extraction_bundle.crop_inspections) == 2
            assert all(not c.is_legible for c in artifact.extraction_bundle.crop_inspections)
        elif gt.case_id == "CASE-001":
            assert "ACT_REINSPECT_ZOOMED_CROPS" not in states

        # Verify applicant letter carries disclaimer and valid provenance
        assert "AI-Assisted Pre-Check" in (artifact.review_output.correction_letter_markdown or "")

    scorecard = evaluate_predictions(gts, predictions, pack)
    assert scorecard.violation_recall >= 0.95
    assert scorecard.violation_precision >= 0.85
    assert scorecard.citation_accuracy >= 0.98
    assert scorecard.escalation_calibration >= 0.90
    assert scorecard.linear_mae_ft <= 0.25
    assert scorecard.area_mape_pct <= 1.0
    assert scorecard.passes_all_v1_targets is True
