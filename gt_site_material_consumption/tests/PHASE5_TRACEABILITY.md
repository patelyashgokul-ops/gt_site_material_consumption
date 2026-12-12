# Phase 5 verification map

The [implementation and evidence report](../.test/phase5_report.md) records the isolated runs.
The integrated run in update_20261212_185043.log passed 170 methods, including all 159 earlier tests and 11 reporting tests. No failures, errors or skips were reported. The separate isolated headless run in update_20261212_185359.log passed one HttpCase. Native CSV and XLSX writers were exercised in the ORM test, and Chromium downloaded a real XLSX file. The PDF download required the Odoo force-rendering test context. See ui.log, ui-export.xlsx and ui-finance.pdf under .test/. The two earlier screenshots ending in failure.png reflect obsolete automation selectors. Both selectors were corrected and all six roles completed.
Race outcomes are in p5_concurrency_results.json, p5_issue_concurrency_results.json,
p5_consumption_concurrency.json and p5_p4_races.json under .test/.

Scope covers backend contracts, isolated headless Chromium and real inventory transactions on isolated Odoo 20 Community databases. Ranges identify intended coverage, not a count of individual test methods. The run log and outstanding checks below qualify each range.

| Prompt references | Test and implementation evidence | Qualification |
|---|---|---|
| P5-T01–22 | TestReporting.test_workflow, test_external_and_reversal, test_unplanned, test_revision, TestPhase4.test_J_opening, test_G_H_K_discrepancies | Includes membership cutoff, independent excess review, commitments, reversals, gross and net, frozen and live figures. test_removed_line checks consumption and original value after deleting a baseline key. |
| P5-T23–27 | test_analysis_scale, test_revision, test_workflow | Mixed products blocked. Kolkata local-day check. DST transitions and observation-date reversal boundaries need more coverage. |
| P5-T28–45 | test_workflow, test_revision, test_ambiguous, test_analysis_scale, test_unplanned, test_external_and_reversal | Measures current and original rates separately. test_fractional_reporting verifies signed percentage and currency amounts. test_enabled_companies rejects mixed INR/USD aggregates. |
| P5-T46–67 | test_report_contracts, test_security, test_workflow, test_unplanned, test_analysis_scale | Role architectures, reset action, excess count, drill-down, filters and recomputed totals. No custom asynchronous client code. Browser evidence includes 1440 and 420 px widths, filtering and empty company state. No standalone latency or out-of-order response simulation. |
| P5-T68–86 | test_workflow, test_ambiguous, test_external_and_reversal, test_analysis_scale, TestPhase4 and TestMaterialIssue | Real backorder, review status, no review creation on refresh, grouped ORM, graph/pivot architecture, one reporting batch. test_card_routes_and_audit compares each workflow count to the matching domain and checks six audit roles. Native pivot, manager source record and project graph rendered. |
| P5-T87–98 | test_pdfs, test_workflow | Six QWeb HTML variants. Actual PDF generation enabled by SMC_PDF_EVIDENCE=1. See evidence for rendering limitations. |
| P5-T99–114 | test_security, test_enabled_companies, TestFoundation, TestPhase4, TestConsumptionDownload | Group fields, direct rendering and record rules. test_report_access_changes denies financial PDF URLs and access after role removal. Successful statement download through the admin Print PDF button used the force-rendering test flag. The test does not revoke a role mid-stream. |
| P5-T115–127 | test_workflow and previous real inventory classes | Approval, opening, native partial issue, posted consumption, correction, return, frozen reconciliation, closure and preserved variance. The final reporting fixture uses a separate INR company and a Bags inventory unit. |
| P5-T128–132 | test_analysis_scale, previous inventory and company tests, separate transaction scripts | Scaled comparison workload. No production-scale throughput or peak-memory claim. |

