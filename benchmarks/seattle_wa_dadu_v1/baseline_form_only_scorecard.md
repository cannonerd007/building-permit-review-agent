# Benchmark Scorecard — Phase 0 Baseline — Naive Form-Only Checker (No PDF Vision / No Escalation)

- **Benchmark:** `seattle_wa_dadu_v1` (`28/28` cases)
- **Code Pack:** `seattle_wa_dadu_2026`
- **PRD v1.0 Exit Gate:** **FAIL**

## Core Metrics vs. PRD v1.0 Targets

| Metric | Result | PRD Target | Gate |
| :--- | :---: | :---: | :---: |
| **Violation Recall** | 90.9% (`20/22`) | >= 95.0% | FAIL |
| **Violation Precision** | 95.2% (`20/21`) | >= 85.0% | PASS |
| **Violation F1** | 93.0% | — | — |
| **Citation Accuracy** | 100.0% | >= 98.0% | PASS |
| **Escalation Calibration** | 0.0% (`0/17`) | >= 90.0% | FAIL |
| **Over-Escalation Rate** | 0.0% | Informational | — |
| **Disposition Accuracy** | 82.1% | Informational | — |
| **Extraction Linear MAE** | 0.070 ft | <= 0.250 ft | PASS |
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
| `CASE-022` | `multi_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 1 / 0 / 0 | 0/3 | Failed escalation/completeness COMP_REQUIRED_SHEETS: predicted PASS, expected MISSING_INFO; Failed escalation/completeness COMP_SITE_PLAN_ANNOTATIONS: predicted PASS, expected MISSING_INFO |
| `CASE-023` | `multi_violation` | `CORRECTIONS_REQUIRED` | `CORRECTIONS_REQUIRED` | 2 / 0 / 0 | 0/0 | Clean match |
| `CASE-024` | `edge_escalation` | `NEEDS_HUMAN_JUDGMENT` | `READY_FOR_VERIFICATION` | 0 / 2 / 0 | 0/1 | Failed escalation/completeness COMP_APPLICANT_SIGNATURE: predicted PASS, expected ESCALATE; Missed violation HEIGHT_MAX_LIMIT: predicted PASS, expected FAIL |
| `CASE-025` | `edge_escalation` | `NEEDS_HUMAN_JUDGMENT` | `CORRECTIONS_REQUIRED` | 0 / 0 / 1 | 0/2 | Failed escalation/completeness SETBACK_REAR: predicted FAIL, expected ESCALATE; Failed escalation/completeness ESC_CONVERSION_WAIVER: predicted PASS, expected ESCALATE |
| `CASE-026` | `edge_escalation` | `NEEDS_HUMAN_JUDGMENT` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/2 | Failed escalation/completeness HEIGHT_MAX_LIMIT: predicted PASS, expected ESCALATE; Failed escalation/completeness ESC_CRITICAL_AREAS_TREES: predicted PASS, expected ESCALATE |
| `CASE-027` | `edge_escalation` | `NEEDS_HUMAN_JUDGMENT` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/1 | Failed escalation/completeness ESC_HISTORIC_SHORELINE_OVERLAY: predicted PASS, expected ESCALATE |
| `CASE-028` | `edge_escalation` | `NEEDS_HUMAN_JUDGMENT` | `READY_FOR_VERIFICATION` | 0 / 0 / 0 | 0/8 | Failed escalation/completeness COMP_SITE_PLAN_ANNOTATIONS: predicted PASS, expected ESCALATE; Failed escalation/completeness COV_MAX_LOT_COVERAGE: predicted PASS, expected ESCALATE |
