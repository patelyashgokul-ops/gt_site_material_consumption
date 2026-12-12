Site Material Consumption
=========================
Publisher: Golok Technology | Version: 20.0.1.0.0 | Odoo 20 Community
Support: patelyash.gokul@gmail.com | Commercial price: USD 149 | License: OPL-1

Phases 1–5 cover site configuration, immutable material planning, independent
material issues, daily consumption, returns, reversals and stock reconciliation.
Issuing stock is never actual consumption.
Planning creates no stock moves, reservations, quant updates or accounting entries.

Phase 4 operations
------------------
On each site select an internal return operation and an authorized company
warehouse destination. Use a direct route without push rules and enable existing
lots for tracked material. Assign a Material Controller under Returns and
Reconciliation. Only the assigned Project Manager can sign off the baseline,
physical corrections, external explanations, site closure and reopening. A
controller's general reporting access alone cannot authorize these operations.
The administrator role alone does not supply a site assignment or Inventory rights.

Opening Stock
~~~~~~~~~~~~~
Before adopting a site with stock, register a single current baseline. Attach
evidence and submit as the assigned controller, supervisor or engineer. Review
the captured product, package and tracking quantities. The independent site
manager must approve an unchanged capture. Resolve discrepancies in actual goods
through standard Inventory before capture. A rejected or stale capture can be
cancelled and a new one submitted. This process creates no physical movement.
A newly activated site that already holds stock needs a baseline. For legacy
sites a zero basis requires the completed movement history to explain on-hand
stock. Missing history needs investigation. No arbitrary backdating is offered.

The cutoff is the exact set of completed boundary detail IDs with fingerprints
of the signed movement basis. A transfer created before capture and finished
after capture belongs to the next period. Corrections after capture can refer to
older consumption. Their inbound quantities are included in the new period,
while cumulative allowances always include the original history.

Unused returns
~~~~~~~~~~~~~~
An assigned engineer, supervisor or manager requests material, quantities, units
and reasons. Use the site-stock selector to allocate existing tracked units in
inventory units. For approval reductions the earliest allocation rows are kept
first. A supervisor or manager other than the requester and submitter may reduce
the approval. Neither submission nor approval moves or reserves goods. The
approved return competes for the same stock as authorized consumption. Own
reservations count only once. Unpack goods first. Consignment is unsupported.

An issue line is optional traceability. A specific source move can be selected
by a requester with Inventory access. The native Odoo 20 picking and move return
preparation methods supply the return relationships for that movement. Only one
original picking is supported per document. Other returns use internal transfers.
An assigned storekeeper or manager also holding Inventory User creates and
validates the transfer. Edit quantities and retain the standard backorder for
partial fulfillment. Complete it or have the manager close the remainder with a
reason. Completed quantities cannot be cancelled. Returns never reduce usage.

Corrections and Reversals
~~~~~~~~~~~~~~~~~~~~~~~~~~
Request a correction as the assigned engineer, supervisor or controller. Select
the posted consumption and its completed installation or scrap movement. Enter
a positive quantity in inventory units. Each movement identifies one product and
tracking bucket. Confirm actual recoverability and completion of any required
quality checks. These are human attestations. The module does not certify quality.
Document the reason and attach evidence. Physical reversal evidence remains
mandatory for every posting. The site displays this policy as read-only.

An independent site manager approves. Only the assigned storekeeper or manager
with Inventory User can post the physical correction. One atomic compensating
picking returns material to the site from the original Inventory Loss location.
A new consumption entry is required for subsequent use. No reversal of a reversal
is available. The original scrap, installed movement, approval snapshots and
plan revisions stay intact. Only completed posted reversals affect the original
site, company, product and task allowance. A pending reversal reserves capacity
against the original movement only.

For an issue or return reference mistake, supply a corrected reference on an
append-only document. The assigned controller can request an amendment to an
approved explanation. The assigned manager posts nonphysical corrections. The
last posted amendment determines the classification for subsequent reviews.
Neither change writes to the original move or creates stock.

Site Reconciliation
~~~~~~~~~~~~~~~~~~~
Generate or refresh as the assigned controller or manager. Review the movement
period, signed differences and movement coverage in inventory units. Physical
on-hand includes reservations. Available excludes reservations, third-party
goods and packaged quantities. Enter an independent count only when observed.
Its difference is the count less Odoo on-hand. A prior unresolved count
difference requires a fresh count before reconciliation. Perform adjustments through
standard Inventory. Discrepancies have no automatic consumption or accounting
effect.

