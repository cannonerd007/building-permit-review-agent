"""Tests for v1.7 Docker/CI packaging and v2.0 City Hall 311 Triage & Public Records (RCW 42.56) Copilot."""

from __future__ import annotations

from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from permit_agent.api.app import create_app
from permit_agent.cityhall.public_records import (
    CandidateRecordDoc,
    PublicRecordsCopilot,
    PublicRecordsRequest,
    add_business_days,
)
from permit_agent.cityhall.triage_311 import (
    Citizen311Request,
    Service311TriageAgent,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_docker_and_github_actions_configs_are_valid() -> None:
    compose_path = REPO_ROOT / "docker-compose.yml"
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    assert compose_path.exists()
    assert ci_path.exists()
    assert (REPO_ROOT / "Dockerfile.api").exists()
    assert (REPO_ROOT / "web" / "Dockerfile").exists()
    assert (REPO_ROOT / ".env.example").exists()

    compose_cfg = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    assert "api" in compose_cfg["services"]
    assert "web" in compose_cfg["services"]

    ci_cfg = yaml.safe_load(ci_path.read_text(encoding="utf-8"))
    assert "backend-pytest-and-benchmark" in ci_cfg["jobs"]
    assert "frontend-nextjs-build" in ci_cfg["jobs"]


def test_311_triage_emergency_sdci_and_wsdot_referral() -> None:
    agent = Service311TriageAgent()

    # 1. Life-safety emergency -> EMERGENCY_P0 + escalate
    em = agent.triage_request(
        Citizen311Request(
            request_id="T-01",
            location_address="400 Pine St",
            description="Strong natural gas leak smell coming from broken utility meter.",
        )
    )
    assert em.priority == "EMERGENCY_P0"
    assert em.sla_hours == 1
    assert em.requires_human_escalation is True
    assert em.citation.section_id == "SEA-311 §1.1"

    # 2. Unpermitted DADU construction -> SDCI Code Compliance
    sdci = agent.triage_request(
        Citizen311Request(
            request_id="T-02",
            location_address="4218 Bagley Ave N",
            description="Unpermitted backyard DADU framing and jackhammer construction noise at midnight.",
        )
    )
    assert sdci.assigned_department == "SDCI Code Compliance"
    assert sdci.citation.section_id == "SEA-311 §2.2"

    # 3. Interstate I-5 pothole -> WSDOT outside-city referral
    wsdot = agent.triage_request(
        Citizen311Request(
            request_id="T-03",
            location_address="I-5 Southbound at James St",
            description="Deep pothole in center lane of I-5.",
        )
    )
    assert wsdot.priority == "REFERRAL_OUTSIDE_CITY"
    assert "WSDOT" in wsdot.assigned_department


def test_pra_pii_redaction_preserves_gov_emails_and_escalates_privilege() -> None:
    assert add_business_days("2026-12-18", 5) == "2026-12-25"

    copilot = PublicRecordsCopilot()
    out = copilot.process_request(
        PublicRecordsRequest(
            request_id="PRA-T1",
            requester_name="Civic Reporter",
            request_text="Fee receipt and correspondence for permit #42.",
            received_date="2026-12-18",
            documents=[
                CandidateRecordDoc(
                    doc_id="D1",
                    title="Intake File",
                    content=(
                        "Planner: j.doe@seattle.gov | Applicant Personal Email: bob.home@gmail.com | "
                        "Personal Phone: 206-555-0199 | SSN: 111-22-3333 | Bank Acct #: 123456789012"
                    ),
                )
            ],
        )
    )
    assert out.disposition == "READY_FOR_DISCLOSURE_WITH_REDACTIONS"
    assert out.total_redactions == 4
    red_txt = out.redacted_documents[0].redacted_text
    # Official @seattle.gov email MUST remain intact; private PII MUST be scrubbed!
    assert "j.doe@seattle.gov" in red_txt
    assert "bob.home@gmail.com" not in red_txt
    assert "111-22-3333" not in red_txt
    assert "123456789012" not in red_txt
    assert "206-555-0199" not in red_txt

    # Commercial solicitation list must trigger RCW 42.56.070(8) escalation
    comm = copilot.process_request(
        PublicRecordsRequest(
            request_id="PRA-T2",
            requester_name="Roofing Sales Co",
            request_text="Mailing list of all homeowners applying for permits for commercial marketing.",
            declared_commercial_purpose=True,
        )
    )
    assert comm.disposition == "NEEDS_LEGAL_ESCALATION"
    assert comm.requires_human_escalation is True


def test_cityhall_fastapi_311_and_pra_signoff_guardrails(tmp_path: Path) -> None:
    app = create_app(
        db_path=tmp_path / "cityhall.sqlite3",
        uploads_dir=tmp_path / "up",
        auto_seed=True,
    )
    with TestClient(app) as client:
        # 1. Seeded 311 & PRA queues
        q311 = client.get("/api/cityhall/311").json()
        assert q311["summary"]["total"] == 6
        assert q311["summary"]["emergency_p0"] == 1

        qpra = client.get("/api/cityhall/pra").json()
        assert qpra["summary"]["total"] == 4
        assert qpra["summary"]["needs_legal_escalation"] == 2

        # 2. Live 311 submission & sign-off
        new311 = client.post(
            "/api/cityhall/311",
            json={
                "location_address": "1200 E Pike St",
                "description": "Illegal dumping of old sofas blocking alley storm drain.",
                "reporter_name": "Capitol Hill Resident",
            },
        )
        assert new311.status_code == 200
        tid = new311.json()["ticket"]["request_id"]
        s311 = client.post(
            f"/api/cityhall/311/{tid}/sign-off",
            json={"officer_id": "Dispatcher A. Wong", "notes": "SPU crew dispatched"},
        )
        assert s311.status_code == 200
        assert s311.json()["ticket"]["signed_off"] is True

        # 3. PRA legal-hold sign-off guardrail: empty resolution_note rejected on PRA-2026-0202!
        blocked = client.post(
            "/api/cityhall/pra/PRA-2026-0202/sign-off",
            json={"officer_id": "PDO K. Okafor", "resolution_note": ""},
        )
        assert blocked.status_code == 400

        approved = client.post(
            "/api/cityhall/pra/PRA-2026-0202/sign-off",
            json={
                "officer_id": "PDO K. Okafor",
                "resolution_note": "DOC-02A released; DOC-02B withheld under Attorney-Client Privilege RCW 5.60.060(2)(a) per ACA review.",
            },
        )
        assert approved.status_code == 200
        assert approved.json()["request"]["signed_off"] is True
