"""Ordinance-to-Code-Pack Compiler (`permit-compile-pack` / v4.0 Policy Studio).

Transforms raw municipal zoning ordinance text into a schema-validated,
100%-citation-grounded `CodePack` (`manifest.json`, `rules.json`, `corpus/*.md`)
ready for `DeterministicRuleEngine` and `PermitWhatIfSimulator`, plus downloadable
`.zip` archive packaging.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
import re
from typing import Any
import zipfile

from pydantic import BaseModel, Field

from permit_agent.code_pack import SECTION_HEADER_RE, CodePack, CorpusSection
from permit_agent.precheck.simulator import PermitWhatIfSimulator, WhatIfSimulationInput
from permit_agent.schemas import CodePackManifest, CodeRule, RuleCategory, Severity

SAMPLE_PORTLAND_OR_ORDINANCE = """# Portland Zoning Code Title 33 — Chapter 33.205 Accessory Dwelling Units

## [SECTION: PCC 33.205.020] Where Accessory Dwelling Units Are Allowed
Detached Accessory Dwelling Units are permitted outright on residential lots in R2.5, R5, R7, R10, and R20 single-dwelling zones. Heavy Industrial (IH) and General Industrial (IG1, IG2) zones prohibit residential ADUs. Up to 2 accessory dwelling units are allowed per residential lot under Portland Residential Infill Project (RIP2).

## [SECTION: PCC 33.205.040.B] Maximum Floor Area and Building Coverage
The maximum habitable Gross Floor Area of a Detached Accessory Dwelling Unit shall not exceed 800 square feet (or 75% of the living area of the primary structure). Combined building coverage of all covered structures on the lot shall not exceed 45 percent (45%) of total lot area.

## [SECTION: PCC 33.205.040.C.1] Maximum Height Standards for Detached ADUs
A Detached Accessory Dwelling Unit outside the required setbacks may have a maximum base height of 20.0 feet (with up to 3.0 feet pitched roof ridge allowance for roofs with >= 4:12 pitch, up to 23.0 feet total ridge height).

## [SECTION: PCC 33.205.040.C.2] Setbacks and Building Separation
Detached ADUs must be set back at least 40.0 feet from the front lot line (or behind the rear wall of the primary house), with a minimum rear setback of 4.0 feet (0.0 feet abutting a dedicated alley) and minimum interior side setback of 4.0 feet. Minimum clear building separation from the primary dwelling is 6.0 feet.

## [SECTION: PCC 33.266.110 & Fire] Off-Street Parking and Exterior Pedestrian Access
0 off-street vehicle parking spaces are required for Accessory Dwelling Units citywide under PCC 33.266.110. A continuous unobstructed exterior pedestrian and emergency access path at least 3.0 feet wide must connect the street frontage to the ADU entry.

