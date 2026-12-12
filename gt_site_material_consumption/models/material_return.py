from collections import defaultdict
from math import isfinite

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .consumption_line import measure, normalize
from .control import COMMON, MANAGER, decision, reason_required, relation

OPEN = ('approved', 'in_progress', 'partial')


def check_stock(site, products, required):
    """Subtract unrelated reservations only. Every active return contributes
    its full outstanding authorization, including its own reserved subset."""
    domain = [('site_id', '=', site.id), ('product_id', 'in', products.ids)]
    lines = site.env['gt.smc.return.line'].sudo().search(domain + [('return_id.state', 'in', OPEN)])
    for line in lines:
        for lot, qty in line._outstanding().items():
            required[line.product_id.id, lot] += qty
    reserved = defaultdict(float)
    for ml in lines.stock_move_ids.filtered(lambda m: m.state not in ('done', 'cancel')).move_line_ids:
        if not ml.owner_id and not ml.package_id and ml.location_id == site.location_id:
            reserved[ml.product_id.id, ml.lot_id.id] += ml.quantity_product_uom
    quants = site.env['stock.quant'].sudo().search([
        ('location_id', '=', site.location_id.id), ('company_id', '=', site.company_id.id),
        ('product_id', 'in', products.ids), ('owner_id', '=', False), ('package_id', '=', False)], order='id')
    if quants:
        quants.flush_recordset()
        site.env.cr.execute('SELECT id FROM stock_quant WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(quants.ids)])
        quants.invalidate_recordset()
    physical, free = defaultdict(float), defaultdict(float)
    for q in quants:
        key = q.product_id.id, q.lot_id.id
        physical[key] += q.quantity
        free[key] += q.quantity - q.reserved_quantity
    serials = set(products.filtered(lambda p: p.tracking == 'serial').ids)
    serial_ids = [lot for (product, lot), qty in required.items() if product in serials and qty > 0]
    if serial_ids:
        history = site.env['stock.move.line'].sudo().search([
            ('state', '=', 'done'), ('lot_id', 'in', serial_ids), ('quantity', '>', 0),
            '|', ('location_id', '=', site.location_id.id), ('location_dest_id', '=', site.location_id.id)],
            order='date,id')
        withdrawn = set()
        for detail in history:
            move = detail.move_id
            if move.gt_smc_consumption_line_id or move.gt_smc_return_line_id:
                withdrawn.add(detail.lot_id.id)
            elif move.gt_smc_issue_line_id or move.gt_smc_adjustment_line_id.adjustment_id.state == 'posted':
                withdrawn.discard(detail.lot_id.id)
        if withdrawn:
            raise UserError(site.env._('This serial requires a completed reissue or verified reversal.'))
    for key, qty in required.items():
        if qty > 0 and (min(physical[key], free[key] + reserved[key]) < qty - 1e-9
                        or key[0] in serials and (qty != 1 or physical[key] != 1)):
            raise UserError(site.env._('Insufficient eligible site stock. Check reservations, commitments and tracking. Unpack stock first and exclude third-party stock.'))


class MaterialReturn(models.Model):
    _name = 'gt.smc.return'
    _inherit = 'gt.smc.control'
    _description = 'Unused Material Return'
    _prefix = 'RET'
    _key = 'return_id'
    _editors = ('engineer', 'supervisor', 'manager')
    _approvers = ('supervisor', 'manager')
    _inputs = {'return_date', 'return_reason', 'line_ids'}
    _purposes = {'submitted': 'Review unused material return', 'approved': 'Create return transfer',
                 'partial': 'Complete partial return', 'in_progress': 'Validate return transfer'}

    warehouse_id = fields.Many2one(related='site_id.warehouse_id', store=True)
    picking_type_id = fields.Many2one('stock.picking.type', readonly=True, ondelete='restrict', check_company=True)
    source_location_id = fields.Many2one('stock.location', readonly=True, ondelete='restrict', check_company=True)
    destination_location_id = fields.Many2one('stock.location', readonly=True, ondelete='restrict', check_company=True)
    return_date = fields.Date(default=fields.Date.context_today, required=True, index=True)
    return_reason = fields.Text(required=True)
    partial_closure_reason = fields.Text(readonly=True)
    line_ids = fields.One2many('gt.smc.return.line', 'return_id')
    evidence_ids = fields.One2many('gt.smc.evidence', 'return_id')
    picking_ids = fields.One2many('stock.picking', 'gt_smc_return_id', readonly=True)
    picking_count = fields.Integer(compute='_count', compute_sudo=True)
    first_return_date = fields.Datetime(readonly=True)
    last_return_date = fields.Datetime(readonly=True)
    state = fields.Selection(COMMON + [('in_progress', 'In Progress'), ('partial', 'Partially Returned'),
        ('returned', 'Returned'), ('closed_partial', 'Closed Partial')], default='draft', required=True,
        readonly=True, index=True, tracking=True)

    @api.depends('picking_ids')
    def _count(self):
        for doc in self:
            doc.picking_count = len(doc.picking_ids)

    def _validate_draft(self):
        for doc in self:
            doc.site_id._validate_return()
            reason_required(self, doc.return_reason)
            doc.line_ids._validate()

    def write(self, vals):
        if len(self) == 1 and self.state == 'submitted' and set(vals) == {'line_ids'}:
            with self.env.cr.savepoint():
                self._check(('submitted',), self._approvers, True)
                for command in vals['line_ids']:
                    if (command[0] != fields.Command.UPDATE or command[1] not in self.line_ids.ids
                            or set(command[2]) != {'approved_qty'}):
                        raise UserError(_('Only reduce approved quantities during review.'))
                return self._save(**vals)
        return super().write(vals)

    def _verify(self, stock=True):
        self._validate_draft()
        self._proof(self.site_id.require_return_evidence)
        if not self.line_ids:
            raise UserError(_('Specify the materials to return.'))
        demand = defaultdict(float)
        for line in self.line_ids:
            if line.product_id.tracking and not self.site_id.return_picking_type_id.use_existing_lots:
                raise UserError(_('Use an internal operation supporting existing lots and serial numbers.'))
            line._validate_original()
            for lot, qty in line._approved().items():
                if self.state not in OPEN:
                    demand[line.product_id.id, lot] += qty
        if stock:
            usage = self.env['gt.smc.consumption.line'].sudo().search([
                ('site_id', '=', self.site_id.id), ('product_id', 'in', self.line_ids.product_id.ids),
                ('consumption_id.state', '=', 'approved')])
            for line, kind, lot, qty in usage._parts():
                demand[line.product_id.id, lot] += qty
            check_stock(self.site_id, self.line_ids.product_id, demand)

    def _prepare_submission(self):
        for line in self.line_ids:
            line._save(approved_qty=line.requested_qty)
        self._verify(False)
        return {}

    def _prepare_approval(self):
        self._verify()
        return dict(picking_type_id=self.site_id.return_picking_type_id.id, source_location_id=self.site_id.location_id.id,
                    destination_location_id=self.site_id.return_location_id.id,
                    data={str(l.id): l.normalized_approved_qty for l in self.line_ids})

    def action_reset_draft(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._check(('rejected',), self._editors)
            self.line_ids._save(approved_qty=0)
            self._change('draft', 'return_draft', rejected_by=False, rejected_at=False, rejection_reason=False,
                         submitted_at=False, submitted_by=False)
        return True

    def _cancellable(self):
        return ('approved', 'in_progress')

    def _cancel_operations(self):
        if self.state != 'partial' and any(self.line_ids.mapped('normalized_returned_qty')):
            raise UserError(_('A completed return cannot be cancelled.'))
        remaining = self.sudo().picking_ids.filtered(lambda p: p.state not in ('done', 'cancel'))
        if remaining:
            from .return_stock import authorized
            # Manager decision only releases outstanding reservations.
            with authorized(self):
                remaining.action_cancel()
        if self.state in OPEN:
            for line in self.line_ids:
                line._save(cancelled_qty=line.remaining_qty)

    def action_close_partial(self, reason=None):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._check(('partial',), MANAGER)
            if reason is None:
                return decision(self, 'close_partial')
            reason_required(self, reason)
            self._cancel_operations()
            self._change('closed_partial', 'return_closed_partial', reason, partial_closure_reason=reason)
        return True

    def action_site_stock(self):
        self.check_access('read')
        return self.site_id.action_site_stock()

    def action_issues(self):
        self.ensure_one()
        self.check_access('read')
        return dict(type='ir.actions.act_window', res_model='gt.smc.issue', view_mode='list,form',
                    domain=[('id', 'in', self.line_ids.original_issue_line_id.issue_id.ids)])

    def action_transfers(self):
        self.ensure_one()
        self.check_access('read')
        self.env['stock.picking'].check_access('read')
        return dict(type='ir.actions.act_window', res_model='stock.picking', view_mode='list,form',
                    domain=[('gt_smc_return_id', '=', self.id)])


class ReturnLine(models.Model):
    _name = 'gt.smc.return.line'
    _inherit = 'gt.smc.control.line'
    _description = 'Material Return Line'
    _rec_name = 'product_id'
    _parent = 'return_id'
    _inputs = {'product_id', 'product_uom_id', 'requested_qty', 'return_reason', 'original_issue_line_id',
               'original_stock_move_id', 'allocation_ids', 'notes'}

    return_id = relation('return', required=True)
    company_id = fields.Many2one(related='return_id.company_id', store=True, index=True)
    site_id = fields.Many2one(related='return_id.site_id', store=True, index=True)
    product_id = fields.Many2one('product.product', required=True, index=True, check_company=True, ondelete='restrict',
        domain="[('is_storable','=',True), ('company_id','in',[False, company_id])]")
    product_uom_id = fields.Many2one('uom.uom', required=True, ondelete='restrict')
    normalized_uom_id = fields.Many2one(related='product_id.uom_id', store=True)
    original_issue_line_id = relation('issue.line', check_company=True,
        domain="[('site_id','=',site_id), ('product_id','=',product_id), ('issue_id.state','in',['issued','partially_issued','closed_partial'])]")
    original_stock_move_id = fields.Many2one('stock.move', ondelete='restrict', check_company=True,
        domain="[('state','=','done'), ('gt_smc_issue_line_id','=',original_issue_line_id)]")
    requested_qty = measure(required=True)
    normalized_requested_qty = measure(compute='_normalized', store=True)
    approved_qty = measure()
    normalized_approved_qty = measure(compute='_normalized', store=True)
    returned_qty = measure(compute='_actual', compute_sudo=True)
    normalized_returned_qty = measure(compute='_actual', compute_sudo=True)
    reserved_qty = measure(compute='_actual', compute_sudo=True)
    remaining_qty = measure(compute='_actual', compute_sudo=True)
    cancelled_qty = measure(readonly=True)
    return_reason = fields.Char(required=True)
    notes = fields.Text()
    allocation_ids = fields.One2many('gt.smc.return.allocation', 'return_line_id')
    stock_move_ids = fields.One2many('stock.move', 'gt_smc_return_line_id', readonly=True)
    _product_once = models.Constraint('UNIQUE(return_id,product_id)', 'Combine duplicate return products.')

    @api.onchange('product_id')
    def _onchange_product(self):
        self.product_uom_id = self.product_id.uom_id

    @api.depends('product_id', 'product_uom_id', 'requested_qty', 'approved_qty')
    def _normalized(self):
        for line in self:
            unit, base = line.product_uom_id, line.normalized_uom_id
            for kind in ('requested_qty', 'approved_qty'):
                line['normalized_' + kind] = normalize(unit, base, line[kind]) if unit and base else 0

    @api.depends('stock_move_ids.quantity_product_uom', 'stock_move_ids.state', 'approved_qty', 'cancelled_qty')
    def _actual(self):
        for line in self:
            done = reserved = 0
            for move in line.stock_move_ids:
                if move.state == 'done':
                    done += move.quantity_product_uom
                elif move.state != 'cancel':
                    reserved += move.quantity_product_uom
            base, unit = line.normalized_uom_id, line.product_uom_id
            line.normalized_returned_qty = done
            line.returned_qty = base._compute_quantity(done, unit, round=False) if done else 0
            line.reserved_qty = base._compute_quantity(reserved, unit, round=False) if reserved else 0
            line.remaining_qty = line.approved_qty - line.returned_qty - line.cancelled_qty

    def write(self, vals):
        if set(vals) == {'approved_qty'}:
            with self.env.cr.savepoint():
                self.return_id._check(('submitted',), self.return_id._approvers, True)
                self._save(**vals)
                self._validate()
                return True
        return super().write(vals)

    def _validate(self):
        for line in self:
            product = line.product_id
            if (not product.active or not product.is_storable or product.type != 'consu'
                    or product.company_id and product.company_id != line.company_id):
                raise ValidationError(_('Return active inventory goods for this company.'))
            reason_required(self, line.return_reason)
            for qty in (line.requested_qty, line.approved_qty):
                base = normalize(line.product_uom_id, product.uom_id, qty)
                if abs(base - line.product_uom_id._compute_quantity(qty, product.uom_id, round=False)) > 1e-9:
                    raise UserError(_('Use a quantity representable in the inventory unit.'))
            if (line.requested_qty <= 0 or line.approved_qty > line.requested_qty
                    or line.return_id.state != 'draft' and line.approved_qty <= 0):
                raise ValidationError(_('Approval must be positive and within the requested quantity.'))
            issue = line.original_issue_line_id
            if issue and (issue.site_id != line.site_id or issue.product_id != product or not issue.normalized_issued_qty):
                raise ValidationError(_('Choose a completed issue for this site and product.'))

    def _approved(self):
        if not self.product_id.tracking:
            if self.allocation_ids:
                raise UserError(_('Do not allocate lots for untracked goods.'))
            return {False: self.normalized_approved_qty}
        self.allocation_ids._validate()
        if abs(sum(self.allocation_ids.mapped('quantity')) - self.normalized_requested_qty) > 1e-9:
            raise UserError(_('Allocate the requested inventory units by lot or serial.'))
        remaining = self.normalized_approved_qty
        result = {}
        for row in self.allocation_ids.sorted('id'):
            qty = min(remaining, row.quantity)
            if qty and self.product_id.tracking == 'serial' and qty != 1:
                raise UserError(_('Approve whole serials.'))
            if qty:
                result[row.lot_id.id] = qty
                remaining -= qty
        return result

    def _outstanding(self):
        totals = self._approved()
        for ml in self.sudo().stock_move_ids.filtered(lambda m: m.state == 'done').move_line_ids:
            lot = ml.lot_id.id
            if lot not in totals or ml.quantity_product_uom > totals[lot] + 1e-9:
                raise UserError(_('Returned quantity exceeds its authorized allocation.'))
            totals[lot] -= ml.quantity_product_uom
        return totals

    def _validate_original(self):
        origin = self.sudo().original_stock_move_id
        if not origin:
            return
        if (not self.original_issue_line_id or origin.gt_smc_issue_line_id != self.original_issue_line_id
                or origin.state != 'done' or origin.location_dest_id != self.site_id.location_id
                or origin.location_id != self.site_id.return_location_id or origin.company_id != self.company_id):
            raise UserError(_('Select an eligible completed original transfer to this site.'))
        remaining = defaultdict(float)
        for ml in origin.move_line_ids:
            remaining[ml.lot_id.id] += ml.quantity_product_uom
        for move in origin.returned_move_ids:
            if move.state == 'done':
                for ml in move.move_line_ids:
                    remaining[ml.lot_id.id] -= ml.quantity_product_uom
            elif move.state != 'cancel' and not move.gt_smc_return_line_id:
                raise UserError(_('Resolve existing native returns first.'))
        others = self.sudo().search([('original_stock_move_id', '=', origin.id), ('return_id.state', 'in', OPEN)])
        for line in others | self.sudo():
            for lot, qty in line._outstanding().items():
                remaining[lot] -= qty
        if any(q < -1e-9 for q in remaining.values()):
            raise UserError(_('The original movement has insufficient returnable stock.'))


class Allocation(models.Model):
    _name = 'gt.smc.return.allocation'
    _inherit = 'gt.smc.control.line'
    _description = 'Return tracking allocation'
    _parent = 'return_line_id'
    _inputs = {'site_stock_id', 'quantity'}

    return_line_id = fields.Many2one('gt.smc.return.line', required=True, ondelete='cascade', index=True)
    site_id = fields.Many2one(related='return_line_id.site_id', store=True, index=True)
    company_id = fields.Many2one(related='return_line_id.company_id', store=True, index=True)
    product_id = fields.Many2one(related='return_line_id.product_id')
    lot_id = fields.Many2one('stock.lot', ondelete='restrict', readonly=True)
    lot_name = fields.Char(related='lot_id.name')
    site_stock_id = fields.Many2one('gt.smc.site.stock', compute='_choice', inverse='_select',
        domain="[('site_id','=',site_id),('product_id','=',product_id),('eligible_quantity','>',0),('lot_name','!=',False)]")
    quantity = measure(required=True, default=1, string='Inventory Units')
    _lot_once = models.Constraint('UNIQUE(return_line_id,lot_id)', 'Only allocate a lot once.')

    def _documents(self, parents):
        return parents.return_id

    def _choice(self):
        for row in self:
            row.site_stock_id = False

    def _select(self):
        for row in self:
            stock = row.site_stock_id
            stock.check_access('read')
            if stock.site_id != row.site_id or stock.product_id != row.product_id or stock.eligible_quantity < row.quantity:
                raise UserError(_('Choose eligible stock for the return material.'))
            row._save(lot_id=stock.sudo().lot_id.id)

    def _validate(self):
        for row in self:
            lot = row.sudo().lot_id
            if (not lot or not row.product_id.tracking or lot.product_id != row.product_id
                    or lot.company_id and lot.company_id != row.company_id or not isfinite(row.quantity)
                    or row.quantity <= 0 or row.product_id.uom_id.round(row.quantity) != row.quantity
                    or row.product_id.tracking == 'serial' and row.quantity != 1):
                raise ValidationError(_('Check the return lot, company and inventory quantity.'))
