"""Regression tests for the defects found in the v4.5 code audit.

Each test reproduces the original bug first-hand, so it fails on the pre-fix code.
"""

from __future__ import annotations

import csv
import io
import json
import math
import sqlite3
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from permit_agent.api.app import create_app
from permit_agent.cad.dxf_parser import parse_dxf_geometry
from permit_agent.compiler.ordinance_compiler import (
    OrdinanceCodePackCompiler,
    OrdinanceCompileRequest,
)
from permit_agent.db.store import ReviewStore
from permit_agent.security import csv_safe, validate_application_id

REPO_ROOT = Path(__file__).resolve().parents[1]
CASE1 = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1" / "cases" / "CASE-001"


def _client(tmp_path: Path, seed: bool = False) -> TestClient:
    app = create_app(
        db_path=tmp_path / "db.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=seed,
    )
    return TestClient(app)


# --- 1. Audit ledger must detect tampering, not merely re-hash it ---------------------------
def _tamper(db: Path, sql: str, drop: str, recreate: str) -> None:
    con = sqlite3.connect(db)
    con.execute(f"DROP TRIGGER {drop}")
    con.execute(sql)
    con.execute(recreate)  # attacker restores the trigger to look innocent
    con.commit()
    con.close()


UPDATE_TRIGGER = (
    "CREATE TRIGGER prevent_audit_update BEFORE UPDATE ON audit_events BEGIN "
    "SELECT RAISE(ABORT,'audit_events table is immutable: UPDATE prohibited'); END;"
)
DELETE_TRIGGER = (
    "CREATE TRIGGER prevent_audit_delete BEFORE DELETE ON audit_events BEGIN "
    "SELECT RAISE(ABORT,'audit_events table is immutable: DELETE prohibited'); END;"
)


def test_audit_chain_detects_stealth_edit_and_delete(tmp_path: Path) -> None:
    with _client(tmp_path, seed=True) as client:
        clean = client.get("/api/audit/verify").json()
        assert clean["ledger_valid"] is True and clean["chain_intact"] is True
        assert clean["tampered_event_ids"] == []

        # Legitimate new events keep the chain valid and advance the head.
        client.post("/api/applications/CASE-001/sign-off", json={"reviewer_id": "Ex A", "notes": "ok"})
        after_append = client.get("/api/audit/verify").json()
        assert after_append["ledger_valid"] is True
        assert after_append["head_sha256"] != clean["head_sha256"]
        anchored = after_append["head_sha256"]

        # Stealth edit: forged row, trigger restored. Previously reported valid=True.
        _tamper(
            tmp_path / "db.sqlite3",
            "UPDATE audit_events SET summary='FORGED' WHERE event_id=5",
            "prevent_audit_update",
            UPDATE_TRIGGER,
        )
        edited = client.get("/api/audit/verify").json()
        assert edited["immutability_triggers_active"] is True  # triggers look fine...
        assert edited["ledger_valid"] is False  # ...but the chain exposes the edit
        assert 5 in edited["tampered_event_ids"]

        # Stealth delete of a row.
        _tamper(
            tmp_path / "db.sqlite3",
            "DELETE FROM audit_events WHERE event_id=9",
            "prevent_audit_delete",
            DELETE_TRIGGER,
        )
        deleted = client.get("/api/audit/verify").json()
        assert 9 in deleted["deleted_event_ids"]

        # External anchor mismatch is also reported.
        mism = client.get("/api/audit/verify", params={"expected_head": "0" * 64}).json()
        assert mism["anchor_checked"] is True and mism["ledger_valid"] is False
        assert anchored != "0" * 64


def test_legacy_unchained_events_are_backfilled(tmp_path: Path) -> None:
    db = tmp_path / "legacy.sqlite3"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE audit_events (event_id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "application_id TEXT NOT NULL, actor_type TEXT NOT NULL, actor_id TEXT NOT NULL, "
        "event_type TEXT NOT NULL, timestamp_utc TEXT NOT NULL, duration_ms REAL, "
        "summary TEXT NOT NULL, details_json TEXT NOT NULL)"
    )
    con.execute(
        "INSERT INTO audit_events (application_id, actor_type, actor_id, event_type, "
        "timestamp_utc, duration_ms, summary, details_json) VALUES "
        "('A-1','AGENT','x','PLAN','2026-01-01T00:00:00Z',1.5,'legacy','{}')"
    )
    con.commit()
    con.close()

    report = ReviewStore(db_path=db).verify_audit_ledger_integrity()
    assert report["ledger_valid"] is True
    assert report["total_audit_events"] == 1 and report["unchained_event_ids"] == []


