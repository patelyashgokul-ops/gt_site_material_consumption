# Phase 4 verification map

The 140 requirements share fixtures and assertions. Method names refer to TestPhase4 in test_phase4.py unless qualified. The last four entries cover the earlier suites and the isolated upgrade comparison. Development-only transaction scripts run separately under .test/ with committed disposable data. Consult the run report for results and limitations.

Scenarios A–L use native Odoo inventory. Scenario F also requires the two-cursor race. T124 exercises reservations with physical stock and an open return. T45 and T133 include a concurrent native receipt. Backend form and architecture checks cover UI contracts only.

| Case | Check | Evidence |
|---|---|---|
| P4-T01 | Valid return configuration. | `test_return_contract` |
| P4-T02 | Invalid return destination. | `test_return_contract` |
| P4-T03 | Cross-company return rejection. | `test_return_contract` |
| P4-T04 | Valid return creation. | `test_return_contract` |
| P4-T05 | Invalid product rejection. | `test_return_contract` |
| P4-T06 | Invalid quantity rejection. | `test_return_contract` |
| P4-T07 | Non-finite quantity rejection. | `test_return_contract` |
| P4-T08 | Incompatible UoM rejection. | `test_return_contract` |
| P4-T09 | Duplicate return line rejection. | `test_return_contract` |
| P4-T10 | Missing reason rejection. | `test_return_contract` |
| P4-T11 | Unauthorized return approval. | `test_return_contract` |
| P4-T12 | Self-approval rejection. | `test_return_contract` |
| P4-T13 | Approved quantity reduction. | `test_return_contract` |
| P4-T14 | Approval above requested rejection. | `test_return_contract` |
| P4-T15 | Insufficient eligible stock rejection. | `test_return_contract` |
| P4-T16 | Outstanding commitment protection. | `test_return_contract`, `test_commitments_and_original` |
| P4-T17 | Standard return transfer creation. | `test_A_return` |
| P4-T18 | Duplicate transfer prevention. | `test_A_return` |
| P4-T19 | Concurrent transfer creation. | `.test/p4_races.py` |
| P4-T20 | Full return validation. | `test_A_return` |
| P4-T21 | Partial return validation. | `test_B_partial` |
| P4-T22 | Native backorder processing. | `test_B_partial` |
| P4-T23 | Authorized partial closure. | `test_partial_close` |
| P4-T24 | Return cancellation. | `test_partial_close` |
| P4-T25 | Completed return cancellation rejection. | `test_A_return` |
| P4-T26 | Lot-tracked return. | `test_tracking` |
| P4-T27 | Serial-tracked return. | `test_tracking` |
| P4-T28 | Duplicate serial return rejection. | `test_tracking` |
| P4-T29 | Return of legitimate opening stock. | `test_adoption_requires_baseline` |
| P4-T30 | Native original-move return limit. | `test_commitments_and_original` |
| P4-T31 | Unauthorized native validation. | `test_A_return` |
| P4-T32 | Unauthorized destination modification. | `test_A_return` |
| P4-T33 | Correct physical stock reduction. | `test_A_return` |
| P4-T34 | Returned quantity excluded from actual consumption. | `test_A_return` |
| P4-T35 | Valid opening baseline. | `test_J_opening` |
| P4-T36 | Opening baseline does not change stock. | `test_J_opening` |
| P4-T37 | Duplicate opening baseline prevention. | `test_J_opening` |
| P4-T38 | Unauthorized baseline approval. | `test_review_basis_and_legacy` |
| P4-T39 | Opening baseline immutability. | `test_J_opening` |
| P4-T40 | Cross-company opening stock rejection. | `test_company_and_site_boundaries`, `test_access` |
| P4-T41 | Historical movement cutoff accuracy. | `test_J_opening`, `test_review_basis_and_legacy` |
| P4-T42 | Existing operational history preservation. | `test_J_opening` |
| P4-T43 | Opening stock does not reset allowance. | `test_J_opening` |
| P4-T44 | Missing baseline handling. | `test_adoption_requires_baseline` |
| P4-T45 | Concurrent baseline capture consistency. | `.test/p4_races.py`, `.test/p4_boundaries.py` |
| P4-T46 | Valid installed reversal. | `test_C_D_E_F_reversals` |
| P4-T47 | Valid eligible wastage reversal. | `test_C_D_E_F_reversals` |
| P4-T48 | Partial consumption reversal. | `test_C_D_E_F_reversals` |
| P4-T49 | Repeated legitimate partial reversals. | `test_C_D_E_F_reversals` |
| P4-T50 | Reversal above original quantity rejection. | `test_C_D_E_F_reversals` |
| P4-T51 | Already reversed quantity protection. | `test_C_D_E_F_reversals` |
| P4-T52 | Approved-unposted reversal commitments. | `test_C_D_E_F_reversals` |
| P4-T53 | Concurrent over-reversal prevention. | `.test/p4_races.py` |
| P4-T54 | Invalid original record rejection. | `test_company_and_site_boundaries` |
| P4-T55 | Cross-company reversal rejection. | `test_company_and_site_boundaries` |
| P4-T56 | Cross-site reversal rejection. | `test_company_and_site_boundaries` |
| P4-T57 | Unauthorized reversal approval. | `test_atomic_and_security` |
| P4-T58 | Self-approval rejection. | `test_company_and_site_boundaries` |
| P4-T59 | Missing reversal reason rejection. | `test_atomic_and_security` |
| P4-T60 | Missing reversal evidence rejection. | `test_atomic_and_security` |
| P4-T61 | Irrecoverable stock restoration rejection. | `test_atomic_and_security` |
| P4-T62 | Lot-tracked reversal. | `test_tracking` |
| P4-T63 | Serial-tracked reversal. | `test_tracking` |
| P4-T64 | Invalid serial restoration rejection. | `test_invalid_serial_restoration` |
| P4-T65 | Duplicate serial restoration prevention. | `test_tracking`, `test_invalid_serial_restoration` |
| P4-T66 | Atomic reversal posting. | `test_atomic_and_security` |
| P4-T67 | Failed reversal rollback. | `test_atomic_and_security` |
| P4-T68 | Repeated posting idempotency. | `test_C_D_E_F_reversals`, `test_atomic_and_security` |
| P4-T69 | Concurrent duplicate reversal prevention. | `.test/p4_races.py` |
| P4-T70 | Original consumption immutability. | `test_C_D_E_F_reversals` |
| P4-T71 | Original scrap immutability. | `test_C_D_E_F_reversals` |
| P4-T72 | Posted correction immutability. | `test_C_D_E_F_reversals` |
| P4-T73 | Unauthorized native reversal rejection. | `test_C_D_E_F_reversals`, `test_protected_transfer_inputs` |
| P4-T74 | Correct gross installed preservation. | `test_C_D_E_F_reversals` |
| P4-T75 | Correct gross wastage preservation. | `test_C_D_E_F_reversals` |
| P4-T76 | Correct net installed calculation. | `test_C_D_E_F_reversals` |
| P4-T77 | Correct net wastage calculation. | `test_C_D_E_F_reversals` |
| P4-T78 | Correct net consumption calculation. | `test_C_D_E_F_reversals` |
| P4-T79 | Restored cumulative consumption allowance. | `test_I_allowance` |
| P4-T80 | Unposted reversal does not change allowance. | `test_C_D_E_F_reversals` |
| P4-T81 | Historical plan revision preservation. | `test_I_allowance` |
| P4-T82 | Reference correction changes no stock. | `test_reference_and_reservation` |
| P4-T83 | Classification correction changes no stock. | `test_G_H_K_discrepancies` |
| P4-T84 | Correct opening balance. | `test_J_opening`, `test_G_H_K_discrepancies` |
| P4-T85 | Correct gross issue calculation. | `test_review_basis_and_legacy`, `test_G_H_K_discrepancies` |
| P4-T86 | Correct returned quantity calculation. | `test_G_H_K_discrepancies` |
| P4-T87 | Correct expected unused balance. | `test_G_H_K_discrepancies` |
| P4-T88 | Correct physical on-hand quantity. | `test_G_H_K_discrepancies` |
| P4-T89 | Reserved quantity does not reduce on-hand reconciliation balance. | `test_commitments_and_original`, `test_reference_and_reservation` |
| P4-T90 | Correct available quantity. | `test_commitments_and_original`, `test_reference_and_reservation` |
| P4-T91 | Shortage detection. | `test_G_H_K_discrepancies` |
| P4-T92 | Surplus detection. | `test_reference_and_reservation` |
| P4-T93 | Unclassified inbound detection. | `test_reference_and_reservation` |
| P4-T94 | Unclassified outbound detection. | `test_G_H_K_discrepancies` |
| P4-T95 | Native inventory adjustment detection. | `test_external_scrap_and_adjustment` |
| P4-T96 | Native unlinked scrap detection. | `test_external_scrap_and_adjustment` |
| P4-T97 | No double-counting stock movements. | `test_review_basis_and_legacy`, `test_external_scrap_and_adjustment` |
| P4-T98 | Legacy native return detection. | `test_review_basis_and_legacy` |
| P4-T99 | Correct signed discrepancy. | `test_G_H_K_discrepancies` |
| P4-T100 | Valid external movement explanation. | `test_G_H_K_discrepancies` |
| P4-T101 | Duplicate classification prevention. | `test_external_scrap_and_adjustment` |
| P4-T102 | Unauthorized classification rejection. | `test_review_basis_and_legacy` |
| P4-T103 | Explanation does not create stock movement. | `test_G_H_K_discrepancies` |
| P4-T104 | Correct residual discrepancy. | `test_G_H_K_discrepancies` |
| P4-T105 | Historical reconciliation immutability. | `test_G_H_K_discrepancies` |
| P4-T106 | Stale reconciliation detection. | `test_G_H_K_discrepancies` |
| P4-T107 | Missing cost basis handling. | `test_external_scrap_and_adjustment` |
| P4-T108 | Ambiguous budget rate handling. | `test_ambiguous_cost_basis` |
| P4-T109 | Budget-rate discrepancy value accuracy. | `test_G_H_K_discrepancies` |
| P4-T110 | Stock count discrepancy separation. | `test_G_H_K_discrepancies` |
| P4-T111 | Closed With Exceptions handling. | `test_G_H_K_discrepancies` |
| P4-T112 | Unresolved movement remains visible. | `test_G_H_K_discrepancies` |
| P4-T113 | Cross-company return access denial. | `test_company_and_site_boundaries` |
| P4-T114 | Cross-company correction access denial. | `test_company_and_site_boundaries` |
| P4-T115 | Cross-company reconciliation denial. | `test_company_and_site_boundaries` |
| P4-T116 | Unauthorized site access denial. | `test_access` |
| P4-T117 | Restricted financial field access. | `test_access`, `test_backend_views` |
| P4-T118 | Unauthorized evidence access. | `test_access` |
| P4-T119 | Approved evidence immutability. | `test_access` |
| P4-T120 | Unauthorized audit modification. | `test_access` |
| P4-T121 | Direct state-write bypass protection. | `test_return_contract`, `test_protected_transfer_inputs` |
| P4-T122 | Direct child-line modification protection. | `test_return_contract` |
| P4-T123 | Site closure with remaining stock rejection. | `test_L_closure` |
| P4-T124 | Site closure with reservations rejection. | `test_reservations_and_partial_policy` |
| P4-T125 | Site closure with pending return rejection. | `test_closure_blockers_and_activities` |
| P4-T126 | Site closure with pending reversal rejection. | `test_closure_blockers_and_activities` |
| P4-T127 | Site closure with unresolved discrepancy. | `test_exception_never_closes_site` |
| P4-T128 | Site closure with pending consumption. | `TestConsumption.test_independence_closure` |
| P4-T129 | Successful reconciled zero-stock closure. | `test_L_closure` |
| P4-T130 | Controlled site reopening. | `test_L_closure` |
| P4-T131 | New transaction on closed site rejection. | `test_L_closure` |
| P4-T132 | Native movement exception at closed site. | `test_L_closure` |
| P4-T133 | Concurrent site closure protection. | `.test/p4_races.py`, `.test/p4_boundaries.py` |
| P4-T134 | Audit history accuracy. | `test_access` |
| P4-T135 | Duplicate activity prevention. | `test_return_contract`, `test_closure_blockers_and_activities` |
| P4-T136 | Unrelated native stock workflow regression. | `test_external_scrap_and_adjustment` |
| P4-T137 | Phase 1 critical regression. | `TestFoundation` |
| P4-T138 | Phase 2 critical regression. | `TestMaterialIssue` |
| P4-T139 | Phase 3 critical regression. | `TestConsumption` |
| P4-T140 | Existing database upgrade. | `.test/p4_db.py` |
