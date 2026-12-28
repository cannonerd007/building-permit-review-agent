"""Secure Multi-Permit `.zip` & Directory Batch Triage Processor (v4.0).

Processes Monday-morning municipal permit batches (either `.zip` archives uploaded via
FastAPI or directories via `permit-batch` CLI) with strict zip-slip and decompression-bomb
guardrails, persisting results into `ReviewStore` and computing batch triage KPIs.
"""

from __future__ import annotations

from datetime import datetime, timezone
import io
from pathlib import Path, PurePosixPath
import time
import zipfile

from pydantic import BaseModel, Field

from permit_agent.agent.orchestrator import PermitReviewOrchestrator
from permit_agent.db.store import ReviewStore
from permit_agent.schemas import ApplicationForm, OverallDisposition
from permit_agent.security import resolve_child_dir, validate_application_id

MAX_BATCH_PDF_FILES = 25
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MB safety ceiling


class BatchTriageItemResult(BaseModel):
    source_entry: str
    application_id: str
    status: str  # "PROCESSED" or "ERROR"
    overall_disposition: str | None = None
    fail_count: int = 0
    escalate_count: int = 0
    missing_count: int = 0
    pass_count: int = 0
    latency_seconds: float = 0.0
    error_message: str | None = None


class BatchTriageReport(BaseModel):
    batch_id: str
    code_pack_id: str
    jurisdiction_name: str
    permit_type_name: str
    total_pdfs_found: int
    processed_count: int
    error_count: int
    ready_for_verification_count: int
    corrections_required_count: int
    needs_human_judgment_count: int
    total_latency_seconds: float
    estimated_examiner_hours_saved: float
    items: list[BatchTriageItemResult] = Field(default_factory=list)


