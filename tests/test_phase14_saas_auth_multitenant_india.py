"""Phase 14 (v6.0.0) tests: JWT/scrypt Auth, Multi-Tenant Studio Isolation, Rate Limiting & India NBC Code Pack."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import time

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from permit_agent.api.app import create_app
from permit_agent.auth.jwt_auth import (
    AuthenticatedUser,
    decode_and_verify_jwt,
    hash_password,
    issue_jwt_token,
    verify_password,
)
from permit_agent.cad.dxf_parser import generate_sample_adu_dxf
from permit_agent.db.store import ReviewStore
from permit_agent.eval.national_benchmark import run_national_benchmark
from permit_agent.precheck.simulator import PermitWhatIfSimulator, WhatIfSimulationInput


def _b64url(data: dict[str, object]) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def test_scrypt_password_hashing_and_jwt_tamper_and_alg_none_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify scrypt hashing, length bounds, alg:none immunity, payload tamper rejection, and enforced secret guard."""
    h1 = hash_password("CorrectHorseBatteryStaple!99")
    h2 = hash_password("CorrectHorseBatteryStaple!99")
    assert h1 != h2  # distinct 16-byte random salts
    assert verify_password("CorrectHorseBatteryStaple!99", h1) is True
    assert verify_password("WrongPassword!99", h1) is False
    assert verify_password("x" * 200, h1) is False

    with pytest.raises(ValueError):
        hash_password("short")
    with pytest.raises(ValueError):
        hash_password("x" * 129)

    user = AuthenticatedUser(
        user_id="USR-TEST01",
        email="priya@deccan-arch.in",
        full_name="Ar. Priya Deshmukh",
        studio_name="Deccan Urban Architects",
        role="applicant",
    )
    tok = issue_jwt_token(user, ttl_seconds=300)
    decoded = decode_and_verify_jwt(tok)
    assert decoded == user

    # 1. Forged alg:none token MUST be rejected with 401
    forged_none = (
        f"{_b64url({'alg': 'none', 'typ': 'JWT'})}."
        f"{_b64url({'sub': 'USR-1', 'email': 'a@b.com', 'role': 'admin', 'exp': time.time() + 999})}."
    )
    with pytest.raises(HTTPException) as exc_none:
        decode_and_verify_jwt(forged_none)
    assert exc_none.value.status_code == 401

    # 2. Tampered payload role ('applicant' -> 'admin') with original signature MUST fail HMAC check
    h_part, _p_part, s_part = tok.split(".")
    tampered_payload = _b64url(
        {
            "sub": "USR-TEST01",
            "email": "priya@deccan-arch.in",
            "role": "admin",
            "exp": int(time.time()) + 300,
        }
    )
    with pytest.raises(HTTPException) as exc_tamper:
        decode_and_verify_jwt(f"{h_part}.{tampered_payload}.{s_part}")
    assert exc_tamper.value.status_code == 401

    # 3. Fail-closed 503 when PERMIT_ENFORCE_RBAC=true without >=32-char PERMIT_JWT_SECRET
    monkeypatch.setenv("PERMIT_ENFORCE_RBAC", "true")
    monkeypatch.delenv("PERMIT_JWT_SECRET", raising=False)
    with pytest.raises(HTTPException) as exc_secret:
        issue_jwt_token(user)
    assert exc_secret.value.status_code == 503

    monkeypatch.setenv("PERMIT_JWT_SECRET", "too-short-secret")
    with pytest.raises(HTTPException) as exc_short:
        issue_jwt_token(user)
    assert exc_short.value.status_code == 503


