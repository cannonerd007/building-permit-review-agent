"""Bidirectional Municipal Permitting ERP Adapters (Accela Civic Platform & Tyler EnerGov).

Bridges the Building Permit Review Copilot with legacy municipal permitting ERPs:
1. Accela Civic Platform Construct REST API v4 (powering Seattle SDCI's Seattle Services Portal)
2. Tyler Technologies EnerGov `PlanReviewCase` REST schema
3. Inbound Accela `DocumentUploadAfter` / `ApplicationSubmitAfter` EMSE webhook normalizer

Governance Guardrail (PRD Section 9):
An exported ERP payload marks workflow status as `DRAFT_AI_PRECHECK` (`officialDetermination=False`)
until a human Plan Examiner has completed sign-off (`signed_off=True`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from permit_agent.schemas import ApplicationForm


def format_accela_v4_payload(app_detail: dict[str, Any]) -> dict[str, Any]:
    """Serialize a stored ApplicationDetail dict into an Accela Construct API v4 sync bundle."""
    ro = app_detail.get("review_output", app_detail)
    form = app_detail.get("form", {})
    findings = app_detail.get("findings") or ro.get("findings", [])
    signed_off = bool(app_detail.get("signed_off", False))
    disp = app_detail.get("overall_disposition") or ro.get("overall_disposition", "NEEDS_HUMAN_JUDGMENT")
    jurisdiction = ro.get("jurisdiction", form.get("jurisdiction", "seattle_wa"))
    permit_type = ro.get("permit_type", form.get("permit_type", "detached_adu"))

    agency_map = {
        "seattle_wa": "SEATTLE",
        "sanjose_ca": "SANJOSE",
        "austin_tx": "AUSTIN",
        "india_nbc": "INDIA_OBPS",
    }
    agency_code = agency_map.get(jurisdiction, jurisdiction.upper())
    accela_workflow_status_map = {
        "READY_FOR_VERIFICATION": "Approved - Pending Issuance" if signed_off else "Pre-Check Passed (Await Examiner)",
        "CORRECTIONS_REQUIRED": "Additional Info Required" if signed_off else "Draft Corrections Ready (Await Examiner)",
        "NEEDS_HUMAN_JUDGMENT": "Assigned to Senior Planner (Escalated)",
    }

    conditions: list[dict[str, Any]] = []
    for f in findings:
        st = f.get("status")
        if st == "PASS":
            continue
        cit = f.get("citation", {})
        conditions.append(
            {
                "conditionGroup": "Zoning & Plan Review",
                "conditionType": "Hold" if st in ("FAIL", "ESCALATE") else "Required Document",
                "impactCode": "Lock" if st == "ESCALATE" else "Notice",
                "status": "Applied",
                "conditionName": f"[{f.get('rule_id')}] {cit.get('section_id', '')}",
                "shortComments": f.get("summary", ""),
                "longComments": (
                    f"Code Section: {cit.get('section_id')} — {cit.get('title')}\n"
                    f"Finding: {f.get('summary')}\n"
                    f"Required Action: {f.get('recommended_action') or 'Reviewer determination required.'}"
                ),
            }
        )

    return {
        "erpSystem": "Accela Civic Platform",
        "schemaVersion": "Construct REST API v4",
        "serviceProviderCode": agency_code,
        "exportedAtUtc": datetime.now(timezone.utc).isoformat(),
        "governance": {
            "isOfficialPermitDetermination": signed_off,
            "humanSignOffCompleted": signed_off,
            "signedOffBy": app_detail.get("signed_off_by"),
            "signedOffAt": app_detail.get("signed_off_at"),
            "banner": (
                "Examiner-Verified Plan Review Determination"
                if signed_off
                else "AI-Assisted Pre-Check — Not an Official Permit Determination"
            ),
        },
        "record": {
            "customId": app_detail.get("application_id"),
            "module": "Building",
            "type": {
                "group": "Building",
                "type": "Residential",
                "subType": "Detached ADU" if permit_type == "detached_adu" else "Deck",
                "category": "New",
            },
            "addresses": [
                {
                    "streetAddress": app_detail.get("site_address") or form.get("site_address"),
                    "isPrimary": "Y",
                }
            ],
            "parcels": [
                {
                    "parcelNumber": app_detail.get("parcel_apn") or form.get("parcel_apn"),
                    "isPrimary": "Y",
                    "zoningDistrict": app_detail.get("zoning_district") or form.get("zoning_district"),
                }
            ],
        },
        "workflowTaskUpdate": {
            "taskDescription": "Zoning & Ordinance Plan Review",
            "disposition": accela_workflow_status_map.get(disp, "In Review"),
            "dispositionNote": app_detail.get("correction_letter_markdown")
            or ro.get("correction_letter_markdown", ""),
            "actionByUserId": app_detail.get("signed_off_by") or "AI_PRECHECK_COPILOT_DRAFT",
        },
        "recordConditions": conditions,
        "asiCustomFields": ro.get("extracted_facts", {}),
    }


def format_tyler_energov_payload(app_detail: dict[str, Any]) -> dict[str, Any]:
    """Serialize a stored ApplicationDetail dict into a Tyler EnerGov PlanReviewCase bundle."""
    ro = app_detail.get("review_output", app_detail)
    form = app_detail.get("form", {})
    findings = app_detail.get("findings") or ro.get("findings", [])
    signed_off = bool(app_detail.get("signed_off", False))
    disp = app_detail.get("overall_disposition") or ro.get("overall_disposition", "NEEDS_HUMAN_JUDGMENT")

    energov_item_reviews: list[dict[str, Any]] = []
    corrections: list[dict[str, Any]] = []

    for f in findings:
        st = f.get("status", "PASS")
        cit = f.get("citation", {})
        energov_item_reviews.append(
            {
                "ReviewItemCode": f.get("rule_id"),
                "Category": f.get("category"),
                "Status": (
                    "Passed"
                    if st == "PASS"
                    else ("RequiresCorrections" if st in ("FAIL", "MISSING_INFO") else "OnHoldEscalated")
                ),
                "CodeReference": cit.get("section_id"),
                "Comments": f.get("summary"),
            }
        )
        if st in ("FAIL", "MISSING_INFO"):
            corrections.append(
                {
                    "CorrectionType": f.get("category"),
                    "RuleCode": f.get("rule_id"),
                    "MunicipalCodeSection": cit.get("section_id"),
                    "Comments": f.get("summary"),
                    "CorrectiveActionRequired": f.get("recommended_action") or "Revise and resubmit plan sheet.",
                    "Resolved": False,
                }
            )

    return {
        "erpSystem": "Tyler Technologies EnerGov",
        "schemaVersion": "EnerGov PlanReview v2026.1",
        "exportedAtUtc": datetime.now(timezone.utc).isoformat(),
        "OfficialDetermination": signed_off,
        "VerifiedByExaminer": app_detail.get("signed_off_by"),
        "VerifiedTimestamp": app_detail.get("signed_off_at"),
        "PermitCase": {
            "PermitNumber": app_detail.get("application_id"),
            "Jurisdiction": ro.get("jurisdiction", form.get("jurisdiction", "seattle_wa")),
            "WorkClass": ro.get("permit_type", form.get("permit_type", "detached_adu")),
            "MainAddress": app_detail.get("site_address") or form.get("site_address"),
            "MainParcelNumber": app_detail.get("parcel_apn") or form.get("parcel_apn"),
            "ZoneCode": app_detail.get("zoning_district") or form.get("zoning_district"),
            "SubmittalStatus": disp if signed_off else f"DRAFT_{disp}",
        },
        "PlanReviewSubmittal": {
            "ItemReviewActions": energov_item_reviews,
            "CorrectionItems": corrections,
            "CorrectionLetterMarkdown": app_detail.get("correction_letter_markdown")
            or ro.get("correction_letter_markdown", ""),
        },
    }


def normalize_accela_webhook_to_form(webhook_payload: dict[str, Any]) -> ApplicationForm:
    """Normalize an inbound Accela Construct / EMSE webhook JSON payload into `ApplicationForm`."""
    rec = webhook_payload.get("record") or webhook_payload
    asi = webhook_payload.get("asiCustomFields") or rec.get("customFields") or {}

    addresses = rec.get("addresses") or [{}]
    parcels = rec.get("parcels") or [{}]
    contacts = rec.get("contacts") or [{}]

    agency = str(webhook_payload.get("serviceProviderCode", "SEATTLE")).upper()
    if "SANJOSE" in agency or agency == "SJ":
        jurisdiction = "sanjose_ca"
        default_zone = "R-1-8"
    elif "AUSTIN" in agency or agency == "ATX":
        jurisdiction = "austin_tx"
        default_zone = "SF-3"
    elif "INDIA" in agency or "OBPS" in agency or "UDCPR" in agency:
        jurisdiction = "india_nbc"
        default_zone = "R-1"
    else:
        jurisdiction = "seattle_wa"
        default_zone = "NR3"
    sub_type = str((rec.get("type") or {}).get("subType", "Detached ADU")).lower()
    permit_type = "residential_deck" if "deck" in sub_type else "detached_adu"

    return ApplicationForm(
        application_id=str(rec.get("customId") or rec.get("id") or "ACCELA-IMPORT-001"),
        jurisdiction=jurisdiction,
        permit_type=permit_type,
        site_address=str(addresses[0].get("streetAddress") or "Unspecified Accela Address"),
        parcel_apn=str(parcels[0].get("parcelNumber") or "UNSPECIFIED"),
        zoning_district=str(parcels[0].get("zoningDistrict") or asi.get("zoning_district") or default_zone),
        applicant_name=str(contacts[0].get("fullName") or asi.get("applicant_name") or "Accela Portal Applicant"),
        applicant_signed=bool(asi.get("applicant_signed", True)),
        lot_area_sqft=float(asi.get("lot_area_sqft", 5000.0)),
        existing_house_footprint_sqft=float(asi.get("existing_house_footprint_sqft", 1400.0)),
        existing_other_structures_footprint_sqft=float(asi.get("existing_other_structures_footprint_sqft", 0.0)),
        existing_adu_count=int(asi.get("existing_adu_count", 0)),
        proposed_dadu_footprint_sqft=float(asi.get("proposed_dadu_footprint_sqft", 600.0)),
        proposed_dadu_gfa_sqft=float(asi.get("proposed_dadu_gfa_sqft", 800.0)),
        attached_garage_sqft=float(asi.get("attached_garage_sqft", 0.0)),
        bike_storage_sqft=float(asi.get("bike_storage_sqft", 0.0)),
        proposed_base_height_ft=float(asi.get("proposed_base_height_ft", 16.0)),
        proposed_ridge_height_ft=float(asi.get("proposed_ridge_height_ft", 20.0)),
        roof_pitch_rise_per_12=float(asi.get("roof_pitch_rise_per_12", 5.0)),
        front_setback_ft=float(asi.get("front_setback_ft", 20.0)),
        rear_setback_ft=float(asi.get("rear_setback_ft", 5.0)),
        side_setback_min_ft=float(asi.get("side_setback_min_ft", 5.0)),
        side_setback_avg_ft=float(asi.get("side_setback_avg_ft", 6.0)),
        building_separation_ft=float(asi.get("building_separation_ft", 6.0)),
        pedestrian_path_width_ft=float(asi.get("pedestrian_path_width_ft", 3.5)),
        off_street_parking_spaces_proposed=int(asi.get("off_street_parking_spaces_proposed", 0)),
        abuts_alley=bool(asi.get("abuts_alley", False)),
        is_garage_conversion=bool(asi.get("is_garage_conversion", False)),
        proposed_deck_area_sqft=float(asi.get("proposed_deck_area_sqft", 0.0)),
        deck_height_above_grade_in=float(asi.get("deck_height_above_grade_in", 0.0)),
        guardrail_height_in=float(asi["guardrail_height_in"]) if asi.get("guardrail_height_in") is not None else None,
        baluster_spacing_in=float(asi["baluster_spacing_in"]) if asi.get("baluster_spacing_in") is not None else None,
        deck_is_covered=bool(asi.get("deck_is_covered", False)),
        eca_flag=asi.get("eca_flag"),
        exceptional_tree_conflict=bool(asi.get("exceptional_tree_conflict", False)),
        historic_or_shoreline_overlay=asi.get("historic_or_shoreline_overlay"),
        average_grade_method_ambiguous=bool(asi.get("average_grade_method_ambiguous", False)),
    )
