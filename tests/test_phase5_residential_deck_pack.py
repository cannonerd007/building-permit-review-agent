"""Tests for the second pluggable Code Pack: Seattle Residential Decks (SDCI Tip 312)."""

from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
from fastapi.testclient import TestClient

from permit_agent.agent.orchestrator import PermitReviewOrchestrator
from permit_agent.api.app import create_app
from permit_agent.code_pack import (
    discover_code_packs,
    get_code_pack_for_permit_type,
)
from permit_agent.schemas import FindingStatus, OverallDisposition


def _make_deck_pdf(
    out_path: Path,
    *,
    lot_sqft: float = 5000.0,
    house_sqft: float = 1700.0,
    deck_sqft: float = 400.0,
    deck_height_in: float = 42.0,
    guardrail_in: float | None = 38.0,
    baluster_in: float | None = 3.5,
    front_ft: float = 20.0,
    rear_ft: float = 8.0,
    side_ft: float = 6.0,
    abuts_alley: bool = False,
    deck_covered: bool = False,
    eca_flag: str | None = None,
) -> Path:
    doc = fitz.open()

    p1 = doc.new_page(width=792, height=612)
    p1.insert_text((40, 50), "SHEET G0.1 — COVER SHEET & PERMIT APPLICATION SUMMARY")
    p1.insert_text((40, 80), "Zone: NR3")
    p1.insert_text((40, 105), f"Environmentally Critical Area (ECA): {eca_flag or 'NONE'}")
    p1.insert_text((40, 125), "Exceptional Tree Conflict: NO")
    p1.insert_text((40, 145), "Shoreline / Historic Landmark District Overlay: NONE")
    p1.insert_text((40, 175), "ELECTRONICALLY SIGNED BY: Seattle Homeowner")

    p2 = doc.new_page(width=792, height=612)
    p2.insert_text((40, 50), "SHEET A1.0 — ARCHITECTURAL SITE PLAN")
    p2.insert_text((40, 75), "NORTH ARROW")
    p2.insert_text((40, 95), "SCALE: 1\" = 10'-0\"")
    p2.insert_text((40, 115), "ZONING: NR3")
    p2.insert_text((40, 135), f"LOT AREA: {lot_sqft:.1f} SQ FT")
    p2.insert_text((40, 155), f"EXISTING HOUSE FP: {house_sqft:.1f} SQ FT")
    p2.insert_text((40, 175), f"PROPOSED DECK AREA: {deck_sqft:.1f} SQ FT")
    p2.insert_text((40, 195), f"DECK COVERED: {'YES' if deck_covered else 'NO'}")
    p2.insert_text((40, 215), f"REAR ABUTS PUBLIC ALLEY: {'YES' if abuts_alley else 'NO'}")
    p2.insert_text((40, 235), f"FRONT SETBACK: {front_ft:.1f} FT")
    p2.insert_text((40, 255), f"REAR SETBACK: {rear_ft:.1f} FT")
    p2.insert_text((40, 275), f"SIDE SETBACK MIN: {side_ft:.1f} FT")

    p3 = doc.new_page(width=792, height=612)
    p3.insert_text((40, 50), "SHEET A3.0 — EXTERIOR BUILDING ELEVATIONS (DECK SECTION)")
    p3.insert_text((40, 95), f"DECK HEIGHT ABOVE GRADE: {deck_height_in:.1f} IN")
    if guardrail_in is not None:
        p3.insert_text((40, 120), f"GUARDRAIL HEIGHT: {guardrail_in:.1f} IN")
    else:
        p3.insert_text((40, 120), "GUARDRAIL: NONE")
    if baluster_in is not None:
        p3.insert_text((40, 145), f"BALUSTER SPACING: {baluster_in:.2f} IN")

    doc.save(str(out_path))
    doc.close()
    return out_path


def test_multi_code_pack_discovery_and_deck_pack_grounding() -> None:
    packs = discover_code_packs()
    assert "seattle_wa_dadu_2026" in packs
    assert "seattle_wa_deck_2026" in packs

    deck_pack = get_code_pack_for_permit_type("residential_deck")
    assert deck_pack.manifest.pack_id == "seattle_wa_deck_2026"
    assert len(deck_pack.rules) == 12
    for r in deck_pack.rules:
        assert deck_pack.is_valid_citation(r.section_id)


