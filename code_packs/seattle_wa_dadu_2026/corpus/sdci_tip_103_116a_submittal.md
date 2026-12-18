# SDCI Tip 103 & Tip 116A — Submittal Completeness Standards for Detached ADUs

**Jurisdiction:** City of Seattle, WA — Seattle Department of Construction and Inspections (SDCI)  

---

## [SECTION: SDCI Tip 103 §1.1] Required Architectural Drawing Sheets
A complete building permit plan set for new construction or conversion of a Detached Accessory Dwelling Unit must include, at minimum, the following distinct architectural sheets:
1. **Site Plan (`SITE_PLAN`):** Scaled site plan showing full parcel boundaries, existing and proposed structures, and yard setbacks.
2. **Floor Plans (`FLOOR_PLAN`):** Dimensioned floor plan(s) for all stories of the proposed DADU showing room uses and gross floor area breakdown.
3. **Exterior Elevations (`ELEVATIONS`):** Dimensioned exterior building elevations showing existing/finished grade, base/eave height, ridge height, and roof pitch.
Applications missing any of `SITE_PLAN`, `FLOOR_PLAN`, or `ELEVATIONS` fail intake completeness (`MISSING_INFO`).

## [SECTION: SDCI Tip 103 §2.1] Mandatory Site Plan Annotations & Legibility
Every submitted `SITE_PLAN` sheet must legibly display:
1. **North Arrow** indicating true or project north;
2. **Drawing Scale** (e.g., `1" = 10'-0"` or `1/8" = 1'-0"` with graphic scale bar);
3. **Property Lines & Lot Dimensions** enclosing the entire legal parcel along with Parcel ID (APN) and street address; and
4. **Legible Dimension Callouts** for all required setbacks, building separation, and footprints.
If a scanned plan sheet is blurred, low-resolution, or illegible such that required dimensions cannot be read with high confidence (`confidence < 0.75`), the reviewer or automated screener must flag `ESCALATE` or `MISSING_INFO` rather than guessing dimensions from pixel scaling.

## [SECTION: SDCI Tip 116A §1.2] Application Authorization & Document Consistency
1. **Owner / Applicant Signature:** The permit application intake form must be signed (`applicant_signed == True`) by the legal property owner or an authorized agent with a signed Letter of Authorization. Unsigned applications fail intake completeness (`FAIL` / `MISSING_INFO`).
2. **Consistency Across Submittal Documents:** Project figures declared on the permit application form (height, floor area, setbacks, lot size) must match the architectural plan drawings. Where a material discrepancy exists between the application form and the architectural drawings (exceeding `0.5 ft` on linear dimensions or `2.0%` on area figures), the discrepancy must be flagged for human verification (`ESCALATE`).
