"""End-to-end Phase 2 tests: SQLite audit immutability, FastAPI HITL workflow, and PDF/DOCX exports."""

from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path

import pymupdf as fitz
import pytest
from docx import Document
from fastapi.testclient import TestClient

from permit_agent.api.app import create_app
from permit_agent.db.store import ReviewStore

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1"


def test_sqlite_audit_log_immutability_triggers(tmp_path: Path) -> None:
    db_file = tmp_path / "test_immutability.sqlite3"
    store = ReviewStore(db_path=db_file)
    seeded = store.seed_from_benchmark_if_empty(benchmark_dir=BENCH_DIR)
    assert seeded == 28

    conn = sqlite3.connect(str(db_file))
    try:
        with pytest.raises(sqlite3.DatabaseError, match="immutable"):
            conn.execute("UPDATE audit_events SET summary = 'TAMPERED' WHERE event_id = 1")
        with pytest.raises(sqlite3.DatabaseError, match="immutable"):
            conn.execute("DELETE FROM audit_events WHERE event_id = 1")
    finally:
        conn.close()


def test_fastapi_hitl_escalation_signoff_upload_and_exports(tmp_path: Path) -> None:
    db_file = tmp_path / "api_reviews.sqlite3"
    uploads_dir = tmp_path / "uploads"
    app = create_app(db_path=db_file, uploads_dir=uploads_dir, auto_seed=True)

    with TestClient(app) as client:
        # 1. Health & seeded queue KPIs
        health = client.get("/api/health").json()
        assert health["status"] == "ok"
        assert health["application_count"] == 28

        queue = client.get("/api/applications?disposition=NEEDS_HUMAN_JUDGMENT").json()
        assert queue["kpis"]["total_applications"] == 28
        assert queue["kpis"]["needs_human_judgment"] == 5
        assert len(queue["applications"]) == 5

        # 2. Sheet PNG & raw PDF endpoints
        png_res = client.get("/api/applications/CASE-003/pages/2.png?dpi=120")
        assert png_res.status_code == 200
        assert png_res.headers["content-type"] == "image/png"
        assert png_res.content.startswith(b"\x89PNG")

        pdf_res = client.get("/api/applications/CASE-003/pdf")
        assert pdf_res.status_code == 200
        assert pdf_res.content.startswith(b"%PDF")

        # 3. Safety Guardrail: Sign-off blocked while CASE-027 has unresolved ESCALATE
        blocked = client.post(
            "/api/applications/CASE-027/sign-off",
            json={"reviewer_id": "M. Chen (SDCI)", "notes": "Premature sign-off attempt"},
        )
        assert blocked.status_code == 400
        assert "escalated item" in blocked.json()["detail"].lower()

        # 4. Resolve CASE-027 escalation -> disposition transitions to READY_FOR_VERIFICATION
        c27 = client.get("/api/applications/CASE-027").json()
        esc_finding = next(
            f for f in c27["review_output"]["findings"] if f["status"] == "ESCALATE"
        )
        resolved = client.patch(
            f"/api/applications/CASE-027/findings/{esc_finding['finding_id']}",
            json={
                "new_status": "PASS",
                "reviewer_id": "M. Chen (SDCI)",
                "reason": "Verified Columbia City Landmark Board Certificate of Approval #LPB-2026-88.",
            },
        )
        assert resolved.status_code == 200
        res_body = resolved.json()
        assert res_body["counts"]["ESCALATE"] == 0
        assert res_body["overall_disposition"] == "READY_FOR_VERIFICATION"

        # 5. Human edits Correction Letter & completes official Sign-Off
        edited_md = res_body["review_output"]["correction_letter_markdown"] + "\nCustom Examiner Note: LPB-2026-88 verified.\n"
        letter_res = client.put(
            "/api/applications/CASE-027/letter",
            json={"markdown": edited_md, "reviewer_id": "M. Chen (SDCI)"},
        )
        assert letter_res.status_code == 200

        signed = client.post(
            "/api/applications/CASE-027/sign-off",
            json={"reviewer_id": "M. Chen (SDCI)", "notes": "Cleared for building review."},
        )
        assert signed.status_code == 200
        signed_body = signed.json()
        assert signed_body["signed_off"] is True
        assert signed_body["signed_off_by"] == "M. Chen (SDCI)"
        event_types = [e["event_type"] for e in signed_body["audit_events"]]
        assert "HUMAN_FINDING_OVERRIDE" in event_types
        assert "HUMAN_LETTER_EDIT" in event_types
        assert "HUMAN_FINAL_SIGNOFF" in event_types

        # 6. Multi-format exports (.pdf, .docx, .md)
        exp_pdf = client.get("/api/applications/CASE-024/export?format=pdf")
        assert exp_pdf.status_code == 200
        pdf_doc = fitz.open(stream=exp_pdf.content, filetype="pdf")
        assert len(pdf_doc) >= 1
        assert "SMC 23.44.012.A" in pdf_doc[0].get_text()
        pdf_doc.close()

        exp_docx = client.get("/api/applications/CASE-027/export?format=docx")
        assert exp_docx.status_code == 200
        word_doc = Document(io.BytesIO(exp_docx.content))
        full_docx_text = "\n".join(p.text for p in word_doc.paragraphs)
        assert "OFFICIAL EXAMINER-VERIFIED REVIEW" in full_docx_text
        assert "M. Chen (SDCI)" in full_docx_text

        exp_md = client.get("/api/applications/CASE-027/export?format=md")
        assert exp_md.status_code == 200
        assert "EXAMINER SIGN-OFF ATTESTATION" in exp_md.text

        # 7. Live upload endpoint + graceful rejection of corrupted PDF
        bad_up = client.post(
            "/api/applications/upload",
            files={"plan_pdf": ("corrupt.pdf", b"NOT_A_PDF_FILE", "application/pdf")},
            data={"form_json": (BENCH_DIR / "cases" / "CASE-001" / "application_form.json").read_text()},
        )
        assert bad_up.status_code == 400

        live_form = json.loads(
            (BENCH_DIR / "cases" / "CASE-009" / "application_form.json").read_text(encoding="utf-8")
        )
        live_form["application_id"] = "LIVE-UPLOAD-009"
        live_pdf_bytes = (BENCH_DIR / "cases" / "CASE-009" / "plan_set.pdf").read_bytes()
        good_up = client.post(
            "/api/applications/upload",
            files={"plan_pdf": ("plan_set.pdf", live_pdf_bytes, "application/pdf")},
            data={"form_json": json.dumps(live_form)},
        )
        assert good_up.status_code == 200
        assert good_up.json()["application_id"] == "LIVE-UPLOAD-009"
        assert good_up.json()["overall_disposition"] == "CORRECTIONS_REQUIRED"
        assert good_up.json()["counts"]["FAIL"] == 1
