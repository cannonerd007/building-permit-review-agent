"""CLI entrypoints for running the Phase 1 Permit Review Agent on single cases or the full benchmark."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from permit_agent.agent.orchestrator import PermitReviewOrchestrator
from permit_agent.code_pack import (
    CodePack,
    get_code_pack_for_permit_type,
    get_default_code_pack_dir,
)
from permit_agent.diff.resubmission import compare_review_cycles
from permit_agent.eval.cli import load_benchmark_cases
from permit_agent.eval.metrics import evaluate_predictions, format_scorecard_markdown
from permit_agent.schemas import ApplicationForm, ReviewOutput


def review_single_cli() -> None:
    parser = argparse.ArgumentParser(
        description="Run Permit Review Agent on a single application package or raw PDF + Seattle address."
    )
    parser.add_argument("--case-dir", type=Path, help="Directory containing application_form.json and plan_set.pdf.")
    parser.add_argument("--form", type=Path, help="Optional path to application_form.json.")
    parser.add_argument("--pdf", type=Path, help="Path to architectural plan_set.pdf.")
    parser.add_argument("--address", type=str, help="Seattle street address for live GIS parcel & ECA lookup.")
    parser.add_argument("--apn", type=str, help="King County 10-digit Parcel PIN / APN for live GIS lookup.")
    parser.add_argument("--app-id", type=str, help="Optional custom Application ID for PDF-only review.")
    parser.add_argument(
        "--permit-type",
        type=str,
        default=None,
        choices=["detached_adu", "residential_deck"],
        help="Permit type Code Pack to apply (default: detached_adu or form.permit_type).",
    )
    parser.add_argument("--live-gis", action="store_true", help="Enable live Seattle ArcGIS parcel lookup.")
    parser.add_argument("--code-pack-dir", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, help="Optional directory to write JSON, letter, memo, and audit trail.")
    args = parser.parse_args()

    form: ApplicationForm | None = None
    if args.case_dir:
        form_path = args.case_dir / "application_form.json"
        pdf_path = args.case_dir / "plan_set.pdf"
        if form_path.exists():
            form = ApplicationForm.model_validate_json(form_path.read_text(encoding="utf-8"))
    elif args.pdf:
        pdf_path = args.pdf
        if args.form:
            form = ApplicationForm.model_validate_json(args.form.read_text(encoding="utf-8"))
    else:
        parser.error("Provide --case-dir or --pdf (with optional --form, --address, or --apn).")
        return

    if args.code_pack_dir is not None:
        code_pack = CodePack.load(args.code_pack_dir)
    else:
        resolved_permit_type = args.permit_type or (form.permit_type if form else "detached_adu")
        code_pack = get_code_pack_for_permit_type(resolved_permit_type)
    orchestrator = PermitReviewOrchestrator(code_pack=code_pack)
    use_gis = bool(args.live_gis or args.address or args.apn)
    artifact = orchestrator.review_application(
        pdf_path=pdf_path,
        form=form,
        site_address=args.address,
        parcel_apn=args.apn,
        application_id=args.app_id,
        lookup_live_gis=use_gis,
    )

    print(artifact.review_output.correction_letter_markdown)

    if args.out_dir:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "review_output.json").write_text(
            artifact.review_output.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        (args.out_dir / "correction_letter.md").write_text(
            artifact.review_output.correction_letter_markdown or "", encoding="utf-8"
        )
        (args.out_dir / "examiner_triage_memo.md").write_text(
            artifact.examiner_triage_memo_markdown, encoding="utf-8"
        )
        (args.out_dir / "audit_log.json").write_text(
            json.dumps(artifact.audit_dict(), indent=2) + "\n", encoding="utf-8"
        )


def run_benchmark_cli() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    default_bench = repo_root / "benchmarks" / "seattle_wa_dadu_v1"

    parser = argparse.ArgumentParser(
        description="Execute PermitReviewOrchestrator across all 28 benchmark cases and score against PRD targets."
    )
    parser.add_argument("--benchmark-dir", type=Path, default=default_bench)
    parser.add_argument("--code-pack-dir", type=Path, default=get_default_code_pack_dir())
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=default_bench / "runs" / "phase1_agent",
        help="Output directory for per-case ReviewOutputs, letters, and audit logs.",
    )
    parser.add_argument(
        "--scorecard-md",
        type=Path,
        default=default_bench / "phase1_agent_scorecard.md",
    )
    args = parser.parse_args()

    code_pack = CodePack.load(args.code_pack_dir)
    orchestrator = PermitReviewOrchestrator(code_pack=code_pack)
    ground_truths = load_benchmark_cases(args.benchmark_dir)

    predictions: dict[str, ReviewOutput] = {}
    preds_dir = args.out_dir / "predictions"
    letters_dir = args.out_dir / "letters"
    audits_dir = args.out_dir / "audit_logs"
    preds_dir.mkdir(parents=True, exist_ok=True)
    letters_dir.mkdir(parents=True, exist_ok=True)
    audits_dir.mkdir(parents=True, exist_ok=True)

    for gt in sorted(ground_truths, key=lambda c: c.case_id):
        cdir = args.benchmark_dir / "cases" / gt.case_id
        form = ApplicationForm.model_validate_json(
            (cdir / "application_form.json").read_text(encoding="utf-8")
        )
        pdf_path = cdir / "plan_set.pdf"
        artifact = orchestrator.review_application(form=form, pdf_path=pdf_path)

        ro = artifact.review_output
        predictions[gt.case_id] = ro

        (preds_dir / f"{gt.case_id}.json").write_text(
            ro.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        (letters_dir / f"{gt.case_id}_correction_letter.md").write_text(
            ro.correction_letter_markdown or "", encoding="utf-8"
        )
        (audits_dir / f"{gt.case_id}_audit.json").write_text(
            json.dumps(artifact.audit_dict(), indent=2) + "\n", encoding="utf-8"
        )

    scorecard = evaluate_predictions(ground_truths, predictions, code_pack)
    md = format_scorecard_markdown(
        scorecard,
        run_label="Phase 1 — Hybrid Vector/Zoomed-Crop Agent + Deterministic Rule Engine",
    )
    print(md)

    args.scorecard_md.parent.mkdir(parents=True, exist_ok=True)
    args.scorecard_md.write_text(md, encoding="utf-8")
    (args.out_dir / "scorecard.json").write_text(
        json.dumps(scorecard.to_dict(), indent=2) + "\n", encoding="utf-8"
    )


def diff_resubmission_cli() -> None:
    parser = argparse.ArgumentParser(
        description="Compare Cycle #1 and Cycle #2 permit submittals and verify resolved corrections."
    )
    parser.add_argument("--cycle1-dir", type=Path, required=True, help="Cycle #1 case directory.")
    parser.add_argument("--cycle2-dir", type=Path, required=True, help="Cycle #2 revised case directory.")
    parser.add_argument("--code-pack-dir", type=Path, default=get_default_code_pack_dir())
    parser.add_argument("--output-md", type=Path, help="Optional path to save Markdown diff report.")
    args = parser.parse_args()

    code_pack = CodePack.load(args.code_pack_dir)
    orch = PermitReviewOrchestrator(code_pack=code_pack)

    f1 = ApplicationForm.model_validate_json(
        (args.cycle1_dir / "application_form.json").read_text(encoding="utf-8")
    )
    f2 = ApplicationForm.model_validate_json(
        (args.cycle2_dir / "application_form.json").read_text(encoding="utf-8")
    )
    art1 = orch.review_application(form=f1, pdf_path=args.cycle1_dir / "plan_set.pdf")
    art2 = orch.review_application(form=f2, pdf_path=args.cycle2_dir / "plan_set.pdf")

    report = compare_review_cycles(art1.review_output, art2.review_output)
    print(report.summary_markdown)
    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(report.summary_markdown, encoding="utf-8")


def batch_triage_cli() -> None:
    """CLI (`permit-batch`) for bulk triaging a directory or `.zip` of permit submittals."""
    from permit_agent.batch.processor import BatchPermitProcessor
    from permit_agent.code_pack import get_code_pack_by_id

    parser = argparse.ArgumentParser(
        description="Batch-triage a folder or .zip archive of architectural PDF permit packages."
    )
    parser.add_argument("--input", type=Path, required=True, help="Directory or .zip archive of PDFs.")
    parser.add_argument("--code-pack-id", type=str, default="seattle_wa_dadu_2026")
    parser.add_argument("--output-json", type=Path, help="Optional path to save BatchTriageReport JSON.")
    args = parser.parse_args()

    pack = get_code_pack_by_id(args.code_pack_id)
    orch = PermitReviewOrchestrator(code_pack=pack)
    proc = BatchPermitProcessor(orchestrator=orch)

    if args.input.is_file() and args.input.suffix.lower() == ".zip":
        report = proc.process_zip_bytes(args.input.read_bytes())
    else:
        report = proc.process_directory(args.input)

    print(report.model_dump_json(indent=2))
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")


def compile_ordinance_cli() -> None:
    """CLI (`permit-compile-pack`) for compiling raw municipal ordinance text into a Code Pack."""
    from permit_agent.compiler.ordinance_compiler import (
        SAMPLE_PORTLAND_OR_ORDINANCE,
        OrdinanceCodePackCompiler,
        OrdinanceCompileRequest,
    )

    parser = argparse.ArgumentParser(
        description="Compile raw municipal zoning ordinance text into a grounded Code Pack."
    )
    parser.add_argument("--ordinance-file", type=Path, help="Markdown/text ordinance file (defaults to Portland OR sample).")
    parser.add_argument("--jurisdiction-slug", type=str, default="portland_or")
    parser.add_argument("--jurisdiction-name", type=str, default="City of Portland, OR")
    parser.add_argument("--out-root", type=Path, required=True, help="Target directory where <pack_id>/ will be created.")
    args = parser.parse_args()

    raw_text = (
        args.ordinance_file.read_text(encoding="utf-8")
        if args.ordinance_file
        else SAMPLE_PORTLAND_OR_ORDINANCE
    )
    compiler = OrdinanceCodePackCompiler()
    bundle = compiler.compile(
        OrdinanceCompileRequest(
            jurisdiction_slug=args.jurisdiction_slug,
            jurisdiction_name=args.jurisdiction_name,
            ordinance_markdown=raw_text,
        )
    )
    pack_dir = compiler.write_to_directory(bundle, args.out_root)
    print(f"Compiled & verified Code Pack '{bundle.pack_id}' -> {pack_dir}")


if __name__ == "__main__":
    run_benchmark_cli()
