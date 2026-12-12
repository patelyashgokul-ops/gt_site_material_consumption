# Phase 2 requirements to reusable test traceability

Runtime results are recorded in `.test/phase2_report.md`. Each row covers the Phase 2 issue requirement only. Test methods are in `test_issue.py` unless another file is named. Native receipts, reservations, validation wizards, backorders and returns execute against the real installed ORM and stock engine.

| Requirement | Business requirement | Evidence |
|---|---|---|
| P2-T01 | Existing addon upgrade. | phase2_upgrade_checks.py; phase2_upgrade_preservation.json |
| P2-T02 | Valid site inventory configuration. | test_wrong_operation_and_unsafe_subtree; test_site_configuration_and_history |
| P2-T03 | Invalid operation type rejection. | test_wrong_operation_and_unsafe_subtree |
| P2-T04 | Cross-company warehouse rejection. | test_foundation.test_T05_cross_warehouse |
| P2-T05 | Invalid source location rejection. | test_wrong_operation_and_unsafe_subtree; test_site_configuration_and_history |
| P2-T06 | Invalid destination rejection. | test_foundation.test_T06_location |
| P2-T07 | Source/destination equality rejection. | test_wrong_operation_and_unsafe_subtree; test_site_configuration_and_history |
| P2-T08 | Unsafe reservation subtree rejection. | test_wrong_operation_and_unsafe_subtree; test_site_configuration_and_history |
| P2-T09 | Valid material issue creation. | test_full_issue_and_physical_stock |
| P2-T10 | Missing approved plan rejection. | test_future_plan_and_missing_plan |
| P2-T11 | Future-effective plan rejection. | test_future_plan_and_missing_plan |
| P2-T12 | Stale plan rejection before approval. | test_stale_baseline |
| P2-T13 | Invalid planned material line rejection. | test_invalid_line_contracts |
| P2-T14 | Invalid project task rejection. | test_invalid_line_contracts |
| P2-T15 | Zero quantity rejection. | test_invalid_line_contracts |
| P2-T16 | Negative quantity rejection. | test_invalid_line_contracts |
| P2-T17 | Non-finite quantity rejection. | test_invalid_line_contracts |
| P2-T18 | Incompatible UoM rejection. | test_invalid_line_contracts |
| P2-T19 | Duplicate product line rejection. | test_invalid_line_contracts |
| P2-T20 | Invalid product rejection. | test_invalid_line_contracts |
| P2-T21 | Unplanned material disabled by default. | test_invalid_line_contracts |
| P2-T22 | Missing unplanned reason rejection. | test_missing_unplanned_reason_and_activities |
| P2-T23 | Valid unplanned manager approval. | test_unplanned_manager_only |
| P2-T24 | Valid material issue submission. | test_full_issue_and_physical_stock |
| P2-T25 | Empty issue submission rejection. | test_empty_self_approval_and_rejection |
| P2-T26 | Unauthorized approval rejection. | test_review_permissions_and_reduction; test_inventory_identity_rpc_and_copy |
| P2-T27 | Self-approval rejection. | test_empty_self_approval_and_rejection |
| P2-T28 | Approved quantity reduction. | test_review_permissions_and_reduction, test_draft_and_reviewer_form_edits, test_draft_cannot_preapprove_reduction |
| P2-T29 | Approval above requested quantity rejection. | test_invalid_line_contracts, test_draft_and_reviewer_form_edits |
| P2-T30 | Rejection reason enforcement. | test_empty_self_approval_and_rejection |
| P2-T31 | Approved issue immutability. | test_review_permissions_and_reduction; test_inventory_identity_rpc_and_copy |
| P2-T32 | Direct state-write bypass rejection. | test_review_permissions_and_reduction; test_inventory_identity_rpc_and_copy |
| P2-T33 | Direct child-line modification rejection. | test_review_permissions_and_reduction; test_inventory_identity_rpc_and_copy |
| P2-T34 | Standard internal transfer creation. | test_full_issue_and_physical_stock |
| P2-T35 | Correct stock move associations. | test_full_issue_and_physical_stock |
| P2-T36 | Unauthorized transfer creation rejection. | test_pending_closure_and_unfulfilled_cancellation; test_closed_site_and_consignment |
| P2-T37 | Repeated transfer creation idempotency. | test_idempotent_transfer_and_cancelled_original |
| P2-T38 | Concurrent duplicate transfer prevention. | issue_concurrency_checks.py; issue_concurrency_results.json |
| P2-T39 | Transfer creation rollback. | test_transfer_creation_atomicity (fault injection; no native success is mocked) |
| P2-T40 | Correct native stock reservation. | test_full_issue_and_physical_stock, test_stock_user_without_issue_processing_role |
| P2-T41 | Partial reservation. | test_partial_native_wizard_and_backorder |
| P2-T42 | Insufficient eligible stock handling. | test_negative_stock_and_overissue_rejected |
| P2-T43 | Full transfer validation. | test_full_issue_and_physical_stock |
| P2-T44 | Correct issued quantity calculation. | test_full_issue_and_physical_stock |
| P2-T45 | No issued quantity before completion. | test_full_issue_and_physical_stock |
| P2-T46 | Partial transfer validation. | test_partial_native_wizard_and_backorder |
| P2-T47 | Native backorder creation. | test_partial_native_wizard_and_backorder |
| P2-T48 | Backorder reference propagation. | test_partial_native_wizard_and_backorder |
| P2-T49 | Multiple backorder processing. | test_multiple_backorders_and_audit; issue_concurrency_checks.py |
| P2-T50 | Backorder completion. | test_partial_native_wizard_and_backorder |
| P2-T51 | Pending backorder cancellation. | test_partial_closure; test_cancel_backorder_wizard |
| P2-T52 | Authorized partial issue closure. | test_partial_closure; test_cancel_backorder_wizard |
| P2-T53 | Unauthorized partial closure rejection. | test_partial_closure; test_cancel_backorder_wizard |
| P2-T54 | Fully unfulfilled issue cancellation. | test_pending_closure_and_unfulfilled_cancellation; test_closed_site_and_consignment |
| P2-T55 | Completed issue cancellation rejection. | test_partial_closure; test_cancel_backorder_wizard |
| P2-T56 | Over-issuance prevention. | test_negative_stock_and_overissue_rejected |
| P2-T57 | Concurrent over-issuance prevention. | issue_concurrency_checks.py; issue_concurrency_results.json |
| P2-T58 | Quantity normalization. | test_quantity_normalization |
| P2-T59 | Lot-tracked product issue. | test_lot_issue_native |
| P2-T60 | Serial-tracked product issue. | test_serial_issue_native |
| P2-T61 | Invalid lot/product rejection. | test_invalid_lot_and_duplicate_serial |
| P2-T62 | Duplicate serial rejection. | test_invalid_lot_and_duplicate_serial |
| P2-T63 | Correct physical site stock. | test_full_issue_and_physical_stock |
| P2-T64 | Site stock reservation accuracy. | test_backend_form_onchange_and_stock_summary, test_over_plan_and_nonzero_site_reservation |
| P2-T65 | Other-site stock isolation. | test_same_company_other_site_stock_hidden |
| P2-T66 | Cross-company issue isolation. | test_full_multicompany_issue_isolation; test_cross_company_and_other_site_visibility |
| P2-T67 | Cross-company stock transfer rejection. | test_full_multicompany_issue_isolation; test_cross_company_and_other_site_visibility |
| P2-T68 | Unauthorized financial field access. | test_foundation.test_T40_financial_access; test_financial_search_aggregate_export |
| P2-T69 | Unauthorized linkage modification. | test_inventory_identity_rpc_and_copy |
| P2-T70 | Native stock product substitution rejection. | test_invalid_inventory_details |
| P2-T71 | Native destination modification rejection. | test_inventory_identity_rpc_and_copy |
| P2-T72 | Native unauthorized source rejection. | test_invalid_inventory_details |
| P2-T73 | Native over-quantity validation rejection. | test_negative_stock_and_overissue_rejected |
| P2-T74 | Unauthorized move addition rejection. | test_invalid_inventory_details |
| P2-T75 | Manual picking duplication protection. | test_inventory_identity_rpc_and_copy |
| P2-T76 | Native return exclusion from gross issues. | test_native_return_preserves_gross_issue |
| P2-T77 | Audit history accuracy. | test_multiple_backorders_and_audit; issue_concurrency_checks.py |
| P2-T78 | Duplicate audit event prevention. | issue_concurrency_checks.py; issue_concurrency_results.json |
| P2-T79 | Duplicate activity prevention. | test_missing_unplanned_reason_and_activities |
| P2-T80 | Closed site issue rejection. | test_pending_closure_and_unfulfilled_cancellation; test_closed_site_and_consignment |
| P2-T81 | Site closure with pending issue rejection. | test_pending_closure_and_unfulfilled_cancellation; test_closed_site_and_consignment |
| P2-T82 | Plan revision historical preservation. | test_history_survives_new_plan |
| P2-T83 | Unclassified movement warning. | test_unclassified_movement; native receipt helper; test_native_return_preserves_gross_issue |
| P2-T84 | Existing unrelated stock flow regression. | test_unclassified_movement; native receipt helper; test_native_return_preserves_gross_issue |
| P2-T85 | No actual consumption created by issue. | test_full_issue_and_physical_stock |
| P2-T86 | Inventory quantity conservation. | test_full_issue_and_physical_stock |
| P2-T87 | Phase 1 critical regression tests. | 67 existing test_foundation tests; phase2_legacy_snapshot.json includes real concurrent Phase 1 approvals |
| P2-T88 | Upgrade with existing approved plans. | phase2_upgrade_checks.py; phase2_upgrade_preservation.json |

Backend UI contracts: `test_backend_issue_view_contract`, `test_backend_form_onchange_and_stock_summary`, plus the existing Phase 1 role-specific metadata, menu, currency, domain and Form tests.

Visual browser/CSS/responsive rendering is NOT TESTED. Computer Use is prohibited by the project owner. This is recorded separately from backend UI-contract checks.

No actual consumption, wastage or module return-management model is implemented during Phase 2. P2-T85 verifies the scoped internal stock movement and conservation scenario; absence of a consumption model is also part of the static implementation review.