Expected stock equals opening plus issues less net installation, net wastage
and unused returns. Operational discrepancy equals on-hand less expected stock.
Review each external movement, record the explanation and evidence and submit
for independent manager approval. Refresh the snapshot. Residual discrepancy
subtracts signed accepted explanations from the original discrepancy. Offsetting
unexplained movements still prevent reconciliation. Budget estimates use the
effective plan's unique normalized product rate and company currency. Missing
or conflicting rates are flagged. An estimate does not establish an accounting loss.

Only a manager can finalize the review. Closing with exceptions preserves the
findings and cannot satisfy site closure. Check Closure creates one reminder for
unresolved blockers. Resolve open operations, clear stock and reservations, and
obtain a current fully reconciled snapshot. A native operation at a closed site
raises an exception flag. Review it and give a reason to reopen the site.

Inventory valuation
~~~~~~~~~~~~~~~~~~~
The isolated Community databases have stock_account uninstalled. Neither stock
valuation nor accounting reversal was tested there. In the inspected optional
stock_account extension, stock.move._action_done determines incoming and
outgoing values. _get_value_from_returns can use the proportional value of a
linked original outgoing move. Internal-to-internal transfers normally stay
inside the valued boundary. Compensation from Inventory Loss can cross it.
Account creation depends on the configured valuation method, product, location
accounts and posting period. A physical correction cannot guarantee an exact
reversal of all prior accounting effects. Review these settings and results with
the organization's accounting team before using automated valuation.

Phase 3 daily consumption
-------------------------
A Site Material Administrator selects an active internal operation with existing
lots enabled in the site warehouse. Use the company scrap location for wastage.
For installation, explicitly choose a different, company-specific Inventory Loss
location. Leave these fields empty on legacy sites until configured. Configuration
freezes at first submission. The Wastage Reasons list can add eight standard
codes to the current company. OTHER requires notes. Archive used codes.

Assigned engineers, supervisors or the site manager record observed usage on an
active site against the currently effective revision. Select each plan line or
explain an absent product/task when site policy allows unplanned usage. Use the
line form for installed and wasted quantities, reason and lot allocations. Choose
existing site stock by lot or serial in entry units. Draft allocations require
eligible stock at the selected site. Copies start without tracking allocations,
so select the lots or serials again. Unpack packaged quantities first.
Third-party stock is excluded. Site Stock shows physical, reserved, free
and eligible unpackaged quantities separately.

Attach document-level wastage evidence and excess justification as applicable.
Evidence is append-only from upload, including after return to draft. To replace
an erroneous upload, append the corrected file with an explanation before approval.
The native binary field stores private ir.attachment files tied to the evidence
model. Use this evidence tab for operational proof. Chatter files do not qualify.

Submission, review and manager approval recheck stock net of reservations and
other authorized commitments. Neither submission nor approval reserves stock.
An independent assigned supervisor or manager reviews. Amounts above the base
require evidence by default even within tolerance. Exceeding the tolerance or
using unplanned material requires justification and the assigned manager, who
must be independent of the requester, submitter and reviewer. Use a supervisor
for the first review when the manager will be needed. Reject and reset to correct
a submitted record. Only the assigned manager can release an approved commitment
with a reason and return it to draft. Select the new revision and its lines when
the baseline has changed. The observation date never selects the authorization.

Only an assigned storekeeper or site manager with Inventory user rights posts.
Posting is atomic. Installed allocations use one internal picking with separate
moves, replace automatic reservations with strict product/location/lot reservations,
then call button_validate. This Odoo 20 build implements scrap on stock.move,
with is_scrap, action_scrap and _action_scrap. There is no stock.scrap model or
scrap_location flag. res.company.scrap_location_id chooses the first active
company Inventory Loss location by ID. Each wastage bucket uses one native scrap
move. The Wastage Register reads only completed scraps of posted consumption.
Any intermediate action, quantity mismatch, wrong bucket or failed validation
rolls back the savepoint. Posting time is current. Copies of protected stock
operations are blocked. Copy the consumption as a new draft instead.

