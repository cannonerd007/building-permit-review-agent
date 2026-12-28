"""Phase 12 (v4.5.0) tests: AutoCAD .DXF Direct Geometry Intake & Live Zero-Restart Pack Hot-Install."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from permit_agent.api.app import create_app
from permit_agent.cad.dxf_parser import generate_sample_adu_dxf, parse_dxf_geometry


def test_dxf_computational_geometry_and_direct_cad_upload(tmp_path: Path) -> None:
    """Verify exact Shoelace polygon areas, setbacks, building separation, PDF rendering, and redlines from .dxf."""
    ok_dxf = generate_sample_adu_dxf(compliant=True)
    geom_ok = parse_dxf_geometry(ok_dxf)
    assert geom_ok.lot_area_sqft == 6000.0
    assert geom_ok.existing_house_footprint_sqft == 1584.0
    assert geom_ok.proposed_dadu_footprint_sqft == 650.0
    assert geom_ok.rear_setback_ft == 6.0
    assert geom_ok.side_setback_min_ft == 6.0
    assert geom_ok.building_separation_ft == 25.0

    bad_dxf = generate_sample_adu_dxf(compliant=False)
    geom_bad = parse_dxf_geometry(bad_dxf)
    assert geom_bad.rear_setback_ft == 3.5
    assert geom_bad.proposed_dadu_gfa_sqft == 1150.0

    app = create_app(
        db_path=tmp_path / "test_dxf_v45.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=False,
    )
    with TestClient(app) as client:
        # 1. Sample DXF download endpoint
        r_sample = client.get("/api/cad/sample-dxf?compliant=true")
        assert r_sample.status_code == 200
        assert "LWPOLYLINE" in r_sample.text

        # 2. Compliant DXF upload -> READY_FOR_VERIFICATION + downloadable Redline PDF
        r_ok = client.post(
            "/api/applications/upload-dxf",
            data={"code_pack_id": "seattle_wa_dadu_2026", "application_id": "CAD-OK-01"},
            files={"cad_dxf": ("compliant_site.dxf", ok_dxf.encode("utf-8"), "application/dxf")},
        )
        assert r_ok.status_code == 200
        body_ok = r_ok.json()
        assert body_ok["overall_disposition"] == "READY_FOR_VERIFICATION"
        assert body_ok["cad_geometry"]["lot_area_sqft"] == 6000.0

        r_red = client.get("/api/applications/CAD-OK-01/redline-pdf")
        assert r_red.status_code == 200
        assert r_red.content.startswith(b"%PDF")

        # 3. Non-compliant DXF upload -> flags SETBACK_REAR (3.5 < 5.0 ft) & AREA_MAX_GFA (1150 > 1000)
        r_bad = client.post(
            "/api/applications/upload-dxf",
            data={"code_pack_id": "seattle_wa_dadu_2026", "application_id": "CAD-BAD-01"},
            files={"cad_dxf": ("violation_site.dxf", bad_dxf.encode("utf-8"), "application/dxf")},
        )
        assert r_bad.status_code == 200
        body_bad = r_bad.json()
        assert body_bad["overall_disposition"] == "CORRECTIONS_REQUIRED"
        by_rule = {f["rule_id"]: f["status"] for f in body_bad["review_output"]["findings"]}
        assert by_rule["SETBACK_REAR"] == "FAIL"
        assert by_rule["AREA_MAX_GFA"] == "FAIL"


def test_live_zero_restart_code_pack_hot_install_and_dxf_review(tmp_path: Path) -> None:
    """Hot-installing Portland OR Title 33 makes it immediately live across RAG, Simulator, and DXF review."""
    app = create_app(
        db_path=tmp_path / "test_hotinstall_v45.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=False,
    )
    with TestClient(app) as client:
        sample = client.get("/api/compiler/sample").json()

        # Applicant role must be blocked from hot-installing municipal code packs
        r_forbid = client.post(
            "/api/compiler/install?persist_to_disk=false",
            headers={"X-Permit-Role": "applicant"},
            json=sample,
        )
        assert r_forbid.status_code == 403

        # Supervisor hot-installs Portland OR live with zero restart
        r_inst = client.post(
            "/api/compiler/install?persist_to_disk=false",
            headers={"X-Permit-Role": "supervisor"},
            json=sample,
        )
        assert r_inst.status_code == 200
        inst = r_inst.json()
        assert inst["installed"] is True
        assert inst["pack_id"] == "portland_or_adu_2026"
        assert "portland_or_adu_2026" in inst["registered_code_packs"]

        # Immediately queryable via Hybrid RAG, What-If Simulator, and DXF upload!
        r_rag = client.get(
            "/api/code-packs/portland_or_adu_2026/rag-search",
            params={"q": "800 square feet floor area coverage", "top_k": 2},
        )
        assert r_rag.status_code == 200
        assert len(r_rag.json()["results"]) == 2

        r_sim = client.post(
            "/api/precheck/simulate",
            json={
                "code_pack_id": "portland_or_adu_2026",
                "zoning_district": "R5",
                "proposed_dadu_gfa_sqft": 950.0,  # Exceeds Portland 800 sq ft cap!
            },
        )
        assert r_sim.status_code == 200
        sim_rules = {f["rule_id"]: f["status"] for f in r_sim.json()["findings"]}
        assert sim_rules["AREA_MAX_GFA"] == "FAIL"

        # Upload sample DXF directly against newly hot-installed Portland OR Code Pack
        ok_dxf = generate_sample_adu_dxf(compliant=True)
        r_dxf_pdx = client.post(
            "/api/applications/upload-dxf",
            data={"code_pack_id": "portland_or_adu_2026", "application_id": "PDX-CAD-01"},
            files={"cad_dxf": ("pdx_site.dxf", ok_dxf.encode("utf-8"), "application/dxf")},
        )
        assert r_dxf_pdx.status_code == 200
        # 840 sq ft ADU passed Seattle (<=1000) but FAILS Portland's 800 sq ft cap!
        pdx_rules = {
            f["rule_id"]: f["status"] for f in r_dxf_pdx.json()["review_output"]["findings"]
        }
        assert pdx_rules["AREA_MAX_GFA"] == "FAIL"
