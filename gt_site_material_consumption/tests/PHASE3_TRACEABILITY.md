# Phase 3 verification map

The 100 requested checks are grouped into Odoo test methods in test_consumption.py, existing regression suites and isolated Odoo shell checks. test_backend_contract adds six-role architecture, metadata, currency and Form checks. The lettered methods cover scenarios A–J. B and D use the same inventory-unit fixture as the other scenarios. Conversion uses a separate dozen fixture. See the execution report for run totals and scope.

| Check | Requirement | Test or script |
|---|---|---|
| P3-T01 | Existing addon upgrade. | `phase3_upgrade_checks.py` |
| P3-T02 | Valid consumption configuration. | `test_configuration_reasons` |
| P3-T03 | Invalid consumption destination. | `test_configuration_reasons` |
| P3-T04 | Invalid scrap destination. | `test_configuration_reasons` |
| P3-T05 | Identical destination rejection. | `test_configuration_reasons` |
| P3-T06 | Cross-company configuration rejection. | `test_configuration_reasons` |
| P3-T07 | Valid wastage reason creation. | `test_configuration_reasons` |
| P3-T08 | Historical wastage reason protection. | `test_configuration_reasons` |
| P3-T09 | Valid consumption document creation. | `test_input_contracts` |
| P3-T10 | Missing material plan rejection. | `test_input_contracts` |
| P3-T11 | Invalid task rejection. | `test_input_contracts` |
| P3-T12 | Invalid product rejection. | `test_input_contracts` |
| P3-T13 | Incompatible UoM rejection. | `test_input_contracts` |
| P3-T14 | Negative installed quantity rejection. | `test_input_contracts` |
| P3-T15 | Negative wastage quantity rejection. | `test_input_contracts` |
| P3-T16 | Zero total consumption rejection. | `test_input_contracts` |
| P3-T17 | Non-finite quantity rejection. | `test_input_contracts` |
| P3-T18 | UoM normalization accuracy. | `test_input_contracts` |
| P3-T19 | Installed-only consumption. | `test_A_combined` |
| P3-T20 | Wastage-only consumption. | `test_configuration_reasons` |
| P3-T21 | Combined installed and wastage entry. | `test_A_combined` |
| P3-T22 | Duplicate product/task rejection. | `test_input_contracts` |
| P3-T23 | Missing wastage reason rejection. | `test_input_contracts` |
| P3-T24 | Missing wastage evidence rejection. | `test_input_contracts` |
| P3-T25 | Missing excess evidence rejection. | `test_C_excess_and_boundary` |
| P3-T26 | Valid consumption submission. | `test_input_contracts` |
| P3-T27 | Unauthorized supervisor review. | `test_input_contracts` |
| P3-T28 | Self-review rejection. | `test_independence_closure` |
| P3-T29 | Approval within tolerance. | `test_A_combined` |
| P3-T30 | Exact tolerance boundary. | `test_C_excess_and_boundary` |
| P3-T31 | Excess above base but within tolerance. | `test_C_excess_and_boundary` |
| P3-T32 | Excess above tolerance detection. | `test_C_excess_and_boundary` |
| P3-T33 | Zero tolerance enforcement. | `test_closed_site_and_zero_tolerance` |
| P3-T34 | Pending manager approval workflow. | `test_C_excess_and_boundary`, `test_manager_review_after_other_commitment_released` |
| P3-T35 | Unauthorized excess approval. | `test_C_excess_and_boundary` |
| P3-T36 | Independent manager approval. | `test_C_excess_and_boundary` |
| P3-T37 | Missing excess reason rejection. | `test_C_excess_and_boundary` |
| P3-T38 | Unplanned consumption disabled. | `test_unplanned` |
| P3-T39 | Unplanned consumption manager approval. | `test_unplanned` |
| P3-T40 | Approved commitments included. | `test_D_commitment_conversion`, `test_B_commitments` |
| P3-T41 | Current commitment not counted twice. | `test_A_combined`, `test_B_commitments`, `test_remaining_base_includes_active_document` |
| P3-T42 | Cancelled commitment excluded. | `test_C_excess_and_boundary` |
| P3-T43 | Revision cumulative consumption preserved. | `test_E_revision` |
| P3-T44 | Future-effective revision handling. | `test_future_revision` |
| P3-T45 | Stale baseline approval rejection. | `test_E_revision` |
| P3-T46 | Stale baseline posting rejection. | `test_E_revision` |
| P3-T47 | Controlled reauthorization. | `test_E_revision`, `test_review_evidence_and_reauthorization` |
| P3-T48 | Reauthorization commitment release. | `test_E_revision`, `test_review_evidence_and_reauthorization` |
| P3-T49 | Concurrent cumulative approval protection. | `consumption_concurrency_checks.py` |
| P3-T50 | Insufficient stock approval rejection. | `test_F_stock_and_J_unclassified`, `test_unconfigured_and_insufficient_commitments` |
| P3-T51 | Insufficient stock posting rejection. | `test_F_stock_and_J_unclassified` |
| P3-T52 | Same-product multi-task availability. | `test_multitask` |
| P3-T53 | Lot allocation total mismatch. | `test_lot_allocations` |
| P3-T54 | Valid lot-tracked consumption. | `test_lot_allocations`, `test_draft_lot_must_be_present_at_site` |
| P3-T55 | Valid serial-tracked consumption. | `test_H_serial` |
| P3-T56 | Duplicate serial rejection. | `test_H_serial` |
| P3-T57 | Installed and wasted serial conflict. | `test_H_serial` |
| P3-T58 | Ineligible stock owner rejection. | `test_owner_and_package` |
| P3-T59 | Unsupported package handling. | `test_owner_and_package` |
| P3-T60 | Standard installed stock posting. | `test_A_combined` |
| P3-T61 | Native wastage stock posting. | `test_A_combined` |
| P3-T62 | Correct physical site stock reduction. | `test_A_combined` |
| P3-T63 | No stock reduction on approval. | `test_A_combined`, `test_B_commitments` |
| P3-T64 | Completed stock quantity authority. | `test_A_combined` |
| P3-T65 | No duplicate wastage counting. | `test_A_combined` |
| P3-T66 | No partial consumption posting. | `test_F_stock_and_J_unclassified`, `test_G_rollback` |
| P3-T67 | Atomic rollback on scrap failure. | `test_G_rollback` |
| P3-T68 | Atomic rollback on installed move failure. | `test_G_rollback` |
| P3-T69 | Intermediate validation wizard handling. | `test_G_rollback` |
| P3-T70 | Repeated posting idempotency. | `test_I_security` |
| P3-T71 | Concurrent duplicate posting prevention. | `consumption_concurrency_checks.py` |
| P3-T72 | Concurrent insufficient stock protection. | `consumption_concurrency_checks.py` |
| P3-T73 | Unauthorized native stock validation. | `test_I_security` |
| P3-T74 | Unauthorized product substitution. | `test_I_security` |
| P3-T75 | Unauthorized destination modification. | `test_I_security` |
| P3-T76 | Unauthorized quantity modification. | `test_I_security` |
| P3-T77 | Forged consumption linkage rejection. | `test_I_security` |
| P3-T78 | Manual stock record copy protection. | `test_I_security` |
| P3-T79 | Approved consumption immutability. | `test_I_security` |
| P3-T80 | Posted consumption immutability. | `test_I_security` |
| P3-T81 | Posted cancellation rejection. | `test_I_security` |
| P3-T82 | Posted deletion rejection. | `test_I_security` |
| P3-T83 | Direct ORM state-write protection. | `test_input_contracts`, `test_I_security` |
| P3-T84 | Direct child-line write protection. | `test_lot_allocations`, `test_I_security` |
| P3-T85 | Financial field access restriction. | `test_evidence_security` |
| P3-T86 | Budget-rate cost calculation. | `test_A_combined` |
| P3-T87 | Missing cost basis handling. | `test_unplanned` |
| P3-T88 | Cross-company isolation. | `test_evidence_security` |
| P3-T89 | Cross-site access protection. | `test_evidence_security`, `test_draft_lot_must_be_present_at_site`, `test_storekeeper_cannot_read_pending_totals` |
| P3-T90 | Unauthorized attachment access. | `test_evidence_security`, `test_evidence_http` |
| P3-T91 | Approved evidence replacement rejection. | `test_evidence_security` |
| P3-T92 | Audit history accuracy. | `test_I_security`, `test_review_evidence_and_reauthorization` |
| P3-T93 | Duplicate activity prevention. | `test_review_evidence_and_reauthorization`, `test_input_contracts` |
| P3-T94 | Unposted cancellation commitment release. | `test_independence_closure` |
| P3-T95 | Site closure with pending consumption. | `test_independence_closure` |
| P3-T96 | Closed site posting rejection. | `test_closed_site_and_zero_tolerance`, `test_independence_closure`, `test_closed_site_rejected_document_stays_rejected` |
| P3-T97 | Unclassified movement exclusion. | `test_B_commitments`, `test_F_stock_and_J_unclassified` |
| P3-T98 | Unrelated stock workflow regression. | `test_F_stock_and_J_unclassified` |
| P3-T99 | Existing material issue regression. | `test_issue.py` |
| P3-T100 | Plan approval and revision regression. | `test_E_revision`, `test_foundation.py` |
