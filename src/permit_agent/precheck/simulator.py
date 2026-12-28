"""Deterministic Live 'What-If' Pre-Check Simulator (PRD Section 2 Secondary Persona).

Enables architects, homeowners, permit expediters, and external AI agents (via MCP)
to run instant, zero-queue pre-submission mock plan checks across any pluggable
jurisdiction Code Pack (Seattle WA DADU, Seattle WA Deck, San Jose CA ADU) and
interactively test dimensional adjustments before entering the City Hall review queue.
"""

from __future__ import annotations

import time
from typing import Optional

from pydantic import BaseModel, Field

from permit_agent.code_pack import CodePack, discover_code_packs, get_code_pack_by_id
from permit_agent.letter.generator import generate_correction_letter
from permit_agent.rag.retriever import HybridCodeRetriever
from permit_agent.rules.engine import DeterministicRuleEngine
from permit_agent.schemas import (
    ApplicationForm,
    CodeCitation,
    ComplianceFinding,
    ExtractedPlanFacts,
    ExtractionMethod,
    FactValue,
    FindingStatus,
    OverallDisposition,
    SheetType,
)


class WhatIfSimulationInput(BaseModel):
    """Interactive architectural & site parameters for pre-submission simulation."""

    code_pack_id: str = "seattle_wa_dadu_2026"
    site_address: str = "1420 Pre-Check Way"
    parcel_apn: str = "SIM-0001"
    zoning_district: Optional[str] = None
    applicant_name: str = "Architect / Homeowner Pre-Check"
    applicant_signed: bool = True

    # Completeness toggles
    include_site_plan: bool = True
    include_floor_plan: bool = True
    include_elevations: bool = True
    has_north_arrow: bool = True
    has_scale: bool = True

    # Lot & primary structure
    lot_area_sqft: float = Field(default=6000.0, gt=0.0)
    existing_house_footprint_sqft: float = Field(default=1650.0, ge=0.0)
    existing_other_structures_footprint_sqft: float = Field(default=0.0, ge=0.0)
    existing_adu_count: int = Field(default=0, ge=0)

    # Proposed Detached ADU metrics
    proposed_dadu_footprint_sqft: float = Field(default=650.0, ge=0.0)
    proposed_dadu_gfa_sqft: float = Field(default=800.0, ge=0.0)
    attached_garage_sqft: float = Field(default=0.0, ge=0.0)
    bike_storage_sqft: float = Field(default=0.0, ge=0.0)
    proposed_base_height_ft: float = Field(default=16.0, ge=0.0)
    proposed_ridge_height_ft: float = Field(default=19.5, ge=0.0)
    roof_pitch_rise_per_12: float = Field(default=5.0, ge=0.0)

    # Setbacks & access
    front_setback_ft: float = Field(default=22.0, ge=0.0)
    rear_setback_ft: float = Field(default=5.0, ge=0.0)
    side_setback_min_ft: float = Field(default=5.0, ge=0.0)
    side_setback_avg_ft: float = Field(default=7.5, ge=0.0)
    building_separation_ft: float = Field(default=6.5, ge=0.0)
    pedestrian_path_width_ft: float = Field(default=3.5, ge=0.0)
    off_street_parking_spaces_proposed: int = Field(default=0, ge=0)
    abuts_alley: bool = False
    is_garage_conversion: bool = False

    # Residential Deck metrics
    proposed_deck_area_sqft: float = Field(default=280.0, ge=0.0)
    deck_height_above_grade_in: float = Field(default=42.0, ge=0.0)
    guardrail_height_in: Optional[float] = Field(default=36.0, ge=0.0)
    baluster_spacing_in: Optional[float] = Field(default=3.5, ge=0.0)
    deck_is_covered: bool = False

    # Environmental / Historic / Grade Overlays
    eca_flag: Optional[str] = None
    exceptional_tree_conflict: bool = False
    historic_or_shoreline_overlay: Optional[str] = None
    average_grade_method_ambiguous: bool = False


