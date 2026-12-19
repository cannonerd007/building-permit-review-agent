"""Phase 9 (v3.0.0) tests: VLM PII Guard, Ordinance Impact Simulator, & Accela/EnerGov ERP Adapters."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
import pymupdf as fitz

from permit_agent.api.app import create_app
from permit_agent.extraction.pii_guard import (
    apply_pii_mask_to_crop,
    detect_pdf_page_pii_bboxes,
    sanitize_text_for_external_llm,
)
from permit_agent.extraction.vlm_inspector import render_pdf_crop


def test_vlm_title_block_and_prompt_pii_isolation_guard(tmp_path: Path) -> None:
    """Applicant emails, phones, SSNs, and Owner lines are masked while dimensions remain untouched."""
    raw = (
        "OWNER: Elena Vance-Morales | Email: elena.home@gmail.com | "
        "Phone: (206) 555-0194 | SSN: 123-45-6789 | REAR SETBACK: 5.0 FT | LOT AREA: 6,200 SQ FT"
    )
    sanitized, cnt = sanitize_text_for_external_llm(raw)
    assert cnt == 4
    assert "elena.home@gmail.com" not in sanitized
    assert "555-0194" not in sanitized
    assert "123-45-6789" not in sanitized
    assert "Elena Vance-Morales" not in sanitized
    assert "REAR SETBACK: 5.0 FT" in sanitized
    assert "LOT AREA: 6,200 SQ FT" in sanitized

    # Generate a synthetic architectural sheet with a PII title block and verify pixel blackout
    pdf_path = tmp_path / "pii_titleblock.pdf"
    doc = fitz.open()
    page = doc.new_page(width=600, height=400)
    page.insert_text((40, 60), "REAR SETBACK: 5'-0\" | RIDGE HEIGHT: 19'-6\"", fontsize=12)
    page.insert_text((40, 340), "OWNER: John Citizen | john.citizen@gmail.com | 206-555-8821", fontsize=11)
    doc.save(str(pdf_path))
    doc.close()

    bboxes = detect_pdf_page_pii_bboxes(pdf_path, 1)
    assert len(bboxes) == 1
    # PII bbox is near bottom y ~= 340/400 = 0.85, far from top dimension line y ~= 0.15
    assert bboxes[0][1] > 0.75

    crop_img = render_pdf_crop(pdf_path, 1, [0.0, 0.0, 1.0, 1.0], dpi=150)
    masked_img, masked_regions = apply_pii_mask_to_crop(crop_img, [0.0, 0.0, 1.0, 1.0], bboxes)
    assert masked_regions == 1
    assert isinstance(masked_img, Image.Image)


def test_ordinance_impact_simulator_and_code_pack_studio_endpoints(tmp_path: Path) -> None:
    """Simulating housing-supply ordinance reform flips rejected submittals without mutating live rules."""
    app = create_app(
        db_path=tmp_path / "test_policy_v3.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=True,
    )
    with TestClient(app) as client:
        # 1. Code Pack Studio detail & Hybrid RRF RAG Inspector
        r_detail = client.get("/api/code-packs/sanjose_ca_adu_2026")
        assert r_detail.status_code == 200
        d_body = r_detail.json()
        assert d_body["manifest"]["rule_count"] == 17
        assert len(d_body["sections"]) == 16

        r_rag = client.get(
            "/api/code-packs/seattle_wa_dadu_2026/rag-search",
            params={"q": "public alley rear yard setback 0 feet", "top_k": 3},
        )
        assert r_rag.status_code == 200
        hits = r_rag.json()["results"]
        assert len(hits) == 3
        assert hits[0]["rrf_score"] > 0

        # 2. Counterfactual Ordinance Amendment: relax rear setback (5 -> 3.5 ft), GFA (1000 -> 1250), coverage (50% -> 58%)
        r_relax = client.post(
            "/api/code-packs/seattle_wa_dadu_2026/impact-analysis",
            json={
                "parameter_overrides": {
                    "SETBACK_REAR": {"standard_rear_setback_ft": 3.5},
                    "AREA_MAX_GFA": {"max_chargeable_gfa_sqft": 1250.0},
                    "COV_MAX_LOT_COVERAGE": {"max_lot_coverage_pct": 58.0},
                }
            },
        )
        assert r_relax.status_code == 200
        relax = r_relax.json()
        assert relax["applications_evaluated"] == 28
        assert relax["amended_total_fail_findings"] < relax["baseline_total_fail_findings"]
        assert relax["net_fail_findings_delta"] < 0
        assert any(t["direction"] == "RELAXED_TO_PASS" for t in relax["rule_transitions"])

        # 3. Tightening lot coverage from 50% -> 30% increases FAIL findings
        r_tight = client.post(
            "/api/code-packs/seattle_wa_dadu_2026/impact-analysis",
            json={"parameter_overrides": {"COV_MAX_LOT_COVERAGE": {"max_lot_coverage_pct": 30.0}}},
        )
        assert r_tight.status_code == 200
        tight = r_tight.json()
        assert tight["net_fail_findings_delta"] > 0
        assert any(t["direction"] == "TIGHTENED_TO_FAIL" for t in tight["rule_transitions"])

        # 4. Verify live Code Pack on disk/memory was NOT mutated
        r_check = client.get("/api/code-packs/seattle_wa_dadu_2026")
        cov_rule = next(r for r in r_check.json()["rules"] if r["rule_id"] == "COV_MAX_LOT_COVERAGE")
        assert cov_rule["parameters"]["max_lot_coverage_pct"] == 50.0


def test_accela_v4_and_tyler_energov_erp_connectors(tmp_path: Path) -> None:
    """Verify Accela Construct v4 & Tyler EnerGov export governance flags and inbound webhook normalization."""
    app = create_app(
        db_path=tmp_path / "test_erp_v3.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=True,
    )
    with TestClient(app) as client:
        # Before sign-off: Accela export marks isOfficialPermitDetermination == False
        r_acc_draft = client.get(
            "/api/applications/CASE-009/erp-export",
            params={"system": "accela", "download": "true"},
        )
        assert r_acc_draft.status_code == 200
        assert "CASE-009_accela_sync.json" in r_acc_draft.headers.get("content-disposition", "")
        acc_draft = r_acc_draft.json()
        assert acc_draft["erpSystem"] == "Accela Civic Platform"
        assert acc_draft["governance"]["isOfficialPermitDetermination"] is False
        assert len(acc_draft["recordConditions"]) >= 1

        # Sign off compliant CASE-001 and verify both Accela & EnerGov flip to OfficialDetermination == True
        r_sign = client.post(
            "/api/applications/CASE-001/sign-off",
            json={"reviewer_id": "Senior Plan Examiner Chen", "notes": "Verified for Accela sync."},
        )
        assert r_sign.status_code == 200

        acc_signed = client.get(
            "/api/applications/CASE-001/erp-export", params={"system": "accela"}
        ).json()
        assert acc_signed["governance"]["isOfficialPermitDetermination"] is True
        assert acc_signed["governance"]["signedOffBy"] == "Senior Plan Examiner Chen"

        energov_signed = client.get(
            "/api/applications/CASE-001/erp-export", params={"system": "energov"}
        ).json()
        assert energov_signed["erpSystem"] == "Tyler Technologies EnerGov"
        assert energov_signed["OfficialDetermination"] is True
        assert energov_signed["PermitCase"]["SubmittalStatus"] == "READY_FOR_VERIFICATION"

        # Inbound Accela Construct v4 webhook normalization (San Jose agency)
        r_norm = client.post(
            "/api/erp/intake/accela-normalize",
            json={
                "serviceProviderCode": "SANJOSE",
                "record": {
                    "customId": "SJ-2026-ADU-8841",
                    "type": {"subType": "Detached ADU"},
                    "addresses": [{"streetAddress": "1140 Willow Glen Way, San Jose, CA"}],
                    "parcels": [{"parcelNumber": "429-18-044", "zoningDistrict": "R-1-8"}],
                    "contacts": [{"fullName": "Willow Glen Builders LLC"}],
                },
                "asiCustomFields": {
                    "lot_area_sqft": 9200.0,
                    "proposed_dadu_gfa_sqft": 1150.0,
                    "rear_setback_ft": 4.5,
                },
            },
        )
        assert r_norm.status_code == 200
        nf = r_norm.json()["normalized_form"]
        assert nf["jurisdiction"] == "sanjose_ca"
        assert nf["application_id"] == "SJ-2026-ADU-8841"
        assert nf["lot_area_sqft"] == 9200.0
        assert nf["proposed_dadu_gfa_sqft"] == 1150.0
