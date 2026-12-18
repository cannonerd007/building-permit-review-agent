# Product Requirements Document (PRD): Building Permit Review Agent

**Version:** 1.0  
**Status:** Draft  
**Target Domain:** GovTech / Municipal Plan Review (YC W27 RFS: *AI for City Hall*)  
**Scope (v1.0):** Single-Jurisdiction, Single-Permit-Type Automated Plan-Check & Zoning Review Copilot

---

## 1. Executive Summary & Product Vision

### 1.1 Problem Statement
Obtaining a residential building permit in the United States frequently takes longer than the physical construction itself. Municipal planning and building departments are chronically understaffed and rely on manual, error-prone workflows: plan examiners visually inspect multi-page PDF architectural drawings, cross-reference dense municipal zoning and building codes, manually calculate setbacks and lot coverage, and draft itemized correction letters. Because 30%–50% of initial permit submissions contain basic omissions or code violations, applications routinely cycle through 2–4 rounds of review, creating months of backlog.

### 1.2 Product Vision
Build an **agentic Building Permit Review Copilot** that ingests permit application forms and architectural plan sets (PDFs), extracts structured dimensional and site facts, verifies compliance against municipal zoning and building codes using deterministic calculation tools, drafts citation-backed correction letters, and escalates ambiguous or low-confidence items to human plan examiners.

### 1.3 Core Positioning & Non-Goals
* **Positioning:** *Plan-Check Copilot & Pre-Screening Engine — never an autonomous approver.* Every output is a structured recommendation with page-level visual provenance and exact municipal code citations, requiring human sign-off before issuance.
* **v1.0 Non-Goals:**
  * Autonomous permit approval or stamp issuance.
  * Structural engineering analysis (beam sizing, seismic/wind load calculations, foundation engineering).
  * MEP (mechanical, electrical, plumbing) or energy-code (e.g., Title 24) compliance.
  * Multi-jurisdiction support or live CAD (`.dwg`/`.rvt`) ingestion in v1.0 (PDF plan sets only).
  * Direct integration with legacy permitting ERPs (e.g., Accela, Tyler EnerGov) in v1.0 (standalone web app + API first).

---

## 2. Target Users & Personas

| Persona | Role | Primary Pain Points | Primary Value from Agent |
| :--- | :--- | :--- | :--- |
| **Primary: Municipal Plan Examiner / Permit Technician** | Reviews incoming residential applications for completeness and zoning compliance. | Repetitive manual measurement checks, hunting through code sections, writing boilerplate correction letters. | Cuts initial screening time from 45–90 min to < 10 min; pre-drafts cited correction letters; surfaces only high-judgment edge cases. |
| **Secondary: Architect / Homeowner / Permit Expediter** *(GTM wedge)* | Prepares and submits permit packages to City Hall. | Unpredictable rejections and multi-week delays over minor oversights (missing setback callout, 6-inch height overage). | Instant pre-submission "mock plan check" to catch fixable violations before entering the city queue. |
| **Admin: Planning Supervisor / Code Maintainer** | Oversees review quality, SLAs, and municipal code updates. | Inconsistent reviews across examiners; hard to track bottleneck causes and SLA performance. | Standardized audit trails, code-version control, and (post-v1) throughput/time-saved analytics. |

---

## 3. Scope & Jurisdiction Strategy (v1.0)

To avoid the "boiling the ocean" trap of municipal codes (which vary wildly across 19,000+ US municipalities), v1.0 will strictly target **one jurisdiction** and **one narrow residential permit type**.

### 3.1 Recommended v1.0 Target
* **Permit Type:** **Detached Accessory Dwelling Unit (DADU / ADU)** *(Alternative fast-track option: **Residential Deck** — fewer rules, faster to prototype, slightly less rich for demonstrating complex zoning math).*
* **Reference Jurisdiction:** **City of Seattle, WA** (Seattle Municipal Code Title 23 & SDCI Tip 116A / Tip 312) **or** **City of San Jose, CA** (San Jose ADU Universal Checklist & Municipal Code Title 20).
  * *Why these cities:* Both publish exceptionally clear, machine-readable zoning codes, dimensional tables, and public sample site plans/checklists online.
