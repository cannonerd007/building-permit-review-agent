"""Cycle-2 Plan Resubmission Diffing Engine (Phase 3 / v1.5 Pilot Feature).

Compares a Cycle #1 `ReviewOutput` against a Cycle #2 revised submittal
`ReviewOutput` to automatically verify:
1. Which Cycle #1 violations / missing items / escalations were resolved (`PASS`).
2. Which Cycle #1 deficiencies remain unresolved.
3. Whether any new code regressions were introduced on previously compliant rules.
4. Exact before-vs-after dimensional changes across architectural plan sheets.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from permit_agent.schemas import FindingStatus, OverallDisposition, ReviewOutput


class FactDelta(BaseModel):
    field: str
    cycle1_value: Any
    cycle2_value: Any
    numeric_delta: float | None = None


class RuleTransition(BaseModel):
    rule_id: str
    section_id: str
    title: str
    cycle1_status: FindingStatus
    cycle2_status: FindingStatus
    cycle1_summary: str
    cycle2_summary: str


class ResubmissionDiffReport(BaseModel):
    application_id: str
    cycle1_disposition: OverallDisposition
    cycle2_disposition: OverallDisposition
    resolved_items: list[RuleTransition] = Field(default_factory=list)
    unresolved_items: list[RuleTransition] = Field(default_factory=list)
    new_regressions: list[RuleTransition] = Field(default_factory=list)
    fact_deltas: list[FactDelta] = Field(default_factory=list)
    all_deficiencies_resolved: bool
    summary_markdown: str


def compare_review_cycles(
    cycle1: ReviewOutput,
    cycle2: ReviewOutput,
) -> ResubmissionDiffReport:
    """Compare Cycle #1 and Cycle #2 ReviewOutputs and generate a verification report."""
    c1_by_rule = {f.rule_id: f for f in cycle1.findings}
    c2_by_rule = {f.rule_id: f for f in cycle2.findings}

    resolved: list[RuleTransition] = []
    unresolved: list[RuleTransition] = []
    regressions: list[RuleTransition] = []

    all_rules = list(dict.fromkeys([*c1_by_rule.keys(), *c2_by_rule.keys()]))
    for rid in all_rules:
        f1 = c1_by_rule.get(rid)
        f2 = c2_by_rule.get(rid)
        if f1 is None or f2 is None:
            continue

        tr = RuleTransition(
            rule_id=rid,
            section_id=f2.citation.section_id,
            title=f2.citation.title,
            cycle1_status=f1.status,
            cycle2_status=f2.status,
            cycle1_summary=f1.summary,
            cycle2_summary=f2.summary,
        )

        if f1.status != FindingStatus.PASS and f2.status == FindingStatus.PASS:
            resolved.append(tr)
        elif f1.status != FindingStatus.PASS and f2.status != FindingStatus.PASS:
            unresolved.append(tr)
        elif f1.status == FindingStatus.PASS and f2.status != FindingStatus.PASS:
            regressions.append(tr)

    # Compute fact deltas across all extracted architectural facts
    fact_keys = sorted(set(cycle1.extracted_facts.keys()) | set(cycle2.extracted_facts.keys()))
    deltas: list[FactDelta] = []
    for k in fact_keys:
        v1 = cycle1.extracted_facts.get(k)
        v2 = cycle2.extracted_facts.get(k)
        if v1 == v2:
            continue
        num_delta: float | None = None
        if (
            isinstance(v1, (int, float))
            and not isinstance(v1, bool)
            and isinstance(v2, (int, float))
            and not isinstance(v2, bool)
        ):
            num_delta = round(float(v2) - float(v1), 4)
            if abs(num_delta) < 1e-6:
                continue
        deltas.append(
            FactDelta(
                field=k,
                cycle1_value=v1,
                cycle2_value=v2,
                numeric_delta=num_delta,
            )
        )

    all_clear = len(unresolved) == 0 and len(regressions) == 0
    md = _format_diff_markdown(
        app_id=cycle2.application_id,
        c1_disp=cycle1.overall_disposition,
        c2_disp=cycle2.overall_disposition,
        resolved=resolved,
        unresolved=unresolved,
        regressions=regressions,
        deltas=deltas,
        all_clear=all_clear,
    )

    return ResubmissionDiffReport(
        application_id=cycle2.application_id,
        cycle1_disposition=cycle1.overall_disposition,
        cycle2_disposition=cycle2.overall_disposition,
        resolved_items=resolved,
        unresolved_items=unresolved,
        new_regressions=regressions,
        fact_deltas=deltas,
        all_deficiencies_resolved=all_clear,
        summary_markdown=md,
    )


def _format_diff_markdown(
    app_id: str,
    c1_disp: OverallDisposition,
    c2_disp: OverallDisposition,
    resolved: list[RuleTransition],
    unresolved: list[RuleTransition],
    regressions: list[RuleTransition],
    deltas: list[FactDelta],
    all_clear: bool,
) -> str:
    verdict = (
        "ALL CYCLE #1 DEFICIENCIES RESOLVED — READY FOR EXAMINER VERIFICATION"
        if all_clear
        else "ADDITIONAL CORRECTIONS OR EXAMINER REVIEW STILL REQUIRED"
    )
    lines = [
        "> **AI-Assisted Cycle #2 Resubmission Verification — Pending Plan Examiner Sign-Off**",
        "",
        f"# CYCLE #2 RESUBMISSION DIFF REPORT — `{app_id}`",
        "",
        f"- **Cycle #1 Disposition:** `{c1_disp.value}`",
        f"- **Cycle #2 Disposition:** **`{c2_disp.value}`**",
        f"- **Verification Outcome:** **{verdict}**",
        f"- **Deficiencies Resolved:** {len(resolved)}  |  **Remaining Unresolved:** {len(unresolved)}  |  **New Regressions:** {len(regressions)}",
        "",
    ]

    if deltas:
        lines.extend(
            [
                "## 1. Detected Plan Dimension & Submittal Changes",
                "",
                "| Architectural Fact | Cycle #1 Value | Cycle #2 Value | Delta |",
                "| :--- | :---: | :---: | :---: |",
            ]
        )
        for d in deltas:
            d_str = f"{d.numeric_delta:+.2f}" if d.numeric_delta is not None else "changed"
            lines.append(f"| `{d.field}` | `{d.cycle1_value}` | `{d.cycle2_value}` | `{d_str}` |")
        lines.append("")

    if resolved:
        lines.append("## 2. Verified Resolved Items")
        lines.append("")
        for r in resolved:
            lines.append(
                f"- **`{r.rule_id}` ({r.section_id})**: `{r.cycle1_status.value} -> PASS` — {r.cycle2_summary}"
            )
        lines.append("")

    if unresolved:
        lines.append("## 3. Unresolved Cycle #1 Items")
        lines.append("")
        for u in unresolved:
            lines.append(
                f"- **`{u.rule_id}` ({u.section_id})**: `{u.cycle1_status.value} -> {u.cycle2_status.value}` — {u.cycle2_summary}"
            )
        lines.append("")

    if regressions:
        lines.append("## 4. New Regressions Introduced in Cycle #2")
        lines.append("")
        for reg in regressions:
            lines.append(
                f"- **`{reg.rule_id}` ({reg.section_id})**: `PASS -> {reg.cycle2_status.value}` — {reg.cycle2_summary}"
            )
        lines.append("")

    return "\n".join(lines) + "\n"
