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

## Status
- [x] Product analysis & detailed PRD (`PRD.md`)
- [ ] Phase 0: Code Pack & 25–30 application evaluation benchmark
- [ ] Phase 1: Hybrid extraction pipeline, deterministic rule engine & agent orchestrator
- [ ] Phase 2: Human-in-the-Loop reviewer dashboard & correction letter generator
- [ ] Phase 3: Evaluation, calibration & pilot demo