The site row version serializes approvals, reauthorization, cancellation,
revision changes and posting. Exact eligible quants are locked in ID order.
Competing native withdrawals and reservations at configured sources lock the
same product rows before the standard quant update can skip them. Standard Odoo
transaction retries handle serialization conflicts. Gross issue and consumption
totals use completed move quantity_product_uom. The line _usage and _net hooks
separate gross installed, gross wasted, commitments and pending demand by site,
product and task. Site IDs uniquely identify company. _balances supplies eligible
stock by product and lot. The current allowance uses the company partner timezone
or UTC, effective date and actual approval time, including superseded predecessors.
Later manager-approved excess does not retroactively invalidate earlier approved
commitments. Approval-time snapshots are separate from current comparisons.
Remaining base allowance includes net posted and approved quantities, including
the current entry once it is approved. Draft and pending quantities do not
reduce it. If another approval is released during manager review, the manager
still completes that review against the updated projection. Storekeepers without
a review, entry or controller role cannot see pending quantities.

Budget usage uses normalized approved rates and company rounding. Missing rates
are flagged as unavailable. These figures are operational controls only.
Inventory Loss destinations remove internal stock. When stock_account is present
its native _action_done determines valuation, and _should_create_account_move
also checks real-time valuation, applicable location accounts and nonzero quantity.
Verify location accounts for the company's intended treatment. The addon creates
no custom journal entries or valuation calculations.

Phase 2 material issues
-----------------------
Configure an active internal operation type belonging to the site's warehouse,
and a company-specific internal source whose reservation subtree excludes every
construction site. The default warehouse stock location is suitable only when
site locations are outside that subtree. Existing Phase 1 sites remain readable;
complete inventory configuration before new issue operations. Source and operation
configuration freeze when issue history exists. No inventory is relocated.

Assigned engineers, supervisors and managers create draft requests against an
approved plan. Submission checks the currently effective approved baseline;
approval checks it again under the site transaction lock. An independent assigned
supervisor or manager may reduce submitted quantities and approve planned issues.
In Draft, changing a requested quantity also updates the proposed approval.
Returning to Draft resets review reductions. Reviewers can edit the approval
column on submitted requests without changing the original request.
Check Quantities flags discrepancies between stock movements and authorization.
Negative remaining quantities stay visible for investigation.
Unplanned lines require site permission, a line reason and independent manager
approval. A manager cannot approve their own request. Approval creates no stock.

An assigned storekeeper or manager who independently holds standard Inventory
user permissions creates the original native internal transfer. The action locks
the site and PostgreSQL enforces one original picking per issue, including a
cancelled original. Native reservation, existing lots/serials, partial validation,
backorder wizards and multiple backorders preserve line authorization. A manual
copy carries no issue authorization. Native validation checks the authorized
company, product, locations, quantities, validator and exact quant buckets.
Third-party owned stock is unsupported: a material with consignment stock in its
source is refused during reservation; availability summaries exclude owners.

Only completed native movement quantities count as gross issues. Reservations
are separate; native cancellation, including the cancel-backorder wizard, retains
completed quantities and identifies cancelled authorization. A manager supplies a
reason to close a partial issue; pending native operations are cancelled using
standard Inventory permissions. A completed issue cannot be fully cancelled.

Site Stock is a read-only, company- and assignment-filtered SQL view of native
quants, including on-hand, reserved, available and lot/serial names. It is available
without broad Inventory access. Detailed transfers still require native Inventory
ACLs. Unclassified completed site movements, including native returns, flag a
reconciliation warning without changing gross issues or inventing consumption.
Over-plan quantities are informational issue warnings, never consumption variance.

Reusable integration tests are in tests/test_issue.py; separate-transaction races
are in tests/issue_concurrency_checks.py. The Phase 2 evidence and report are under
.test/. Backend list/form/search architecture and metadata checks are distinct
from unobserved visual/CSS/responsive rendering. No Computer Use is performed.

Install in an Odoo 20 Community custom addons path; update the Apps list and install
Site Material Consumption. Dependencies are stock, project and mail only. Assign
module roles through the standard Users / Access Rights administration screen.
No stock manager, accounting, Enterprise or third-party groups are implied.
A system access administrator must provision the first Site Material Administrator.

