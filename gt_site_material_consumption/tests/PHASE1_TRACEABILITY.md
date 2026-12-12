# Requirements to test traceability

The supplied prompt references AC-01 through AC-35 but does not define their individual wording. The following is an explicit provisional mapping derived from the supplied requirements; it does not claim to reproduce an external acceptance catalog. Phase-one runtime statuses are recorded in `.test/phase1_report.md`. Future-phase items remain pending.

| Criterion | Derived requirement | Evidence | Status |
|---|---|---|---|
| AC-01 | Fresh install and module metadata | T01 | Implemented — see final execution report |
| AC-02 | Mandatory site company and company consistency | T02-T05 | Implemented — see final execution report |
| AC-03 | Dedicated nonoverlapping company leaf locations | T06-T08; location_concurrency_checks.py | Implemented — see final execution report |
| AC-04 | Site dates, tolerance and assigned roles | T09-T11 | Implemented — see final execution report |
| AC-05 | Closure retains physical stock integrity | T45; test_closed_stock_balance | Implemented — see final execution report |
| AC-06 | Valid material-plan creation | T12 | Implemented — see final execution report |
| AC-07 | Tracked inventory products only | T15 | Implemented — see final execution report |
| AC-08 | Compatible UoM and exact quantity normalization | T16-T17 | Implemented — see final execution report |
| AC-09 | Budget rates, conversion, currency totals | T14,T18,T21; test_normalized_fractional_rate | Implemented — see final execution report |
| AC-10 | Product/task duplicates and project tasks | T19-T20 | Implemented — see final execution report |
| AC-11 | Authorized explicit transitions and protected metadata | T22-T24,T31,T49; test_context_default_bypasses; test_revision_discards_client_approval_defaults; test_revision_forces_draft_despite_context | Implemented — see final execution report |
| AC-12 | Independent non-self approval | T25-T26 | Implemented — see final execution report |
| AC-13 | Immutable approved headers and all child operations | T27-T30,T43,T48 | Implemented — see final execution report |
| AC-14 | Controlled revision identity and historical preservation | T32-T33 | Implemented — see final execution report |
| AC-15 | Atomic supersession, failed/stale revision rejection | T34-T37; test_supersession_failure_atomicity | Implemented — see final execution report |
| AC-16 | Database uniqueness for concurrent business identities | T07-T08,T19,T36,T47 | Implemented — see final execution report |
| AC-17 | Separate-transaction approval and revision races | T46-T47 | Implemented — see final execution report |
| AC-18 | Global multi-company isolation | T38; test_cross_company_plan_line_audit; test_chatter_attachment_company_isolation | Implemented — see final execution report |
| AC-19 | Assigned-site security and ordinary users | T39; test_combined_controller_manager_assignment; test_assigned_combined_controller_manager; test_chatter_attachment_assignment_isolation | Implemented — see final execution report |
| AC-20 | Financial field security including search/export/aggregation | T40; test_financial_search_aggregate_export | Implemented — see final execution report |
| AC-21 | Trusted immutable transaction-participating audit | T41-T42; test_audit_failure_atomicity | Implemented — see final execution report |
| AC-22 | Role-specific list/form/search menus and actions | test_backend_ui_contract; test_role_list_search_menu_contracts; backend_form_checks.py | Implemented — see final execution report |
| AC-23 | Currency metadata, onchange and relation domains | test_backend_ui_contract; test_role_list_search_menu_contracts; backend_form_checks.py | Implemented — see final execution report |
| AC-24 | Finite strictly positive quantities and nonnegative costs | T13-T14 | Implemented — see final execution report |
| AC-25 | Planning does not change stock | T44 | Implemented — see final execution report |
| AC-26 | Upgrade preserves persisted history | T50 | Implemented — see final execution report |
| AC-27 | Baseline selection and future stock API contract | README.md; source_verification.json | Implemented — see final execution report |
| AC-28 | Extensible operational and closure guards | T45; README.md | Implemented — see final execution report |
| AC-29 | Requested/completed material issue integration | Future phase | Pending — future phase |
| AC-30 | Daily installed consumption and inventory posting | Future phase | Pending — future phase |
| AC-31 | Separate wastage processing | Future phase | Pending — future phase |
| AC-32 | Material return workflow | Future phase | Pending — future phase |
| AC-33 | Correction and reversal workflow | Future phase | Pending — future phase |
| AC-34 | Reconciliation of site balances | Future phase | Pending — future phase |
| AC-35 | Quantity/cost variance and actual valuation integration | Future phase | Pending — future phase |

T01–T45 and T48–T49 are Odoo-discovered TransactionCase tests in test_foundation.py. T46–T47 use separate concurrent registry cursors, committed isolated fixtures and worker threads in concurrency_checks.py, executed through the Odoo shell. T50 compares a persisted approval snapshot before and after a real module upgrade. These integration checks never run against a database outside the gt_smc_p1_* namespace.

Visual browser/CSS/responsive rendering: unobserved. Backend UI-contract verification is the default requested by the project owner. No Computer Use is performed.

Reverification also exercises concurrent site binding versus child-location creation in location_concurrency_checks.py, and real backend Form creation/onchange/submission in backend_form_checks.py. The original passing suite missed three edge cases; these were reproduced, corrected and added to regression coverage. Before/after evidence is retained under .test/.
