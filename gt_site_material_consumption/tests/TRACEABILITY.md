# AC-01 to AC-35 after Phase 5

Implementation references are relative to models/ unless a directory is shown.
The evidence key for every row is the [Phase 5 run record](PHASE5_TRACEABILITY.md)
and the corresponding [Phase 1](PHASE1_TRACEABILITY.md), [Phase 2](PHASE2_TRACEABILITY.md),
[Phase 3](PHASE3_TRACEABILITY.md) or [Phase 4](PHASE4_TRACEABILITY.md) test map.
Unprefixed T references belong to Phase 3. P5 methods are in test_reporting.py.
PASS applies to the stated backend criterion. See PHASE5_TRACEABILITY.md for separate headless client evidence.
Four missing definitions are cross-referenced to the provisional Phase 1 map. Their official wording could not be confirmed.

| ID | Requirement | Status | Implementation | Tests, observed result and remaining work |
|---|---|---|---|---|
| AC-01 | Fresh installation and metadata (provisional Phase 1 label) | NOT TESTED | __manifest__.py | Related checks passed in T01 and clean installation. Original criterion wording unavailable. |
| AC-02 | Company-specific site configuration | PASS | site.py, master_data.py, site_inventory.py | P4-T01–03, T40 and T113–115. |
| AC-03 | Project and task consistency | PASS | site.py, master_data.py, site_inventory.py | Earlier project and task checks plus P4-T54–56 and T79–81. |
| AC-04 | Dedicated site location integrity | PASS | site.py, master_data.py, site_inventory.py | Phase 1 hierarchy and P4-T01–03, T33, T123–133. |
| AC-05 | Compatible product UoM | PASS | plan_line.py, issue_line.py, consumption_line.py | Phase 1/2 regressions plus T13, T18, T64 and P4-T08. |
| AC-06 | Valid material quantities | PASS | plan_line.py, issue_line.py, consumption_line.py | P4-T06–09, T13–15, T46–52. |
| AC-07 | Inventory-tracked products (provisional Phase 1 label) | NOT TESTED | plan_line.py | Related checks passed in T15 product validation. Original criterion wording unavailable. |
| AC-08 | Compatible units and exact normalization (provisional Phase 1 label) | NOT TESTED | plan_line.py | Related checks passed in T16 and T17. Original criterion wording unavailable. |
| AC-09 | Rate conversion and currency totals (provisional Phase 1 label) | NOT TESTED | plan_line.py, plan.py | Related checks passed in T14, T18, T21 and test_normalized_fractional_rate. Original criterion wording unavailable. |
| AC-10 | Standard stock issue creation | PASS | issue.py, issue_line.py, issue_stock.py | T99 and scenario A. |
| AC-11 | Partial stock operation handling | PASS | issue.py, issue_line.py, issue_stock.py | Phase 2 issues and P4-T21–25. P5 test_workflow covers a fully reserved 800/400 backorder. |
| AC-12 | Only completed quantities counted | PASS | issue.py, issue_line.py, issue_stock.py | P4-T20–24, T68, T74–80, T84–90. P5 test_workflow and test_revision. |
| AC-13 | Duplicate transfer prevention | PASS | issue.py, issue_line.py, issue_stock.py | P4-T18–19 and Phase 2 races. |
| AC-14 | Consumption submission | PASS | consumption.py, consumption_line.py, consumption_stock.py | T09–28, T38, T50–59 and backend form save/submit. |
| AC-15 | Installed quantity recording | PASS | consumption.py, consumption_line.py, consumption_stock.py | T19, T21, T60–64 and scenario A. |
| AC-16 | Separate wastage recording | PASS | consumption.py, consumption_line.py, consumption_stock.py | T20–21, T61, T65, T67 and posted register. |
| AC-17 | Wastage reason mandatory | PASS | consumption.py, consumption_line.py, consumption_stock.py | T07–08, T23–24. Archived reason history and OTHER. |
| AC-18 | Consumption tolerance after reversal | PASS | consumption.py, consumption_line.py, consumption_stock.py | P4-T79–81 and Phase 3 tolerance tests. P5 test_workflow verifies 1,050 limit and 20 above tolerance. |
| AC-19 | Excess approval integrity | PASS | consumption.py, consumption_line.py, consumption_stock.py | Phase 3 independent approval and P4-T79–81. P5 test_workflow checks manager drill-down and posting boundary. test_excess_decisions preserves approvals and within-tolerance projections. |
| AC-20 | Insufficient stock prevention | PASS | consumption_stock.py, issue_stock.py, material_return.py | P4-T15–16, T30 and T89–90. Concurrency T72 verifies shortage retry. |
| AC-21 | Standard stock processing integrity | PASS | consumption_stock.py, issue_stock.py, material_return.py | P4-T17–25, T66–73 and T136. |
| AC-22 | Lot and serial validation | PASS | consumption_stock.py, issue_stock.py, material_return.py | P4-T26–28 and T62–65. |
| AC-23 | Material return processing | PASS | material_return.py, return_stock.py | P4-T01–34, A and B. |
| AC-24 | Correct unused material balance | PASS | reconciliation.py, report.py | P4-T35–45, T84–90, G and J. P5 test_workflow verifies 160 remaining and later zero. |
| AC-25 | Net quantity variance accuracy | PASS | report.py, consumption_line.py | P4-T74–81, P5 test_workflow, test_unplanned and test_revision. Signed quantity and percentage verified. |
| AC-26 | Budget-rate cost variance accuracy | PASS | report.py, consumption_line.py | P5 test_workflow, test_revision, test_ambiguous, test_analysis_scale. test_fractional_reporting verifies rounding and −33.33%. Missing and ambiguous basis cases exclude unavailable amounts. |
| AC-27 | Reconciliation discrepancy detection | PASS | reconciliation.py, report.py | P4-T83–112, G, H and K. P5 test_external_and_reversal verifies live residual and no discovery on refresh. |
| AC-28 | Controlled reversal | PASS | adjustment.py, return_stock.py | P4-T46–82, C through F and I. |
| AC-29 | Duplicate and concurrency protection | PASS | common.py, control_site.py, stock hooks | P4-T19, T45, T53, T69 and T133. Separate PostgreSQL transactions. P5 race evidence includes plan, issue, consumption, return, reversal and closure. |
| AC-30 | Approval and audit history | PASS | audit.py, control.py, report.py | P4-T11–14, T57–60, T68–72, T119–122 and T134–135. P5 test_workflow verifies manager queue. test_card_routes_and_audit covers six roles, audit grouping and all workflow counts. |
| AC-31 | ACL, RPC and ORM security | PASS | security/ir.access.csv, common.py, report.py | P4-T31–32, T73 and T113–122 plus Phase 3 HTTP evidence tests. P5 test_security. test_report_access_changes covers HTTP report URLs and cached records after group removal. |
| AC-32 | Multi-company isolation | PASS | security/ir.access.csv, common.py, report.py | P4-T03, T40, T55 and T113–115. P5 test_security and test_enabled_companies. Mixed INR and USD aggregation blocked. Admin switched to an empty second company in the isolated browser. |
| AC-33 | Dashboard and report accuracy | PASS | report.py, views/report_views.xml, views/statements.xml | P5 test_reporting.py and six inspected statements. Desktop and narrow client evidence in ui.log. See PHASE5_TRACEABILITY.md for scope. |
| AC-34 | Upgrade and regression safety | PASS | __manifest__.py, tests/ | P4-T137–140, P5 clean install and upgrade hashes. Final integrated regression passed 174 methods. Release rehearsal belongs to AC-35. |
| AC-35 | Customer delivery readiness | FUTURE PHASE | — | Release QA and delivery belong to Phase 6. |
