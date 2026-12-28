"""National & International Multi-Jurisdiction Evaluation Benchmark (`permit-eval-national` / v6.0).

Scores deterministic compliance accuracy, statutory state-preemption edge cases,
escalation calibration, and strict citation grounding across all 5 production
building-permit Code Packs spanning the US (WA, CA, TX) and India (NBC 2016 / UDCPR):
  1. `seattle_wa_dadu_2026`  (City of Seattle, WA — Detached ADU, 18 rules)
  2. `seattle_wa_deck_2026`  (City of Seattle, WA — Residential Deck Tip 312, 12 rules)
  3. `sanjose_ca_adu_2026`   (City of San Jose, CA — Detached ADU & CA Gov. Code, 17 rules)
  4. `austin_tx_adu_2026`    (City of Austin, TX — HOME Initiative ADU, 17 rules)
  5. `india_nbc_udcpr_2026`  (India — NBC 2016, MBBL & AutoDCR/UDCPR Residential, 17 rules)
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Any

from pydantic import BaseModel, Field

from permit_agent.code_pack import discover_code_packs
from permit_agent.precheck.simulator import PermitWhatIfSimulator, WhatIfSimulationInput
from permit_agent.schemas import FindingStatus, OverallDisposition


class NationalBenchmarkCase(BaseModel):
    case_id: str
    description: str
    sim_input: WhatIfSimulationInput
    expected_disposition: OverallDisposition
    expected_fail_rules: set[str] = Field(default_factory=set)
    expected_escalate_rules: set[str] = Field(default_factory=set)


class PackScoreSummary(BaseModel):
    code_pack_id: str
    jurisdiction_name: str
    permit_type_name: str
    cases_count: int
    disposition_exact_matches: int
    true_positive_violations: int
    false_positive_violations: int
    false_negative_violations: int
    expected_escalations: int
    matched_escalations: int
    valid_citations: int
    total_citations: int
    violation_recall_pct: float
    violation_precision_pct: float
    escalation_calibration_pct: float
    citation_accuracy_pct: float


class NationalBenchmarkScorecard(BaseModel):
    total_cases: int
    code_packs_evaluated: int
    overall_disposition_accuracy_pct: float
    violation_recall_pct: float
    violation_precision_pct: float
    escalation_calibration_pct: float
    citation_accuracy_pct: float
    total_findings_checked: int
    latency_ms: float
    passes_prd_exit_gate: bool
    per_pack: list[PackScoreSummary]


def build_national_benchmark_cases() -> list[NationalBenchmarkCase]:
    """Return 25 curated ground-truth cases (5 per Code Pack) across WA, CA, TX, and India NBC."""
    return [
        # ------------------------------------------------------------------
        # 1. SEATTLE, WA — DETACHED ADU (`seattle_wa_dadu_2026`)
        # ------------------------------------------------------------------
        NationalBenchmarkCase(
            case_id="NAT-SEA-DADU-01",
            description="Compliant NR3 Seattle DADU",
            sim_input=WhatIfSimulationInput(
                code_pack_id="seattle_wa_dadu_2026",
                zoning_district="NR3",
            ),
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        NationalBenchmarkCase(
            case_id="NAT-SEA-DADU-02",
            description="Seattle DADU rear setback violation (3.5 ft < 5.0 ft)",
            sim_input=WhatIfSimulationInput(
                code_pack_id="seattle_wa_dadu_2026",
                zoning_district="NR3",
                rear_setback_ft=3.5,
            ),
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_fail_rules={"SETBACK_REAR"},
        ),
        NationalBenchmarkCase(
            case_id="NAT-SEA-DADU-03",
            description="Seattle DADU public alley 0-ft rear exception + 250 sqft garage GFA exclusion",
            sim_input=WhatIfSimulationInput(
                code_pack_id="seattle_wa_dadu_2026",
                zoning_district="NR2",
                abuts_alley=True,
                rear_setback_ft=0.0,
                proposed_dadu_gfa_sqft=1200.0,
                attached_garage_sqft=250.0,
            ),
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        NationalBenchmarkCase(
            case_id="NAT-SEA-DADU-04",
            description="Seattle DADU GFA overage (1,180 sqft) + lot coverage overage (56%)",
            sim_input=WhatIfSimulationInput(
                code_pack_id="seattle_wa_dadu_2026",
                zoning_district="NR3",
                lot_area_sqft=5000.0,
                existing_house_footprint_sqft=1800.0,
                proposed_dadu_footprint_sqft=1000.0,
                proposed_dadu_gfa_sqft=1180.0,
            ),
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_fail_rules={"AREA_MAX_GFA", "COV_MAX_LOT_COVERAGE"},
        ),
        NationalBenchmarkCase(
            case_id="NAT-SEA-DADU-05",
            description="Seattle DADU Steep-Slope ECA + garage conversion waiver escalation",
            sim_input=WhatIfSimulationInput(
                code_pack_id="seattle_wa_dadu_2026",
                zoning_district="NR1",
                eca_flag="Steep Slope 40%+",
                is_garage_conversion=True,
            ),
            expected_disposition=OverallDisposition.NEEDS_HUMAN_JUDGMENT,
            expected_escalate_rules={"ESC_CONVERSION_WAIVER", "ESC_CRITICAL_AREAS_TREES"},
        ),
        # ------------------------------------------------------------------
        # 2. SEATTLE, WA — RESIDENTIAL DECK (`seattle_wa_deck_2026`)
        # ------------------------------------------------------------------
        NationalBenchmarkCase(
            case_id="NAT-SEA-DECK-01",
            description="Low 16-inch uncovered Seattle deck exempt from setbacks, guards & coverage",
            sim_input=WhatIfSimulationInput(
                code_pack_id="seattle_wa_deck_2026",
                zoning_district="NR3",
                deck_height_above_grade_in=16.0,
                rear_setback_ft=2.0,
                guardrail_height_in=None,
                baluster_spacing_in=None,
            ),
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        NationalBenchmarkCase(
            case_id="NAT-SEA-DECK-02",
            description="26-inch Seattle deck (>18\" setback trigger, <=30\" no guard) failing rear setback",
            sim_input=WhatIfSimulationInput(
                code_pack_id="seattle_wa_deck_2026",
                zoning_district="NR3",
                deck_height_above_grade_in=26.0,
                rear_setback_ft=3.0,
                guardrail_height_in=None,
                baluster_spacing_in=None,
            ),
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_fail_rules={"DECK_SETBACK_REAR"},
        ),
        NationalBenchmarkCase(
            case_id="NAT-SEA-DECK-03",
            description="48-inch Seattle deck failing 36-inch guardrail height and 4-inch sphere baluster rule",
            sim_input=WhatIfSimulationInput(
                code_pack_id="seattle_wa_deck_2026",
                zoning_district="NR3",
                deck_height_above_grade_in=48.0,
                guardrail_height_in=34.0,
                baluster_spacing_in=4.25,
            ),
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_fail_rules={"DECK_GUARDRAIL_HEIGHT", "DECK_BALUSTER_SPACING"},
        ),
        NationalBenchmarkCase(
            case_id="NAT-SEA-DECK-04",
            description="42-inch elevated Seattle deck (>36\") pushing total lot coverage to 54% (>50%)",
            sim_input=WhatIfSimulationInput(
                code_pack_id="seattle_wa_deck_2026",
                zoning_district="NR3",
                lot_area_sqft=5000.0,
                existing_house_footprint_sqft=2100.0,
                proposed_deck_area_sqft=600.0,
                deck_height_above_grade_in=42.0,
                guardrail_height_in=36.0,
                baluster_spacing_in=3.5,
            ),
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_fail_rules={"DECK_LOT_COVERAGE"},
        ),
        NationalBenchmarkCase(
            case_id="NAT-SEA-DECK-05",
            description="Seattle deck in Shoreline / Historic Landmark District escalates",
            sim_input=WhatIfSimulationInput(
                code_pack_id="seattle_wa_deck_2026",
                zoning_district="NR3",
                historic_or_shoreline_overlay="Ballard Avenue Landmark District",
            ),
            expected_disposition=OverallDisposition.NEEDS_HUMAN_JUDGMENT,
            expected_escalate_rules={"DECK_ESC_HISTORIC_SHORELINE"},
        ),
        # ------------------------------------------------------------------
        # 3. SAN JOSE, CA — DETACHED ADU (`sanjose_ca_adu_2026`)
        # ------------------------------------------------------------------
        NationalBenchmarkCase(
            case_id="NAT-SJ-ADU-01",
            description="Compliant R-1-8 San Jose ADU with 4.0 ft CA setbacks & 19.5 ft pitched ridge",
            sim_input=WhatIfSimulationInput(
                code_pack_id="sanjose_ca_adu_2026",
                zoning_district="R-1-8",
                rear_setback_ft=4.0,
                side_setback_min_ft=4.0,
                building_separation_ft=6.5,
                proposed_base_height_ft=17.0,
                proposed_ridge_height_ft=19.5,
                pedestrian_path_width_ft=3.5,
            ),
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        NationalBenchmarkCase(
            case_id="NAT-SJ-ADU-02",
            description="CA Gov. Code 66321(b)(3) 800 sqft state preemption overrides 44.2% (>40%) lot coverage",
            sim_input=WhatIfSimulationInput(
                code_pack_id="sanjose_ca_adu_2026",
                zoning_district="R-1-8",
                lot_area_sqft=5200.0,
                existing_house_footprint_sqft=1550.0,
                proposed_dadu_footprint_sqft=750.0,
                proposed_dadu_gfa_sqft=750.0,
                rear_setback_ft=4.0,
                side_setback_min_ft=4.0,
                proposed_base_height_ft=16.0,
                proposed_ridge_height_ft=18.0,
            ),
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        NationalBenchmarkCase(
            case_id="NAT-SJ-ADU-03",
            description="San Jose >=9,000 sqft large-lot tier permits 1,150 sqft ADU (<=1,200 sqft cap)",
            sim_input=WhatIfSimulationInput(
                code_pack_id="sanjose_ca_adu_2026",
                zoning_district="R-1-5",
                lot_area_sqft=9600.0,
                existing_house_footprint_sqft=1800.0,
                proposed_dadu_footprint_sqft=800.0,
                proposed_dadu_gfa_sqft=1150.0,
                rear_setback_ft=4.5,
                side_setback_min_ft=4.5,
                proposed_base_height_ft=17.0,
                proposed_ridge_height_ft=19.5,
            ),
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        NationalBenchmarkCase(
            case_id="NAT-SJ-ADU-04",
            description="San Jose ADU failing 20 ft pitched height limit (23 ft) and 3.5 ft SJFD fire path (3.0 ft)",
            sim_input=WhatIfSimulationInput(
                code_pack_id="sanjose_ca_adu_2026",
                zoning_district="R-1-8",
                proposed_base_height_ft=17.5,
                proposed_ridge_height_ft=23.0,
                pedestrian_path_width_ft=3.0,
                rear_setback_ft=4.0,
                side_setback_min_ft=4.0,
            ),
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_fail_rules={"HEIGHT_MAX_LIMIT", "ACCESS_PEDESTRIAN_PATH"},
        ),
        NationalBenchmarkCase(
            case_id="NAT-SJ-ADU-05",
            description="San Jose WUI Fire Hazard Zone + FEMA Special Flood Hazard Area escalation",
            sim_input=WhatIfSimulationInput(
                code_pack_id="sanjose_ca_adu_2026",
                zoning_district="R-1-8",
                eca_flag="WUI Very High Fire Hazard Severity Zone",
                historic_or_shoreline_overlay="FEMA Zone AE Floodplain",
            ),
            expected_disposition=OverallDisposition.NEEDS_HUMAN_JUDGMENT,
            expected_escalate_rules={"ESC_CRITICAL_AREAS_TREES", "ESC_HISTORIC_SHORELINE_OVERLAY"},
        ),
        # ------------------------------------------------------------------
        # 4. AUSTIN, TX — HOME INITIATIVE ADU (`austin_tx_adu_2026`)
        # ------------------------------------------------------------------
        NationalBenchmarkCase(
            case_id="NAT-ATX-ADU-01",
            description="Compliant SF-3 Austin HOME 1,080 sqft ADU with 11 ft building separation & 0 parking",
            sim_input=WhatIfSimulationInput(
                code_pack_id="austin_tx_adu_2026",
                zoning_district="SF-3",
                lot_area_sqft=6500.0,
                existing_house_footprint_sqft=1600.0,
                proposed_dadu_footprint_sqft=650.0,
                proposed_dadu_gfa_sqft=1080.0,
                front_setback_ft=26.0,
                rear_setback_ft=5.0,
                side_setback_min_ft=5.0,
                building_separation_ft=11.0,
            ),
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        NationalBenchmarkCase(
            case_id="NAT-ATX-ADU-02",
            description="Austin ADU failing 10.0 ft building-to-building separation (7.5 ft)",
            sim_input=WhatIfSimulationInput(
                code_pack_id="austin_tx_adu_2026",
                zoning_district="SF-3",
                front_setback_ft=26.0,
                building_separation_ft=7.5,
            ),
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_fail_rules={"SETBACK_BUILDING_SEPARATION"},
        ),
        NationalBenchmarkCase(
            case_id="NAT-ATX-ADU-03",
            description="Austin HOME 3-unit parcel qualifies for 15.0 ft reduced front setback (16.5 ft proposed)",
            sim_input=WhatIfSimulationInput(
                code_pack_id="austin_tx_adu_2026",
                zoning_district="SF-3-NP",
                existing_adu_count=1,
                front_setback_ft=16.5,
                building_separation_ft=10.5,
            ),
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        NationalBenchmarkCase(
            case_id="NAT-ATX-ADU-04",
            description="Austin ADU exceeding 1,100 sqft GFA (1,240 sqft) and 45% coverage (48%)",
            sim_input=WhatIfSimulationInput(
                code_pack_id="austin_tx_adu_2026",
                zoning_district="SF-3",
                lot_area_sqft=6000.0,
                existing_house_footprint_sqft=1980.0,
                proposed_dadu_footprint_sqft=900.0,
                proposed_dadu_gfa_sqft=1240.0,
                front_setback_ft=26.0,
                building_separation_ft=11.0,
            ),
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_fail_rules={"AREA_MAX_GFA", "COV_MAX_LOT_COVERAGE"},
        ),
        NationalBenchmarkCase(
            case_id="NAT-ATX-ADU-05",
            description="Austin Barton Springs SOS Zone + 26-inch Heritage Tree escalation",
            sim_input=WhatIfSimulationInput(
                code_pack_id="austin_tx_adu_2026",
                zoning_district="SF-2",
                front_setback_ft=26.0,
                building_separation_ft=11.0,
                eca_flag="Barton Springs SOS Recharge Zone",
                exceptional_tree_conflict=True,
            ),
            expected_disposition=OverallDisposition.NEEDS_HUMAN_JUDGMENT,
            expected_escalate_rules={"ESC_CRITICAL_AREAS_TREES"},
        ),
        # ------------------------------------------------------------------
        # 5. INDIA — NBC 2016, MBBL & UDCPR / AutoDCR (`india_nbc_udcpr_2026`)
        # ------------------------------------------------------------------
        NationalBenchmarkCase(
            case_id="NAT-IND-NBC-01",
            description="Compliant R-1 Indian residential plot meeting NBC 3.0m front & 1.5m rear/side margins",
            sim_input=WhatIfSimulationInput(
                code_pack_id="india_nbc_udcpr_2026",
                zoning_district="R-1",
                lot_area_sqft=5400.0,
                existing_house_footprint_sqft=1500.0,
                proposed_dadu_footprint_sqft=750.0,
                proposed_dadu_gfa_sqft=1150.0,
                front_setback_ft=12.0,
                rear_setback_ft=5.0,
                side_setback_min_ft=5.0,
                building_separation_ft=6.5,
                pedestrian_path_width_ft=3.5,
            ),
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        NationalBenchmarkCase(
            case_id="NAT-IND-NBC-02",
            description="India NBC plot failing 10.0 ft (3.0m) front margin and 5.0 ft (1.5m) side margin",
            sim_input=WhatIfSimulationInput(
                code_pack_id="india_nbc_udcpr_2026",
                zoning_district="UDCPR-R",
                front_setback_ft=7.5,
                side_setback_min_ft=3.5,
                rear_setback_ft=5.0,
                building_separation_ft=6.5,
            ),
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_fail_rules={"SETBACK_FRONT", "SETBACK_SIDE_MIN"},
        ),
        NationalBenchmarkCase(
            case_id="NAT-IND-NBC-03",
            description="India UDCPR 200 sq.ft stilt parking FSI exemption + rear service lane 0-ft margin",
            sim_input=WhatIfSimulationInput(
                code_pack_id="india_nbc_udcpr_2026",
                zoning_district="R-2",
                abuts_alley=True,
                rear_setback_ft=0.0,
                front_setback_ft=10.5,
                side_setback_min_ft=5.0,
                building_separation_ft=6.5,
                proposed_dadu_gfa_sqft=1350.0,
                attached_garage_sqft=200.0,
            ),
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        NationalBenchmarkCase(
            case_id="NAT-IND-NBC-04",
            description="India MBBL plot exceeding 1,200 sq.ft chargeable FSI and 50% plinth ground coverage",
            sim_input=WhatIfSimulationInput(
                code_pack_id="india_nbc_udcpr_2026",
                zoning_district="RESIDENTIAL",
                lot_area_sqft=4500.0,
                existing_house_footprint_sqft=1600.0,
                proposed_dadu_footprint_sqft=850.0,
                proposed_dadu_gfa_sqft=1420.0,
                front_setback_ft=11.0,
                rear_setback_ft=5.0,
                side_setback_min_ft=5.0,
                building_separation_ft=6.5,
            ),
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_fail_rules={"AREA_MAX_GFA", "COV_MAX_LOT_COVERAGE"},
        ),
        NationalBenchmarkCase(
            case_id="NAT-IND-NBC-05",
            description="India CRZ-II / AAI Airport Funnel NOC + Tree Authority Nallah buffer escalation",
            sim_input=WhatIfSimulationInput(
                code_pack_id="india_nbc_udcpr_2026",
                zoning_district="R-1",
                front_setback_ft=11.0,
                building_separation_ft=6.5,
                eca_flag="Stormwater Nallah 9m Buffer",
                exceptional_tree_conflict=True,
                historic_or_shoreline_overlay="CRZ-II & AAI CCZM Height NOC",
            ),
            expected_disposition=OverallDisposition.NEEDS_HUMAN_JUDGMENT,
            expected_escalate_rules={"ESC_CRITICAL_AREAS_TREES", "ESC_HISTORIC_SHORELINE_OVERLAY"},
        ),
    ]


def run_national_benchmark() -> NationalBenchmarkScorecard:
    """Execute all 20 multi-state benchmark cases and compute PRD compliance metrics."""
    t0 = time.perf_counter()
    packs = discover_code_packs()
    sim = PermitWhatIfSimulator(code_packs=packs)
    cases = build_national_benchmark_cases()

    by_pack_acc: dict[str, dict[str, Any]] = {}
    total_disp_ok = 0
    total_tp = 0
    total_fp = 0
    total_fn = 0
    total_exp_esc = 0
    total_hit_esc = 0
    total_valid_cit = 0
    total_cit = 0

    for c in cases:
        pid = c.sim_input.code_pack_id
        pack = packs[pid]
        acc = by_pack_acc.setdefault(
            pid,
            {
                "pack": pack,
                "cases": 0,
                "disp_ok": 0,
                "tp": 0,
                "fp": 0,
                "fn": 0,
                "exp_esc": 0,
                "hit_esc": 0,
                "valid_cit": 0,
                "tot_cit": 0,
            },
        )
        acc["cases"] += 1
        res = sim.simulate(c.sim_input)

        if res.overall_disposition == c.expected_disposition:
            acc["disp_ok"] += 1
            total_disp_ok += 1

        actual_fails = {f.rule_id for f in res.findings if f.status == FindingStatus.FAIL}
        actual_escs = {f.rule_id for f in res.findings if f.status == FindingStatus.ESCALATE}

        tp = len(c.expected_fail_rules & (actual_fails | actual_escs))
        fn = len(c.expected_fail_rules - (actual_fails | actual_escs))
        fp = len(actual_fails - c.expected_fail_rules)

        exp_e = len(c.expected_escalate_rules)
        hit_e = len(c.expected_escalate_rules & actual_escs)

        valid_c = sum(1 for f in res.findings if pack.is_valid_citation(f.citation.section_id))
        tot_c = len(res.findings)

        acc["tp"] += tp
        acc["fp"] += fp
        acc["fn"] += fn
        acc["exp_esc"] += exp_e
        acc["hit_esc"] += hit_e
        acc["valid_cit"] += valid_c
        acc["tot_cit"] += tot_c

        total_tp += tp
        total_fp += fp
        total_fn += fn
        total_exp_esc += exp_e
        total_hit_esc += hit_e
        total_valid_cit += valid_c
        total_cit += tot_c

    per_pack_out: list[PackScoreSummary] = []
    for pid, a in by_pack_acc.items():
        p = a["pack"]
        rec = (a["tp"] / max(a["tp"] + a["fn"], 1)) * 100.0
        prec = (a["tp"] / max(a["tp"] + a["fp"], 1)) * 100.0
        esc_cal = (a["hit_esc"] / max(a["exp_esc"], 1)) * 100.0
        cit_acc = (a["valid_cit"] / max(a["tot_cit"], 1)) * 100.0
        per_pack_out.append(
            PackScoreSummary(
                code_pack_id=pid,
                jurisdiction_name=p.manifest.jurisdiction_name,
                permit_type_name=p.manifest.permit_type_name,
                cases_count=a["cases"],
                disposition_exact_matches=a["disp_ok"],
                true_positive_violations=a["tp"],
                false_positive_violations=a["fp"],
                false_negative_violations=a["fn"],
                expected_escalations=a["exp_esc"],
                matched_escalations=a["hit_esc"],
                valid_citations=a["valid_cit"],
                total_citations=a["tot_cit"],
                violation_recall_pct=round(rec, 2),
                violation_precision_pct=round(prec, 2),
                escalation_calibration_pct=round(esc_cal, 2),
                citation_accuracy_pct=round(cit_acc, 2),
            )
        )

    agg_recall = round((total_tp / max(total_tp + total_fn, 1)) * 100.0, 2)
    agg_prec = round((total_tp / max(total_tp + total_fp, 1)) * 100.0, 2)
    agg_esc = round((total_hit_esc / max(total_exp_esc, 1)) * 100.0, 2)
    agg_cit = round((total_valid_cit / max(total_cit, 1)) * 100.0, 2)
    agg_disp = round((total_disp_ok / max(len(cases), 1)) * 100.0, 2)

    passes_gate = (
        agg_recall >= 95.0
        and agg_prec >= 85.0
        and agg_cit >= 98.0
        and agg_esc >= 90.0
        and agg_disp >= 95.0
    )

    return NationalBenchmarkScorecard(
        total_cases=len(cases),
        code_packs_evaluated=len(per_pack_out),
        overall_disposition_accuracy_pct=agg_disp,
        violation_recall_pct=agg_recall,
        violation_precision_pct=agg_prec,
        escalation_calibration_pct=agg_esc,
        citation_accuracy_pct=agg_cit,
        total_findings_checked=total_cit,
        latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        passes_prd_exit_gate=passes_gate,
        per_pack=per_pack_out,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the 20-case National 4-Pack Multi-State Benchmark (WA / CA / TX)."
    )
    parser.add_argument(
        "--strict-exit",
        action="store_true",
        help="Exit with code 1 if any PRD exit gate threshold fails.",
    )
    args = parser.parse_args()

    scorecard = run_national_benchmark()
    print(scorecard.model_dump_json(indent=2))
    if args.strict_exit and not scorecard.passes_prd_exit_gate:
        sys.exit(1)


if __name__ == "__main__":
    main()
