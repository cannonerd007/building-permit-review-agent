"""FastAPI Human-in-the-Loop Reviewer Backend (FR-7, FR-8 & Section 9).

Exposes endpoints for:
- Application triage queue & operational KPIs
- Live multipart permit upload (`plan_set.pdf` + `application_form.json`)
- Interactive sheet PNG rendering + raw PDF streaming
- Human finding override & escalation resolution
- Editable Correction Letter persistence & regeneration
- Mandatory Examiner Sign-Off gate (blocked while any ESCALATE item remains)
- Multi-format Correction Letter export (`.pdf`, `.docx`, `.md`)
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import pymupdf as fitz
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from permit_agent.agent.orchestrator import PermitReviewOrchestrator
from permit_agent.code_pack import (
    CodePack,
    discover_code_packs,
    get_default_code_pack_dir,
)
from permit_agent.db.store import ReviewStore, get_default_db_path
from permit_agent.gis.seattle_gis import SeattleGISClient
from permit_agent.letter.exporter import (
    export_letter_docx,
    export_letter_markdown,
    export_letter_pdf,
)
from permit_agent.schemas import ApplicationForm, FindingStatus

GOVERNANCE_DISCLAIMER = (
    "AI-Assisted Pre-Check — Not an Official Permit Determination. "
    "Requires authorized Plan Examiner verification and sign-off."
)


class FindingOverrideRequest(BaseModel):
    new_status: FindingStatus
    reviewer_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    recommended_action: str | None = None
    regenerate_letter: bool = True


class LetterUpdateRequest(BaseModel):
    markdown: str = Field(min_length=10)
    reviewer_id: str = Field(min_length=1)


class LetterRegenerateRequest(BaseModel):
    reviewer_id: str = Field(default="Plan Examiner")


class SignOffRequest(BaseModel):
    reviewer_id: str = Field(min_length=1)
    notes: str = ""


def create_app(
    db_path: str | Path | None = None,
    uploads_dir: str | Path | None = None,
    code_pack_dir: str | Path | None = None,
    auto_seed: bool = True,
) -> FastAPI:
    repo_root = Path(__file__).resolve().parents[3]
    resolved_db = Path(db_path) if db_path else get_default_db_path()
    resolved_uploads = Path(uploads_dir) if uploads_dir else (repo_root / "uploads")
    resolved_uploads.mkdir(parents=True, exist_ok=True)

    code_pack = CodePack.load(code_pack_dir or get_default_code_pack_dir())
    all_packs = discover_code_packs()
    if code_pack.manifest.pack_id not in all_packs:
        all_packs[code_pack.manifest.pack_id] = code_pack
    gis_client = SeattleGISClient()
    orchestrators_by_permit_type: dict[str, PermitReviewOrchestrator] = {
        p.manifest.permit_type: PermitReviewOrchestrator(code_pack=p, gis_client=gis_client)
        for p in all_packs.values()
    }
    orchestrator = orchestrators_by_permit_type.get(
        code_pack.manifest.permit_type,
        PermitReviewOrchestrator(code_pack=code_pack, gis_client=gis_client),
    )
    store = ReviewStore(db_path=resolved_db)

    def resolve_orchestrator(permit_type: str) -> PermitReviewOrchestrator:
        orch = orchestrators_by_permit_type.get(permit_type)
        if orch is None:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported permit_type '{permit_type}'. Supported: {sorted(orchestrators_by_permit_type.keys())}",
            )
        return orch

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if auto_seed:
            store.seed_from_benchmark_if_empty(orchestrator=orchestrator)
        yield

    app = FastAPI(
        title="Building Permit Review Agent API",
        version="0.2.0",
        description="Human-in-the-Loop Municipal Plan Review Copilot API (Seattle WA Detached ADU v1)",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/code-packs")
    def list_code_packs() -> dict[str, Any]:
        return {
            "count": len(all_packs),
            "code_packs": [p.manifest.model_dump() for p in all_packs.values()],
        }

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "code_pack_id": code_pack.manifest.pack_id,
            "code_pack_version": code_pack.manifest.version,
            "jurisdiction_name": code_pack.manifest.jurisdiction_name,
            "permit_type_name": code_pack.manifest.permit_type_name,
            "rule_count": len(code_pack.rules),
            "registered_code_packs": sorted(all_packs.keys()),
            "application_count": store.count_applications(),
            "disclaimer": GOVERNANCE_DISCLAIMER,
        }

    @app.get("/api/gis/search")
    def search_seattle_gis_parcels(
        q: str = Query(min_length=2, description="Seattle street address or King County 10-digit PIN"),
        limit: int = Query(default=5, ge=1, le=10),
    ) -> dict[str, Any]:
        try:
            parcels = gis_client.search_parcels(q, limit=limit)
            return {
                "query": q,
                "count": len(parcels),
                "parcels": [p.model_dump() for p in parcels],
            }
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Seattle ArcGIS live lookup unavailable: {exc}",
            ) from exc

    @app.get("/api/analytics")
    def get_analytics() -> dict[str, Any]:
        return {
            "disclaimer": GOVERNANCE_DISCLAIMER,
            **store.get_portfolio_analytics(),
        }

    @app.get("/api/applications")
    def list_applications(
        disposition: str | None = Query(default=None),
        permit_type: str | None = Query(default=None),
        signed_off_only: bool = Query(default=False),
        search: str | None = Query(default=None),
    ) -> dict[str, Any]:
        data = store.list_applications(
            disposition_filter=disposition,
            permit_type_filter=permit_type,
            signed_off_only=signed_off_only,
            search=search,
        )
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **data}

    @app.post("/api/applications/upload")
    async def upload_application(
        plan_pdf: UploadFile = File(...),
        form_json: str | None = Form(default=None),
        form_file: UploadFile | None = File(default=None),
        permit_type: str | None = Form(default=None),
        site_address: str | None = Form(default=None),
        parcel_apn: str | None = Form(default=None),
        applicant_name: str | None = Form(default=None),
        application_id: str | None = Form(default=None),
        lookup_live_gis: bool = Form(default=False),
    ) -> dict[str, Any]:
        # 1. Parse optional ApplicationForm JSON (PDF-only + GIS mode supported when omitted!)
        raw_form_str = form_json.strip() if form_json else None
        if not raw_form_str and form_file is not None:
            raw_form_str = (await form_file.read()).decode("utf-8").strip()

        form: ApplicationForm | None = None
        if raw_form_str:
            try:
                form = ApplicationForm.model_validate_json(raw_form_str)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid ApplicationForm JSON: {exc}") from exc

        # 2. Validate PDF integrity before running agent (Section 9 graceful degradation)
        pdf_bytes = await plan_pdf.read()
        if len(pdf_bytes) < 100 or not pdf_bytes.startswith(b"%PDF"):
            raise HTTPException(
                status_code=400,
                detail="Uploaded file is not a valid PDF document.",
            )
        try:
            probe_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            if probe_doc.needs_pass:
                probe_doc.close()
                raise HTTPException(
                    status_code=400,
                    detail="Uploaded PDF is password-protected; submit an unencrypted PDF plan set.",
                )
            if len(probe_doc) == 0 or len(probe_doc) > 50:
                cnt = len(probe_doc)
                probe_doc.close()
                raise HTTPException(
                    status_code=400,
                    detail=f"PDF page count ({cnt}) outside supported range (1-50 pages).",
                )
            probe_doc.close()
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Corrupted PDF document: {exc}") from exc

        target_app_id = (
            (form.application_id if form else None)
            or (application_id.strip() if application_id and application_id.strip() else None)
            or f"PERMIT-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        )
        if form is not None:
            form.application_id = target_app_id

        app_dir = resolved_uploads / target_app_id
        app_dir.mkdir(parents=True, exist_ok=True)
        saved_pdf = app_dir / "plan_set.pdf"
        saved_pdf.write_bytes(pdf_bytes)

        resolved_ptype = permit_type or (form.permit_type if form else "detached_adu")
        active_orch = resolve_orchestrator(resolved_ptype)
        if form is not None:
            form.permit_type = resolved_ptype

        use_gis = bool(lookup_live_gis or site_address or parcel_apn)
        artifact = active_orch.review_application(
            pdf_path=saved_pdf,
            form=form,
            site_address=site_address,
            parcel_apn=parcel_apn,
            applicant_name=applicant_name,
            application_id=target_app_id,
            lookup_live_gis=use_gis,
        )
        final_form = form or active_orch._synthesize_form_from_bundle(
            bundle=artifact.extraction_bundle,
            gis_record=artifact.extraction_bundle.gis_record,
            site_address=site_address,
            parcel_apn=parcel_apn,
            applicant_name=applicant_name,
            application_id=target_app_id,
        )
        store.upsert_agent_run(form=final_form, pdf_path=saved_pdf, artifact=artifact)
        detail = store.get_application_detail(target_app_id)
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **detail}

    @app.post("/api/applications/{application_id}/resubmit")
    async def resubmit_application(
        application_id: str,
        plan_pdf: UploadFile = File(...),
        form_json: str | None = Form(default=None),
    ) -> dict[str, Any]:
        try:
            existing = store.get_application_detail(application_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        if form_json:
            try:
                form = ApplicationForm.model_validate_json(form_json)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid ApplicationForm JSON: {exc}") from exc
        else:
            form = ApplicationForm.model_validate(existing["form"])
        form.application_id = application_id

        pdf_bytes = await plan_pdf.read()
        if len(pdf_bytes) < 100 or not pdf_bytes.startswith(b"%PDF"):
            raise HTTPException(status_code=400, detail="Resubmitted file is not a valid PDF document.")

        app_dir = resolved_uploads / application_id
        app_dir.mkdir(parents=True, exist_ok=True)
        saved_pdf = app_dir / "plan_set_cycle2.pdf"
        saved_pdf.write_bytes(pdf_bytes)

        active_orch = resolve_orchestrator(form.permit_type)
        artifact = active_orch.review_application(form=form, pdf_path=saved_pdf)
        updated_detail, diff_report = store.record_resubmission(
            application_id=application_id,
            form=form,
            pdf_path=saved_pdf,
            artifact=artifact,
        )
        return {
            "disclaimer": GOVERNANCE_DISCLAIMER,
            "application": updated_detail,
            "diff_report": diff_report.model_dump(),
        }

    @app.get("/api/applications/{application_id}")
    def get_application(application_id: str) -> dict[str, Any]:
        try:
            detail = store.get_application_detail(application_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **detail}

    @app.get("/api/applications/{application_id}/pdf")
    def download_plan_pdf(application_id: str) -> FileResponse:
        try:
            detail = store.get_application_detail(application_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        pdf_path = Path(detail["pdf_path"])
        if not pdf_path.exists():
            raise HTTPException(status_code=404, detail="Plan set PDF file missing on disk.")
        return FileResponse(
            path=str(pdf_path),
            media_type="application/pdf",
            filename=f"{application_id}_plan_set.pdf",
        )

    @app.get("/api/applications/{application_id}/pages/{page_number}.png")
    def render_plan_page_png(
        application_id: str,
        page_number: int,
        dpi: int = Query(default=160, ge=72, le=300),
    ) -> Response:
        try:
            detail = store.get_application_detail(application_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        pdf_path = Path(detail["pdf_path"])
        if not pdf_path.exists():
            raise HTTPException(status_code=404, detail="Plan set PDF file missing on disk.")

        doc = fitz.open(str(pdf_path))
        try:
            if page_number < 1 or page_number > len(doc):
                raise HTTPException(
                    status_code=404,
                    detail=f"Page {page_number} out of range (1..{len(doc)}).",
                )
            pix = doc[page_number - 1].get_pixmap(dpi=dpi)
            png_bytes = pix.tobytes("png")
            return Response(content=png_bytes, media_type="image/png")
        finally:
            doc.close()

    @app.patch("/api/applications/{application_id}/findings/{finding_id}")
    def override_finding(
        application_id: str,
        finding_id: str,
        req: FindingOverrideRequest,
    ) -> dict[str, Any]:
        try:
            detail = store.override_finding(
                application_id=application_id,
                finding_id=finding_id,
                new_status=req.new_status,
                reviewer_id=req.reviewer_id,
                reason=req.reason,
                recommended_action=req.recommended_action,
                regenerate_letter=req.regenerate_letter,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **detail}

    @app.put("/api/applications/{application_id}/letter")
    def update_letter(application_id: str, req: LetterUpdateRequest) -> dict[str, Any]:
        try:
            detail = store.update_correction_letter(
                application_id=application_id,
                markdown=req.markdown,
                reviewer_id=req.reviewer_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **detail}

    @app.post("/api/applications/{application_id}/letter/regenerate")
    def regenerate_letter(application_id: str, req: LetterRegenerateRequest) -> dict[str, Any]:
        try:
            detail = store.regenerate_letter(
                application_id=application_id,
                reviewer_id=req.reviewer_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **detail}

    @app.post("/api/applications/{application_id}/sign-off")
    def sign_off(application_id: str, req: SignOffRequest) -> dict[str, Any]:
        try:
            detail = store.sign_off_application(
                application_id=application_id,
                reviewer_id=req.reviewer_id,
                notes=req.notes,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **detail}

    @app.get("/api/applications/{application_id}/export")
    def export_correction_letter(
        application_id: str,
        format: Literal["pdf", "docx", "md"] = Query(default="pdf"),
    ) -> Response:
        try:
            detail = store.get_application_detail(application_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        md_text = detail["review_output"].get("correction_letter_markdown") or ""
        signed_off = bool(detail["signed_off"])
        signed_by = detail["signed_off_by"]

        if format == "md":
            payload = export_letter_markdown(md_text)
            media = "text/markdown; charset=utf-8"
            ext = "md"
        elif format == "docx":
            payload = export_letter_docx(md_text, application_id, signed_off, signed_by)
            media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            ext = "docx"
        else:
            payload = export_letter_pdf(md_text, application_id, signed_off, signed_by)
            media = "application/pdf"
            ext = "pdf"

        return Response(
            content=payload,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="{application_id}_correction_letter.{ext}"'
            },
        )

    return app


app = create_app()


def run_server() -> None:
    uvicorn.run("permit_agent.api.app:app", host="127.0.0.1", port=8000, reload=False)
