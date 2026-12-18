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

# 5. Run unit & dataset integrity tests
uv run pytest -v
```

## Status
- [x] Product analysis & detailed PRD (`PRD.md`)
- [x] Phase 0: Seattle WA Detached ADU Code Pack (`code_packs/seattle_wa_dadu_2026/`) & 28-application PDF evaluation benchmark (`benchmarks/seattle_wa_dadu_v1/`)
- [ ] Phase 1: Hybrid extraction pipeline, deterministic rule engine & agent orchestrator
- [ ] Phase 2: Human-in-the-Loop reviewer dashboard & correction letter generator
- [ ] Phase 3: Evaluation, calibration & pilot demo