class WhatIfSimulationResult(BaseModel):
    """Instant deterministic pre-check verdict with citations and draft checklist."""

    code_pack_id: str
    jurisdiction: str
    jurisdiction_name: str
    permit_type: str
    permit_type_name: str
    zoning_district: str
    overall_disposition: OverallDisposition
    readiness_score_pct: float
    status_counts: dict[str, int]
    total_rules_checked: int
    findings: list[ComplianceFinding]
    correction_letter_markdown: str
    latency_ms: float
    disclaimer: str = (
        "Applicant Self-Service Pre-Check Simulation — Not an Official City Hall "
        "Submittal or Permit Determination."
    )


class PermitWhatIfSimulator:
    """Runs deterministic compliance checks directly on interactive dimensional inputs."""

    def __init__(self, code_packs: dict[str, CodePack] | None = None) -> None:
        self.code_packs = code_packs or discover_code_packs()
        self._retrievers: dict[str, HybridCodeRetriever] = {}
        self._engines: dict[str, DeterministicRuleEngine] = {}
        for pack_id, pack in self.code_packs.items():
            if pack.manifest.permit_type == "cityhall_311_pra":
                continue
            self._retrievers[pack_id] = HybridCodeRetriever(pack)
            self._engines[pack_id] = DeterministicRuleEngine(pack)

    def register_pack(self, pack: CodePack) -> None:
        """Hot-register a newly compiled CodePack into the live What-If simulator."""
        if pack.manifest.permit_type == "cityhall_311_pra":
            return
        pid = pack.manifest.pack_id
        self.code_packs[pid] = pack
        self._retrievers[pid] = HybridCodeRetriever(pack)
        self._engines[pid] = DeterministicRuleEngine(pack)

    def simulate(self, params: WhatIfSimulationInput) -> WhatIfSimulationResult:
        t0 = time.perf_counter()
        pack_id = params.code_pack_id
        if pack_id not in self.code_packs:
            pack = get_code_pack_by_id(pack_id)
            self.code_packs[pack_id] = pack
            self._retrievers[pack_id] = HybridCodeRetriever(pack)
            self._engines[pack_id] = DeterministicRuleEngine(pack)

        pack = self.code_packs[pack_id]
        if pack.manifest.permit_type == "cityhall_311_pra":
            raise ValueError(f"Code Pack '{pack_id}' is a 311/PRA policy pack, not a building permit pack.")

        retriever = self._retrievers[pack_id]
        engine = self._engines[pack_id]

        default_zone = pack.manifest.supported_zones[0] if pack.manifest.supported_zones else "NR"
        zone = (params.zoning_district or default_zone).strip()

        form = ApplicationForm(
            application_id="PRECHECK-SIM",
            jurisdiction=pack.manifest.jurisdiction,
            permit_type=pack.manifest.permit_type,
            site_address=params.site_address,
            parcel_apn=params.parcel_apn,
            zoning_district=zone,
            applicant_name=params.applicant_name,
            applicant_signed=params.applicant_signed,
            lot_area_sqft=params.lot_area_sqft,
            existing_house_footprint_sqft=params.existing_house_footprint_sqft,
            existing_other_structures_footprint_sqft=params.existing_other_structures_footprint_sqft,
            existing_adu_count=params.existing_adu_count,
            proposed_dadu_footprint_sqft=params.proposed_dadu_footprint_sqft,
            proposed_dadu_gfa_sqft=params.proposed_dadu_gfa_sqft,
            attached_garage_sqft=params.attached_garage_sqft,
            bike_storage_sqft=params.bike_storage_sqft,
            proposed_base_height_ft=params.proposed_base_height_ft,
            proposed_ridge_height_ft=params.proposed_ridge_height_ft,
            roof_pitch_rise_per_12=params.roof_pitch_rise_per_12,
            front_setback_ft=params.front_setback_ft,
            rear_setback_ft=params.rear_setback_ft,
            side_setback_min_ft=params.side_setback_min_ft,
            side_setback_avg_ft=params.side_setback_avg_ft,
            building_separation_ft=params.building_separation_ft,
            pedestrian_path_width_ft=params.pedestrian_path_width_ft,
            off_street_parking_spaces_proposed=params.off_street_parking_spaces_proposed,
            abuts_alley=params.abuts_alley,
            is_garage_conversion=params.is_garage_conversion,
            proposed_deck_area_sqft=params.proposed_deck_area_sqft,
            deck_height_above_grade_in=params.deck_height_above_grade_in,
            guardrail_height_in=params.guardrail_height_in,
            baluster_spacing_in=params.baluster_spacing_in,
            deck_is_covered=params.deck_is_covered,
            eca_flag=params.eca_flag or None,
            exceptional_tree_conflict=params.exceptional_tree_conflict,
            historic_or_shoreline_overlay=params.historic_or_shoreline_overlay or None,
            average_grade_method_ambiguous=params.average_grade_method_ambiguous,
        )

        detected_sheets: list[SheetType] = []
        if params.include_site_plan:
            detected_sheets.append(SheetType.SITE_PLAN)
        if params.include_floor_plan:
            detected_sheets.append(SheetType.FLOOR_PLAN)
        if params.include_elevations:
            detected_sheets.append(SheetType.ELEVATIONS)

        def fv(val: object, unit: str | None = None, page: int = 1) -> FactValue:
            return FactValue(
                value=val,
                unit=unit,
                source_doc="what_if_simulator",
                source_page=page,
                bbox=[0.0, 0.0, 1.0, 1.0],
                extraction_method=ExtractionMethod.FORM_STRUCTURED,
                confidence=1.0,
                raw_text=str(val),
            )

        facts: dict[str, FactValue] = {
            "site_plan_scan_legible": fv(True),
            "has_north_arrow": fv(params.has_north_arrow),
            "has_scale": fv(params.has_scale),
            "applicant_signed": fv(params.applicant_signed),
            "zoning_district": fv(zone),
            "lot_area_sqft": fv(params.lot_area_sqft, "sqft", 1),
            "existing_house_footprint_sqft": fv(params.existing_house_footprint_sqft, "sqft", 1),
            "existing_other_structures_footprint_sqft": fv(params.existing_other_structures_footprint_sqft, "sqft", 1),
            "existing_adu_count": fv(params.existing_adu_count, "count", 1),
            "proposed_dadu_footprint_sqft": fv(params.proposed_dadu_footprint_sqft, "sqft", 1),
            "proposed_dadu_gfa_sqft": fv(params.proposed_dadu_gfa_sqft, "sqft", 2),
            "attached_garage_sqft": fv(params.attached_garage_sqft, "sqft", 2),
            "bike_storage_sqft": fv(params.bike_storage_sqft, "sqft", 2),
            "proposed_base_height_ft": fv(params.proposed_base_height_ft, "ft", 3),
            "proposed_ridge_height_ft": fv(params.proposed_ridge_height_ft, "ft", 3),
            "roof_pitch_rise_per_12": fv(params.roof_pitch_rise_per_12, "rise_per_12", 3),
            "front_setback_ft": fv(params.front_setback_ft, "ft", 1),
            "rear_setback_ft": fv(params.rear_setback_ft, "ft", 1),
            "side_setback_min_ft": fv(params.side_setback_min_ft, "ft", 1),
            "side_setback_avg_ft": fv(params.side_setback_avg_ft, "ft", 1),
            "building_separation_ft": fv(params.building_separation_ft, "ft", 1),
            "pedestrian_path_width_ft": fv(params.pedestrian_path_width_ft, "ft", 1),
            "off_street_parking_spaces_proposed": fv(params.off_street_parking_spaces_proposed, "spaces", 1),
            "abuts_alley": fv(params.abuts_alley, None, 1),
            "is_garage_conversion": fv(params.is_garage_conversion, None, 1),
            "proposed_deck_area_sqft": fv(params.proposed_deck_area_sqft, "sqft", 1),
            "deck_height_above_grade_in": fv(params.deck_height_above_grade_in, "in", 2),
            "deck_is_covered": fv(params.deck_is_covered, None, 1),
            "eca_flag": fv(params.eca_flag, None, 1),
            "exceptional_tree_conflict": fv(params.exceptional_tree_conflict, None, 1),
            "historic_or_shoreline_overlay": fv(params.historic_or_shoreline_overlay, None, 1),
            "average_grade_method_ambiguous": fv(params.average_grade_method_ambiguous, None, 3),
        }
        if params.guardrail_height_in is not None:
            facts["guardrail_height_in"] = fv(params.guardrail_height_in, "in", 2)
        if params.baluster_spacing_in is not None:
            facts["baluster_spacing_in"] = fv(params.baluster_spacing_in, "in", 2)

        plan_facts = ExtractedPlanFacts(
            application_id=form.application_id,
            jurisdiction=pack.manifest.jurisdiction,
            permit_type=pack.manifest.permit_type,
            zoning_district=zone,
            detected_sheets=detected_sheets,
            facts=facts,
            discrepancies=[],
        )

        citations_by_rule: dict[str, CodeCitation] = {}
        retrieved_ids: set[str] = set()
        for rule in pack.rules:
            sec, cit = retriever.retrieve_for_rule(rule.rule_id)
            citations_by_rule[rule.rule_id] = cit
            retrieved_ids.add(sec.section_id)

        findings = engine.evaluate_all(
            form=form,
            plan_facts=plan_facts,
            citations_by_rule=citations_by_rule,
        )
        retriever.validate_finding_citations(
            findings=findings,
            session_retrieved_section_ids=retrieved_ids,
        )

        counts = {"PASS": 0, "FAIL": 0, "ESCALATE": 0, "MISSING_INFO": 0}
        for f in findings:
            counts[f.status.value] = counts.get(f.status.value, 0) + 1

        if counts["ESCALATE"] > 0:
            disposition = OverallDisposition.NEEDS_HUMAN_JUDGMENT
        elif counts["FAIL"] > 0 or counts["MISSING_INFO"] > 0:
            disposition = OverallDisposition.CORRECTIONS_REQUIRED
        else:
            disposition = OverallDisposition.READY_FOR_VERIFICATION

        total = max(len(findings), 1)
        readiness_pct = round((counts["PASS"] / total) * 100.0, 1)

        sheet_by_page = {
            1: SheetType.SITE_PLAN,
            2: SheetType.FLOOR_PLAN,
            3: SheetType.ELEVATIONS,
        }
        letter_md = generate_correction_letter(
            form=form,
            findings=findings,
            disposition=disposition,
            sheet_by_page=sheet_by_page,
        )

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return WhatIfSimulationResult(
            code_pack_id=pack.manifest.pack_id,
            jurisdiction=pack.manifest.jurisdiction,
            jurisdiction_name=pack.manifest.jurisdiction_name,
            permit_type=pack.manifest.permit_type,
            permit_type_name=pack.manifest.permit_type_name,
            zoning_district=zone,
            overall_disposition=disposition,
            readiness_score_pct=readiness_pct,
            status_counts=counts,
            total_rules_checked=len(findings),
            findings=findings,
            correction_letter_markdown=letter_md,
            latency_ms=latency_ms,
        )

    def compare_across_adu_jurisdictions(
        self, params: WhatIfSimulationInput
    ) -> list[WhatIfSimulationResult]:
        """Compare the exact same ADU dimensional design across all Detached ADU city Code Packs."""
        results: list[WhatIfSimulationResult] = []
        for pack_id, pack in sorted(self.code_packs.items()):
            if pack.manifest.permit_type != "detached_adu":
                continue
            default_zone = pack.manifest.supported_zones[0]
            city_zone = (
                params.zoning_district
                if (params.zoning_district and params.zoning_district.upper() in [z.upper() for z in pack.manifest.supported_zones])
                else default_zone
            )
            city_input = params.model_copy(
                update={
                    "code_pack_id": pack_id,
                    "zoning_district": city_zone,
                }
            )
            results.append(self.simulate(city_input))
        return results
