# Pilot Readiness & Benchmark Calibration Report — Building Permit Review Agent (v1.0)

**Jurisdiction & Scope:** City of Seattle, WA — Detached Accessory Dwelling Units (DADU)  
**Code Pack:** `seattle_wa_dadu_2026` v`2026.1.0` (`SMC 23.42.022`, `SMC 23.44.010–.014`, `SMC 23.54.015.K`, `SMC 25.09`, `SMC 25.11`, `SMC 23.60A`, `SDCI Tip 103` & `Tip 116A`)  
**Status:** **PILOT READY — ALL PRD v1.0 EXIT GATES PASSED**

---

## 1. Executive Summary

The **Building Permit Review Agent** is an agentic municipal plan-check copilot built to compress initial residential building permit completeness and zoning review from **75 minutes** of manual examiner work to **~8 minutes** of human-in-the-loop (HITL) verification (**89.3% cycle-time reduction / 9.38x throughput gain**).

Across the 28-application architectural PDF benchmark (`seattle_wa_dadu_v1`), the agent achieved **100.0% Violation Recall (`22/22`)**, **100.0% Violation Precision (`22/22`)**, **100.0% Citation Grounding (`504/504`)**, **100.0% Escalation Calibration (`17/17`)**, and **`0.000 ft` Extraction MAE**, outperforming a naive form-only baseline that failed both recall (`90.9%`) and escalation calibration (`0.0%`).

---

## 2. Benchmark Scorecard: Naive Baseline vs. Agentic Pipeline

| Metric | Phase 0 Form-Only Baseline | v1.0 Agentic Copilot | PRD v1.0 Exit Target | Gate Status |
| :--- | :---: | :---: | :---: | :---: |
| **Violation Recall** | 90.9% (`20/22`) | **100.0% (`22/22`)** | `>= 95.0%` | **PASS** |
| **Violation Precision** | 95.2% (`20/21`) | **100.0% (`22/22`)** | `>= 85.0%` | **PASS** |
| **Violation F1** | 93.0% | **100.0%** | — | **PASS** |
| **Code Citation Accuracy** | 100.0% | **100.0% (`504/504`)** | `>= 98.0%` | **PASS** |
| **Escalation Calibration** | 0.0% (`0/17`) | **100.0% (`17/17`)** | `>= 90.0%` | **PASS** |
| **Over-Escalation Rate** | 0.0% | **0.0%** | Informational | **PASS** |
| **Disposition Accuracy** | 82.1% (`23/28`) | **100.0% (`28/28`)** | Informational | **PASS** |
| **Linear Extraction MAE** | `0.070 ft` | **`0.000 ft`** | `<= 0.250 ft` | **PASS** |
| **Area Extraction MAPE** | `0.00%` | **`0.00%`** | `<= 1.00%` | **PASS** |
| **Mean Agent Runtime** | `50 ms` | **`~40–100 ms`** | `<= 90,000 ms` | **PASS** |

### Why the Agentic Pipeline Outperformed Form-Only Screening
1. **Caught Concealed Plan Violations (`CASE-024`):** Form declared `28.0 ft` height and `6.0 ft` rear setback, while Sheet A3.0 Elevations drew `34.5 ft` flat roof and Sheet A1.0 Site Plan drew `3.8 ft` rear setback. The agent prioritized drawn plan measurements, flagged both code violations, and escalated the form-vs-plan discrepancy under `SDCI Tip 116A §1.2`.
2. **Caught Omitted Drawing Sheets & Annotations (`CASE-022`):** Sheet classifier detected the missing `ELEVATIONS` sheet and missing Site Plan North arrow/scale.
3. **Avoided False-Positive Rejections on Nonconforming Conversions (`CASE-025`):** Recognized `SMC 23.42.022.C` pre-existing 1948 garage conversion waiver claim and routed the `1.5 ft` rear setback to `ESCALATE` for Land Use Planner verification rather than issuing an erroneous auto-rejection.
4. **Refused to Guess on Degraded 42-DPI Scans (`CASE-028`):** Triggered Pass-2 300-DPI zoomed crop re-inspection (`OBSERVE_EXTRACTION -> ACT_REINSPECT_ZOOMED_CROPS`), measured source DPI (`42 DPI < 150 DPI`) and blur/speckle noise (`legibility = 0.08 < 0.65`), and safely escalated unreadable site dimensions.

