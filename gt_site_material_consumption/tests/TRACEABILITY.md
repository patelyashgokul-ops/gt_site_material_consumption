# AC-01 to AC-35 after Phase 4

This matrix uses the criterion wording supplied through Phase 4. See [Phase 1](PHASE1_TRACEABILITY.md), [Phase 2](PHASE2_TRACEABILITY.md), [Phase 3](PHASE3_TRACEABILITY.md) and [Phase 4](PHASE4_TRACEABILITY.md). Unprefixed T references belong to Phase 3. PASS covers the current stated scope. Unspecified criteria retain provisional status. A complete current workflow does not establish application release readiness.

| Criterion | Requirement | Status | Evidence and remaining scope |
|---|---|---|
| AC-01 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Final reports and delivery remain deferred. |
| AC-02 | Company-specific site configuration | PASS | P4-T01–03, T40 and T113–115. |
| AC-03 | Project and task consistency | PASS | Earlier project and task checks plus P4-T54–56 and T79–81. |
| AC-04 | Dedicated site location integrity | PASS | Phase 1 hierarchy and P4-T01–03, T33, T123–133. |
| AC-05 | Compatible product UoM | PASS | Phase 1/2 regressions plus T13, T18, T64 and P4-T08. |
| AC-06 | Valid material quantities | PASS | P4-T06–09, T13–15, T46–52. |
| AC-07 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Final reports and delivery remain deferred. |
| AC-08 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Final reports and delivery remain deferred. |
| AC-09 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Final reports and delivery remain deferred. |
| AC-10 | Standard stock issue creation | PASS | T99 and scenario A. |
| AC-11 | Partial stock operation handling | PASS | Phase 2 issues and P4-T21–25. |
| AC-12 | Only completed quantities counted | PASS | P4-T20–24, T68, T74–80, T84–90. |
| AC-13 | Duplicate transfer prevention | PASS | P4-T18–19 and Phase 2 races. |
| AC-14 | Consumption submission | PASS | T09–28, T38, T50–59 and backend form save/submit. |
| AC-15 | Installed quantity recording | PASS | T19, T21, T60–64 and scenario A. |
| AC-16 | Separate wastage recording | PASS | T20–21, T61, T65, T67 and posted register. |
| AC-17 | Wastage reason mandatory | PASS | T07–08, T23–24. Archived reason history and OTHER. |
| AC-18 | Consumption tolerance after reversal | PASS | P4-T79–81 and Phase 3 tolerance tests. |
| AC-19 | Excess approval integrity | PASS | Phase 3 independent approval and P4-T79–81. |
| AC-20 | Insufficient stock prevention | PASS | P4-T15–16, T30 and T89–90. |
| AC-21 | Standard stock processing integrity | PASS | P4-T17–25, T66–73 and T136. |
| AC-22 | Lot and serial validation | PASS | P4-T26–28 and T62–65. |
| AC-23 | Material return processing | PASS | P4-T01–34, A and B. |
| AC-24 | Correct unused material balance | PASS | P4-T35–45, T84–90, G and J. |
| AC-25 | Net quantity variance accuracy | PARTIAL | P4-T74–81 and T99–104. Final variance reports pending. |
| AC-26 | Budget-rate calculation foundation | PARTIAL | P4-T107–109. Final cost reporting pending. |
| AC-27 | Reconciliation discrepancy detection | PASS | P4-T83–112, G, H and K. |
| AC-28 | Controlled reversal | PASS | P4-T46–82, C through F and I. |
| AC-29 | Duplicate and concurrency protection | PASS | P4-T19, T45, T53, T69 and T133. Separate PostgreSQL transactions. |
| AC-30 | Approval and audit history | PASS | P4-T11–14, T57–60, T68–72, T119–122 and T134–135. |
| AC-31 | ACL, RPC and ORM security | PASS | P4-T31–32, T73 and T113–122 plus Phase 3 HTTP evidence tests. |
| AC-32 | Multi-company isolation | PASS | P4-T03, T40, T55 and T113–115. |
| AC-33 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Final reports and delivery remain deferred. |
| AC-34 | Upgrade and regression safety | PARTIAL | P4-T137–140. Final release upgrade rehearsal pending. |
| AC-35 | Full criterion wording pending | FUTURE PHASE | Retain previous provisional evidence. Final reports and delivery remain deferred. |

Backend verification uses Odoo role-specific views, ORM Form, native inventory and HTTP routes. Visual CSS and responsive rendering are NOT TESTED.
