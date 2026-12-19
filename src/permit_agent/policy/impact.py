"""Counterfactual Municipal Ordinance Amendment Impact Simulator.

Allows Planning Directors, City Council analysts, and Code Maintainers (PRD Section 2
Admin Persona) to test proposed zoning or building-code parameter amendments—such as
reducing rear yard setbacks from 5.0 ft to 4.0 ft, raising max ADU floor area from
1,000 to 1,200 sq ft, or tightening lot coverage from 50% to 45%—against the entire
portfolio of submitted permit applications in < 50 ms without mutating live rules.
"""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field

from permit_agent.code_pack import CodePack
from permit_agent.rag.retriever import HybridCodeRetriever
from permit_agent.rules.engine import DeterministicRuleEngine
from permit_agent.schemas import (
    ApplicationForm,
    CodeCitation,
    CodeRule,
    Discrepancy,
    ExtractedPlanFacts,
    ExtractionMethod,
    FactValue,
    FindingStatus,
    OverallDisposition,
    ReviewOutput,
    SheetType,
)


class RuleVerdictTransition(BaseModel):
    application_id: str
    site_address: str
    rule_id: str
    section_id: str
    baseline_status: FindingStatus
    amended_status: FindingStatus
    direction: str  # "RELAXED_TO_PASS", "TIGHTENED_TO_FAIL", "OTHER_SHIFT"
    baseline_summary: str
    amended_summary: str


class ApplicationDispositionShift(BaseModel):
    application_id: str
    site_address: str
    baseline_disposition: OverallDisposition
    amended_disposition: OverallDisposition


class OrdinanceImpactReport(BaseModel):
    code_pack_id: str
    jurisdiction_name: str
    permit_type_name: str
    parameter_overrides: dict[str, dict[str, Any]]
    applications_evaluated: int
    baseline_ready_count: int
    amended_ready_count: int
    net_newly_compliant_applications: int
    baseline_total_fail_findings: int
    amended_total_fail_findings: int
    net_fail_findings_delta: int
    estimated_review_cycles_saved: int
    estimated_examiner_hours_saved: float
    disposition_shifts: list[ApplicationDispositionShift] = Field(default_factory=list)
    rule_transitions: list[RuleVerdictTransition] = Field(default_factory=list)
    latency_ms: float