* **Architectural Requirement:** All jurisdiction-specific rules must be isolated in a pluggable **Code Pack** (text corpus + structured rule definitions) so new cities or permit types can be added without modifying core agent logic.

### 3.2 In-Scope Compliance Checks (v1.0 — Detached ADU)
1. **Application Completeness:** Required sheets present (Site Plan, Floor Plan, Elevations), North arrow, scale bar, property lines, parcel ID/address, zoning designation, applicant signature.
2. **Lot Eligibility:** Minimum lot area, minimum lot width/depth, permitted zone (e.g., NR1/NR2/NR3 or R-1).
3. **Dimensional & Setback Checks:** Front, rear, and side-yard setbacks; minimum separation distance between primary dwelling and ADU.
4. **Height Limits:** Maximum ridge height and eave/base height (accounting for roof pitch rules if applicable).
5. **Area & Coverage Limits:** Maximum ADU gross floor area (GFA), maximum lot coverage percentage (primary structure + ADU + accessory structures vs. total lot area), Floor Area Ratio (FAR) if applicable.
6. **Site & Access Rules:** Off-street parking requirement (or transit-proximity exemption), pedestrian access path width, maximum number of ADUs per lot.

---

## 4. Core User Workflows

### 4.1 End-to-End Agentic Review Pipeline

```mermaid
flowchart TD
    A["Applicant / Examiner Uploads Package\n(Application Form + PDF Plan Set)"] --> B["Stage 1: Intake & Document Classification\n(Identify sheets: Site Plan, Floor Plan, Elevations)"]
    B --> C["Stage 2: Hybrid Fact Extraction\n(Vector PDF text + High-res VLM tiled crops)"]
    C --> D{"Extraction Confidence\n& Completeness Check"}
    D -- "Low confidence / Ambiguous crop" --> E["Re-inspect: Zoomed High-DPI Crop\n(Targeted VLM re-read)"]
    E --> D
    D -- "Still illegible / Missing" --> F["Flag MISSING_INFO or ESCALATE"]
    D -- "Structured Facts Ready" --> G["Stage 3: Code Retrieval (Hybrid RAG)\n(Fetch applicable SMC sections + structured rules)"]
    G --> H["Stage 4: Deterministic Compliance Engine\n(Python math/geometry verifier — zero LLM math)"]
    H --> I{"Rule Verdict"}
    I -- "PASS" --> J["Record Compliant Finding + Citation"]
    I -- "FAIL" --> K["Record Violation + Code Section + Sheet Ref"]
    I -- "AMBIGUOUS / OVERLAY" --> F
    J & K & F --> L["Stage 5: Correction Letter Draft\n& Reviewer Triage Queue"]
    L --> M["Human Plan Examiner Review\n(Approve / Edit / Override / Resolve Escalations)"]
    M --> N["Finalized Review Report &\nApplicant Correction Letter"]
```

### 4.2 Reviewer Workflow (Human-in-the-Loop)
1. **Upload:** Examiner (or applicant) uploads a permit application form (PDF/JSON) and architectural plan set (PDF).
2. **Automated Triage:** Agent executes the Plan-Act-Observe loop (target: < 90 seconds per application) and classifies the application into one of three queues:
   * *Ready for Quick Verification* (all automated checks passed, zero escalations).
   * *Corrections Required* (clear code violations detected, draft correction letter ready).
   * *Needs Human Judgment* (one or more escalated ambiguities or illegible plan items).
3. **Side-by-Side Review:** Examiner opens the application in a split-screen UI:
   * **Left Pane:** Interactive PDF plan viewer that auto-jumps and highlights the exact bounding box/sheet referenced by a finding.
   * **Right Pane:** Checklist of findings grouped by status (`ESCALATE`, `FAIL`, `MISSING_INFO`, `PASS`), each showing extracted value, code limit, deterministic calculation, and verbatim code citation.
4. **Action & Sign-Off:** Examiner resolves escalations, accepts/edits/dismisses findings, reviews the auto-drafted correction letter, and exports/sends the finalized letter. Every edit is logged for auditability and future model evaluation.

---

## 5. Functional Requirements

### FR-1: Application Intake & Sheet Classification
* Accept multi-page PDF plan sets (up to 50 MB, 1–30 pages) and a structured or PDF application form.
* Automatically classify each PDF page (`SITE_PLAN`, `FLOOR_PLAN`, `ELEVATIONS`, `COVER_SHEET`, `DETAILS`, `APPLICATION_FORM`, `OTHER`).
* Extract metadata: parcel ID (APN), site address, zoning district, applicant name, and project scope.

