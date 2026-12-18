"""Programmatic generator for the 28-case Seattle Detached ADU Benchmark Suite.

Generates realistic multi-sheet architectural PDF plan sets (Cover Sheet,
scaled Site Plan, Floor Plan, Exterior Elevations) using PyMuPDF vector CAD
primitives—plus degraded low-DPI raster scans, form-vs-plan discrepancies,
missing sheets, and Seattle overlay edge cases—paired with structured
ApplicationForm JSON and authoritative GroundTruthCase labels.
"""

from __future__ import annotations

import io
import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import pymupdf as fitz
from PIL import Image, ImageFilter

from permit_agent.schemas import (
    ApplicationForm,
    ExpectedFindingLabel,
    FindingStatus,
    GroundTruthCase,
    OverallDisposition,
)

PAGE_W = 792.0  # 11 in landscape
PAGE_H = 612.0  # 8.5 in landscape


@dataclass
class CaseSpec:
    """Blueprint for generating one complete test application package."""

    case_id: str
    cohort: str
    title: str
    description: str
    site_address: str
    parcel_apn: str
    zoning_district: str = "NR3"
    applicant_name: str = "Cascade Backyard Homes LLC"
    applicant_signed: bool = True

    # True architectural plan metrics (what is actually drawn on the sheets)
    lot_area_sqft: float = 6000.0
    existing_house_footprint_sqft: float = 1500.0
    existing_other_structures_footprint_sqft: float = 0.0
    existing_adu_count: int = 0
    proposed_dadu_footprint_sqft: float = 650.0
    proposed_dadu_gfa_sqft: float = 850.0
    attached_garage_sqft: float = 0.0
    bike_storage_sqft: float = 0.0
    proposed_base_height_ft: float = 24.0
    proposed_ridge_height_ft: float = 24.0
    roof_pitch_rise_per_12: float = 0.0
    front_setback_ft: float = 22.0
    rear_setback_ft: float = 8.0
    side_setback_min_ft: float = 5.5
    side_setback_avg_ft: float = 6.0
    building_separation_ft: float = 12.0
    pedestrian_path_width_ft: float = 3.5
    off_street_parking_spaces_proposed: int = 0
    abuts_alley: bool = False
    is_garage_conversion: bool = False

    # Overlays & ambiguities
    eca_flag: Optional[str] = None
    exceptional_tree_conflict: bool = False
    historic_or_shoreline_overlay: Optional[str] = None
    average_grade_method_ambiguous: bool = False

    # Deliberate submittal defects / discrepancies
    omit_elevations_sheet: bool = False
    omit_north_and_scale: bool = False
    raster_degrade_site_plan: bool = False
    form_overrides: dict[str, Any] = field(default_factory=dict)

    # Expected evaluation labels
    expected_disposition: OverallDisposition = OverallDisposition.READY_FOR_VERIFICATION
    expected_findings: list[tuple[str, FindingStatus, str, str]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# CAD Drawing Helpers (PyMuPDF)
# ---------------------------------------------------------------------------


def _draw_border_and_titleblock(
    page: fitz.Page,
    spec: CaseSpec,
    sheet_code: str,
    sheet_title: str,
    scale_label: str,
) -> None:
    navy = (0.08, 0.16, 0.28)
    gray = (0.45, 0.48, 0.52)
    light_bg = (0.96, 0.97, 0.99)

    # Outer & inner architectural borders
    page.draw_rect(fitz.Rect(18, 18, PAGE_W - 18, PAGE_H - 18), color=navy, width=1.8)
    page.draw_rect(fitz.Rect(22, 22, PAGE_W - 22, PAGE_H - 22), color=navy, width=0.6)

    # Right-hand title block column
    tb_x = PAGE_W - 175
    tb_rect = fitz.Rect(tb_x, 22, PAGE_W - 22, PAGE_H - 22)
    page.draw_rect(tb_rect, color=navy, fill=light_bg, width=1.2)

    y = 42
    page.insert_text((tb_x + 10, y), "CITY OF SEATTLE — SDCI", fontsize=8.5, color=navy)
    y += 14
    page.insert_text((tb_x + 10, y), "BUILDING PERMIT PLAN SET", fontsize=9.5, color=navy)
    y += 12
    page.draw_line((tb_x, y), (PAGE_W - 22, y), color=navy, width=0.8)

    fields = [
        ("APPLICATION ID", spec.case_id),
        ("PERMIT TYPE", "DETACHED ADU (DADU)"),
        ("SITE ADDRESS", spec.site_address),
        ("PARCEL APN", spec.parcel_apn),
        ("ZONING DISTRICT", spec.zoning_district),
        ("APPLICANT", spec.applicant_name[:22]),
        ("SCALE", scale_label),
        ("DATE", "2026-12-18"),
    ]
    y += 16
    for label, val in fields:
        page.insert_text((tb_x + 10, y), label, fontsize=6.5, color=gray)
        y += 11
        page.insert_text((tb_x + 10, y), str(val), fontsize=8.0, color=(0.05, 0.05, 0.05))
        y += 16
        page.draw_line((tb_x, y - 6), (PAGE_W - 22, y - 6), color=(0.82, 0.85, 0.88), width=0.5)

    # Bottom sheet number badge
    page.draw_line((tb_x, PAGE_H - 115), (PAGE_W - 22, PAGE_H - 115), color=navy, width=1.0)
    page.insert_text((tb_x + 10, PAGE_H - 96), "SHEET TITLE", fontsize=6.5, color=gray)
    page.insert_text((tb_x + 10, PAGE_H - 82), sheet_title, fontsize=9.0, color=navy)
    page.insert_text((tb_x + 10, PAGE_H - 58), "SHEET NO.", fontsize=6.5, color=gray)
    page.insert_text((tb_x + 10, PAGE_H - 34), sheet_code, fontsize=20.0, color=navy)


def _draw_dim_line(
    page: fitz.Page,
    p1: tuple[float, float],
    p2: tuple[float, float],
    label: str,
    offset: tuple[float, float] = (0.0, -6.0),
    color: tuple[float, float, float] = (0.72, 0.12, 0.12),
) -> None:
    page.draw_line(p1, p2, color=color, width=0.9)
    # Architectural 45-degree tick marks at endpoints
    for px, py in (p1, p2):
        page.draw_line((px - 3.5, py + 3.5), (px + 3.5, py - 3.5), color=color, width=1.0)
    mx = (p1[0] + p2[0]) / 2.0 + offset[0]
    my = (p1[1] + p2[1]) / 2.0 + offset[1]
    page.insert_text((mx, my), label, fontsize=7.5, color=color)


def _render_cover_sheet(doc: fitz.Document, spec: CaseSpec, form: ApplicationForm) -> None:
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    _draw_border_and_titleblock(page, spec, "G0.1", "COVER & APPLICATION", "N/A")

    navy = (0.08, 0.16, 0.28)
    page.insert_text(
        (40, 52),
        "SHEET G0.1 — COVER SHEET & PERMIT APPLICATION SUMMARY",
        fontsize=12.5,
        color=navy,
    )
    page.insert_text(
        (40, 68),
        f"Project: New/Converted Detached Accessory Dwelling Unit (DADU) at {spec.site_address}",
        fontsize=8.8,
        color=(0.2, 0.2, 0.2),
    )

    # Declared Form Summary Table
    box = fitz.Rect(40, 84, 595, 350)
    page.draw_rect(box, color=navy, width=0.9)
    page.draw_rect(fitz.Rect(40, 84, 595, 106), color=navy, fill=(0.90, 0.93, 0.97), width=0.9)
    page.insert_text((48, 99), "DECLARED APPLICATION FORM METRICS (APPLICANT SUBMITTAL)", fontsize=8.5, color=navy)

    rows = [
        ("Parcel APN / Zone", f"{form.parcel_apn}  |  Zone: {form.zoning_district}"),
        ("Declared Lot Area", f"{form.lot_area_sqft:.1f} sq ft"),
        ("Existing House Footprint", f"{form.existing_house_footprint_sqft:.1f} sq ft"),
        ("Other Accessory Footprint", f"{form.existing_other_structures_footprint_sqft:.1f} sq ft"),
        ("Existing ADU Count on Lot", f"{form.existing_adu_count}"),
        ("Proposed DADU Footprint", f"{form.proposed_dadu_footprint_sqft:.1f} sq ft"),
        (
            "Proposed DADU Gross Floor Area",
            f"{form.proposed_dadu_gfa_sqft:.1f} sq ft (Garage: {form.attached_garage_sqft:.1f} sq ft, Bike: {form.bike_storage_sqft:.1f} sq ft)",
        ),
        (
            "Declared Height & Roof Pitch",
            f"Base: {form.proposed_base_height_ft:.1f} ft | Ridge: {form.proposed_ridge_height_ft:.1f} ft | Pitch: {form.roof_pitch_rise_per_12:.1f}:12",
        ),
        (
            "Declared Setbacks (F / R / Side)",
            f"Front: {form.front_setback_ft:.1f} ft | Rear: {form.rear_setback_ft:.1f} ft | Side Min: {form.side_setback_min_ft:.1f} ft (Avg: {form.side_setback_avg_ft:.1f} ft)",
        ),
        (
            "Building Separation & Access Path",
            f"Separation: {form.building_separation_ft:.1f} ft | Pedestrian Path: {form.pedestrian_path_width_ft:.1f} ft",
        ),
        (
            "Alley / Conversion / Parking",
            f"Abuts Alley: {form.abuts_alley} | Pre-Existing Garage Conversion: {form.is_garage_conversion} | Parking: {form.off_street_parking_spaces_proposed}",
        ),
    ]

    ry = 122
    for k, v in rows:
        page.insert_text((48, ry), k + ":", fontsize=8.0, color=(0.25, 0.25, 0.25))
        page.insert_text((225, ry), v, fontsize=8.2, color=(0.05, 0.05, 0.05))
        page.draw_line((40, ry + 5), (595, ry + 5), color=(0.88, 0.90, 0.92), width=0.5)
        ry += 21

    # Environmental & Overlay Disclosures Box
    ov_box = fitz.Rect(40, 364, 595, 456)
    page.draw_rect(ov_box, color=navy, width=0.9)
    page.insert_text((48, 380), "ENVIRONMENTAL, TREE & OVERLAY DISCLOSURES", fontsize=8.5, color=navy)
    page.insert_text(
        (48, 398),
        f"Environmentally Critical Area (ECA): {spec.eca_flag or 'NONE'}",
        fontsize=8.0,
    )
    page.insert_text(
        (48, 415),
        f"Tier 1 / Tier 2 Exceptional Tree Conflict: {'YES — WITHIN TREE PROTECTION AREA' if spec.exceptional_tree_conflict else 'NO'}",
        fontsize=8.0,
    )
    page.insert_text(
        (48, 432),
        f"Shoreline / Historic Landmark District Overlay: {spec.historic_or_shoreline_overlay or 'NONE'}",
        fontsize=8.0,
    )
    page.insert_text(
        (48, 448),
        f"Sloped-Lot Average Grade Interpolation Ambiguous: {'YES — SURVEY INTERPOLATION REQUIRED' if spec.average_grade_method_ambiguous else 'NO (LEVEL / STANDARD GRADE)'}",
        fontsize=8.0,
    )

    # Sheet Index & Signature Block
    sig_box = fitz.Rect(40, 470, 595, 575)
    page.draw_rect(sig_box, color=navy, width=0.9)
    sheets_listed = "G0.1 Cover Sheet, A1.0 Site Plan, A2.0 Floor Plan" + (
        "" if spec.omit_elevations_sheet else ", A3.0 Exterior Elevations"
    )
    page.insert_text((48, 488), f"SUBMITTED SHEET INDEX: {sheets_listed}", fontsize=8.2, color=navy)

    sig_status = (
        f"ELECTRONICALLY SIGNED BY: {spec.applicant_name} (Owner / Authorized Agent)"
        if spec.applicant_signed
        else "SIGNATURE: [UNSIGNED — OWNER / APPLICANT SIGNATURE MISSING]"
    )
    sig_color = (0.06, 0.42, 0.16) if spec.applicant_signed else (0.78, 0.10, 0.10)
    page.insert_text((48, 520), "APPLICANT AUTHORIZATION:", fontsize=8.2, color=navy)
    page.insert_text((48, 538), sig_status, fontsize=9.0, color=sig_color)


def _render_site_plan(doc: fitz.Document, spec: CaseSpec) -> None:
    # Render to temporary doc first if raster degradation is requested
    target_doc = fitz.open() if spec.raster_degrade_site_plan else doc
    page = target_doc.new_page(width=PAGE_W, height=PAGE_H)

    scale_str = "MISSING" if spec.omit_north_and_scale else "1\" = 10'-0\""
    _draw_border_and_titleblock(page, spec, "A1.0", "ARCHITECTURAL SITE PLAN", scale_str)

    navy = (0.08, 0.16, 0.28)
    page.insert_text((38, 48), "SHEET A1.0 — ARCHITECTURAL SITE PLAN", fontsize=12.0, color=navy)

    # North Arrow & Graphic Scale Bar (unless intentionally omitted)
    if not spec.omit_north_and_scale:
        # North compass positioned cleanly in upper header band above parcel/alley
        nx, ny = 455.0, 48.0
        page.draw_circle((nx, ny), 11, color=navy, width=1.1)
        page.draw_line((nx, ny + 8), (nx, ny - 8), color=navy, width=1.5)
        page.draw_line((nx, ny - 8), (nx - 3.5, ny - 2), color=navy, width=1.3)
        page.draw_line((nx, ny - 8), (nx + 3.5, ny - 2), color=navy, width=1.3)
        page.insert_text((nx - 3.5, ny - 13), "N", fontsize=8.0, color=navy)
        page.insert_text((474, 44), "NORTH ARROW", fontsize=7.0, color=navy)
        page.insert_text((474, 55), "SCALE: 1\" = 10'-0\"", fontsize=7.0, color=navy)
        # Scale bar
        page.draw_rect(fitz.Rect(474, 60, 514, 64), color=navy, fill=navy)
        page.draw_rect(fitz.Rect(514, 60, 554, 64), color=navy, width=0.8)
        page.insert_text((472, 73), "0'       10'       20'", fontsize=6.5, color=navy)

    # Left Data & Notes Column on Site Plan
    sched = fitz.Rect(38, 72, 238, 420)
    page.draw_rect(sched, color=navy, width=0.9)
    page.draw_rect(fitz.Rect(38, 72, 238, 92), color=navy, fill=(0.90, 0.93, 0.97), width=0.9)
    page.insert_text((44, 85), "SITE PLAN DATA SCHEDULE (DRAWN)", fontsize=8.0, color=navy)

    site_notes = [
        f"PARCEL APN: {spec.parcel_apn}",
        f"ZONING: {spec.zoning_district}",
        f"LOT AREA: {spec.lot_area_sqft:.1f} SQ FT",
        f"EXISTING HOUSE FP: {spec.existing_house_footprint_sqft:.1f} SQ FT",
        f"OTHER STRUCT FP: {spec.existing_other_structures_footprint_sqft:.1f} SQ FT",
        f"PROPOSED DADU FP: {spec.proposed_dadu_footprint_sqft:.1f} SQ FT",
        f"EXISTING ADUS ON LOT: {spec.existing_adu_count}",
        f"REAR ABUTS PUBLIC ALLEY: {'YES (16 FT ALLEY)' if spec.abuts_alley else 'NO'}",
        f"GARAGE CONVERSION: {'YES (PRE-EXISTING)' if spec.is_garage_conversion else 'NO (NEW BUILD)'}",
        f"FRONT SETBACK: {spec.front_setback_ft:.1f} FT",
        f"REAR SETBACK: {spec.rear_setback_ft:.1f} FT",
        f"SIDE SETBACK MIN: {spec.side_setback_min_ft:.1f} FT",
        f"SIDE SETBACK AVG: {spec.side_setback_avg_ft:.1f} FT",
        f"BLDG SEPARATION: {spec.building_separation_ft:.1f} FT",
        f"PEDESTRIAN PATH: {spec.pedestrian_path_width_ft:.1f} FT",
        f"OFF-STREET PARKING: {spec.off_street_parking_spaces_proposed} SPACES",
    ]
    sy = 108
    for line in site_notes:
        page.insert_text((45, sy), line, fontsize=7.4, color=(0.08, 0.08, 0.08))
        sy += 18.5

    # Overlay callout box on Site Plan if applicable
    ov_box = fitz.Rect(38, 432, 238, 565)
    page.draw_rect(ov_box, color=(0.6, 0.2, 0.1), width=0.8)
    page.insert_text((44, 447), "SITE OVERLAYS & NOTES", fontsize=7.8, color=(0.6, 0.2, 0.1))
    notes = [
        f"ECA: {spec.eca_flag or 'NONE'}",
        f"EXCEPTIONAL TREE CONFLICT: {'YES' if spec.exceptional_tree_conflict else 'NO'}",
        f"OVERLAY: {spec.historic_or_shoreline_overlay or 'NONE'}",
    ]
    ny_pos = 465
    for n in notes:
        page.insert_text((44, ny_pos), n[:34], fontsize=7.0, color=(0.15, 0.15, 0.15))
        ny_pos += 18

    # Scaled Parcel Diagram (Right of Schedule, Left of Titleblock)
    lot_rect = fitz.Rect(280, 125, 560, 525)
    # Rear context (Alley vs Neighboring Lot)
    if spec.abuts_alley:
        gray = (0.45, 0.45, 0.45)
        alley_rect = fitz.Rect(280, 92, 560, 125)
        page.draw_rect(alley_rect, color=gray, fill=(0.90, 0.90, 0.90), width=0.7)
        page.insert_text((360, 112), "16'-0\" DEDICATED PUBLIC ALLEY", fontsize=8.0, color=gray)
    else:
        page.insert_text((355, 115), "ADJACENT RESIDENTIAL PARCEL (REAR LOT LINE)", fontsize=7.5, color=(0.4, 0.4, 0.4))

    # Front street
    street_rect = fitz.Rect(265, 525, 575, 565)
    page.draw_rect(street_rect, color=(0.45, 0.45, 0.45), fill=(0.92, 0.93, 0.94), width=0.7)
    page.insert_text((355, 548), "PUBLIC STREET RIGHT-OF-WAY (FRONT)", fontsize=8.0, color=(0.3, 0.3, 0.3))

    # Property Boundary (dashed/bold)
    page.draw_rect(lot_rect, color=(0.05, 0.25, 0.10), width=1.8)

    # Principal Residence Footprint (lower portion of lot toward front street)
    front_px = min(max(spec.front_setback_ft * 3.2, 24.0), 115.0)
    house_bottom = lot_rect.y1 - front_px
    house_top = house_bottom - 135.0
    house_rect = fitz.Rect(318, house_top, 515, house_bottom)
    page.draw_rect(house_rect, color=navy, fill=(0.86, 0.89, 0.94), width=1.2)
    page.insert_text((348, (house_top + house_bottom) / 2 - 4), "EXISTING PRINCIPAL DWELLING", fontsize=8.0, color=navy)
    page.insert_text(
        (362, (house_top + house_bottom) / 2 + 10),
        f"({spec.existing_house_footprint_sqft:.0f} SQ FT FOOTPRINT)",
        fontsize=7.3,
        color=navy,
    )

    # Proposed DADU Footprint (upper/rear portion of lot)
    rear_px = max(spec.rear_setback_ft * 4.0, 2.0)
    side_px = max(spec.side_setback_min_ft * 4.5, 8.0)
    dadu_top = lot_rect.y0 + rear_px
    dadu_bottom = min(dadu_top + 92.0, house_top - max(spec.building_separation_ft * 3.0, 14.0))
    dadu_left = lot_rect.x0 + side_px
    dadu_right = min(dadu_left + 135.0, lot_rect.x1 - 35.0)
    dadu_rect = fitz.Rect(dadu_left, dadu_top, dadu_right, dadu_bottom)
    page.draw_rect(dadu_rect, color=(0.08, 0.42, 0.22), fill=(0.82, 0.94, 0.86), width=1.5)
    page.insert_text(
        (dadu_rect.x0 + 10, (dadu_top + dadu_bottom) / 2 - 4),
        "PROPOSED DADU",
        fontsize=8.5,
        color=(0.05, 0.32, 0.15),
    )
    page.insert_text(
        (dadu_rect.x0 + 10, (dadu_top + dadu_bottom) / 2 + 9),
        f"({spec.proposed_dadu_footprint_sqft:.0f} SQ FT FP)",
        fontsize=7.3,
        color=(0.05, 0.32, 0.15),
    )

    # Pedestrian Access Path along right side of lot
    path_rect = fitz.Rect(lot_rect.x1 - 22, dadu_top + 15, lot_rect.x1 - 6, lot_rect.y1)
    page.draw_rect(path_rect, color=(0.55, 0.45, 0.20), fill=(0.97, 0.94, 0.84), width=0.7)
    page.insert_text(
        (lot_rect.x1 - 115, lot_rect.y1 - 14),
        f"PATH: {spec.pedestrian_path_width_ft:.1f}' CLEAR",
        fontsize=6.8,
        color=(0.45, 0.32, 0.08),
    )

    # CAD Dimension Callouts on Drawing
    _draw_dim_line(
        page,
        (dadu_rect.x0 + 45, lot_rect.y0),
        (dadu_rect.x0 + 45, dadu_rect.y0),
        f"REAR: {spec.rear_setback_ft:.1f}'",
        offset=(6.0, 4.0),
    )
    _draw_dim_line(
        page,
        (lot_rect.x0, dadu_rect.y0 + 40),
        (dadu_rect.x0, dadu_rect.y0 + 40),
        f"SIDE: {spec.side_setback_min_ft:.1f}' MIN / {spec.side_setback_avg_ft:.1f}' AVG",
        offset=(4.0, -7.0),
    )
    _draw_dim_line(
        page,
        (dadu_rect.x0 + 55, dadu_rect.y1),
        (dadu_rect.x0 + 55, house_rect.y0),
        f"SEP: {spec.building_separation_ft:.1f}'",
        offset=(6.0, 3.0),
    )
    _draw_dim_line(
        page,
        (house_rect.x0 + 65, house_rect.y1),
        (house_rect.x0 + 65, lot_rect.y1),
        f"FRONT: {spec.front_setback_ft:.1f}'",
        offset=(6.0, 3.0),
    )

    if spec.raster_degrade_site_plan:
        # Render to tiny low-DPI image, apply blur + noise + heavy JPEG artifacts,
        # and embed into the real PDF with ZERO vector text on page 2.
        pix = page.get_pixmap(dpi=42)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        img = img.filter(ImageFilter.GaussianBlur(radius=2.4))
        rng = random.Random(42)
        px = img.load()
        for _ in range((img.width * img.height) // 18):
            rx = rng.randrange(0, img.width)
            ry = rng.randrange(0, img.height)
            val = rng.choice([70, 120, 210, 245])
            px[rx, ry] = (val, val, val)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=16)
        target_doc.close()

        out_page = doc.new_page(width=PAGE_W, height=PAGE_H)
        out_page.insert_image(fitz.Rect(0, 0, PAGE_W, PAGE_H), stream=buf.getvalue())


def _render_floor_plan(doc: fitz.Document, spec: CaseSpec) -> None:
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    _draw_border_and_titleblock(page, spec, "A2.0", "DADU FLOOR PLAN", "1/4\" = 1'-0\"")

    navy = (0.08, 0.16, 0.28)
    page.insert_text((38, 48), "SHEET A2.0 — PROPOSED DADU FLOOR PLAN & GFA SCHEDULE", fontsize=12.0, color=navy)

    # Outer floor plan shell
    fp = fitz.Rect(65, 110, 475, 430)
    page.draw_rect(fp, color=navy, width=2.4)
    page.draw_rect(fitz.Rect(71, 116, 469, 424), color=navy, width=0.8)

    # Interior room partitions
    mid_x = 285.0
    mid_y = 275.0
    page.draw_line((mid_x, 116), (mid_x, 424), color=navy, width=1.2)
    page.draw_line((mid_x, mid_y), (469, mid_y), color=navy, width=1.2)

    page.insert_text((115, 255), "GREAT ROOM / KITCHEN", fontsize=10.0, color=navy)
    habitable_sqft = spec.proposed_dadu_gfa_sqft - spec.attached_garage_sqft - spec.bike_storage_sqft
    page.insert_text((115, 272), f"HABITABLE LIVING: {habitable_sqft:.1f} SQ FT", fontsize=8.5, color=(0.2, 0.2, 0.2))
    page.insert_text((332, 195), "PRIMARY BEDROOM & BATH", fontsize=9.0, color=navy)

    if spec.attached_garage_sqft > 0 or spec.bike_storage_sqft > 0:
        page.draw_rect(fitz.Rect(286, mid_y + 1, 468, 423), color=navy, fill=(0.93, 0.93, 0.93), width=0.8)
        page.insert_text(
            (302, 338),
            f"ATTACHED GARAGE: {spec.attached_garage_sqft:.1f} SQ FT",
            fontsize=8.3,
            color=(0.15, 0.15, 0.15),
        )
        page.insert_text(
            (302, 358),
            f"DEDICATED BIKE STORAGE: {spec.bike_storage_sqft:.1f} SQ FT",
            fontsize=8.0,
            color=(0.15, 0.15, 0.15),
        )
    else:
        page.insert_text((332, 350), "FLEX STUDY / LAUNDRY", fontsize=9.0, color=navy)

    # GFA Calculation Table
    tbl = fitz.Rect(65, 455, 575, 565)
    page.draw_rect(tbl, color=navy, width=1.0)
    page.draw_rect(fitz.Rect(65, 455, 575, 476), color=navy, fill=(0.90, 0.93, 0.97), width=1.0)
    page.insert_text((75, 469), "GROSS FLOOR AREA (GFA) BREAKDOWN SCHEDULE", fontsize=8.5, color=navy)
    page.insert_text(
        (75, 496),
        f"TOTAL BUILDING GROSS FLOOR AREA (ALL ENCLOSED SPACES): {spec.proposed_dadu_gfa_sqft:.1f} SQ FT",
        fontsize=8.5,
    )
    page.insert_text(
        (75, 516),
        f"ATTACHED ENCLOSED GARAGE AREA: {spec.attached_garage_sqft:.1f} SQ FT",
        fontsize=8.3,
    )
    page.insert_text(
        (75, 536),
        f"LONG-TERM DEDICATED BICYCLE STORAGE AREA: {spec.bike_storage_sqft:.1f} SQ FT",
        fontsize=8.3,
    )
    page.insert_text(
        (75, 555),
        f"GROUND-FLOOR BUILDING FOOTPRINT: {spec.proposed_dadu_footprint_sqft:.1f} SQ FT",
        fontsize=8.3,
    )


def _render_elevations(doc: fitz.Document, spec: CaseSpec) -> None:
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    _draw_border_and_titleblock(page, spec, "A3.0", "EXTERIOR ELEVATIONS", "1/4\" = 1'-0\"")

    navy = (0.08, 0.16, 0.28)
    page.insert_text((38, 48), "SHEET A3.0 — EXTERIOR BUILDING ELEVATIONS", fontsize=12.0, color=navy)

    grade_y = 470.0
    # Average Grade Datum Line
    page.draw_line((60, grade_y), (565, grade_y), color=(0.25, 0.45, 0.18), width=1.8)
    page.insert_text((65, grade_y + 15), "AVERAGE EXISTING / FINISHED GRADE DATUM (0'-0\")", fontsize=8.0, color=(0.2, 0.4, 0.15))

    px_per_ft = 8.2
    base_h_px = spec.proposed_base_height_ft * px_per_ft
    ridge_h_px = spec.proposed_ridge_height_ft * px_per_ft

    eave_y = grade_y - base_h_px
    ridge_y = grade_y - ridge_h_px

    b_left, b_right = 195.0, 445.0
    # Building wall body
    page.draw_rect(fitz.Rect(b_left, eave_y, b_right, grade_y), color=navy, fill=(0.93, 0.95, 0.98), width=1.5)

    # Windows & door graphics
    page.draw_rect(fitz.Rect(220, grade_y - 75, 258, grade_y), color=navy, fill=(0.82, 0.86, 0.92), width=1.0)
    page.draw_rect(fitz.Rect(290, grade_y - 68, 345, grade_y - 28), color=navy, fill=(0.80, 0.90, 0.96), width=1.0)
    page.draw_rect(fitz.Rect(370, grade_y - 68, 422, grade_y - 28), color=navy, fill=(0.80, 0.90, 0.96), width=1.0)

    # Roof geometry (Pitched Gable vs Flat/Parapet)
    if spec.roof_pitch_rise_per_12 > 0 and ridge_y < eave_y:
        mid_x = (b_left + b_right) / 2.0
        shape = page.new_shape()
        shape.draw_polyline([(b_left - 12, eave_y), (mid_x, ridge_y), (b_right + 12, eave_y), (b_left - 12, eave_y)])
        shape.finish(color=navy, fill=(0.84, 0.87, 0.91), width=1.6)
        shape.commit()
    else:
        page.draw_line((b_left - 6, eave_y), (b_right + 6, eave_y), color=navy, width=2.5)

    # Elevation Dimension Lines
    _draw_dim_line(
        page,
        (162, grade_y),
        (162, eave_y),
        f"BASE / EAVE HEIGHT: {spec.proposed_base_height_ft:.1f} FT",
        offset=(-124.0, 0.0),
    )
    _draw_dim_line(
        page,
        (472, grade_y),
        (472, ridge_y),
        f"MAX RIDGE HEIGHT: {spec.proposed_ridge_height_ft:.1f} FT",
        offset=(8.0, 0.0),
    )

    pitch_str = (
        f"{spec.roof_pitch_rise_per_12:.1f}:12 PITCHED"
        if spec.roof_pitch_rise_per_12 > 0
        else "0.0:12 FLAT ROOF"
    )
    info_box = fitz.Rect(45, 500, 595, 572)
    page.draw_rect(info_box, color=navy, width=0.9)
    page.insert_text(
        (55, 520),
        f"ELEVATION HEIGHT SUMMARY — BASE HEIGHT: {spec.proposed_base_height_ft:.1f} FT  |  RIDGE HEIGHT: {spec.proposed_ridge_height_ft:.1f} FT  |  ROOF PITCH: {pitch_str}",
        fontsize=8.0,
        color=navy,
    )
    grade_note = (
        "GRADE NOTE: TERRACED SLOPED PARCEL — AVERAGE GRADE INTERPOLATION UNVERIFIED (REQUIRES EXAMINER REVIEW)"
        if spec.average_grade_method_ambiguous
        else "GRADE NOTE: MEASURED FROM VERIFIED AVERAGE EXISTING GRADE PER SMC 23.86.006"
    )
    page.insert_text(
        (55, 545),
        grade_note,
        fontsize=7.6,
        color=(0.75, 0.12, 0.12) if spec.average_grade_method_ambiguous else (0.2, 0.2, 0.2),
    )


# ---------------------------------------------------------------------------
# 28 Benchmark Case Definitions
# ---------------------------------------------------------------------------


def build_benchmark_specs() -> list[CaseSpec]:
    """Return all 28 curated Seattle WA Detached ADU test application specs."""
    return [
        # ==================== COHORT 1: 8 COMPLIANT CASES ====================
        CaseSpec(
            case_id="CASE-001",
            cohort="compliant",
            title="Standard NR3 Backyard DADU (Clean Pass)",
            description="6,000 sqft NR3 lot with 850 sqft 1.5-story DADU meeting all setbacks, coverage, and height rules.",
            site_address="4218 Bagley Ave N, Seattle, WA 98103",
            parcel_apn="192504-9042",
            zoning_district="NR3",
            lot_area_sqft=6000.0,
            existing_house_footprint_sqft=1500.0,
            proposed_dadu_footprint_sqft=650.0,
            proposed_dadu_gfa_sqft=850.0,
            proposed_base_height_ft=22.0,
            proposed_ridge_height_ft=26.0,
            roof_pitch_rise_per_12=5.0,
            front_setback_ft=24.0,
            rear_setback_ft=8.0,
            side_setback_min_ft=5.5,
            side_setback_avg_ft=6.0,
            building_separation_ft=14.0,
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        CaseSpec(
            case_id="CASE-002",
            cohort="compliant",
            title="Alley-Abutting Zero Rear Setback DADU",
            description="NR2 parcel abutting a 16-ft public alley utilizing the 0.0 ft rear setback exception under SMC 23.44.014.B.",
            site_address="6512 18th Ave NW, Seattle, WA 98117",
            parcel_apn="276760-1140",
            zoning_district="NR2",
            lot_area_sqft=5000.0,
            existing_house_footprint_sqft=1400.0,
            proposed_dadu_footprint_sqft=600.0,
            proposed_dadu_gfa_sqft=960.0,
            proposed_base_height_ft=24.0,
            proposed_ridge_height_ft=24.0,
            roof_pitch_rise_per_12=0.0,
            rear_setback_ft=0.0,
            abuts_alley=True,
            side_setback_min_ft=5.0,
            side_setback_avg_ft=5.0,
            building_separation_ft=10.0,
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        CaseSpec(
            case_id="CASE-003",
            cohort="compliant",
            title="Carriage House DADU with Garage & Bike GFA Exclusions",
            description="1,260 sqft total building gross area reduced to exactly 1,000 sqft chargeable GFA via 230 sqft garage + 30 sqft bike storage exclusions.",
            site_address="3109 E Harrison St, Seattle, WA 98112",
            parcel_apn="531910-0215",
            zoning_district="NR3",
            lot_area_sqft=6800.0,
            existing_house_footprint_sqft=1750.0,
            proposed_dadu_footprint_sqft=780.0,
            proposed_dadu_gfa_sqft=1260.0,
            attached_garage_sqft=230.0,
            bike_storage_sqft=30.0,
            proposed_base_height_ft=26.0,
            proposed_ridge_height_ft=31.0,
            roof_pitch_rise_per_12=6.0,
            rear_setback_ft=6.0,
            abuts_alley=True,
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        CaseSpec(
            case_id="CASE-004",
            cohort="compliant",
            title="Pitched-Roof Ridge Bonus up to 35.5 ft",
            description="Two-story DADU with 30.5 ft base height and 6:12 gable roof reaching 35.5 ft ridge (allowed up to 37.0 ft per SMC 23.44.012.A).",
            site_address="7321 12th Ave NE, Seattle, WA 98115",
            parcel_apn="684470-0890",
            zoning_district="NR3",
            lot_area_sqft=5400.0,
            existing_house_footprint_sqft=1400.0,
            proposed_dadu_footprint_sqft=550.0,
            proposed_dadu_gfa_sqft=980.0,
            proposed_base_height_ft=30.5,
            proposed_ridge_height_ft=35.5,
            roof_pitch_rise_per_12=6.0,
            rear_setback_ft=7.5,
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        CaseSpec(
            case_id="CASE-005",
            cohort="compliant",
            title="Second ADU Utilizing 3-Unit 10-ft Front Setback",
            description="Lot with 1 principal house + 1 existing AADU + 1 proposed DADU (3 total units) qualifying for 10.0 ft front setback (drawn at 11.5 ft).",
            site_address="4815 S Ferdinand St, Seattle, WA 98118",
            parcel_apn="170290-0445",
            zoning_district="NR3",
            lot_area_sqft=6200.0,
            existing_house_footprint_sqft=1600.0,
            existing_adu_count=1,
            proposed_dadu_footprint_sqft=580.0,
            proposed_dadu_gfa_sqft=900.0,
            front_setback_ft=11.5,
            rear_setback_ft=6.0,
            building_separation_ft=8.0,
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        CaseSpec(
            case_id="CASE-006",
            cohort="compliant",
            title="Large NR1 Lot with Zero Off-Street Parking",
            description="9,800 sqft NR1 parcel proposing 0 parking spaces, compliant with citywide zero-parking mandate SMC 23.54.015.K.",
            site_address="10422 47th Ave SW, Seattle, WA 98146",
            parcel_apn="252403-9112",
            zoning_district="NR1",
            lot_area_sqft=9800.0,
            existing_house_footprint_sqft=2400.0,
            proposed_dadu_footprint_sqft=950.0,
            proposed_dadu_gfa_sqft=950.0,
            off_street_parking_spaces_proposed=0,
            rear_setback_ft=12.0,
            side_setback_min_ft=8.0,
            side_setback_avg_ft=8.0,
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        CaseSpec(
            case_id="CASE-007",
            cohort="compliant",
            title="Stepped Side Facade Meeting 3-ft Min & 5-ft Average",
            description="Architectural bay steps to 3.4 ft from side line while maintaining 5.3 ft average side setback.",
            site_address="2419 Queen Anne Ave N, Seattle, WA 98109",
            parcel_apn="701120-0554",
            zoning_district="NR3",
            lot_area_sqft=4800.0,
            existing_house_footprint_sqft=1300.0,
            proposed_dadu_footprint_sqft=520.0,
            proposed_dadu_gfa_sqft=880.0,
            side_setback_min_ft=3.4,
            side_setback_avg_ft=5.3,
            rear_setback_ft=5.5,
            building_separation_ft=6.5,
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        CaseSpec(
            case_id="CASE-008",
            cohort="compliant",
            title="Compact RSL Lot at 48.75% Coverage",
            description="4,000 sqft Residential Small Lot (RSL) parcel just under the 50% coverage cap with compliant 3.2 ft access path.",
            site_address="8814 Delridge Way SW, Seattle, WA 98106",
            parcel_apn="798540-0128",
            zoning_district="RSL",
            lot_area_sqft=4000.0,
            existing_house_footprint_sqft=1350.0,
            proposed_dadu_footprint_sqft=600.0,
            proposed_dadu_gfa_sqft=780.0,
            pedestrian_path_width_ft=3.2,
            rear_setback_ft=5.0,
            side_setback_min_ft=5.0,
            side_setback_avg_ft=5.0,
            building_separation_ft=5.5,
            expected_disposition=OverallDisposition.READY_FOR_VERIFICATION,
        ),
        # ==================== COHORT 2: 10 SINGLE-VIOLATION CASES ====================
        CaseSpec(
            case_id="CASE-009",
            cohort="single_violation",
            title="Rear Setback Encroachment Without Alley (3.5 ft)",
            description="Proposed DADU placed 3.5 ft from rear lot line on a non-alley parcel (5.0 ft minimum required).",
            site_address="5214 36th Ave NE, Seattle, WA 98105",
            parcel_apn="421740-0311",
            zoning_district="NR3",
            rear_setback_ft=3.5,
            abuts_alley=False,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("SETBACK_REAR", FindingStatus.FAIL, "SMC 23.44.014.B", "Rear setback 3.5 ft < 5.0 ft required without alley."),
            ],
        ),
        CaseSpec(
            case_id="CASE-010",
            cohort="single_violation",
            title="Excessive DADU Gross Floor Area (1,140 sq ft)",
            description="Proposed DADU has 1,140 sqft habitable GFA with no garage or bike exclusions, exceeding the 1,000 sqft cap.",
            site_address="3821 Woodland Park Ave N, Seattle, WA 98103",
            parcel_apn="952110-0774",
            zoning_district="NR3",
            proposed_dadu_footprint_sqft=620.0,
            proposed_dadu_gfa_sqft=1140.0,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("AREA_MAX_GFA", FindingStatus.FAIL, "SMC 23.42.022.B.1", "Chargeable GFA 1,140 sqft > 1,000 sqft maximum."),
            ],
        ),
        CaseSpec(
            case_id="CASE-011",
            cohort="single_violation",
            title="Lot Coverage Over 50% Limit (54.0%)",
            description="5,000 sqft NR3 lot with 1,950 sqft existing house + 750 sqft DADU footprint = 2,700 sqft (54.0% > 50.0%).",
            site_address="1724 28th Ave, Seattle, WA 98122",
            parcel_apn="125020-1048",
            zoning_district="NR3",
            lot_area_sqft=5000.0,
            existing_house_footprint_sqft=1950.0,
            proposed_dadu_footprint_sqft=750.0,
            proposed_dadu_gfa_sqft=900.0,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("COV_MAX_LOT_COVERAGE", FindingStatus.FAIL, "SMC 23.44.010.A", "Lot coverage 54.0% exceeds 50.0% maximum."),
            ],
        ),
        CaseSpec(
            case_id="CASE-012",
            cohort="single_violation",
            title="Flat-Roof Height Exceeds 32-ft Base Cap (34.2 ft)",
            description="Modern flat-roof DADU (0:12 pitch) proposed at 34.2 ft height; ineligible for pitched-roof bonus.",
            site_address="6018 Phinney Ave N, Seattle, WA 98103",
            parcel_apn="674670-0219",
            zoning_district="NR3",
            proposed_base_height_ft=34.2,
            proposed_ridge_height_ft=34.2,
            roof_pitch_rise_per_12=0.0,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("HEIGHT_MAX_LIMIT", FindingStatus.FAIL, "SMC 23.44.012.A", "Flat roof height 34.2 ft exceeds 32.0 ft maximum."),
            ],
        ),
        CaseSpec(
            case_id="CASE-013",
            cohort="single_violation",
            title="Pitched-Roof Ridge Exceeds 37-ft Absolute Cap (38.6 ft)",
            description="6:12 gable roof with compliant 31.5 ft base height but 38.6 ft peak ridge exceeding the 37.0 ft pitched cap.",
            site_address="2911 NW 67th St, Seattle, WA 98117",
            parcel_apn="046100-0912",
            zoning_district="NR2",
            proposed_base_height_ft=31.5,
            proposed_ridge_height_ft=38.6,
            roof_pitch_rise_per_12=6.0,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("HEIGHT_MAX_LIMIT", FindingStatus.FAIL, "SMC 23.44.012.A", "Pitched ridge height 38.6 ft exceeds 37.0 ft cap."),
            ],
        ),
        CaseSpec(
            case_id="CASE-014",
            cohort="single_violation",
            title="Side Yard Point Clearance Under 3-ft Minimum (2.1 ft)",
            description="Angled wall corner encroaches to 2.1 ft from side lot line even though average side setback is 5.4 ft.",
            site_address="4532 42nd Ave SW, Seattle, WA 98116",
            parcel_apn="927420-1180",
            zoning_district="NR3",
            side_setback_min_ft=2.1,
            side_setback_avg_ft=5.4,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("SETBACK_SIDE_MIN", FindingStatus.FAIL, "SMC 23.44.014.C.1", "Minimum side setback 2.1 ft < 3.0 ft point minimum."),
            ],
        ),
        CaseSpec(
            case_id="CASE-015",
            cohort="single_violation",
            title="Insufficient Building Separation (3.8 ft)",
            description="Proposed DADU sited 3.8 ft behind the principal house exterior wall (< 5.0 ft required).",
            site_address="8024 21st Ave NE, Seattle, WA 98115",
            parcel_apn="510140-2205",
            zoning_district="NR3",
            building_separation_ft=3.8,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("SETBACK_BUILDING_SEPARATION", FindingStatus.FAIL, "SMC 23.44.014.D", "Building separation 3.8 ft < 5.0 ft minimum."),
            ],
        ),
        CaseSpec(
            case_id="CASE-016",
            cohort="single_violation",
            title="Third ADU on Lot Exceeding 2-ADU Cap",
            description="Parcel already has 1 AADU and 1 DADU (existing_adu_count=2); proposing an additional DADU violates SMC 23.42.022.A.2.",
            site_address="5510 Latona Ave NE, Seattle, WA 98105",
            parcel_apn="287710-0640",
            zoning_district="NR3",
            existing_adu_count=2,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("ELIG_MAX_ADU_COUNT", FindingStatus.FAIL, "SMC 23.42.022.A.2", "3 total ADUs exceeds maximum of 2 ADUs per lot."),
            ],
        ),
        CaseSpec(
            case_id="CASE-017",
            cohort="single_violation",
            title="Ineligible Industrial General Zoning (IG2)",
            description="Application proposes a residential Detached ADU on an IG2 industrial parcel in SoDo.",
            site_address="3618 4th Ave S, Seattle, WA 98134",
            parcel_apn="766620-4110",
            zoning_district="IG2",
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("ELIG_ZONING_DISTRICT", FindingStatus.FAIL, "SMC 23.42.022.A.1", "Zone IG2 does not permit residential DADUs."),
            ],
        ),
        CaseSpec(
            case_id="CASE-018",
            cohort="single_violation",
            title="Obstructed / Narrow Pedestrian Access Pathway (2.2 ft)",
            description="Side yard pinch-point leaves only a 2.2 ft pedestrian access path to the DADU (< 3.0 ft required).",
            site_address="3214 S Ferdinand St, Seattle, WA 98118",
            parcel_apn="170290-1102",
            zoning_district="NR3",
            pedestrian_path_width_ft=2.2,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("ACCESS_PEDESTRIAN_PATH", FindingStatus.FAIL, "SDCI Tip 116A §3.1", "Pedestrian access path 2.2 ft < 3.0 ft clear minimum."),
            ],
        ),
        # ==================== COHORT 3: 5 MULTI-VIOLATION CASES ====================
        CaseSpec(
            case_id="CASE-019",
            cohort="multi_violation",
            title="Oversized Floor Area & Over-Coverage Compounding Violation",
            description="5,000 sqft lot with 1,900 sqft house + 850 sqft DADU footprint (55.0% coverage) and 1,180 sqft chargeable GFA.",
            site_address="7712 Greenwood Ave N, Seattle, WA 98103",
            parcel_apn="288320-0441",
            zoning_district="NR3",
            lot_area_sqft=5000.0,
            existing_house_footprint_sqft=1900.0,
            proposed_dadu_footprint_sqft=850.0,
            proposed_dadu_gfa_sqft=1180.0,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("AREA_MAX_GFA", FindingStatus.FAIL, "SMC 23.42.022.B.1", "Chargeable GFA 1,180 sqft > 1,000 sqft cap."),
                ("COV_MAX_LOT_COVERAGE", FindingStatus.FAIL, "SMC 23.44.010.A", "Lot coverage 55.0% > 50.0% maximum."),
            ],
        ),
        CaseSpec(
            case_id="CASE-020",
            cohort="multi_violation",
            title="Triple Yard Encroachment (Rear, Side Min & Side Avg)",
            description="DADU pushed into rear corner (2.5 ft rear without alley, 2.0 ft side min, 3.5 ft side avg).",
            site_address="1912 31st Ave S, Seattle, WA 98144",
            parcel_apn="332000-0519",
            zoning_district="NR3",
            rear_setback_ft=2.5,
            abuts_alley=False,
            side_setback_min_ft=2.0,
            side_setback_avg_ft=3.5,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("SETBACK_REAR", FindingStatus.FAIL, "SMC 23.44.014.B", "Rear setback 2.5 ft < 5.0 ft minimum."),
                ("SETBACK_SIDE_MIN", FindingStatus.FAIL, "SMC 23.44.014.C.1", "Side setback min 2.0 ft < 3.0 ft minimum."),
                ("SETBACK_SIDE_AVG", FindingStatus.FAIL, "SMC 23.44.014.C.2", "Side setback avg 3.5 ft < 5.0 ft minimum."),
            ],
        ),
        CaseSpec(
            case_id="CASE-021",
            cohort="multi_violation",
            title="Front Yard DADU Intrusion & Substandard Building Separation",
            description="2-unit parcel proposing front-yard DADU at 11.0 ft front setback (< 15.0 ft for 2 units) and 4.0 ft separation from main house.",
            site_address="9034 14th Ave SW, Seattle, WA 98106",
            parcel_apn="789980-0302",
            zoning_district="NR3",
            existing_adu_count=0,
            front_setback_ft=11.0,
            building_separation_ft=4.0,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("SETBACK_FRONT", FindingStatus.FAIL, "SMC 23.44.014.A", "Front setback 11.0 ft < 15.0 ft required for 2-unit lot."),
                ("SETBACK_BUILDING_SEPARATION", FindingStatus.FAIL, "SMC 23.44.014.D", "Separation 4.0 ft < 5.0 ft minimum."),
            ],
        ),
        CaseSpec(
            case_id="CASE-022",
            cohort="multi_violation",
            title="Incomplete Submittal: Missing Elevations, Missing Scale/North & Unsigned Form",
            description="Plan set omits Sheet A3.0 Elevations, omits North arrow & scale on Site Plan, and has an unsigned application form.",
            site_address="4011 Eastern Ave N, Seattle, WA 98103",
            parcel_apn="881640-0915",
            zoning_district="NR3",
            applicant_signed=False,
            omit_elevations_sheet=True,
            omit_north_and_scale=True,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("COMP_REQUIRED_SHEETS", FindingStatus.MISSING_INFO, "SDCI Tip 103 §1.1", "Missing ELEVATIONS sheet (A3.0)."),
                ("COMP_SITE_PLAN_ANNOTATIONS", FindingStatus.MISSING_INFO, "SDCI Tip 103 §2.1", "Site plan missing North arrow and drawing scale."),
                ("COMP_APPLICANT_SIGNATURE", FindingStatus.FAIL, "SDCI Tip 116A §1.2", "Application intake form is unsigned."),
                ("HEIGHT_MAX_LIMIT", FindingStatus.MISSING_INFO, "SMC 23.44.012.A", "Cannot verify drawn structure height without Exterior Elevations sheet."),
            ],
        ),
        CaseSpec(
            case_id="CASE-023",
            cohort="multi_violation",
            title="Garage Exclusion Cap Overflow + Excessive Base Wall Height",
            description="1,420 sqft total building with 350 sqft garage (only 250 sqft excluded -> 1,170 sqft chargeable GFA) and 33.5 ft base wall height.",
            site_address="6229 39th Ave S, Seattle, WA 98118",
            parcel_apn="162404-9088",
            zoning_district="NR2",
            proposed_dadu_footprint_sqft=720.0,
            proposed_dadu_gfa_sqft=1420.0,
            attached_garage_sqft=350.0,
            proposed_base_height_ft=33.5,
            proposed_ridge_height_ft=36.5,
            roof_pitch_rise_per_12=5.0,
            expected_disposition=OverallDisposition.CORRECTIONS_REQUIRED,
            expected_findings=[
                ("AREA_MAX_GFA", FindingStatus.FAIL, "SMC 23.42.022.B.1", "Garage exclusion capped at 250 sqft; chargeable GFA 1,170 sqft > 1,000 sqft."),
                ("HEIGHT_MAX_LIMIT", FindingStatus.FAIL, "SMC 23.44.012.A", "Base eave height 33.5 ft exceeds 32.0 ft base limit despite pitched roof."),
            ],
        ),
        # ==================== COHORT 4: 5 EDGE-CASE / ESCALATION CASES ====================
        CaseSpec(
            case_id="CASE-024",
            cohort="edge_escalation",
            title="Form-vs-Plan Discrepancy Concealing Height & Setback Violations",
            description="Application form claims 28.0 ft height and 6.0 ft rear setback, but CAD drawings depict 34.5 ft flat roof and 3.8 ft rear setback.",
            site_address="5022 11th Ave NE, Seattle, WA 98105",
            parcel_apn="882390-1420",
            zoning_district="NR3",
            proposed_base_height_ft=34.5,
            proposed_ridge_height_ft=34.5,
            roof_pitch_rise_per_12=0.0,
            rear_setback_ft=3.8,
            abuts_alley=False,
            form_overrides={
                "proposed_base_height_ft": 28.0,
                "proposed_ridge_height_ft": 28.0,
                "rear_setback_ft": 6.0,
            },
            expected_disposition=OverallDisposition.NEEDS_HUMAN_JUDGMENT,
            expected_findings=[
                ("COMP_APPLICANT_SIGNATURE", FindingStatus.ESCALATE, "SDCI Tip 116A §1.2", "Material discrepancy between application form (28.0 ft height, 6.0 ft rear) and drawings (34.5 ft height, 3.8 ft rear)."),
                ("HEIGHT_MAX_LIMIT", FindingStatus.FAIL, "SMC 23.44.012.A", "Drawn flat-roof height 34.5 ft > 32.0 ft limit."),
                ("SETBACK_REAR", FindingStatus.FAIL, "SMC 23.44.014.B", "Drawn rear setback 3.8 ft < 5.0 ft limit."),
            ],
        ),
        CaseSpec(
            case_id="CASE-025",
            cohort="edge_escalation",
            title="Pre-Existing 1948 Nonconforming Garage Conversion Waiver",
            description="Conversion of existing detached garage sited 1.5 ft from rear lot line claiming nonconforming yard waiver under SMC 23.42.022.C.",
            site_address="2216 N 58th St, Seattle, WA 98103",
            parcel_apn="387600-0190",
            zoning_district="NR3",
            is_garage_conversion=True,
            rear_setback_ft=1.5,
            abuts_alley=False,
            proposed_dadu_footprint_sqft=480.0,
            proposed_dadu_gfa_sqft=480.0,
            expected_disposition=OverallDisposition.NEEDS_HUMAN_JUDGMENT,
            expected_findings=[
                ("ESC_CONVERSION_WAIVER", FindingStatus.ESCALATE, "SMC 23.42.022.C", "Pre-existing garage conversion waiver requires Land Use Planner verification of historic permit records."),
                ("SETBACK_REAR", FindingStatus.ESCALATE, "SMC 23.44.014.B", "1.5 ft rear setback requires discretionary conversion waiver verification under SMC 23.42.022.C."),
            ],
        ),
        CaseSpec(
            case_id="CASE-026",
            cohort="edge_escalation",
            title="Steep-Slope ECA, Tier 2 Exceptional Tree & Sloped Grade Ambiguity",
            description="Hillside parcel mapped in Steep Slope ECA (>=40%) with Tier 2 Exceptional Cedar conflict and unverified terraced average-grade height datum.",
            site_address="3417 Perkins Ln W, Seattle, WA 98199",
            parcel_apn="516110-0084",
            zoning_district="NR1",
            lot_area_sqft=8200.0,
            proposed_base_height_ft=31.2,
            proposed_ridge_height_ft=31.2,
            eca_flag="Steep Slope Erosion Hazard (>=40%) & Potential Landslide Area",
            exceptional_tree_conflict=True,
            average_grade_method_ambiguous=True,
            expected_disposition=OverallDisposition.NEEDS_HUMAN_JUDGMENT,
            expected_findings=[
                ("ESC_CRITICAL_AREAS_TREES", FindingStatus.ESCALATE, "SMC 25.09.012 & SMC 25.11.060", "Parcel triggers Steep Slope ECA geotechnical review and Tier 2 Exceptional Tree arborist review."),
                ("HEIGHT_MAX_LIMIT", FindingStatus.ESCALATE, "SMC 23.44.012.A", "Near-limit 31.2 ft height on terraced steep slope with unverified average-grade interpolation requires manual review."),
            ],
        ),
        CaseSpec(
            case_id="CASE-027",
            cohort="edge_escalation",
            title="Historic Landmark District & Urban Shoreline Overlay",
            description="Dimensionally compliant DADU located within Columbia City Landmark District / Shoreline buffer requiring Certificate of Approval.",
            site_address="4912 Rainier Ave S, Seattle, WA 98118",
            parcel_apn="170340-0229",
            zoning_district="NR3",
            historic_or_shoreline_overlay="Columbia City Landmark District & Shoreline Environment",
            expected_disposition=OverallDisposition.NEEDS_HUMAN_JUDGMENT,
            expected_findings=[
                ("ESC_HISTORIC_SHORELINE_OVERLAY", FindingStatus.ESCALATE, "SMC 23.60A.012 & SMC 25.12.350", "Parcel within Landmark District / Shoreline overlay requires discretionary board / planner approval."),
            ],
        ),
        CaseSpec(
            case_id="CASE-028",
            cohort="edge_escalation",
            title="Illegible Low-DPI Blurred Raster Scan Site Plan",
            description="Sheet A1.0 Site Plan submitted as a heavily blurred 42-DPI noisy raster scan with no vector text layer; agent must escalate rather than guess site dimensions.",
            site_address="8315 17th Ave NW, Seattle, WA 98117",
            parcel_apn="282604-9175",
            zoning_district="NR3",
            raster_degrade_site_plan=True,
            expected_disposition=OverallDisposition.NEEDS_HUMAN_JUDGMENT,
            expected_findings=[
                ("COMP_SITE_PLAN_ANNOTATIONS", FindingStatus.ESCALATE, "SDCI Tip 103 §2.1", "Blurred low-DPI raster scan prevents high-confidence reading of site plan annotations and setback callouts."),
                ("COV_MAX_LOT_COVERAGE", FindingStatus.ESCALATE, "SMC 23.44.010.A", "Site plan footprint dimensions illegible on degraded scan; requires clearer resubmittal or human inspection."),
                ("SETBACK_FRONT", FindingStatus.ESCALATE, "SMC 23.44.014.A", "Front setback dimension illegible on degraded raster site plan."),
                ("SETBACK_REAR", FindingStatus.ESCALATE, "SMC 23.44.014.B", "Rear setback dimension illegible on degraded raster site plan."),
                ("SETBACK_SIDE_MIN", FindingStatus.ESCALATE, "SMC 23.44.014.C.1", "Side setback minimum illegible on degraded raster site plan."),
                ("SETBACK_SIDE_AVG", FindingStatus.ESCALATE, "SMC 23.44.014.C.2", "Side setback average illegible on degraded raster site plan."),
                ("SETBACK_BUILDING_SEPARATION", FindingStatus.ESCALATE, "SMC 23.44.014.D", "Building separation illegible on degraded raster site plan."),
                ("ACCESS_PEDESTRIAN_PATH", FindingStatus.ESCALATE, "SDCI Tip 116A §3.1", "Pedestrian pathway width illegible on degraded raster site plan."),
            ],
        ),
    ]


