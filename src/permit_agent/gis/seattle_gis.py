"""City of Seattle Live GIS Parcel, Zoning & Environmental Overlay Client.

Queries City of Seattle's official public ArcGIS Online FeatureServers:
1. `ADUniverse_feasibility_factors/FeatureServer/0`:
   King County parcel PIN, address, lot area (`sqft`), existing building &
   detached garage footprints, alley adjacency, existing permitted ADU counts,
   tree canopy percentage, and parcel-level Environmentally Critical Area (ECA)
   flags (Steep Slope, Known/Potential Landslide, Liquefaction, Flood-Prone,
   Wetland, Riparian, Peat, Landfill, Shoreline).
2. `Current_Land_Use_Zoning_Detail_2/FeatureServer/0`:
   Spatial point-in-polygon lookup at the parcel centroid returning live 2026
   zoning (`NR`, `NR1`, `NR2`, `NR3`, `RSL`, commercial/industrial zones),
   Historic Landmark District overlays, and Shoreline overlays.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from typing import Any

from pydantic import BaseModel, Field

ADUNIVERSE_FEASIBILITY_URL = (
    "https://services.arcgis.com/ZOyb2t4B0UYuYNYH/arcgis/rest/services/"
    "ADUniverse_feasibility_factors/FeatureServer/0/query"
)
LIVE_ZONING_DETAIL_URL = (
    "https://services.arcgis.com/ZOyb2t4B0UYuYNYH/arcgis/rest/services/"
    "Current_Land_Use_Zoning_Detail_2/FeatureServer/0/query"
)

LEGACY_SF_TO_NR_MAP = {
    "SF 5000": "NR3",
    "SF5000": "NR3",
    "SF 7200": "NR2",
    "SF7200": "NR2",
    "SF 9600": "NR1",
    "SF9600": "NR1",
}


def normalize_seattle_zone(raw_zone: str | None) -> str:
    """Normalize Seattle zoning strings (including legacy SF codes and MHA suffixes)."""
    if not raw_zone:
        return "NR3"
    cleaned = re.sub(r"\s+", " ", raw_zone.strip().upper())
    if cleaned in LEGACY_SF_TO_NR_MAP:
        return LEGACY_SF_TO_NR_MAP[cleaned]
    # Strip Mandatory Housing Affordability suffix like 'RSL (M)' or 'LR1 (M1)' for base matching
    base = re.sub(r"\s*\([A-Z0-9]+\)\s*$", "", cleaned).strip()
    return LEGACY_SF_TO_NR_MAP.get(base, base)


def _collapse_spaces(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


class GISParcelRecord(BaseModel):
    """Authoritative parcel & environmental attributes fetched from Seattle GIS."""

    parcel_apn: str
    site_address: str
    zoning_district: str
    raw_zoning: str
    lot_area_sqft: float
    existing_house_footprint_sqft: float
    existing_other_structures_footprint_sqft: float = 0.0
    existing_coverage_pct: float = 0.0
    existing_adu_count: int = 0
    abuts_alley: bool = False
    eca_flag: str | None = None
    eca_details: list[str] = Field(default_factory=list)
    historic_or_shoreline_overlay: str | None = None
    tree_canopy_pct: float | None = None
    urban_village: str | None = None
    centroid_lat: float | None = None
    centroid_lon: float | None = None
    data_source: str = "seattle_arcgis_live"


class SeattleGISClient:
    """Client for City of Seattle GeoData / ADUniverse ArcGIS FeatureServers."""

    def __init__(self, timeout_seconds: float = 8.0) -> None:
        self.timeout = timeout_seconds

    def _get_json(self, base_url: str, params: dict[str, str]) -> dict[str, Any]:
        qs = urllib.parse.urlencode(params)
        req = urllib.request.Request(
            f"{base_url}?{qs}",
            headers={"User-Agent": "building-permit-review-agent/1.5"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def search_parcels(self, query: str, limit: int = 5) -> list[GISParcelRecord]:
        """Search Seattle parcels by street address or 10-digit King County PIN."""
        q_clean = query.strip()
        if not q_clean:
            return []

        digits_only = re.sub(r"[^0-9]", "", q_clean)
        if len(digits_only) >= 8 and digits_only == re.sub(r"[-\s]", "", q_clean):
            where = f"KCGIS_CGDB_PARCEL_SV_PIN LIKE '{digits_only}%'"
        else:
            # Strip trailing city/state tokens ("Seattle, WA 98103") and join address tokens
            # with '%' wildcards to match King County's fixed-width multi-space column.
            addr_part = re.split(r",\s*SEATTLE", q_clean, flags=re.IGNORECASE)[0]
            addr_part = re.sub(r"\b(?:SEATTLE|WA|WASHINGTON)\b", " ", addr_part, flags=re.IGNORECASE)
            tokens = [
                re.sub(r"[^A-Z0-9]", "", tok.upper())
                for tok in addr_part.split()
                if re.sub(r"[^A-Z0-9]", "", tok)
            ]
            if not tokens:
                return []
            # Keep up to first 5 street tokens (excluding 5-digit zip if >2 tokens present)
            if len(tokens) > 2 and re.fullmatch(r"981\d{2}", tokens[-1]):
                tokens = tokens[:-1]
            like_pattern = "%" + "%".join(tokens[:5]) + "%"
            where = f"UPPER(KCGIS_CGDB_PARCEL_SV_ADDRESS) LIKE '{like_pattern}'"

        data = self._get_json(
            ADUNIVERSE_FEASIBILITY_URL,
            {
                "where": where,
                "outFields": "*",
                "returnGeometry": "true",
                "outSR": "4326",
                "resultRecordCount": str(max(1, min(limit, 10))),
                "f": "json",
            },
        )

        features = data.get("features", [])
        return [self._feature_to_record(feat) for feat in features]

    def lookup_parcel(
        self,
        address: str | None = None,
        parcel_apn: str | None = None,
    ) -> GISParcelRecord | None:
        """Look up a single best-matching Seattle parcel by PIN/APN or street address."""
        if parcel_apn and parcel_apn.strip():
            hits = self.search_parcels(parcel_apn.strip(), limit=1)
            if hits:
                return hits[0]
        if address and address.strip():
            hits = self.search_parcels(address.strip(), limit=3)
            if hits:
                return hits[0]
        return None

    def _query_live_zoning_at_point(self, lon: float, lat: float) -> dict[str, Any]:
        try:
            data = self._get_json(
                LIVE_ZONING_DETAIL_URL,
                {
                    "geometry": f"{lon:.6f},{lat:.6f}",
                    "geometryType": "esriGeometryPoint",
                    "inSR": "4326",
                    "spatialRel": "esriSpatialRelIntersects",
                    "outFields": "ZONING,BASE_ZONE,HISTORIC,SHORELINE,OVERLAY,ZONING_DESC",
                    "returnGeometry": "false",
                    "f": "json",
                },
            )
            feats = data.get("features", [])
            if feats:
                return feats[0].get("attributes", {}) or {}
        except Exception:
            pass
        return {}

    def _feature_to_record(self, feat: dict[str, Any]) -> GISParcelRecord:
        a = feat.get("attributes", {}) or {}
        rings = (feat.get("geometry") or {}).get("rings") or []
        cx: float | None = None
        cy: float | None = None
        if rings and rings[0]:
            pts = rings[0]
            cx = round(sum(p[0] for p in pts) / len(pts), 6)
            cy = round(sum(p[1] for p in pts) / len(pts), 6)

        live_z = self._query_live_zoning_at_point(cx, cy) if (cx is not None and cy is not None) else {}
        raw_zone = (
            _collapse_spaces(live_z.get("ZONING"))
            or _collapse_spaces(live_z.get("BASE_ZONE"))
            or _collapse_spaces(a.get("CITYPLAN_PARCEL_POLY_ATTRIBUTES"))
            or "NR3"
        )
        norm_zone = normalize_seattle_zone(raw_zone)

        lot_sqft = float(a.get("CITYPLAN_PARCEL_POLY_ATTRIBUT_1") or a.get("Shape__Area") or 5000.0)
        tot_fp = float(a.get("TOT_SQFT") or 0.0)
        det_gar = float(a.get("SIZE_DETGAR") or 0.0)
        house_fp = round(max(0.0, tot_fp - det_gar), 1)
        cov_pct = round(float(a.get("COVERAGE_PC") or 0.0) * 100.0, 2)

        # Synthesize ECA triggers from parcel-level hazard columns
        eca_items: list[str] = []
        steep_sqft = float(a.get("STEEPSLOPE_AREA") or 0.0)
        if steep_sqft > 10.0:
            eca_items.append(f"Steep Slope Erosion Hazard ({steep_sqft:.0f} sq ft)")
        if int(a.get("KNOWNSLIDE") or 0) > 0:
            eca_items.append("Known Landslide Hazard Area")
        elif int(a.get("POTENTIALSLIDE") or 0) > 0:
            eca_items.append("Potential Landslide Hazard Area")
        if int(a.get("LIQUEFACTION") or 0) > 0:
            eca_items.append("Liquefaction-Prone Area")
        if int(a.get("FLOODPRONE") or 0) > 0:
            eca_items.append("Flood-Prone Area")
        if float(a.get("WETLAND_AREA") or 0.0) > 0:
            eca_items.append("Wetland Buffer")
        if float(a.get("RIPARIAN_AREA") or 0.0) > 0:
            eca_items.append("Riparian Corridor")
        if int(a.get("PEAT") or 0) > 0:
            eca_items.append("Peat Settlement-Prone Area")
        if int(a.get("LANDFILL") or 0) > 0:
            eca_items.append("Abandoned Landfill Overlay")

        # Synthesize Shoreline & Historic Landmark overlays
        overlays: list[str] = []
        hist_str = _collapse_spaces(live_z.get("HISTORIC"))
        if hist_str:
            overlays.append(f"Historic District ({hist_str})")
        shore_str = _collapse_spaces(live_z.get("SHORELINE")) or _collapse_spaces(a.get("SHORELINE"))
        if shore_str and shore_str.upper() not in ("N", "NO", "NONE"):
            overlays.append(f"Shoreline District ({shore_str})")

        raw_addr = _collapse_spaces(a.get("KCGIS_CGDB_PARCEL_SV_ADDRESS"))
        # Format clean Seattle address if zip is trailing
        m_zip = re.match(r"^(.+?)\s+(981\d{2})$", raw_addr)
        clean_addr = (
            f"{m_zip.group(1)}, Seattle, WA {m_zip.group(2)}"
            if m_zip
            else (f"{raw_addr}, Seattle, WA" if raw_addr else "Seattle, WA")
        )

        pin = _collapse_spaces(a.get("KCGIS_CGDB_PARCEL_SV_PIN")) or "UNKNOWN"
        tree_pc = a.get("TREE_CANOPY_PC")

        return GISParcelRecord(
            parcel_apn=pin,
            site_address=clean_addr,
            zoning_district=norm_zone,
            raw_zoning=raw_zone,
            lot_area_sqft=lot_sqft,
            existing_house_footprint_sqft=house_fp,
            existing_other_structures_footprint_sqft=round(det_gar, 1),
            existing_coverage_pct=cov_pct,
            existing_adu_count=int(a.get("ADU_TOTAL") or 0),
            abuts_alley=bool(int(a.get("ALLEY") or 0) > 0),
            eca_flag="; ".join(eca_items) if eca_items else None,
            eca_details=eca_items,
            historic_or_shoreline_overlay="; ".join(overlays) if overlays else None,
            tree_canopy_pct=round(float(tree_pc), 1) if tree_pc is not None else None,
            urban_village=_collapse_spaces(a.get("CITYPLAN_PARCEL_POLY_ATTRIBUT_3")) or None,
            centroid_lat=cy,
            centroid_lon=cx,
            data_source="seattle_arcgis_live",
        )
