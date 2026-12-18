"""Integrity tests for the 28-case Seattle Detached ADU benchmark dataset."""

import json
from pathlib import Path

import pymupdf as fitz

from permit_agent.code_pack import CodePack, get_default_code_pack_dir
from permit_agent.schemas import ApplicationForm, GroundTruthCase

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = REPO_ROOT / "benchmarks" / "seattle_wa_dadu_v1"


def test_benchmark_manifest_and_cohort_distribution() -> None:
    manifest = json.loads((BENCH_DIR / "dataset_manifest.json").read_text(encoding="utf-8"))
    assert manifest["total_cases"] == 28
    assert manifest["cohort_counts"] == {
        "compliant": 8,
        "single_violation": 10,
        "multi_violation": 5,
        "edge_escalation": 5,
    }


def test_all_28_pdf_packages_and_ground_truth_alignment() -> None:
    pack = CodePack.load(get_default_code_pack_dir())
    case_dirs = sorted((BENCH_DIR / "cases").glob("CASE-*"))
    assert len(case_dirs) == 28

    for cdir in case_dirs:
        form = ApplicationForm.model_validate_json(
            (cdir / "application_form.json").read_text(encoding="utf-8")
        )
        gt = GroundTruthCase.model_validate_json(
            (cdir / "ground_truth.json").read_text(encoding="utf-8")
        )
        assert form.application_id == gt.case_id

        # Every ground-truth rule & citation must match the Code Pack
        for item in gt.expected_non_pass_findings:
            assert item.rule_id in pack.rules_by_id
            assert item.expected_section_id == pack.rules_by_id[item.rule_id].section_id

        # Validate PDF structure
        pdf_path = cdir / "plan_set.pdf"
        assert pdf_path.exists() and pdf_path.stat().st_size > 1500
        doc = fitz.open(str(pdf_path))
        expected_pages = 3 if gt.case_id == "CASE-022" else 4
        assert len(doc) == expected_pages
        doc.close()


def test_special_edge_cases_in_pdfs() -> None:
    # CASE-024: Form says 28.0 ft height & 6.0 ft rear, PDF Elevation/Site sheets draw 34.5 ft & 3.8 ft
    c24 = BENCH_DIR / "cases" / "CASE-024"
    form24 = ApplicationForm.model_validate_json(
        (c24 / "application_form.json").read_text(encoding="utf-8")
    )
    assert form24.proposed_ridge_height_ft == 28.0
    assert form24.rear_setback_ft == 6.0
    doc24 = fitz.open(str(c24 / "plan_set.pdf"))
    site_text = doc24[1].get_text()
    elev_text = doc24[3].get_text()
    assert "REAR SETBACK: 3.8 FT" in site_text
    assert "MAX RIDGE HEIGHT: 34.5 FT" in elev_text
    doc24.close()

    # CASE-028: Degraded raster site plan has ZERO vector text and 1 embedded raster image
    c28 = BENCH_DIR / "cases" / "CASE-028"
    doc28 = fitz.open(str(c28 / "plan_set.pdf"))
    raster_page = doc28[1]
    assert raster_page.get_text().strip() == ""
    assert len(raster_page.get_images()) == 1
    doc28.close()
