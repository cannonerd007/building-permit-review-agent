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
from dataclasses import asdict
from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Any, Literal

import pymupdf as fitz
import uvicorn
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from permit_agent.agent.orchestrator import PermitReviewOrchestrator
from permit_agent.auth.jwt_auth import (
    AuthenticatedUser,
    issue_jwt_token,
    optional_authenticated_user,
    require_authenticated_user,
)
from permit_agent.auth.rate_limit import (
    SlidingWindowRateLimiter,
    build_rate_limit_dependency,
)
from permit_agent.auth.rbac import MunicipalRole, require_municipal_role
from permit_agent.batch.processor import BatchPermitProcessor
from permit_agent.cad.dxf_parser import (
    dxf_extraction_to_form,
    generate_sample_adu_dxf,
    parse_dxf_geometry,
    render_dxf_to_architectural_pdf,
)
from permit_agent.compiler.ordinance_compiler import (
    SAMPLE_PORTLAND_OR_ORDINANCE,
    OrdinanceCodePackCompiler,
    OrdinanceCompileRequest,
)
from permit_agent.cityhall.public_records import (
    CandidateRecordDoc,
    PublicRecordsCopilot,
    PublicRecordsRequest,
)
from permit_agent.cityhall.triage_311 import (
    Citizen311Request,
    Service311TriageAgent,
)
from permit_agent.code_pack import (
    CodePack,
    discover_code_packs,
    get_default_code_pack_dir,
)
from permit_agent.db.store import ReviewStore, get_default_db_path
from permit_agent.erp.connectors import (
    format_accela_v4_payload,
    format_tyler_energov_payload,
    normalize_accela_webhook_to_form,
)
from permit_agent.eval.national_benchmark import run_national_benchmark
from permit_agent.gis.seattle_gis import SeattleGISClient
from permit_agent.letter.exporter import (
    export_letter_docx,
    export_letter_markdown,
    export_letter_pdf,
)
from permit_agent.letter.redline_pdf import export_redlined_plan_set_pdf
from permit_agent.policy.impact import OrdinanceImpactSimulator
from permit_agent.precheck.simulator import (
    PermitWhatIfSimulator,
    WhatIfSimulationInput,
)
from permit_agent.rag.retriever import HybridCodeRetriever
from permit_agent.schemas import ApplicationForm, FindingStatus
from permit_agent.security import (
    MAX_DXF_UPLOAD_BYTES,
    MAX_PDF_UPLOAD_BYTES,
    MAX_ZIP_UPLOAD_BYTES,
    resolve_child_dir,
    validate_application_id,
)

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


class Create311RequestPayload(BaseModel):
    request_id: str | None = None
    description: str = Field(min_length=5)
    location_address: str = Field(min_length=3)
    reporter_name: str = "Seattle Resident"


class SignOff311Payload(BaseModel):
    officer_id: str = Field(min_length=1)
    override_department: str | None = None
    notes: str = ""


class CreatePRARequestPayload(BaseModel):
    request_id: str | None = None
    requester_name: str = Field(min_length=1)
    requester_org: str | None = None
    request_text: str = Field(min_length=5)
    declared_commercial_purpose: bool = False
    documents: list[CandidateRecordDoc] = Field(default_factory=list)


class SignOffPRAPayload(BaseModel):
    officer_id: str = Field(min_length=1)
    resolution_note: str = ""


class OrdinanceImpactRequest(BaseModel):
    parameter_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)


class StudioRegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=160)
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    studio_name: str = Field(min_length=1, max_length=120)


class StudioLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=1, max_length=128)