def test_deck_18_30_36_thresholds_and_eca_escalation(tmp_path: Path) -> None:
    deck_pack = get_code_pack_for_permit_type("residential_deck")
    orch = PermitReviewOrchestrator(code_pack=deck_pack)

    # 1. Low 16" deck with 2 ft rear setback & no guardrail -> PASS (exempt under 18" rule!)
    p1 = _make_deck_pdf(tmp_path / "d1.pdf", deck_height_in=16.0, rear_ft=2.0, guardrail_in=None, baluster_in=None)
    r1 = orch.review_application(pdf_path=p1, application_id="DECK-001").review_output
    assert r1.overall_disposition == OverallDisposition.READY_FOR_VERIFICATION

    # 2. Mid-height 26" deck: >18" (setbacks apply), <=30" (no guardrail), <=36" (exempt from 50% lot coverage even if house+deck = 55%!)
    p2 = _make_deck_pdf(
        tmp_path / "d2.pdf",
        lot_sqft=5000.0,
        house_sqft=2300.0,
        deck_sqft=450.0,  # 55% if counted, but <= 36" is EXEMPT!
        deck_height_in=26.0,
        guardrail_in=None,
        baluster_in=None,
    )
    r2 = orch.review_application(pdf_path=p2, application_id="DECK-002").review_output
    assert r2.overall_disposition == OverallDisposition.READY_FOR_VERIFICATION

    # 3. Elevated 48" deck with short 32" guardrail & 4.5" baluster gap -> 2 safety FAILs
    p3 = _make_deck_pdf(tmp_path / "d3.pdf", deck_height_in=48.0, guardrail_in=32.0, baluster_in=4.5)
    r3 = orch.review_application(pdf_path=p3, application_id="DECK-003").review_output
    by3 = {f.rule_id: f.status for f in r3.findings}
    assert r3.overall_disposition == OverallDisposition.CORRECTIONS_REQUIRED
    assert by3["DECK_GUARDRAIL_HEIGHT"] == FindingStatus.FAIL
    assert by3["DECK_BALUSTER_SPACING"] == FindingStatus.FAIL

    # 4. Elevated 54" deck pushing coverage to 54% + 3 ft side setback -> coverage & side setback FAIL
    p4 = _make_deck_pdf(
        tmp_path / "d4.pdf",
        lot_sqft=5000.0,
        house_sqft=2200.0,
        deck_sqft=500.0,  # 2700 / 5000 = 54% > 50%
        deck_height_in=54.0,
        guardrail_in=38.0,
        baluster_in=3.5,
        side_ft=3.0,
    )
    r4 = orch.review_application(pdf_path=p4, application_id="DECK-004").review_output
    by4 = {f.rule_id: f.status for f in r4.findings}
    assert by4["DECK_LOT_COVERAGE"] == FindingStatus.FAIL
    assert by4["DECK_SETBACK_SIDE"] == FindingStatus.FAIL

    # 5. Low 16" deck inside Steep Slope ECA -> MUST ESCALATE!
    p5 = _make_deck_pdf(
        tmp_path / "d5.pdf",
        deck_height_in=16.0,
        guardrail_in=None,
        baluster_in=None,
        eca_flag="Steep Slope Erosion Hazard (>=40%)",
    )
    r5 = orch.review_application(pdf_path=p5, application_id="DECK-005").review_output
    by5 = {f.rule_id: f.status for f in r5.findings}
    assert r5.overall_disposition == OverallDisposition.NEEDS_HUMAN_JUDGMENT
    assert by5["DECK_ESC_ECA_TREES"] == FindingStatus.ESCALATE


def test_fastapi_code_packs_and_deck_upload_routing(tmp_path: Path) -> None:
    app = create_app(
        db_path=tmp_path / "multi.sqlite3",
        uploads_dir=tmp_path / "up",
        auto_seed=False,
    )
    deck_pdf = _make_deck_pdf(tmp_path / "api_deck.pdf", deck_height_in=48.0, guardrail_in=30.0, baluster_in=3.5)

    with TestClient(app) as client:
        cp = client.get("/api/code-packs").json()
        assert cp["count"] >= 2
        pack_ids = {p["pack_id"] for p in cp["code_packs"]}
        assert {"seattle_wa_dadu_2026", "seattle_wa_deck_2026"} <= pack_ids

        up = client.post(
            "/api/applications/upload",
            files={"plan_pdf": ("deck.pdf", deck_pdf.read_bytes(), "application/pdf")},
            data={
                "permit_type": "residential_deck",
                "application_id": "DECK-LIVE-01",
            },
        )
        assert up.status_code == 200
        body = up.json()
        assert body["review_output"]["permit_type"] == "residential_deck"
        assert len(body["review_output"]["findings"]) == 12
        assert body["counts"]["FAIL"] == 1  # guardrail 30" < 36"

        q = client.get("/api/applications?permit_type=residential_deck").json()
        assert len(q["applications"]) == 1
        assert q["applications"][0]["permit_type"] == "residential_deck"
