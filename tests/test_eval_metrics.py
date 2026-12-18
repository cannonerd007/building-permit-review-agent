"""Unit tests for the PRD Section 8.2 evaluation metrics engine."""

from pathlib import Path

from permit_agent.code_pack import CodePack, get_default_code_pack_dir
from permit_agent.eval.cli import (
    build_naive_form_only_predictions,
    build_oracle_predictions,
    load_benchmark_cases,
)
from permit_agent.eval.metrics import evaluate_predictions
from permit_agent.schemas import FindingStatus

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1"


def test_oracle_predictions_pass_all_prd_exit_targets() -> None:
    pack = CodePack.load(get_default_code_pack_dir())
    gts = load_benchmark_cases(BENCH_DIR)
    oracle = build_oracle_predictions(gts, pack)

    sc = evaluate_predictions(gts, oracle, pack)
    assert sc.violation_recall == 1.0
    assert sc.violation_precision == 1.0
    assert sc.citation_accuracy == 1.0
    assert sc.escalation_calibration == 1.0
    assert sc.over_escalation_rate == 0.0
    assert sc.disposition_accuracy == 1.0
    assert sc.linear_mae_ft == 0.0
    assert sc.area_mape_pct == 0.0
    assert sc.passes_all_v1_targets is True


def test_hallucinated_citations_and_missed_violations_penalized() -> None:
    pack = CodePack.load(get_default_code_pack_dir())
    gts = load_benchmark_cases(BENCH_DIR)
    preds = build_oracle_predictions(gts, pack)

    # Corrupt CASE-009 (missed SETBACK_REAR violation) and CASE-001 (false positive + bogus citation)
    for f in preds["CASE-009"].findings:
        if f.rule_id == "SETBACK_REAR":
            f.status = FindingStatus.PASS
    for f in preds["CASE-001"].findings:
        if f.rule_id == "AREA_MAX_GFA":
            f.status = FindingStatus.FAIL
            f.citation.section_id = "SMC 99.99.999"

    preds["CASE-001"].extracted_facts["rear_setback_ft"] = 18.0  # +10.0 ft error

    sc = evaluate_predictions(gts, preds, pack)
    assert sc.fn_violations == 1
    assert sc.fp_violations == 1
    assert sc.violation_recall < 1.0
    assert sc.violation_precision < 1.0
    assert sc.citation_accuracy < 1.0
    assert sc.linear_mae_ft > 0.0


def test_naive_form_only_baseline_fails_escalation_and_hidden_plan_defects() -> None:
    pack = CodePack.load(get_default_code_pack_dir())
    gts = load_benchmark_cases(BENCH_DIR)
    naive = build_naive_form_only_predictions(BENCH_DIR, pack)

    sc = evaluate_predictions(gts, naive, pack)
    # Naive form-only checker misses CASE-024 plan violations and 100% of escalations/missing sheets
    assert sc.fn_violations >= 2
    assert sc.escalation_calibration < 0.10
    assert sc.passes_all_v1_targets is False