class BatchPermitProcessor:
    """Securely unpacks and triages multi-application PDF batches."""

    def __init__(
        self,
        orchestrator: PermitReviewOrchestrator,
        store: ReviewStore | None = None,
        uploads_dir: Path | None = None,
        max_pdf_files: int = MAX_BATCH_PDF_FILES,
        max_uncompressed_bytes: int = MAX_UNCOMPRESSED_BYTES,
    ) -> None:
        self.orchestrator = orchestrator
        self.store = store
        self.uploads_dir = uploads_dir
        self.max_pdf_files = max_pdf_files
        self.max_uncompressed_bytes = max_uncompressed_bytes

    def process_zip_bytes(
        self,
        zip_bytes: bytes,
        batch_prefix: str | None = None,
    ) -> BatchTriageReport:
        t0 = time.perf_counter()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        batch_id = batch_prefix or f"BATCH-{stamp}"

        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), mode="r")
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Uploaded file is not a valid ZIP archive: {exc}") from exc

        with zf:
            total_uncompressed = 0
            pdf_entries: list[zipfile.ZipInfo] = []
            json_by_posix: dict[str, bytes] = {}

            for info in zf.infolist():
                if info.is_dir():
                    continue
                norm = PurePosixPath(info.filename)
                # Zip-slip & path traversal defense
                if norm.is_absolute() or ".." in norm.parts:
                    raise ValueError(
                        f"Unsafe path traversal entry rejected in ZIP archive: '{info.filename}'"
                    )
                if any(part.startswith("__MACOSX") or part.startswith(".") for part in norm.parts):
                    continue

                total_uncompressed += info.file_size
                if total_uncompressed > self.max_uncompressed_bytes:
                    raise ValueError(
                        f"ZIP uncompressed payload exceeds {self.max_uncompressed_bytes // (1024 * 1024)} MB safety limit."
                    )

                lower_name = norm.name.lower()
                if lower_name.endswith(".pdf"):
                    pdf_entries.append(info)
                elif lower_name.endswith(".json"):
                    json_by_posix[str(norm)] = zf.read(info)

            if not pdf_entries:
                raise ValueError("ZIP archive contains 0 architectural `.pdf` plan sets.")
            if len(pdf_entries) > self.max_pdf_files:
                raise ValueError(
                    f"ZIP archive contains {len(pdf_entries)} PDFs, exceeding batch cap of {self.max_pdf_files}."
                )

            items: list[BatchTriageItemResult] = []
            for idx, pdf_info in enumerate(sorted(pdf_entries, key=lambda x: x.filename), start=1):
                p_posix = PurePosixPath(pdf_info.filename)
                pdf_raw = zf.read(pdf_info)

                # Discover optional companion ApplicationForm JSON (same folder `application_form.json` or `<stem>.json`)
                sibling_form = str(p_posix.parent / "application_form.json")
                stem_form = str(p_posix.with_suffix(".json"))
                raw_json = json_by_posix.get(stem_form) or json_by_posix.get(sibling_form)

                stem_label = (
                    p_posix.parent.name
                    if p_posix.name.lower() == "plan_set.pdf" and p_posix.parent.name
                    else p_posix.stem
                )
                safe_stem = "".join(
                    ch if (ch.isalnum() or ch in "-_") else "-" for ch in stem_label
                ).strip("-") or f"ITEM-{idx:02d}"
                default_app_id = f"{batch_id}-{safe_stem[:28].upper()}"

                item = self._process_single_pdf_bytes(
                    source_entry=pdf_info.filename,
                    pdf_bytes=pdf_raw,
                    raw_form_bytes=raw_json,
                    default_app_id=default_app_id,
                )
                items.append(item)

        return self._build_report(batch_id=batch_id, items=items, elapsed=time.perf_counter() - t0)

    def process_directory(self, input_dir: str | Path, batch_prefix: str | None = None) -> BatchTriageReport:
        """Process a directory of case folders or raw PDFs (for `permit-batch` CLI)."""
        root = Path(input_dir).resolve()
        if not root.exists():
            raise FileNotFoundError(f"Input directory does not exist: {root}")

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(root.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".pdf", ".json"):
                    rel = p.relative_to(root).as_posix()
                    zf.write(p, arcname=rel)
        return self.process_zip_bytes(buf.getvalue(), batch_prefix=batch_prefix)

    def _process_single_pdf_bytes(
        self,
        source_entry: str,
        pdf_bytes: bytes,
        raw_form_bytes: bytes | None,
        default_app_id: str,
    ) -> BatchTriageItemResult:
        import tempfile

        t_item = time.perf_counter()
        if len(pdf_bytes) < 100 or not pdf_bytes.startswith(b"%PDF"):
            return BatchTriageItemResult(
                source_entry=source_entry,
                application_id=default_app_id,
                status="ERROR",
                error_message="Entry is not a valid PDF header.",
            )

        form: ApplicationForm | None = None
        if raw_form_bytes:
            try:
                form = ApplicationForm.model_validate_json(raw_form_bytes.decode("utf-8"))
                form.permit_type = self.orchestrator.code_pack.manifest.permit_type
                form.jurisdiction = self.orchestrator.code_pack.manifest.jurisdiction
            except Exception as exc:
                return BatchTriageItemResult(
                    source_entry=source_entry,
                    application_id=default_app_id,
                    status="ERROR",
                    error_message=f"Invalid companion ApplicationForm JSON: {exc}",
                )

        app_id = form.application_id if form else default_app_id
        try:
            validate_application_id(app_id)
        except ValueError as exc:
            return BatchTriageItemResult(
                source_entry=source_entry,
                application_id=default_app_id,
                status="ERROR",
                error_message=str(exc),
            )

        try:
            if self.uploads_dir is not None:
                dest_dir = resolve_child_dir(self.uploads_dir, app_id)
                dest_dir.mkdir(parents=True, exist_ok=True)
                pdf_path = dest_dir / "plan_set.pdf"
                pdf_path.write_bytes(pdf_bytes)
                artifact = self.orchestrator.review_application(
                    pdf_path=pdf_path,
                    form=form,
                    application_id=app_id,
                )
                if self.store is not None:
                    final_form = form or self.orchestrator._synthesize_form_from_bundle(
                        bundle=artifact.extraction_bundle,
                        gis_record=artifact.extraction_bundle.gis_record,
                        site_address=None,
                        parcel_apn=None,
                        applicant_name="Batch Intake Submittal",
                        application_id=app_id,
                    )
                    self.store.upsert_agent_run(
                        form=final_form,
                        pdf_path=pdf_path,
                        artifact=artifact,
                    )
            else:
                with tempfile.TemporaryDirectory(prefix="permit_batch_") as tmp:
                    pdf_path = Path(tmp) / "plan_set.pdf"
                    pdf_path.write_bytes(pdf_bytes)
                    artifact = self.orchestrator.review_application(
                        pdf_path=pdf_path,
                        form=form,
                        application_id=app_id,
                    )

            ro = artifact.review_output
            counts = {"PASS": 0, "FAIL": 0, "ESCALATE": 0, "MISSING_INFO": 0}
            for f in ro.findings:
                counts[f.status.value] = counts.get(f.status.value, 0) + 1

            return BatchTriageItemResult(
                source_entry=source_entry,
                application_id=ro.application_id,
                status="PROCESSED",
                overall_disposition=ro.overall_disposition.value,
                fail_count=counts["FAIL"],
                escalate_count=counts["ESCALATE"],
                missing_count=counts["MISSING_INFO"],
                pass_count=counts["PASS"],
                latency_seconds=round(time.perf_counter() - t_item, 3),
            )
        except Exception as exc:
            return BatchTriageItemResult(
                source_entry=source_entry,
                application_id=app_id,
                status="ERROR",
                latency_seconds=round(time.perf_counter() - t_item, 3),
                error_message=str(exc),
            )

    def _build_report(
        self,
        batch_id: str,
        items: list[BatchTriageItemResult],
        elapsed: float,
    ) -> BatchTriageReport:
        processed = [i for i in items if i.status == "PROCESSED"]
        errors = [i for i in items if i.status != "PROCESSED"]
        ready = sum(
            1 for i in processed if i.overall_disposition == OverallDisposition.READY_FOR_VERIFICATION.value
        )
        corr = sum(
            1 for i in processed if i.overall_disposition == OverallDisposition.CORRECTIONS_REQUIRED.value
        )
        esc = sum(
            1 for i in processed if i.overall_disposition == OverallDisposition.NEEDS_HUMAN_JUDGMENT.value
        )
        manifest = self.orchestrator.code_pack.manifest
        # PRD Section 2 baseline: ~0.92 hours (55 min) saved per initial intake triage
        hours_saved = round(len(processed) * 0.92, 2)

        return BatchTriageReport(
            batch_id=batch_id,
            code_pack_id=manifest.pack_id,
            jurisdiction_name=manifest.jurisdiction_name,
            permit_type_name=manifest.permit_type_name,
            total_pdfs_found=len(items),
            processed_count=len(processed),
            error_count=len(errors),
            ready_for_verification_count=ready,
            corrections_required_count=corr,
            needs_human_judgment_count=esc,
            total_latency_seconds=round(elapsed, 3),
            estimated_examiner_hours_saved=hours_saved,
            items=items,
        )
