# Seattle SDCI Tip 312 & SMC Chapter 23.44 — Residential Decks

**Jurisdiction:** City of Seattle, WA  
**Authority:** SDCI Tip 312 (*Decks, Fences and Arbors for Single Family Homes*), Seattle Municipal Code Chapter 23.44, and Seattle Residential Code (SRC) R105.2  

---

## [SECTION: SDCI Tip 312 §1.1] Required Architectural Drawing Sheets for Residential Decks
A complete permit submittal package for a residential deck requiring a permit must include, at minimum:
1. **Site Plan (`SITE_PLAN`):** Scaled site plan showing parcel boundaries, existing structures, deck footprint, and distances to front, side, and rear lot lines.
2. **Exterior Elevations / Deck Section (`ELEVATIONS`):** Dimensioned deck elevation or section showing maximum height of the walking surface above existing/finished grade, guardrail height, and baluster spacing.
Submittals missing either `SITE_PLAN` or `ELEVATIONS` fail intake completeness (`MISSING_INFO`).

## [SECTION: SDCI Tip 312 §1.2] Application Authorization & Document Consistency
The residential deck permit application must be signed by the property owner or authorized agent (`applicant_signed == True`). Where a material discrepancy exists between self-reported form values and architectural drawings (`> 0.5 ft` linear or `> 2.0%` area), the application must be escalated (`ESCALATE`) for human Plan Examiner verification.

## [SECTION: SRC R105.2 & SDCI Tip 312 §2.1] 18-Inch Building Permit & Yard Setback Exemption
Under `SRC R105.2` and `SDCI Tip 312`, an uncovered residential deck whose walking surface is **18.0 inches or less** above existing or finished grade (whichever is lower) is generally exempt from a building permit and may extend into required yards, **provided** it is not a roof deck and is not located within an Environmentally Critical Area (ECA). Any deck exceeding **18.0 inches** above grade requires a construction permit and must satisfy standard yard setbacks.

## [SECTION: SMC 23.44.010.A & SDCI Tip 312 §2.2] 36-Inch Lot Coverage Threshold (50% Cap)
In Neighborhood Residential (`NR`, `NR1`, `NR2`, `NR3`) and `RSL` zones, total combined lot coverage of all structures cannot exceed **50.0%** of total lot area:
1. **Uncovered Decks <= 36.0 Inches Above Grade:** Excluded from lot coverage calculations (unless covered by a roof/canopy).
2. **Decks > 36.0 Inches Above Grade (or Covered Decks):** Full deck area (`proposed_deck_area_sqft`) counts toward the 50.0% maximum lot coverage limit.

## [SECTION: SMC 23.44.014.A & SDCI Tip 312 §3.1] Residential Deck Front Yard Setback
Any residential deck exceeding **18.0 inches** above grade shall not project into the required **15.0-foot** front yard setback (`front_setback_ft >= 15.0`). Uncovered decks `<= 18.0 inches` above grade are exempt from front yard setback restrictions.

## [SECTION: SMC 23.44.014.B & SDCI Tip 312 §3.2] Residential Deck Rear Yard Setback & Alley Exception
Any residential deck exceeding **18.0 inches** above grade must maintain at least a **5.0-foot** rear yard setback (`rear_setback_ft >= 5.0`), except that **0.0 feet** is required where the rear lot line abuts a dedicated public alley (`abuts_alley == True`). Uncovered decks `<= 18.0 inches` above grade are exempt.

## [SECTION: SMC 23.44.014.C & SDCI Tip 312 §3.3] Residential Deck Side Yard Setback
Any residential deck exceeding **18.0 inches** above grade must maintain at least a **5.0-foot** interior side yard setback (`side_setback_min_ft >= 5.0`). Uncovered decks `<= 18.0 inches` above grade are exempt.