### FR-2: Hybrid Multimodal Fact Extraction
* **Two-tier extraction pipeline** to prevent VLM hallucination on dense CAD drawings:
  1. **Vector/Text Layer Extraction (`PyMuPDF` / `pdfplumber`):** Extract exact text annotations, title blocks, dimension strings, and schedules directly when the PDF is vector-generated.
  2. **Tiled Vision-Language Model (VLM) Extraction:** Render plan pages at high DPI (e.g., 200–300 DPI), detect regions of interest (site boundary, dimension callouts, elevation heights, legend/summary tables), and run targeted VLM extraction on zoomed crops.
* **Cross-Validation:** Reconcile values stated in the Application Form against values drawn on the Site Plan / Elevations. Flag discrepancies automatically (e.g., form says `height = 18 ft`, elevation drawing says `21.5 ft`).
* **Provenance & Confidence:** Every extracted fact MUST include `source_page`, `bounding_box` (normalized coordinates), `raw_text_or_observation`, and `confidence` (`0.0–1.0`).

### FR-3: Municipal Code Knowledge Base & Hybrid RAG
* Ingest official municipal code sections, dimensional tables, and official city tip sheets into a versioned knowledge base.
* **Hierarchical Chunking:** Preserve exact legal hierarchy (`Title > Chapter > Section > Subsection`, e.g., `SMC 23.44.041.B.2`) and effective date.
* **Hybrid Retrieval:** Combine dense vector search + BM25 lexical search + metadata filtering (by `jurisdiction`, `zone`, `permit_type`).
* **Strict Grounding:** The agent may ONLY cite code sections retrieved from the verified corpus in the current session. Any citation not matching an indexed section ID is rejected by a post-generation validator.

### FR-4: Deterministic Compliance & Geometry Engine
* **Rule:** The LLM must **never** perform arithmetic comparisons or area/percentage calculations in free-form text.
* Provide dedicated Python tool functions callable by the agent:
  * `check_setback(actual_ft, required_ft, side, exception_applies)`
  * `calc_lot_coverage(footprints_sqft: list[float], lot_area_sqft: float, max_pct: float)`
  * `calc_far(total_gfa_sqft: float, lot_area_sqft: float, max_far: float)`
  * `check_height(measured_height_ft: float, max_height_ft: float, roof_pitch_bonus_ft: float)`
  * `check_area_limit(adu_gfa_sqft: float, max_gfa_sqft: float)`
  * `check_completeness(detected_sheets: list[str], required_sheets: list[str], extracted_fields: dict)`
* Every tool returns a structured deterministic trace (`inputs`, `formula`, `computed_value`, `threshold`, `margin`, `verdict`).

### FR-5: Agentic Plan-Act-Observe Orchestrator
* Implement an explicit stateful agent loop (e.g., LangGraph or custom Python state machine) with bounded max steps (to cap latency and token cost):
  1. **Plan:** Given permit type and zone, generate the checklist of required code checks.
  2. **Act:** Call extraction tools, code retrieval tools, and deterministic math tools.
  3. **Observe & Revise:** If a required dimension is missing or extraction confidence < `0.80`, issue a targeted re-inspection tool call (zoomed crop on the relevant sheet) before giving up and marking `MISSING_INFO` or `ESCALATE`.
  4. **Synthesize:** Compile structured findings and draft the correction letter.

### FR-6: Uncertainty & Escalation Policy
The agent MUST output `ESCALATE` (never guess) when any of the following triggers fire:
1. **Low Extraction Confidence:** Fact confidence remains < `0.75` after targeted zoomed re-inspection.
2. **Form vs. Plan Conflict:** Material discrepancy between application form and drawings (e.g., > 0.5 ft or > 2% area difference).
3. **Boundary / Near-Miss Margin:** A measurement is within a narrow tolerance band of the legal limit (e.g., within 3 inches of a setback or 0.5% of max lot coverage) *and* extraction came from raster OCR rather than vector text.
4. **Special Overlays / Discretionary Triggers:** Presence of keywords/flags indicating Environmentally Critical Areas (ECA), floodplains, historic districts, shoreline overlays, tree-protection zones, or requested variances.
5. **Ambiguous Code Interpretation:** Multiple conflicting or conditional code subsections apply (e.g., sloped-lot average grade height calculation requiring topographic interpolation).

