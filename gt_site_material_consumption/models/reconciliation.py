"""Current physical snapshots with explicit membership cutoffs.
A completed detail is the only unit of movement identity. Neither move demand
nor a timestamp/sequence high-water mark can identify late completions.
"""
from collections import defaultdict
from hashlib import sha256
import json
from math import isfinite

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .adjustment import CLASSES
from .common import FINANCE
from .consumption import identity, timestamp
from .consumption_line import clean_defaults, measure
from .control import COMMON, Control, REVIEW, MANAGER, decision, reason_required, relation


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def capture(site):
    location = site.location_id.id
    lines = site.env['stock.move.line'].sudo().search([
        ('state', '=', 'done'), ('company_id', '=', site.company_id.id),
        '|', ('location_id', '=', location), ('location_dest_id', '=', location)], order='id')
    lines = lines.filtered(lambda ml: ml.location_id != ml.location_dest_id and ml.quantity_product_uom)
    members = {str(ml.id): digest([ml.move_id.id, ml.product_id.id, ml.uom_id.id, ml.quantity,
        ml.quantity_product_uom, ml.location_id.id, ml.location_dest_id.id, ml.lot_id.id, ml.owner_id.id,
        ml.package_id.id, ml.result_package_id.id, ml.date, ml.move_id.date, ml.move_id.is_scrap,
        ml.move_id.is_inventory, ml.move_id.origin_returned_move_id.id]) for ml in lines}
    buckets = site.env['stock.quant'].sudo()._read_group([
        ('location_id', '=', location), ('company_id', '=', site.company_id.id)],
        ['product_id', 'lot_id', 'package_id', 'owner_id'], ['quantity:sum', 'reserved_quantity:sum'])
    stock = sorted((p.id, l.id, pkg.id, owner.id, qty, reserved)
                   for p, l, pkg, owner, qty, reserved in buckets if qty or reserved)
    return lines, members, stock


class Opening(models.Model):
    _name = 'gt.smc.opening'
    _inherit = 'gt.smc.control'
    _description = 'Verified opening inventory'
    _key = 'opening_id'
    _prefix = 'OPN'
    state = fields.Selection(COMMON, default='draft', required=True, index=True, readonly=True, tracking=True)
    _editors = ('controller', 'supervisor', 'engineer')
    _purposes = {'submitted': 'Review opening inventory'}

    effective_datetime = fields.Datetime(readonly=True, index=True)
    line_ids = fields.One2many('gt.smc.opening.line', 'opening_id', readonly=True)
    evidence_ids = fields.One2many('gt.smc.evidence', 'opening_id')
    members = fields.Json(readonly=True)
    fingerprint = fields.Char(readonly=True)
    _one_baseline = models.UniqueIndex("(site_id) WHERE state='approved'", 'A baseline already exists for this site.')

    def _capture(self):
        self._proof()
        if self.sudo().search_count([('site_id', '=', self.site_id.id), ('state', '=', 'approved')]):
            raise UserError(_('An opening baseline already exists.'))
        if self.env['gt.smc.reconciliation'].sudo().search_count([
                ('site_id', '=', self.site_id.id), ('state', 'in', ['reconciled', 'exceptions']),
                ('missing_baseline', '=', False)]):
            raise UserError(_('A reviewed reconciliation already established the opening basis.'))
        if self.env['gt.smc.movement.review'].sudo().search_count([
                ('site_id', '=', self.site_id.id), ('state', '!=', 'approved')], limit=1):
            raise UserError(_('Resolve outstanding external movement reviews before adopting a baseline.'))
        lines, members, stock = capture(self.site_id)
        values = []
        for p, l, pkg, owner, qty, reserved in stock:
            product = self.env['product.product'].browse(p)
            lot = self.env['stock.lot'].sudo().browse(l)
            if (owner or not isfinite(qty) or qty < 0 or not product.is_storable
                    or product.company_id and product.company_id != self.company_id
                    or bool(product.tracking) != bool(lot) or lot and lot.product_id != product
                    or lot.company_id and lot.company_id != self.company_id
                    or product.tracking == 'serial' and qty != 1):
                raise UserError(_('Resolve negative, consigned or inconsistent tracked inventory before opening.'))
            values.append(dict(opening_id=self.id, product_id=p, normalized_uom_id=product.uom_id.id,
                               lot_id=l, package_id=pkg, opening_qty=qty))
        return members, values

    def _prepare_submission(self):
        members, values = self._capture()
        if values:
            self.env['gt.smc.opening.line']._generate(values)
        return dict(members=members, fingerprint=digest([members, values]), data={'rows': len(values)})

    def _prepare_approval(self):
        members, values = self._capture()
        if digest([members, values]) != self.fingerprint:
            raise UserError(_('Inventory changed during review. Cancel this opening and resubmit a current capture.'))
        return dict(effective_datetime=fields.Datetime.now(), data={'rows': len(values), 'cutoff': self.fingerprint})


