"""CLI entrypoint for scoring agent predictions against the Seattle DADU benchmark.

Supports:
- `--predictions <dir_or_jsonl>`: Score real agent ReviewOutput predictions.
- `--verify-oracle`: Self-check harness using ground-truth oracle outputs (expects 100% pass).
- `--baseline-form-only`: Run a naive form-only baseline (ignores PDF drawings & escalations)
  to quantify why multimodal PDF plan extraction and escalation logic are needed.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from permit_agent.code_pack import CodePack, get_default_code_pack_dir
from permit_agent.eval.metrics import evaluate_predictions, format_scorecard_markdown
from permit_agent.schemas import (
    ApplicationForm,
    CodeCitation,
    ComplianceFinding,
    FindingStatus,
    GroundTruthCase,
    OverallDisposition,
    ReviewOutput,
)


def load_benchmark_cases(benchmark_dir: Path) -> list[GroundTruthCase]:
    cases_dir = benchmark_dir / "cases"
    if not cases_dir.exists():
        raise FileNotFoundError(
            f"Benchmark cases directory not found at {cases_dir}. "
            "Run `uv run permit-generate-benchmark` first."
        )
    cases: list[GroundTruthCase] = []
    for gt_file in sorted(cases_dir.glob("CASE-*/ground_truth.json")):
        cases.append(GroundTruthCase.model_validate_json(gt_file.read_text(encoding="utf-8")))
    return cases


def load_predictions_from_path(pred_path: Path) -> dict[str, ReviewOutput]:
    preds: dict[str, ReviewOutput] = {}
    if pred_path.is_dir():
        for f in sorted(pred_path.glob("*.json")):
            ro = ReviewOutput.model_validate_json(f.read_text(encoding="utf-8"))
            preds[ro.application_id] = ro
    elif pred_path.suffix == ".jsonl":
        for line in pred_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                ro = ReviewOutput.model_validate_json(line)
                preds[ro.application_id] = ro
    else:
        raw = json.loads(pred_path.read_text(encoding="utf-8"))
        items = raw.values() if isinstance(raw, dict) else raw
        for item in items:
            ro = ReviewOutput.model_validate(item)
            preds[ro.application_id] = ro
    return preds


def build_oracle_predictions(
    ground_truths: list[GroundTruthCase], code_pack: CodePack
) -> dict[str, ReviewOutput]:
    """Construct perfect ReviewOutput objects from ground truth to verify scorer calibration."""
    outputs: dict[str, ReviewOutput] = {}
    for gt in ground_truths:
        gt_by_rule = {item.rule_id: item for item in gt.expected_non_pass_findings}
        findings: list[ComplianceFinding] = []
        for idx, rule in enumerate(code_pack.rules, start=1):
            label = gt_by_rule.get(rule.rule_id)
            status = label.expected_status if label else FindingStatus.PASS
            summary = label.reason if label else f"{rule.title} satisfied."
            findings.append(
                ComplianceFinding(
                    finding_id=f"F-{idx:03d}",
                    rule_id=rule.rule_id,
                    category=rule.category,
                    status=status,
                    severity=rule.severity,
                    summary=summary,
                    citation=CodeCitation(
                        section_id=rule.section_id,
                        title=rule.title,
                        excerpt=rule.excerpt,
                        corpus_file=rule.corpus_file,
                    ),
                )
            )
        outputs[gt.case_id] = ReviewOutput(
            application_id=gt.case_id,
            overall_disposition=gt.expected_disposition,
            extracted_facts=dict(gt.true_plan_facts),
            findings=findings,
            latency_seconds=1.0,
            cost_usd=0.0,
        )
    return outputs


def build_naive_form_only_predictions(
    benchmark_dir: Path, code_pack: CodePack
) -> dict[str, ReviewOutput]:
    """Simulate a naive non-vision checker that blindly trusts application_form.json
    without inspecting PDF sheets, catching missing sheets, detecting degraded scans,
    or escalating discretionary overlays.
    """
    outputs: dict[str, ReviewOutput] = {}
    for form_path in sorted((benchmark_dir / "cases").glob("CASE-*/application_form.json")):
        form = ApplicationForm.model_validate_json(form_path.read_text(encoding="utf-8"))
        total_units = 1 + form.existing_adu_count + 1
        garage_excl = min(form.attached_garage_sqft, 250.0)
        bike_excl = min(form.bike_storage_sqft, 35.0)
        chargeable_gfa = form.proposed_dadu_gfa_sqft - garage_excl - bike_excl
        cov_pct = (
            (
                form.existing_house_footprint_sqft
                + form.existing_other_structures_footprint_sqft
                + form.proposed_dadu_footprint_sqft
            )
            / form.lot_area_sqft
        ) * 100.0
        max_ridge = 37.0 if form.roof_pitch_rise_per_12 >= 4.0 else 32.0
        req_front = 10.0 if total_units >= 3 else 15.0
        req_rear = 0.0 if form.abuts_alley else 5.0

        verdicts: dict[str, FindingStatus] = {
            "COMP_APPLICANT_SIGNATURE": FindingStatus.PASS if form.applicant_signed else FindingStatus.FAIL,
            "ELIG_ZONING_DISTRICT": FindingStatus.PASS
            if form.zoning_district in ("NR1", "NR2", "NR3", "RSL")
            else FindingStatus.FAIL,
            "ELIG_MAX_ADU_COUNT": FindingStatus.PASS if (form.existing_adu_count + 1) <= 2 else FindingStatus.FAIL,
            "AREA_MAX_GFA": FindingStatus.PASS if chargeable_gfa <= 1000.0 else FindingStatus.FAIL,
            "COV_MAX_LOT_COVERAGE": FindingStatus.PASS if cov_pct <= 50.0 else FindingStatus.FAIL,
            "HEIGHT_MAX_LIMIT": FindingStatus.PASS
            if (form.proposed_base_height_ft <= 32.0 and form.proposed_ridge_height_ft <= max_ridge)
            else FindingStatus.FAIL,
            "SETBACK_FRONT": FindingStatus.PASS if form.front_setback_ft >= req_front else FindingStatus.FAIL,
            "SETBACK_REAR": FindingStatus.PASS if form.rear_setback_ft >= req_rear else FindingStatus.FAIL,
            "SETBACK_SIDE_MIN": FindingStatus.PASS if form.side_setback_min_ft >= 3.0 else FindingStatus.FAIL,
            "SETBACK_SIDE_AVG": FindingStatus.PASS if form.side_setback_avg_ft >= 5.0 else FindingStatus.FAIL,
            "SETBACK_BUILDING_SEPARATION": FindingStatus.PASS
            if form.building_separation_ft >= 5.0
            else FindingStatus.FAIL,
            "ACCESS_PEDESTRIAN_PATH": FindingStatus.PASS
            if form.pedestrian_path_width_ft >= 3.0
            else FindingStatus.FAIL,
        }

        findings: list[ComplianceFinding] = []
        any_fail = False
        for idx, rule in enumerate(code_pack.rules, start=1):
            st = verdicts.get(rule.rule_id, FindingStatus.PASS)
            if st == FindingStatus.FAIL:
                any_fail = True
            findings.append(
                ComplianceFinding(
                    finding_id=f"F-{idx:03d}",
                    rule_id=rule.rule_id,
                    category=rule.category,
                    status=st,
                    severity=rule.severity,
                    summary=f"Form-only evaluation: {st.value}",
                    citation=CodeCitation(
                        section_id=rule.section_id,
                        title=rule.title,
                        excerpt=rule.excerpt,
                        corpus_file=rule.corpus_file,
                    ),
                )
            )

        disp = (
            OverallDisposition.CORRECTIONS_REQUIRED
            if any_fail
            else OverallDisposition.READY_FOR_VERIFICATION
        )
        outputs[form.application_id] = ReviewOutput(
            application_id=form.application_id,
            overall_disposition=disp,
            extracted_facts=form.model_dump(),
            findings=findings,
            latency_seconds=0.05,
            cost_usd=0.0,
        )
    return outputs


def main() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    default_bench = repo_root / "benchmarks" / "seattle_wa_dadu_v1"

    parser = argparse.ArgumentParser(description="Evaluate Building Permit Review Agent benchmark.")
    parser.add_argument("--benchmark-dir", type=Path, default=default_bench)
    parser.add_argument("--code-pack-dir", type=Path, default=get_default_code_pack_dir())
    parser.add_argument("--predictions", type=Path, help="Directory or JSON/JSONL of ReviewOutputs.")
    parser.add_argument("--verify-oracle", action="store_true", help="Run ground-truth oracle self-check.")
    parser.add_argument(
        "--baseline-form-only",
        action="store_true",
        help="Run naive form-only baseline (no PDF vision, no escalation).",
    )
    parser.add_argument("--output-md", type=Path, help="Optional path to save Markdown scorecard.")
    parser.add_argument("--output-json", type=Path, help="Optional path to save JSON scorecard.")
    args = parser.parse_args()

    code_pack = CodePack.load(args.code_pack_dir)
    ground_truths = load_benchmark_cases(args.benchmark_dir)

    if args.verify_oracle:
        preds = build_oracle_predictions(ground_truths, code_pack)
        label = "Ground-Truth Oracle Self-Check"
    elif args.baseline_form_only:
        preds = build_naive_form_only_predictions(args.benchmark_dir, code_pack)
        label = "Phase 0 Baseline — Naive Form-Only Checker (No PDF Vision / No Escalation)"
    elif args.predictions:
        preds = load_predictions_from_path(args.predictions)
        label = f"Agent Predictions ({args.predictions.name})"
    else:
        parser.error("Specify one of --predictions, --verify-oracle, or --baseline-form-only.")
        return

    scorecard = evaluate_predictions(ground_truths, preds, code_pack)
    md = format_scorecard_markdown(scorecard, run_label=label)
    print(md)

    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(md, encoding="utf-8")
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(json.dumps(scorecard.to_dict(), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