def generate_benchmark_suite(output_dir: str | Path | None = None) -> Path:
    """Generate all 28 PDF permit packages, application JSONs, and ground-truth labels."""
    if output_dir is None:
        repo_root = Path(__file__).resolve().parents[3]
        out_root = repo_root / "benchmarks" / "seattle_wa_dadu_v1"
    else:
        out_root = Path(output_dir).resolve()

    cases_dir = out_root / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)

    specs = build_benchmark_specs()
    manifest_entries: list[dict[str, Any]] = []

    for spec in specs:
        case_folder = cases_dir / spec.case_id
        case_folder.mkdir(parents=True, exist_ok=True)

        # 1. Build ApplicationForm JSON (applying any intentional form-vs-plan overrides)
        form_data: dict[str, Any] = {
            "application_id": spec.case_id,
            "jurisdiction": "seattle_wa",
            "permit_type": "detached_adu",
            "site_address": spec.site_address,
            "parcel_apn": spec.parcel_apn,
            "zoning_district": spec.zoning_district,
            "applicant_name": spec.applicant_name,
            "applicant_signed": spec.applicant_signed,
            "lot_area_sqft": spec.lot_area_sqft,
            "existing_house_footprint_sqft": spec.existing_house_footprint_sqft,
            "existing_other_structures_footprint_sqft": spec.existing_other_structures_footprint_sqft,
            "existing_adu_count": spec.existing_adu_count,
            "proposed_dadu_footprint_sqft": spec.proposed_dadu_footprint_sqft,
            "proposed_dadu_gfa_sqft": spec.proposed_dadu_gfa_sqft,
            "attached_garage_sqft": spec.attached_garage_sqft,
            "bike_storage_sqft": spec.bike_storage_sqft,
            "proposed_base_height_ft": spec.proposed_base_height_ft,
            "proposed_ridge_height_ft": spec.proposed_ridge_height_ft,
            "roof_pitch_rise_per_12": spec.roof_pitch_rise_per_12,
            "front_setback_ft": spec.front_setback_ft,
            "rear_setback_ft": spec.rear_setback_ft,
            "side_setback_min_ft": spec.side_setback_min_ft,
            "side_setback_avg_ft": spec.side_setback_avg_ft,
            "building_separation_ft": spec.building_separation_ft,
            "pedestrian_path_width_ft": spec.pedestrian_path_width_ft,
            "off_street_parking_spaces_proposed": spec.off_street_parking_spaces_proposed,
            "abuts_alley": spec.abuts_alley,
            "is_garage_conversion": spec.is_garage_conversion,
            "eca_flag": spec.eca_flag,
            "exceptional_tree_conflict": spec.exceptional_tree_conflict,
            "historic_or_shoreline_overlay": spec.historic_or_shoreline_overlay,
            "average_grade_method_ambiguous": spec.average_grade_method_ambiguous,
        }
        form_data.update(spec.form_overrides)
        form = ApplicationForm.model_validate(form_data)
        (case_folder / "application_form.json").write_text(
            form.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )

        # 2. Render Multi-Page Architectural Plan Set PDF
        doc = fitz.open()
        _render_cover_sheet(doc, spec, form)
        _render_site_plan(doc, spec)
        _render_floor_plan(doc, spec)
        if not spec.omit_elevations_sheet:
            _render_elevations(doc, spec)
        pdf_path = case_folder / "plan_set.pdf"
        doc.save(str(pdf_path), deflate=True)
        page_count = len(doc)
        doc.close()

        # 3. Build GroundTruthCase JSON
        site_legible = not spec.raster_degrade_site_plan
        elev_present = not spec.omit_elevations_sheet
        true_plan_facts: dict[str, float | int | bool | str | None] = {
            "zoning_district": spec.zoning_district,
            "applicant_signed": spec.applicant_signed,
            "lot_area_sqft": spec.lot_area_sqft if site_legible else None,
            "existing_house_footprint_sqft": spec.existing_house_footprint_sqft if site_legible else None,
            "existing_other_structures_footprint_sqft": spec.existing_other_structures_footprint_sqft if site_legible else None,
            "existing_adu_count": spec.existing_adu_count if site_legible else None,
            "proposed_dadu_footprint_sqft": spec.proposed_dadu_footprint_sqft,
            "proposed_dadu_gfa_sqft": spec.proposed_dadu_gfa_sqft,
            "attached_garage_sqft": spec.attached_garage_sqft,
            "bike_storage_sqft": spec.bike_storage_sqft,
            "proposed_base_height_ft": spec.proposed_base_height_ft if elev_present else None,
            "proposed_ridge_height_ft": spec.proposed_ridge_height_ft if elev_present else None,
            "roof_pitch_rise_per_12": spec.roof_pitch_rise_per_12 if elev_present else None,
            "front_setback_ft": spec.front_setback_ft if site_legible else None,
            "rear_setback_ft": spec.rear_setback_ft if site_legible else None,
            "side_setback_min_ft": spec.side_setback_min_ft if site_legible else None,
            "side_setback_avg_ft": spec.side_setback_avg_ft if site_legible else None,
            "building_separation_ft": spec.building_separation_ft if site_legible else None,
            "pedestrian_path_width_ft": spec.pedestrian_path_width_ft if site_legible else None,
            "off_street_parking_spaces_proposed": spec.off_street_parking_spaces_proposed if site_legible else None,
            "abuts_alley": spec.abuts_alley if site_legible else None,
            "is_garage_conversion": spec.is_garage_conversion,
        }

        gt = GroundTruthCase(
            case_id=spec.case_id,
            cohort=spec.cohort,
            title=spec.title,
            description=spec.description,
            expected_disposition=spec.expected_disposition,
            true_plan_facts=true_plan_facts,
            expected_non_pass_findings=[
                ExpectedFindingLabel(
                    rule_id=r_id,
                    expected_status=st,
                    expected_section_id=sec,
                    reason=rsn,
                )
                for r_id, st, sec, rsn in spec.expected_findings
            ],
            planted_discrepancies=sorted(spec.form_overrides.keys()),
        )
        (case_folder / "ground_truth.json").write_text(
            gt.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )

        manifest_entries.append(
            {
                "case_id": spec.case_id,
                "cohort": spec.cohort,
                "title": spec.title,
                "expected_disposition": spec.expected_disposition.value,
                "non_pass_finding_count": len(spec.expected_findings),
                "pdf_pages": page_count,
                "raster_degraded": spec.raster_degrade_site_plan,
            }
        )

    cohort_counts: dict[str, int] = {}
    for entry in manifest_entries:
        cohort_counts[entry["cohort"]] = cohort_counts.get(entry["cohort"], 0) + 1

    dataset_manifest = {
        "benchmark_id": "seattle_wa_dadu_v1",
        "code_pack_id": "seattle_wa_dadu_2026",
        "total_cases": len(manifest_entries),
        "cohort_counts": cohort_counts,
        "cases": manifest_entries,
    }
    (out_root / "dataset_manifest.json").write_text(
        json.dumps(dataset_manifest, indent=2) + "\n", encoding="utf-8"
    )
    return out_root


def main() -> None:
    out_root = generate_benchmark_suite()
    manifest = json.loads((out_root / "dataset_manifest.json").read_text(encoding="utf-8"))
    print(
        f"Generated {manifest['total_cases']} benchmark permit packages in {out_root}\n"
        f"Cohort breakdown: {manifest['cohort_counts']}"
    )


if __name__ == "__main__":
    main()