Role permissions
----------------
Engineer, Supervisor, Storekeeper: read assigned sites and material quantities.
Project Manager: configure assigned sites; create, submit, independently approve,
reject, cancel and revise plans. Independent reviewers must also be assigned to
that site (for example as a supervisor holding both roles).
Material Controller: read sites, plans and financial fields in enabled companies;
no approval or modification authority. Company access grants controller read scope.
Combining Controller and Manager roles does not expand write/approval access beyond
assigned sites. Only module administrators have company-wide mutation scope.
Site Material Administrator: manager capabilities across enabled companies.
Module administrators can assign only module roles through Configuration / Site Material Roles. Target users must be internal and entirely within the administrator enabled company scope. Standard Odoo administration provisions the first administrator.
All six roles imply an internal module-reader role. Costs are ORM field-group
restricted to managers, controllers and module administrators, including exports.
Company and assignment restrictions intersect globally in Odoo 20 ir.access.
Elevation is limited to scoped audit creation, sequence provisioning, module-role
assignment and read-only integrity checks. Business writes authorize the user and
company first; integrity checks return only generic validation errors. No context key bypasses workflow protections.

Operating workflow
------------------
Create a draft site with its company project, warehouse and dedicated company
internal leaf location. Assign users with company access and matching roles.
Activate the site. Create one draft plan and positive goods quantities with
nonnegative budget rates. Select compatible UoMs with a common reference tree.
Submit; a different authorized manager approves. Rejection requires a reason;
return rejected plans to draft before editing. Approved/superseded plans and their
lines are immutable. Submitted and cancelled documents are also locked.
Create Revision from the current approved plan, supplying a reason. Edit the copy;
the old plan remains current until independent approval atomically supersedes it.
Client default context values are discarded during controlled revision creation;
approval/submission metadata starts empty and state is explicitly Draft.
Only one open plan per site is permitted (stronger than one per predecessor).
Cancelled revisions retain their numbers; subsequent revisions get max+1.
Draft initial plans may be deleted only before any workflow/audit history exists.
See the Phase 4 site closure checklist above.

Baseline selection and future contracts
--------------------------------------
Use effective_date explicitly, with approved_at as the actual activation instant.
For an event, select the most recent successfully approved revision whose effective
date is on/before the event date AND approved_at is on/before the event timestamp.
Include historical superseded revisions when selecting a historical baseline.
A superseded predecessor remains applicable until its successor's effective date
and approval instant. Approvals cannot backdate an effective date; future-dated
approvals require downstream selection to fall back to the predecessor until then.
Approved consumption keeps the original plan and line references. Historical
posted movements and their approval snapshots remain immutable.

Extension hooks: gt.smc.site._ensure_operational(), _check_closure(), plan
_validate_plan(), line _validate_lines(), and private audit _log(). All business
operations lock site rows in ID order, then invalidate caches and revalidate.
Location row versions are also advanced when binding sites and creating/reparenting
locations, so concurrent hierarchy changes cannot turn a bound leaf into a parent.
PostgreSQL UniqueIndex enforces one current approval, one open revision and
product/task uniqueness (including absent task); a UNIQUE constraint enforces
site revision numbers. Transaction savepoints cover batch actions, audit and
supersession; business methods never commit. Serialization errors may require
standard Odoo transaction retry. Revision numbers are site-scoped; sequence
references use company-specific ir.sequence provisioned under an advisory lock.

Phase 2 implements material issues. Future integrations must continue to track requested issue, completed issue, pending
consumption, approved consumption, completed inventory consumption and completed
returns separately. Standard completed stock moves are the inventory truth.
In this installed Odoo 20 source: stock.move uses product_uom_qty for demand,
uom_id for its unit, quantity for move-line quantity (completed execution only once state is done) and
quantity_product_uom for product-unit quantity; _action_confirm(merge=True,
merge_into=False, create_proc=True) and _action_done(cancel_backorder=False) are
standard internal integration methods. Use supported picking workflows rather
than fabricating moves or directly updating stock.quant.


Management reporting
--------------------
Open Dashboard, choose one enabled company and optionally narrow the project,
warehouse, assigned site, task, category and product. Managers can also use
Analysis on a site. For cross-workflow figures the dashboard uses sites where
you are assigned to operations or reconciliation. Administrators can see all
sites in the selected company. A controller with general read access may need
a site assignment to see its full reconciliation and correction history.

Choose Current Position for lifetime consumption against the effective
approved cumulative revision. Earlier postings and their reversals carry
forward. The company calendar selects the plan. A revision does not reset
usage. The workload cards always reflect current accessible documents. Open
a card to see its source records. Only the original document can authorize
an approval or stock movement. Activity dates come from Odoo activities.
Waiting time is elapsed time since submission.

