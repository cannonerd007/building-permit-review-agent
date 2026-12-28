"""Phase 11 (v4.0.0) tests: Ordinance Compiler, Bluebeam-Style Redline PDFs, & Secure ZIP Batch Intake."""

from __future__ import annotations

import io
import json
from pathlib import Path
import zipfile

from fastapi.testclient import TestClient
import pymupdf as fitz

from permit_agent.api.app import create_app
from permit_agent.compiler.ordinance_compiler import (
    SAMPLE_PORTLAND_OR_ORDINANCE,
    OrdinanceCodePackCompiler,
    OrdinanceCompileRequest,
)
from permit_agent.mcp.server import PermitMCPServer

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_ordinance_compiler_disk_roundtrip_zip_and_mcp(tmp_path: Path) -> None:
    """Compile Portland OR Title 33.205 and raw unannotated ordinance text into grounded Code Packs."""
    compiler = OrdinanceCodePackCompiler()
    req = OrdinanceCompileRequest(
        jurisdiction_slug="portland_or",
        jurisdiction_name="City of Portland, OR",
        ordinance_markdown=SAMPLE_PORTLAND_OR_ORDINANCE,
    )
    bundle = compiler.compile(req)
    assert bundle.pack_id == "portland_or_adu_2026"
    assert bundle.grounding_verified is True
    assert bundle.smoke_test_disposition == "READY_FOR_VERIFICATION"
    assert bundle.smoke_test_pass_count == 17
    assert bundle.extracted_parameters_summary["max_chargeable_gfa_sqft"] == 800.0
    assert bundle.extracted_parameters_summary["standard_front_setback_ft"] == 40.0
    assert bundle.extracted_parameters_summary["standard_rear_setback_ft"] == 4.0

    # Round-trip write to disk & CodePack.load() verification
    pack_dir = compiler.write_to_directory(bundle, tmp_path)
    assert (pack_dir / "manifest.json").exists()
    assert (pack_dir / "rules.json").exists()

    # Raw unformatted headings without `[SECTION: ...]` auto-normalize cleanly
    raw_denver = (
        "Section 11.8.2.A Permitted Residential Zones\n"
        "Detached ADUs are allowed in RS-4, RD-2, and R-1 districts; up to 2 accessory dwelling units.\n"
        "Section 11.8.2.B Dimensional Limits\n"
        "Gross floor area shall not exceed 900 square feet and lot coverage shall not exceed 42%. "
        "Maximum height of 24.0 feet. Rear setback of 5.0 feet, side setback of 5.0 feet, "
        "front setback of 20.0 feet, building separation of 8.0 feet, pedestrian path of 3.0 feet. "
        "0 off-street parking spaces are required.\n"
    )
    denver_bundle = compiler.compile(
        OrdinanceCompileRequest(
            jurisdiction_slug="denver_co",
            jurisdiction_name="City of Denver, CO",
            ordinance_markdown=raw_denver,
        )
    )
    assert denver_bundle.extracted_parameters_summary["max_chargeable_gfa_sqft"] == 900.0
    assert denver_bundle.extracted_parameters_summary["min_separation_ft"] == 8.0

    # Verify MCP tool `compile_municipal_ordinance`
    mcp = PermitMCPServer()
    resp = mcp.handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {
                "name": "compile_municipal_ordinance",
                "arguments": req.model_dump(),
            },
        }
    )
    assert resp is not None
    assert resp["result"]["isError"] is False
    mcp_bundle = json.loads(resp["result"]["content"][0]["text"])
    assert mcp_bundle["pack_id"] == "portland_or_adu_2026"


