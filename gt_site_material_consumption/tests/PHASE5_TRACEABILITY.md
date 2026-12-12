# Phase 5 verification map

The [implementation and evidence report](../.test/phase5_report.md) records the isolated runs.
The integrated regression passed 167 methods in update_20261212_182045.log.
The later reporting-only run passed all 11 methods in update_20261212_184003.log.
Both had zero failures, errors or reported skips. Eight reporting methods overlap.
The six rendered statements and seven-page comparison are recorded in update_20261212_183514.log.
That PDF run stopped after rendering and is excluded from suite counts.
Race outcomes are in p5_concurrency_results.json, p5_issue_concurrency_results.json,
p5_consumption_concurrency.json and p5_p4_races.json under .test/.

Scope is backend contracts and real inventory transactions on isolated Odoo 20 Community databases. Ranges identify intended coverage, not a count of individual test methods. The run log and outstanding checks below qualify each range.

| Prompt references | Test and implementation evidence | Qualification |
|---|---|---|
| P5-T01–22 | TestReporting.test_workflow, test_external_and_reversal, test_unplanned, test_revision, TestPhase4.test_J_opening, test_G_H_K_discrepancies | Includes membership cutoff, independent excess review, commitments, reversals, gross and net, frozen and live figures. test_removed_line checks consumption and original value after deleting a baseline key. |
| P5-T23–27 | test_analysis_scale, test_revision, test_workflow | Mixed products blocked. Kolkata local-day check. DST transitions and observation-date reversal boundaries need more coverage. |
| P5-T28–45 | test_workflow, test_revision, test_ambiguous, test_analysis_scale, test_unplanned, test_external_and_reversal | Measures current and original rates separately. Fractional currency and cross-currency aggregate edge cases require further assertions. |
| P5-T46–67 | test_report_contracts, test_security, test_workflow, test_unplanned, test_analysis_scale | Role architectures, reset action, excess count, drill-down, filters and recomputed totals. No custom asynchronous client code. Native client loading, request sequencing, visual empty and error states unobserved. |
| P5-T68–86 | test_workflow, test_ambiguous, test_external_and_reversal, test_analysis_scale, TestPhase4 and TestMaterialIssue | Real backorder, review status, no review creation on refresh, grouped ORM, graph/pivot architecture, one reporting batch. Detailed audit UI and every KPI route not exhaustively exercised. |
| P5-T87–98 | test_pdfs, test_workflow | Six QWeb HTML variants. Actual PDF generation enabled by SMC_PDF_EVIDENCE=1. See evidence for rendering limitations. |
| P5-T99–114 | test_security, test_enabled_companies, TestFoundation, TestPhase4, TestConsumptionDownload | Group fields, direct rendering and record rules. Browser download routes for the statements, role revocation during an export and all malformed wizard combinations need follow-up. |
| P5-T115–127 | test_workflow and previous real inventory classes | Approval, opening, native partial issue, posted consumption, correction, return, frozen reconciliation, closure and preserved variance. The final reporting fixture uses a separate INR company and a Bags inventory unit. |
| P5-T128–132 | test_analysis_scale, previous inventory and company tests, separate transaction scripts | Scaled comparison workload. No production-scale throughput or peak-memory claim. |

