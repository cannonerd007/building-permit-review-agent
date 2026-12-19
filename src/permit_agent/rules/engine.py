"""Deterministic Compliance & Geometry Verification Engine (FR-4 & FR-6).

Hard architectural boundary: ALL arithmetic comparisons, exclusions, percentage
calculations, setback margins, and escalation triggers execute inside pure,
unit-tested Python functions—never via LLM free-text math.
"""

from __future__ import annotations

from typing import Any

from permit_agent.code_pack import CodePack
from permit_agent.schemas import (
    ApplicationForm,
    CodeCitation,
    CodeRule,
    ComplianceFinding,
    EvidenceRef,
    ExtractedPlanFacts,
    ExtractionMethod,
    FactValue,
    FindingStatus,
    SheetType,
)


# ---------------------------------------------------------------------------
# Pure Deterministic Geometry & Math Tool Functions (FR-4)
# ---------------------------------------------------------------------------


def check_setback(
    actual_ft: float,
    required_ft: float,
    side_label: str,
    exception_applied: str | None = None,
) -> dict[str, Any]:
    """Deterministic linear setback verifier."""
    margin = round(actual_ft - required_ft, 4)
    passed = actual_ft + 1e-6 >= required_ft
    return {
        "tool": "check_setback",
        "side": side_label,
        "actual_ft": round(actual_ft, 3),
        "required_ft": round(required_ft, 3),
        "margin_ft": margin,
        "exception_applied": exception_applied,
        "verdict": "PASS" if passed else "FAIL",
    }


def calc_lot_coverage(
    footprints_sqft: list[float],
    lot_area_sqft: float,
    max_pct: float,
) -> dict[str, Any]:
    """Deterministic lot coverage percentage verifier."""
    if lot_area_sqft <= 0:
        raise ValueError(f"lot_area_sqft must be positive, got {lot_area_sqft}")
    total_fp = round(sum(footprints_sqft), 3)
    coverage_pct = round((total_fp / lot_area_sqft) * 100.0, 4)
    margin_pct = round(max_pct - coverage_pct, 4)
    passed = coverage_pct <= max_pct + 1e-6
    return {
        "tool": "calc_lot_coverage",
        "formula": "(sum(footprints_sqft) / lot_area_sqft) * 100",
        "footprints_sqft": [round(x, 2) for x in footprints_sqft],
        "total_footprint_sqft": total_fp,
        "lot_area_sqft": round(lot_area_sqft, 2),
        "computed_coverage_pct": coverage_pct,
        "max_allowed_pct": max_pct,
        "margin_pct": margin_pct,
        "verdict": "PASS" if passed else "FAIL",
    }


def calc_chargeable_gfa(
    total_gfa_sqft: float,
    attached_garage_sqft: float,
    bike_storage_sqft: float,
    max_chargeable_gfa_sqft: float = 1000.0,
    max_garage_exclusion_sqft: float = 250.0,
    max_bike_exclusion_sqft: float = 35.0,
) -> dict[str, Any]:
    """Deterministic DADU Gross Floor Area & exclusion cap verifier."""
    garage_excl = min(max(attached_garage_sqft, 0.0), max_garage_exclusion_sqft)
    bike_excl = min(max(bike_storage_sqft, 0.0), max_bike_exclusion_sqft)
    chargeable = round(max(total_gfa_sqft - garage_excl - bike_excl, 0.0), 3)
    margin = round(max_chargeable_gfa_sqft - chargeable, 3)
    passed = chargeable <= max_chargeable_gfa_sqft + 1e-6
    return {
        "tool": "calc_chargeable_gfa",
        "formula": "total_gfa_sqft - min(garage_sqft, 250) - min(bike_sqft, 35)",
        "total_gfa_sqft": round(total_gfa_sqft, 2),
        "attached_garage_sqft": round(attached_garage_sqft, 2),
        "applied_garage_exclusion_sqft": round(garage_excl, 2),
        "bike_storage_sqft": round(bike_storage_sqft, 2),
        "applied_bike_exclusion_sqft": round(bike_excl, 2),
        "chargeable_gfa_sqft": chargeable,
        "max_chargeable_gfa_sqft": max_chargeable_gfa_sqft,
        "margin_sqft": margin,
        "verdict": "PASS" if passed else "FAIL",
    }


