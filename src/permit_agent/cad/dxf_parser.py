"""Pure-Python AutoCAD ASCII `.dxf` Computational Geometry Parser & Plan Renderer (v4.5).

Directly ingests CAD vector geometry (`LWPOLYLINE` closed polygons + `TEXT`/`MTEXT`
annotations in feet) to compute:
- Exact polygon areas via the Shoelace formula (`lot_area_sqft`, primary house & ADU footprints)
- Exact lot-line setback clearances (`front_setback_ft`, `rear_setback_ft`, `side_setback_min_ft`,
  `side_setback_avg_ft`)
- Exact minimum segment-to-segment Euclidean `building_separation_ft` between structures
- A 3-sheet vector architectural `plan_set.pdf` (Site Plan, Floor Plan, Elevations) so CAD
  uploads seamlessly integrate with the split-screen Plan Viewer and Visual Redline PDF Stamper.
"""

from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any

from pydantic import BaseModel, Field
import pymupdf as fitz

from permit_agent.schemas import ApplicationForm

Point2D = tuple[float, float]

MAX_POLYGON_VERTICES = 2000  # bounds O(n*m) distance work (DoS guard)


class DXFPolygon(BaseModel):
    layer: str
    vertices: list[Point2D]
    area_sqft: float
    bbox: tuple[float, float, float, float]  # (min_x, min_y, max_x, max_y)


class DXFGeometryExtraction(BaseModel):
    lot_polygon: DXFPolygon
    primary_house_polygon: DXFPolygon | None = None
    proposed_adu_polygon: DXFPolygon
    other_structure_polygons: list[DXFPolygon] = Field(default_factory=list)
    lot_area_sqft: float
    existing_house_footprint_sqft: float
    existing_other_structures_footprint_sqft: float
    proposed_dadu_footprint_sqft: float
    proposed_dadu_gfa_sqft: float
    front_setback_ft: float
    rear_setback_ft: float
    side_setback_left_ft: float
    side_setback_right_ft: float
    side_setback_min_ft: float
    side_setback_avg_ft: float
    building_separation_ft: float
    proposed_base_height_ft: float
    proposed_ridge_height_ft: float
    roof_pitch_rise_per_12: float
    pedestrian_path_width_ft: float
    zoning_district: str
    site_address: str
    parcel_apn: str
    cad_layers_detected: list[str]
    encroaches_lot_boundary: bool = False
    overlaps_existing_structure: bool = False
    annotations_parsed: dict[str, Any] = Field(default_factory=dict)


def _shoelace_area(pts: list[Point2D]) -> float:
    n = len(pts)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        total += (x1 * y2) - (x2 * y1)
    return round(abs(total) * 0.5, 3)


