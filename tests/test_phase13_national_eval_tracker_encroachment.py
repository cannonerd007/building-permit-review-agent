"""Phase 13 (v5.0.0) tests: DXF Encroachment/Overlap Math, National 4-Pack Benchmark, & Public Tracker."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from permit_agent.api.app import create_app
from permit_agent.cad.dxf_parser import parse_dxf_geometry
from permit_agent.eval.national_benchmark import run_national_benchmark
from permit_agent.mcp.server import PermitMCPServer

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_dxf(polys: dict[str, list[tuple[float, float]]]) -> str:
    lines = ["0", "SECTION", "2", "ENTITIES"]
    for layer, pts in polys.items():
        lines += ["0", "LWPOLYLINE", "8", layer, "90", str(len(pts)), "70", "1"]
        for x, y in pts:
            lines += ["10", f"{x}", "20", f"{y}"]
    lines += ["0", "ENDSEC", "0", "EOF"]
    return "\n".join(lines) + "\n"


def test_dxf_detects_outside_parcel_encroachment_and_house_overlap() -> None:
    """An ADU drawn outside the lot boundary or overlapping the main house clamps clearance to 0.0 ft."""
    lot = [(0.0, 0.0), (50.0, 0.0), (50.0, 120.0), (0.0, 120.0)]
    house = [(8.0, 20.0), (42.0, 20.0), (42.0, 65.0), (8.0, 65.0)]

    # 1. ADU drawn 6 ft past the rear lot line (y=126..146 in neighbor's parcel!)
    adu_outside = [(10.0, 126.0), (30.0, 126.0), (30.0, 146.0), (10.0, 146.0)]
    g_out = parse_dxf_geometry(
        _make_dxf({"A-SITE-PROP": lot, "A-BLDG-EXST": house, "A-BLDG-ADU": adu_outside})
    )
    assert g_out.encroaches_lot_boundary is True
    assert g_out.rear_setback_ft == 0.0

    # 2. ADU overlapping the primary house footprint (y=55..80 overlaps y=20..65)
    adu_overlap = [(12.0, 55.0), (34.0, 55.0), (34.0, 80.0), (12.0, 80.0)]
    g_ov = parse_dxf_geometry(
        _make_dxf({"A-SITE-PROP": lot, "A-BLDG-EXST": house, "A-BLDG-ADU": adu_overlap})
    )
    assert g_ov.overlaps_existing_structure is True
    assert g_ov.building_separation_ft == 0.0

    # 3. MCP review_permit_pdf rejects non-PDF files
    mcp = PermitMCPServer()
    with pytest.raises(ValueError, match="non-PDF"):
        mcp.call_tool("review_permit_pdf", {"pdf_path": str(REPO_ROOT / "README.md")})


def test_national_four_pack_multistate_benchmark_passes_all_prd_gates() -> None:
    """All 25 cases across WA (DADU + Deck), CA (San Jose), TX (Austin), and India (NBC/UDCPR) pass 100% PRD exit gates."""
    sc = run_national_benchmark()
    assert sc.total_cases >= 25
    assert sc.code_packs_evaluated >= 5
    assert sc.total_findings_checked >= 405
    assert sc.violation_recall_pct == 100.0
    assert sc.violation_precision_pct == 100.0
    assert sc.escalation_calibration_pct == 100.0
    assert sc.citation_accuracy_pct == 100.0
    assert sc.overall_disposition_accuracy_pct == 100.0
    assert sc.passes_prd_exit_gate is True


def test_public_applicant_permit_tracker_privacy_and_milestones(tmp_path: Path) -> None:
    """Public tracker strips host paths, audit logs, raw PII, and internal ESCALATE notes."""
    app = create_app(
        db_path=tmp_path / "test_tracker_v5.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=True,
    )
    with TestClient(app) as client:
        r_nat = client.get("/api/benchmarks/national")
        assert r_nat.status_code == 200
        assert r_nat.json()["passes_prd_exit_gate"] is True

        # Reject invalid / traversal IDs
        assert client.get("/api/public/track/..%2Fetc").status_code in (400, 404)
        assert client.get("/api/public/track/.hidden").status_code == 400
        assert client.get("/api/public/track/CASE-999").status_code == 404

        # Escalated CASE-024: verify strict privacy isolation
        r_esc = client.get("/api/public/track/CASE-024")
        assert r_esc.status_code == 200
        pub_esc = r_esc.json()
        assert "pdf_path" not in pub_esc
        assert "form" not in pub_esc
        assert "examiner_memo_markdown" not in pub_esc
        assert "audit_events" not in pub_esc
        assert pub_esc["is_official_determination"] is False
        assert pub_esc["counts"]["PENDING_SPECIALIST_REVIEW"] >= 1
        # Actionable corrections must never leak ESCALATE items
        assert all(item["status"] in ("FAIL", "MISSING_INFO") for item in pub_esc["actionable_corrections"])

        # Compliant CASE-001 flips to official determination after examiner sign-off
        client.post(
            "/api/applications/CASE-001/sign-off",
            json={"reviewer_id": "Senior Examiner Rivera", "notes": "Issued"},
        )
        pub_ok = client.get("/api/public/track/CASE-001").json()
        assert pub_ok["is_official_determination"] is True
        assert pub_ok["milestones"][-1]["state"] == "COMPLETED"