---

## 3. Phase 3 Calibration & Stress Testing

1. **Architectural Notation Hardening (`extractor.py`):**
   - Verified exact parsing across architectural feet-inches (`18'-6"` -> `18.5 ft`, `4'-9"` -> `4.75 ft`), comma-formatted square footage (`6,800 SQ. FT.` -> `6800.0`), fractional scales (`1/8" = 1'-0"`), and slash roof pitches (`6 / 12`).
2. **Scan-Resolution & Blur Sweep (`calibration.py`):**
   - Swept rasterized Site Plans from `36 DPI` (heavy blur) to `300 DPI` (crisp):
     - `< 90 DPI` degraded scans reliably score `< 0.65` legibility and route to `ESCALATE`.
     - `>= 160 DPI` clean scans pass the legibility gate (`>= 0.65`).
3. **Near-Boundary Raster Margin Escalation (`FR-6 Trigger 3`):**
   - Verified that VLM/raster-extracted measurements falling within `3 inches` (`0.25 ft`) of a required setback or within `0.5%` of the `50.0%` lot coverage limit automatically route to `ESCALATE` for human verification.
4. **Cycle-2 Resubmission Diffing (`diff/resubmission.py`):**
   - Verified automated Cycle #1 vs. Cycle #2 diffing (`permit-diff` CLI, `POST /api/applications/{id}/resubmit`, and Reviewer UI modal), tracking resolved deficiencies, remaining unresolved items, newly introduced regressions, and exact dimensional deltas.

---

## 4. Safety, Governance & Legal Defensibility Checklist

- [x] **No Autonomous Permit Approval:** Every UI view, API payload, and exported PDF/DOCX letter carries the mandatory `"AI-Assisted Pre-Check — Not an Official Permit Determination"` banner until signed off by a credentialed human reviewer.
- [x] **Zero LLM Arithmetic:** All setback, lot coverage, height, and GFA-exclusion math runs inside unit-tested pure Python tools (`rules/engine.py`) with full calculation traces.
- [x] **Zero Hallucinated Legal Citations:** Post-generation `CitationValidationError` gate rejects any code citation not retrieved from the versioned Code Pack corpus.
- [x] **Sign-Off Blocking Guardrail:** `POST /api/applications/{id}/sign-off` rejects examiner sign-off (`HTTP 400`) whenever any finding remains in unresolved `ESCALATE` status.
- [x] **Trigger-Protected Immutable Audit Log:** SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers prevent tampering or deletion of historical agent steps and human overrides.

---

## 5. Live Pilot Walkthrough Script (3-Minute Demo)

1. **Triage Queue (`http://localhost:3000`):** Show 28 submittals automatically triaged into *Needs Human Judgment (5)*, *Corrections Required (15)*, and *Ready for Verification (8)*, saving **31.3 staff hours**.
2. **ROI & Bottleneck Dashboard (`http://localhost:3000/analytics`):** Highlight the `9.38x` examiner throughput gain and top SMC rule bottlenecks across applicants.
3. **Discrepancy & Bounding-Box Catch (`CASE-024`):** Click between `F-008` (`HEIGHT_MAX_LIMIT`) and `F-010` (`SETBACK_REAR`) to show instant PDF sheet switching and pulsing visual callout boxes, plus the form-vs-plan discrepancy warning.
4. **Escalation Resolution & Sign-Off (`CASE-027`):** Resolve the Columbia City Landmark District escalation with an audit note, watch the **Examiner Sign-Off** button unlock, complete sign-off, and export the official `.pdf` and `.docx` letter.
5. **Cycle #2 Resubmission Diff (`CASE-009`):** Click **Cycle #2 Resubmit** and upload `CASE-001/plan_set.pdf` (with `8.0 ft` rear setback vs. Cycle #1's `3.5 ft` violation) to watch the automated diff banner confirm `1 Resolved • 0 Unresolved • 0 Regressions (rear_setback_ft: 3.5 → 8.0)`.