class OrdinanceImpactSimulator:
    """Evaluates proposed Code Pack parameter amendments across stored permit applications."""

    def simulate_amendment(
        self,
        base_pack: CodePack,
        parameter_overrides: dict[str, dict[str, Any]],
        portfolio_records: list[dict[str, Any]],
    ) -> OrdinanceImpactReport:
        t0 = time.perf_counter()

        # Validate that every overridden rule_id exists in base_pack
        amended_rules: list[CodeRule] = []
        for rule in base_pack.rules:
            if rule.rule_id in parameter_overrides:
                merged_params = {**rule.parameters, **parameter_overrides[rule.rule_id]}
                amended_rules.append(rule.model_copy(update={"parameters": merged_params}))
            else:
                amended_rules.append(rule)

        unknown_rules = set(parameter_overrides.keys()) - set(base_pack.rules_by_id.keys())
        if unknown_rules:
            raise KeyError(
                f"Unknown rule_id(s) {sorted(unknown_rules)} for Code Pack '{base_pack.manifest.pack_id}'."
            )

        amended_pack = CodePack(
            root_dir=base_pack.root_dir,
            manifest=base_pack.manifest,
            rules=amended_rules,
            sections=base_pack.sections,
        )

        retriever = HybridCodeRetriever(amended_pack)
        citations_by_rule: dict[str, CodeCitation] = {}
        for r in amended_pack.rules:
            _, cit = retriever.retrieve_for_rule(r.rule_id)
            citations_by_rule[r.rule_id] = cit

        base_engine = DeterministicRuleEngine(base_pack)
        amended_engine = DeterministicRuleEngine(amended_pack)

        evaluated = 0
        base_ready = 0
        amended_ready = 0
        base_fails = 0
        amended_fails = 0
        disp_shifts: list[ApplicationDispositionShift] = []
        transitions: list[RuleVerdictTransition] = []

        for rec in portfolio_records:
            ro_raw = rec["review_output"]
            if (
                ro_raw.get("jurisdiction") != base_pack.manifest.jurisdiction
                or ro_raw.get("permit_type") != base_pack.manifest.permit_type
            ):
                continue

            evaluated += 1
            form = ApplicationForm.model_validate(rec["form"])
            ro = ReviewOutput.model_validate(ro_raw)
            plan_facts = self._reconstruct_plan_facts(
                form=form,
                ro=ro,
                sheets_raw=rec.get("sheets", []),
                discrepancies_raw=rec.get("discrepancies", []),
            )

            b_findings = base_engine.evaluate_all(
                form=form,
                plan_facts=plan_facts,
                citations_by_rule=citations_by_rule,
            )
            a_findings = amended_engine.evaluate_all(
                form=form,
                plan_facts=plan_facts,
                citations_by_rule=citations_by_rule,
            )

            b_disp = self._compute_disposition(b_findings)
            a_disp = self._compute_disposition(a_findings)

            if b_disp == OverallDisposition.READY_FOR_VERIFICATION:
                base_ready += 1
            if a_disp == OverallDisposition.READY_FOR_VERIFICATION:
                amended_ready += 1

            base_fails += sum(1 for f in b_findings if f.status == FindingStatus.FAIL)
            amended_fails += sum(1 for f in a_findings if f.status == FindingStatus.FAIL)

            if b_disp != a_disp:
                disp_shifts.append(
                    ApplicationDispositionShift(
                        application_id=form.application_id,
                        site_address=form.site_address,
                        baseline_disposition=b_disp,
                        amended_disposition=a_disp,
                    )
                )

            for bf, af in zip(b_findings, a_findings):
                if bf.status != af.status:
                    if bf.status == FindingStatus.FAIL and af.status == FindingStatus.PASS:
                        direction = "RELAXED_TO_PASS"
                    elif bf.status == FindingStatus.PASS and af.status == FindingStatus.FAIL:
                        direction = "TIGHTENED_TO_FAIL"
                    else:
                        direction = "OTHER_SHIFT"
                    transitions.append(
                        RuleVerdictTransition(
                            application_id=form.application_id,
                            site_address=form.site_address,
                            rule_id=bf.rule_id,
                            section_id=bf.citation.section_id,
                            baseline_status=bf.status,
                            amended_status=af.status,
                            direction=direction,
                            baseline_summary=bf.summary,
                            amended_summary=af.summary,
                        )
                    )

        net_new_ready = amended_ready - base_ready
        net_fail_delta = amended_fails - base_fails
        cycles_saved = max(0, net_new_ready)
        hours_saved = round(max(0.0, -net_fail_delta * 0.45), 1)

        return OrdinanceImpactReport(
            code_pack_id=base_pack.manifest.pack_id,
            jurisdiction_name=base_pack.manifest.jurisdiction_name,
            permit_type_name=base_pack.manifest.permit_type_name,
            parameter_overrides=parameter_overrides,
            applications_evaluated=evaluated,
            baseline_ready_count=base_ready,
            amended_ready_count=amended_ready,
            net_newly_compliant_applications=net_new_ready,
            baseline_total_fail_findings=base_fails,
            amended_total_fail_findings=amended_fails,
            net_fail_findings_delta=net_fail_delta,
            estimated_review_cycles_saved=cycles_saved,
            estimated_examiner_hours_saved=hours_saved,
            disposition_shifts=disp_shifts,
            rule_transitions=transitions,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    @staticmethod
    def _compute_disposition(findings: list[Any]) -> OverallDisposition:
        if any(f.status == FindingStatus.ESCALATE for f in findings):
            return OverallDisposition.NEEDS_HUMAN_JUDGMENT
        if any(f.status in (FindingStatus.FAIL, FindingStatus.MISSING_INFO) for f in findings):
            return OverallDisposition.CORRECTIONS_REQUIRED
        return OverallDisposition.READY_FOR_VERIFICATION

    @staticmethod
    def _reconstruct_plan_facts(
        form: ApplicationForm,
        ro: ReviewOutput,
        sheets_raw: list[dict[str, Any]],
        discrepancies_raw: list[dict[str, Any]],
    ) -> ExtractedPlanFacts:
        detected_sheets: list[SheetType] = []
        is_raster_illegible = False
        for s in sheets_raw:
            st = s.get("sheet_type")
            if st and st in SheetType._value2member_map_:
                detected_sheets.append(SheetType(st))
            if st == "SITE_PLAN" and s.get("is_raster_only") and (s.get("effective_dpi") or 300) < 100:
                is_raster_illegible = True

        # Preserve completeness status from stored findings so counterfactual math reflects real extraction state
        existing_by_rule = {f.rule_id: f for f in ro.findings}
        ann_finding = existing_by_rule.get("COMP_SITE_PLAN_ANNOTATIONS") or existing_by_rule.get(
            "DECK_COMP_SITE_ANNOTATIONS"
        )
        ann_missing = ann_finding is not None and ann_finding.status == FindingStatus.MISSING_INFO
        if ann_finding is not None and ann_finding.status == FindingStatus.ESCALATE:
            is_raster_illegible = True

        def mk_fv(val: Any) -> FactValue:
            return FactValue(
                value=val,
                source_doc="portfolio_store",
                source_page=1,
                bbox=[0.0, 0.0, 1.0, 1.0],
                extraction_method=ExtractionMethod.VECTOR_TEXT,
                confidence=0.95 if val is not None else 0.0,
                raw_text=str(val) if val is not None else None,
            )

        facts: dict[str, FactValue] = {
            "site_plan_scan_legible": mk_fv(not is_raster_illegible),
            "has_north_arrow": mk_fv(not ann_missing),
            "has_scale": mk_fv(not ann_missing),
            "applicant_signed": mk_fv(form.applicant_signed),
        }
        for k, v in ro.extracted_facts.items():
            if v is not None:
                facts[k] = mk_fv(v)

        discrepancies = [Discrepancy.model_validate(d) for d in discrepancies_raw]
        return ExtractedPlanFacts(
            application_id=form.application_id,
            jurisdiction=form.jurisdiction,
            permit_type=form.permit_type,
            zoning_district=form.zoning_district,
            detected_sheets=detected_sheets,
            facts=facts,
            discrepancies=discrepancies,
        )