def create_app(
    db_path: str | Path | None = None,
    uploads_dir: str | Path | None = None,
    code_pack_dir: str | Path | None = None,
    auto_seed: bool = True,
) -> FastAPI:
    repo_root = Path(__file__).resolve().parents[3]
    env_db = os.environ.get("PERMIT_DB_PATH")
    env_uploads = os.environ.get("PERMIT_UPLOADS_DIR")
    resolved_db = Path(db_path) if db_path else (Path(env_db) if env_db else get_default_db_path())
    resolved_uploads = (
        Path(uploads_dir)
        if uploads_dir
        else (Path(env_uploads) if env_uploads else (repo_root / "uploads"))
    )
    resolved_uploads.mkdir(parents=True, exist_ok=True)

    code_pack = CodePack.load(code_pack_dir or get_default_code_pack_dir())
    all_packs = discover_code_packs()
    if code_pack.manifest.pack_id not in all_packs:
        all_packs[code_pack.manifest.pack_id] = code_pack
    gis_client = SeattleGISClient()
    orchestrators_by_pack_id: dict[str, PermitReviewOrchestrator] = {
        p.manifest.pack_id: PermitReviewOrchestrator(code_pack=p, gis_client=gis_client)
        for p in all_packs.values()
        if p.manifest.permit_type != "cityhall_311_pra"
    }
    orchestrators_by_permit_type: dict[str, PermitReviewOrchestrator] = {}
    for p in all_packs.values():
        if p.manifest.permit_type == "cityhall_311_pra":
            continue
        existing = orchestrators_by_permit_type.get(p.manifest.permit_type)
        if existing is None or p.manifest.jurisdiction == code_pack.manifest.jurisdiction:
            orchestrators_by_permit_type[p.manifest.permit_type] = orchestrators_by_pack_id[
                p.manifest.pack_id
            ]
    orchestrator = orchestrators_by_pack_id.get(
        code_pack.manifest.pack_id,
        PermitReviewOrchestrator(code_pack=code_pack, gis_client=gis_client),
    )
    what_if_simulator = PermitWhatIfSimulator(code_packs=all_packs)
    ordinance_impact_simulator = OrdinanceImpactSimulator()
    ordinance_compiler = OrdinanceCodePackCompiler()
    pack_retrievers: dict[str, HybridCodeRetriever] = {
        pid: HybridCodeRetriever(p) for pid, p in all_packs.items()
    }
    cityhall_pack = all_packs.get("seattle_wa_cityhall_v2")
    triage_311_agent = Service311TriageAgent(code_pack=cityhall_pack)
    pra_copilot = PublicRecordsCopilot(code_pack=cityhall_pack)
    store = ReviewStore(db_path=resolved_db)
    rate_limiter = SlidingWindowRateLimiter()
    auth_rate_guard = build_rate_limit_dependency(
        rate_limiter,
        bucket_name="auth",
        default_per_minute=20,
        env_override_var="PERMIT_AUTH_RATE_LIMIT_PER_MIN",
    )
    upload_rate_guard = build_rate_limit_dependency(
        rate_limiter,
        bucket_name="upload",
        default_per_minute=60,
        env_override_var="PERMIT_UPLOAD_RATE_LIMIT_PER_MIN",
    )

    def _enforce_tenant_write_access(
        target_app_id: str,
        current_user: AuthenticatedUser | None,
    ) -> str | None:
        exists, existing_owner = store.get_application_owner(target_app_id)
        if exists and existing_owner is not None:
            is_staff = current_user is not None and current_user.role in (
                "permit_tech",
                "examiner",
                "supervisor",
                "admin",
            )
            if not is_staff and (
                current_user is None or current_user.user_id != existing_owner
            ):
                raise HTTPException(
                    status_code=403,
                    detail="Application ID belongs to another architect studio workspace.",
                )
        return current_user.user_id if current_user else existing_owner

    def resolve_orchestrator(
        permit_type: str | None = None,
        code_pack_id: str | None = None,
        jurisdiction: str | None = None,
    ) -> PermitReviewOrchestrator:
        if code_pack_id:
            orch = orchestrators_by_pack_id.get(code_pack_id)
            if orch is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unsupported code_pack_id '{code_pack_id}'. Supported: {sorted(orchestrators_by_pack_id.keys())}",
                )
            return orch
        if permit_type and jurisdiction:
            for orch in orchestrators_by_pack_id.values():
                if (
                    orch.code_pack.manifest.permit_type == permit_type
                    and orch.code_pack.manifest.jurisdiction == jurisdiction
                ):
                    return orch
        ptype = permit_type or "detached_adu"
        orch = orchestrators_by_permit_type.get(ptype)
        if orch is None:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported permit_type '{ptype}'. Supported: {sorted(orchestrators_by_permit_type.keys())}",
            )
        return orch

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if auto_seed:
            store.seed_from_benchmark_if_empty(orchestrator=orchestrator)
            store.seed_cityhall_if_empty(
                triage_agent=triage_311_agent,
                pra_copilot=pra_copilot,
            )
        yield

    app = FastAPI(
        title="Building Permit Review Agent API",
        version="6.0.0",
        description="Multi-Jurisdiction Municipal & Architect SaaS Plan Review Copilot API (US & India)",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            o.strip()
            for o in os.environ.get(
                "PERMIT_CORS_ORIGINS",
                "http://localhost:3000,http://127.0.0.1:3000",
            ).split(",")
            if o.strip()
        ],
        allow_credentials=False,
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
        code_pack_id: str | None = Form(default=None),
        site_address: str | None = Form(default=None),
        parcel_apn: str | None = Form(default=None),
        applicant_name: str | None = Form(default=None),
        application_id: str | None = Form(default=None),
        lookup_live_gis: bool = Form(default=False),
        current_user: AuthenticatedUser | None = Depends(optional_authenticated_user),
        _rl: None = Depends(upload_rate_guard),
    ) -> dict[str, Any]:
        # 1. Parse optional ApplicationForm JSON (PDF-only + GIS mode supported when omitted!)
        raw_form_str = form_json.strip() if form_json else None
        if not raw_form_str and form_file is not None:
            raw_form_bytes = await form_file.read(1024 * 1024 + 1)
            if len(raw_form_bytes) > 1024 * 1024:
                raise HTTPException(status_code=413, detail="ApplicationForm JSON exceeds 1 MB limit.")
            raw_form_str = raw_form_bytes.decode("utf-8").strip()

        form: ApplicationForm | None = None
        if raw_form_str:
            try:
                form = ApplicationForm.model_validate_json(raw_form_str)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid ApplicationForm JSON: {exc}") from exc

        # 2. Validate PDF integrity before running agent (Section 9 graceful degradation)
        pdf_bytes = await plan_pdf.read(MAX_PDF_UPLOAD_BYTES + 1)
        if len(pdf_bytes) > MAX_PDF_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"PDF exceeds the {MAX_PDF_UPLOAD_BYTES // (1024 * 1024)} MB upload limit.",
            )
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
        try:
            validate_application_id(target_app_id)
            app_dir = resolve_child_dir(resolved_uploads, target_app_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        resolved_owner_id = _enforce_tenant_write_access(target_app_id, current_user)
        if form is not None:
            form.application_id = target_app_id

        app_dir.mkdir(parents=True, exist_ok=True)
        saved_pdf = app_dir / "plan_set.pdf"
        saved_pdf.write_bytes(pdf_bytes)

        resolved_ptype = permit_type or (form.permit_type if form else "detached_adu")
        resolved_jurisdiction = form.jurisdiction if form else None
        active_orch = resolve_orchestrator(
            permit_type=resolved_ptype,
            code_pack_id=code_pack_id,
            jurisdiction=resolved_jurisdiction,
        )
        if form is not None:
            form.permit_type = active_orch.code_pack.manifest.permit_type
            form.jurisdiction = active_orch.code_pack.manifest.jurisdiction

        effective_applicant = applicant_name or (
            f"{current_user.full_name} ({current_user.studio_name})"
            if current_user
            else None
        )
        use_gis = bool(lookup_live_gis or site_address or parcel_apn)
        artifact = active_orch.review_application(
            pdf_path=saved_pdf,
            form=form,
            site_address=site_address,
            parcel_apn=parcel_apn,
            applicant_name=effective_applicant,
            application_id=target_app_id,
            lookup_live_gis=use_gis,
        )
        final_form = form or active_orch._synthesize_form_from_bundle(
            bundle=artifact.extraction_bundle,
            gis_record=artifact.extraction_bundle.gis_record,
            site_address=site_address,
            parcel_apn=parcel_apn,
            applicant_name=effective_applicant,
            application_id=target_app_id,
        )
        store.upsert_agent_run(
            form=final_form,
            pdf_path=saved_pdf,
            artifact=artifact,
            owner_user_id=resolved_owner_id,
        )
        if current_user and current_user.role == "applicant":
            detail = store.get_user_application_detail(target_app_id, current_user.user_id)
        else:
            detail = store.get_application_detail(target_app_id)
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **detail}

    @app.get("/api/applications/export-csv")
    def export_applications_csv(
        _role: MunicipalRole = Depends(
            require_municipal_role(
                MunicipalRole.PERMIT_TECH,
                MunicipalRole.EXAMINER,
                MunicipalRole.SUPERVISOR,
            )
        ),
    ) -> Response:
        csv_text = store.export_applications_csv()
        return Response(
            content=csv_text.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="municipal_permit_triage_register.csv"'
            },
        )

    @app.post("/api/applications/{application_id}/resubmit")
    async def resubmit_application(
        application_id: str,
        plan_pdf: UploadFile = File(...),
        form_json: str | None = Form(default=None),
        current_user: AuthenticatedUser | None = Depends(optional_authenticated_user),
        _rl: None = Depends(upload_rate_guard),
    ) -> dict[str, Any]:
        try:
            existing = store.get_application_detail(application_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        _enforce_tenant_write_access(application_id, current_user)

        if form_json:
            try:
                form = ApplicationForm.model_validate_json(form_json)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid ApplicationForm JSON: {exc}") from exc
        else:
            form = ApplicationForm.model_validate(existing["form"])
        form.application_id = application_id

        pdf_bytes = await plan_pdf.read(MAX_PDF_UPLOAD_BYTES + 1)
        if len(pdf_bytes) > MAX_PDF_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"PDF exceeds the {MAX_PDF_UPLOAD_BYTES // (1024 * 1024)} MB upload limit.",
            )
        if len(pdf_bytes) < 100 or not pdf_bytes.startswith(b"%PDF"):
            raise HTTPException(status_code=400, detail="Resubmitted file is not a valid PDF document.")

        try:
            app_dir = resolve_child_dir(resolved_uploads, application_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        app_dir.mkdir(parents=True, exist_ok=True)
        saved_pdf = app_dir / "plan_set_cycle2.pdf"
        saved_pdf.write_bytes(pdf_bytes)

        active_orch = resolve_orchestrator(
            permit_type=form.permit_type,
            jurisdiction=form.jurisdiction,
        )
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
        _role: MunicipalRole = Depends(
            require_municipal_role(MunicipalRole.EXAMINER, MunicipalRole.SUPERVISOR)
        ),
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
    def update_letter(
        application_id: str,
        req: LetterUpdateRequest,
        _role: MunicipalRole = Depends(
            require_municipal_role(MunicipalRole.EXAMINER, MunicipalRole.SUPERVISOR)
        ),
    ) -> dict[str, Any]:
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
    def sign_off(
        application_id: str,
        req: SignOffRequest,
        _role: MunicipalRole = Depends(
            require_municipal_role(MunicipalRole.EXAMINER, MunicipalRole.SUPERVISOR)
        ),
    ) -> dict[str, Any]:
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

    # ------------------------------------------------------------------
    # City Hall v2.0 — 311 Service Request Triage & Public Records (RCW 42.56)
    # ------------------------------------------------------------------

    @app.get("/api/cityhall/311")
    def list_311_requests() -> dict[str, Any]:
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **store.list_311_tickets()}

    @app.post("/api/cityhall/311")
    def submit_311_request(payload: Create311RequestPayload) -> dict[str, Any]:
        req_id = (
            payload.request_id.strip()
            if payload.request_id and payload.request_id.strip()
            else f"311-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        )
        req = Citizen311Request(
            request_id=req_id,
            description=payload.description,
            location_address=payload.location_address,
            reporter_name=payload.reporter_name,
        )
        output = triage_311_agent.triage_request(req)
        saved = store.upsert_311_ticket(output)
        return {"disclaimer": GOVERNANCE_DISCLAIMER, "ticket": saved}

    @app.post("/api/cityhall/311/{request_id}/sign-off")
    def sign_off_311(
        request_id: str,
        payload: SignOff311Payload,
        _role: MunicipalRole = Depends(
            require_municipal_role(
                MunicipalRole.PERMIT_TECH,
                MunicipalRole.EXAMINER,
                MunicipalRole.SUPERVISOR,
            )
        ),
    ) -> dict[str, Any]:
        try:
            saved = store.sign_off_311_ticket(
                request_id=request_id,
                officer_id=payload.officer_id,
                override_department=payload.override_department,
                notes=payload.notes,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"disclaimer": GOVERNANCE_DISCLAIMER, "ticket": saved}

    @app.get("/api/cityhall/pra")
    def list_pra_requests() -> dict[str, Any]:
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **store.list_pra_requests()}

    @app.post("/api/cityhall/pra")
    def submit_pra_request(payload: CreatePRARequestPayload) -> dict[str, Any]:
        req_id = (
            payload.request_id.strip()
            if payload.request_id and payload.request_id.strip()
            else f"PRA-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        )
        req = PublicRecordsRequest(
            request_id=req_id,
            requester_name=payload.requester_name,
            requester_org=payload.requester_org,
            request_text=payload.request_text,
            declared_commercial_purpose=payload.declared_commercial_purpose,
            received_date=datetime.now(timezone.utc).date().isoformat(),
            documents=payload.documents,
        )
        output = pra_copilot.process_request(req)
        saved = store.upsert_pra_request(output)
        return {"disclaimer": GOVERNANCE_DISCLAIMER, "request": saved}

    @app.post("/api/cityhall/pra/{request_id}/sign-off")
    def sign_off_pra(
        request_id: str,
        payload: SignOffPRAPayload,
        _role: MunicipalRole = Depends(
            require_municipal_role(MunicipalRole.EXAMINER, MunicipalRole.SUPERVISOR)
        ),
    ) -> dict[str, Any]:
        try:
            saved = store.sign_off_pra_request(
                request_id=request_id,
                officer_id=payload.officer_id,
                resolution_note=payload.resolution_note,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"disclaimer": GOVERNANCE_DISCLAIMER, "request": saved}

    # ------------------------------------------------------------------
    # Phase 8 (v2.5) — Applicant Self-Service Pre-Check & What-If Simulator
    # ------------------------------------------------------------------

    @app.post("/api/precheck/simulate")
    def simulate_precheck(payload: WhatIfSimulationInput) -> dict[str, Any]:
        try:
            result = what_if_simulator.simulate(payload)
            return result.model_dump()
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/precheck/compare-cities")
    def compare_precheck_cities(payload: WhatIfSimulationInput) -> dict[str, Any]:
        try:
            comparisons = what_if_simulator.compare_across_adu_jurisdictions(payload)
            return {
                "count": len(comparisons),
                "comparisons": [c.model_dump() for c in comparisons],
            }
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/precheck/pdf")
    async def ephemeral_pdf_precheck(
        plan_pdf: UploadFile = File(...),
        code_pack_id: str = Form(default="seattle_wa_dadu_2026"),
        site_address: str | None = Form(default=None),
        parcel_apn: str | None = Form(default=None),
        applicant_name: str | None = Form(default="Pre-Check Applicant"),
        lookup_live_gis: bool = Form(default=False),
        _rl: None = Depends(upload_rate_guard),
    ) -> dict[str, Any]:
        """Run an ephemeral pre-submission mock plan check on a PDF without entering the City Hall queue."""
        import tempfile

        pdf_bytes = await plan_pdf.read(MAX_PDF_UPLOAD_BYTES + 1)
        if len(pdf_bytes) > MAX_PDF_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"PDF exceeds the {MAX_PDF_UPLOAD_BYTES // (1024 * 1024)} MB upload limit.",
            )
        if len(pdf_bytes) < 100 or not pdf_bytes.startswith(b"%PDF"):
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF document.")

        active_orch = resolve_orchestrator(code_pack_id=code_pack_id)
        with tempfile.TemporaryDirectory(prefix="permit_precheck_") as tmpdir:
            tmp_pdf = Path(tmpdir) / "precheck_plan_set.pdf"
            tmp_pdf.write_bytes(pdf_bytes)
            artifact = active_orch.review_application(
                pdf_path=tmp_pdf,
                site_address=site_address,
                parcel_apn=parcel_apn,
                applicant_name=applicant_name,
                application_id="PRECHECK-PDF",
                lookup_live_gis=bool(lookup_live_gis or site_address or parcel_apn),
            )

        ro = artifact.review_output
        counts = {"PASS": 0, "FAIL": 0, "ESCALATE": 0, "MISSING_INFO": 0}
        for f in ro.findings:
            counts[f.status.value] = counts.get(f.status.value, 0) + 1
        readiness_pct = round((counts["PASS"] / max(len(ro.findings), 1)) * 100.0, 1)

        return {
            "ephemeral": True,
            "code_pack_id": active_orch.code_pack.manifest.pack_id,
            "jurisdiction_name": active_orch.code_pack.manifest.jurisdiction_name,
            "permit_type_name": active_orch.code_pack.manifest.permit_type_name,
            "overall_disposition": ro.overall_disposition.value,
            "readiness_score_pct": readiness_pct,
            "status_counts": counts,
            "extracted_facts": ro.extracted_facts,
            "findings": [f.model_dump() for f in ro.findings],
            "correction_letter_markdown": ro.correction_letter_markdown,
            "latency_seconds": ro.latency_seconds,
            "disclaimer": (
                "Applicant Ephemeral PDF Pre-Check — Not Entered Into Official City Hall Queue "
                "and Not an Official Permit Determination."
            ),
        }

    # ------------------------------------------------------------------
    # Phase 9 (v3.0) — Code Pack Studio, Ordinance Impact & ERP Adapters
    # ------------------------------------------------------------------

    @app.get("/api/code-packs/{pack_id}")
    def get_code_pack_detail(pack_id: str) -> dict[str, Any]:
        pack = all_packs.get(pack_id)
        if pack is None:
            raise HTTPException(status_code=404, detail=f"Unknown code_pack_id '{pack_id}'.")
        return {
            "manifest": pack.manifest.model_dump(),
            "rules": [r.model_dump() for r in pack.rules],
            "sections": [
                {
                    "section_id": s.section_id,
                    "title": s.title,
                    "body": s.body,
                    "corpus_file": s.corpus_file,
                }
                for s in pack.sections.values()
            ],
        }

    @app.get("/api/code-packs/{pack_id}/rag-search")
    def search_code_pack_rag(
        pack_id: str,
        q: str = Query(min_length=2, description="Legal / zoning query"),
        top_k: int = Query(default=5, ge=1, le=12),
    ) -> dict[str, Any]:
        retriever = pack_retrievers.get(pack_id)
        if retriever is None:
            raise HTTPException(status_code=404, detail=f"Unknown code_pack_id '{pack_id}'.")
        hits = retriever.search(q, top_k=top_k)
        return {
            "code_pack_id": pack_id,
            "query": q,
            "count": len(hits),
            "results": [
                {
                    "section_id": h.section_id,
                    "title": h.title,
                    "body": h.body,
                    "corpus_file": h.corpus_file,
                    "rrf_score": round(h.rrf_score, 4),
                    "bm25_score": round(h.bm25_score, 4),
                    "vector_score": round(h.vector_score, 4),
                    "associated_rule_ids": list(h.associated_rule_ids),
                }
                for h in hits
            ],
        }

    @app.post("/api/code-packs/{pack_id}/impact-analysis")
    def run_ordinance_impact_analysis(
        pack_id: str,
        payload: OrdinanceImpactRequest,
    ) -> dict[str, Any]:
        pack = all_packs.get(pack_id)
        if pack is None:
            raise HTTPException(status_code=404, detail=f"Unknown code_pack_id '{pack_id}'.")
        if pack.manifest.permit_type == "cityhall_311_pra":
            raise HTTPException(
                status_code=400,
                detail="Ordinance dimensional impact analysis applies to building permit Code Packs.",
            )
        try:
            report = ordinance_impact_simulator.simulate_amendment(
                base_pack=pack,
                parameter_overrides=payload.parameter_overrides,
                portfolio_records=store.list_raw_portfolio_records(),
            )
            return report.model_dump()
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/applications/{application_id}/erp-export")
    def export_application_erp_payload(
        application_id: str,
        system: Literal["accela", "energov"] = Query(default="accela"),
        download: bool = Query(default=False),
    ) -> Response:
        import json as _json

        try:
            detail = store.get_application_detail(application_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        erp_dict = (
            format_accela_v4_payload(detail)
            if system == "accela"
            else format_tyler_energov_payload(detail)
        )
        raw_bytes = _json.dumps(erp_dict, indent=2).encode("utf-8")
        headers: dict[str, str] = {}
        if download:
            headers["Content-Disposition"] = (
                f'attachment; filename="{application_id}_{system}_sync.json"'
            )
        return Response(
            content=raw_bytes,
            media_type="application/json",
            headers=headers,
        )

    @app.post("/api/erp/intake/accela-normalize")
    def normalize_accela_webhook(payload: dict[str, Any]) -> dict[str, Any]:
        form = normalize_accela_webhook_to_form(payload)
        return {"normalized_form": form.model_dump()}

    # ------------------------------------------------------------------
    # Phase 10 (v3.5) — Cryptographic SHA-256 Audit Ledger Verification
    # ------------------------------------------------------------------

    @app.get("/api/audit/verify")
    def verify_audit_ledger(
        expected_head: str | None = Query(
            default=None,
            description="Externally anchored head SHA-256 to compare against.",
        ),
    ) -> dict[str, Any]:
        return store.verify_audit_ledger_integrity(expected_head=expected_head)

    # ------------------------------------------------------------------
    # Phase 11 (v4.0) — Redline Plan PDFs, Batch ZIP Intake & Ordinance Compiler
    # ------------------------------------------------------------------

    @app.get("/api/applications/{application_id}/redline-pdf")
    def export_application_redline_pdf(
        application_id: str,
        download: bool = Query(default=True),
    ) -> Response:
        try:
            detail = store.get_application_detail(application_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        ro = detail["review_output"]
        try:
            pdf_bytes = export_redlined_plan_set_pdf(
                pdf_path=detail["pdf_path"],
                application_id=application_id,
                site_address=detail["site_address"],
                overall_disposition=detail["overall_disposition"],
                findings=ro.get("findings", []),
                signed_off=bool(detail["signed_off"]),
                signed_off_by=detail["signed_off_by"],
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        disposition_mode = "attachment" if download else "inline"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": (
                    f'{disposition_mode}; filename="{application_id}_redlined_plans.pdf"'
                )
            },
        )

    @app.post("/api/applications/batch-upload")
    async def upload_batch_zip(
        batch_zip: UploadFile = File(...),
        code_pack_id: str = Form(default="seattle_wa_dadu_2026"),
        batch_prefix: str | None = Form(default=None),
        _role: MunicipalRole = Depends(
            require_municipal_role(
                MunicipalRole.PERMIT_TECH,
                MunicipalRole.EXAMINER,
                MunicipalRole.SUPERVISOR,
            )
        ),
    ) -> dict[str, Any]:
        active_orch = resolve_orchestrator(code_pack_id=code_pack_id)
        zip_bytes = await batch_zip.read(MAX_ZIP_UPLOAD_BYTES + 1)
        if len(zip_bytes) > MAX_ZIP_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"ZIP exceeds the {MAX_ZIP_UPLOAD_BYTES // (1024 * 1024)} MB upload limit.",
            )
        processor = BatchPermitProcessor(
            orchestrator=active_orch,
            store=store,
            uploads_dir=resolved_uploads,
        )
        try:
            report = processor.process_zip_bytes(
                zip_bytes=zip_bytes,
                batch_prefix=(batch_prefix.strip() if batch_prefix and batch_prefix.strip() else None),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"disclaimer": GOVERNANCE_DISCLAIMER, "report": report.model_dump()}

    @app.get("/api/compiler/sample")
    def get_sample_ordinance() -> dict[str, Any]:
        return {
            "jurisdiction_slug": "portland_or",
            "jurisdiction_name": "City of Portland, OR",
            "permit_type_name": "Detached ADU (PCC Title 33.205 & RIP2)",
            "ordinance_markdown": SAMPLE_PORTLAND_OR_ORDINANCE,
        }

    @app.post("/api/compiler/compile", response_model=None)
    def compile_ordinance_to_code_pack(
        req: OrdinanceCompileRequest,
        format: Literal["json", "zip"] = Query(default="json"),
        _role: MunicipalRole = Depends(
            require_municipal_role(MunicipalRole.EXAMINER, MunicipalRole.SUPERVISOR)
        ),
    ) -> Response | dict[str, Any]:
        try:
            bundle = ordinance_compiler.compile(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if format == "zip":
            zip_bytes = ordinance_compiler.package_as_zip_bytes(bundle)
            return Response(
                content=zip_bytes,
                media_type="application/zip",
                headers={
                    "Content-Disposition": f'attachment; filename="{bundle.pack_id}.zip"'
                },
            )
        return bundle.model_dump()

    # ------------------------------------------------------------------
    # Phase 12 (v4.5) — Native AutoCAD .DXF Intake & Live Pack Hot-Install
    # ------------------------------------------------------------------

    @app.post("/api/compiler/install")
    def hot_install_compiled_code_pack(
        req: OrdinanceCompileRequest,
        persist_to_disk: bool = Query(default=False),
        allow_defaulted_parameters: bool = Query(default=False),
        _role: MunicipalRole = Depends(
            require_municipal_role(MunicipalRole.SUPERVISOR, MunicipalRole.ADMIN)
        ),
    ) -> dict[str, Any]:
        """Compile and hot-register a new municipal Code Pack live with zero server restart."""
        try:
            bundle = ordinance_compiler.compile(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if bundle.requires_human_review and not allow_defaulted_parameters:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        "Refusing to hot-install: these thresholds were not found in the ordinance "
                        "text and would silently use built-in defaults. Fix the source text or pass "
                        "allow_defaulted_parameters=true after human review."
                    ),
                    "defaulted_parameters": bundle.defaulted_parameters,
                },
            )

        _, sections = ordinance_compiler._parse_or_normalize_sections(
            bundle.normalized_corpus_markdown, "corpus/compiled_ordinance.md"
        )
        pack_root = repo_root / "code_packs"
        if persist_to_disk:
            saved_dir = ordinance_compiler.write_to_directory(bundle, pack_root)
            live_pack = CodePack.load(saved_dir)
        else:
            live_pack = CodePack(
                root_dir=pack_root / bundle.pack_id,
                manifest=bundle.manifest,
                rules=bundle.rules,
                sections=sections,
            )

        pid = live_pack.manifest.pack_id
        all_packs[pid] = live_pack
        orchestrators_by_pack_id[pid] = PermitReviewOrchestrator(
            code_pack=live_pack, gis_client=gis_client
        )
        pack_retrievers[pid] = HybridCodeRetriever(live_pack)
        what_if_simulator.register_pack(live_pack)

        return {
            "installed": True,
            "persisted_to_disk": persist_to_disk,
            "pack_id": pid,
            "registered_code_packs": sorted(all_packs.keys()),
            "bundle": bundle.model_dump(),
        }

    @app.get("/api/cad/sample-dxf")
    def download_sample_dxf(compliant: bool = Query(default=True)) -> Response:
        dxf_str = generate_sample_adu_dxf(compliant=compliant)
        fname = "sample_compliant_adu.dxf" if compliant else "sample_noncompliant_adu.dxf"
        return Response(
            content=dxf_str.encode("utf-8"),
            media_type="application/dxf",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @app.post("/api/applications/upload-dxf")
    async def upload_dxf_application(
        cad_dxf: UploadFile = File(...),
        code_pack_id: str = Form(default="seattle_wa_dadu_2026"),
        applicant_name: str = Form(default="CAD Architect Submittal"),
        application_id: str | None = Form(default=None),
        current_user: AuthenticatedUser | None = Depends(optional_authenticated_user),
        _rl: None = Depends(upload_rate_guard),
    ) -> dict[str, Any]:
        """Ingest an AutoCAD ASCII `.dxf` site drawing, compute exact geometry, render PDF & review."""
        raw_bytes = await cad_dxf.read(MAX_DXF_UPLOAD_BYTES + 1)
        if len(raw_bytes) > MAX_DXF_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"DXF exceeds the {MAX_DXF_UPLOAD_BYTES // (1024 * 1024)} MB upload limit.",
            )
        try:
            dxf_text = raw_bytes.decode("utf-8", errors="replace")
            geom = parse_dxf_geometry(dxf_text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        active_orch = resolve_orchestrator(code_pack_id=code_pack_id)
        target_app_id = (
            application_id.strip()
            if application_id and application_id.strip()
            else f"CAD-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        )

        # Ensure zoning defaults to the target pack's permitted zone if CAD didn't override it
        if (
            geom.zoning_district == "NR3"
            and active_orch.code_pack.manifest.jurisdiction != "seattle_wa"
            and active_orch.code_pack.manifest.supported_zones
        ):
            geom.zoning_district = active_orch.code_pack.manifest.supported_zones[0]

        form = dxf_extraction_to_form(
            geom=geom,
            application_id=target_app_id,
            jurisdiction=active_orch.code_pack.manifest.jurisdiction,
            permit_type=active_orch.code_pack.manifest.permit_type,
            applicant_name=applicant_name,
        )

        try:
            validate_application_id(target_app_id)
            app_dir = resolve_child_dir(resolved_uploads, target_app_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        resolved_owner_id = _enforce_tenant_write_access(target_app_id, current_user)
        app_dir.mkdir(parents=True, exist_ok=True)
        (app_dir / "site_plan.dxf").write_bytes(raw_bytes)
        rendered_pdf = render_dxf_to_architectural_pdf(
            geom=geom,
            out_pdf_path=app_dir / "plan_set.pdf",
            application_id=target_app_id,
        )

        artifact = active_orch.review_application(
            pdf_path=rendered_pdf,
            form=form,
            application_id=target_app_id,
            lookup_live_gis=False,
        )
        store.upsert_agent_run(
            form=form,
            pdf_path=rendered_pdf,
            artifact=artifact,
            owner_user_id=resolved_owner_id,
        )
        if current_user and current_user.role == "applicant":
            detail = store.get_user_application_detail(target_app_id, current_user.user_id)
        else:
            detail = store.get_application_detail(target_app_id)
        return {
            "disclaimer": GOVERNANCE_DISCLAIMER,
            "cad_geometry": geom.model_dump(),
            **detail,
        }

    # ------------------------------------------------------------------
    # Phase 13 (v5.0) — National Multi-State Benchmark & Public Tracker
    # ------------------------------------------------------------------

    @app.get("/api/benchmarks/national")
    def get_national_benchmark_scorecard() -> dict[str, Any]:
        scorecard = run_national_benchmark()
        return scorecard.model_dump()

    @app.get("/api/public/track/{application_id}")
    def get_public_permit_tracker(application_id: str) -> dict[str, Any]:
        try:
            validate_application_id(application_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            return store.get_public_application_tracker(application_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Phase 14 (v6.0) — Multi-Tenant Architect Studio SaaS Auth & Workspace
    # ------------------------------------------------------------------

    @app.post("/api/auth/register")
    def register_studio_account(
        payload: StudioRegisterRequest,
        _rl: None = Depends(auth_rate_guard),
    ) -> dict[str, Any]:
        """Public self-registration for Architect / Applicant Studios (hardcoded role='applicant')."""
        try:
            user = store.create_user(
                email=payload.email,
                password=payload.password,
                full_name=payload.full_name,
                studio_name=payload.studio_name,
                role="applicant",
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        token = issue_jwt_token(user, ttl_seconds=86400)
        return {
            "token": token,
            "token_type": "Bearer",
            "expires_in": 86400,
            "user": asdict(user),
        }

    @app.post("/api/auth/login")
    def login_studio_account(
        payload: StudioLoginRequest,
        _rl: None = Depends(auth_rate_guard),
    ) -> dict[str, Any]:
        user = store.authenticate_user(email=payload.email, password=payload.password)
        if user is None:
            raise HTTPException(status_code=401, detail="Invalid email address or password.")
        token = issue_jwt_token(user, ttl_seconds=86400)
        return {
            "token": token,
            "token_type": "Bearer",
            "expires_in": 86400,
            "user": asdict(user),
        }

    @app.get("/api/auth/me")
    def get_current_studio_user(
        current_user: AuthenticatedUser = Depends(require_authenticated_user),
    ) -> dict[str, Any]:
        return {"user": asdict(current_user)}

    @app.get("/api/my/projects")
    def list_my_studio_projects(
        current_user: AuthenticatedUser = Depends(require_authenticated_user),
    ) -> dict[str, Any]:
        workspace = store.list_user_applications(current_user.user_id)
        return {
            "disclaimer": GOVERNANCE_DISCLAIMER,
            "studio_name": current_user.studio_name,
            "user": asdict(current_user),
            **workspace,
        }

    @app.get("/api/my/projects/{application_id}")
    def get_my_studio_project_detail(
        application_id: str,
        current_user: AuthenticatedUser = Depends(require_authenticated_user),
    ) -> dict[str, Any]:
        try:
            validate_application_id(application_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            detail = store.get_user_application_detail(application_id, current_user.user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {"disclaimer": GOVERNANCE_DISCLAIMER, **detail}

    @app.get("/api/my/projects/{application_id}/redline-pdf")
    def download_my_studio_redline_pdf(
        application_id: str,
        current_user: AuthenticatedUser = Depends(require_authenticated_user),
    ) -> Response:
        try:
            validate_application_id(application_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            # Verify strict tenant ownership first
            _ = store.get_user_application_detail(application_id, current_user.user_id)
            full_detail = store.get_application_detail(application_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        ro = full_detail["review_output"]
        pdf_bytes = export_redlined_plan_set_pdf(
            pdf_path=full_detail["pdf_path"],
            application_id=application_id,
            site_address=full_detail["site_address"],
            overall_disposition=full_detail["overall_disposition"],
            findings=ro.get("findings", []),
            signed_off=bool(full_detail["signed_off"]),
            signed_off_by=full_detail["signed_off_by"],
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{application_id}_studio_redline.pdf"'
            },
        )

    return app


app = create_app()


def run_server() -> None:
    host = os.environ.get("PERMIT_API_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT") or os.environ.get("PERMIT_API_PORT", "8000"))
    uvicorn.run("permit_agent.api.app:app", host=host, port=port, reload=False)