# --- 2. application_id must never reach the filesystem unsanitised --------------------------
@pytest.mark.parametrize("bad_id", ["../../ESCAPED", "..", "a/b", "a\\b", "/etc/x", "x" * 80, ".hidden"])
def test_path_traversal_application_ids_rejected(tmp_path: Path, bad_id: str) -> None:
    pdf = (CASE1 / "plan_set.pdf").read_bytes()
    with _client(tmp_path) as client:
        r = client.post(
            "/api/applications/upload",
            data={"application_id": bad_id},
            files={"plan_pdf": ("p.pdf", pdf, "application/pdf")},
        )
        assert r.status_code == 400, bad_id
    assert not (tmp_path.parent / "ESCAPED").exists()
    assert validate_application_id("PERMIT-2026_01.a") == "PERMIT-2026_01.a"


def test_batch_zip_companion_form_with_traversal_id_is_isolated(tmp_path: Path) -> None:
    form = json.loads((CASE1 / "application_form.json").read_text())
    form["application_id"] = "../../ESCAPED"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.write(CASE1 / "plan_set.pdf", "c1/plan_set.pdf")
        zf.writestr("c1/application_form.json", json.dumps(form))
    with _client(tmp_path) as client:
        r = client.post(
            "/api/applications/batch-upload",
            data={"code_pack_id": "seattle_wa_dadu_2026"},
            files={"batch_zip": ("b.zip", buf.getvalue(), "application/zip")},
        )
        rep = r.json()["report"]
        assert rep["error_count"] == 1 and rep["processed_count"] == 0
    assert not (tmp_path.parent / "ESCAPED").exists()


# --- 3. CSV formula injection ---------------------------------------------------------------
def test_csv_export_neutralises_formula_injection(tmp_path: Path) -> None:
    assert csv_safe("=HYPERLINK(\"http://evil\")") == "'=HYPERLINK(\"http://evil\")"
    assert csv_safe("+1") == "'+1" and csv_safe("@x") == "'@x" and csv_safe("ok") == "ok"
    form = json.loads((CASE1 / "application_form.json").read_text())
    form["application_id"] = "CSV-INJ-01"
    form["applicant_name"] = "=cmd|' /C calc'!A0"
    with _client(tmp_path) as client:
        client.post(
            "/api/applications/upload",
            data={"form_json": json.dumps(form)},
            files={"plan_pdf": ("p.pdf", (CASE1 / "plan_set.pdf").read_bytes(), "application/pdf")},
        )
        rows = list(csv.reader(io.StringIO(client.get("/api/applications/export-csv").text)))
    cell = next(r[6] for r in rows[1:] if r[0] == "CSV-INJ-01")
    assert cell.startswith("'=")


# --- 4. RBAC must fail closed; CORS must not be wildcard ------------------------------------
def test_rbac_fails_closed_without_api_key_and_cors_is_restricted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _client(tmp_path, seed=True) as client:
        monkeypatch.setenv("PERMIT_ENFORCE_RBAC", "true")
        monkeypatch.delenv("PERMIT_STAFF_API_KEY", raising=False)
        r = client.post(
            "/api/applications/CASE-001/sign-off",
            headers={"X-Permit-Role": "supervisor"},  # self-asserted role must not suffice
            json={"reviewer_id": "Mallory", "notes": "x"},
        )
        assert r.status_code == 503
        monkeypatch.delenv("PERMIT_ENFORCE_RBAC")

        evil = client.options(
            "/api/health",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        )
        assert "access-control-allow-origin" not in {k.lower() for k in evil.headers}
        good = client.options(
            "/api/health",
            headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
        )
        assert good.headers.get("access-control-allow-origin") == "http://localhost:3000"


# --- 5. Compiler must not present silent defaults as verified law ---------------------------
VAGUE_ORDINANCE = (
    "## [SECTION: X 1.1] Accessory Units\n"
    "Accessory dwelling units are encouraged by the City Council and shall be reviewed "
    "in a timely manner by the Department without further numeric standards.\n"
)


