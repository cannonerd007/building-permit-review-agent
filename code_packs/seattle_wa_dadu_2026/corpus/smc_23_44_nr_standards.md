# Seattle Municipal Code — Chapter 23.44: Neighborhood Residential (NR) Development Standards

**Jurisdiction:** City of Seattle, WA  
**Title:** Title 23 — Land Use Code  
**Chapter:** Chapter 23.44 — Neighborhood Residential (`NR1`, `NR2`, `NR3`)  

---

## [SECTION: SMC 23.44.010.A] Lot Coverage Limits in Neighborhood Residential Zones
In Neighborhood Residential zones (`NR1`, `NR2`, and `NR3`), the combined footprint of all principal and accessory structures on a lot (including the existing principal residence, detached garages/sheds, and proposed Detached Accessory Dwelling Units) shall not exceed **50.0 percent (50%)** of the total lot area.
- **Formula:** `lot_coverage_pct = ((existing_house_footprint_sqft + existing_other_structures_footprint_sqft + proposed_dadu_footprint_sqft) / lot_area_sqft) * 100`
- Uncovered decks less than 36 inches above existing grade and roof eaves projecting 18 inches or less do not count toward lot coverage.

## [SECTION: SMC 23.44.012.A] Structure Height Limits and Pitched Roof Allowance
In `NR1`, `NR2`, and `NR3` zones, Detached Accessory Dwelling Units are subject to the following height limits measured from average existing or finished grade (whichever is lower):
1. **Maximum Base Structure Height:** **32.0 feet** for flat roofs, mansard roofs, or pitched roofs with a slope of less than `4:12` (4 inches of vertical rise per 12 inches of horizontal run), and for the eave/top-plate base height of pitched-roof structures.
2. **Pitched Roof Ridge Allowance:** Where all parts of the roof above 32.0 feet are pitched at a rate of not less than **`4:12`** (`roof_pitch_rise_per_12 >= 4.0`), the ridge of the roof may extend up to **37.0 feet** (`32.0 ft + 5.0 ft` bonus), provided the base wall/eave height does not exceed **32.0 feet**.
3. **Sloped-Lot Grade Interpolation:** On steeply sloped or terraced parcels where average grade calculation relies on non-rectangular grade interpolation or retaining-wall adjustments, height measurement must be escalated for manual surveyor/examiner verification (`ESCALATE`).

## [SECTION: SMC 23.44.014.A] Front Yard Setback Requirements
No principal structure or Detached Accessory Dwelling Unit shall be located closer to the front lot line than the required front yard setback:
1. **Standard Front Setback:** **15.0 feet** minimum on lots containing 1 or 2 total dwelling units (e.g., 1 principal house + 1 DADU).
2. **Three-or-More Dwelling Unit Reduction:** **10.0 feet** minimum on lots containing **3 or more** total dwelling units (e.g., 1 principal house + 1 existing ADU + 1 proposed DADU, where `1 + existing_adu_count + 1 >= 3`).

## [SECTION: SMC 23.44.014.B] Rear Yard Setback and Alley Exception
Detached Accessory Dwelling Units located in Neighborhood Residential zones must satisfy the following rear yard setback measured horizontally from the rear property line to the closest exterior building wall:
1. **Standard Rear Setback:** **5.0 feet** minimum where the rear lot line abuts another residential or non-alley parcel.
2. **Public Alley Exception:** **0.0 feet** minimum rear setback where the rear lot line directly abuts a dedicated public alley (`abuts_alley == True`).

## [SECTION: SMC 23.44.014.C.1] Minimum Side Yard Setback (Point Clearance)
Along interior side property lines in `NR1`, `NR2`, and `NR3` zones, no portion of a Detached Accessory Dwelling Unit wall shall be located closer than **3.0 feet** (`side_setback_min_ft >= 3.0`) to any side lot line at its narrowest point.

## [SECTION: SMC 23.44.014.C.2] Average Side Yard Setback
Along interior side property lines in `NR1`, `NR2`, and `NR3` zones, a Detached Accessory Dwelling Unit shall maintain an average side yard setback of at least **5.0 feet** (`side_setback_avg_ft >= 5.0`), even where localized projections step as close as the 3.0-foot absolute minimum under `SMC 23.44.014.C.1`.

## [SECTION: SMC 23.44.014.D] Minimum Separation Between Principal and Accessory Buildings
A Detached Accessory Dwelling Unit shall maintain a minimum unobstructed horizontal separation of **5.0 feet** (`building_separation_ft >= 5.0`) between its exterior walls and the exterior walls of the principal residential structure (and any other habitable building on the lot), unless constructed as an attached ADU meeting fire-separation requirements under the Seattle Residential Code.