class Snapshot(models.AbstractModel):
    _name = 'gt.smc.snapshot'
    _description = 'Calculated inventory history'

    @api.model
    def _generate(self, values):
        return super(Snapshot, clean_defaults(self.sudo())).create(values)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Only a verified capture may generate inventory history.'))

    def write(self, vals):
        raise AccessError(_('Snapshot quantities are immutable.'))

    def unlink(self):
        raise AccessError(_('Snapshot history is protected.'))


class OpeningLine(models.Model):
    _name = 'gt.smc.opening.line'
    _inherit = 'gt.smc.snapshot'
    _description = 'Opening inventory detail'
    _rec_name = 'product_id'

    opening_id = relation('opening', required=True)
    company_id = fields.Many2one(related='opening_id.company_id', store=True, index=True)
    site_id = fields.Many2one(related='opening_id.site_id', store=True, index=True)
    product_id = fields.Many2one('product.product', required=True, ondelete='restrict', index=True)
    normalized_uom_id = fields.Many2one('uom.uom', required=True, ondelete='restrict')
    opening_qty = measure(readonly=True)
    lot_id = fields.Many2one('stock.lot', ondelete='restrict')
    lot_name = fields.Char(related='lot_id.name')
    package_id = fields.Many2one('stock.package', ondelete='restrict')


def kind(site, ml):
    m = ml.move_id
    incoming = ml.location_dest_id == site.location_id
    if (m.company_id != site.company_id or ml.product_id != m.product_id or ml.picking_id != m.picking_id
            or ml.owner_id or m.state != 'done' or ml.location_dest_id != m.location_dest_id):
        return 'external'
    issue, ret = m.gt_smc_issue_line_id, m.gt_smc_return_line_id
    usage, adj = m.gt_smc_consumption_line_id, m.gt_smc_adjustment_line_id
    if sum(bool(v) for v in (issue, ret, usage, adj)) != 1:
        return 'external'
    line = issue or ret or usage or adj
    if line.site_id != site or line.product_id != m.product_id:
        return 'external'
    if issue and incoming and issue.issue_id == m.picking_id.gt_smc_issue_id and ml.location_id._child_of(
            issue.issue_id.source_location_id) and issue.issue_id.state in ('issued', 'partially_issued', 'closed_partial'):
        return 'gross_issued_qty'
    if ml.location_id != m.location_id:
        return 'external'
    if (ret and not incoming and ret.return_id == m.picking_id.gt_smc_return_id
            and ret.return_id.state in ('returned', 'partial', 'closed_partial')
            and m.location_dest_id == ret.return_id.destination_location_id and ml.lot_id == m.gt_smc_return_lot_id):
        return 'returned_qty'
    if (usage and not incoming and usage.consumption_id == m.gt_smc_consumption_id
            and usage.consumption_id.state == 'posted' and ml.lot_id == m.gt_smc_consumption_lot_id):
        if m.is_scrap and m.gt_smc_consumption_type == 'wastage' and m.location_dest_id == site.wastage_location_id:
            return 'gross_wastage_qty'
        if not m.is_scrap and m.gt_smc_consumption_type == 'installed' and m.location_dest_id == site.consumption_location_id:
            return 'gross_installed_qty'
    if (adj and incoming and adj.adjustment_id.state == 'posted' and adj.adjustment_id == m.picking_id.gt_smc_adjustment_id
            and adj.original_stock_move_id == m.origin_returned_move_id and ml.lot_id == adj.lot_id
            and ml.location_id == adj.original_stock_move_id.location_dest_id):
        return adj.adjustment_id.adjustment_type + '_reversal_qty'
    return 'external'