## [SECTION: PCC 33.110.250 & Submittal] Submittal Drawings, Nonconforming Conversions & Overlays
Permit submittals to Portland Permitting & Development (PP&D) must include Site Plan, Floor Plan, and Exterior Elevations with North arrow, graphic scale, and owner signature. Conversions of existing legally established detached garages, parcels in Environmental Protection/Conservation (p/c) zones or Heritage Tree zones, and Historic Landmark / Willamette Greenway overlays require human planner review.
"""

RAW_LEGAL_HEADING_RE = re.compile(
    r"^(?:#{1,3}\s*)?(?:SECTION|SEC\.|§|PCC|SMC|SJMC|LDC|DZC)\s*([A-Za-z0-9§.\-()]+)\s*[:—\-]?\s*(.+)$",
    re.IGNORECASE | re.MULTILINE,
)

ZONE_CODE_RE = re.compile(
    r"\b(?:NR[123]?|RSL|R-1(?:-\d+)?|R-2|R-M|SF-[123](?:-NP)?|R2\.5|R5|R7|R10|R20|RS-\d+|RD-\d+)\b"
)


class OrdinanceCompileRequest(BaseModel):
    jurisdiction_slug: str = Field(
        default="portland_or",
        pattern=r"^[a-z0-9_]{3,40}$",
        description="Lowercase jurisdiction identifier, e.g. 'portland_or' or 'denver_co'.",
    )
    jurisdiction_name: str = Field(default="City of Portland, OR", min_length=3)
    permit_type_name: str = Field(
        default="Detached ADU (Compiled Municipal Ordinance)",
        min_length=3,
    )
    pack_id: str | None = None
    effective_date: str = "2026-01-01"
    ordinance_markdown: str = Field(min_length=80)


class CompiledCodePackBundle(BaseModel):
    pack_id: str
    manifest: CodePackManifest
    rules: list[CodeRule]
    normalized_corpus_markdown: str
    extracted_parameters_summary: dict[str, Any]
    smoke_test_disposition: str
    smoke_test_pass_count: int
    smoke_test_total_rules: int
    grounding_verified: bool
    defaulted_parameters: list[str] = Field(default_factory=list)
    requires_human_review: bool = False
    review_warnings: list[str] = Field(default_factory=list)


class OrdinanceCodePackCompiler:
    """Compiles raw municipal zoning text into a validated, grounded `CodePack`."""

    def compile(self, req: OrdinanceCompileRequest) -> CompiledCodePackBundle:
        pack_id = (req.pack_id or f"{req.jurisdiction_slug}_adu_2026").strip().lower()
        corpus_rel = "corpus/compiled_ordinance.md"

        normalized_md, sections = self._parse_or_normalize_sections(
            req.ordinance_markdown, corpus_rel
        )
        params = self._extract_thresholds(req.ordinance_markdown)
        defaulted: list[str] = list(params.pop("__defaulted__", []))
        rules = self._build_grounded_rules(sections, params, corpus_rel)

        manifest = CodePackManifest(
            pack_id=pack_id,
            jurisdiction=req.jurisdiction_slug,
            jurisdiction_name=req.jurisdiction_name,
            permit_type="detached_adu",
            permit_type_name=req.permit_type_name,
            version="2026.1.0",
            effective_date=req.effective_date,
            supported_zones=params["permitted_zones"],
            corpus_files=[corpus_rel],
            rule_count=len(rules),
        )

        # Verify strict citation grounding (every rule.section_id MUST exist in sections)
        for rule in rules:
            if rule.section_id not in sections:
                raise ValueError(
                    f"Compiler grounding invariant violated: '{rule.section_id}' missing from corpus."
                )

        in_memory_pack = CodePack(
            root_dir=Path("."),
            manifest=manifest,
            rules=rules,
            sections=sections,
        )

        # Run live deterministic smoke test using PermitWhatIfSimulator
        sim = PermitWhatIfSimulator(code_packs={pack_id: in_memory_pack})
        smoke_res = sim.simulate(
            WhatIfSimulationInput(
                code_pack_id=pack_id,
                zoning_district=params["permitted_zones"][0],
                proposed_dadu_gfa_sqft=min(750.0, params["max_chargeable_gfa_sqft"]),
                proposed_dadu_footprint_sqft=min(600.0, params["max_chargeable_gfa_sqft"]),
                proposed_base_height_ft=min(16.0, params["max_base_height_ft"]),
                proposed_ridge_height_ft=min(
                    18.0, params["max_base_height_ft"] + params["pitched_roof_bonus_ft"]
                ),
                front_setback_ft=max(20.0, params["standard_front_setback_ft"]),
                rear_setback_ft=params["standard_rear_setback_ft"],
                side_setback_min_ft=params["min_side_setback_ft"],
                building_separation_ft=params["min_separation_ft"],
                pedestrian_path_width_ft=params["min_path_width_ft"],
            )
        )

        return CompiledCodePackBundle(
            pack_id=pack_id,
            manifest=manifest,
            rules=rules,
            normalized_corpus_markdown=normalized_md,
            extracted_parameters_summary=params,
            smoke_test_disposition=smoke_res.overall_disposition.value,
            smoke_test_pass_count=smoke_res.status_counts.get("PASS", 0),
            smoke_test_total_rules=smoke_res.total_rules_checked,
            grounding_verified=True,
            defaulted_parameters=defaulted,
            requires_human_review=bool(defaulted),
            review_warnings=[
                f"'{name}' was NOT found in the ordinance text; a built-in default was used. "
                "Verify against the source code before adopting this Code Pack."
                for name in defaulted
            ],
        )

    def package_as_zip_bytes(self, bundle: CompiledCodePackBundle) -> bytes:
        """Package a compiled Code Pack into a ready-to-drop-in `.zip` archive."""
        buf = io.BytesIO()
        prefix = bundle.pack_id
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                f"{prefix}/manifest.json",
                json.dumps(bundle.manifest.model_dump(), indent=2) + "\n",
            )
            zf.writestr(
                f"{prefix}/rules.json",
                json.dumps([r.model_dump() for r in bundle.rules], indent=2) + "\n",
            )
            zf.writestr(
                f"{prefix}/corpus/compiled_ordinance.md",
                bundle.normalized_corpus_markdown,
            )
        return buf.getvalue()

    def write_to_directory(self, bundle: CompiledCodePackBundle, target_root: str | Path) -> Path:
        """Write a compiled Code Pack to disk and verify `CodePack.load()` succeeds."""
        pack_dir = Path(target_root) / bundle.pack_id
        (pack_dir / "corpus").mkdir(parents=True, exist_ok=True)
        (pack_dir / "manifest.json").write_text(
            json.dumps(bundle.manifest.model_dump(), indent=2) + "\n",
            encoding="utf-8",
        )
        (pack_dir / "rules.json").write_text(
            json.dumps([r.model_dump() for r in bundle.rules], indent=2) + "\n",
            encoding="utf-8",
        )
        (pack_dir / "corpus" / "compiled_ordinance.md").write_text(
            bundle.normalized_corpus_markdown,
            encoding="utf-8",
        )
        # Round-trip disk verification
        CodePack.load(pack_dir)
        return pack_dir

    def _parse_or_normalize_sections(
        self, raw_text: str, corpus_rel: str
    ) -> tuple[str, dict[str, CorpusSection]]:
        text = raw_text.strip()
        explicit = list(SECTION_HEADER_RE.finditer(text))
        if not explicit:
            # Auto-convert raw legal section headers into canonical `## [SECTION: ...] Title`
            converted_lines: list[str] = []
            sec_counter = 0
            for line in text.splitlines():
                m = RAW_LEGAL_HEADING_RE.match(line.strip())
                if m:
                    sec_counter += 1
                    sec_id = f"SEC {m.group(1).strip()}"
                    sec_title = m.group(2).strip()
                    converted_lines.append(f"## [SECTION: {sec_id}] {sec_title}")
                else:
                    converted_lines.append(line)
            text = "\n".join(converted_lines)
            explicit = list(SECTION_HEADER_RE.finditer(text))

        if not explicit:
            text = f"## [SECTION: ORD §1.0] Compiled Municipal ADU Ordinance\n{text}\n"
            explicit = list(SECTION_HEADER_RE.finditer(text))

        sections: dict[str, CorpusSection] = {}
        for idx, match in enumerate(explicit):
            sec_id = match.group(1).strip()
            sec_title = match.group(2).strip()
            if sec_id in sections:
                sec_id = f"{sec_id}.{idx + 1}"
            start = match.end()
            end = explicit[idx + 1].start() if idx + 1 < len(explicit) else len(text)
            body = text[start:end].strip() or sec_title
            sections[sec_id] = CorpusSection(
                section_id=sec_id,
                title=sec_title,
                body=body,
                corpus_file=corpus_rel,
            )
        return text + "\n", sections

    def _extract_thresholds(self, text: str) -> dict[str, Any]:
        zones: list[str] = []
        for z in ZONE_CODE_RE.findall(text):
            if z not in zones:
                zones.append(z)
        zones_defaulted = not zones
        if not zones:
            zones = ["R-1", "R-2"]

        used_default: list[bool] = []

        def _num(patterns: list[str], default: float) -> float:
            for pat in patterns:
                m = re.search(pat, text, flags=re.IGNORECASE)
                if m:
                    raw = m.group(1).replace(",", "")
                    try:
                        value = float(raw)
                    except ValueError:
                        continue
                    used_default.append(False)
                    return value
            used_default.append(True)
            return default

        max_adus = int(
            _num(
                [
                    r"up\s+to\s+(\d+)\s+accessory\s+dwelling",
                    r"maximum\s+of\s+(\d+)\s+(?:total\s+)?(?:accessory|adus?)",
                ],
                2.0,
            )
        )
        max_gfa = _num(
            [
                r"(?:gross\s+floor\s+area|gfa|floor\s+area)[^.\n]{0,80}?(\d[\d,]*(?:\.\d+)?)\s*(?:square\s+feet|sq\.?\s*ft|sqft)",
                r"not\s+exceed\s+(\d{3,4}(?:,\d{3})?)\s*(?:square\s+feet|sq\.?\s*ft|sqft)",
            ],
            1000.0,
        )
        max_cov = _num(
            [
                r"(?:building|lot|structure|impervious)\s+coverage[^.\n]{0,80}?(\d{2}(?:\.\d+)?)\s*(?:percent|%)",
                r"not\s+exceed\s+(\d{2}(?:\.\d+)?)\s*(?:percent|%)",
            ],
            45.0,
        )
        base_h = _num(
            [
                r"(?:base\s+height|maximum\s+height|height\s+of)[^.\n]{0,60}?(\d{2}(?:\.\d+)?)\s*(?:feet|ft)",
            ],
            20.0,
        )
        pitch_bonus = _num(
            [
                r"up\s+to\s+(\d(?:\.\d+)?)\s*(?:feet|ft)\s+pitched\s+roof",
                r"\+(\d(?:\.\d+)?)\s*(?:feet|ft)\s+(?:roof[- ]pitch|pitched)",
            ],
            3.0,
        )
        front_sb = _num(
            [
                r"(\d{1,2}(?:\.\d+)?)\s*(?:-|\s)?(?:feet|ft|foot)\s+from\s+the\s+front",
                r"front\s+(?:yard\s+)?setback[^.\n]{0,40}?(\d{1,2}(?:\.\d+)?)\s*(?:feet|ft|foot)",
            ],
            20.0,
        )
        rear_sb = _num(
            [
                r"rear\s+(?:yard\s+)?setback[^.\n]{0,40}?(\d{1,2}(?:\.\d+)?)\s*(?:feet|ft|foot)",
                r"(\d{1,2}(?:\.\d+)?)\s*(?:-|\s)?(?:feet|ft|foot)\s+rear\s+(?:yard\s+)?setback",
            ],
            4.0,
        )
        side_sb = _num(
            [
                r"side\s+(?:yard\s+)?setback[^.\n]{0,40}?(\d{1,2}(?:\.\d+)?)\s*(?:feet|ft|foot)",
                r"(\d{1,2}(?:\.\d+)?)\s*(?:-|\s)?(?:feet|ft|foot)\s+(?:interior\s+)?side",
            ],
            4.0,
        )
        sep_ft = _num(
            [
                r"(?:building\s+separation|separated\s+from\s+the\s+primary)[^.\n]{0,60}?(\d{1,2}(?:\.\d+)?)\s*(?:feet|ft|foot)",
            ],
            6.0,
        )
        path_ft = _num(
            [
                r"(?:pedestrian|access)\s+path(?:way)?[^.\n]{0,50}?(\d(?:\.\d+)?)\s*(?:feet|ft|foot)",
            ],
            3.0,
        )
        parking = int(
            _num(
                [
                    r"(\d+)\s+off-street\s+(?:vehicle\s+|motor\s+vehicle\s+)?parking\s+spaces?\s+are\s+required",
                ],
                0.0,
            )
        )

        order = [
            "max_total_adus", "max_chargeable_gfa_sqft", "max_lot_coverage_pct",
            "max_base_height_ft", "pitched_roof_bonus_ft", "standard_front_setback_ft",
            "standard_rear_setback_ft", "min_side_setback_ft", "min_separation_ft",
            "min_path_width_ft", "min_parking_spaces_required",
        ]
        assert len(order) == len(used_default), "parameter order out of sync with _num calls"
        defaulted = [n for n, d in zip(order, used_default) if d]
        if zones_defaulted:
            defaulted.insert(0, "permitted_zones")

        return {
            "__defaulted__": defaulted,
            "permitted_zones": zones,
            "max_total_adus": max_adus,
            "max_chargeable_gfa_sqft": max_gfa,
            "max_lot_coverage_pct": max_cov,
            "max_base_height_ft": base_h,
            "pitched_roof_bonus_ft": pitch_bonus,
            "standard_front_setback_ft": front_sb,
            "standard_rear_setback_ft": rear_sb,
            "min_side_setback_ft": side_sb,
            "min_separation_ft": sep_ft,
            "min_path_width_ft": path_ft,
            "min_parking_spaces_required": parking,
        }

    def _best_section(
        self, sections: dict[str, CorpusSection], keywords: list[str]
    ) -> CorpusSection:
        best_sec = next(iter(sections.values()))
        best_score = -1
        for sec in sections.values():
            hay = f"{sec.section_id} {sec.title} {sec.body}".lower()
            score = sum(2 if kw in sec.title.lower() else (1 if kw in hay else 0) for kw in keywords)
            if score > best_score:
                best_score = score
                best_sec = sec
        return best_sec

    def _build_grounded_rules(
        self,
        sections: dict[str, CorpusSection],
        p: dict[str, Any],
        corpus_rel: str,
    ) -> list[CodeRule]:
        def mk(
            rule_id: str,
            cat: RuleCategory,
            title: str,
            desc: str,
            kws: list[str],
            params: dict[str, Any],
            sev: Severity = Severity.BLOCKING,
        ) -> CodeRule:
            sec = self._best_section(sections, kws)
            excerpt = sec.body[:280].strip()
            return CodeRule(
                rule_id=rule_id,
                category=cat,
                title=title,
                description=desc,
                section_id=sec.section_id,
                corpus_file=corpus_rel,
                excerpt=excerpt,
                severity=sev,
                parameters=params,
                exceptions=[],
                escalation_conditions=[],
            )

        return [
            mk(
                "COMP_REQUIRED_SHEETS",
                RuleCategory.COMPLETENESS,
                "Required Architectural Drawing Sheets",
                "Plan set must include SITE_PLAN, FLOOR_PLAN, and ELEVATIONS.",
                ["submittal", "site plan", "floor plan", "elevations"],
                {"required_sheets": ["SITE_PLAN", "FLOOR_PLAN", "ELEVATIONS"]},
            ),
            mk(
                "COMP_SITE_PLAN_ANNOTATIONS",
                RuleCategory.COMPLETENESS,
                "Site Plan Graphic Standards & Legibility",
                "Site plan must display North arrow, drawing scale, and legible dimensions.",
                ["north arrow", "scale", "submittal", "site plan"],
                {
                    "require_north_arrow": True,
                    "require_scale": True,
                    "require_lot_dimensions": True,
                    "min_confidence": 0.75,
                },
            ),
            mk(
                "COMP_APPLICANT_SIGNATURE",
                RuleCategory.COMPLETENESS,
                "Owner Signature & Form Consistency",
                "Application must be signed and consistent with architectural drawings.",
                ["signature", "owner", "submittal"],
                {
                    "require_signature": True,
                    "linear_discrepancy_threshold_ft": 0.5,
                    "area_discrepancy_threshold_pct": 2.0,
                },
            ),
            mk(
                "ELIG_ZONING_DISTRICT",
                RuleCategory.ELIGIBILITY,
                f"Permitted Zoning Districts ({', '.join(p['permitted_zones'])})",
                "Parcel must be in an eligible residential zoning district.",
                ["zone", "allowed", "permitted", "districts"],
                {
                    "permitted_zones": p["permitted_zones"],
                    "prohibited_zone_prefixes": ["IG", "IH", "HI", "LI", "MI"],
                },
            ),
            mk(
                "ELIG_MAX_ADU_COUNT",
                RuleCategory.ELIGIBILITY,
                f"Maximum ADUs per Lot ({p['max_total_adus']} Max)",
                "Total ADUs on lot cannot exceed statutory limit.",
                ["maximum", "allowed", "units", "lot"],
                {"max_total_adus": p["max_total_adus"]},
            ),
            mk(
                "AREA_MAX_GFA",
                RuleCategory.FLOOR_AREA,
                f"Maximum Detached ADU Floor Area ({p['max_chargeable_gfa_sqft']:.0f} sq ft)",
                "Chargeable ADU GFA must not exceed compiled ordinance cap.",
                ["floor area", "gfa", "square feet"],
                {
                    "max_chargeable_gfa_sqft": p["max_chargeable_gfa_sqft"],
                    "max_garage_exclusion_sqft": 0.0,
                    "max_bike_storage_exclusion_sqft": 0.0,
                },
            ),
            mk(
                "COV_MAX_LOT_COVERAGE",
                RuleCategory.LOT_COVERAGE,
                f"Maximum Lot Coverage ({p['max_lot_coverage_pct']:.1f}%)",
                "Combined structure coverage on lot cannot exceed compiled ordinance cap.",
                ["coverage", "percent", "floor area"],
                {"max_lot_coverage_pct": p["max_lot_coverage_pct"]},
            ),
            mk(
                "HEIGHT_MAX_LIMIT",
                RuleCategory.HEIGHT,
                f"Maximum Building Height ({p['max_base_height_ft']:.1f} ft Base)",
                "Detached ADU base and pitched ridge height limits.",
                ["height", "ridge", "roof", "pitch"],
                {
                    "max_base_height_ft": p["max_base_height_ft"],
                    "min_pitch_for_bonus_rise_per_12": 4.0,
                    "pitched_roof_bonus_ft": p["pitched_roof_bonus_ft"],
                },
            ),
            mk(
                "SETBACK_FRONT",
                RuleCategory.SETBACKS,
                f"Front Yard Setback ({p['standard_front_setback_ft']:.1f} ft)",
                "Minimum front yard setback from front lot line.",
                ["front", "setback", "setbacks"],
                {
                    "standard_front_setback_ft": p["standard_front_setback_ft"],
                    "three_plus_units_front_setback_ft": p["standard_front_setback_ft"],
                    "unit_threshold_for_reduction": 99,
                },
            ),
            mk(
                "SETBACK_REAR",
                RuleCategory.SETBACKS,
                f"Rear Yard Setback ({p['standard_rear_setback_ft']:.1f} ft / 0 ft Alley)",
                "Minimum rear yard setback (0.0 ft if abutting public alley).",
                ["rear", "alley", "setback", "setbacks"],
                {
                    "standard_rear_setback_ft": p["standard_rear_setback_ft"],
                    "alley_rear_setback_ft": 0.0,
                },
            ),
            mk(
                "SETBACK_SIDE_MIN",
                RuleCategory.SETBACKS,
                f"Interior Side Yard Setback ({p['min_side_setback_ft']:.1f} ft)",
                "Minimum interior side yard setback.",
                ["side", "setback", "setbacks"],
                {"min_side_setback_ft": p["min_side_setback_ft"]},
            ),
            mk(
                "SETBACK_BUILDING_SEPARATION",
                RuleCategory.SETBACKS,
                f"Minimum Separation from Primary Structure ({p['min_separation_ft']:.1f} ft)",
                "Minimum clear horizontal building separation.",
                ["separation", "primary", "setbacks"],
                {"min_separation_ft": p["min_separation_ft"]},
            ),
            mk(
                "ACCESS_PEDESTRIAN_PATH",
                RuleCategory.SITE_ACCESS,
                f"Exterior Pedestrian / Fire Access Path ({p['min_path_width_ft']:.1f} ft)",
                "Continuous unobstructed exterior pathway from street to ADU entry.",
                ["pedestrian", "access", "path", "fire"],
                {"min_path_width_ft": p["min_path_width_ft"]},
            ),
            mk(
                "PARKING_OFF_STREET",
                RuleCategory.PARKING,
                f"Off-Street Parking Requirement ({p['min_parking_spaces_required']} Spaces)",
                "Minimum off-street vehicle parking spaces required.",
                ["parking", "off-street", "spaces"],
                {"min_parking_spaces_required": p["min_parking_spaces_required"]},
                sev=Severity.INFO,
            ),
            mk(
                "ESC_CONVERSION_WAIVER",
                RuleCategory.OVERLAY_DISCRETIONARY,
                "Existing Garage / Accessory Conversion Verification",
                "Conversions of existing structures escalate for prior permit verification.",
                ["conversion", "garage", "nonconforming", "overlays"],
                {},
                sev=Severity.WARNING,
            ),
            mk(
                "ESC_CRITICAL_AREAS_TREES",
                RuleCategory.OVERLAY_DISCRETIONARY,
                "Environmental Zones & Protected / Heritage Trees",
                "Environmental overlays and protected tree conflicts escalate to specialist review.",
                ["environmental", "tree", "overlays"],
                {},
                sev=Severity.WARNING,
            ),
            mk(
                "ESC_HISTORIC_SHORELINE_OVERLAY",
                RuleCategory.OVERLAY_DISCRETIONARY,
                "Historic Landmark & Greenway / Floodplain Overlays",
                "Historic district and shoreline/floodplain overlays escalate to planner review.",
                ["historic", "landmark", "greenway", "overlays"],
                {},
                sev=Severity.WARNING,
            ),
        ]