def test_compiler_flags_defaulted_thresholds_and_hot_install_refuses(tmp_path: Path) -> None:
    bundle = OrdinanceCodePackCompiler().compile(
        OrdinanceCompileRequest(
            jurisdiction_slug="vague_xx",
            jurisdiction_name="City of Vague",
            ordinance_markdown=VAGUE_ORDINANCE * 3,
        )
    )
    assert bundle.requires_human_review is True
    assert "max_chargeable_gfa_sqft" in bundle.defaulted_parameters
    assert bundle.review_warnings

    payload = {
        "jurisdiction_slug": "vague_xx",
        "jurisdiction_name": "City of Vague",
        "ordinance_markdown": VAGUE_ORDINANCE * 3,
    }
    with _client(tmp_path) as client:
        hdr = {"X-Permit-Role": "supervisor"}
        refused = client.post("/api/compiler/install", headers=hdr, json=payload)
        assert refused.status_code == 422
        assert "max_chargeable_gfa_sqft" in refused.json()["detail"]["defaulted_parameters"]
        ok = client.post(
            "/api/compiler/install?allow_defaulted_parameters=true", headers=hdr, json=payload
        )
        assert ok.status_code == 200


# --- 6. DXF setbacks must use true edge distance, not the lot's bounding box ----------------
def _dxf(polys: dict[str, list[tuple[float, float]]]) -> str:
    out = ["0", "SECTION", "2", "ENTITIES"]
    for layer, pts in polys.items():
        out += ["0", "LWPOLYLINE", "8", layer, "90", str(len(pts)), "70", "1"]
        for x, y in pts:
            out += ["10", f"{x}", "20", f"{y}"]
    out += ["0", "ENDSEC", "0", "EOF"]
    return "\n".join(out) + "\n"


def test_dxf_setbacks_on_non_rectangular_lot() -> None:
    lot = [(0, 0), (50, 0), (50, 100), (0, 120)]  # slanted rear lot line
    adu = [(10, 60), (30, 60), (30, 90), (10, 90)]
    geom = parse_dxf_geometry(_dxf({"A-SITE-PROP": lot, "A-BLDG-ADU": adu}))
    # distance from ADU corner (30,90) to line 20x+50y=6000
    expected_rear = abs(20 * 30 + 50 * 90 - 6000) / math.hypot(20, 50)
    assert geom.rear_setback_ft == pytest.approx(expected_rear, abs=0.01)
    assert geom.rear_setback_ft < 20.0  # the old bounding-box method reported 30.0
    assert geom.front_setback_ft == pytest.approx(60.0)
    assert geom.side_setback_left_ft == pytest.approx(10.0)
    assert geom.side_setback_right_ft == pytest.approx(20.0)


def test_dxf_vertex_cap_rejects_pathological_polylines() -> None:
    big = [(float(i), float(i % 7)) for i in range(2500)]
    with pytest.raises(ValueError, match="limit"):
        parse_dxf_geometry(_dxf({"A-SITE-PROP": big, "A-BLDG-ADU": [(0, 0), (1, 0), (1, 1)]}))


# --- 7. Multi-city Letterhead & Cycle #2 Resubmission Routing -------------------------------
def test_multicity_correction_letterhead_and_cycle2_resubmission_routing(tmp_path: Path) -> None:
    """San Jose & Austin reviews use their own city letterheads and keep their city Code Pack on Cycle #2 resubmit."""
    from permit_agent.cad.dxf_parser import generate_sample_adu_dxf

    dxf_bytes = generate_sample_adu_dxf(compliant=True).encode("utf-8")
    with _client(tmp_path) as client:
        # 1. Upload to San Jose, CA (`sanjose_ca_adu_2026`)
        r_sj = client.post(
            "/api/applications/upload-dxf",
            data={"code_pack_id": "sanjose_ca_adu_2026", "application_id": "SJ-CYCLE-01"},
            files={"cad_dxf": ("sj_site.dxf", dxf_bytes, "application/dxf")},
        )
        assert r_sj.status_code == 200
        letter_md = r_sj.json()["review_output"]["correction_letter_markdown"]
        assert "CITY OF SAN JOSE" in letter_md
        assert "CITY OF SEATTLE" not in letter_md

        # 2. Cycle #2 Resubmission on SJ-CYCLE-01 must stay routed to San Jose (`sanjose_ca`), NOT fall back to Seattle
        sj_form = r_sj.json()["form"]
        sj_form["rear_setback_ft"] = 4.2  # 4.2 ft PASSES San Jose (>=4.0 ft) but FAILS Seattle (<5.0 ft)
        pdf_path = Path(r_sj.json()["pdf_path"])
        r_resub = client.post(
            "/api/applications/SJ-CYCLE-01/resubmit",
            data={"form_json": json.dumps(sj_form)},
            files={"plan_pdf": ("cycle2.pdf", pdf_path.read_bytes(), "application/pdf")},
        )
        assert r_resub.status_code == 200
        resub_ro = r_resub.json()["application"]["review_output"]
        assert resub_ro["jurisdiction"] == "sanjose_ca"
        assert "CITY OF SAN JOSE" in resub_ro["correction_letter_markdown"]