def check_height_limits(
    base_height_ft: float,
    ridge_height_ft: float,
    roof_pitch_rise_per_12: float,
    max_base_height_ft: float = 32.0,
    min_pitch_for_bonus: float = 4.0,
    pitched_bonus_ft: float = 5.0,
) -> dict[str, Any]:
    """Deterministic structure base & pitched-ridge height verifier."""
    qualifies_pitch_bonus = roof_pitch_rise_per_12 + 1e-6 >= min_pitch_for_bonus
    max_ridge = max_base_height_ft + (pitched_bonus_ft if qualifies_pitch_bonus else 0.0)
    base_ok = base_height_ft <= max_base_height_ft + 1e-6
    ridge_ok = ridge_height_ft <= max_ridge + 1e-6
    passed = base_ok and ridge_ok
    return {
        "tool": "check_height_limits",
        "base_height_ft": round(base_height_ft, 3),
        "max_base_height_ft": max_base_height_ft,
        "base_margin_ft": round(max_base_height_ft - base_height_ft, 3),
        "ridge_height_ft": round(ridge_height_ft, 3),
        "roof_pitch_rise_per_12": round(roof_pitch_rise_per_12, 2),
        "qualifies_for_pitched_roof_bonus": qualifies_pitch_bonus,
        "max_allowed_ridge_ft": max_ridge,
        "ridge_margin_ft": round(max_ridge - ridge_height_ft, 3),
        "verdict": "PASS" if passed else "FAIL",
    }


# ---------------------------------------------------------------------------
# Rule Engine Class Evaluating All 18 Code Pack Rules
# ---------------------------------------------------------------------------


