"""Phase 8 (v2.5.0) tests: San Jose CA ADU Code Pack, What-If Simulator, & MCP Server."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient

from permit_agent.api.app import create_app
from permit_agent.code_pack import get_code_pack_by_id
from permit_agent.mcp.server import PermitMCPServer
from permit_agent.precheck.simulator import PermitWhatIfSimulator, WhatIfSimulationInput

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_sanjose_ca_code_pack_and_cross_city_arbitrage() -> None:
    """Identical ADU (4.2 ft setback, 22 ft ridge) splits verdicts cleanly between Seattle WA & San Jose CA."""
    sj_pack = get_code_pack_by_id("sanjose_ca_adu_2026")
    assert sj_pack.manifest.jurisdiction == "sanjose_ca"
    assert sj_pack.manifest.rule_count == 17

    sim = PermitWhatIfSimulator()
    design = WhatIfSimulationInput(
        code_pack_id="seattle_wa_dadu_2026",
        rear_setback_ft=4.2,
        side_setback_min_ft=4.2,
        side_setback_avg_ft=5.5,
        proposed_base_height_ft=17.5,
        proposed_ridge_height_ft=22.0,
        roof_pitch_rise_per_12=5.0,
        building_separation_ft=5.5,
        pedestrian_path_width_ft=3.5,
    )

    comps = {c.code_pack_id: c for c in sim.compare_across_adu_jurisdictions(design)}
    assert "seattle_wa_dadu_2026" in comps
    assert "sanjose_ca_adu_2026" in comps

    sea_by_rule = {f.rule_id: f for f in comps["seattle_wa_dadu_2026"].findings}
    sj_by_rule = {f.rule_id: f for f in comps["sanjose_ca_adu_2026"].findings}

    # Seattle: 22 ft height PASSES (<= 37 ft) & 5.5 ft separation PASSES (>= 5.0 ft), while 4.2 ft rear setback FAILS (< 5.0 ft)
    assert sea_by_rule["HEIGHT_MAX_LIMIT"].status.value == "PASS"
    assert sea_by_rule["SETBACK_BUILDING_SEPARATION"].status.value == "PASS"
    assert sea_by_rule["SETBACK_REAR"].status.value == "FAIL"

    # San Jose: 4.2 ft rear setback PASSES (>= 4.0 ft CA standard), while 22 ft ridge (> 20.0 ft) & 5.5 ft separation (< 6.0 ft) FAIL
    assert sj_by_rule["SETBACK_REAR"].status.value == "PASS"
    assert sj_by_rule["HEIGHT_MAX_LIMIT"].status.value == "FAIL"
    assert sj_by_rule["SETBACK_BUILDING_SEPARATION"].status.value == "FAIL"


def test_sanjose_large_lot_1200_gfa_and_ca_800_sqft_coverage_preemption() -> None:
    """Verify SJMC Table 20-156 >=9,000 sq ft GFA bonus and Cal. Gov. Code 66321(b)(3) 800 sq ft preemption."""
    sim = PermitWhatIfSimulator()

    # 1. 1,120 sq ft ADU fails on 6,000 sq ft lot, passes on 9,500 sq ft lot
    small_lot = sim.simulate(
        WhatIfSimulationInput(
            code_pack_id="sanjose_ca_adu_2026",
            zoning_district="R-1-8",
            lot_area_sqft=6000.0,
            existing_house_footprint_sqft=1200.0,
            proposed_dadu_footprint_sqft=600.0,
            proposed_dadu_gfa_sqft=1120.0,
            proposed_base_height_ft=16.0,
            proposed_ridge_height_ft=19.0,
            rear_setback_ft=4.0,
            side_setback_min_ft=4.0,
        )
    )
    assert {f.rule_id: f for f in small_lot.findings}["AREA_MAX_GFA"].status.value == "FAIL"

    large_lot = sim.simulate(
        WhatIfSimulationInput(
            code_pack_id="sanjose_ca_adu_2026",
            zoning_district="R-1-8",
            lot_area_sqft=9500.0,
            existing_house_footprint_sqft=1800.0,
            proposed_dadu_footprint_sqft=700.0,
            proposed_dadu_gfa_sqft=1120.0,
            proposed_base_height_ft=16.0,
            proposed_ridge_height_ft=19.0,
            rear_setback_ft=4.0,
            side_setback_min_ft=4.0,
        )
    )
    assert {f.rule_id: f for f in large_lot.findings}["AREA_MAX_GFA"].status.value == "PASS"

    # 2. California 800 sq ft statewide exemption overrides 40% lot coverage cap (2,300 / 5,200 = 44.2%)
    exempt_750 = sim.simulate(
        WhatIfSimulationInput(
            code_pack_id="sanjose_ca_adu_2026",
            zoning_district="R-1-8",
            lot_area_sqft=5200.0,
            existing_house_footprint_sqft=1550.0,
            proposed_dadu_footprint_sqft=750.0,
            proposed_dadu_gfa_sqft=750.0,
            proposed_base_height_ft=16.0,
            proposed_ridge_height_ft=18.0,
            rear_setback_ft=4.0,
            side_setback_min_ft=4.0,
        )
    )
    cov_750 = {f.rule_id: f for f in exempt_750.findings}["COV_MAX_LOT_COVERAGE"]
    assert cov_750.status.value == "PASS"
    assert cov_750.calculation_trace["state_preemption_applied"] is True

    # An 850 sq ft ADU on the same 5,200 sq ft lot is above 800 sq ft and therefore FAILS 40% coverage
    non_exempt_850 = sim.simulate(
        WhatIfSimulationInput(
            code_pack_id="sanjose_ca_adu_2026",
            zoning_district="R-1-8",
            lot_area_sqft=5200.0,
            existing_house_footprint_sqft=1550.0,
            proposed_dadu_footprint_sqft=850.0,
            proposed_dadu_gfa_sqft=850.0,
            proposed_base_height_ft=16.0,
            proposed_ridge_height_ft=18.0,
            rear_setback_ft=4.0,
            side_setback_min_ft=4.0,
        )
    )
    cov_850 = {f.rule_id: f for f in non_exempt_850.findings}["COV_MAX_LOT_COVERAGE"]
    assert cov_850.status.value == "FAIL"


def test_precheck_api_endpoints_are_ephemeral(tmp_path: Path) -> None:
    """Ephemeral PDF pre-check and What-If endpoints do not pollute the official City Hall queue."""
    app = create_app(
        db_path=tmp_path / "test_precheck.sqlite3",
        uploads_dir=tmp_path / "uploads",
        auto_seed=False,
    )
    with TestClient(app) as client:
        r_sim = client.post(
            "/api/precheck/simulate",
            json={"code_pack_id": "sanjose_ca_adu_2026", "zoning_district": "R-1-8"},
        )
        assert r_sim.status_code == 200
        assert r_sim.json()["jurisdiction"] == "sanjose_ca"

        r_cmp = client.post(
            "/api/precheck/compare-cities",
            json={"rear_setback_ft": 4.2, "proposed_ridge_height_ft": 22.0},
        )
        assert r_cmp.status_code == 200
        assert r_cmp.json()["count"] >= 2

        sample_pdf = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1" / "cases" / "CASE-001" / "plan_set.pdf"
        with sample_pdf.open("rb") as f:
            r_pdf = client.post(
                "/api/precheck/pdf",
                data={"code_pack_id": "sanjose_ca_adu_2026"},
                files={"plan_pdf": ("plan_set.pdf", f, "application/pdf")},
            )
        assert r_pdf.status_code == 200
        assert r_pdf.json()["ephemeral"] is True

        # Official City Hall examiner queue remains completely untouched (0 stored applications)
        r_health = client.get("/api/health")
        assert r_health.json()["application_count"] == 0


def test_mcp_jsonrpc_protocol_and_stdio_subprocess() -> None:
    """Verify native MCP JSON-RPC 2.0 server (`initialize`, `tools/list`, `tools/call`) & stdio pipe."""
    mcp = PermitMCPServer()

    init_resp = mcp.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}
    )
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "building-permit-review-agent"

    # Notification without id returns None
    assert mcp.handle_jsonrpc_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    list_resp = mcp.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert list_resp is not None
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {
        "list_code_packs",
        "search_municipal_code",
        "simulate_permit_compliance",
        "compare_adu_jurisdictions",
        "review_permit_pdf",
        "triage_311_request",
        "redact_public_record_pra",
    }.issubset(tool_names)

    rag_resp = mcp.handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "search_municipal_code",
                "arguments": {
                    "code_pack_id": "sanjose_ca_adu_2026",
                    "query": "800 square feet statewide exemption lot coverage",
                    "top_k": 2,
                },
            },
        }
    )
    assert rag_resp is not None
    assert rag_resp["result"]["isError"] is False
    parsed_rag = json.loads(rag_resp["result"]["content"][0]["text"])
    assert any("66321" in r["section_id"] or "20.80.175.D" in r["section_id"] for r in parsed_rag["results"])

    # End-to-end stdio subprocess check
    stdin_lines = (
        json.dumps({"jsonrpc": "2.0", "id": 10, "method": "ping"})
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "list_code_packs", "arguments": {}},
            }
        )
        + "\n"
    )
    proc = subprocess.run(
        [sys.executable, "-m", "permit_agent.mcp.server"],
        input=stdin_lines,
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    out_lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
    assert len(out_lines) == 2
    assert out_lines[0]["id"] == 10
    packs_payload = json.loads(out_lines[1]["result"]["content"][0]["text"])
    assert packs_payload["count"] >= 4
