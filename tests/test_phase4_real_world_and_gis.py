"""Phase 4 (v1.5) tests: Live Seattle GIS client, fractional-inch/ADUniverse PDF layouts, and PDF-only upload."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf as fitz
from fastapi.testclient import TestClient

from permit_agent.agent.orchestrator import PermitReviewOrchestrator
from permit_agent.api.app import create_app
from permit_agent.extraction.extractor import parse_linear_feet
from permit_agent.gis.seattle_gis import (
    GISParcelRecord,
    SeattleGISClient,
    normalize_seattle_zone,
)
from permit_agent.schemas import FindingStatus

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1"


def test_fractional_inches_smart_quotes_and_zone_normalization() -> None:
    assert parse_linear_feet("23' - 6 1/2\"") == 23.5417
    assert parse_linear_feet("8'-10-3/4\"") == 8.8958
    assert parse_linear_feet("19\u2019-10 3/4\u201d") == 19.8958
    assert normalize_seattle_zone("SF 5000") == "NR3"
    assert normalize_seattle_zone("SF 7200") == "NR2"
    assert normalize_seattle_zone("RSL (M)") == "RSL"
    assert normalize_seattle_zone("NR") == "NR"


def test_seattle_gis_feature_parsing_and_eca_synthesis(monkeypatch) -> None:
    client = SeattleGISClient()

    def fake_zoning_point(_lon: float, _lat: float) -> dict[str, Any]:
        return {
            "ZONING": "NR",
            "BASE_ZONE": "NR",
            "HISTORIC": "Columbia City",
            "SHORELINE": " ",
        }

    monkeypatch.setattr(client, "_query_live_zoning_at_point", fake_zoning_point)

    sample_feature = {
        "attributes": {
            "KCGIS_CGDB_PARCEL_SV_PIN": "0354000070",
            "KCGIS_CGDB_PARCEL_SV_ADDRESS": "3531     BAGLEY          AVE  N  98103",
            "CITYPLAN_PARCEL_POLY_ATTRIBUT_1": 5991,
            "TOT_SQFT": 2295,
            "SIZE_DETGAR": 300,
            "COVERAGE_PC": 0.38307,
            "ALLEY": 1,
            "ADU_TOTAL": 0,
            "STEEPSLOPE_AREA": 420.0,
            "KNOWNSLIDE": 1,
            "TREE_CANOPY_PC": 24.5,
        },
        "geometry": {
            "rings": [[[-122.332, 47.651], [-122.331, 47.651], [-122.331, 47.652], [-122.332, 47.651]]]
        },
    }

    rec = client._feature_to_record(sample_feature)
    assert rec.parcel_apn == "0354000070"
    assert rec.site_address == "3531 BAGLEY AVE N, Seattle, WA 98103"
    assert rec.zoning_district == "NR"
    assert rec.lot_area_sqft == 5991.0
    assert rec.existing_house_footprint_sqft == 1995.0
    assert rec.existing_other_structures_footprint_sqft == 300.0
    assert rec.abuts_alley is True
    assert rec.eca_flag is not None
    assert "Steep Slope" in rec.eca_flag and "Known Landslide" in rec.eca_flag
    assert rec.historic_or_shoreline_overlay == "Historic District (Columbia City)"


def test_aduniverse_style_multipage_pdf_only_intake_with_gis(tmp_path: Path) -> None:
    """Test real-world ADUniverse architectural conventions:
    - No application_form.json (PDF-only + GISParcelRecord intake)
    - Multi-line wrapped narrative GFA ('990 SF\\nL-SHAPED DETACHED ACCESSORY DWELLING')
    - Room-cluster Floor Plan without 'FLOOR PLAN' title
    - Multi-line CAD elevation datums ('BASE STRUCT MAX\\n17.67', 'PITCHED ROOF MAX\\n22.67', 'AVG GRADE (TBD)\\n-0.33')
    - Missing parcel-specific Site Plan -> honest MISSING_INFO on setbacks
    """
    pdf_path = tmp_path / "aduniverse_packet.pdf"
    doc = fitz.open()

    p1 = doc.new_page(width=792, height=612)
    p1.insert_text((40, 60), "PROJECT DESCRIPTION")
    p1.insert_text((40, 90), "A 2-STORY 990 SF")
    p1.insert_text((40, 110), "L-SHAPED DETACHED ACCESSORY DWELLING")
    p1.insert_text((40, 135), "WITH A 495 s.f. footprint.")

    p2 = doc.new_page(width=792, height=612)
    # Room-cluster floor plan without the phrase 'FLOOR PLAN'
    p2.insert_text((80, 120), "LIVING AREA   KITCHEN / DINING   BATH   BEDROOM   CLOSET   LOFT")
    p2.insert_text((80, 160), "23' - 6 1/2\"   1/4\u201d = 1\u2019-0\u201d")

    p3 = doc.new_page(width=792, height=612)
    p3.insert_text((60, 50), "SOUTH ELEVATION - GABLE")
    p3.insert_text((60, 100), "BASE STRUCT MAX")
    p3.insert_text((60, 118), "17.67")
    p3.insert_text((60, 145), "PITCHED ROOF MAX")
    p3.insert_text((60, 163), "22.67")
    p3.insert_text((60, 190), "AVG GRADE (TBD)")
    p3.insert_text((60, 208), "-0.33")

    doc.save(str(pdf_path))
    doc.close()

    gis_rec = GISParcelRecord(
        parcel_apn="0354000070",
        site_address="3531 BAGLEY AVE N, Seattle, WA 98103",
        zoning_district="NR",
        raw_zoning="NR",
        lot_area_sqft=5991.0,
        existing_house_footprint_sqft=1995.0,
        existing_other_structures_footprint_sqft=300.0,
        existing_adu_count=0,
        abuts_alley=False,
    )

    orch = PermitReviewOrchestrator()
    artifact = orch.review_application(
        pdf_path=pdf_path,
        form=None,
        gis_record=gis_rec,
        application_id="ADUNIVERSE-TEST-01",
    )
    ro = artifact.review_output
    by_rule = {f.rule_id: f for f in ro.findings}

    assert ro.extracted_facts["proposed_dadu_gfa_sqft"] == 990.0
    assert ro.extracted_facts["proposed_dadu_footprint_sqft"] == 495.0
    assert ro.extracted_facts["proposed_base_height_ft"] == 18.0
    assert ro.extracted_facts["proposed_ridge_height_ft"] == 23.0
    assert by_rule["ELIG_ZONING_DISTRICT"].status == FindingStatus.PASS
    assert by_rule["AREA_MAX_GFA"].status == FindingStatus.PASS
    assert by_rule["COV_MAX_LOT_COVERAGE"].status == FindingStatus.PASS
    assert by_rule["HEIGHT_MAX_LIMIT"].status == FindingStatus.ESCALATE  # AVG GRADE (TBD)
    assert by_rule["COMP_REQUIRED_SHEETS"].status == FindingStatus.MISSING_INFO  # No SITE_PLAN


def test_pdf_only_upload_endpoint_and_plan_vs_gis_lot_discrepancy(
    tmp_path: Path, monkeypatch
) -> None:
    db_file = tmp_path / "phase4_api.sqlite3"
    uploads_dir = tmp_path / "uploads"
    app = create_app(db_path=db_file, uploads_dir=uploads_dir, auto_seed=False)

    # CASE-001 draws LOT AREA: 6000.0 SQ FT; return 4500.0 SQ FT from GIS to verify Plan-vs-GIS discrepancy catch!
    fake_gis = GISParcelRecord(
        parcel_apn="1925049042",
        site_address="4218 BAGLEY AVE N, Seattle, WA 98103",
        zoning_district="NR",
        raw_zoning="NR",
        lot_area_sqft=4500.0,
        existing_house_footprint_sqft=1500.0,
    )
    monkeypatch.setattr(
        SeattleGISClient,
        "lookup_parcel",
        lambda self, address=None, parcel_apn=None: fake_gis,
    )

    pdf_bytes = (BENCH_DIR / "cases" / "CASE-001" / "plan_set.pdf").read_bytes()
    with TestClient(app) as client:
        res = client.post(
            "/api/applications/upload",
            files={"plan_pdf": ("plan_set.pdf", pdf_bytes, "application/pdf")},
            data={
                "site_address": "4218 Bagley Ave N",
                "application_id": "PDF-ONLY-GIS-01",
                "lookup_live_gis": "true",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["application_id"] == "PDF-ONLY-GIS-01"
        # Drawn 6,000 sqft vs GIS 4,500 sqft (> 5% delta) triggers Plan-vs-GIS discrepancy & ESCALATE!
        assert any(d["field"] == "lot_area_sqft" for d in body["discrepancies"])
        sig_finding = next(
            f
            for f in body["review_output"]["findings"]
            if f["rule_id"] == "COMP_APPLICANT_SIGNATURE"
        )
        assert sig_finding["status"] == "ESCALATE"


def test_edge_case_zero_lot_area_and_unicode_pdf_export(tmp_path: Path) -> None:
    db_file = tmp_path / "fuzz.sqlite3"
    uploads_dir = tmp_path / "uploads"
    app = create_app(db_path=db_file, uploads_dir=uploads_dir, auto_seed=False)

    zero_doc = fitz.open()
    zp = zero_doc.new_page(width=792, height=612)
    zp.insert_text((40, 50), "SHEET A1.0 — ARCHITECTURAL SITE PLAN")
    zp.insert_text((40, 80), "NORTH ARROW")
    zp.insert_text((40, 95), "SCALE: 1\" = 10'-0\"")
    zp.insert_text((40, 115), "LOT AREA: 0 SQ FT")
    zp.insert_text((40, 135), "EXISTING HOUSE FP: 1200 SQ FT")
    zp.insert_text((40, 155), "PROPOSED DADU FP: 500 SQ FT")
    z_bytes = zero_doc.tobytes()
    zero_doc.close()

    with TestClient(app) as client:
        res = client.post(
            "/api/applications/upload",
            files={"plan_pdf": ("zero_lot.pdf", z_bytes, "application/pdf")},
            data={"application_id": "FUZZ-ZEROLOT-01"},
        )
        assert res.status_code == 200
        cov = next(
            f
            for f in res.json()["review_output"]["findings"]
            if f["rule_id"] == "COV_MAX_LOT_COVERAGE"
        )
        assert cov["status"] == "MISSING_INFO"

        # Verify Unicode arrows, inequalities, and curly quotes export cleanly to PDF
        client.put(
            "/api/applications/FUZZ-ZEROLOT-01/letter",
            json={
                "markdown": "# Review\n- Rear setback: 3.5 ft → 5.0 ft (≥ 5.0 ft, ≤ 32.0 ft) — “verified”\n",
                "reviewer_id": "QA Tester",
            },
        )
        epdf = client.get("/api/applications/FUZZ-ZEROLOT-01/export?format=pdf")
        assert epdf.status_code == 200
        pdf_doc = fitz.open(stream=epdf.content, filetype="pdf")
        pdf_txt = pdf_doc[0].get_text()
        pdf_doc.close()
        assert "->" in pdf_txt
        assert ">=" in pdf_txt
        assert "<=" in pdf_txt
        assert '"verified"' in pdf_txt

