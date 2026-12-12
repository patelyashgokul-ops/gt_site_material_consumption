# AC-01 to AC-35 after Phase 3

This matrix uses the criterion wording supplied through Phase 3. See [Phase 1](PHASE1_TRACEABILITY.md), [Phase 2](PHASE2_TRACEABILITY.md) and the [Phase 3 test map](PHASE3_TRACEABILITY.md). Unspecified criteria retain provisional status. A complete current workflow does not establish application release readiness.

| Criterion | Requirement | Status | Evidence and remaining scope |
|---|---|---|
| AC-01 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Returns, corrections, reconciliation, final reports and delivery remain deferred. |
| AC-02 | Company-specific site configuration | PARTIAL | T02–06. Future return and reconciliation configuration remains open. |
| AC-03 | Project and task consistency | PARTIAL | T11, T22, T52 and T88. Later workflows remain open. |
| AC-04 | Dedicated internal site source | PARTIAL | Phase 1 hierarchy checks and T02–06. Later site flows remain open. |
| AC-05 | Compatible product UoM | PASS | Phase 1/2 regressions plus T13, T18 and T64. |
| AC-06 | Positive valid material quantities | PARTIAL | T14–18 and allocation tests. Phase 3 rejects subprecision requests. Other workflow scopes remain open. |
| AC-07 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Returns, corrections, reconciliation, final reports and delivery remain deferred. |
| AC-08 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Returns, corrections, reconciliation, final reports and delivery remain deferred. |
| AC-09 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Returns, corrections, reconciliation, final reports and delivery remain deferred. |
| AC-10 | Standard stock issue creation | PASS | T99 and scenario A. |
| AC-11 | Partial issue handling | PASS | T99 native partial validations and backorders. |
| AC-12 | Completed quantities only | PASS | T60–66, T97, T99. Native done moves drive gross quantities. |
| AC-13 | Duplicate issue transfer prevention | PASS | Phase 2 issue concurrency evidence and T99. |
| AC-14 | Consumption submission | PASS | T09–28, T38, T50–59 and backend form save/submit. |
| AC-15 | Installed quantity recording | PASS | T19, T21, T60–64 and scenario A. |
| AC-16 | Separate wastage recording | PASS | T20–21, T61, T65, T67 and posted register. |
| AC-17 | Wastage reason mandatory | PASS | T07–08, T23–24. Archived reason history and OTHER. |
| AC-18 | Consumption tolerance calculation | PASS | T29–34, T40–44 and scenarios C–E. |
| AC-19 | Excess approval enforcement | PASS | T25, T32–39, T49. Independent manager required. |
| AC-20 | Insufficient stock prevention | PASS | T49–59, T66–72. Stock checks cover native reservations and concurrent addon postings. |
| AC-21 | Standard stock consumption processing | PASS | T60–72. Real picking and stock.move scrap API on the installed Community build. |
| AC-22 | Lot and serial validation | PASS | T53–59, scenario H and Phase 2 existing-lot tests. |
| AC-23 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Returns, corrections, reconciliation, final reports and delivery remain deferred. |
| AC-24 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Returns, corrections, reconciliation, final reports and delivery remain deferred. |
| AC-25 | Quantity variance accuracy | PARTIAL | T29–48. Current consumption covered. Net corrections and final reports remain open. |
| AC-26 | Budget-rate cost calculation | PARTIAL | T85–87 and currency metadata. Full cost variance reporting is deferred. |
| AC-27 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Returns, corrections, reconciliation, final reports and delivery remain deferred. |
| AC-28 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Returns, corrections, reconciliation, final reports and delivery remain deferred. |
| AC-29 | Duplicate and concurrency protection | PARTIAL | T49, T70–72 plus prior races. Future correction and return paths remain open. |
| AC-30 | Approval and audit history | PARTIAL | T45–48, T92–94. Pending later workflows. |
| AC-31 | ACL, RPC and ORM security | PARTIAL | T73–91. Remaining application roles and later workflows need final security regression. |
| AC-32 | Multi-company isolation | PARTIAL | T06, T88–91 and prior suite. Future workflows remain open. |
| AC-33 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Returns, corrections, reconciliation, final reports and delivery remain deferred. |
| AC-34 | Upgrade and regression safety | PARTIAL | T01, T98–100, Phase 1 plan and Phase 2 issue preservation. Final upgrade coverage deferred. |
| AC-35 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Returns, corrections, reconciliation, final reports and delivery remain deferred. |

Backend verification uses Odoo role-specific views, ORM Form, native inventory and HTTP routes. Visual CSS and responsive rendering are NOT TESTED.