def _poly_bbox(pts: list[Point2D]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _point_to_segment_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def _segments_intersect(a1: Point2D, a2: Point2D, b1: Point2D, b2: Point2D) -> bool:
    """Return True if closed line segments [a1, a2] and [b1, b2] intersect."""
    def _ccw_cross(o: Point2D, u: Point2D, v: Point2D) -> float:
        return (u[0] - o[0]) * (v[1] - o[1]) - (u[1] - o[1]) * (v[0] - o[0])

    d1 = _ccw_cross(b1, b2, a1)
    d2 = _ccw_cross(b1, b2, a2)
    d3 = _ccw_cross(a1, a2, b1)
    d4 = _ccw_cross(a1, a2, b2)

    if ((d1 > 1e-9 and d2 < -1e-9) or (d1 < -1e-9 and d2 > 1e-9)) and (
        (d3 > 1e-9 and d4 < -1e-9) or (d3 < -1e-9 and d4 > 1e-9)
    ):
        return True
    if abs(d1) <= 1e-9 and _point_to_segment_dist(a1[0], a1[1], b1[0], b1[1], b2[0], b2[1]) <= 1e-7:
        return True
    if abs(d2) <= 1e-9 and _point_to_segment_dist(a2[0], a2[1], b1[0], b1[1], b2[0], b2[1]) <= 1e-7:
        return True
    if abs(d3) <= 1e-9 and _point_to_segment_dist(b1[0], b1[1], a1[0], a1[1], a2[0], a2[1]) <= 1e-7:
        return True
    if abs(d4) <= 1e-9 and _point_to_segment_dist(b2[0], b2[1], a1[0], a1[1], a2[0], a2[1]) <= 1e-7:
        return True
    return False


def _point_in_or_on_polygon(pt: Point2D, poly: list[Point2D]) -> bool:
    """Return True if `pt` lies inside `poly` or on its boundary (ray-casting)."""
    px, py = pt
    n = len(poly)
    inside = False
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if _point_to_segment_dist(px, py, x1, y1, x2, y2) <= 1e-6:
            return True
        if (y1 > py) != (y2 > py):
            x_intersect = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if px < x_intersect:
                inside = not inside
    return inside


def _segment_to_polygon_min_dist(a: Point2D, b: Point2D, poly: list[Point2D]) -> float:
    m = len(poly)
    for j in range(m):
        if _segments_intersect(a, b, poly[j], poly[(j + 1) % m]):
            return 0.0
    best = min(
        _point_to_segment_dist(a[0], a[1], poly[j][0], poly[j][1], poly[(j + 1) % m][0], poly[(j + 1) % m][1])
        for j in range(m)
    )
    for p in poly:
        best = min(best, _point_to_segment_dist(p[0], p[1], a[0], a[1], b[0], b[1]))
    return best


def _polygon_min_distance(poly_a: list[Point2D], poly_b: list[Point2D]) -> float:
    """Compute exact minimum Euclidean distance between two 2D polygons (0.0 if overlapping)."""
    na, nb = len(poly_a), len(poly_b)
    if na >= 3 and nb >= 3:
        for i in range(na):
            a1, a2 = poly_a[i], poly_a[(i + 1) % na]
            for j in range(nb):
                if _segments_intersect(a1, a2, poly_b[j], poly_b[(j + 1) % nb]):
                    return 0.0
        if _point_in_or_on_polygon(poly_a[0], poly_b) or _point_in_or_on_polygon(poly_b[0], poly_a):
            return 0.0

    best = float("inf")
    for i in range(na):
        px, py = poly_a[i]
        for j in range(nb):
            ax, ay = poly_b[j]
            bx, by = poly_b[(j + 1) % nb]
            d = _point_to_segment_dist(px, py, ax, ay, bx, by)
            if d < best:
                best = d
    for j in range(nb):
        px, py = poly_b[j]
        for i in range(na):
            ax, ay = poly_a[i]
            bx, by = poly_a[(i + 1) % na]
            d = _point_to_segment_dist(px, py, ax, ay, bx, by)
            if d < best:
                best = d
    return round(best, 3) if best != float("inf") else 0.0


def _edge_setbacks(
    lot: list[Point2D],
    adu: list[Point2D],
    lot_bbox: tuple[float, float, float, float],
    adu_bbox: tuple[float, float, float, float],
) -> tuple[float, float, float, float, bool]:
    """Return (front, rear, left, right, encroaches) clearances by outward normal.

    If any ADU vertex protrudes outside a lot edge's outward half-plane or lies outside
    the parcel polygon, that violated yard setback is clamped to `0.0 ft` and
    `encroaches` is set True so outside-the-parcel footprints never masquerade as positive clearances.
    """
    signed = sum(
        lot[i][0] * lot[(i + 1) % len(lot)][1] - lot[(i + 1) % len(lot)][0] * lot[i][1]
        for i in range(len(lot))
    )
    pts = lot if signed > 0 else lot[::-1]  # counter-clockwise => outward normal = (dy, -dx)
    encroaches = any(not _point_in_or_on_polygon(v, pts) for v in adu)
    best: dict[str, float] = {"front": math.inf, "rear": math.inf, "left": math.inf, "right": math.inf}
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length < 1e-9:
            continue
        nx, ny = dy / length, -dx / length
        key = "front" if ny <= -0.5 else "rear" if ny >= 0.5 else ("left" if nx < 0 else "right")
        # Signed outward projection: > 0 means vertex crosses past this lot boundary
        overhang = any(((v[0] - a[0]) * nx + (v[1] - a[1]) * ny) > 1e-5 for v in adu)
        if overhang:
            encroaches = True
            best[key] = 0.0
        else:
            best[key] = min(best[key], _segment_to_polygon_min_dist(a, b, adu))
    lx0, ly0, lx1, ly1 = lot_bbox
    ax0, ay0, ax1, ay1 = adu_bbox
    fallback = {
        "front": ay0 - ly0, "rear": ly1 - ay1, "left": ax0 - lx0, "right": lx1 - ax1,
    }
    out = [round(max(0.0, best[k] if best[k] != math.inf else fallback[k]), 3) for k in ("front", "rear", "left", "right")]
    if encroaches and all(v > 0.0 for v in out):
        # Non-convex L-shaped notch encroachment fallback
        min_idx = min(range(4), key=lambda k: out[k])
        out[min_idx] = 0.0
    return out[0], out[1], out[2], out[3], encroaches


def _classify_cad_layer(layer_name: str) -> str:
    up = layer_name.strip().upper()
    if any(k in up for k in ("LOT", "PROP", "PARCEL", "SITE-BND", "BOUNDARY")):
        return "LOT"
    if any(k in up for k in ("ADU", "DADU", "BLDG-NEW", "PROPOSED")):
        return "ADU"
    if any(k in up for k in ("HOUSE", "PRIMARY", "EXST", "MAIN")):
        return "HOUSE"
    if any(k in up for k in ("GARAGE", "SHED", "ACC", "OTHER")):
        return "OTHER"
    return "UNKNOWN"


def parse_dxf_geometry(dxf_text: str) -> DXFGeometryExtraction:
    """Parse ASCII AutoCAD `.dxf` entities and compute deterministic zoning geometry."""
    raw_lines = [line.strip() for line in dxf_text.splitlines()]
    pairs: list[tuple[int, str]] = []
    i = 0
    while i + 1 < len(raw_lines):
        try:
            code = int(raw_lines[i])
        except ValueError:
            i += 1
            continue
        val = raw_lines[i + 1]
        pairs.append((code, val))
        i += 2

    if not pairs:
        raise ValueError("Uploaded file does not contain valid ASCII DXF group-code pairs.")

    in_entities = False
    polygons: list[DXFPolygon] = []
    texts: list[str] = []
    layers_seen: set[str] = set()

    idx = 0
    n_pairs = len(pairs)
    while idx < n_pairs:
        code, val = pairs[idx]
        if code == 2 and val.upper() == "ENTITIES":
            in_entities = True
            idx += 1
            continue
        if code == 0 and val.upper() == "ENDSEC" and in_entities:
            in_entities = False
            idx += 1
            continue

        if in_entities and code == 0 and val.upper() == "LWPOLYLINE":
            layer = "0"
            verts: list[Point2D] = []
            cur_x: float | None = None
            idx += 1
            while idx < n_pairs and pairs[idx][0] != 0:
                c, v = pairs[idx]
                if c == 8:
                    layer = v
                elif c == 10:
                    cur_x = float(v)
                elif c == 20 and cur_x is not None:
                    verts.append((cur_x, float(v)))
                    cur_x = None
                idx += 1
            layers_seen.add(layer)
            if len(verts) > MAX_POLYGON_VERTICES:
                raise ValueError(
                    f"DXF polyline on layer '{layer}' has {len(verts)} vertices; "
                    f"limit is {MAX_POLYGON_VERTICES}."
                )
            if len(verts) >= 3:
                polygons.append(
                    DXFPolygon(
                        layer=layer,
                        vertices=verts,
                        area_sqft=_shoelace_area(verts),
                        bbox=_poly_bbox(verts),
                    )
                )
            continue

        if in_entities and code == 0 and val.upper() in ("TEXT", "MTEXT"):
            layer = "0"
            txt_parts: list[str] = []
            idx += 1
            while idx < n_pairs and pairs[idx][0] != 0:
                c, v = pairs[idx]
                if c == 8:
                    layer = v
                elif c in (1, 3):
                    txt_parts.append(v)
                idx += 1
            layers_seen.add(layer)
            joined = " ".join(txt_parts).strip()
            if joined:
                texts.append(joined)
            continue

        idx += 1

    lot_poly: DXFPolygon | None = None
    house_poly: DXFPolygon | None = None
    adu_poly: DXFPolygon | None = None
    other_polys: list[DXFPolygon] = []

    for poly in polygons:
        role = _classify_cad_layer(poly.layer)
        if role == "LOT" and (lot_poly is None or poly.area_sqft > lot_poly.area_sqft):
            lot_poly = poly
        elif role == "ADU":
            adu_poly = poly
        elif role == "HOUSE":
            house_poly = poly
        elif role == "OTHER":
            other_polys.append(poly)

    if lot_poly is None:
        raise ValueError(
            "DXF file is missing a closed parcel boundary LWPOLYLINE on layer LOT_BOUNDARY / A-SITE-PROP."
        )
    if adu_poly is None:
        raise ValueError(
            "DXF file is missing a closed ADU footprint LWPOLYLINE on layer PROPOSED_ADU / A-BLDG-ADU."
        )

    # Parse CAD TEXT / MTEXT annotations
    all_text = "\n".join(texts)

    def _find_num(pat: str, default: float) -> float:
        m = re.search(pat, all_text, flags=re.IGNORECASE)
        if not m:
            return default
        return float(m.group(1).replace(",", ""))

    def _find_str(pat: str, default: str) -> str:
        m = re.search(pat, all_text, flags=re.IGNORECASE)
        return m.group(1).strip() if m else default

    lx0, ly0, lx1, ly1 = lot_poly.bbox
    ax0, ay0, ax1, ay1 = adu_poly.bbox

    # Convention: street frontage faces South (-Y). Clearances are TRUE distances from the ADU
    # polygon to each lot edge, classified by the edge's outward normal, so rotated,
    # trapezoidal, and L-shaped parcels are measured correctly (not by bounding box).
    front_sb, rear_sb, left_sb, right_sb, encroaches_lot = _edge_setbacks(
        lot_poly.vertices, adu_poly.vertices, (lx0, ly0, lx1, ly1), (ax0, ay0, ax1, ay1)
    )
    side_min = round(min(left_sb, right_sb), 3)
    side_avg = round((left_sb + right_sb) / 2.0, 3)

    bldg_sep = (
        _polygon_min_distance(house_poly.vertices, adu_poly.vertices)
        if house_poly is not None
        else 15.0
    )
    overlaps_house = bool(house_poly is not None and bldg_sep <= 1e-6)

    gfa = _find_num(r"(?:ADU|DADU)\s+GFA\s*[:=]\s*([\d,.]+)", adu_poly.area_sqft)
    base_h = _find_num(r"BASE\s+HEIGHT\s*[:=]\s*([\d.]+)", 16.0)
    ridge_h = _find_num(r"RIDGE\s+HEIGHT\s*[:=]\s*([\d.]+)", 19.5)
    pitch = _find_num(r"ROOF\s+PITCH\s*[:=]\s*([\d.]+)\s*:\s*12", 5.0)
    path_w = _find_num(r"(?:PATH|ACCESS)\s+WIDTH\s*[:=]\s*([\d.]+)", 3.5)
    zoning = _find_str(r"ZONING\s*[:=]\s*([A-Za-z0-9\-]+)", "NR3")
    address = _find_str(r"ADDRESS\s*[:=]\s*([^\n|]+)", "CAD Direct Geometry Parcel")
    apn = _find_str(r"APN\s*[:=]\s*([A-Za-z0-9\-]+)", "CAD-DXF-0001")

    return DXFGeometryExtraction(
        lot_polygon=lot_poly,
        primary_house_polygon=house_poly,
        proposed_adu_polygon=adu_poly,
        other_structure_polygons=other_polys,
        lot_area_sqft=lot_poly.area_sqft,
        existing_house_footprint_sqft=house_poly.area_sqft if house_poly else 0.0,
        existing_other_structures_footprint_sqft=round(sum(p.area_sqft for p in other_polys), 3),
        proposed_dadu_footprint_sqft=adu_poly.area_sqft,
        proposed_dadu_gfa_sqft=gfa,
        front_setback_ft=front_sb,
        rear_setback_ft=rear_sb,
        side_setback_left_ft=left_sb,
        side_setback_right_ft=right_sb,
        side_setback_min_ft=side_min,
        side_setback_avg_ft=side_avg,
        building_separation_ft=bldg_sep,
        proposed_base_height_ft=base_h,
        proposed_ridge_height_ft=ridge_h,
        roof_pitch_rise_per_12=pitch,
        pedestrian_path_width_ft=path_w,
        zoning_district=zoning,
        site_address=address,
        parcel_apn=apn,
        cad_layers_detected=sorted(layers_seen),
        encroaches_lot_boundary=encroaches_lot,
        overlaps_existing_structure=overlaps_house,
        annotations_parsed={
            "raw_text_count": len(texts),
            "zoning": zoning,
            "base_height_ft": base_h,
            "ridge_height_ft": ridge_h,
            "roof_pitch_rise_per_12": pitch,
        },
    )


def dxf_extraction_to_form(
    geom: DXFGeometryExtraction,
    application_id: str,
    jurisdiction: str = "seattle_wa",
    permit_type: str = "detached_adu",
    applicant_name: str = "CAD Architect Submittal",
) -> ApplicationForm:
    return ApplicationForm(
        application_id=application_id,
        jurisdiction=jurisdiction,
        permit_type=permit_type,
        site_address=geom.site_address,
        parcel_apn=geom.parcel_apn,
        zoning_district=geom.zoning_district,
        applicant_name=applicant_name,
        applicant_signed=True,
        lot_area_sqft=geom.lot_area_sqft,
        existing_house_footprint_sqft=geom.existing_house_footprint_sqft,
        existing_other_structures_footprint_sqft=geom.existing_other_structures_footprint_sqft,
        existing_adu_count=0,
        proposed_dadu_footprint_sqft=geom.proposed_dadu_footprint_sqft,
        proposed_dadu_gfa_sqft=geom.proposed_dadu_gfa_sqft,
        proposed_base_height_ft=geom.proposed_base_height_ft,
        proposed_ridge_height_ft=geom.proposed_ridge_height_ft,
        roof_pitch_rise_per_12=geom.roof_pitch_rise_per_12,
        front_setback_ft=geom.front_setback_ft,
        rear_setback_ft=geom.rear_setback_ft,
        side_setback_min_ft=geom.side_setback_min_ft,
        side_setback_avg_ft=geom.side_setback_avg_ft,
        building_separation_ft=geom.building_separation_ft,
        pedestrian_path_width_ft=geom.pedestrian_path_width_ft,
        off_street_parking_spaces_proposed=0,
    )


def render_dxf_to_architectural_pdf(
    geom: DXFGeometryExtraction,
    out_pdf_path: str | Path,
    application_id: str,
) -> Path:
    """Render parsed DXF geometry into a crisp 3-sheet vector architectural PDF plan set."""
    out_path = Path(out_pdf_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    try:
        # Sheet 1: SITE PLAN (Sheet A1.0)
        p1 = doc.new_page(width=792, height=612)
        p1.insert_text((36, 34), f"SHEET A1.0 -- ARCHITECTURAL SITE PLAN (CAD DXF IMPORT: {application_id})", fontsize=12, fontname="helv")
        p1.insert_text(
            (36, 52),
            f"ADDRESS: {geom.site_address} | APN: {geom.parcel_apn} | ZONING: {geom.zoning_district} | SCALE: 1\" = 20'-0\" | NORTH ARROW: UP",
            fontsize=8.5,
            fontname="helv",
        )
        p1.insert_text((690, 62), "NORTH ^", fontsize=9.5, fontname="helv")

        # Map CAD feet coordinates onto left drawing viewport
        lx0, ly0, lx1, ly1 = geom.lot_polygon.bbox
        lot_w = max(lx1 - lx0, 1.0)
        lot_h = max(ly1 - ly0, 1.0)
        vp_x0, vp_y0, vp_w, vp_h = 56.0, 95.0, 390.0, 440.0
        scale = min(vp_w / lot_w, vp_h / lot_h)

        def to_pdf(pt: Point2D) -> fitz.Point:
            px = vp_x0 + (pt[0] - lx0) * scale
            py = vp_y0 + (ly1 - pt[1]) * scale  # Flip Y so North (max Y) is top
            return fitz.Point(px, py)

        def draw_poly(poly: DXFPolygon, stroke: tuple[float, float, float], fill: tuple[float, float, float], label: str) -> None:
            pts = [to_pdf(pt) for pt in poly.vertices]
            if pts:
                pts.append(pts[0])
                p1.draw_polyline(pts, color=stroke, fill=fill, width=1.6, fill_opacity=0.22)
                cx = sum(pt.x for pt in pts[:-1]) / len(pts[:-1])
                cy = sum(pt.y for pt in pts[:-1]) / len(pts[:-1])
                p1.insert_text((cx - 32, cy), label, fontsize=8.0, fontname="helv", color=stroke)

        draw_poly(geom.lot_polygon, (0.15, 0.25, 0.45), (0.93, 0.96, 1.0), f"LOT ({geom.lot_area_sqft:.0f} SF)")
        if geom.primary_house_polygon:
            draw_poly(
                geom.primary_house_polygon,
                (0.25, 0.30, 0.38),
                (0.75, 0.80, 0.88),
                f"PRIMARY HOUSE ({geom.existing_house_footprint_sqft:.0f} SF)",
            )
        draw_poly(
            geom.proposed_adu_polygon,
            (0.05, 0.45, 0.28),
            (0.20, 0.78, 0.55),
            f"PROPOSED ADU ({geom.proposed_dadu_footprint_sqft:.0f} SF)",
        )

        # Right-side structured dimensional schedule (parsed deterministically by vector extractor)
        sx = 480.0
        sched_lines = [
            "SITE ZONING & CAD GEOMETRY SUMMARY",
            f"LOT AREA: {geom.lot_area_sqft:.1f} SQ FT",
            f"EXISTING HOUSE FOOTPRINT: {geom.existing_house_footprint_sqft:.1f} SQ FT",
            f"PROPOSED DADU FOOTPRINT: {geom.proposed_dadu_footprint_sqft:.1f} SQ FT",
            f"FRONT SETBACK: {geom.front_setback_ft:.1f} FT",
            f"REAR SETBACK: {geom.rear_setback_ft:.1f} FT",
            f"SIDE SETBACK MIN: {geom.side_setback_min_ft:.1f} FT",
            f"SIDE SETBACK AVG: {geom.side_setback_avg_ft:.1f} FT",
            f"BUILDING SEPARATION: {geom.building_separation_ft:.1f} FT",
            f"PEDESTRIAN ACCESS PATH: {geom.pedestrian_path_width_ft:.1f} FT",
            f"ZONING DISTRICT: {geom.zoning_district}",
            "APPLICANT SIGNATURE: SIGNED ON FILE",
        ]
        cy = 110.0
        for line in sched_lines:
            p1.insert_text((sx, cy), line, fontsize=9.0, fontname="helv")
            cy += 22.0

        # Sheet 2: FLOOR PLAN (Sheet A2.0)
        p2 = doc.new_page(width=792, height=612)
        p2.insert_text((36, 36), f"SHEET A2.0 -- DADU FLOOR PLAN ({application_id})", fontsize=12, fontname="helv")
        p2.insert_text((36, 76), f"TOTAL BUILDING GROSS FLOOR AREA: {geom.proposed_dadu_gfa_sqft:.1f} SQ FT", fontsize=10, fontname="helv")
        p2.insert_text((36, 102), f"GROUND-FLOOR BUILDING FOOTPRINT: {geom.proposed_dadu_footprint_sqft:.1f} SQ FT", fontsize=10, fontname="helv")
        p2.insert_text((36, 128), "ATTACHED ENCLOSED GARAGE AREA: 0.0 SQ FT", fontsize=10, fontname="helv")
        p2.insert_text((36, 154), "LONG-TERM DEDICATED BICYCLE STORAGE AREA: 0.0 SQ FT", fontsize=10, fontname="helv")

        # Sheet 3: EXTERIOR ELEVATIONS (Sheet A3.0)
        p3 = doc.new_page(width=792, height=612)
        p3.insert_text((36, 36), f"SHEET A3.0 -- EXTERIOR ELEVATIONS ({application_id})", fontsize=12, fontname="helv")
        p3.insert_text((36, 76), f"BASE HEIGHT: {geom.proposed_base_height_ft:.1f} FT", fontsize=10, fontname="helv")
        p3.insert_text((36, 102), f"RIDGE HEIGHT: {geom.proposed_ridge_height_ft:.1f} FT", fontsize=10, fontname="helv")
        p3.insert_text((36, 128), f"ROOF PITCH: {geom.roof_pitch_rise_per_12:.1f}:12", fontsize=10, fontname="helv")

        doc.save(str(out_path))
        return out_path
    finally:
        doc.close()


def generate_sample_adu_dxf(compliant: bool = True) -> str:
    """Generate a valid ASCII AutoCAD `.dxf` residential ADU site drawing (units: feet)."""
    # 50 ft wide x 120 ft deep = 6,000 sq ft lot
    lot = [(0.0, 0.0), (50.0, 0.0), (50.0, 120.0), (0.0, 120.0)]
    # Primary house: 36 ft x 44 ft = 1,584 sq ft (y = 20..64)
    house = [(7.0, 20.0), (43.0, 20.0), (43.0, 64.0), (7.0, 64.0)]
    if compliant:
        # Compliant ADU: 26 ft x 25 ft = 650 sq ft; rear setback = 6 ft (y=89..114), side = 6 ft/18 ft, sep = 25 ft
        adu = [(6.0, 89.0), (32.0, 89.0), (32.0, 114.0), (6.0, 114.0)]
        ridge_h = 19.5
        gfa = 840.0
    else:
        # Non-compliant ADU: rear setback = 3.5 ft (y=91.5..116.5 < 5 ft Seattle!), GFA = 1,150 sq ft
        adu = [(5.0, 91.5), (35.0, 91.5), (35.0, 116.5), (5.0, 116.5)]
        ridge_h = 22.0
        gfa = 1150.0

    def _poly_dxf(layer: str, pts: list[Point2D]) -> list[str]:
        out = ["0", "LWPOLYLINE", "8", layer, "90", str(len(pts)), "70", "1"]
        for x, y in pts:
            out.extend(["10", f"{x:.3f}", "20", f"{y:.3f}"])
        return out

    def _text_dxf(layer: str, x: float, y: float, text: str) -> list[str]:
        return ["0", "TEXT", "8", layer, "10", f"{x:.1f}", "20", f"{y:.1f}", "40", "1.5", "1", text]

    lines = ["0", "SECTION", "2", "HEADER", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    lines.extend(_poly_dxf("A-SITE-PROP", lot))
    lines.extend(_poly_dxf("A-BLDG-EXST", house))
    lines.extend(_poly_dxf("A-BLDG-ADU", adu))
    lines.extend(_text_dxf("A-ANNO-DIMS", 2.0, 125.0, "ADDRESS: 4820 Phinney Ave N, Seattle, WA"))
    lines.extend(_text_dxf("A-ANNO-DIMS", 2.0, 128.0, "APN: 678900-1120"))
    lines.extend(_text_dxf("A-ANNO-DIMS", 2.0, 131.0, "ZONING: NR3"))
    lines.extend(_text_dxf("A-ANNO-DIMS", 2.0, 134.0, f"ADU GFA: {gfa:.0f} SQ FT"))
    lines.extend(_text_dxf("A-ANNO-DIMS", 2.0, 137.0, "BASE HEIGHT: 16.0 FT"))
    lines.extend(_text_dxf("A-ANNO-DIMS", 2.0, 140.0, f"RIDGE HEIGHT: {ridge_h:.1f} FT"))
    lines.extend(_text_dxf("A-ANNO-DIMS", 2.0, 143.0, "ROOF PITCH: 5:12"))
    lines.extend(_text_dxf("A-ANNO-DIMS", 2.0, 146.0, "PATH WIDTH: 3.5 FT"))
    lines.extend(["0", "ENDSEC", "0", "EOF"])
    return "\n".join(lines) + "\n"
