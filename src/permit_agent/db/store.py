"""SQLite Persistence & Database-Enforced Immutable Audit Trail (FR-8 & Section 9).

Stores permit applications, extracted facts, compliance findings, human reviewer
overrides, edited correction letters, examiner sign-offs, and an append-only
`audit_events` table protected by SQLite `BEFORE UPDATE` and `BEFORE DELETE`
abort triggers.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from permit_agent.agent.orchestrator import AgentRunArtifact, PermitReviewOrchestrator
from permit_agent.auth.jwt_auth import (
    AuthenticatedUser,
    hash_password,
    validate_email_and_password,
    verify_password,
)
from permit_agent.cityhall.public_records import (
    PublicRecordsCopilot,
    PublicRecordsOutput,
    build_sample_pra_requests,
)
from permit_agent.cityhall.triage_311 import (
    Service311TriageAgent,
    Triage311Output,
    build_sample_311_requests,
)
from permit_agent.diff.resubmission import ResubmissionDiffReport, compare_review_cycles
from permit_agent.letter.generator import (
    _resolve_letterhead,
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


GENESIS_HASH = "0" * 64
_DUMMY_PASSWORD_HASH = hash_password("DummyTimingGuard!2026")
_ALLOWED_USER_ROLES = {"applicant", "permit_tech", "examiner", "supervisor", "admin"}


def _audit_row_hash(prev_hash: str, *fields: object) -> str:
    """Canonical SHA-256 link: H(prev || event fields). Shared by SQL trigger, backfill & verifier."""
    import hashlib

    canonical = "|".join(
        [str(prev_hash)] + ["" if f is None else str(f) for f in fields]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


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
        # Required so the audit-chain trigger may call the registered SHA-256 function.
        conn.execute("PRAGMA trusted_schema=ON;")
        conn.create_function("audit_sha256", -1, _audit_row_hash, deterministic=True)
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

                CREATE TABLE IF NOT EXISTS audit_chain (
                    event_id INTEGER PRIMARY KEY,
                    prev_hash TEXT NOT NULL,
                    row_hash TEXT NOT NULL
                );

                CREATE TRIGGER IF NOT EXISTS audit_chain_append
                AFTER INSERT ON audit_events
                BEGIN
                    INSERT INTO audit_chain (event_id, prev_hash, row_hash)
                    SELECT
                        NEW.event_id,
                        p.h,
                        audit_sha256(
                            p.h, NEW.event_id, NEW.application_id, NEW.actor_type,
                            NEW.actor_id, NEW.event_type, NEW.timestamp_utc,
                            NEW.duration_ms, NEW.summary, NEW.details_json
                        )
                    FROM (
                        SELECT COALESCE(
                            (SELECT row_hash FROM audit_chain ORDER BY event_id DESC LIMIT 1),
                            '0000000000000000000000000000000000000000000000000000000000000000'
                        ) AS h
                    ) AS p;
                END;

                CREATE TRIGGER IF NOT EXISTS prevent_chain_update
                BEFORE UPDATE ON audit_chain
                BEGIN
                    SELECT RAISE(ABORT, 'audit_chain table is immutable: UPDATE prohibited');
                END;

                CREATE TRIGGER IF NOT EXISTS prevent_chain_delete
                BEFORE DELETE ON audit_chain
                BEGIN
                    SELECT RAISE(ABORT, 'audit_chain table is immutable: DELETE prohibited');
                END;

                CREATE TABLE IF NOT EXISTS service_311_tickets (
                    request_id TEXT PRIMARY KEY,
                    output_json TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    assigned_department TEXT NOT NULL,
                    requires_escalation INTEGER NOT NULL,
                    signed_off INTEGER NOT NULL DEFAULT 0,
                    signed_off_by TEXT,
                    signed_off_at TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pra_requests (
                    request_id TEXT PRIMARY KEY,
                    output_json TEXT NOT NULL,
                    disposition TEXT NOT NULL,
                    requires_escalation INTEGER NOT NULL,
                    total_redactions INTEGER NOT NULL,
                    signed_off INTEGER NOT NULL DEFAULT 0,
                    signed_off_by TEXT,
                    signed_off_at TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    full_name TEXT NOT NULL,
                    studio_name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'applicant',
                    created_at TEXT NOT NULL
                );
                """
            )
            app_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(applications)").fetchall()
            }
            if "owner_user_id" not in app_cols:
                conn.execute("ALTER TABLE applications ADD COLUMN owner_user_id TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_apps_owner ON applications(owner_user_id)"
            )
            self._backfill_audit_chain(conn)

    def _backfill_audit_chain(self, conn: sqlite3.Connection) -> None:
        """Chain legacy events written before hashing existed (tail only: gaps are NOT healed)."""
        head = conn.execute(
            "SELECT event_id, row_hash FROM audit_chain ORDER BY event_id DESC LIMIT 1"
        ).fetchone()
        last_id = int(head["event_id"]) if head else 0
        prev = str(head["row_hash"]) if head else GENESIS_HASH
        rows = conn.execute(
            "SELECT event_id, application_id, actor_type, actor_id, event_type, "
            "timestamp_utc, duration_ms, summary, details_json FROM audit_events "
            "WHERE event_id > ? ORDER BY event_id ASC",
            (last_id,),
        ).fetchall()
        for r in rows:
            h = _audit_row_hash(
                prev, r["event_id"], r["application_id"], r["actor_type"], r["actor_id"],
                r["event_type"], r["timestamp_utc"], r["duration_ms"], r["summary"],
                r["details_json"],
            )
            conn.execute(
                "INSERT INTO audit_chain (event_id, prev_hash, row_hash) VALUES (?, ?, ?)",
                (r["event_id"], prev, h),
            )
            prev = h

    # ------------------------------------------------------------------
    # Phase 14 (v6.0) — Multi-Tenant Architect Studio Users & Ownership
    # ------------------------------------------------------------------

    def create_user(
        self,
        email: str,
        password: str,
        full_name: str,
        studio_name: str,
        role: str = "applicant",
    ) -> AuthenticatedUser:
        norm_email = validate_email_and_password(email, password)
        clean_name = full_name.strip()
        clean_studio = studio_name.strip()
        clean_role = role.strip().lower()
        if not clean_name or len(clean_name) > 120:
            raise ValueError("Full name must be between 1 and 120 characters.")
        if not clean_studio or len(clean_studio) > 120:
            raise ValueError("Studio / firm name must be between 1 and 120 characters.")
        if clean_role not in _ALLOWED_USER_ROLES:
            raise ValueError(f"Invalid user role '{role}'.")

        user_id = f"USR-{secrets.token_hex(8).upper()}"
        pw_hash = hash_password(password)
        now = _utc_now()

        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users (
                        user_id, email, password_hash, full_name, studio_name, role, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, norm_email, pw_hash, clean_name, clean_studio, clean_role, now),
                )
                conn.execute(
                    """
                    INSERT INTO audit_events (
                        application_id, actor_type, actor_id, event_type,
                        timestamp_utc, duration_ms, summary, details_json
                    ) VALUES ('SYSTEM_AUTH', 'USER', ?, 'STUDIO_USER_REGISTERED', ?, NULL, ?, ?)
                    """,
                    (
                        user_id,
                        now,
                        f"Registered studio account {user_id} ({clean_studio}, role={clean_role}).",
                        json.dumps({"studio_name": clean_studio, "role": clean_role}),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("An account with this email address already exists.") from exc

        return AuthenticatedUser(
            user_id=user_id,
            email=norm_email,
            full_name=clean_name,
            studio_name=clean_studio,
            role=clean_role,
        )

    def authenticate_user(self, email: str, password: str) -> AuthenticatedUser | None:
        norm_email = email.strip().lower()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE email = ?",
                (norm_email,),
            ).fetchone()

        if row is None:
            # Constant-work dummy scrypt verification prevents timing user-enumeration
            verify_password(password, _DUMMY_PASSWORD_HASH)
            return None

        if not verify_password(password, str(row["password_hash"])):
            return None

        return AuthenticatedUser(
            user_id=str(row["user_id"]),
            email=str(row["email"]),
            full_name=str(row["full_name"]),
            studio_name=str(row["studio_name"]),
            role=str(row["role"]),
        )

    def get_user_by_id(self, user_id: str) -> AuthenticatedUser | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        return AuthenticatedUser(
            user_id=str(row["user_id"]),
            email=str(row["email"]),
            full_name=str(row["full_name"]),
            studio_name=str(row["studio_name"]),
            role=str(row["role"]),
        )

    def get_application_owner(self, application_id: str) -> tuple[bool, str | None]:
        """Return `(exists, owner_user_id)` to guard against cross-tenant overwrite."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT owner_user_id FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
        if row is None:
            return False, None
        return True, (str(row["owner_user_id"]) if row["owner_user_id"] else None)

    def list_user_applications(self, owner_user_id: str) -> dict[str, Any]:
        """List applications strictly owned by `owner_user_id` (Multi-Tenant Studio Workspace)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM applications WHERE owner_user_id = ? ORDER BY updated_at DESC",
                (owner_user_id,),
            ).fetchall()

        items: list[dict[str, Any]] = []
        for r in rows:
            ro = json.loads(r["review_output_json"])
            items.append(
                {
                    "application_id": r["application_id"],
                    "jurisdiction": ro.get("jurisdiction", "seattle_wa"),
                    "permit_type": ro.get("permit_type", "detached_adu"),
                    "site_address": r["site_address"],
                    "parcel_apn": r["parcel_apn"],
                    "zoning_district": r["zoning_district"],
                    "applicant_name": r["applicant_name"],
                    "code_pack_version": r["code_pack_version"],
                    "overall_disposition": r["overall_disposition"],
                    "fail_count": int(r["fail_count"]),
                    "missing_count": int(r["missing_count"]),
                    "escalate_count": int(r["escalate_count"]),
                    "pass_count": int(r["pass_count"]),
                    "signed_off": bool(r["signed_off"]),
                    "signed_off_at": r["signed_off_at"],
                    "latency_seconds": ro.get("latency_seconds"),
                    "updated_at": r["updated_at"],
                }
            )

        return {
            "kpis": {
                "total_projects": len(items),
                "ready_for_verification": sum(
                    1
                    for x in items
                    if x["overall_disposition"] == OverallDisposition.READY_FOR_VERIFICATION.value
                ),
                "corrections_required": sum(
                    1
                    for x in items
                    if x["overall_disposition"] == OverallDisposition.CORRECTIONS_REQUIRED.value
                ),
                "needs_human_judgment": sum(
                    1
                    for x in items
                    if x["overall_disposition"] == OverallDisposition.NEEDS_HUMAN_JUDGMENT.value
                ),
                "signed_off_count": sum(1 for x in items if x["signed_off"]),
            },
            "projects": items,
        }

    def get_user_application_detail(
        self, application_id: str, owner_user_id: str
    ) -> dict[str, Any]:
        """Return studio project detail strictly enforcing `owner_user_id` isolation & FR-7 privacy."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Project '{application_id}' not found.")
        if row["owner_user_id"] != owner_user_id:
            raise PermissionError(
                "Access denied: project belongs to another studio workspace."
            )

        ro = json.loads(row["review_output_json"])
        # FR-7: Omit internal staff deliberation (`examiner_memo_markdown`), raw `pdf_path`, and `audit_events`
        sanitized_findings: list[dict[str, Any]] = []
        for f in ro.get("findings", []):
            fc = dict(f)
            if fc.get("status") == "ESCALATE":
                fc["recommended_action"] = (
                    "Routed to authorized Municipal Plan Examiner / Specialist for discretionary review."
                )
            sanitized_findings.append(fc)
        ro["findings"] = sanitized_findings

        return {
            "application_id": row["application_id"],
            "owner_user_id": row["owner_user_id"],
            "site_address": row["site_address"],
            "parcel_apn": row["parcel_apn"],
            "zoning_district": row["zoning_district"],
            "applicant_name": row["applicant_name"],
            "code_pack_version": row["code_pack_version"],
            "overall_disposition": row["overall_disposition"],
            "counts": {
                "FAIL": int(row["fail_count"]),
                "MISSING_INFO": int(row["missing_count"]),
                "ESCALATE": int(row["escalate_count"]),
                "PASS": int(row["pass_count"]),
            },
            "signed_off": bool(row["signed_off"]),
            "signed_off_at": row["signed_off_at"] if bool(row["signed_off"]) else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "sheets": json.loads(row["sheets_json"]),
            "discrepancies": json.loads(row["discrepancies_json"]),
            "review_output": ro,
        }

    def count_applications(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM applications").fetchone()
            return int(row["cnt"]) if row else 0

    def upsert_agent_run(
        self,
        form: ApplicationForm,
        pdf_path: str | Path,
        artifact: AgentRunArtifact,
        owner_user_id: str | None = None,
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
                    signed_off_by, signed_off_at, signoff_notes, created_at, updated_at,
                    owner_user_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, NULL, NULL, ?, ?, ?)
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
                    updated_at = excluded.updated_at,
                    owner_user_id = COALESCE(excluded.owner_user_id, applications.owner_user_id)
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
                    owner_user_id,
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

    def list_raw_portfolio_records(self) -> list[dict[str, Any]]:
        """Return parsed form, sheets, discrepancies, and review output for policy impact analysis."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT application_id, site_address, form_json, sheets_json, "
                "discrepancies_json, review_output_json FROM applications ORDER BY application_id ASC"
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "application_id": r["application_id"],
                    "site_address": r["site_address"],
                    "form": json.loads(r["form_json"]),
                    "sheets": json.loads(r["sheets_json"]),
                    "discrepancies": json.loads(r["discrepancies_json"]),
                    "review_output": json.loads(r["review_output_json"]),
                }
            )
        return out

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

            form = ApplicationForm.model_validate_json(row["form_json"])
            _, examiner_title, _ = _resolve_letterhead(form.jurisdiction)
            ro = ReviewOutput.model_validate_json(row["review_output_json"])
            now = _utc_now()
            rev_clean = reviewer_id.strip()

            # Append examiner sign-off attestation footer to Correction Letter
            signoff_footer = (
                f"\n\n---\n**EXAMINER SIGN-OFF ATTESTATION:**  \n"
                f"Reviewed and verified by **{rev_clean}** ({examiner_title}) on `{now}`.  \n"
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

    # ------------------------------------------------------------------
    # City Hall v2.0 — 311 Triage & Public Records (RCW 42.56) Store
    # ------------------------------------------------------------------

    def upsert_311_ticket(self, output: Triage311Output) -> dict[str, Any]:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO service_311_tickets (
                    request_id, output_json, priority, assigned_department,
                    requires_escalation, signed_off, signed_off_by, signed_off_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(request_id) DO UPDATE SET
                    output_json = excluded.output_json,
                    priority = excluded.priority,
                    assigned_department = excluded.assigned_department,
                    requires_escalation = excluded.requires_escalation,
                    signed_off = excluded.signed_off,
                    signed_off_by = excluded.signed_off_by,
                    signed_off_at = excluded.signed_off_at,
                    updated_at = excluded.updated_at
                """,
                (
                    output.request_id,
                    output.model_dump_json(),
                    output.priority,
                    output.assigned_department,
                    1 if output.requires_human_escalation else 0,
                    1 if output.signed_off else 0,
                    output.signed_off_by,
                    output.signed_off_at,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO audit_events (
                    application_id, actor_type, actor_id, event_type,
                    timestamp_utc, duration_ms, summary, details_json
                ) VALUES (?, 'AGENT', 'Service311TriageAgent', 'TRIAGE_311_REQUEST', ?, NULL, ?, ?)
                """,
                (
                    output.request_id,
                    now,
                    f"Triaged 311 ticket {output.request_id} -> {output.assigned_department} ({output.priority}, SLA {output.sla_hours}h).",
                    json.dumps(
                        {
                            "routing_rule_id": output.routing_rule_id,
                            "citation": output.citation.section_id,
                            "requires_human_escalation": output.requires_human_escalation,
                        }
                    ),
                ),
            )
        return output.model_dump()

    def list_311_tickets(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT output_json FROM service_311_tickets ORDER BY request_id DESC"
            ).fetchall()
        tickets = [json.loads(r["output_json"]) for r in rows]
        return {
            "summary": {
                "total": len(tickets),
                "emergency_p0": sum(1 for t in tickets if t["priority"] == "EMERGENCY_P0"),
                "needs_escalation": sum(1 for t in tickets if t["requires_human_escalation"] and not t["signed_off"]),
                "signed_off": sum(1 for t in tickets if t["signed_off"]),
            },
            "tickets": tickets,
        }

    def sign_off_311_ticket(
        self,
        request_id: str,
        officer_id: str,
        override_department: str | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        if not officer_id.strip():
            raise ValueError("officer_id is required for 311 dispatch sign-off.")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT output_json FROM service_311_tickets WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"311 ticket '{request_id}' not found.")

            out = Triage311Output.model_validate_json(row["output_json"])
            if override_department and override_department.strip():
                out.assigned_department = override_department.strip()
            now = _utc_now()
            out.signed_off = True
            out.signed_off_by = officer_id.strip()
            out.signed_off_at = now
            out.requires_human_escalation = False

            conn.execute(
                """
                UPDATE service_311_tickets
                SET output_json = ?, assigned_department = ?, requires_escalation = 0,
                    signed_off = 1, signed_off_by = ?, signed_off_at = ?, updated_at = ?
                WHERE request_id = ?
                """,
                (
                    out.model_dump_json(),
                    out.assigned_department,
                    out.signed_off_by,
                    now,
                    now,
                    request_id,
                ),
            )
            conn.execute(
                """
                INSERT INTO audit_events (
                    application_id, actor_type, actor_id, event_type,
                    timestamp_utc, duration_ms, summary, details_json
                ) VALUES (?, 'HUMAN_REVIEWER', ?, 'HUMAN_311_DISPATCH_SIGNOFF', ?, NULL, ?, ?)
                """,
                (
                    request_id,
                    out.signed_off_by,
                    now,
                    f"Dispatcher '{out.signed_off_by}' approved 311 dispatch to {out.assigned_department}.",
                    json.dumps({"notes": notes.strip(), "department": out.assigned_department}),
                ),
            )
        return out.model_dump()

    def upsert_pra_request(self, output: PublicRecordsOutput) -> dict[str, Any]:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO pra_requests (
                    request_id, output_json, disposition, requires_escalation,
                    total_redactions, signed_off, signed_off_by, signed_off_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(request_id) DO UPDATE SET
                    output_json = excluded.output_json,
                    disposition = excluded.disposition,
                    requires_escalation = excluded.requires_escalation,
                    total_redactions = excluded.total_redactions,
                    signed_off = excluded.signed_off,
                    signed_off_by = excluded.signed_off_by,
                    signed_off_at = excluded.signed_off_at,
                    updated_at = excluded.updated_at
                """,
                (
                    output.request_id,
                    output.model_dump_json(),
                    output.disposition,
                    1 if output.requires_human_escalation else 0,
                    output.total_redactions,
                    1 if output.signed_off else 0,
                    output.signed_off_by,
                    output.signed_off_at,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO audit_events (
                    application_id, actor_type, actor_id, event_type,
                    timestamp_utc, duration_ms, summary, details_json
                ) VALUES (?, 'AGENT', 'PublicRecordsCopilot', 'PROCESS_PRA_REDACTION', ?, NULL, ?, ?)
                """,
                (
                    output.request_id,
                    now,
                    f"Processed PRA request {output.request_id}: {output.total_redactions} redaction(s), disposition={output.disposition}.",
                    json.dumps(
                        {
                            "deadline": output.five_business_day_deadline,
                            "requires_human_escalation": output.requires_human_escalation,
                            "citations": [c.section_id for c in output.citations],
                        }
                    ),
                ),
            )
        return output.model_dump()

    def list_pra_requests(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT output_json FROM pra_requests ORDER BY request_id DESC"
            ).fetchall()
        items = [json.loads(r["output_json"]) for r in rows]
        return {
            "summary": {
                "total": len(items),
                "total_redactions": sum(int(x["total_redactions"]) for x in items),
                "needs_legal_escalation": sum(
                    1 for x in items if x["requires_human_escalation"] and not x["signed_off"]
                ),
                "signed_off": sum(1 for x in items if x["signed_off"]),
            },
            "requests": items,
        }

    def sign_off_pra_request(
        self,
        request_id: str,
        officer_id: str,
        resolution_note: str = "",
    ) -> dict[str, Any]:
        if not officer_id.strip():
            raise ValueError("officer_id is required for Public Records Act sign-off.")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT output_json FROM pra_requests WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"PRA request '{request_id}' not found.")

            out = PublicRecordsOutput.model_validate_json(row["output_json"])
            if out.requires_human_escalation and not resolution_note.strip():
                raise ValueError(
                    "A legal resolution_note is required to sign off a NEEDS_LEGAL_ESCALATION public records request."
                )
            now = _utc_now()
            out.signed_off = True
            out.signed_off_by = officer_id.strip()
            out.signed_off_at = now
            out.requires_human_escalation = False
            if resolution_note.strip():
                out.response_letter_markdown = (
                    out.response_letter_markdown.rstrip()
                    + f"\n\n---\n**PUBLIC DISCLOSURE OFFICER SIGN-OFF:** Verified by **{out.signed_off_by}** on `{now}`. Determination: *{resolution_note.strip()}*\n"
                )

            conn.execute(
                """
                UPDATE pra_requests
                SET output_json = ?, requires_escalation = 0, signed_off = 1,
                    signed_off_by = ?, signed_off_at = ?, updated_at = ?
                WHERE request_id = ?
                """,
                (out.model_dump_json(), out.signed_off_by, now, now, request_id),
            )
            conn.execute(
                """
                INSERT INTO audit_events (
                    application_id, actor_type, actor_id, event_type,
                    timestamp_utc, duration_ms, summary, details_json
                ) VALUES (?, 'HUMAN_REVIEWER', ?, 'HUMAN_PRA_DISCLOSURE_SIGNOFF', ?, NULL, ?, ?)
                """,
                (
                    request_id,
                    out.signed_off_by,
                    now,
                    f"Public Disclosure Officer '{out.signed_off_by}' signed off PRA request {request_id}.",
                    json.dumps({"resolution_note": resolution_note.strip()}),
                ),
            )
        return out.model_dump()

    def seed_cityhall_if_empty(
        self,
        triage_agent: Service311TriageAgent | None = None,
        pra_copilot: PublicRecordsCopilot | None = None,
    ) -> dict[str, int]:
        with self._connect() as conn:
            c311 = int(conn.execute("SELECT COUNT(*) AS cnt FROM service_311_tickets").fetchone()["cnt"])
            cpra = int(conn.execute("SELECT COUNT(*) AS cnt FROM pra_requests").fetchone()["cnt"])

        seeded_311 = 0
        seeded_pra = 0
        if c311 == 0:
            agent = triage_agent or Service311TriageAgent()
            for req in build_sample_311_requests():
                self.upsert_311_ticket(agent.triage_request(req))
                seeded_311 += 1
        if cpra == 0:
            copilot = pra_copilot or PublicRecordsCopilot()
            for req in build_sample_pra_requests():
                self.upsert_pra_request(copilot.process_request(req))
                seeded_pra += 1
        return {"seeded_311": seeded_311, "seeded_pra": seeded_pra}

    def verify_audit_ledger_integrity(self, expected_head: str | None = None) -> dict[str, Any]:
        """Verify the *stored* SHA-256 hash chain against the live `audit_events` rows.

        Detects edited rows, deleted rows, and rows inserted without a chain link. An
        attacker who can rewrite BOTH tables can still forge a self-consistent chain, so
        operators should anchor `head_sha256` externally and pass it as `expected_head`.
        """
        with self._connect() as conn:
            trig_rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                "AND tbl_name IN ('audit_events', 'audit_chain')"
            ).fetchall()
            active_triggers = sorted(str(r["name"]) for r in trig_rows)
            events = conn.execute(
                "SELECT event_id, application_id, actor_type, actor_id, event_type, "
                "timestamp_utc, duration_ms, summary, details_json "
                "FROM audit_events ORDER BY event_id ASC"
            ).fetchall()
            chain = {
                int(r["event_id"]): r
                for r in conn.execute(
                    "SELECT event_id, prev_hash, row_hash FROM audit_chain ORDER BY event_id ASC"
                ).fetchall()
            }

        required = {
            "prevent_audit_update", "prevent_audit_delete",
            "prevent_chain_update", "prevent_chain_delete", "audit_chain_append",
        }
        triggers_ok = required.issubset(set(active_triggers))

        tampered: list[int] = []
        unchained: list[int] = []
        prev_hash = GENESIS_HASH
        genesis: str | None = None
        seen_ids: set[int] = set()

        for ev in events:
            eid = int(ev["event_id"])
            seen_ids.add(eid)
            link = chain.get(eid)
            if link is None:
                unchained.append(eid)
                continue
            expected = _audit_row_hash(
                prev_hash, eid, ev["application_id"], ev["actor_type"], ev["actor_id"],
                ev["event_type"], ev["timestamp_utc"], ev["duration_ms"], ev["summary"],
                ev["details_json"],
            )
            if link["prev_hash"] != prev_hash or link["row_hash"] != expected:
                tampered.append(eid)
            # Continue from the STORED hash so one edit does not cascade false positives.
            prev_hash = str(link["row_hash"])
            if genesis is None:
                genesis = prev_hash

        deleted = sorted(set(chain.keys()) - seen_ids)
        anchor_ok = expected_head is None or expected_head.strip().lower() == prev_hash
        chain_intact = not tampered and not unchained and not deleted

        return {
            "ledger_valid": bool(triggers_ok and chain_intact and anchor_ok),
            "chain_intact": chain_intact,
            "immutability_triggers_active": triggers_ok,
            "active_triggers": active_triggers,
            "total_audit_events": len(events),
            "tampered_event_ids": tampered,
            "deleted_event_ids": deleted,
            "unchained_event_ids": unchained,
            "anchor_checked": expected_head is not None,
            "anchor_match": anchor_ok,
            "genesis_sha256": genesis or GENESIS_HASH,
            "head_sha256": prev_hash,
            "verified_at_utc": _utc_now(),
        }

    def export_applications_csv(self) -> str:
        """Export the full municipal permit triage queue as an RFC-4180 CSV register."""
        import csv
        import io

        from permit_agent.security import csv_safe

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM applications ORDER BY application_id ASC"
            ).fetchall()

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "application_id",
                "jurisdiction",
                "permit_type",
                "site_address",
                "parcel_apn",
                "zoning_district",
                "applicant_name",
                "overall_disposition",
                "fail_count",
                "escalate_count",
                "missing_count",
                "pass_count",
                "signed_off",
                "signed_off_by",
                "signed_off_at",
                "code_pack_version",
                "updated_at",
            ]
        )
        for r in rows:
            ro = json.loads(r["review_output_json"])
            writer.writerow(
                [csv_safe(c) for c in [
                    r["application_id"],
                    ro.get("jurisdiction", "seattle_wa"),
                    ro.get("permit_type", "detached_adu"),
                    r["site_address"],
                    r["parcel_apn"],
                    r["zoning_district"],
                    r["applicant_name"],
                    r["overall_disposition"],
                    r["fail_count"],
                    r["escalate_count"],
                    r["missing_count"],
                    r["pass_count"],
                    bool(r["signed_off"]),
                    r["signed_off_by"] or "",
                    r["signed_off_at"] or "",
                    r["code_pack_version"],
                    r["updated_at"],
                ]]
            )
        return buf.getvalue()

    def get_public_application_tracker(self, application_id: str) -> dict[str, Any]:
        """Return a privacy-sanitized, read-only public status payload for applicants (PRD FR-7 & §9).

        Strictly omits host filesystem paths (`pdf_path`), internal staff deliberation
        (`examiner_memo_markdown`), raw `form` PII, `audit_events`, and unresolved internal
        `ESCALATE` rationales.
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Application '{application_id}' not found.")

        ro = json.loads(row["review_output_json"])
        signed_off = bool(row["signed_off"])
        disp = str(row["overall_disposition"])
        raw_applicant = str(row["applicant_name"] or "").strip()
        words = [w for w in raw_applicant.split() if w and w[0].isalnum()]
        masked_applicant = " ".join(f"{w[0].upper()}." for w in words[:4]) or "Applicant on File"

        actionable_corrections: list[dict[str, Any]] = []
        compliant_count = 0
        specialist_hold_count = 0
        for f in ro.get("findings", []):
            st = f.get("status")
            if st == "PASS":
                compliant_count += 1
            elif st == "ESCALATE":
                specialist_hold_count += 1
            elif st in ("FAIL", "MISSING_INFO"):
                cit = f.get("citation") or {}
                ev = f.get("evidence") or {}
                actionable_corrections.append(
                    {
                        "rule_id": f.get("rule_id"),
                        "category": f.get("category"),
                        "status": st,
                        "section_id": cit.get("section_id"),
                        "code_title": cit.get("title"),
                        "summary": f.get("summary"),
                        "recommended_action": f.get("recommended_action")
                        or "Revise drawings to demonstrate compliance with the cited code section.",
                        "sheet_page": ev.get("source_page"),
                    }
                )

        if signed_off:
            final_label = (
                "Examiner Verified — Ready for Permit Issuance"
                if disp == "READY_FOR_VERIFICATION"
                else "Examiner Verified — Applicant Revisions Required"
            )
            final_state = "COMPLETED"
        else:
            final_label = "Pending Authorized Plan Examiner Sign-Off"
            final_state = "PENDING"

        milestones = [
            {
                "stage": "1. Submittal Intake & Sheet Classification",
                "state": "COMPLETED",
                "detail": f"Received at {row['created_at']}",
            },
            {
                "stage": "2. Automated Zoning & Code Pre-Check",
                "state": "COMPLETED",
                "detail": (
                    f"{compliant_count} compliant, {len(actionable_corrections)} deficiency item(s), "
                    f"{specialist_hold_count} specialist review item(s)"
                ),
            },
            {
                "stage": "3. Human Plan Examiner Verification",
                "state": "COMPLETED" if signed_off else "IN_PROGRESS",
                "detail": (
                    f"Verified & signed off at {row['signed_off_at']}"
                    if signed_off
                    else "Queued for authorized municipal Plan Examiner review"
                ),
            },
            {
                "stage": "4. Official Review Determination",
                "state": final_state,
                "detail": final_label,
            },
        ]

        return {
            "application_id": row["application_id"],
            "jurisdiction": ro.get("jurisdiction", "seattle_wa"),
            "permit_type": ro.get("permit_type", "detached_adu"),
            "site_address": row["site_address"],
            "zoning_district": row["zoning_district"],
            "applicant_initials": masked_applicant,
            "code_pack_version": row["code_pack_version"],
            "overall_disposition": disp,
            "is_official_determination": signed_off,
            "signed_off_at": row["signed_off_at"] if signed_off else None,
            "status_banner": (
                "Official Examiner-Verified Plan Review Status"
                if signed_off
                else "AI-Assisted Pre-Check Status — Not an Official Permit Determination"
            ),
            "counts": {
                "PASS": compliant_count,
                "ACTION_REQUIRED": len(actionable_corrections),
                "PENDING_SPECIALIST_REVIEW": specialist_hold_count,
            },
            "milestones": milestones,
            "actionable_corrections": actionable_corrections,
            "applicant_letter_markdown": ro.get("correction_letter_markdown") or "",
            "updated_at": row["updated_at"],
        }
