"""Phase 10 (v3.5.0) tests: Austin TX ADU Code Pack, RBAC Guardrails, CSV Export, & SHA-256 Audit Chain."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from permit_agent.api.app import create_app
from permit_agent.code_pack import get_code_pack_by_id
from permit_agent.precheck.simulator import PermitWhatIfSimulator, WhatIfSimulationInput


def test_three_state_adu_comparison_seattle_sanjose_austin() -> None:
    """Verify distinct statutory verdicts across Washington (Seattle), California (San Jose), and Texas (Austin)."""
    atx = get_code_pack_by_id("austin_tx_adu_2026")
    assert atx.manifest.jurisdiction == "austin_tx"
    assert atx.manifest.rule_count == 17

    sim = PermitWhatIfSimulator()
    # 1,050 sq ft ADU, 24 ft ridge, 7.5 ft building separation, 4.5 ft rear setback, 26 ft front setback
    design = WhatIfSimulationInput(
        lot_area_sqft=7000.0,
        existing_house_footprint_sqft=1500.0,
        proposed_dadu_footprint_sqft=650.0,
        proposed_dadu_gfa_sqft=1050.0,
        proposed_base_height_ft=18.0,
        proposed_ridge_height_ft=24.0,
        roof_pitch_rise_per_12=5.0,
        front_setback_ft=26.0,
        rear_setback_ft=4.5,
        side_setback_min_ft=5.0,
        side_setback_avg_ft=6.0,
        building_separation_ft=7.5,
        pedestrian_path_width_ft=3.5,
    )

    comps = {c.code_pack_id: c for c in sim.compare_across_adu_jurisdictions(design)}
    assert {"seattle_wa_dadu_2026", "sanjose_ca_adu_2026", "austin_tx_adu_2026"}.issubset(
        comps.keys()
    )

    sea = {f.rule_id: f for f in comps["seattle_wa_dadu_2026"].findings}
    sj = {f.rule_id: f for f in comps["sanjose_ca_adu_2026"].findings}
    tx = {f.rule_id: f for f in comps["austin_tx_adu_2026"].findings}

    # Austin allows up to 1,100 sq ft GFA (PASS), whereas Seattle & San Jose (<9,000 sqft lot) cap at 1,000 sq ft (FAIL)
    assert tx["AREA_MAX_GFA"].status.value == "PASS"
    assert sea["AREA_MAX_GFA"].status.value == "FAIL"
    assert sj["AREA_MAX_GFA"].status.value == "FAIL"

    # Austin requires 10.0 ft building separation (7.5 ft FAILS), whereas Seattle (5.0 ft) & San Jose (6.0 ft) PASS
    assert tx["SETBACK_BUILDING_SEPARATION"].status.value == "FAIL"
    assert sea["SETBACK_BUILDING_SEPARATION"].status.value == "PASS"
    assert sj["SETBACK_BUILDING_SEPARATION"].status.value == "PASS"

    # San Jose allows 4.0 ft rear setback (4.5 ft PASSES), whereas Seattle & Austin require 5.0 ft (4.5 ft FAILS)
    assert sj["SETBACK_REAR"].status.value == "PASS"
    assert sea["SETBACK_REAR"].status.value == "FAIL"
    assert tx["SETBACK_REAR"].status.value == "FAIL"


def test_rbac_blocks_applicant_mutations_and_enforces_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Applicant role cannot sign off or export staff CSV; strict RBAC mode enforces API key & role headers."""
    app = create_app(
        db_path=tmp_path / "test_rbac_v35.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=True,
    )
    with TestClient(app) as client:
        # 1. Explicit applicant header is always rejected on examiner sign-off and CSV export
        r_forbid_sign = client.post(
            "/api/applications/CASE-001/sign-off",
            headers={"X-Permit-Role": "applicant"},
            json={"reviewer_id": "Malicious Applicant", "notes": "Self-approve"},
        )
        assert r_forbid_sign.status_code == 403

        r_forbid_csv = client.get(
            "/api/applications/export-csv",
            headers={"X-Permit-Role": "applicant"},
        )
        assert r_forbid_csv.status_code == 403

        # 2. Strict RBAC enforcement mode with PERMIT_STAFF_API_KEY
        monkeypatch.setenv("PERMIT_ENFORCE_RBAC", "true")
        monkeypatch.setenv("PERMIT_STAFF_API_KEY", "cityhall-secret-key-2026")

        r_no_key = client.post(
            "/api/applications/CASE-001/sign-off",
            headers={"X-Permit-Role": "examiner"},
            json={"reviewer_id": "Examiner Lee", "notes": "Approved"},
        )
        assert r_no_key.status_code == 401

        r_ok = client.post(
            "/api/applications/CASE-001/sign-off",
            headers={
                "X-Permit-Role": "examiner",
                "X-Permit-API-Key": "cityhall-secret-key-2026",
            },
            json={"reviewer_id": "Examiner Lee", "notes": "Verified under strict RBAC."},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["signed_off"] is True


def test_sha256_audit_ledger_verification_and_csv_export(tmp_path: Path) -> None:
    """Verify rolling SHA-256 hash chain over audit_events and 28-case RFC-4180 CSV export."""
    app = create_app(
        db_path=tmp_path / "test_audit_v35.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=True,
    )
    with TestClient(app) as client:
        v1 = client.get("/api/audit/verify").json()
        assert v1["ledger_valid"] is True
        assert v1["immutability_triggers_active"] is True
        assert v1["total_audit_events"] > 100
        head_before = v1["head_sha256"]
        assert len(head_before) == 64

        # Appending a new human sign-off event advances total_audit_events and updates head_sha256
        client.post(
            "/api/applications/CASE-002/sign-off",
            headers={"X-Permit-Role": "supervisor"},
            json={"reviewer_id": "Supervisor Ortiz", "notes": "Ledger chain advance test"},
        )
        v2 = client.get("/api/audit/verify").json()
        assert v2["ledger_valid"] is True
        assert v2["total_audit_events"] == v1["total_audit_events"] + 1
        assert v2["genesis_sha256"] == v1["genesis_sha256"]
        assert v2["head_sha256"] != head_before

        # CSV export contains header + all 28 seeded applications
        r_csv = client.get("/api/applications/export-csv")
        assert r_csv.status_code == 200
        assert "text/csv" in r_csv.headers["content-type"]
        rows = list(csv.reader(io.StringIO(r_csv.text)))
        assert rows[0][0] == "application_id"
        assert len(rows) == 29
