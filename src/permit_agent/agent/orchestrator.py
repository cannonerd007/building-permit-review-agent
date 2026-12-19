"""Stateful Plan-Act-Observe Agent Orchestrator (FR-5 & FR-8).

Executes a bounded, auditable state machine over an incoming permit package:
  1. PLAN                        -> Build verification checklist from CodePack
  2. ACT_EXTRACT_PASS1           -> Classify PDF sheets & extract vector text + bboxes
  3. OBSERVE_EXTRACTION          -> Detect missing/low-confidence facts or raster scans
  4. ACT_REINSPECT_ZOOMED_CROPS  -> (Conditional) 300-DPI zoomed crop inspection
  5. ACT_RETRIEVE_CODE           -> Hybrid BM25 + Vector RRF code retrieval
  6. ACT_VERIFY_COMPLIANCE       -> Deterministic Python math/rule engine + Citation Gate
  7. SYNTHESIZE_OUTPUT           -> Triage disposition, draft Correction Letter & Audit Log
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from permit_agent.code_pack import CodePack, get_default_code_pack_dir
from permit_agent.extraction.extractor import (
    ELEVATION_REQUIRED_FIELDS,
    SITE_PLAN_REQUIRED_FIELDS,
    ExtractionBundle,
    HybridPlanExtractor,
)
from permit_agent.extraction.vlm_inspector import VisionInspector
from permit_agent.gis.seattle_gis import GISParcelRecord, SeattleGISClient
from permit_agent.letter.generator import (
    generate_correction_letter,
    generate_examiner_triage_memo,
)
from permit_agent.rag.retriever import HybridCodeRetriever
from permit_agent.rules.engine import DeterministicRuleEngine
from permit_agent.schemas import (
    ApplicationForm,
    CodeCitation,
    FindingStatus,
    OverallDisposition,
    ReviewOutput,
    SheetType,
)


@dataclass
class AuditEvent:
    step_number: int
    state: str
    tool_name: str
    timestamp_utc: str
    duration_ms: float
    summary: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentRunArtifact:
    """Complete output of a single PermitReviewOrchestrator execution."""

    review_output: ReviewOutput
    extraction_bundle: ExtractionBundle
    examiner_triage_memo_markdown: str
    code_pack_version: str
    audit_trail: list[AuditEvent] = field(default_factory=list)

    def audit_dict(self) -> dict[str, Any]:
        return {
            "application_id": self.review_output.application_id,
            "code_pack_version": self.code_pack_version,
            "overall_disposition": self.review_output.overall_disposition.value,
            "latency_seconds": self.review_output.latency_seconds,
            "step_count": len(self.audit_trail),
            "events": [asdict(e) for e in self.audit_trail],
        }


class PermitReviewOrchestrator:
    """Bounded Plan-Act-Observe agent orchestrating extraction, RAG, rules, and letter drafting."""

    def __init__(
        self,
        code_pack: CodePack | None = None,
        vision_inspector: VisionInspector | None = None,
        gis_client: SeattleGISClient | None = None,
        max_steps: int = 12,
        reinspection_confidence_threshold: float = 0.80,
    ) -> None:
        self.code_pack = code_pack or CodePack.load(get_default_code_pack_dir())
        self.extractor = HybridPlanExtractor(vision_inspector=vision_inspector)
        self.retriever = HybridCodeRetriever(self.code_pack)
        self.rule_engine = DeterministicRuleEngine(self.code_pack)
        self.gis_client = gis_client
        self.max_steps = max_steps
        self.reinspect_threshold = reinspection_confidence_threshold

    def review_application(
        self,
        pdf_path: str | Path,
        form: ApplicationForm | None = None,
        gis_record: GISParcelRecord | None = None,
        site_address: str | None = None,
        parcel_apn: str | None = None,
        applicant_name: str | None = None,
        application_id: str | None = None,
        lookup_live_gis: bool = False,
    ) -> AgentRunArtifact:
        run_t0 = time.perf_counter()
        path = Path(pdf_path)
        audit: list[AuditEvent] = []
        step_no = 0

        def record_step(
            state: str,
            tool: str,
            t_start: float,
            summary: str,
            details: dict[str, Any],
        ) -> None:
            nonlocal step_no
            step_no += 1
            if step_no > self.max_steps:
                raise RuntimeError(f"Agent exceeded max_steps={self.max_steps}")
            audit.append(
                AuditEvent(
                    step_number=step_no,
                    state=state,
                    tool_name=tool,
                    timestamp_utc=datetime.now(timezone.utc).isoformat(),
                    duration_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                    summary=summary,
                    details=details,
                )
            )

        # ------------------------------------------------------------------
        # STEP 0 (Optional): LIVE SEATTLE GIS PARCEL & OVERLAY LOOKUP
        # ------------------------------------------------------------------
        if (
            gis_record is None
            and lookup_live_gis
            and self.code_pack.manifest.jurisdiction == "seattle_wa"
            and (site_address or parcel_apn or form)
        ):
            t_gis = time.perf_counter()
            client = self.gis_client or SeattleGISClient()
            q_addr = site_address or (form.site_address if form else None)
            q_apn = parcel_apn or (form.parcel_apn if form else None)
            try:
                gis_record = client.lookup_parcel(address=q_addr, parcel_apn=q_apn)
                gis_summary = (
                    f"Resolved Seattle GIS parcel APN {gis_record.parcel_apn} "
                    f"({gis_record.site_address}, zone={gis_record.zoning_district}, "
                    f"lot={gis_record.lot_area_sqft:.0f} sqft, ECA={gis_record.eca_flag or 'NONE'})."
                    if gis_record
                    else f"No matching Seattle GIS parcel found for address='{q_addr}', apn='{q_apn}'."
                )
            except Exception as exc:
                gis_summary = f"Seattle GIS live query unavailable ({exc}); proceeding with PDF/form facts."
            record_step(
                state="ACT_GIS_PARCEL_LOOKUP",
                tool="SeattleGISClient.lookup_parcel",
                t_start=t_gis,
                summary=gis_summary,
                details=gis_record.model_dump() if gis_record else {"address": q_addr, "apn": q_apn},
            )

        # ------------------------------------------------------------------
        # STEP 1: PLAN
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        planned_rule_ids = [r.rule_id for r in self.code_pack.rules]
        plan_zone = (
            form.zoning_district
            if form
            else (gis_record.zoning_district if gis_record else "AUTO_DETECT")
        )
        record_step(
            state="PLAN",
            tool="build_verification_plan",
            t_start=t0,
            summary=(
                f"Planned {len(planned_rule_ids)} code checks for detached_adu "
                f"in zone '{plan_zone}' ({self.code_pack.manifest.pack_id} v{self.code_pack.manifest.version})."
            ),
            details={
                "code_pack_id": self.code_pack.manifest.pack_id,
                "code_pack_version": self.code_pack.manifest.version,
                "planned_rules": planned_rule_ids,
                "pdf_only_intake": form is None,
                "gis_enriched": gis_record is not None,
            },
        )

        # ------------------------------------------------------------------
        # STEP 2: ACT — SHEET CLASSIFICATION & PASS-1 VECTOR EXTRACTION
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        bundle = self.extractor.extract_pass1_vector(
            path,
            form=form,
            gis_record=gis_record,
            application_id=application_id,
        )
        if form is None:
            form = self._synthesize_form_from_bundle(
                bundle=bundle,
                gis_record=gis_record,
                site_address=site_address,
                parcel_apn=parcel_apn,
                applicant_name=applicant_name,
                application_id=application_id or bundle.plan_facts.application_id,
            )
        record_step(
            state="ACT_EXTRACT_PASS1",
            tool="HybridPlanExtractor.extract_pass1_vector",
            t_start=t0,
            summary=(
                f"Classified {len(bundle.classified_sheets)} PDF pages "
                f"({[s.sheet_type.value for s in bundle.classified_sheets]}) and extracted "
                f"{len(bundle.plan_facts.facts)} initial facts."
            ),
            details={
                "sheets": [
                    {
                        "page": s.page_number,
                        "type": s.sheet_type.value,
                        "raster_only": s.is_raster_only,
                        "effective_dpi": s.effective_raster_dpi,
                    }
                    for s in bundle.classified_sheets
                ],
                "extracted_fact_count": len(bundle.plan_facts.facts),
                "discrepancies_found": len(bundle.plan_facts.discrepancies),
            },
        )

        # ------------------------------------------------------------------
        # STEP 3: OBSERVE — CHECK COMPLETENESS & CONFIDENCE FOR RE-INSPECTION
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        facts = bundle.plan_facts.facts
        sheet_by_type = {s.sheet_type: s for s in bundle.classified_sheets}
        needs_reinspection = False
        reinspect_reasons: list[str] = []

        if SheetType.SITE_PLAN in sheet_by_type:
            ss = sheet_by_type[SheetType.SITE_PLAN]
            missing_site = [
                f
                for f in SITE_PLAN_REQUIRED_FIELDS
                if f not in facts or facts[f].confidence < self.reinspect_threshold
            ]
            if ss.is_raster_only or missing_site:
                needs_reinspection = True
                reinspect_reasons.append(
                    f"SITE_PLAN (page {ss.page_number}) raster_only={ss.is_raster_only}, "
                    f"missing/low-conf fields={missing_site}"
                )

        if SheetType.ELEVATIONS in sheet_by_type:
            es = sheet_by_type[SheetType.ELEVATIONS]
            missing_elev = [
                f
                for f in ELEVATION_REQUIRED_FIELDS
                if f not in facts or facts[f].confidence < self.reinspect_threshold
            ]
            if es.is_raster_only or missing_elev:
                needs_reinspection = True
                reinspect_reasons.append(
                    f"ELEVATIONS (page {es.page_number}) raster_only={es.is_raster_only}, "
                    f"missing/low-conf fields={missing_elev}"
                )

        record_step(
            state="OBSERVE_EXTRACTION",
            tool="evaluate_extraction_confidence",
            t_start=t0,
            summary=(
                f"Triggering zoomed 300-DPI crop re-inspection ({'; '.join(reinspect_reasons)})"
                if needs_reinspection
                else "All present sheets yielded high-confidence vector extractions; no zoomed crop retry required."
            ),
            details={
                "needs_reinspection": needs_reinspection,
                "reasons": reinspect_reasons,
            },
        )

        # ------------------------------------------------------------------
        # STEP 4 (Conditional): ACT — ZOOMED HIGH-DPI CROP RE-INSPECTION
        # ------------------------------------------------------------------
        if needs_reinspection:
            t0 = time.perf_counter()
            crops = self.extractor.reinspect_missing_or_low_confidence(
                pdf_path=path,
                form=form,
                bundle=bundle,
                confidence_threshold=self.reinspect_threshold,
            )
            record_step(
                state="ACT_REINSPECT_ZOOMED_CROPS",
                tool="HybridPlanExtractor.reinspect_missing_or_low_confidence",
                t_start=t0,
                summary=f"Inspected {len(crops)} zoomed 300-DPI crop(s); legibility={[c.is_legible for c in crops]}.",
                details={
                    "crops": [
                        {
                            "page": c.page_number,
                            "bbox": c.crop_bbox,
                            "legibility_score": c.legibility_score,
                            "is_legible": c.is_legible,
                            "backend": c.inspector_backend,
                            "note": c.diagnostic_note,
                        }
                        for c in crops
                    ]
                },
            )

        # ------------------------------------------------------------------
        # STEP 5: ACT — HYBRID MUNICIPAL CODE RAG RETRIEVAL
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        citations_by_rule: dict[str, CodeCitation] = {}
        retrieved_section_ids: set[str] = set()
        for r_id in planned_rule_ids:
            sec, cit = self.retriever.retrieve_for_rule(r_id)
            citations_by_rule[r_id] = cit
            retrieved_section_ids.add(sec.section_id)

        # Contextual query logging for active conditional exceptions/overlays
        contextual_queries: list[str] = []
        if facts.get("abuts_alley") and facts["abuts_alley"].value:
            contextual_queries.append("rear yard setback public alley 0 feet exception")
        if facts.get("attached_garage_sqft") and float(facts["attached_garage_sqft"].value) > 0:
            contextual_queries.append("gross floor area exclusion attached garage bicycle storage")
        if facts.get("is_garage_conversion") and facts["is_garage_conversion"].value:
            contextual_queries.append("conversion pre-existing accessory structure nonconforming waiver")
        for cq in contextual_queries:
            for hit in self.retriever.search(cq, top_k=2):
                retrieved_section_ids.add(hit.section_id)

        record_step(
            state="ACT_RETRIEVE_CODE",
            tool="HybridCodeRetriever.retrieve_for_rule",
            t_start=t0,
            summary=f"Retrieved and grounded {len(retrieved_section_ids)} authoritative SMC/SDCI code sections.",
            details={
                "retrieved_sections": sorted(retrieved_section_ids),
                "contextual_queries": contextual_queries,
            },
        )

        # ------------------------------------------------------------------
        # STEP 6: ACT — DETERMINISTIC COMPLIANCE ENGINE & CITATION GATE
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        findings = self.rule_engine.evaluate_all(
            form=form,
            plan_facts=bundle.plan_facts,
            citations_by_rule=citations_by_rule,
        )
        self.retriever.validate_finding_citations(
            findings=findings,
            session_retrieved_section_ids=retrieved_section_ids,
        )
        status_counts: dict[str, int] = {}
        for f in findings:
            status_counts[f.status.value] = status_counts.get(f.status.value, 0) + 1

        record_step(
            state="ACT_VERIFY_COMPLIANCE",
            tool="DeterministicRuleEngine.evaluate_all + validate_finding_citations",
            t_start=t0,
            summary=f"Evaluated {len(findings)} rules deterministically ({status_counts}); 100% citations validated.",
            details={"status_counts": status_counts},
        )

        # ------------------------------------------------------------------
        # STEP 7: SYNTHESIZE — DISPOSITION, CORRECTION LETTER & OUTPUT
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        if any(f.status == FindingStatus.ESCALATE for f in findings):
            disposition = OverallDisposition.NEEDS_HUMAN_JUDGMENT
        elif any(f.status in (FindingStatus.FAIL, FindingStatus.MISSING_INFO) for f in findings):
            disposition = OverallDisposition.CORRECTIONS_REQUIRED
        else:
            disposition = OverallDisposition.READY_FOR_VERIFICATION

        sheet_by_page = {s.page_number: s.sheet_type for s in bundle.classified_sheets}
        letter_md = generate_correction_letter(
            form=form,
            findings=findings,
            disposition=disposition,
            sheet_by_page=sheet_by_page,
        )
        memo_md = generate_examiner_triage_memo(
            form=form,
            findings=findings,
            disposition=disposition,
        )

        flat_facts: dict[str, float | int | bool | str | None] = {}
        for k, fv in bundle.plan_facts.facts.items():
            if k in ("has_north_arrow", "has_scale", "site_plan_scan_legible"):
                continue
            flat_facts[k] = fv.value if fv.confidence >= 0.75 else None

        total_latency = round(time.perf_counter() - run_t0, 4)
        vlm_calls = sum(
            1 for c in bundle.crop_inspections if c.inspector_backend in ("gemini_vlm", "openai_vlm")
        )
        est_cost = round(vlm_calls * 0.004, 4)

        record_step(
            state="SYNTHESIZE_OUTPUT",
            tool="generate_correction_letter",
            t_start=t0,
            summary=f"Synthesized ReviewOutput ({disposition.value}) and Correction Letter in {total_latency:.3f}s.",
            details={
                "overall_disposition": disposition.value,
                "letter_chars": len(letter_md),
                "total_latency_seconds": total_latency,
            },
        )

        review_output = ReviewOutput(
            application_id=form.application_id,
            jurisdiction=form.jurisdiction,
            permit_type=form.permit_type,
            overall_disposition=disposition,
            extracted_facts=flat_facts,
            findings=findings,
            correction_letter_markdown=letter_md,
            latency_seconds=total_latency,
            cost_usd=est_cost,
        )

        return AgentRunArtifact(
            review_output=review_output,
            extraction_bundle=bundle,
            examiner_triage_memo_markdown=memo_md,
            code_pack_version=self.code_pack.manifest.version,
            audit_trail=audit,
        )

    def _synthesize_form_from_bundle(
        self,
        bundle: ExtractionBundle,
        gis_record: GISParcelRecord | None,
        site_address: str | None,
        parcel_apn: str | None,
        applicant_name: str | None,
        application_id: str,
    ) -> ApplicationForm:
        """Build an ApplicationForm envelope for PDF-only (+ optional GIS) submittals."""
        f = bundle.plan_facts.facts

        def num(key: str, default: float = 0.0) -> float:
            return float(f[key].value) if key in f and f[key].value is not None else default

        def boolean(key: str, default: bool = False) -> bool:
            return bool(f[key].value) if key in f and f[key].value is not None else default

        return ApplicationForm(
            application_id=application_id,
            jurisdiction=self.code_pack.manifest.jurisdiction,
            permit_type=self.code_pack.manifest.permit_type,
            site_address=site_address
            or (gis_record.site_address if gis_record else "Address Not Declared (PDF-Only Upload)"),
            parcel_apn=parcel_apn
            or (gis_record.parcel_apn if gis_record else "UNSPECIFIED"),
            zoning_district=str(
                f["zoning_district"].value
                if "zoning_district" in f
                else (
                    gis_record.zoning_district
                    if gis_record
                    else (
                        self.code_pack.manifest.supported_zones[0]
                        if self.code_pack.manifest.supported_zones
                        else "NR3"
                    )
                )
            ),
            applicant_name=applicant_name or "Applicant (PDF Submittal)",
            applicant_signed=boolean("applicant_signed", True),
            lot_area_sqft=num(
                "lot_area_sqft",
                gis_record.lot_area_sqft if gis_record else 5000.0,
            ),
            existing_house_footprint_sqft=num(
                "existing_house_footprint_sqft",
                gis_record.existing_house_footprint_sqft if gis_record else 0.0,
            ),
            existing_other_structures_footprint_sqft=num(
                "existing_other_structures_footprint_sqft",
                gis_record.existing_other_structures_footprint_sqft if gis_record else 0.0,
            ),
            existing_adu_count=int(
                f["existing_adu_count"].value
                if "existing_adu_count" in f
                else (gis_record.existing_adu_count if gis_record else 0)
            ),
            proposed_dadu_footprint_sqft=num("proposed_dadu_footprint_sqft", 0.0),
            proposed_dadu_gfa_sqft=num("proposed_dadu_gfa_sqft", 0.0),
            attached_garage_sqft=num("attached_garage_sqft", 0.0),
            bike_storage_sqft=num("bike_storage_sqft", 0.0),
            proposed_base_height_ft=num("proposed_base_height_ft", 0.0),
            proposed_ridge_height_ft=num("proposed_ridge_height_ft", 0.0),
            roof_pitch_rise_per_12=num("roof_pitch_rise_per_12", 0.0),
            front_setback_ft=num("front_setback_ft", 0.0),
            rear_setback_ft=num("rear_setback_ft", 0.0),
            side_setback_min_ft=num("side_setback_min_ft", 0.0),
            side_setback_avg_ft=num("side_setback_avg_ft", 0.0),
            building_separation_ft=num("building_separation_ft", 0.0),
            pedestrian_path_width_ft=num("pedestrian_path_width_ft", 0.0),
            off_street_parking_spaces_proposed=int(
                f["off_street_parking_spaces_proposed"].value
                if "off_street_parking_spaces_proposed" in f
                else 0
            ),
            abuts_alley=boolean(
                "abuts_alley",
                gis_record.abuts_alley if gis_record else False,
            ),
            is_garage_conversion=boolean("is_garage_conversion", False),
            proposed_deck_area_sqft=num("proposed_deck_area_sqft", 0.0),
            deck_height_above_grade_in=num("deck_height_above_grade_in", 0.0),
            guardrail_height_in=float(f["guardrail_height_in"].value)
            if "guardrail_height_in" in f and f["guardrail_height_in"].value is not None
            else None,
            baluster_spacing_in=float(f["baluster_spacing_in"].value)
            if "baluster_spacing_in" in f and f["baluster_spacing_in"].value is not None
            else None,
            deck_is_covered=boolean("deck_is_covered", False),
            eca_flag=(
                f["eca_flag"].value
                if "eca_flag" in f
                else (gis_record.eca_flag if gis_record else None)
            ),
            exceptional_tree_conflict=boolean("exceptional_tree_conflict", False),
            historic_or_shoreline_overlay=(
                f["historic_or_shoreline_overlay"].value
                if "historic_or_shoreline_overlay" in f
                else (gis_record.historic_or_shoreline_overlay if gis_record else None)
            ),
            average_grade_method_ambiguous=boolean("average_grade_method_ambiguous", False),
        )