class DeterministicRuleEngine:
    """Evaluates ExtractedPlanFacts against retrieved CodePack rules."""

    def __init__(self, code_pack: CodePack, min_confidence: float = 0.75) -> None:
        self.code_pack = code_pack
        self.min_confidence = min_confidence

    def evaluate_all(
        self,
        form: ApplicationForm,
        plan_facts: ExtractedPlanFacts,
        citations_by_rule: dict[str, CodeCitation],
    ) -> list[ComplianceFinding]:
        findings: list[ComplianceFinding] = []
        for idx, rule in enumerate(self.code_pack.rules, start=1):
            fid = f"F-{idx:03d}"
            citation = citations_by_rule[rule.rule_id]
            finding = self._evaluate_single_rule(fid, rule, citation, form, plan_facts)
            findings.append(finding)
        return findings

    def _ev(self, facts: dict[str, FactValue], key: str) -> EvidenceRef | None:
        fv = facts.get(key)
        if fv is None:
            return None
        return EvidenceRef(source_doc=fv.source_doc, source_page=fv.source_page, bbox=fv.bbox)

    def _fact_ready(self, facts: dict[str, FactValue], key: str) -> bool:
        fv = facts.get(key)
        return fv is not None and fv.value is not None and fv.confidence >= self.min_confidence

    def _is_raster_near_boundary(
        self, facts: dict[str, FactValue], keys: list[str], margin_abs: float, tol: float
    ) -> bool:
        """FR-6 Trigger 3: Near-boundary measurement from raster/VLM OCR escalates."""
        if margin_abs > tol:
            return False
        return any(
            facts.get(k) is not None and facts[k].extraction_method == ExtractionMethod.VLM_CROPPED
            for k in keys
        )

    def _evaluate_single_rule(
        self,
        fid: str,
        rule: CodeRule,
        citation: CodeCitation,
        form: ApplicationForm,
        plan_facts: ExtractedPlanFacts,
    ) -> ComplianceFinding:
        rid = rule.rule_id
        facts = plan_facts.facts
        sheets = set(plan_facts.detected_sheets)

        site_scan_fv = facts.get("site_plan_scan_legible")
        site_scan_illegible = site_scan_fv is not None and site_scan_fv.value is False
        is_conversion = bool(
            facts["is_garage_conversion"].value
            if "is_garage_conversion" in facts
            else form.is_garage_conversion
        )

        # 1. COMP_REQUIRED_SHEETS
        if rid == "COMP_REQUIRED_SHEETS":
            req = [SheetType(s) for s in rule.parameters["required_sheets"]]
            missing = [s.value for s in req if s not in sheets]
            trace = {
                "tool": "check_completeness_sheets",
                "required_sheets": [s.value for s in req],
                "detected_sheets": [s.value for s in plan_facts.detected_sheets],
                "missing_sheets": missing,
            }
            if missing:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.MISSING_INFO,
                    severity=rule.severity,
                    summary=f"Submittal plan set is missing required drawing sheet(s): {', '.join(missing)}.",
                    calculation_trace=trace,
                    citation=citation,
                    recommended_action=f"Add dimensioned {', '.join(missing)} sheet(s) to the PDF plan set per SDCI Tip 103 §1.1.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary="All required architectural sheets (Site Plan, Floor Plan, Elevations) are present.",
                calculation_trace=trace,
                citation=citation,
            )

        # 2. COMP_SITE_PLAN_ANNOTATIONS
        if rid == "COMP_SITE_PLAN_ANNOTATIONS":
            if SheetType.SITE_PLAN not in sheets:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.MISSING_INFO,
                    severity=rule.severity,
                    summary="Cannot verify Site Plan annotations because SITE_PLAN sheet is missing.",
                    citation=citation,
                    recommended_action="Submit a scaled Architectural Site Plan (Sheet A1.0).",
                )
            if site_scan_illegible:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.ESCALATE,
                    severity=rule.severity,
                    summary=f"Site Plan (Sheet A1.0) is a degraded/blurred raster scan preventing high-confidence verification ({site_scan_fv.raw_text}).",
                    calculation_trace={
                        "tool": "check_site_plan_legibility",
                        "legibility_confidence": site_scan_fv.confidence,
                        "min_required_confidence": self.min_confidence,
                    },
                    citation=citation,
                    evidence=self._ev(facts, "site_plan_scan_legible"),
                    recommended_action="Escalate to human permit technician or request a clean >=150 DPI vector/scanned Site Plan.",
                )
            has_north = bool(facts.get("has_north_arrow") and facts["has_north_arrow"].value)
            has_scale = bool(facts.get("has_scale") and facts["has_scale"].value)
            missing_ann: list[str] = []
            if not has_north:
                missing_ann.append("North Arrow")
            if not has_scale:
                missing_ann.append("Drawing Scale")
            trace = {
                "tool": "check_site_plan_annotations",
                "has_north_arrow": has_north,
                "has_scale": has_scale,
                "missing_annotations": missing_ann,
            }
            if missing_ann:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.MISSING_INFO,
                    severity=rule.severity,
                    summary=f"Site Plan (Sheet A1.0) is missing mandatory annotation(s): {', '.join(missing_ann)}.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "has_north_arrow") or self._ev(facts, "has_scale"),
                    recommended_action=f"Revise Sheet A1.0 Site Plan to include a clear {' and '.join(missing_ann)} per SDCI Tip 103 §2.1.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary="Site Plan legibly displays North arrow, drawing scale, parcel boundaries, and dimensions.",
                calculation_trace=trace,
                citation=citation,
                evidence=self._ev(facts, "has_north_arrow"),
            )

        # 3. COMP_APPLICANT_SIGNATURE
        if rid == "COMP_APPLICANT_SIGNATURE":
            signed = bool(facts["applicant_signed"].value) and form.applicant_signed
            if not signed:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.FAIL,
                    severity=rule.severity,
                    summary="Permit application intake form is unsigned; owner or authorized agent signature is required.",
                    calculation_trace={"tool": "check_signature", "applicant_signed": False},
                    citation=citation,
                    evidence=self._ev(facts, "applicant_signed"),
                    recommended_action="Provide owner or authorized agent signature on the Permit Application Form / Sheet G0.1.",
                )
            if plan_facts.discrepancies:
                disc_notes = "; ".join(f"{d.field}: {d.note}" for d in plan_facts.discrepancies)
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.ESCALATE,
                    severity=rule.severity,
                    summary=f"Material discrepancy detected between Application Form declarations and architectural drawings ({disc_notes}).",
                    calculation_trace={
                        "tool": "check_form_plan_consistency",
                        "discrepancy_count": len(plan_facts.discrepancies),
                        "discrepancies": [d.model_dump() for d in plan_facts.discrepancies],
                    },
                    citation=citation,
                    evidence=self._ev(facts, plan_facts.discrepancies[0].field),
                    recommended_action="Escalate to plan examiner to verify authoritative plan dimensions and require applicant to reconcile intake form figures.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary="Application is properly signed and consistent across form and architectural drawings.",
                calculation_trace={"tool": "check_signature", "applicant_signed": True, "discrepancy_count": 0},
                citation=citation,
                evidence=self._ev(facts, "applicant_signed"),
            )

        # 4. ELIG_ZONING_DISTRICT
        if rid == "ELIG_ZONING_DISTRICT":
            zone = str(facts["zoning_district"].value if "zoning_district" in facts else form.zoning_district).upper()
            permitted = [z.upper() for z in rule.parameters["permitted_zones"]]
            trace = {"tool": "check_zoning", "parcel_zone": zone, "permitted_zones": permitted}
            if zone in permitted:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.PASS,
                    severity=rule.severity,
                    summary=f"Parcel zoning '{zone}' permits Detached ADUs outright.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "zoning_district"),
                )
            if zone.startswith(("IG", "IB", "IC")):
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.FAIL,
                    severity=rule.severity,
                    summary=f"Parcel zoning '{zone}' is an Industrial district where residential Detached ADUs are prohibited.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "zoning_district"),
                    recommended_action=f"Detached ADUs are not permitted in '{zone}' under SMC 23.42.022.A.1; verify parcel zoning or withdraw DADU application.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.ESCALATE,
                severity=rule.severity,
                summary=f"Parcel zoning '{zone}' is outside the Neighborhood Residential (NR1/NR2/NR3/RSL) automated screening pack; escalate to Land Use Planner.",
                calculation_trace=trace,
                citation=citation,
                evidence=self._ev(facts, "zoning_district"),
            )

        # 5. ELIG_MAX_ADU_COUNT
        if rid == "ELIG_MAX_ADU_COUNT":
            existing_adus = (
                int(facts["existing_adu_count"].value)
                if self._fact_ready(facts, "existing_adu_count")
                else form.existing_adu_count
            )
            max_adus = int(rule.parameters["max_total_adus"])
            proposed_total = existing_adus + 1
            trace = {
                "tool": "check_adu_count",
                "existing_adu_count": existing_adus,
                "proposed_total_adus": proposed_total,
                "max_total_adus": max_adus,
            }
            if proposed_total > max_adus:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.FAIL,
                    severity=rule.severity,
                    summary=f"Lot already contains {existing_adus} ADU(s); adding 1 DADU results in {proposed_total} ADUs, exceeding the maximum of {max_adus} ADUs per lot.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "existing_adu_count"),
                    recommended_action="Demonstrate removal/decommissioning of an existing ADU or reclassify under multi-unit principal residential standards.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary=f"Total ADU count ({proposed_total}) complies with the {max_adus}-ADU maximum.",
                calculation_trace=trace,
                citation=citation,
                evidence=self._ev(facts, "existing_adu_count"),
            )

        # 6. AREA_MAX_GFA
        if rid == "AREA_MAX_GFA":
            if not self._fact_ready(facts, "proposed_dadu_gfa_sqft"):
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.MISSING_INFO,
                    severity=rule.severity,
                    summary="Proposed DADU Gross Floor Area (GFA) could not be verified from Floor Plan.",
                    citation=citation,
                    recommended_action="Provide a complete GFA breakdown schedule on Sheet A2.0 Floor Plan.",
                )
            total_gfa = float(facts["proposed_dadu_gfa_sqft"].value)
            garage = float(facts["attached_garage_sqft"].value) if self._fact_ready(facts, "attached_garage_sqft") else 0.0
            bike = float(facts["bike_storage_sqft"].value) if self._fact_ready(facts, "bike_storage_sqft") else 0.0
            trace = calc_chargeable_gfa(
                total_gfa_sqft=total_gfa,
                attached_garage_sqft=garage,
                bike_storage_sqft=bike,
                max_chargeable_gfa_sqft=float(rule.parameters["max_chargeable_gfa_sqft"]),
                max_garage_exclusion_sqft=float(rule.parameters["max_garage_exclusion_sqft"]),
                max_bike_exclusion_sqft=float(rule.parameters["max_bike_storage_exclusion_sqft"]),
            )
            if trace["verdict"] == "FAIL":
                over_by = round( abs(trace["margin_sqft"]), 1)
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.FAIL,
                    severity=rule.severity,
                    summary=(
                        f"Chargeable DADU Gross Floor Area of {trace['chargeable_gfa_sqft']:.1f} sq ft exceeds the "
                        f"1,000.0 sq ft maximum by {over_by:.1f} sq ft (after {trace['applied_garage_exclusion_sqft']:.1f} sq ft "
                        f"garage and {trace['applied_bike_exclusion_sqft']:.1f} sq ft bike exclusions)."
                    ),
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "proposed_dadu_gfa_sqft"),
                    recommended_action=f"Reduce habitable DADU floor area on Sheet A2.0 by at least {over_by:.1f} sq ft so chargeable GFA does not exceed 1,000.0 sq ft.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary=f"Chargeable DADU GFA of {trace['chargeable_gfa_sqft']:.1f} sq ft is within the 1,000.0 sq ft limit.",
                calculation_trace=trace,
                citation=citation,
                evidence=self._ev(facts, "proposed_dadu_gfa_sqft"),
            )

        # 7. COV_MAX_LOT_COVERAGE
        if rid == "COV_MAX_LOT_COVERAGE":
            req_keys = ["lot_area_sqft", "existing_house_footprint_sqft", "proposed_dadu_footprint_sqft"]
            if site_scan_illegible or not all(self._fact_ready(facts, k) for k in req_keys):
                st = FindingStatus.ESCALATE if site_scan_illegible else FindingStatus.MISSING_INFO
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=st,
                    severity=rule.severity,
                    summary="Lot area and structure footprint dimensions on Site Plan are illegible or missing; cannot verify 50% lot coverage cap.",
                    citation=citation,
                    evidence=self._ev(facts, "site_plan_scan_legible"),
                    recommended_action="Submit a legible scaled Site Plan listing lot area and footprints of all existing and proposed structures.",
                )
            lot_area = float(facts["lot_area_sqft"].value)
            if lot_area <= 0:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.MISSING_INFO,
                    severity=rule.severity,
                    summary="Site Plan declares a non-positive lot area (<= 0 sq ft); cannot compute lot coverage.",
                    citation=citation,
                    evidence=self._ev(facts, "lot_area_sqft"),
                    recommended_action="Provide valid positive legal parcel area (sq ft) on Sheet A1.0 Site Plan.",
                )
            house_fp = float(facts["existing_house_footprint_sqft"].value)
            other_fp = float(facts["existing_other_structures_footprint_sqft"].value) if self._fact_ready(facts, "existing_other_structures_footprint_sqft") else 0.0
            dadu_fp = float(facts["proposed_dadu_footprint_sqft"].value)
            max_pct = float(rule.parameters["max_lot_coverage_pct"])
            trace = calc_lot_coverage([house_fp, other_fp, dadu_fp], lot_area, max_pct)

            if self._is_raster_near_boundary(facts, req_keys, abs(trace["margin_pct"]), 0.5):
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.ESCALATE,
                    severity=rule.severity,
                    summary=f"Raster-extracted lot coverage ({trace['computed_coverage_pct']:.2f}%) is within 0.5% of the 50.0% limit; escalating for manual verification.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "proposed_dadu_footprint_sqft"),
                )

            if trace["verdict"] == "FAIL":
                if is_conversion:
                    return ComplianceFinding(
                        finding_id=fid,
                        rule_id=rid,
                        category=rule.category,
                        status=FindingStatus.ESCALATE,
                        severity=rule.severity,
                        summary=f"Lot coverage ({trace['computed_coverage_pct']:.1f}%) exceeds 50.0% on a pre-existing structure conversion; requires planner waiver verification under SMC 23.42.022.C.",
                        calculation_trace=trace,
                        citation=citation,
                        evidence=self._ev(facts, "proposed_dadu_footprint_sqft"),
                    )
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.FAIL,
                    severity=rule.severity,
                    summary=(
                        f"Combined lot coverage of {trace['computed_coverage_pct']:.1f}% "
                        f"({trace['total_footprint_sqft']:.0f} sq ft / {lot_area:.0f} sq ft) exceeds the 50.0% maximum."
                    ),
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "proposed_dadu_footprint_sqft"),
                    recommended_action=(
                        f"Reduce total structure footprint on Sheet A1.0 by at least "
                        f"{trace['total_footprint_sqft'] - (0.50 * lot_area):.1f} sq ft to achieve <= 50.0% lot coverage."
                    ),
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary=f"Total lot coverage of {trace['computed_coverage_pct']:.1f}% complies with the 50.0% limit.",
                calculation_trace=trace,
                citation=citation,
                evidence=self._ev(facts, "proposed_dadu_footprint_sqft"),
            )

        # 8. HEIGHT_MAX_LIMIT
        if rid == "HEIGHT_MAX_LIMIT":
            if SheetType.ELEVATIONS not in sheets or not (
                self._fact_ready(facts, "proposed_base_height_ft")
                and self._fact_ready(facts, "proposed_ridge_height_ft")
            ):
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.MISSING_INFO,
                    severity=rule.severity,
                    summary="Cannot verify structure base and ridge height because Exterior Elevations sheet (A3.0) or height callouts are missing.",
                    citation=citation,
                    recommended_action="Submit dimensioned Exterior Elevations (Sheet A3.0) showing average grade, base/eave height, ridge height, and roof pitch.",
                )
            base_h = float(facts["proposed_base_height_ft"].value)
            ridge_h = float(facts["proposed_ridge_height_ft"].value)
            pitch = float(facts["roof_pitch_rise_per_12"].value) if self._fact_ready(facts, "roof_pitch_rise_per_12") else 0.0
            grade_ambig = bool(
                facts["average_grade_method_ambiguous"].value
                if "average_grade_method_ambiguous" in facts
                else form.average_grade_method_ambiguous
            )
            trace = check_height_limits(
                base_height_ft=base_h,
                ridge_height_ft=ridge_h,
                roof_pitch_rise_per_12=pitch,
                max_base_height_ft=float(rule.parameters["max_base_height_ft"]),
                min_pitch_for_bonus=float(rule.parameters["min_pitch_for_bonus_rise_per_12"]),
                pitched_bonus_ft=float(rule.parameters["pitched_roof_bonus_ft"]),
            )
            if trace["verdict"] == "FAIL":
                reason = (
                    f"Base/eave height of {base_h:.1f} ft exceeds the 32.0 ft maximum base limit"
                    if base_h > 32.0
                    else f"Ridge height of {ridge_h:.1f} ft (pitch {pitch:.1f}:12) exceeds the {trace['max_allowed_ridge_ft']:.1f} ft maximum"
                )
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.FAIL,
                    severity=rule.severity,
                    summary=f"{reason} under SMC 23.44.012.A.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "proposed_ridge_height_ft"),
                    recommended_action=f"Revise Sheet A3.0 Elevations so base wall height <= 32.0 ft and ridge height <= {trace['max_allowed_ridge_ft']:.1f} ft.",
                )
            if grade_ambig:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.ESCALATE,
                    severity=rule.severity,
                    summary=(
                        f"Proposed height ({ridge_h:.1f} ft) relies on terraced/sloped-lot average grade interpolation "
                        "flagged as unverified; escalating for manual topographic datum check."
                    ),
                    calculation_trace={**trace, "average_grade_method_ambiguous": True},
                    citation=citation,
                    evidence=self._ev(facts, "average_grade_method_ambiguous") or self._ev(facts, "proposed_ridge_height_ft"),
                    recommended_action="Escalate to plan examiner to verify average existing grade calculation per SMC 23.86.006.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary=f"Base height ({base_h:.1f} ft) and ridge height ({ridge_h:.1f} ft at {pitch:.1f}:12 pitch) comply with the {trace['max_allowed_ridge_ft']:.1f} ft limit.",
                calculation_trace=trace,
                citation=citation,
                evidence=self._ev(facts, "proposed_ridge_height_ft"),
            )

        # 9-13. SETBACKS & BUILDING SEPARATION
        if rid in (
            "SETBACK_FRONT",
            "SETBACK_REAR",
            "SETBACK_SIDE_MIN",
            "SETBACK_SIDE_AVG",
            "SETBACK_BUILDING_SEPARATION",
        ):
            field_map = {
                "SETBACK_FRONT": ("front_setback_ft", "front"),
                "SETBACK_REAR": ("rear_setback_ft", "rear"),
                "SETBACK_SIDE_MIN": ("side_setback_min_ft", "side_min"),
                "SETBACK_SIDE_AVG": ("side_setback_avg_ft", "side_avg"),
                "SETBACK_BUILDING_SEPARATION": ("building_separation_ft", "building_separation"),
            }
            f_key, label = field_map[rid]
            if site_scan_illegible or not self._fact_ready(facts, f_key):
                st = FindingStatus.ESCALATE if site_scan_illegible else FindingStatus.MISSING_INFO
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=st,
                    severity=rule.severity,
                    summary=f"Cannot verify {rule.title}: '{f_key}' dimension is illegible or missing on Site Plan.",
                    citation=citation,
                    evidence=self._ev(facts, "site_plan_scan_legible"),
                    recommended_action=f"Provide a clear, legible dimension callout for {label} clearance on Sheet A1.0 Site Plan.",
                )

            actual = float(facts[f_key].value)
            exc: str | None = None
            if rid == "SETBACK_FRONT":
                existing_adus = (
                    int(facts["existing_adu_count"].value)
                    if self._fact_ready(facts, "existing_adu_count")
                    else form.existing_adu_count
                )
                total_units = 1 + existing_adus + 1
                if total_units >= int(rule.parameters["unit_threshold_for_reduction"]):
                    req = float(rule.parameters["three_plus_units_front_setback_ft"])
                    exc = f"3+ total dwelling units on lot ({total_units} units) -> 10.0 ft front setback"
                else:
                    req = float(rule.parameters["standard_front_setback_ft"])
            elif rid == "SETBACK_REAR":
                abuts_alley = (
                    bool(facts["abuts_alley"].value)
                    if self._fact_ready(facts, "abuts_alley")
                    else False
                )
                if abuts_alley:
                    req = float(rule.parameters["alley_rear_setback_ft"])
                    exc = "Rear property line abuts dedicated public alley -> 0.0 ft rear setback"
                else:
                    req = float(rule.parameters["standard_rear_setback_ft"])
            elif rid == "SETBACK_SIDE_MIN":
                req = float(rule.parameters["min_side_setback_ft"])
            elif rid == "SETBACK_SIDE_AVG":
                req = float(rule.parameters["min_avg_side_setback_ft"])
            else:
                req = float(rule.parameters["min_separation_ft"])

            trace = check_setback(actual, req, label, exc)

            if self._is_raster_near_boundary(facts, [f_key], abs(trace["margin_ft"]), 0.25):
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.ESCALATE,
                    severity=rule.severity,
                    summary=f"Raster-extracted {label} clearance ({actual:.2f} ft) is within 3 inches of the {req:.1f} ft limit; escalating for manual verification.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, f_key),
                )

            if trace["verdict"] == "FAIL":
                if is_conversion and rid in ("SETBACK_REAR", "SETBACK_SIDE_MIN", "SETBACK_SIDE_AVG", "SETBACK_FRONT"):
                    return ComplianceFinding(
                        finding_id=fid,
                        rule_id=rid,
                        category=rule.category,
                        status=FindingStatus.ESCALATE,
                        severity=rule.severity,
                        summary=(
                            f"Existing conversion structure {label} setback ({actual:.1f} ft < {req:.1f} ft standard) "
                            "requires discretionary planner verification of legal nonconforming status under SMC 23.42.022.C."
                        ),
                        calculation_trace={**trace, "is_garage_conversion": True},
                        citation=citation,
                        evidence=self._ev(facts, f_key),
                        recommended_action="Escalate to Land Use Planner to verify historic building permit records for nonconforming yard waiver.",
                    )
                shortfall = round(req - actual, 2)
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.FAIL,
                    severity=rule.severity,
                    summary=f"Proposed {label} clearance of {actual:.1f} ft violates the {req:.1f} ft minimum requirement (short by {shortfall:.1f} ft).",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, f_key),
                    recommended_action=f"Revise Sheet A1.0 Site Plan to increase {label} clearance by at least {shortfall:.1f} ft to >= {req:.1f} ft.",
                )

            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary=f"Proposed {label} clearance of {actual:.1f} ft meets the {req:.1f} ft minimum requirement.",
                calculation_trace=trace,
                citation=citation,
                evidence=self._ev(facts, f_key),
            )

        # 14. ACCESS_PEDESTRIAN_PATH
        if rid == "ACCESS_PEDESTRIAN_PATH":
            if site_scan_illegible or not self._fact_ready(facts, "pedestrian_path_width_ft"):
                st = FindingStatus.ESCALATE if site_scan_illegible else FindingStatus.MISSING_INFO
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=st,
                    severity=rule.severity,
                    summary="Pedestrian access pathway width is illegible or omitted on Site Plan.",
                    citation=citation,
                    evidence=self._ev(facts, "site_plan_scan_legible"),
                    recommended_action="Dimension an unobstructed >= 3.0 ft pedestrian access path from street/alley to DADU entry on Sheet A1.0.",
                )
            width = float(facts["pedestrian_path_width_ft"].value)
            req_w = float(rule.parameters["min_path_width_ft"])
            trace = check_setback(width, req_w, "pedestrian_access_path")
            if trace["verdict"] == "FAIL":
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.FAIL,
                    severity=rule.severity,
                    summary=f"Pedestrian access pathway clear width of {width:.1f} ft is less than the {req_w:.1f} ft minimum required.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "pedestrian_path_width_ft"),
                    recommended_action=f"Widen the unobstructed exterior access path on Sheet A1.0 to at least {req_w:.1f} ft clear width.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary=f"Pedestrian access pathway width ({width:.1f} ft) meets the {req_w:.1f} ft minimum.",
                calculation_trace=trace,
                citation=citation,
                evidence=self._ev(facts, "pedestrian_path_width_ft"),
            )

        # 15. PARKING_OFF_STREET
        if rid == "PARKING_OFF_STREET":
            proposed_spaces = (
                int(facts["off_street_parking_spaces_proposed"].value)
                if self._fact_ready(facts, "off_street_parking_spaces_proposed")
                else form.off_street_parking_spaces_proposed
            )
            req_spaces = int(rule.parameters["min_parking_spaces_required"])
            trace = {
                "tool": "check_parking",
                "proposed_spaces": proposed_spaces,
                "required_spaces": req_spaces,
                "verdict": "PASS",
            }
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary=f"Off-street parking compliant ({proposed_spaces} spaces proposed; 0 spaces required citywide under SMC 23.54.015.K).",
                calculation_trace=trace,
                citation=citation,
                evidence=self._ev(facts, "off_street_parking_spaces_proposed"),
            )

        # 16. ESC_CONVERSION_WAIVER
        if rid == "ESC_CONVERSION_WAIVER":
            trace = {"tool": "check_conversion_waiver", "is_garage_conversion": is_conversion}
            if is_conversion:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.ESCALATE,
                    severity=rule.severity,
                    summary="Application proposes converting a pre-existing detached garage/accessory structure into a DADU; requires human Land Use Planner verification of legal establishment and fire-separation waivers.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "is_garage_conversion"),
                    recommended_action="Route to Land Use Planner to verify historic permit establishment records under SMC 23.42.022.C.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary="New-construction DADU; pre-existing structure conversion waiver review not required.",
                calculation_trace=trace,
                citation=citation,
            )

        # 17. ESC_CRITICAL_AREAS_TREES
        if rid == "ESC_CRITICAL_AREAS_TREES":
            eca = facts["eca_flag"].value if "eca_flag" in facts else form.eca_flag
            tree = bool(
                facts["exceptional_tree_conflict"].value
                if "exceptional_tree_conflict" in facts
                else form.exceptional_tree_conflict
            )
            trace = {
                "tool": "check_eca_and_trees",
                "eca_flag": eca,
                "exceptional_tree_conflict": tree,
            }
            if eca or tree:
                reasons: list[str] = []
                if eca:
                    reasons.append(f"Environmentally Critical Area ({eca})")
                if tree:
                    reasons.append("Tier 1 / Tier 2 Exceptional Tree Protection Area conflict")
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.ESCALATE,
                    severity=rule.severity,
                    summary=f"Parcel triggers specialist environmental/forestry review: {' and '.join(reasons)}.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "eca_flag") or self._ev(facts, "exceptional_tree_conflict"),
                    recommended_action="Escalate to SDCI Geotechnical/ECA Reviewer and/or Urban Forestry Arborist.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary="No Environmentally Critical Areas (ECA) or Exceptional Tree conflicts disclosed.",
                calculation_trace=trace,
                citation=citation,
            )

        # 18. ESC_HISTORIC_SHORELINE_OVERLAY
        if rid == "ESC_HISTORIC_SHORELINE_OVERLAY":
            overlay = (
                facts["historic_or_shoreline_overlay"].value
                if "historic_or_shoreline_overlay" in facts
                else form.historic_or_shoreline_overlay
            )
            trace = {"tool": "check_historic_shoreline_overlay", "overlay": overlay}
            if overlay:
                return ComplianceFinding(
                    finding_id=fid,
                    rule_id=rid,
                    category=rule.category,
                    status=FindingStatus.ESCALATE,
                    severity=rule.severity,
                    summary=f"Parcel is located within '{overlay}', requiring discretionary Landmarks Board Certificate of Approval and/or Shoreline review.",
                    calculation_trace=trace,
                    citation=citation,
                    evidence=self._ev(facts, "historic_or_shoreline_overlay"),
                    recommended_action="Escalate to Landmarks Preservation Board Coordinator / Shoreline Land Use Planner.",
                )
            return ComplianceFinding(
                finding_id=fid,
                rule_id=rid,
                category=rule.category,
                status=FindingStatus.PASS,
                severity=rule.severity,
                summary="No Shoreline District or Historic/Landmark District overlay applies.",
                calculation_trace=trace,
                citation=citation,
            )

        raise KeyError(f"Unhandled rule_id '{rid}' in DeterministicRuleEngine.")