### FR-7: Correction Letter Generator
* Automatically draft a clear, professional, municipal-standard **Plan Review Correction Letter** containing:
  * Header (Application ID, Parcel/Address, Zone, Review Cycle #, Date).
  * Executive Summary (Total deficiencies, incomplete items, and status).
  * Numbered Correction Items grouped by category (Completeness, Zoning/Dimensional, Site/Access), each with:
    * **Issue Description** (plain English).
    * **Code Citation** (exact section number + brief quote/requirement).
    * **Plan Reference** (e.g., *"Sheet A1.0 — Site Plan, Rear Property Line"*).
    * **Required Corrective Action** (specific, actionable instruction for resubmission).
* Exclude internal `ESCALATE` notes from the applicant-facing letter until a human reviewer resolves them and opts to include them.
* Exportable as Markdown, PDF, and DOCX.

### FR-8: Reviewer Dashboard & Audit Trail
* **Application Queue:** List of submitted applications with status badges, violation count, escalation count, and review time.
* **Split-Screen Review View:** PDF plan viewer with bounding-box overlays alongside the interactive findings checklist and editable correction letter.
* **Immutable Audit Log:** Persist every agent step, tool input/output, retrieved code chunks, prompt/model version, and human override with timestamps for legal defensibility.

---

## 6. Data Models & Schemas

### 6.1 Extracted Plan Facts (`ExtractedPlanFacts`)
```json
{
  "application_id": "PERMIT-2026-0042",
  "jurisdiction": "seattle_wa",
  "permit_type": "detached_adu",
  "zoning_district": "NR3",
  "facts": {
    "lot_area_sqft": {
      "value": 5200.0,
      "unit": "sqft",
      "source_doc": "site_plan.pdf",
      "source_page": 2,
      "bbox": [0.12, 0.78, 0.28, 0.82],
      "extraction_method": "vector_text",
      "confidence": 0.98
    },
    "rear_setback_ft": {
      "value": 4.0,
      "unit": "ft",
      "source_doc": "site_plan.pdf",
      "source_page": 2,
      "bbox": [0.45, 0.15, 0.52, 0.21],
      "extraction_method": "vlm_cropped",
      "confidence": 0.89
    },
    "adu_height_ft": {
      "value": 19.5,
      "unit": "ft",
      "source_doc": "elevations.pdf",
      "source_page": 4,
      "bbox": [0.60, 0.30, 0.68, 0.55],
      "extraction_method": "vlm_cropped",
      "confidence": 0.91
    }
  },
  "discrepancies": [
    {
      "field": "adu_height_ft",
      "form_value": 18.0,
      "plan_value": 19.5,
      "severity": "HIGH"
    }
  ]
}
```

### 6.2 Compliance Finding (`ComplianceFinding`)
```json
{
  "finding_id": "F-003",
  "rule_id": "SMC_23_44_041_REAR_SETBACK",
  "category": "SETBACKS",
  "status": "FAIL",
  "severity": "BLOCKING",
  "summary": "Proposed DADU rear setback of 4.0 ft violates the minimum 5.0 ft requirement.",
  "calculation_trace": {
    "tool": "check_setback",
    "actual_ft": 4.0,
    "required_ft": 5.0,
    "margin_ft": -1.0
  },
  "citation": {
    "section_id": "SMC 23.44.041.B.2",
    "title": "Detached Accessory Dwelling Units — Rear Yard Setback",
    "excerpt": "A detached accessory dwelling unit may be located in a required rear yard, provided it is at least 5 feet from the rear lot line (unless abutting an alley)."
  },
  "evidence": {
    "source_doc": "site_plan.pdf",
    "source_page": 2,
    "bbox": [0.45, 0.15, 0.52, 0.21]
  },
  "recommended_action": "Revise Site Plan (Sheet A1.0) to relocate the proposed DADU at least 5.0 ft from the rear property line, or document an abutting public alley to qualify for the alley exception.",
  "human_review": {
    "status": "PENDING",
    "reviewer_id": null,
    "override_reason": null
  }
}
```

---

## 7. System Architecture & Recommended Tech Stack

```mermaid
flowchart LR
    UI["Web UI\n(Next.js + PDF.js Viewer)"] <--> API["Backend API\n(FastAPI / Python)"]
    API --> ORCH["Agent Orchestrator\n(LangGraph / State Machine)"]
    ORCH --> PARSE["PDF & Vision Pipeline\n(PyMuPDF + Cropping + Vision LLM)"]
    ORCH --> RAG["Code Retrieval Service\n(Hybrid Vector + BM25 + Citation Validator)"]
    ORCH --> CALC["Deterministic Rule Engine\n(Pure Python Math & Unit-Tested Rules)"]
    ORCH --> LETTER["Letter Generator\n(Structured Template + LLM Polish)"]
    API --> DB[("PostgreSQL + pgvector\n(Applications, Findings, Audit Logs, Code Corpus)")]
    API --> OBJ[("Object Storage\n(PDFs & Rendered Page Crops)")]
```

### Recommended v1.0 Stack
* **Backend & Agent:** Python 3.12, FastAPI, Pydantic v2 (strict schemas), LangGraph (or lightweight custom state machine).
* **PDF & Vision:** `PyMuPDF` (`fitz`) for vector text/coordinates + high-DPI rasterization; frontier Vision-capable LLM (e.g., Gemini 2.5 Pro / Claude Sonnet / GPT-4o) with structured JSON outputs.
* **RAG & Storage:** PostgreSQL with `pgvector` + `tsvector` (hybrid dense + lexical search in one database), S3/local object storage for PDFs and crops.
* **Frontend:** Next.js (React + TypeScript), `pdfjs-dist` for interactive plan rendering and bounding-box highlighting, Tailwind CSS.

---

## 8. Evaluation Strategy & Benchmark Suite

Because permit review has clear ground truth, v1.0 must ship with an automated evaluation harness before any live pilot.

### 8.1 Benchmark Dataset (25–30 Test Applications)
Construct a curated, labeled test suite combining real anonymized public sample plans and controlled synthetic variations (generated programmatically via vector PDF/SVG templates + realistic scanned/noisy PDFs):
* **8 Compliant Applications:** Clean applications across varying lot sizes and zones (tests false-positive rate).
* **10 Single-Violation Applications:** One planted violation each (e.g., rear setback 4 ft vs. 5 ft, height 21 ft vs. 18 ft, lot coverage 38% vs. 35%, GFA 1,150 sqft vs. 1,000 sqft, missing parking).
* **6 Multi-Violation Applications:** 2–4 simultaneous violations plus form-vs-plan discrepancies.
* **6 Edge-Case / Escalation Applications:** Missing dimensions, illegible low-DPI scan, historic overlay flag, sloped-lot grade ambiguity, near-boundary measurement (should trigger `ESCALATE` or `MISSING_INFO`, not hallucinated `PASS`/`FAIL`).

### 8.2 Target Metrics (v1.0 Exit Criteria)

| Metric | Definition | v1.0 Target | Rationale |
| :--- | :--- | :--- | :--- |
| **Violation Recall** | % of planted ground-truth violations caught (`FAIL` or `ESCALATE`). | **≥ 95%** | Missing a real code violation is far costlier than a false flag. |
| **Violation Precision** | % of flagged `FAIL` items that are true violations. | **≥ 85%** | Excessive false positives cause reviewer alert fatigue. |
| **Citation Accuracy** | % of findings citing the exact, valid municipal code section. | **≥ 98%** | Zero tolerance for hallucinated legal citations. |
| **Escalation Calibration** | % of edge-case/ambiguous items correctly routed to `ESCALATE` / `MISSING_INFO`. | **≥ 90%** | Proves the agent knows when *not* to guess. |
| **Extraction Accuracy (MAE)** | Mean absolute error on numeric dimensions (feet / sqft). | **≤ 0.25 ft / ≤ 1%** | Ensures deterministic checks receive clean inputs. |
| **End-to-End Latency** | Time from upload to completed review draft (5–10 page plan set). | **≤ 90 sec** | Fast enough for interactive pre-check and batch triage. |
| **Unit Cost** | Total LLM + compute cost per application review. | **≤ \$1.50 / app** | Viable unit economics against \$50–\$150+ in staff time. |

---

## 9. Non-Functional Requirements, Safety & Governance

* **Liability & Human-in-the-Loop:** UI must prominently display *"AI-Assisted Pre-Check — Not an Official Permit Determination"* until signed off by an authorized reviewer. No API endpoint may issue a final permit approval.
* **Determinism & Auditability:** Every review stores the exact Code Pack version, model ID, extracted facts, tool traces, and human edits. Re-running a review on the same Code Pack version must produce reproducible math outcomes.
* **Data Privacy & PII:** Redact or isolate applicant PII (email, phone, personal name) from external LLM prompts where not required for compliance verification. Support configurable data retention policies.
* **Graceful Degradation:** If a PDF is corrupted, password-protected, or non-architectural, fail fast with a clear completeness error rather than burning vision tokens.

---

## 10. Key Risks & Mitigations

| Risk | Severity | Mitigation |
| :--- | :--- | :--- |
| **VLM misreads dense CAD dimensions or scale bars** | High | Never rely on full-page VLM screenshots alone. Extract vector text first; use multi-pass zoomed crops; cross-check form vs. plans; escalate low-confidence reads. |
| **Code exceptions & overlays missed (e.g., alley setback exception, state ADU preemption)** | High | Encode known exceptions explicitly in structured Rule Cards; trigger automatic `ESCALATE` whenever overlay/exception keywords appear. |
| **LLM performs wrong arithmetic** | Medium | Hard architectural boundary: all numeric comparisons and area calculations execute inside unit-tested Python tools. |
| **Slow municipal procurement cycles (6–18 months)** | High (GTM) | Target small/mid-size cities under discretionary pilot thresholds (< \$25k–\$50k), partner with third-party plan review firms (who cities already outsource to), or launch a bottom-up pre-check tool for architects/expediters first. |
| **Scanned/hand-drawn residential plans** | Medium | Include noisy/scanned PDFs in the 25–30 test benchmark; route illegible hand-drawn plans to `ESCALATE` with specific sheet/region callouts. |

---

## 11. Phased Implementation Roadmap

### Phase 0: Code Corpus & Benchmark Suite (Week 1)
* Select jurisdiction (Seattle, WA — Detached ADU) and compile the verified Code Pack (15–20 core zoning/dimensional rules + exact SMC citations).
* Build the 25–30 labeled test applications (ground-truth JSON + PDF plan sets) and automated scoring script (Precision, Recall, Citation Accuracy, Escalation Calibration).

### Phase 1: Extraction Pipeline, Rule Engine & Agent Loop (Weeks 2–3)
* Implement PDF sheet classifier + hybrid vector/VLM cropped extractor with bounding-box provenance.
* Build and unit-test the deterministic Python compliance/geometry tools.
* Wire up the hybrid RAG retriever + citation validator + stateful Plan-Act-Observe orchestrator.
* Run first full benchmark pass and iterate until Recall ≥ 95% and Citation Accuracy ≥ 98%.

### Phase 2: Reviewer UI, Escalation Queue & Letter Export (Week 4)
* Build the split-screen Next.js reviewer dashboard with PDF.js bounding-box highlights.
* Implement the HITL escalation resolution flow, correction letter editor, and PDF/DOCX export.
* Add immutable audit logging.

### Phase 3: Calibration, Polish & Pilot Readiness (Week 5)
* Run error analysis on all false positives/negatives from the benchmark; tune confidence thresholds and zoomed re-inspection prompts.
* Prepare live demo + benchmark scorecard report.

### Post-v1.0 / Stretch Goals
* **Resubmission Diffing (v1.5):** Automatically compare Cycle 2 plans against Cycle 1 correction items to verify each deficiency was fixed.
* **GIS & Parcel API Integration (v1.5):** Auto-fetch parcel boundaries, lot size, zoning, and overlay districts (flood/historic/ECA) directly from city GIS APIs using the street address.
* **Time-Saved & Bottleneck Dashboard (v1.5):** Track average review time saved per application and most common applicant errors.
* **City Hall Platform Expansion (v2.0):** Reuse the same document-extraction + code-retrieval + HITL-letter architecture for **311 triage/routing** and **FOIA / Public Records Request redaction & fulfillment**.
