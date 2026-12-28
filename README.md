# Building Permit Review Agent

An agentic AI copilot for municipal building permit review (inspired by YC's *AI for City Hall* Request for Startups).

## What It Does
1. **Ingests** permit application forms and multi-page PDF architectural plan sets.
2. **Extracts** structured site and dimensional facts (lot size, setbacks, building height, floor area, lot coverage) using hybrid vector PDF parsing + zoomed Vision-Language Model (VLM) inspection with bounding-box provenance.
3. **Retrieves** applicable municipal zoning and building code sections via hybrid RAG with strict citation grounding.
4. **Verifies** compliance using a deterministic Python geometry & math engine (zero LLM mental math).
5. **Drafts** citation-backed correction letters for applicants.
6. **Escalates** ambiguous, low-confidence, or overlay-triggered items to human plan examiners instead of guessing.

## Documentation
- **[Product Requirements Document (PRD.md)](./PRD.md)** — Full product vision, v1.0 scope, agentic workflow, data schemas, evaluation benchmark (25–30 test applications), and 5-week roadmap.
- **[Pilot Readiness & Benchmark Calibration Report (docs/PILOT_READINESS_REPORT.md)](./docs/PILOT_READINESS_REPORT.md)** — Complete benchmark scorecard, DPI/boundary calibration analysis, safety guardrails, and 3-minute live demo script.
- **[Zero-Cost (`₹0` / `\$0`) Live Cloud Deployment Guide (docs/ZERO_COST_CLOUD_DEPLOY.md)](./docs/ZERO_COST_CLOUD_DEPLOY.md)** — One-click Render Docker (`render.yaml`) + Vercel (`web/vercel.json`) + free Google AI Studio `GEMINI_API_KEY` deployment steps for live Architect SaaS & Municipal pilots.

## Quick Start (Phase 0 Benchmark & Evaluation)

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
# 1. Install package and dev dependencies
uv sync --extra dev

# 2. (Re-)generate the 28 Seattle Detached ADU PDF benchmark applications
uv run permit-generate-benchmark

# 3. Verify evaluation harness against oracle ground truth (100% pass gate)
uv run permit-eval --verify-oracle

# 4. Run Phase 0 naive form-only baseline (illustrates why PDF vision + escalation are needed)
uv run permit-eval --baseline-form-only

# 5. Run Phase 1 full agent across all 28 benchmark PDFs & generate scorecard
uv run permit-run-benchmark

# 6. Review a raw real-world architectural PDF + live Seattle GIS address (Zero JSON!)
uv run permit-review \
  --pdf /path/to/dadu_plans.pdf \
  --address "3531 Bagley Ave N" \
  --app-id "PERMIT-LIVE-01"

# 6b. Or review a structured benchmark case directory
uv run permit-review --case-dir benchmarks/seattle_wa_dadu_v1/cases/CASE-024

# 7. Compare Cycle #1 vs. Cycle #2 revised permit submittals
uv run permit-diff \
  --cycle1-dir benchmarks/seattle_wa_dadu_v1/cases/CASE-009 \
  --cycle2-dir benchmarks/seattle_wa_dadu_v1/cases/CASE-001

# 8. Batch-triage a folder or .zip archive, compile a new city ordinance & run the 4-pack National Benchmark
uv run permit-batch --input /path/to/monday_batch.zip --code-pack-id seattle_wa_dadu_2026
uv run permit-compile-pack --out-root /tmp/compiled_packs
uv run permit-eval-national --strict-exit

# 9. Run unit, pipeline, API, calibration & dataset integrity tests
uv run pytest -v
```

## Running the Human-in-the-Loop Reviewer Dashboard (Phase 2)

Start the FastAPI backend (auto-seeds the 28 Seattle DADU benchmark applications into SQLite on first boot) and the Next.js split-screen Reviewer UI:

```bash
# Terminal 1 — Start FastAPI backend on http://127.0.0.1:8000
uv run permit-api

# Terminal 2 — Start Next.js Reviewer Dashboard on http://localhost:3000
cd web
npm install
npm run dev
```

Open **http://localhost:3000** to inspect the triage queue, upload new PDF permit packages (with live Seattle GIS parcel lookup), view interactive bounding-box evidence overlays on architectural plan sheets, resolve escalations, edit/export Correction Letters (`.pdf`, `.docx`, `.md`) or **Accela v4 / Tyler EnerGov ERP JSON bundles**, explore **Time-Saved ROI Analytics (`/analytics`)**, audit rules & simulate zoning reforms in the **Policy & Code Pack Studio (`/code-packs`)**, run the **Applicant Self-Service Pre-Check & Live "What-If" Simulator (`/precheck`)**, or switch to **City Hall v2.0: 311 Triage & Public Records Redaction (`/cityhall`)**.

## Model Context Protocol (MCP) Server (`permit-mcp` — v2.5)

Expose deterministic multi-city permit compliance, Hybrid RAG municipal code search, PDF review, 311 triage, and `RCW 42.56` PRA redaction directly to AI coding/civic agents (Claude Code, Antigravity, Cursor):

```json
{
  "mcpServers": {
    "building-permit-agent": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/building-permit-review-agent", "permit-mcp"]
    }
  }
}
```

## Docker Compose Deployment (v1.7)

```bash
cp .env.example .env
docker compose up --build
```
- Reviewer Dashboard & City Hall v2.0 UI: **http://localhost:3000**
- FastAPI Backend & OpenAPI Docs: **http://localhost:8000/docs**

## Benchmark Results (`seattle_wa_dadu_v1` — 28 Cases)

| Metric | Naive Form-Only Baseline | Phase 1 Agent | PRD v1.0 Target |
| :--- | :---: | :---: | :---: |
| **Violation Recall** | 90.9% (`20/22`) | **100.0% (`22/22`)** | >= 95.0% |
| **Violation Precision** | 95.2% (`20/21`) | **100.0% (`22/22`)** | >= 85.0% |
| **Citation Accuracy** | 100.0% | **100.0% (`504/504`)** | >= 98.0% |
| **Escalation Calibration** | 0.0% (`0/17`) | **100.0% (`17/17`)** | >= 90.0% |
| **Linear Extraction MAE** | 0.070 ft | **0.000 ft** | <= 0.250 ft |
| **Area Extraction MAPE** | 0.00% | **0.00%** | <= 1.00% |
| **PRD Exit Gate** | FAIL | **PASS** | PASS |

## Status
- [x] Product analysis & detailed PRD (`PRD.md`)
- [x] Phase 0: Seattle WA Detached ADU Code Pack (`code_packs/seattle_wa_dadu_2026/`) & 28-application PDF evaluation benchmark (`benchmarks/seattle_wa_dadu_v1/`)
- [x] Phase 1: Hybrid vector/zoomed-crop extraction pipeline, deterministic Python rule engine, Hybrid RAG + citation gate, Plan-Act-Observe orchestrator & correction letter generator
- [x] Phase 2: Human-in-the-Loop reviewer dashboard (`web/`), FastAPI backend, trigger-protected immutable SQLite audit store, escalation resolution & `.pdf`/`.docx`/`.md` correction letter exporter
- [x] Phase 3: Architectural notation & DPI/boundary calibration suite, Cycle-2 Resubmission Diffing (`permit-diff` + UI), Time-Saved ROI & Bottleneck Analytics Dashboard (`/analytics`), and Pilot Readiness Report (`docs/PILOT_READINESS_REPORT.md`)
- [x] Phase 4 (v1.5): Live City of Seattle ArcGIS Parcel/Zoning/ECA Client (`SeattleGISClient`), PDF-only + GIS auto-intake (`--address` / UI live GIS card), Plan-vs-GIS discrepancy detection, and real `seattle.gov` ADUniverse architectural PDF validation
- [x] Phase 5 (v1.6): Second pluggable Code Pack — **Seattle Residential Decks (`seattle_wa_deck_2026` / SDCI Tip 312 & SRC R312)** with 18"/30"/36" height thresholds, 4" baluster sphere rule, dynamic `/api/code-packs` registry, and multi-permit UI switcher
- [x] Phase 6 (v1.7): Production Docker Compose packaging (`Dockerfile.api`, `web/Dockerfile`, `docker-compose.yml`, `.env.example`) & GitHub Actions CI (`.github/workflows/ci.yml`) enforcing `pytest`, the 28-case PRD benchmark gate, `npm audit`, and `next build`
- [x] Phase 7 (v2.0): **City Hall Platform Expansion** — **Seattle 311 Service Request Triage (`SEA-311`)** & **Washington Public Records Act (`RCW 42.56` / FOIA) PII Redaction & Legal-Hold Copilot** (`/cityhall`) sharing the unified `CodePack` + Hybrid RAG + Immutable SQLite Audit architecture
- [x] Phase 8 (v2.5): **Multi-State Expansion, Applicant Pre-Check Simulator & Native MCP Server** — **City of San Jose, CA ADU Code Pack (`sanjose_ca_adu_2026` / SJMC § 20.80.175 & Cal. Gov. Code § 66314)**, interactive **Applicant Pre-Check & Live "What-If" Dimensional Simulator (`/precheck`)** with cross-city comparison, and native **MCP JSON-RPC 2.0 `stdio` server (`permit-mcp`)**
- [x] Phase 9 (v3.0): **Enterprise GovTech Governance, Policy Impact Studio & Permitting ERP Suite** — **Planning Director Ordinance Amendment Impact Simulator & Hybrid RAG Code Pack Studio (`/code-packs`)**, **Accela Civic Platform Construct API v4 & Tyler EnerGov** bidirectional ERP connectors (`src/permit_agent/erp/connectors.py`), and **PRD Section 9 Title-Block & VLM PII Isolation Guardrail** (`src/permit_agent/extraction/pii_guard.py`)
- [x] Phase 10 (v3.5): **3-State National Expansion (WA / CA / TX), Municipal RBAC & Cryptographic SHA-256 Audit Ledger** — **City of Austin, TX Detached ADU Code Pack (`austin_tx_adu_2026` / LDC § 25-2-774 & HOME Initiative)**, **Role-Based Access Control (`src/permit_agent/auth/rbac.py`)**, **Supervisor CSV Queue Register Export (`/api/applications/export-csv`)**, and **Rolling SHA-256 Cryptographic Audit Ledger Verification (`/api/audit/verify`)**
- [x] Phase 11 (v4.0): **Ordinance-to-Code-Pack Compiler, Bluebeam-Style Visual Redline Plan PDFs & Multi-Permit `.zip` Batch Triage** — **`OrdinanceCodePackCompiler` (`permit-compile-pack` & `/code-packs` Studio Tab)** compiling raw municipal zoning text (e.g., Portland, OR Title 33.205) into 100%-citation-grounded `.zip` Code Packs, **Visual Redlined Architectural Plan Set PDF Exporter (`/api/applications/{id}/redline-pdf`)** with clickable Bluebeam/Acrobat popup annotations, and **Zip-Slip-Hardened `.zip` Batch Triage Processor (`permit-batch` & `/api/applications/batch-upload`)**
- [x] Phase 12 (v4.5): **Native AutoCAD `.dxf` CAD Geometry Ingestion & Zero-Restart Code Pack Hot-Install** — pure-Python **AutoCAD `.dxf` Computational Geometry Parser (`src/permit_agent/cad/dxf_parser.py`)** computing exact Shoelace polygon areas, lot-line setbacks, and polygon-to-polygon building separation with 3-sheet vector PDF rendering (`POST /api/applications/upload-dxf`), plus **Live Runtime Code Pack Hot-Install (`POST /api/compiler/install`)** deploying newly compiled US cities into FastAPI with zero restart
- [x] Phase 13 (v5.0): **National 4-Pack Multi-State Benchmark Gate, Public Applicant Permit Tracker & CAD Encroachment Geometry** — 20-case **National Multi-State Evaluation Harness (`permit-eval-national` & `/api/benchmarks/national`)** across WA, CA, and TX (`100%` Recall/Precision/Citations across `320` findings, enforced in GitHub Actions CI), privacy-sanitized **Public Applicant Permit Status & Correction Tracker (`/track` & `GET /api/public/track/{id}`)**, and ray-casting **CAD Property-Line Encroachment & Structure Overlap Detection**
- [x] Phase 14 (v6.0): **Multi-Tenant Architect Studio SaaS Cloud, India NBC 2016 / AutoDCR Code Pack & `₹0` Cloud Blueprints** — `scrypt` + `HS256` JWT Multi-Tenant Authentication & Sliding-Window Rate Limiter (`src/permit_agent/auth/`), isolated **Architect Studio Workspace (`/studio` & `/api/my/projects`)**, **India Residential Building Bye-Laws Code Pack (`code_packs/india_nbc_udcpr_2026/` — NBC 2016 Parts 3/4, MBBL & UDCPR / AutoDCR)** expanding `permit-eval-national` to **25 cases / 405 findings across US & India (`100%` pass)**, and one-click free-cloud deployment blueprints (`render.yaml`, `web/vercel.json`, `docs/ZERO_COST_CLOUD_DEPLOY.md`)