def test_self_registration_blocks_role_escalation_and_enforces_staff_rbac(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Public /api/auth/register always creates 'applicant' role and blocks staff endpoints (403)."""
    db_file = tmp_path / "auth_rbac_v6.sqlite3"
    app = create_app(db_path=db_file, uploads_dir=tmp_path / "uploads", auto_seed=True)

    with TestClient(app) as client:
        # Attacker attempts privilege escalation via extra "role": "admin" field
        reg = client.post(
            "/api/auth/register",
            json={
                "email": "attacker@studio.io",
                "password": "StrongPassword!2026",
                "full_name": "Mallory Studio",
                "studio_name": "Mallory Architecture",
                "role": "admin",
            },
        )
        assert reg.status_code == 200
        body = reg.json()
        assert body["user"]["role"] == "applicant"
        applicant_token = body["token"]

        # Duplicate email rejected cleanly
        dup = client.post(
            "/api/auth/register",
            json={
                "email": "ATTACKER@studio.io",
                "password": "StrongPassword!2026",
                "full_name": "Mallory Duplicate",
                "studio_name": "Mallory Architecture",
            },
        )
        assert dup.status_code == 400

        # Bad password rejected with 401
        bad_login = client.post(
            "/api/auth/login",
            json={"email": "attacker@studio.io", "password": "WrongPassword!00"},
        )
        assert bad_login.status_code == 401

        # Valid login succeeds and /api/auth/me validates Bearer JWT
        ok_login = client.post(
            "/api/auth/login",
            json={"email": "attacker@studio.io", "password": "StrongPassword!2026"},
        )
        assert ok_login.status_code == 200
        me = client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {applicant_token}"},
        )
        assert me.status_code == 200
        assert me.json()["user"]["role"] == "applicant"

        # Applicant Bearer JWT CANNOT sign off municipal permits (403 Forbidden)
        forbid_signoff = client.post(
            "/api/applications/CASE-001/sign-off",
            headers={"Authorization": f"Bearer {applicant_token}"},
            json={"reviewer_id": "Mallory", "notes": "Self-approving"},
        )
        assert forbid_signoff.status_code == 403

        # Provisioned municipal examiner JWT succeeds even under PERMIT_ENFORCE_RBAC=true
        monkeypatch.setenv("PERMIT_ENFORCE_RBAC", "true")
        monkeypatch.setenv(
            "PERMIT_JWT_SECRET",
            "0123456789abcdef0123456789abcdef_production_jwt_key",
        )
        store = ReviewStore(db_path=db_file)
        examiner = store.create_user(
            email="examiner.rivera@seattle.gov",
            password="MunicipalStaffPassword!26",
            full_name="Senior Examiner Rivera",
            studio_name="Seattle SDCI",
            role="examiner",
        )
        staff_token = issue_jwt_token(examiner)
        ok_signoff = client.post(
            "/api/applications/CASE-001/sign-off",
            headers={"Authorization": f"Bearer {staff_token}"},
            json={"reviewer_id": "Senior Examiner Rivera", "notes": "Verified via JWT"},
        )
        assert ok_signoff.status_code == 200
        assert ok_signoff.json()["signed_off"] is True


def test_multitenant_studio_project_isolation_and_cross_tenant_overwrite_block(
    tmp_path: Path,
) -> None:
    """Studio A and Studio B workspaces are strictly isolated; cross-tenant read & overwrite return 403."""
    db_file = tmp_path / "multitenant_v6.sqlite3"
    app = create_app(db_path=db_file, uploads_dir=tmp_path / "uploads", auto_seed=False)

    with TestClient(app) as client:
        tok_a = client.post(
            "/api/auth/register",
            json={
                "email": "priya@pune-studio.in",
                "password": "PuneArchitects!2026",
                "full_name": "Ar. Priya Deshmukh",
                "studio_name": "Pune Urban Studio",
            },
        ).json()["token"]

        tok_b = client.post(
            "/api/auth/register",
            json={
                "email": "rahul@mumbai-studio.in",
                "password": "MumbaiArchitects!2026",
                "full_name": "Ar. Rahul Mehta",
                "studio_name": "Mumbai Coastal Architects",
            },
        ).json()["token"]

        dxf_bytes = generate_sample_adu_dxf(compliant=True).encode("utf-8")
        up_a = client.post(
            "/api/applications/upload-dxf",
            headers={"Authorization": f"Bearer {tok_a}"},
            files={"cad_dxf": ("pune_plot14.dxf", dxf_bytes, "application/dxf")},
            data={
                "code_pack_id": "india_nbc_udcpr_2026",
                "applicant_name": "Ar. Priya Deshmukh (Pune Urban Studio)",
                "application_id": "STUDIO-A-PUNE-01",
            },
        )
        assert up_a.status_code == 200
        up_body = up_a.json()
        # Privacy check: applicant upload response omits raw server pdf_path & internal examiner memo
        assert "pdf_path" not in up_body
        assert "examiner_memo_markdown" not in up_body
        assert up_body["overall_disposition"] == "READY_FOR_VERIFICATION"

        # Studio A sees its project & can export its stamped redline PDF
        ws_a = client.get(
            "/api/my/projects",
            headers={"Authorization": f"Bearer {tok_a}"},
        ).json()
        assert ws_a["kpis"]["total_projects"] == 1
        assert ws_a["projects"][0]["application_id"] == "STUDIO-A-PUNE-01"

        redline_a = client.get(
            "/api/my/projects/STUDIO-A-PUNE-01/redline-pdf",
            headers={"Authorization": f"Bearer {tok_a}"},
        )
        assert redline_a.status_code == 200
        assert redline_a.content.startswith(b"%PDF")

        # Studio B sees 0 projects and gets 403 Forbidden trying to read or redline Studio A's project
        ws_b = client.get(
            "/api/my/projects",
            headers={"Authorization": f"Bearer {tok_b}"},
        ).json()
        assert ws_b["kpis"]["total_projects"] == 0

        read_cross = client.get(
            "/api/my/projects/STUDIO-A-PUNE-01",
            headers={"Authorization": f"Bearer {tok_b}"},
        )
        assert read_cross.status_code == 403

        redline_cross = client.get(
            "/api/my/projects/STUDIO-A-PUNE-01/redline-pdf",
            headers={"Authorization": f"Bearer {tok_b}"},
        )
        assert redline_cross.status_code == 403

        # Studio B attempting to overwrite Studio A's application_id is blocked with 403
        overwrite_cross = client.post(
            "/api/applications/upload-dxf",
            headers={"Authorization": f"Bearer {tok_b}"},
            files={"cad_dxf": ("hijack.dxf", dxf_bytes, "application/dxf")},
            data={
                "code_pack_id": "india_nbc_udcpr_2026",
                "application_id": "STUDIO-A-PUNE-01",
            },
        )
        assert overwrite_cross.status_code == 403

        # Immutable SHA-256 audit ledger remains intact across user registration & uploads
        audit = client.get("/api/audit/verify").json()
        assert audit["ledger_valid"] is True


def test_sliding_window_rate_limiter_returns_429_with_retry_after(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Brute-force bursts exceeding PERMIT_AUTH_RATE_LIMIT_PER_MIN receive HTTP 429 + Retry-After."""
    monkeypatch.setenv("PERMIT_AUTH_RATE_LIMIT_PER_MIN", "3")
    app = create_app(
        db_path=tmp_path / "ratelimit_v6.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=False,
    )
    with TestClient(app) as client:
        for _ in range(3):
            r = client.post(
                "/api/auth/login",
                json={"email": "nobody@studio.in", "password": "WrongPassword!1"},
            )
            assert r.status_code == 401

        blocked = client.post(
            "/api/auth/login",
            json={"email": "nobody@studio.in", "password": "WrongPassword!1"},
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) >= 1


def test_india_nbc_2016_udcpr_code_pack_and_25_case_5_pack_benchmark() -> None:
    """India NBC 2016 / AutoDCR pack evaluates accurately and 25-case 5-pack benchmark hits 100%."""
    sim = PermitWhatIfSimulator()
    india_res = sim.simulate(
        WhatIfSimulationInput(
            code_pack_id="india_nbc_udcpr_2026",
            zoning_district="R-1",
            front_setback_ft=8.0,  # < 10.0 ft (3.0m) NBC front margin -> FAIL
            rear_setback_ft=5.0,
            side_setback_min_ft=5.0,
            building_separation_ft=6.5,
        )
    )
    assert india_res.overall_disposition.value == "CORRECTIONS_REQUIRED"
    assert "OBPS / AutoDCR SCRUTINY CELL" in india_res.correction_letter_markdown
    fail_ids = {f.rule_id for f in india_res.findings if f.status.value == "FAIL"}
    assert fail_ids == {"SETBACK_FRONT"}

    # Cross-jurisdiction comparison now spans US (WA, CA, TX) + India (NBC/UDCPR)
    comparisons = sim.compare_across_adu_jurisdictions(WhatIfSimulationInput())
    compared_packs = {c.code_pack_id for c in comparisons}
    assert {
        "seattle_wa_dadu_2026",
        "sanjose_ca_adu_2026",
        "austin_tx_adu_2026",
        "india_nbc_udcpr_2026",
    }.issubset(compared_packs)

    sc = run_national_benchmark()
    assert sc.total_cases == 25
    assert sc.code_packs_evaluated == 5
    assert sc.total_findings_checked == 405
    assert sc.passes_prd_exit_gate is True
