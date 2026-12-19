"""SQLite Persistence & Database-Enforced Immutable Audit Trail (FR-8 & Section 9).

Stores permit applications, extracted facts, compliance findings, human reviewer
overrides, edited correction letters, examiner sign-offs, and an append-only
`audit_events` table protected by SQLite `BEFORE UPDATE` and `BEFORE DELETE`
abort triggers.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from permit_agent.agent.orchestrator import AgentRunArtifact, PermitReviewOrchestrator
from permit_agent.diff.resubmission import ResubmissionDiffReport, compare_review_cycles
from permit_agent.letter.generator import (
    generate_correction_letter,
    generate_examiner_triage_memo,
)
from permit_agent.schemas import (
    ApplicationForm,
    ComplianceFinding,
    FindingStatus,
    HumanReviewState,
    OverallDisposition,
    ReviewOutput,
    SheetType,
)

MANUAL_BASELINE_MINUTES_PER_APP = 75.0
COPILOT_REVIEW_MINUTES_PER_APP = 8.0


def get_default_db_path() -> Path:
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "data" / "permit_reviews.sqlite3"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _compute_disposition_and_counts(
    findings: list[ComplianceFinding],
) -> tuple[OverallDisposition, dict[str, int]]:
    counts = {"FAIL": 0, "MISSING_INFO": 0, "ESCALATE": 0, "PASS": 0}
    for f in findings:
        counts[f.status.value] = counts.get(f.status.value, 0) + 1

    if counts["ESCALATE"] > 0:
        disp = OverallDisposition.NEEDS_HUMAN_JUDGMENT
    elif counts["FAIL"] > 0 or counts["MISSING_INFO"] > 0:
        disp = OverallDisposition.CORRECTIONS_REQUIRED
    else:
        disp = OverallDisposition.READY_FOR_VERIFICATION
    return disp, counts


class ReviewStore:
    """Persistent store backing the FastAPI Human-in-the-Loop Reviewer API."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else get_default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS applications (
                    application_id TEXT PRIMARY KEY,
                    site_address TEXT NOT NULL,
                    parcel_apn TEXT NOT NULL,
                    zoning_district TEXT NOT NULL,
                    applicant_name TEXT NOT NULL,
                    pdf_path TEXT NOT NULL,
                    form_json TEXT NOT NULL,
                    sheets_json TEXT NOT NULL,
                    discrepancies_json TEXT NOT NULL,
                    review_output_json TEXT NOT NULL,
                    examiner_memo_markdown TEXT NOT NULL,
                    code_pack_version TEXT NOT NULL,
                    overall_disposition TEXT NOT NULL,
                    fail_count INTEGER NOT NULL,
                    missing_count INTEGER NOT NULL,
                    escalate_count INTEGER NOT NULL,
                    pass_count INTEGER NOT NULL,
                    signed_off INTEGER NOT NULL DEFAULT 0,
                    signed_off_by TEXT,
                    signed_off_at TEXT,
                    signoff_notes TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    application_id TEXT NOT NULL,
                    actor_type TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    timestamp_utc TEXT NOT NULL,
                    duration_ms REAL,
                    summary TEXT NOT NULL,
                    details_json TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_audit_app_id
                ON audit_events(application_id, event_id);

                CREATE TRIGGER IF NOT EXISTS prevent_audit_update
                BEFORE UPDATE ON audit_events
                BEGIN
                    SELECT RAISE(ABORT, 'audit_events table is immutable: UPDATE prohibited');
                END;

                CREATE TRIGGER IF NOT EXISTS prevent_audit_delete
                BEFORE DELETE ON audit_events
                BEGIN
                    SELECT RAISE(ABORT, 'audit_events table is immutable: DELETE prohibited');
                END;
                """
            )

    def count_applications(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM applications").fetchone()
            return int(row["cnt"]) if row else 0

    def upsert_agent_run(
        self,
        form: ApplicationForm,
        pdf_path: str | Path,
        artifact: AgentRunArtifact,
    ) -> None:
        ro = artifact.review_output
        disp, counts = _compute_disposition_and_counts(ro.findings)
        now = _utc_now()

        sheets_payload = [
            {
                "page_number": s.page_number,
                "sheet_type": s.sheet_type.value,
                "sheet_code": s.sheet_code,
                "is_raster_only": s.is_raster_only,
                "vector_char_count": s.vector_char_count,
                "image_count": s.image_count,
                "effective_raster_dpi": s.effective_raster_dpi,
                "confidence": s.confidence,
            }
            for s in artifact.extraction_bundle.classified_sheets
        ]
        discrepancies_payload = [
            d.model_dump() for d in artifact.extraction_bundle.plan_facts.discrepancies
        ]

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO applications (
                    application_id, site_address, parcel_apn, zoning_district,
                    applicant_name, pdf_path, form_json, sheets_json,
                    discrepancies_json, review_output_json, examiner_memo_markdown,
                    code_pack_version, overall_disposition, fail_count,
                    missing_count, escalate_count, pass_count, signed_off,
                    signed_off_by, signed_off_at, signoff_notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, NULL, NULL, ?, ?)
                ON CONFLICT(application_id) DO UPDATE SET
                    site_address = excluded.site_address,
                    parcel_apn = excluded.parcel_apn,
                    zoning_district = excluded.zoning_district,
                    applicant_name = excluded.applicant_name,
                    pdf_path = excluded.pdf_path,
                    form_json = excluded.form_json,
                    sheets_json = excluded.sheets_json,
                    discrepancies_json = excluded.discrepancies_json,
                    review_output_json = excluded.review_output_json,
                    examiner_memo_markdown = excluded.examiner_memo_markdown,
                    code_pack_version = excluded.code_pack_version,
                    overall_disposition = excluded.overall_disposition,
                    fail_count = excluded.fail_count,
                    missing_count = excluded.missing_count,
                    escalate_count = excluded.escalate_count,
                    pass_count = excluded.pass_count,
                    signed_off = 0,
                    signed_off_by = NULL,
                    signed_off_at = NULL,
                    signoff_notes = NULL,
                    updated_at = excluded.updated_at
                """,
                (
                    form.application_id,
                    form.site_address,
                    form.parcel_apn,
                    form.zoning_district,
                    form.applicant_name,
                    str(Path(pdf_path).resolve()),
                    form.model_dump_json(),
                    json.dumps(sheets_payload),
                    json.dumps(discrepancies_payload),
                    ro.model_dump_json(),
                    artifact.examiner_triage_memo_markdown,
                    artifact.code_pack_version,
                    disp.value,
                    counts["FAIL"],
                    counts["MISSING_INFO"],
                    counts["ESCALATE"],
                    counts["PASS"],
                    now,
                    now,
                ),
            )

            for ev in artifact.audit_trail:
                conn.execute(
                    """
                    INSERT INTO audit_events (
                        application_id, actor_type, actor_id, event_type,
                        timestamp_utc, duration_ms, summary, details_json
                    ) VALUES (?, 'AGENT', 'PermitReviewOrchestrator', ?, ?, ?, ?, ?)
                    """,
                    (
                        form.application_id,
                        ev.state,
                        ev.timestamp_utc,
                        ev.duration_ms,
                        ev.summary,
                        json.dumps({"tool_name": ev.tool_name, **ev.details}),
                    ),
                )

    def seed_from_benchmark_if_empty(
        self,
        benchmark_dir: str | Path | None = None,
        orchestrator: PermitReviewOrchestrator | None = None,
    ) -> int:
        """Seed all 28 Seattle DADU benchmark applications if the DB is currently empty."""
        if self.count_applications() > 0:
            return 0
        repo_root = Path(__file__).resolve().parents[3]
        bdir = Path(benchmark_dir) if benchmark_dir else (repo_root / "benchmarks" / "seattle_wa_dadu_v1")
        cases_dir = bdir / "cases"
        if not cases_dir.exists():
            return 0

        orch = orchestrator or PermitReviewOrchestrator()
        seeded = 0
        for cdir in sorted(cases_dir.glob("CASE-*")):
            form_path = cdir / "application_form.json"
            pdf_path = cdir / "plan_set.pdf"
            if not (form_path.exists() and pdf_path.exists()):
                continue
            form = ApplicationForm.model_validate_json(form_path.read_text(encoding="utf-8"))
            artifact = orch.review_application(form=form, pdf_path=pdf_path)
            self.upsert_agent_run(form=form, pdf_path=pdf_path, artifact=artifact)
            seeded += 1
        return seeded

    def list_applications(
        self,
        disposition_filter: str | None = None,
        permit_type_filter: str | None = None,
        signed_off_only: bool = False,
        search: str | None = None,
    ) -> dict[str, Any]:
        with self._connect() as conn:
            all_rows = conn.execute(
                "SELECT * FROM applications ORDER BY application_id ASC"
            ).fetchall()

        total = len(all_rows)
        kpi_needs_human = sum(
            1 for r in all_rows if r["overall_disposition"] == OverallDisposition.NEEDS_HUMAN_JUDGMENT.value
        )
        kpi_corrections = sum(
            1 for r in all_rows if r["overall_disposition"] == OverallDisposition.CORRECTIONS_REQUIRED.value
        )
        kpi_ready = sum(
            1 for r in all_rows if r["overall_disposition"] == OverallDisposition.READY_FOR_VERIFICATION.value
        )
        kpi_signed_off = sum(1 for r in all_rows if int(r["signed_off"]) == 1)

        latencies: list[float] = []
        items: list[dict[str, Any]] = []
        q = search.strip().lower() if search else ""

        for r in all_rows:
            ro = json.loads(r["review_output_json"])
            row_permit_type = ro.get("permit_type", "detached_adu")
            if ro.get("latency_seconds") is not None:
                latencies.append(float(ro["latency_seconds"]))

            if permit_type_filter and permit_type_filter != "ALL":
                if row_permit_type != permit_type_filter:
                    continue
            if signed_off_only and int(r["signed_off"]) != 1:
                continue
            if disposition_filter and disposition_filter != "ALL":
                if r["overall_disposition"] != disposition_filter:
                    continue
            if q:
                haystack = (
                    f"{r['application_id']} {r['site_address']} "
                    f"{r['parcel_apn']} {r['zoning_district']} {r['applicant_name']} {row_permit_type}"
                ).lower()
                if q not in haystack:
                    continue

            items.append(
                {
                    "application_id": r["application_id"],
                    "permit_type": row_permit_type,
                    "site_address": r["site_address"],
                    "parcel_apn": r["parcel_apn"],
                    "zoning_district": r["zoning_district"],
                    "applicant_name": r["applicant_name"],
                    "overall_disposition": r["overall_disposition"],
                    "fail_count": int(r["fail_count"]),
                    "missing_count": int(r["missing_count"]),
                    "escalate_count": int(r["escalate_count"]),
                    "pass_count": int(r["pass_count"]),
                    "signed_off": bool(r["signed_off"]),
                    "signed_off_by": r["signed_off_by"],
                    "signed_off_at": r["signed_off_at"],
                    "latency_seconds": ro.get("latency_seconds"),
                    "updated_at": r["updated_at"],
                }
            )

        hours_saved = round(
            (total * (MANUAL_BASELINE_MINUTES_PER_APP - COPILOT_REVIEW_MINUTES_PER_APP)) / 60.0,
            1,
        )
        mean_latency = round(sum(latencies) / len(latencies), 3) if latencies else 0.0

        return {
            "kpis": {
                "total_applications": total,
                "needs_human_judgment": kpi_needs_human,
                "corrections_required": kpi_corrections,
                "ready_for_verification": kpi_ready,
                "signed_off_count": kpi_signed_off,
                "estimated_hours_saved": hours_saved,
                "mean_agent_latency_seconds": mean_latency,
            },
            "applications": items,
        }

    def get_application_detail(self, application_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Application '{application_id}' not found.")

            events = conn.execute(
                "SELECT * FROM audit_events WHERE application_id = ? ORDER BY event_id ASC",
                (application_id,),
            ).fetchall()

        return {
            "application_id": row["application_id"],
            "site_address": row["site_address"],
            "parcel_apn": row["parcel_apn"],
            "zoning_district": row["zoning_district"],
            "applicant_name": row["applicant_name"],
            "pdf_path": row["pdf_path"],
            "code_pack_version": row["code_pack_version"],
            "overall_disposition": row["overall_disposition"],
            "counts": {
                "FAIL": int(row["fail_count"]),
                "MISSING_INFO": int(row["missing_count"]),
                "ESCALATE": int(row["escalate_count"]),
                "PASS": int(row["pass_count"]),
            },
            "signed_off": bool(row["signed_off"]),
            "signed_off_by": row["signed_off_by"],
            "signed_off_at": row["signed_off_at"],
            "signoff_notes": row["signoff_notes"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "form": json.loads(row["form_json"]),
            "sheets": json.loads(row["sheets_json"]),
            "discrepancies": json.loads(row["discrepancies_json"]),
            "review_output": json.loads(row["review_output_json"]),
            "examiner_memo_markdown": row["examiner_memo_markdown"],
            "audit_events": [
                {
                    "event_id": int(e["event_id"]),
                    "actor_type": e["actor_type"],
                    "actor_id": e["actor_id"],
                    "event_type": e["event_type"],
                    "timestamp_utc": e["timestamp_utc"],
                    "duration_ms": e["duration_ms"],
                    "summary": e["summary"],
                    "details": json.loads(e["details_json"]),
                }
                for e in events
            ],
        }

    def override_finding(
        self,
        application_id: str,
        finding_id: str,
        new_status: FindingStatus,
        reviewer_id: str,
        reason: str,
        recommended_action: str | None = None,
        regenerate_letter: bool = True,
    ) -> dict[str, Any]:
        if not reviewer_id.strip():
            raise ValueError("reviewer_id is required for human finding overrides.")
        if not reason.strip():
            raise ValueError("override reason is required for auditability.")

        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Application '{application_id}' not found.")

            form = ApplicationForm.model_validate_json(row["form_json"])
            ro = ReviewOutput.model_validate_json(row["review_output_json"])
            sheets_raw = json.loads(row["sheets_json"])
            sheet_by_page = {int(s["page_number"]): SheetType(s["sheet_type"]) for s in sheets_raw}

            target: ComplianceFinding | None = next(
                (f for f in ro.findings if f.finding_id == finding_id), None
            )
            if target is None:
                raise KeyError(f"Finding '{finding_id}' not found on '{application_id}'.")

            old_status = target.status
            target.status = new_status
            if recommended_action is not None and recommended_action.strip():
                target.recommended_action = recommended_action.strip()
            target.human_review = HumanReviewState(
                status="RESOLVED" if old_status == FindingStatus.ESCALATE else "OVERRIDDEN",
                reviewer_id=reviewer_id.strip(),
                override_reason=reason.strip(),
            )

            new_disp, counts = _compute_disposition_and_counts(ro.findings)
            ro.overall_disposition = new_disp

            if regenerate_letter:
                ro.correction_letter_markdown = generate_correction_letter(
                    form=form,
                    findings=ro.findings,
                    disposition=new_disp,
                    sheet_by_page=sheet_by_page,
                )
            new_memo = generate_examiner_triage_memo(
                form=form,
                findings=ro.findings,
                disposition=new_disp,
            )

            now = _utc_now()
            # Changing findings invalidates any prior sign-off so examiner must re-verify
            conn.execute(
                """
                UPDATE applications
                SET review_output_json = ?,
                    examiner_memo_markdown = ?,
                    overall_disposition = ?,
                    fail_count = ?,
                    missing_count = ?,
                    escalate_count = ?,
                    pass_count = ?,
                    signed_off = 0,
                    signed_off_by = NULL,
                    signed_off_at = NULL,
                    updated_at = ?
                WHERE application_id = ?
                """,
                (
                    ro.model_dump_json(),
                    new_memo,
                    new_disp.value,
                    counts["FAIL"],
                    counts["MISSING_INFO"],
                    counts["ESCALATE"],
                    counts["PASS"],
                    now,
                    application_id,
                ),
            )

            conn.execute(
                """
                INSERT INTO audit_events (
                    application_id, actor_type, actor_id, event_type,
                    timestamp_utc, duration_ms, summary, details_json
                ) VALUES (?, 'HUMAN_REVIEWER', ?, 'HUMAN_FINDING_OVERRIDE', ?, NULL, ?, ?)
                """,
                (
                    application_id,
                    reviewer_id.strip(),
                    now,
                    f"Reviewer '{reviewer_id.strip()}' changed {target.finding_id} ({target.rule_id}) from {old_status.value} to {new_status.value}.",
                    json.dumps(
                        {
                            "finding_id": target.finding_id,
                            "rule_id": target.rule_id,
                            "previous_status": old_status.value,
                            "new_status": new_status.value,
                            "override_reason": reason.strip(),
                            "resulting_disposition": new_disp.value,
                        }
                    ),
                ),
            )

        return self.get_application_detail(application_id)

    def update_correction_letter(
        self,
        application_id: str,
        markdown: str,
        reviewer_id: str,
    ) -> dict[str, Any]:
        if not reviewer_id.strip():
            raise ValueError("reviewer_id is required to save letter edits.")

        with self._connect() as conn:
            row = conn.execute(
                "SELECT review_output_json FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Application '{application_id}' not found.")

            ro = ReviewOutput.model_validate_json(row["review_output_json"])
            prev_len = len(ro.correction_letter_markdown or "")
            ro.correction_letter_markdown = markdown
            now = _utc_now()

            conn.execute(
                "UPDATE applications SET review_output_json = ?, updated_at = ? WHERE application_id = ?",
                (ro.model_dump_json(), now, application_id),
            )
            conn.execute(
                """
                INSERT INTO audit_events (
                    application_id, actor_type, actor_id, event_type,
                    timestamp_utc, duration_ms, summary, details_json
                ) VALUES (?, 'HUMAN_REVIEWER', ?, 'HUMAN_LETTER_EDIT', ?, NULL, ?, ?)
                """,
                (
                    application_id,
                    reviewer_id.strip(),
                    now,
                    f"Reviewer '{reviewer_id.strip()}' edited Correction Letter ({prev_len} -> {len(markdown)} chars).",
                    json.dumps({"previous_chars": prev_len, "new_chars": len(markdown)}),
                ),
            )
        return self.get_application_detail(application_id)

    def regenerate_letter(self, application_id: str, reviewer_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT form_json, sheets_json, review_output_json FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Application '{application_id}' not found.")

            form = ApplicationForm.model_validate_json(row["form_json"])
            ro = ReviewOutput.model_validate_json(row["review_output_json"])
            sheets_raw = json.loads(row["sheets_json"])
            sheet_by_page = {int(s["page_number"]): SheetType(s["sheet_type"]) for s in sheets_raw}

            ro.correction_letter_markdown = generate_correction_letter(
                form=form,
                findings=ro.findings,
                disposition=ro.overall_disposition,
                sheet_by_page=sheet_by_page,
            )
            now = _utc_now()
            conn.execute(
                "UPDATE applications SET review_output_json = ?, updated_at = ? WHERE application_id = ?",
                (ro.model_dump_json(), now, application_id),
            )
            conn.execute(
                """
                INSERT INTO audit_events (
                    application_id, actor_type, actor_id, event_type,
                    timestamp_utc, duration_ms, summary, details_json
                ) VALUES (?, 'HUMAN_REVIEWER', ?, 'HUMAN_LETTER_REGENERATE', ?, NULL, ?, ?)
                """,
                (
                    application_id,
                    reviewer_id.strip() or "Examiner",
                    now,
                    "Regenerated Correction Letter from current findings state.",
                    json.dumps({}),
                ),
            )
        return self.get_application_detail(application_id)

    def sign_off_application(
        self,
        application_id: str,
        reviewer_id: str,
        notes: str = "",
    ) -> dict[str, Any]:
        """Record official human Plan Examiner sign-off (PRD Section 9 guardrail).

        Raises ValueError if any finding remains in unresolved `ESCALATE` state.
        """
        if not reviewer_id.strip():
            raise ValueError("reviewer_id is required for Plan Examiner sign-off.")

        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Application '{application_id}' not found.")

            if int(row["escalate_count"]) > 0:
                raise ValueError(
                    f"Cannot sign off '{application_id}': {row['escalate_count']} escalated item(s) "
                    "still require human examiner resolution."
                )

            ro = ReviewOutput.model_validate_json(row["review_output_json"])
            now = _utc_now()
            rev_clean = reviewer_id.strip()

            # Append examiner sign-off attestation footer to Correction Letter
            signoff_footer = (
                f"\n\n---\n**EXAMINER SIGN-OFF ATTESTATION:**  \n"
                f"Reviewed and verified by **{rev_clean}** (City of Seattle SDCI Plan Examiner) on `{now}`.  \n"
                + (f"Examiner Notes: *{notes.strip()}*\n" if notes.strip() else "")
            )
            current_md = ro.correction_letter_markdown or ""
            if "EXAMINER SIGN-OFF ATTESTATION:" not in current_md:
                ro.correction_letter_markdown = current_md.rstrip() + signoff_footer

            conn.execute(
                """
                UPDATE applications
                SET review_output_json = ?,
                    signed_off = 1,
                    signed_off_by = ?,
                    signed_off_at = ?,
                    signoff_notes = ?,
                    updated_at = ?
                WHERE application_id = ?
                """,
                (
                    ro.model_dump_json(),
                    rev_clean,
                    now,
                    notes.strip() or None,
                    now,
                    application_id,
                ),
            )
            conn.execute(
                """
                INSERT INTO audit_events (
                    application_id, actor_type, actor_id, event_type,
                    timestamp_utc, duration_ms, summary, details_json
                ) VALUES (?, 'HUMAN_REVIEWER', ?, 'HUMAN_FINAL_SIGNOFF', ?, NULL, ?, ?)
                """,
                (
                    application_id,
                    rev_clean,
                    now,
                    f"Plan Examiner '{rev_clean}' signed off review with disposition {row['overall_disposition']}.",
                    json.dumps(
                        {
                            "disposition": row["overall_disposition"],
                            "notes": notes.strip(),
                        }
                    ),
                ),
            )
        return self.get_application_detail(application_id)

    def record_resubmission(
        self,
        application_id: str,
        form: ApplicationForm,
        pdf_path: str | Path,
        artifact: AgentRunArtifact,
    ) -> tuple[dict[str, Any], ResubmissionDiffReport]:
        """Diff Cycle #1 against a revised Cycle #2 submittal, update store, and log audit event."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT review_output_json FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Application '{application_id}' not found for resubmission.")
            cycle1_ro = ReviewOutput.model_validate_json(row["review_output_json"])

        diff_report = compare_review_cycles(cycle1_ro, artifact.review_output)
        form.application_id = application_id
        artifact.review_output.application_id = application_id
        self.upsert_agent_run(form=form, pdf_path=pdf_path, artifact=artifact)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_events (
                    application_id, actor_type, actor_id, event_type,
                    timestamp_utc, duration_ms, summary, details_json
                ) VALUES (?, 'AGENT', 'ResubmissionDiffEngine', 'CYCLE2_RESUBMISSION_DIFF', ?, NULL, ?, ?)
                """,
                (
                    application_id,
                    _utc_now(),
                    (
                        f"Cycle #2 resubmission diff: {len(diff_report.resolved_items)} resolved, "
                        f"{len(diff_report.unresolved_items)} unresolved, "
                        f"{len(diff_report.new_regressions)} regression(s)."
                    ),
                    json.dumps(
                        {
                            "cycle1_disposition": diff_report.cycle1_disposition.value,
                            "cycle2_disposition": diff_report.cycle2_disposition.value,
                            "resolved_rules": [r.rule_id for r in diff_report.resolved_items],
                            "unresolved_rules": [r.rule_id for r in diff_report.unresolved_items],
                            "regression_rules": [r.rule_id for r in diff_report.new_regressions],
                            "fact_deltas": [d.model_dump() for d in diff_report.fact_deltas],
                        }
                    ),
                ),
            )

        return self.get_application_detail(application_id), diff_report

    def get_portfolio_analytics(self) -> dict[str, Any]:
        """Compute time-saved ROI metrics and top municipal code bottleneck leaderboard."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM applications ORDER BY application_id ASC").fetchall()

        total = len(rows)
        minutes_saved_per_app = MANUAL_BASELINE_MINUTES_PER_APP - COPILOT_REVIEW_MINUTES_PER_APP
        total_hours_saved = round((total * minutes_saved_per_app) / 60.0, 1)
        hourly_rate_usd = 85.0
        est_cost_savings_usd = round(total_hours_saved * hourly_rate_usd, 2)
        throughput_multiplier = round(
            MANUAL_BASELINE_MINUTES_PER_APP / COPILOT_REVIEW_MINUTES_PER_APP, 2
        )

        rule_stats: dict[str, dict[str, Any]] = {}
        zone_counts: dict[str, int] = {}
        disposition_counts: dict[str, int] = {
            OverallDisposition.READY_FOR_VERIFICATION.value: 0,
            OverallDisposition.CORRECTIONS_REQUIRED.value: 0,
            OverallDisposition.NEEDS_HUMAN_JUDGMENT.value: 0,
        }
        latencies_ms: list[float] = []

        for r in rows:
            z = r["zoning_district"]
            zone_counts[z] = zone_counts.get(z, 0) + 1
            d = r["overall_disposition"]
            disposition_counts[d] = disposition_counts.get(d, 0) + 1

            ro = ReviewOutput.model_validate_json(r["review_output_json"])
            if ro.latency_seconds is not None:
                latencies_ms.append(float(ro.latency_seconds) * 1000.0)

            for f in ro.findings:
                if f.rule_id not in rule_stats:
                    rule_stats[f.rule_id] = {
                        "rule_id": f.rule_id,
                        "section_id": f.citation.section_id,
                        "title": f.citation.title,
                        "category": f.category.value,
                        "fail_count": 0,
                        "missing_count": 0,
                        "escalate_count": 0,
                        "non_pass_total": 0,
                    }
                entry = rule_stats[f.rule_id]
                if f.status == FindingStatus.FAIL:
                    entry["fail_count"] += 1
                    entry["non_pass_total"] += 1
                elif f.status == FindingStatus.MISSING_INFO:
                    entry["missing_count"] += 1
                    entry["non_pass_total"] += 1
                elif f.status == FindingStatus.ESCALATE:
                    entry["escalate_count"] += 1
                    entry["non_pass_total"] += 1

        leaderboard = sorted(
            [v for v in rule_stats.values() if v["non_pass_total"] > 0],
            key=lambda item: (item["non_pass_total"], item["fail_count"]),
            reverse=True,
        )

        # Dynamically load latest computed benchmark scorecard from disk if available
        repo_root = Path(__file__).resolve().parents[3]
        scorecard_path = (
            repo_root
            / "benchmarks"
            / "seattle_wa_dadu_v1"
            / "runs"
            / "phase1_agent"
            / "scorecard.json"
        )
        if scorecard_path.exists():
            sc_raw = json.loads(scorecard_path.read_text(encoding="utf-8"))
            bench_cal = {
                "benchmark_id": sc_raw.get("benchmark_id", "seattle_wa_dadu_v1"),
                "cases_evaluated": int(sc_raw.get("evaluated_cases", 28)),
                "violation_recall_pct": round(float(sc_raw.get("violation_recall", 1.0)) * 100.0, 1),
                "violation_precision_pct": round(float(sc_raw.get("violation_precision", 1.0)) * 100.0, 1),
                "citation_accuracy_pct": round(float(sc_raw.get("citation_accuracy", 1.0)) * 100.0, 1),
                "escalation_calibration_pct": round(float(sc_raw.get("escalation_calibration", 1.0)) * 100.0, 1),
                "linear_mae_ft": round(float(sc_raw.get("linear_mae_ft", 0.0)), 3),
                "area_mape_pct": round(float(sc_raw.get("area_mape_pct", 0.0)), 2),
            }
        else:
            bench_cal = {
                "benchmark_id": "seattle_wa_dadu_v1",
                "cases_evaluated": 0,
                "violation_recall_pct": 0.0,
                "violation_precision_pct": 0.0,
                "citation_accuracy_pct": 0.0,
                "escalation_calibration_pct": 0.0,
                "linear_mae_ft": 0.0,
                "area_mape_pct": 0.0,
            }

        return {
            "roi": {
                "total_applications_reviewed": total,
                "manual_baseline_minutes_per_app": MANUAL_BASELINE_MINUTES_PER_APP,
                "copilot_examiner_minutes_per_app": COPILOT_REVIEW_MINUTES_PER_APP,
                "minutes_saved_per_app": minutes_saved_per_app,
                "time_reduction_pct": round(
                    (minutes_saved_per_app / MANUAL_BASELINE_MINUTES_PER_APP) * 100.0, 1
                ),
                "throughput_multiplier": throughput_multiplier,
                "total_staff_hours_saved": total_hours_saved,
                "loaded_examiner_hourly_rate_usd": hourly_rate_usd,
                "estimated_cost_savings_usd": est_cost_savings_usd,
                "mean_agent_runtime_ms": round(
                    sum(latencies_ms) / len(latencies_ms), 1
                )
                if latencies_ms
                else 0.0,
            },
            "disposition_breakdown": disposition_counts,
            "zone_breakdown": zone_counts,
            "rule_bottlenecks": leaderboard,
            "benchmark_calibration": bench_cal,
        }
