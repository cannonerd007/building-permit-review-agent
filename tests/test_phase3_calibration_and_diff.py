"""Phase 3 tests: Architectural notation parsing, DPI/boundary calibration, Cycle-2 diffing, and ROI analytics."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf as fitz
from fastapi.testclient import TestClient

from permit_agent.agent.orchestrator import PermitReviewOrchestrator
from permit_agent.api.app import create_app
from permit_agent.eval.calibration import (
    run_dpi_legibility_sweep,
    verify_near_boundary_raster_escalation,
)
from permit_agent.extraction.extractor import parse_area_number, parse_linear_feet
from permit_agent.schemas import ApplicationForm, FindingStatus, OverallDisposition

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1"


def test_architectural_feet_inches_and_comma_area_extraction(tmp_path: Path) -> None:
    assert parse_linear_feet("18'-6\"") == 18.5
    assert parse_linear_feet("4'-9\"") == 4.75
    assert parse_linear_feet("5'-0\"") == 5.0
    assert parse_linear_feet("34.2") == 34.2
    assert parse_area_number("6,800.5") == 6800.5

    # Build a synthetic multi-sheet architectural PDF using feet-inches & comma formatting
    pdf_path = tmp_path / "arch_notation_plan.pdf"
    doc = fitz.open()

    p1 = doc.new_page(width=792, height=612)
    p1.insert_text((40, 50), "SHEET G0.1 — COVER SHEET & PERMIT APPLICATION SUMMARY")
    p1.insert_text((40, 90), "Zone: NR3")
    p1.insert_text((40, 120), "ELECTRONICALLY SIGNED BY: Jane Architect AIA")

    p2 = doc.new_page(width=792, height=612)
    p2.insert_text((40, 50), "SHEET A1.0 — ARCHITECTURAL SITE PLAN")
    p2.insert_text((40, 75), "NORTH ARROW")
    p2.insert_text((40, 95), "SCALE: 1/8\" = 1'-0\"")
    p2.insert_text((40, 120), "ZONING: NR3")
    p2.insert_text((40, 145), "LOT AREA: 6,000 SQ. FT.")
    p2.insert_text((40, 165), "EXISTING HOUSE FP: 1,500 SQ. FT.")
    p2.insert_text((40, 185), "OTHER STRUCT FP: 0 SQ. FT.")
    p2.insert_text((40, 205), "PROPOSED DADU FP: 650 SQ. FT.")
    p2.insert_text((40, 225), "EXISTING ADUS ON LOT: 0")
    p2.insert_text((40, 245), "REAR ABUTS PUBLIC ALLEY: NO")
    p2.insert_text((40, 265), "FRONT SETBACK: 20'-0\"")
    p2.insert_text((40, 285), "REAR SETBACK: 3'-6\"")  # 3.5 ft -> FAIL (< 5.0 ft)
    p2.insert_text((40, 305), "SIDE SETBACK MIN: 5'-6\"")
    p2.insert_text((40, 325), "SIDE SETBACK AVG: 6'-0\"")
    p2.insert_text((40, 345), "BLDG SEPARATION: 10'-6\"")
    p2.insert_text((40, 365), "PEDESTRIAN PATH: 3'-6\"")
    p2.insert_text((40, 385), "OFF-STREET PARKING: 0 SPACES")

    p3 = doc.new_page(width=792, height=612)
    p3.insert_text((40, 50), "SHEET A2.0 — PROPOSED DADU FLOOR PLAN & GFA SCHEDULE")
    p3.insert_text((40, 100), "TOTAL BUILDING GROSS FLOOR AREA: 920 SQ. FT.")
    p3.insert_text((40, 125), "ATTACHED ENCLOSED GARAGE AREA: 0 SQ. FT.")
    p3.insert_text((40, 150), "LONG-TERM DEDICATED BICYCLE STORAGE AREA: 0 SQ. FT.")

    p4 = doc.new_page(width=792, height=612)
    p4.insert_text((40, 50), "SHEET A3.0 — EXTERIOR BUILDING ELEVATIONS")
    p4.insert_text((40, 100), "BASE / EAVE HEIGHT: 24'-6\"")
    p4.insert_text((40, 125), "MAX RIDGE HEIGHT: 29'-6\"")
    p4.insert_text((40, 150), "ROOF PITCH: 6 / 12")

    doc.save(str(pdf_path))
    doc.close()

    form = ApplicationForm(
        application_id="ARCH-NOTATION-01",
        site_address="123 Wallingford Ave N, Seattle, WA",
        parcel_apn="111111-0001",
        zoning_district="NR3",
        applicant_name="Jane Architect AIA",
        lot_area_sqft=6000.0,
        existing_house_footprint_sqft=1500.0,
        proposed_dadu_footprint_sqft=650.0,
        proposed_dadu_gfa_sqft=920.0,
        proposed_base_height_ft=24.5,
        proposed_ridge_height_ft=29.5,
        roof_pitch_rise_per_12=6.0,
        front_setback_ft=20.0,
        rear_setback_ft=3.5,
        side_setback_min_ft=5.5,
        side_setback_avg_ft=6.0,
        building_separation_ft=10.5,
        pedestrian_path_width_ft=3.5,
    )

    orch = PermitReviewOrchestrator()
    art = orch.review_application(form=form, pdf_path=pdf_path)
    ro = art.review_output
    assert ro.extracted_facts["rear_setback_ft"] == 3.5
    assert ro.extracted_facts["proposed_base_height_ft"] == 24.5
    assert ro.extracted_facts["proposed_ridge_height_ft"] == 29.5
    assert ro.overall_disposition == OverallDisposition.CORRECTIONS_REQUIRED
    rear_finding = next(f for f in ro.findings if f.rule_id == "SETBACK_REAR")
    assert rear_finding.status == FindingStatus.FAIL


def test_dpi_legibility_sweep_and_near_boundary_raster_escalation() -> None:
    sample_pdf = BENCH_DIR / "cases" / "CASE-001" / "plan_set.pdf"
    sweep = run_dpi_legibility_sweep(sample_pdf, min_legibility=0.65)
    by_dpi = {pt.source_dpi: pt for pt in sweep}

    # Degraded low-DPI scans must fail the legibility gate; crisp >=160 DPI must pass
    assert by_dpi[36].passes_gate is False
    assert by_dpi[50].passes_gate is False
    assert by_dpi[160].passes_gate is True
    assert by_dpi[300].passes_gate is True

    boundary = verify_near_boundary_raster_escalation()
    assert boundary["both_escalated"] is True


def test_cycle2_resubmission_diff_and_analytics_endpoints(tmp_path: Path) -> None:
    db_file = tmp_path / "phase3.sqlite3"
    uploads_dir = tmp_path / "uploads"
    app = create_app(db_path=db_file, uploads_dir=uploads_dir, auto_seed=True)

    with TestClient(app) as client:
        # 1. Analytics endpoint verifies time-saved ROI and rule bottleneck leaderboard
        analytics = client.get("/api/analytics").json()
        assert analytics["roi"]["total_applications_reviewed"] == 28
        assert analytics["roi"]["time_reduction_pct"] == 89.3
        assert analytics["roi"]["throughput_multiplier"] == 9.38
        assert len(analytics["rule_bottlenecks"]) >= 8

        # 2. Cycle #2 Resubmission on CASE-009 (rear_setback_ft=3.5 FAIL -> revised 8.0 PASS)
        revised_form = json.loads(
            (BENCH_DIR / "cases" / "CASE-001" / "application_form.json").read_text(encoding="utf-8")
        )
        revised_form["application_id"] = "CASE-009"
        revised_pdf = (BENCH_DIR / "cases" / "CASE-001" / "plan_set.pdf").read_bytes()

        res = client.post(
            "/api/applications/CASE-009/resubmit",
            files={"plan_pdf": ("plan_set_cycle2.pdf", revised_pdf, "application/pdf")},
            data={"form_json": json.dumps(revised_form)},
        )
        assert res.status_code == 200
        payload = res.json()
        diff = payload["diff_report"]

        assert diff["cycle1_disposition"] == "CORRECTIONS_REQUIRED"
        assert diff["cycle2_disposition"] == "READY_FOR_VERIFICATION"
        assert diff["all_deficiencies_resolved"] is True
        assert [r["rule_id"] for r in diff["resolved_items"]] == ["SETBACK_REAR"]
        assert any(
            d["field"] == "rear_setback_ft" and d["numeric_delta"] == 4.5
            for d in diff["fact_deltas"]
        )

        # Confirm CYCLE2_RESUBMISSION_DIFF is recorded in immutable audit trail
        events = payload["application"]["audit_events"]
        assert any(e["event_type"] == "CYCLE2_RESUBMISSION_DIFF" for e in events)