class MovementReview(models.Model):
    _name = 'gt.smc.movement.review'
    _inherit = 'gt.smc.control'
    _description = 'External movement explanation'
    _key = 'review_id'
    _prefix = 'EXT'
    state = fields.Selection(COMMON, default='draft', required=True, index=True, readonly=True, tracking=True)
    _inputs = {'classification', 'explanation'}
    _purposes = {'submitted': 'Approve external movement explanation', 'draft': 'Investigate external movement'}

    stock_move_id = fields.Many2one('stock.move', readonly=True, required=True, ondelete='restrict', index=True)
    stock_move_line_id = fields.Many2one('stock.move.line', readonly=True, required=True, ondelete='restrict', index=True)
    product_id = fields.Many2one('product.product', readonly=True, index=True)
    normalized_qty = measure(readonly=True)
    movement_direction = fields.Selection([('in', 'Inbound'), ('out', 'Outbound')], readonly=True)
    movement_type = fields.Char(readonly=True)
    movement_date = fields.Datetime(readonly=True, index=True)
    source_name = fields.Char(readonly=True)
    destination_name = fields.Char(readonly=True)
    lot_name = fields.Char(readonly=True)
    fingerprint = fields.Char(readonly=True)
    classification = fields.Selection(CLASSES)
    explanation = fields.Text()
    evidence_ids = fields.One2many('gt.smc.evidence', 'review_id')
    _one_review = models.Constraint('UNIQUE(site_id,stock_move_line_id)', 'This movement is already under review.')

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Generate external movement reviews through reconciliation.'))

    @api.model
    def _discover(self, site, lines, members):
        vals = []
        for ml in lines:
            m = ml.move_id
            category = ('Native scrap' if m.is_scrap else 'Inventory adjustment' if m.is_inventory else
                        'Legacy return' if m.origin_returned_move_id else 'External movement')
            vals.append(dict(name=self._number(site.company_id), site_id=site.id, company_id=site.company_id.id,
                stock_move_id=m.id, stock_move_line_id=ml.id, product_id=ml.product_id.id,
                normalized_qty=ml.quantity_product_uom, movement_date=ml.date, movement_type=category,
                source_name=ml.location_id.complete_name, destination_name=ml.location_dest_id.complete_name,
                lot_name=ml.lot_id.name,
                movement_direction='in' if ml.location_dest_id == site.location_id else 'out',
                fingerprint=members[str(ml.id)]))
        if vals:
            for doc in super(Control, clean_defaults(self)).create(vals):
                doc._activities()

    def _verify_movement(self):
        ml = self.sudo().stock_move_line_id
        _, members, _stock = capture(self.site_id)
        if members.get(str(ml.id)) != self.fingerprint or kind(self.site_id, ml) != 'external':
            raise UserError(_('Movement identity changed. Investigate the original stock record.'))

    def action_submit(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._check(('draft', 'rejected'), REVIEW)
            self._verify_movement()
            reason_required(self, self.explanation)
            if not self.classification or self.classification == 'unresolved':
                raise UserError(_('Choose a verified explanation before submission.'))
            self._proof()
            self._change('submitted', 'movement_reviewed', self.explanation, move=self.stock_move_id,
                         submitted_by=self.env.uid, submitted_at=fields.Datetime.now())
        return True

    def action_approve(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._check(('submitted',), MANAGER, True)
            self._verify_movement()
            self._proof()
            self._change('approved', 'movement_approved', self.explanation, move=self.stock_move_id,
                         data={'quantity': self.normalized_qty, 'class': self.classification},
                         approved_by=self.env.uid, approved_at=fields.Datetime.now())
        return True

    def action_cancel(self, reason=None):
        raise UserError(_('Unexplained stock movements must remain visible.'))

    def action_reject(self, reason=None):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._check(('submitted',), MANAGER, True)
            if reason is None:
                return decision(self, 'reject')
            reason_required(self, reason)
            self._change('draft', 'movement_rejected', reason, rejection_reason=reason,
                         rejected_at=fields.Datetime.now(), rejected_by=self.env.uid)
        return True


class Reconciliation(models.Model):
    _name = 'gt.smc.reconciliation'
    _inherit = 'gt.smc.control'
    _description = 'Site Reconciliation'
    _prefix = 'REC'
    _key = 'reconciliation_id'
    _purposes = {'review': 'Review site balances and investigate discrepancies'}

    state = fields.Selection([('draft', 'Draft'), ('review', 'In Review'), ('reconciled', 'Reconciled'),
        ('exceptions', 'Closed With Exceptions'), ('cancelled', 'Cancelled')], required=True, default='draft',
        index=True, tracking=True, readonly=True)
    reconciliation_datetime = fields.Datetime(readonly=True, index=True)
    opening_id = relation('opening', readonly=True)
    prepared_by = identity()
    prepared_at = timestamp()
    reviewed_by = identity()
    reviewed_at = timestamp()
    exception_reason = fields.Text(readonly=True)
    line_ids = fields.One2many('gt.smc.reconciliation.line', 'reconciliation_id', readonly=True)
    evidence_ids = fields.One2many('gt.smc.evidence', 'reconciliation_id')
    fingerprint = fields.Char(readonly=True)
    members = fields.Json(readonly=True)
    explanation_refs = fields.Json(readonly=True)
    discrepancy_count = fields.Integer(readonly=True)
    unclassified_movement_count = fields.Integer(readonly=True)
    missing_baseline = fields.Boolean(readonly=True)
    stale = fields.Boolean(compute='_compute_stale')

    def _basis(self):
        site = self.site_id
        opening = self.env['gt.smc.opening'].search([('site_id', '=', site.id), ('state', '=', 'approved')])
        lines, members, stock = capture(site)
        reviews = self.env['gt.smc.movement.review'].search([('site_id', '=', site.id)], order='id')
        corrections = self.env['gt.smc.adjustment'].search([
            ('site_id', '=', site.id), ('state', '=', 'posted'), ('review_id', '!=', False)], order='posting_datetime,id')
        plan = site._effective_plan()
        fingerprint = digest([opening.id, plan.id, members, stock, [(r.id, r.state) for r in reviews], corrections.ids])
        return opening, lines, members, stock, reviews, corrections, plan, fingerprint

    def _stale(self):
        return self.fingerprint != self._basis()[-1] or bool(self.sudo().search_count([
            ('site_id', '=', self.site_id.id), ('id', '>', self.id),
            ('state', 'in', ['reconciled', 'exceptions'])], limit=1))

    def _compute_stale(self):
        for doc in self:
            doc.stale = bool(doc.fingerprint and doc._stale())

    def _calculate(self, preview=False):
        opening, lines, members, stock, reviews, corrections, plan, fingerprint = self._basis()
        before = opening.members or {}
        missing = (not opening and self.site_id.opening_required) or any(
            members.get(key) != value for key, value in before.items())
        totals = defaultdict(lambda: defaultdict(float))
        last = self.search([('site_id', '=', self.site_id.id), *([] if preview else [('id', '<', self.id)]),
                            ('state', 'in', ['reconciled', 'exceptions'])], order='id desc', limit=1)
        for row in last.line_ids:
            if row.count_discrepancy_qty or row.recount_required and not row.count_recorded:
                totals[row.product_id.id]['recount_required'] = True
        for line in opening.line_ids:
            totals[line.product_id.id]['opening_qty'] += line.opening_qty
        for p, lot, pkg, owner, qty, reserved in stock:
            totals[p]['physical_on_hand_qty'] += qty
            totals[p]['reserved_qty'] += reserved
            if not owner and not pkg:
                totals[p]['available_qty'] += qty - reserved
        mapping = {r.stock_move_line_id.id: r for r in reviews}
        amendments = {c.review_id.id: c for c in corrections}
        new, refs = [], {}
        for ml in lines:
            if str(ml.id) in before:
                continue
            row = totals[ml.product_id.id]
            field = kind(self.site_id, ml)
            qty = ml.quantity_product_uom
            if field != 'external':
                row[field] += qty
                continue
            incoming = ml.location_dest_id == self.site_id.location_id
            row['unclassified_inbound_qty' if incoming else 'unclassified_outbound_qty'] += qty
            review = mapping.get(ml.id)
            if missing and not opening:
                # Pre-adoption movements may belong to a forthcoming baseline.
                # Do not schedule reviews that would outlive the cutoff.
                row['unresolved_count'] += 1
                continue
            if not review:
                new.append(ml)
            amendment = amendments.get(review.id) if review else None
            if (review and review.state == 'approved' and review.fingerprint == members[str(ml.id)]
                    and (not amendment or amendment.classification != 'unresolved')):
                row['explained_external_net_qty'] += qty if incoming else -qty
                refs[str(ml.id)] = [review.id, amendment.id if amendment else False]
            else:
                row['unresolved_count'] += 1
        if new and not preview:
            self.env['gt.smc.movement.review']._discover(self.site_id, new, members)
            fingerprint = self._basis()[-1]
        rates = defaultdict(set)
        for line in (() if preview and not any(self.env.user.has_group(g) for g in FINANCE.split(',')) else plan.sudo().line_ids):
            rates[line.product_id.id].add(line.normalized_budget_rate)
        values = []
        for product in self.env['product.product'].browse(sorted(totals)):
            row = totals[product.id]
            unit = product.uom_id
            row['net_installed_qty'] = row['gross_installed_qty'] - row['installed_reversal_qty']
            row['net_wastage_qty'] = row['gross_wastage_qty'] - row['wastage_reversal_qty']
            row['net_consumption_qty'] = row['net_installed_qty'] + row['net_wastage_qty']
            expected = row['opening_qty'] + row['gross_issued_qty'] - row['net_consumption_qty'] - row['returned_qty']
            diff = unit.round(row['physical_on_hand_qty'] - expected)
            residual = unit.round(diff - row['explained_external_net_qty'])
            coverage = unit.round(diff - row['unclassified_inbound_qty'] + row['unclassified_outbound_qty'])
            if coverage and not opening:
                missing = True
            status = ('missing' if missing else 'investigate' if coverage else 'shortage' if residual < 0
                      else 'surplus' if residual > 0 else 'unresolved' if row['unresolved_count']
                      else 'explained' if diff else 'matched')
            options = rates[product.id]
            rate = next(iter(options)) if len(options) == 1 else False
            values.append(dict(row, reconciliation_id=self.id, product_id=product.id, product_uom_id=unit.id,
                discrepancy_qty=diff, expected_balance_qty=expected, residual_discrepancy_qty=residual,
                adjusted_expected_qty=expected + row['explained_external_net_qty'], coverage_difference=coverage,
                discrepancy_status=status, cost_basis='available' if len(options) == 1 else 'ambiguous' if options else 'missing',
                budget_unit_rate=rate, estimated_discrepancy_value=self.company_id.currency_id.round(diff * rate)))
        return values, dict(opening_id=opening.id, fingerprint=fingerprint, members=members, explanation_refs=refs,
                            missing_baseline=missing, discrepancy_count=sum(bool(r['discrepancy_qty']) for r in values),
                            unclassified_movement_count=sum(r.get('unresolved_count', 0) for r in values))

    def action_generate(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._check(('draft', 'review'), REVIEW)
            values, header = self._calculate()
            previous = {l.product_id.id: l for l in self.line_ids}
            for v in values:
                old = previous.get(v['product_id'])
                if old:
                    v['investigation_notes'] = old.investigation_notes
                    if old.count_recorded and old.physical_on_hand_qty == v['physical_on_hand_qty']:
                        v.update(count_recorded=True, counted_qty=old.counted_qty)
                    elif old.count_recorded or old.recount_required:
                        v.update(recount_required=True)
            if self.line_ids:
                super(Snapshot, self.line_ids.sudo()).unlink()
            if values:
                self.env['gt.smc.reconciliation.line']._generate(values)
            now = fields.Datetime.now()
            self._change('review', 'reconciliation_generated', data={'cutoff': header['fingerprint']},
                         reconciliation_datetime=now, prepared_by=self.env.uid, prepared_at=now, **header)
            if self.discrepancy_count or self.unclassified_movement_count or self.missing_baseline:
                self._event('discrepancy_found', data={'products': self.discrepancy_count,
                                                       'unresolved': self.unclassified_movement_count})
            self.invalidate_recordset(['stale'])
        return True

    def write(self, vals):
        if self and all(d.state == 'review' for d in self) and set(vals) <= {'evidence_ids', 'line_ids', 'notes'}:
            with self.env.cr.savepoint():
                self._check(('review',), REVIEW)
                if any(cmd[0] != fields.Command.UPDATE or cmd[1] not in self.line_ids.ids for cmd in vals.get('line_ids', [])):
                    raise AccessError(_('Only update investigation details.'))
                return self._save(**vals)
        return super().write(vals)

    def _finish(self, exceptions, reason=None):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._check(('review',), MANAGER)
            if self._stale():
                raise UserError(_('New inventory or review activity detected. Refresh the reconciliation.'))
            if exceptions:
                if reason is None:
                    return decision(self, 'close_exceptions')
                reason_required(self, reason)
            elif self.missing_baseline or self.unclassified_movement_count or any(
                    l.residual_discrepancy_qty or l.coverage_difference or l.count_discrepancy_qty
                    or l.recount_required and not l.count_recorded for l in self.line_ids):
                raise UserError(_('Resolve the opening basis, external movements and remaining differences first.'))
            self._change('exceptions' if exceptions else 'reconciled',
                         'reconciliation_exceptions' if exceptions else 'reconciliation_completed', reason,
                         exception_reason=reason, reviewed_by=self.env.uid, reviewed_at=fields.Datetime.now())
        return True

    def action_reconcile(self):
        return self._finish(False)

    def action_close_exceptions(self, reason=None):
        return self._finish(True, reason)

    def _cancellable(self):
        return ('review',)

    def action_reviews(self):
        self.ensure_one()
        self.check_access('read')
        return dict(type='ir.actions.act_window', res_model='gt.smc.movement.review', view_mode='list,form',
                    domain=[('site_id', '=', self.site_id.id),
                            ('stock_move_line_id', 'in', [int(k) for k in self.members or {}])])

    def action_movements(self):
        self.ensure_one()
        self.check_access('read')
        self.env['stock.move.line'].check_access('read')
        period = set(self.members or {}) - set(self.opening_id.members or {})
        return dict(type='ir.actions.act_window', res_model='stock.move.line', view_mode='list,form',
                    name=_('Movements in this reconciliation'), domain=[('id', 'in', list(map(int, period)))],
                    context={'create': False, 'edit': False, 'delete': False})


class ReconciliationLine(models.Model):
    _name = 'gt.smc.reconciliation.line'
    _inherit = 'gt.smc.snapshot'
    _description = 'Site balance and discrepancy'
    _rec_name = 'product_id'

    reconciliation_id = relation('reconciliation', required=True)
    company_id = fields.Many2one(related='reconciliation_id.company_id', store=True, index=True)
    site_id = fields.Many2one(related='reconciliation_id.site_id', store=True, index=True)
    product_id = fields.Many2one('product.product', required=True, index=True, ondelete='restrict')
    product_uom_id = fields.Many2one('uom.uom', required=True, ondelete='restrict')
    opening_qty = measure(readonly=True)
    gross_issued_qty = measure(readonly=True)
    gross_installed_qty = measure(readonly=True)
    gross_wastage_qty = measure(readonly=True)
    installed_reversal_qty = measure(readonly=True)
    wastage_reversal_qty = measure(readonly=True)
    net_installed_qty = measure(readonly=True)
    net_wastage_qty = measure(readonly=True)
    net_consumption_qty = measure(readonly=True)
    returned_qty = measure(readonly=True)
    expected_balance_qty = measure(readonly=True)
    physical_on_hand_qty = measure(readonly=True)
    reserved_qty = measure(readonly=True)
    available_qty = measure(readonly=True)
    unclassified_inbound_qty = measure(readonly=True)
    unclassified_outbound_qty = measure(readonly=True)
    explained_external_net_qty = measure(readonly=True)
    adjusted_expected_qty = measure(readonly=True)
    residual_discrepancy_qty = measure(readonly=True)
    discrepancy_qty = measure(readonly=True)
    coverage_difference = measure(readonly=True)
    unresolved_count = fields.Integer(readonly=True)
    discrepancy_status = fields.Selection([('matched', 'Matched'), ('explained', 'Explained'), ('shortage', 'Shortage'),
        ('surplus', 'Surplus'), ('missing', 'Missing baseline'), ('investigate', 'Investigation required'),
        ('unresolved', 'Unclassified movement')], index=True, readonly=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    cost_basis = fields.Selection([('available', 'Available'), ('ambiguous', 'Ambiguous rates'),
                                   ('missing', 'Cost basis unavailable')], groups=FINANCE, readonly=True)
    budget_unit_rate = fields.Float(digits=0, groups=FINANCE, readonly=True, aggregator=False)
    estimated_discrepancy_value = fields.Monetary(groups=FINANCE, readonly=True, aggregator=False)
    investigation_notes = fields.Text()
    recount_required = fields.Boolean(readonly=True)
    count_recorded = fields.Boolean()
    counted_qty = measure()
    count_discrepancy_qty = measure(compute='_count_difference', store=True)

    @api.depends('count_recorded', 'counted_qty', 'physical_on_hand_qty')
    def _count_difference(self):
        for line in self:
            line.count_discrepancy_qty = line.product_uom_id.round(
                line.counted_qty - line.physical_on_hand_qty) if line.count_recorded else 0

    def write(self, vals):
        if set(vals) - {'investigation_notes', 'count_recorded', 'counted_qty'}:
            raise AccessError(_('Only record investigation notes or independent counts.'))
        with self.env.cr.savepoint():
            self.reconciliation_id._check(('review',), REVIEW)
            if 'count_recorded' in vals and not vals['count_recorded'] and any(self.mapped('count_recorded')):
                raise UserError(_('Record a verified recount instead of discarding a stock observation.'))
            result = super(Snapshot, self).write(vals)
            for line in self:
                if line.counted_qty < 0 or not isfinite(line.counted_qty):
                    raise UserError(_('Enter a finite, nonnegative observed count.'))
                line.reconciliation_id._event('investigation_recorded', reason=line.investigation_notes,
                    data={'product': line.product_id.id, 'count': line.counted_qty if line.count_recorded else None})
            return result