For Period Activity, set both inclusive local dates and select Consumption
History, Wastage Analysis, Material Issues, Material Returns or the combined
statement. Movement completion determines inclusion. The optional observation
filter groups consumption and related reversals by the original business day.
Transfer dates still follow completion. The current transfer list shows the
latest completion per document line. Period rows split each completion so a
backorder can appear in its own month. Demand and outstanding quantities
describe the current position only. No monthly budget or historical live
stock is inferred. Select Current Position and a reviewed reconciliation for
an earlier frozen statement. Without a selection the latest reviewed snapshot
per site is used. Sites without a review have no frozen figures.

Select View Report to open a temporary, personal set of rows. Reopen the
report after posting or changing a plan. Reset clears the filters. Use the
native graph and pivot to count rows by site or stage, or select a single
product before aggregating quantities. Compare monetary values only within
one company and one report run. Export through the list Action menu if
granted Odoo export rights. Include currency, unit, scope and cost basis
columns. Use direct columns for financial exports. Missing rates leave blank
amount cells. Treat unavailable amounts as unknown. Print PDF supports the site
summary, comparison, waste, combined transfers, reconciliation and financial
variance statements. Check the Odoo report engine and report URL if logos,
fonts or page numbers fail to load.

Explore trends opens native charts. Workload groups open documents by stage.
The monthly activity chart counts document lines and reversal events. The
return chart counts completed moves, including separate backorders. Financial
users can compare signed usage variance by project. Select the active-site
button for current review and closure information across all materials.

Open Excess Consumption to compare posted overuse with pending requests and
approved commitments. The review columns identify the documents, reasons and
manager decisions for each material and task. Several decisions can share one
row. An approval within tolerance can still put projected usage over plan.
Use Approval History for the sequence of decisions on individual records.

Interpreting results
--------------------
An issue puts material at the site. Approval authorizes work. Posting changes
stock. Gross installed and gross waste less their respective posted reversals
give net usage. Pending review is separate from approved unposted commitments.
Projected usage adds commitments to net usage. Signed variance equals net usage
less approved quantity. The tolerance breach is only the positive amount above
the plan including its percentage allowance. A missing or removed plan line
leaves usage visible with no applicable percentage. Below-plan usage may reflect
unfinished work.

Unused Material is shared across tasks. Clear the task filter first. Expected
stock starts at the verified opening and includes subsequent issues less net
usage and completed returns. On-hand includes reservations. Available stock
excludes reservations and ineligible packages or ownership. The operational
difference compares native on-hand with expected stock. A physical count is
independent. Approved external explanations change the adjusted expectation
and residual only. Investigate unresolved movements even if they offset.
Missing opening evidence or a stale review requires a fresh investigation.

Managers, controllers and administrators can review company-currency estimates.
The current normalized budget rate prices both the plan and net usage. Their
difference is usage variance. Waste is already included. Historical usage
instead prices each posting and compensating reversal at its original approval
rate. Approved zero rates remain valid. No current line means missing coverage.
Different task rates make shared stock pricing ambiguous. Partial totals exclude
unavailable amounts. Never use budget-rate analysis as an accounting expense,
inventory valuation, realized saving or measure of profitability.

If a site is absent, check enabled companies, project access and site team
membership. If a figure appears stale, reopen the dashboard and regenerate
the report. For blocked closure, check pending approvals, incomplete transfers,
nonzero balances, reservations and the latest review before Check Closure.


Testing and delivery
--------------------
Odoo-discovered tests live in tests/. Development runners, isolated database names,
logs and evidence live in .test/. Run with the project virtualenv:
    python .test/run.py install
    python .test/run.py update
See tests/TRACEABILITY.md and tests/PHASE4_TRACEABILITY.md for coverage. The HTTP test uses
Odoo HttpCase requests only. Run tests/consumption_concurrency_checks.py through
Odoo shell on an isolated installed database. It commits disposable fixtures.
Runners create or use only their named gt_smc_p1_* database; no customer database.
UI verification is backend view architecture, metadata, domains, onchange,
permissions and currency contracts. Visual/CSS/responsive checks are unobserved.
The phase report records exact results and pending criteria. Remove .test/ only
in the final delivery phase after reporting final evidence. No release ZIP or
Apps Store index.html is created in this phase.



