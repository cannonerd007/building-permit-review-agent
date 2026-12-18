# Benchmark Scorecard — Phase 1 — Hybrid Vector/Zoomed-Crop Agent + Deterministic Rule Engine

- **Benchmark:** `seattle_wa_dadu_v1` (`28/28` cases)
- **Code Pack:** `seattle_wa_dadu_2026`
- **PRD v1.0 Exit Gate:** **PASS**

## Core Metrics vs. PRD v1.0 Targets

| Metric | Result | PRD Target | Gate |
| :--- | :---: | :---: | :---: |
| **Violation Recall** | 100.0% (`22/22`) | >= 95.0% | PASS |
| **Violation Precision** | 100.0% (`22/22`) | >= 85.0% | PASS |
| **Violation F1** | 100.0% | — | — |
| **Citation Accuracy** | 100.0% | >= 98.0% | PASS |
| **Escalation Calibration** | 100.0% (`17/17`) | >= 90.0% | PASS |
| **Over-Escalation Rate** | 0.0% | Informational | — |
| **Disposition Accuracy** | 100.0% | Informational | — |
| **Extraction Linear MAE** | 0.000 ft | <= 0.250 ft | PASS |
| **Extraction Area MAPE** | 0.00% | <= 1.00% | PASS |

## Per-Case Summary

| Case ID | Cohort | Expected Disposition | Predicted | TP / FN / FP | Esc (Hit/Tot) | Notes |
| :--- | :--- | :--- | :--- | :---: | :---: | :--- |
| `CASE-001` | `compliant` | `READY_FOR_VERIFICATION` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/0 | Clean match |
| `CASE-002` | `compliant` | `READY_FOR_VERIFICATION` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/0 | Clean match |
| `CASE-003` | `compliant` | `READY_FOR_VERIFICATION` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/0 | Clean match |
| `CASE-004` | `compliant` | `READY_FOR_VERIFICATION` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/0 | Clean match |
| `CASE-005` | `compliant` | `READY_FOR_VERIFICATION` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/0 | Clean match |
| `CASE-006` | `compliant` | `READY_FOR_VERIFICATION` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/0 | Clean match |
| `CASE-007` | `compliant` | `READY_FOR_VERIFICATION` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/0 | Clean match |
| `CASE-008` | `compliant` | `READY_FOR_VERIFICATION` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/0 | Clean match |
| `CASE-009` | `single_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/0 | Clean match |
| `CASE-010` | `single_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/0 | Clean match |
| `CASE-011` | `single_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/0 | Clean match |
| `CASE-012` | `single_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/0 | Clean match |
| `CASE-013` | `single_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/0 | Clean match |
| `CASE-014` | `single_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/0 | Clean match |
| `CASE-015` | `single_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/0 | Clean match |
| `CASE-016` | `single_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/0 | Clean match |
| `CASE-017` | `single_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/0 | Clean match |
| `CASE-018` | `single_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/0 | Clean match |
| `CASE-019` | `multi_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 2 / 0 / 0 | 0/0 | Clean match |
| `CASE-020` | `multi_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 3 / 0 / 0 | 0/0 | Clean match |
| `CASE-021` | `multi_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 2 / 0 / 0 | 0/0 | Clean match |
| `CASE-022` | `multi_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 3/3 | Clean match |
| `CASE-023` | `multi_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 2 / 0 / 0 | 0/0 | Clean match |
| `CASE-024` | `edge_escalation` | `NEEDS_HUMAN_JUDGMENT` | `NEEDS_HUMAN_JUDGMENT` | 2 / 0 / 0 | 1/1 | Clean match |
| `CASE-025` | `edge_escalation` | `NEEDS_HUMAN_JUDGMENT` | `NEEDS_HUMAN_JUDGMENT` | 0 / 0 / 0 | 2/2 | Clean match |
| `CASE-026` | `edge_escalation` | `NEEDS_HUMAN_JUDGMENT` | `NEEDS_HUMAN_JUDGMENT` | 0 / 0 / 0 | 2/2 | Clean match |
| `CASE-027` | `edge_escalation` | `NEEDS_HUMAN_JUDGMENT` | `NEEDS_HUMAN_JUDGMENT` | 0 / 0 / 0 | 1/1 | Clean match |
| `CASE-028` | `edge_escalation` | `NEEDS_HUMAN_JUDGMENT` | `NEEDS_HUMAN_JUDGMENT` | 0 / 0 / 0 | 8/8 | Clean match |
