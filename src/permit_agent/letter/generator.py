"""Correction Letter & Examiner Triage Memo Generator (FR-7 & Section 9).

Produces:
1. Applicant-facing Plan Review Correction Letter (Markdown) with exact SMC /
   SDCI Tip citations, plan sheet references, and actionable correction items,
   excluding unresolved internal `ESCALATE` notes per FR-7.
2. Internal Plan Examiner Triage Memo summarizing escalations, calculation
   traces, and visual bounding-box provenance.
"""

from __future__ import annotations

from datetime import date

from permit_agent.schemas import (
    ApplicationForm,
    ComplianceFinding,
    FindingStatus,
    OverallDisposition,
    SheetType,
)

PAGE_TO_SHEET_LABEL = {
    SheetType.COVER_SHEET: "Sheet G0.1 — Cover Sheet",
    SheetType.SITE_PLAN: "Sheet A1.0 — Architectural Site Plan",
    SheetType.FLOOR_PLAN: "Sheet A2.0 — DADU Floor Plan",
    SheetType.ELEVATIONS: "Sheet A3.0 — Exterior Elevations",
}


def _format_plan_reference(
    finding: ComplianceFinding,
    sheet_by_page: dict[int, SheetType],
) -> str:
    if finding.evidence is None:
        return "Submittal Package (General / Omitted Sheet)"
    pno = finding.evidence.source_page
    st = sheet_by_page.get(pno)
    sheet_str = PAGE_TO_SHEET_LABEL.get(st, f"Page {pno}") if st else f"Page {pno}"
    return f"`{finding.evidence.source_doc}` — {sheet_str} (Page {pno})"


def generate_correction_letter(
    form: ApplicationForm,
    findings: list[ComplianceFinding],
    disposition: OverallDisposition,
    sheet_by_page: dict[int, SheetType] | None = None,
    review_cycle: int = 1,
    review_date: str | None = None,
) -> str:
    """Draft a municipal-standard Plan Review Correction Letter in Markdown."""
    sheet_lookup = sheet_by_page or {}
    r_date = review_date or date.today().isoformat()

    fails = [f for f in findings if f.status == FindingStatus.FAIL]
    missing = [f for f in findings if f.status == FindingStatus.MISSING_INFO]
    escalations = [f for f in findings if f.status == FindingStatus.ESCALATE]
    passes = [f for f in findings if f.status == FindingStatus.PASS]

    applicant_deficiencies = fails + missing

    lines: list[str] = [
        "> **AI-Assisted Pre-Check — Not an Official Permit Determination**  ",
        "> *This draft review requires verification and sign-off by an authorized City of Seattle SDCI Plan Examiner prior to issuance.*",
        "",
        "# CITY OF SEATTLE — DEPARTMENT OF CONSTRUCTION & INSPECTIONS (SDCI)",
        "## PLAN REVIEW CORRECTION & COMPLETENESS LETTER",
        "",
        "| Field | Submittal Detail |",
        "| :--- | :--- |",
        f"| **Application ID** | `{form.application_id}` |",
        f"| **Project Address** | {form.site_address} |",
        f"| **Parcel APN** | `{form.parcel_apn}` |",
        f"| **Zoning District** | `{form.zoning_district}` |",
        f"| **Permit Type** | {'Residential Deck (SDCI Tip 312)' if form.permit_type == 'residential_deck' else 'Detached Accessory Dwelling Unit (DADU)'} |",
        f"| **Applicant** | {form.applicant_name} |",
        f"| **Review Cycle / Date** | Cycle #{review_cycle} — {r_date} |",
        f"| **Review Status** | **`{disposition.value}`** |",
        "",
        "---",
        "",
        "## 1. Executive Summary",
        "",
        f"SDCI initial zoning and submittal screening evaluated **{len(findings)}** applicable standards under Seattle Municipal Code (SMC) Title 23/25 and SDCI Submittal Tips:",
        f"- **Code Violations Requiring Revision (`FAIL`):** {len(fails)}",
        f"- **Incomplete Submittal Items (`MISSING_INFO`):** {len(missing)}",
        f"- **Items Routed for Specialist / Planner Verification:** {len(escalations)}",
        f"- **Standards Verified Compliant (`PASS`):** {len(passes)}",
        "",
    ]

    if applicant_deficiencies:
        lines.extend(
            [
                "## 2. Required Corrections & Submittal Deficiencies",
                "",
                "Please revise your architectural plan set and/or application package to address each item below and upload a complete corrected PDF plan set for Cycle #"
                + str(review_cycle + 1)
                + " review:",
                "",
            ]
        )
        for idx, item in enumerate(applicant_deficiencies, start=1):
            badge = "CODE VIOLATION" if item.status == FindingStatus.FAIL else "INCOMPLETE SUBMITTAL"
            plan_ref = _format_plan_reference(item, sheet_lookup)
            lines.extend(
                [
                    f"### Correction Item #{idx}: {item.citation.title} (`{badge}`)",
                    f"- **Issue:** {item.summary}",
                    f"- **Code Citation:** **{item.citation.section_id}** — *\"{item.citation.excerpt}\"*",
                    f"- **Plan Sheet Reference:** {plan_ref}",
                    f"- **Required Corrective Action:** {item.recommended_action or 'Revise drawings to demonstrate compliance with the cited code section.'}",
                    "",
                ]
            )
    else:
        lines.extend(
            [
                "## 2. Required Applicant Corrections",
                "",
                "No automated dimensional violations or completeness omissions were identified on the legible drawing sheets.",
                "",
            ]
        )

    if escalations:
        lines.extend(
            [
                "## 3. Items Pending City Plan Examiner / Specialist Verification",
                "",
                f"Please note that **{len(escalations)}** item(s) on this application involve discretionary overlays, historic/environmental verification, document discrepancies, or scan-legibility checks and have been routed directly to a human SDCI Plan Examiner prior to final determination.",
                "",
            ]
        )

    lines.extend(
        [
            "---",
            "*Prepared by SDCI Building Permit Review Copilot — Pending Human Plan Examiner Sign-Off.*",
        ]
    )
    return "\n".join(lines) + "\n"


def generate_examiner_triage_memo(
    form: ApplicationForm,
    findings: list[ComplianceFinding],
    disposition: OverallDisposition,
) -> str:
    """Generate an internal human reviewer memo detailing escalations and traces."""
    escalations = [f for f in findings if f.status == FindingStatus.ESCALATE]
    lines = [
        f"# Internal Plan Examiner Triage Memo — `{form.application_id}`",
        f"- **Disposition Queue:** `{disposition.value}`",
        f"- **Escalated Items Requiring Human Judgment:** {len(escalations)}",
        "",
    ]
    if not escalations:
        lines.append("All rules resolved deterministically without human escalation triggers.")
        return "\n".join(lines) + "\n"

    for idx, esc in enumerate(escalations, start=1):
        bbox_str = f"Page {esc.evidence.source_page}, bbox={esc.evidence.bbox}" if esc.evidence else "N/A"
        lines.extend(
            [
                f"### Escalation #{idx}: `{esc.rule_id}` ({esc.citation.section_id})",
                f"- **Reason:** {esc.summary}",
                f"- **Visual Provenance:** {bbox_str}",
                f"- **Suggested Examiner Action:** {esc.recommended_action or 'Inspect plan sheet and record manual determination.'}",
                "",
            ]
        )
    return "\n".join(lines) + "\n"
