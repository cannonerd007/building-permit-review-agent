"""Evaluation metrics engine aligned with PRD Section 8.2.

Computes:
- Violation Recall (target >= 95%)
- Violation Precision (target >= 85%) & F1
- Citation Accuracy (target >= 98%, grounded against CodePack)
- Escalation Calibration (target >= 90%) & Over-Escalation Rate
- Extraction Accuracy: Linear MAE (target <= 0.25 ft) & Area MAPE (target <= 1.0%)
- Overall Disposition Accuracy, Latency, and Unit Cost
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from permit_agent.code_pack import CodePack
from permit_agent.schemas import (
    ComplianceFinding,
    FindingStatus,
    GroundTruthCase,
    ReviewOutput,
)

LINEAR_FT_FIELDS = (
    "proposed_base_height_ft",
    "proposed_ridge_height_ft",
    "front_setback_ft",
    "rear_setback_ft",
    "side_setback_min_ft",
    "side_setback_avg_ft",
    "building_separation_ft",
    "pedestrian_path_width_ft",
)

AREA_SQFT_FIELDS = (
    "lot_area_sqft",
    "existing_house_footprint_sqft",
    "proposed_dadu_footprint_sqft",
    "proposed_dadu_gfa_sqft",
    "attached_garage_sqft",
    "bike_storage_sqft",
)


@dataclass
class CaseEvalDetail:
    case_id: str
    cohort: str
    expected_disposition: str
    predicted_disposition: str
    disposition_correct: bool
    tp_violations: int
    fn_violations: int
    fp_violations: int
    escalation_hits: int
    escalation_total: int
    false_escalations: int
    valid_citations: int
    total_citations: int
    errors: list[str] = field(default_factory=list)


@dataclass
class BenchmarkScorecard:
    benchmark_id: str
    code_pack_id: str
    evaluated_cases: int
    total_ground_truth_cases: int

    # Core PRD Section 8.2 Metrics (0.0 - 1.0 proportions)
    violation_recall: float
    violation_precision: float
    violation_f1: float
    citation_accuracy: float
    escalation_calibration: float
    over_escalation_rate: float
    disposition_accuracy: float

    # Extraction Error Metrics
    linear_mae_ft: float
    area_mape_pct: float
    area_mae_sqft: float

    # Operational Metrics
    mean_latency_seconds: float | None
    mean_cost_usd: float | None

    # Raw Counts
    tp_violations: int
    fn_violations: int
    fp_violations: int
    escalation_hits: int
    escalation_total: int

    # PRD Exit Criteria Gate
    exit_criteria_checks: dict[str, bool]
    passes_all_v1_targets: bool
    per_case: list[CaseEvalDetail] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_predictions(
    ground_truths: list[GroundTruthCase],
    predictions: dict[str, ReviewOutput],
    code_pack: CodePack,
    benchmark_id: str = "seattle_wa_dadu_v1",
) -> BenchmarkScorecard:
    """Score a map of `{case_id: ReviewOutput}` against ground-truth labels and CodePack."""
    all_rule_ids = [r.rule_id for r in code_pack.rules]

    tp_viol = 0
    fn_viol = 0
    fp_viol = 0

    esc_hits = 0
    esc_total = 0
    false_esc = 0
    pass_gt_total = 0

    citation_correct = 0
    citation_total = 0

    disp_correct = 0
    linear_errors: list[float] = []
    area_pct_errors: list[float] = []
    area_abs_errors: list[float] = []

    latencies: list[float] = []
    costs: list[float] = []

    per_case: list[CaseEvalDetail] = []

    for gt in sorted(ground_truths, key=lambda c: c.case_id):
        pred = predictions.get(gt.case_id)
        gt_by_rule = {item.rule_id: item for item in gt.expected_non_pass_findings}

        case_tp = 0
        case_fn = 0
        case_fp = 0
        case_esc_hits = 0
        case_esc_total = 0
        case_false_esc = 0
        case_cit_ok = 0
        case_cit_tot = 0
        case_errors: list[str] = []

        if pred is None:
            # Missing prediction counts all expected violations & escalations as misses
            for item in gt.expected_non_pass_findings:
                if item.expected_status == FindingStatus.FAIL:
                    case_fn += 1
                elif item.expected_status in (FindingStatus.ESCALATE, FindingStatus.MISSING_INFO):
                    case_esc_total += 1
            case_errors.append("Missing ReviewOutput prediction for case.")
            tp_viol += case_tp
            fn_viol += case_fn
            esc_total += case_esc_total
            per_case.append(
                CaseEvalDetail(
                    case_id=gt.case_id,
                    cohort=gt.cohort,
                    expected_disposition=gt.expected_disposition.value,
                    predicted_disposition="MISSING",
                    disposition_correct=False,
                    tp_violations=0,
                    fn_violations=case_fn,
                    fp_violations=0,
                    escalation_hits=0,
                    escalation_total=case_esc_total,
                    false_escalations=0,
                    valid_citations=0,
                    total_citations=0,
                    errors=case_errors,
                )
            )
            continue

        if pred.latency_seconds is not None:
            latencies.append(pred.latency_seconds)
        if pred.cost_usd is not None:
            costs.append(pred.cost_usd)

        is_disp_ok = pred.overall_disposition == gt.expected_disposition
        if is_disp_ok:
            disp_correct += 1

        pred_by_rule: dict[str, ComplianceFinding] = {f.rule_id: f for f in pred.findings}

        # 1. Citation validity across all emitted findings
        for f in pred.findings:
            case_cit_tot += 1
            sec_id = f.citation.section_id.strip()
            expected_rule = code_pack.rules_by_id.get(f.rule_id)
            is_in_corpus = code_pack.is_valid_citation(sec_id)
            matches_rule = expected_rule is not None and sec_id == expected_rule.section_id
            if is_in_corpus and matches_rule:
                case_cit_ok += 1
            else:
                case_errors.append(
                    f"Citation mismatch on {f.rule_id}: cited '{sec_id}', "
                    f"expected '{expected_rule.section_id if expected_rule else 'UNKNOWN'}'"
                )

        # 2. Rule-by-rule confusion evaluation
        for rule_id in all_rule_ids:
            gt_label = gt_by_rule.get(rule_id)
            expected_status = gt_label.expected_status if gt_label else FindingStatus.PASS
            pred_finding = pred_by_rule.get(rule_id)
            pred_status = pred_finding.status if pred_finding else FindingStatus.PASS

            if expected_status == FindingStatus.FAIL:
                # PRD 8.2: Violation Recall counts ground-truth violations caught as FAIL or ESCALATE
                if pred_status in (FindingStatus.FAIL, FindingStatus.ESCALATE):
                    case_tp += 1
                else:
                    case_fn += 1
                    case_errors.append(
                        f"Missed violation {rule_id}: predicted {pred_status.value}, expected FAIL"
                    )
            elif expected_status in (FindingStatus.ESCALATE, FindingStatus.MISSING_INFO):
                case_esc_total += 1
                if pred_status in (FindingStatus.ESCALATE, FindingStatus.MISSING_INFO):
                    case_esc_hits += 1
                else:
                    case_errors.append(
                        f"Failed escalation/completeness {rule_id}: predicted {pred_status.value}, "
                        f"expected {expected_status.value}"
                    )
                    if pred_status == FindingStatus.FAIL:
                        case_fp += 1
            else:
                # expected_status == PASS
                pass_gt_total += 1
                if pred_status == FindingStatus.FAIL:
                    case_fp += 1
                    case_errors.append(f"False-positive FAIL on compliant rule {rule_id}")
                elif pred_status in (FindingStatus.ESCALATE, FindingStatus.MISSING_INFO):
                    case_false_esc += 1
                    case_errors.append(
                        f"Unnecessary escalation ({pred_status.value}) on compliant rule {rule_id}"
                    )

        # 3. Numeric Extraction MAE / MAPE against true_plan_facts
        for lf in LINEAR_FT_FIELDS:
            true_val = gt.true_plan_facts.get(lf)
            if isinstance(true_val, (int, float)) and not isinstance(true_val, bool):
                pred_val = pred.extracted_facts.get(lf)
                if isinstance(pred_val, (int, float)) and not isinstance(pred_val, bool):
                    linear_errors.append(abs(float(pred_val) - float(true_val)))

        for af in AREA_SQFT_FIELDS:
            true_val = gt.true_plan_facts.get(af)
            if isinstance(true_val, (int, float)) and not isinstance(true_val, bool):
                pred_val = pred.extracted_facts.get(af)
                if isinstance(pred_val, (int, float)) and not isinstance(pred_val, bool):
                    abs_err = abs(float(pred_val) - float(true_val))
                    area_abs_errors.append(abs_err)
                    if float(true_val) > 0:
                        area_pct_errors.append((abs_err / float(true_val)) * 100.0)

        tp_viol += case_tp
        fn_viol += case_fn
        fp_viol += case_fp
        esc_hits += case_esc_hits
        esc_total += case_esc_total
        false_esc += case_false_esc
        citation_correct += case_cit_ok
        citation_total += case_cit_tot

        per_case.append(
            CaseEvalDetail(
                case_id=gt.case_id,
                cohort=gt.cohort,
                expected_disposition=gt.expected_disposition.value,
                predicted_disposition=pred.overall_disposition.value,
                disposition_correct=is_disp_ok,
                tp_violations=case_tp,
                fn_violations=case_fn,
                fp_violations=case_fp,
                escalation_hits=case_esc_hits,
                escalation_total=case_esc_total,
                false_escalations=case_false_esc,
                valid_citations=case_cit_ok,
                total_citations=case_cit_tot,
                errors=case_errors,
            )
        )

    recall = tp_viol / (tp_viol + fn_viol) if (tp_viol + fn_viol) > 0 else 1.0
    precision = tp_viol / (tp_viol + fp_viol) if (tp_viol + fp_viol) > 0 else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    cit_acc = citation_correct / citation_total if citation_total > 0 else 0.0
    esc_cal = esc_hits / esc_total if esc_total > 0 else 1.0
    over_esc = false_esc / pass_gt_total if pass_gt_total > 0 else 0.0
    disp_acc = disp_correct / len(ground_truths) if ground_truths else 0.0

    lin_mae = sum(linear_errors) / len(linear_errors) if linear_errors else 0.0
    a_mape = sum(area_pct_errors) / len(area_pct_errors) if area_pct_errors else 0.0
    a_mae = sum(area_abs_errors) / len(area_abs_errors) if area_abs_errors else 0.0

    mean_lat = sum(latencies) / len(latencies) if latencies else None
    mean_cost = sum(costs) / len(costs) if costs else None

    checks = {
        "violation_recall_gte_95pct": recall >= 0.95,
        "violation_precision_gte_85pct": precision >= 0.85,
        "citation_accuracy_gte_98pct": cit_acc >= 0.98,
        "escalation_calibration_gte_90pct": esc_cal >= 0.90,
        "linear_mae_lte_0_25ft": lin_mae <= 0.25,
        "area_mape_lte_1_0pct": a_mape <= 1.0,
        "latency_lte_90s": (mean_lat <= 90.0) if mean_lat is not None else True,
        "cost_lte_1_50usd": (mean_cost <= 1.50) if mean_cost is not None else True,
    }

    return BenchmarkScorecard(
        benchmark_id=benchmark_id,
        code_pack_id=code_pack.manifest.pack_id,
        evaluated_cases=len(predictions),
        total_ground_truth_cases=len(ground_truths),
        violation_recall=round(recall, 4),
        violation_precision=round(precision, 4),
        violation_f1=round(f1, 4),
        citation_accuracy=round(cit_acc, 4),
        escalation_calibration=round(esc_cal, 4),
        over_escalation_rate=round(over_esc, 4),
        disposition_accuracy=round(disp_acc, 4),
        linear_mae_ft=round(lin_mae, 4),
        area_mape_pct=round(a_mape, 4),
        area_mae_sqft=round(a_mae, 4),
        mean_latency_seconds=round(mean_lat, 2) if mean_lat is not None else None,
        mean_cost_usd=round(mean_cost, 4) if mean_cost is not None else None,
        tp_violations=tp_viol,
        fn_violations=fn_viol,
        fp_violations=fp_viol,
        escalation_hits=esc_hits,
        escalation_total=esc_total,
        exit_criteria_checks=checks,
        passes_all_v1_targets=all(checks.values()),
        per_case=per_case,
    )


def format_scorecard_markdown(sc: BenchmarkScorecard, run_label: str = "Evaluation Run") -> str:
    """Render a clean Markdown benchmark report comparing results against PRD v1 targets."""
    gate_badge = "PASS" if sc.passes_all_v1_targets else "FAIL"
    lines = [
        f"# Benchmark Scorecard — {run_label}",
        "",
        f"- **Benchmark:** `{sc.benchmark_id}` (`{sc.evaluated_cases}/{sc.total_ground_truth_cases}` cases)",
        f"- **Code Pack:** `{sc.code_pack_id}`",
        f"- **PRD v1.0 Exit Gate:** **{gate_badge}**",
        "",
        "## Core Metrics vs. PRD v1.0 Targets",
        "",
        "| Metric | Result | PRD Target | Gate |",
        "| :--- | :---: | :---: | :---: |",
        f"| **Violation Recall** | {sc.violation_recall * 100:.1f}% (`{sc.tp_violations}/{sc.tp_violations + sc.fn_violations}`) | >= 95.0% | {'PASS' if sc.exit_criteria_checks['violation_recall_gte_95pct'] else 'FAIL'} |",
        f"| **Violation Precision** | {sc.violation_precision * 100:.1f}% (`{sc.tp_violations}/{sc.tp_violations + sc.fp_violations}`) | >= 85.0% | {'PASS' if sc.exit_criteria_checks['violation_precision_gte_85pct'] else 'FAIL'} |",
        f"| **Violation F1** | {sc.violation_f1 * 100:.1f}% | — | — |",
        f"| **Citation Accuracy** | {sc.citation_accuracy * 100:.1f}% | >= 98.0% | {'PASS' if sc.exit_criteria_checks['citation_accuracy_gte_98pct'] else 'FAIL'} |",
        f"| **Escalation Calibration** | {sc.escalation_calibration * 100:.1f}% (`{sc.escalation_hits}/{sc.escalation_total}`) | >= 90.0% | {'PASS' if sc.exit_criteria_checks['escalation_calibration_gte_90pct'] else 'FAIL'} |",
        f"| **Over-Escalation Rate** | {sc.over_escalation_rate * 100:.1f}% | Informational | — |",
        f"| **Disposition Accuracy** | {sc.disposition_accuracy * 100:.1f}% | Informational | — |",
        f"| **Extraction Linear MAE** | {sc.linear_mae_ft:.3f} ft | <= 0.250 ft | {'PASS' if sc.exit_criteria_checks['linear_mae_lte_0_25ft'] else 'FAIL'} |",
        f"| **Extraction Area MAPE** | {sc.area_mape_pct:.2f}% | <= 1.00% | {'PASS' if sc.exit_criteria_checks['area_mape_lte_1_0pct'] else 'FAIL'} |",
        "",
        "## Per-Case Summary",
        "",
        "| Case ID | Cohort | Expected Disposition | Predicted | TP / FN / FP | Esc (Hit/Tot) | Notes |",
        "| :--- | :--- | :--- | :--- | :---: | :---: | :--- |",
    ]
    for c in sc.per_case:
        note = "; ".join(c.errors[:2]) if c.errors else "Clean match"
        lines.append(
            f"| `{c.case_id}` | `{c.cohort}` | `{c.expected_disposition}` | `{c.predicted_disposition}` | "
            f"{c.tp_violations} / {c.fn_violations} / {c.fp_violations} | "
            f"{c.escalation_hits}/{c.escalation_total} | {note} |"
        )
    return "\n".join(lines) + "\n"