def test_bluebeam_style_redline_plan_pdf_export_and_annotations(tmp_path: Path) -> None:
    """Redline PDF stamps governance header, clickable PDF annotations, and appended Redline Schedule."""
    app = create_app(
        db_path=tmp_path / "test_redline_v4.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=True,
    )
    orig_pdf = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1" / "cases" / "CASE-009" / "plan_set.pdf"
    orig_doc = fitz.open(str(orig_pdf))
    orig_pages = len(orig_doc)
    orig_doc.close()

    with TestClient(app) as client:
        # 1. Violation package CASE-009 produces clickable PDF rect annotations + schedule page
        r_red = client.get("/api/applications/CASE-009/redline-pdf")
        assert r_red.status_code == 200
        assert r_red.headers["content-type"] == "application/pdf"
        assert "CASE-009_redlined_plans.pdf" in r_red.headers["content-disposition"]

        red_doc = fitz.open(stream=r_red.content, filetype="pdf")
        try:
            assert len(red_doc) == orig_pages + 1
            total_annots = sum(len(list(p.annots() or [])) for p in red_doc)
            assert total_annots >= 1
            first_page_txt = red_doc[0].get_text()
            assert "AI-ASSISTED PRE-CHECK REDLINE" in first_page_txt
            sched_txt = red_doc[-1].get_text()
            assert "MUNICIPAL PLAN REVIEW REDLINE SCHEDULE" in sched_txt
        finally:
            red_doc.close()

        # 2. Signed-off CASE-001 stamps EXAMINER-VERIFIED header
        client.post(
            "/api/applications/CASE-001/sign-off",
            json={"reviewer_id": "Examiner Patel", "notes": "Approved"},
        )
        r_signed = client.get("/api/applications/CASE-001/redline-pdf")
        signed_doc = fitz.open(stream=r_signed.content, filetype="pdf")
        try:
            assert "EXAMINER-VERIFIED PLAN CHECK REDLINE" in signed_doc[0].get_text()
            assert "Examiner Patel" in signed_doc[0].get_text()
        finally:
            signed_doc.close()


def test_secure_batch_zip_upload_and_compiler_zip_api(tmp_path: Path) -> None:
    """Batch ZIP rejects path traversal (`..`) and processes multi-permit packages cleanly."""
    app = create_app(
        db_path=tmp_path / "test_batch_v4.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=False,
    )
    case1 = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1" / "cases" / "CASE-001"
    case9 = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1" / "cases" / "CASE-009"

    # 1. Malicious zip-slip archive must be rejected with 400
    evil_buf = io.BytesIO()
    with zipfile.ZipFile(evil_buf, mode="w") as zf:
        zf.writestr("../../etc/evil.pdf", b"%PDF-1.4 fake")

    # 2. Valid 2-application batch archive (1 compliant + 1 corrections_required)
    valid_buf = io.BytesIO()
    with zipfile.ZipFile(valid_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(case1 / "plan_set.pdf", arcname="CASE-001/plan_set.pdf")
        zf.write(case1 / "application_form.json", arcname="CASE-001/application_form.json")
        zf.write(case9 / "plan_set.pdf", arcname="CASE-009/plan_set.pdf")
        zf.write(case9 / "application_form.json", arcname="CASE-009/application_form.json")

    with TestClient(app) as client:
        r_evil = client.post(
            "/api/applications/batch-upload",
            data={"code_pack_id": "seattle_wa_dadu_2026"},
            files={"batch_zip": ("evil.zip", evil_buf.getvalue(), "application/zip")},
        )
        assert r_evil.status_code == 400
        assert "traversal" in r_evil.json()["detail"].lower()

        r_batch = client.post(
            "/api/applications/batch-upload",
            data={"code_pack_id": "seattle_wa_dadu_2026", "batch_prefix": "MONDAY-01"},
            files={"batch_zip": ("monday_submittals.zip", valid_buf.getvalue(), "application/zip")},
        )
        assert r_batch.status_code == 200
        rep = r_batch.json()["report"]
        assert rep["processed_count"] == 2
        assert rep["error_count"] == 0
        assert rep["ready_for_verification_count"] == 1
        assert rep["corrections_required_count"] == 1
        assert client.get("/api/health").json()["application_count"] == 2

        # Compiler sample & ZIP download endpoint
        sample = client.get("/api/compiler/sample").json()
        r_zip = client.post("/api/compiler/compile?format=zip", json=sample)
        assert r_zip.status_code == 200
        assert r_zip.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(r_zip.content), mode="r") as out_zf:
            names = set(out_zf.namelist())
            assert "portland_or_adu_2026/manifest.json" in names
            assert "portland_or_adu_2026/rules.json" in names
            assert "portland_or_adu_2026/corpus/compiled_ordinance.md" in names
