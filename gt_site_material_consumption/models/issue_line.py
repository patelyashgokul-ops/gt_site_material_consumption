import math
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class IssueLine(models.Model):
    _name = 'gt.smc.issue.line'
    _description = 'Site Material Issue Line'
    _check_company_auto = True
    _order = 'id'

    issue_id = fields.Many2one('gt.smc.issue', required=True, ondelete='cascade', check_company=True, index=True)
    company_id = fields.Many2one(related='issue_id.company_id', store=True, index=True)
    site_id = fields.Many2one(related='issue_id.site_id', store=True, index=True)
    plan_id = fields.Many2one(related='issue_id.plan_id')
    project_id = fields.Many2one(related='issue_id.project_id')
    plan_line_id = fields.Many2one('gt.smc.plan.line', check_company=True, ondelete='restrict', domain="[('plan_id', '=', plan_id)]")
    task_id = fields.Many2one('project.task', check_company=True, ondelete='restrict', domain="[('project_id', '=', project_id)]")
    product_id = fields.Many2one('product.product', required=True, check_company=True, ondelete='restrict', domain="[('is_storable', '=', True), ('type', '=', 'consu'), '|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    product_uom_id = fields.Many2one('uom.uom', required=True, ondelete='restrict')
    normalized_uom_id = fields.Many2one(related='product_id.uom_id', store=True)
    requested_qty = fields.Float(digits=0, min_display_digits='Product Unit', required=True, default=1)
    approved_qty = fields.Float(digits=0, min_display_digits='Product Unit', required=True)
    normalized_requested_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_quantities')
    normalized_approved_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_quantities')
    reserved_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_quantities')
    issued_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_quantities')
    remaining_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_quantities')
    quantity_discrepancy = fields.Boolean(compute='_compute_quantities', string='Check Quantities',
        help='Completed, cancelled or outstanding stock movements conflict with the approved quantity.')
    cancelled_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_quantities')
    normalized_issued_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_quantities')
    planned_qty_snapshot = fields.Float(digits=0, min_display_digits='Product Unit', readonly=True, copy=False)
    planned_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_comparisons', string='Planned Quantity')
    is_unplanned = fields.Boolean(default=False)
    unplanned_reason = fields.Text()
    stock_move_ids = fields.One2many('stock.move', 'gt_smc_issue_line_id', readonly=True)
    available_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_comparisons')
    cumulative_gross_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_comparisons', help='Completed gross issues for this site, product and task, in the issue UoM.')
    outstanding_approved_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_comparisons', help='Outstanding authorizations for this site, product and task, in the issue UoM.')
    over_plan_qty = fields.Float(digits=0, min_display_digits='Product Unit', compute='_compute_comparisons')
    notes = fields.Text()

    _product_unique = models.Constraint('UNIQUE(issue_id, product_id)', 'Use one product per issue; use separate issues for different tasks.')

    @api.depends('requested_qty', 'approved_qty', 'product_uom_id', 'product_id', 'issue_id.state',
                 'stock_move_ids.state', 'stock_move_ids.quantity', 'stock_move_ids.product_uom_qty', 'stock_move_ids.uom_id')
    def _compute_quantities(self):
        for line in self:
            unit = line.product_uom_id
            base = line.product_id.uom_id
            moves = line.sudo().stock_move_ids
            done = moves.filtered(lambda m: m.state == 'done' and not m.origin_returned_move_id and m.location_dest_id == line.issue_id.destination_location_id)
            active = moves.filtered(lambda m: m.state not in ('done', 'cancel'))
            issued = sum(m.uom_id._compute_quantity(m.quantity, unit, round=False) for m in done)
            cancelled = sum(m.uom_id._compute_quantity(m.product_uom_qty, unit, round=False) for m in moves.filtered(lambda m: m.state == 'cancel'))
            outstanding = sum(m.uom_id._compute_quantity(m.product_uom_qty, unit, round=False) for m in active)
            # Native "no backorder" leaves the unfilled demand on the done move.
            # Keep actual cancellations intact even for inconsistent legacy data.
            if line.issue_id.state in ('cancelled', 'closed_partial'):
                cancelled = max(cancelled, line.approved_qty - issued)
            elif done and not active:
                cancelled = max(cancelled, line.approved_qty - issued)
            remaining = line.approved_qty - issued - cancelled
            line.quantity_discrepancy = bool(unit and (
                unit.compare(remaining, 0) < 0 or
                (moves and unit.compare(remaining, outstanding) != 0) or
                (line.issue_id.state == 'issued' and unit.compare(issued, line.approved_qty) != 0)))
            line.issued_qty = issued
            line.cancelled_qty = cancelled
            line.reserved_qty = sum(m.uom_id._compute_quantity(m.quantity, unit, round=False) for m in active)
            line.remaining_qty = remaining
            line.normalized_issued_qty = unit._compute_quantity(issued, base, round=False) if unit and base else 0
            line.normalized_requested_qty = unit._compute_quantity(line.requested_qty, base, round=False) if unit and base else 0
            line.normalized_approved_qty = unit._compute_quantity(line.approved_qty, base, round=False) if unit and base else 0

    @api.depends('requested_qty', 'approved_qty', 'product_uom_id', 'product_id', 'plan_line_id',
                 'plan_line_id.normalized_qty', 'task_id', 'planned_qty_snapshot', 'issue_id.state',
                 'stock_move_ids.state', 'stock_move_ids.quantity')
    def _compute_comparisons(self):
        # One batched scoped read per recordset; no stock searches per material.
        sites = self.mapped('site_id')
        products = self.mapped('product_id')
        peers = self.env['gt.smc.issue.line'].sudo().search([
            ('site_id', 'in', sites.ids), ('product_id', 'in', products.ids),
            ('issue_id.state', 'in', ['approved', 'in_progress', 'partially_issued', 'issued', 'closed_partial'])])
        gross, outstanding = {}, {}
        for peer in peers:
            key = (peer.site_id.id, peer.product_id.id, peer.task_id.id)
            gross[key] = gross.get(key, 0) + peer.normalized_issued_qty
            outstanding[key] = outstanding.get(key, 0) + peer.product_uom_id._compute_quantity(peer.remaining_qty, peer.normalized_uom_id, round=False)
        quants = self.env['stock.quant'].sudo()._read_group([
            ('location_id', 'child_of', self.mapped('issue_id.source_location_id').ids),
            ('company_id', 'in', self.mapped('company_id').ids), ('product_id', 'in', products.ids), ('owner_id', '=', False),
        ], ['location_id', 'product_id'], ['quantity:sum', 'reserved_quantity:sum'])
        for line in self:
            key = (line.site_id.id, line.product_id.id, line.task_id.id)
            base, unit = line.normalized_uom_id, line.product_uom_id
            if not base or not unit:
                line.available_qty = line.cumulative_gross_qty = line.outstanding_approved_qty = 0
                line.planned_qty = line.over_plan_qty = 0
                continue
            eligible = sum(q - r for loc, product, q, r in quants if product == line.product_id and loc._child_of(line.issue_id.source_location_id) and loc.company_id == line.company_id)
            line.available_qty = base._compute_quantity(eligible, unit, round=False)
            line.cumulative_gross_qty = base._compute_quantity(gross.get(key, 0), unit, round=False)
            line.outstanding_approved_qty = base._compute_quantity(outstanding.get(key, 0), unit, round=False)
            planned = unit._compute_quantity(line.planned_qty_snapshot, base, round=False) if line.issue_id.approved_at else (line.plan_line_id.normalized_qty if line.plan_line_id else 0)
            line.planned_qty = base._compute_quantity(planned, unit, round=False)
            proposed = line.normalized_requested_qty if not line.issue_id.approved_at else 0
            line.over_plan_qty = base._compute_quantity(max(0, gross.get(key, 0) + outstanding.get(key, 0) + proposed - planned), unit, round=False)

    @api.onchange('plan_line_id')
    def _onchange_plan_line(self):
        if self.plan_line_id:
            self.product_id = self.plan_line_id.product_id
            self.task_id = self.plan_line_id.task_id
            self.product_uom_id = self.plan_line_id.product_uom_id
            self.is_unplanned = False

    @api.onchange('product_id')
    def _onchange_product(self):
        self.product_uom_id = self.product_id.uom_id

    @api.onchange('requested_qty')
    def _onchange_requested(self):
        self.approved_qty = self.requested_qty

    @api.constrains('issue_id', 'plan_line_id', 'task_id', 'product_id', 'product_uom_id', 'requested_qty', 'approved_qty', 'is_unplanned', 'unplanned_reason')
    def _validate_lines(self):
        for line in self:
            p, unit = line.product_id, line.product_uom_id
            if not p.active or p.type != 'consu' or not p.is_storable or p.company_id and p.company_id != line.company_id:
                raise ValidationError(_('Use active inventory goods from the issue company or shared products.'))
            if not unit.active or not unit._has_common_reference(p.uom_id) or not math.isfinite(unit.factor) or unit.factor <= 0:
                raise ValidationError(_('Use a compatible active product unit of measure.'))
            for qty in (line.requested_qty, line.approved_qty):
                normalized = unit._compute_quantity(qty, p.uom_id, round=False)
                if not math.isfinite(qty) or qty <= 0 or not math.isfinite(normalized) or unit.is_zero(qty) or p.uom_id.is_zero(normalized):
                    raise ValidationError(_('Requested and approved quantities must be finite, positive and nonzero after UoM rounding.'))
            if unit.compare(line.approved_qty, line.requested_qty) > 0 or p.uom_id.compare(line.normalized_approved_qty, line.normalized_requested_qty) > 0:
                raise ValidationError(_('Approved quantity cannot exceed requested quantity.'))
            if line.task_id and line.task_id.project_id != line.site_id.project_id:
                raise ValidationError(_('The task must belong to the site project.'))
            if line.is_unplanned:
                if line.plan_line_id or not line.site_id.allow_unplanned_issue or not (line.unplanned_reason or '').strip():
                    raise ValidationError(_('Unplanned material requires site permission, no plan-line reference and a line reason.'))
            elif (not line.plan_line_id or line.plan_line_id.plan_id != line.issue_id.plan_id
                  or line.plan_line_id.product_id != p or line.plan_line_id.task_id != line.task_id):
                raise ValidationError(_('Product and task must match a material line of the selected approved plan revision.'))

    @api.model
    def _protected(self):
        return {'company_id', 'site_id', 'project_id', 'plan_id', 'normalized_uom_id', 'normalized_requested_qty', 'normalized_approved_qty', 'reserved_qty', 'issued_qty', 'remaining_qty', 'quantity_discrepancy', 'cancelled_qty', 'normalized_issued_qty', 'planned_qty_snapshot', 'planned_qty', 'stock_move_ids', 'available_qty', 'cumulative_gross_qty', 'outstanding_approved_qty', 'over_plan_qty'}

    @api.model_create_multi
    def create(self, vals_list):
        if any('default_' + k in self.env.context for k in self._protected()):
            raise UserError(_('Calculated issue fields cannot be supplied through context.'))
        with self.env.cr.savepoint():
            prepared = []
            for vals in vals_list:
                if self._protected() & vals.keys():
                    raise UserError(_('Calculated issue fields cannot be supplied directly.'))
                issue = self.env['gt.smc.issue'].browse(vals.get('issue_id') or self.env.context.get('default_issue_id'))
                issue._editable()
                requested = vals.get('requested_qty', self.env.context.get('default_requested_qty', 1))
                if 'approved_qty' in vals and vals['approved_qty'] != requested:
                    raise UserError(_('Only an independent reviewer may adjust the approval after submission.'))
                prepared.append(dict(vals, issue_id=issue.id, approved_qty=requested))
            return super().create(prepared)

    def write(self, vals):
        if (self._protected() | {'issue_id'}) & vals.keys():
            raise UserError(_('Issue line ownership and calculated fields are protected.'))
        with self.env.cr.savepoint():
            self.check_access('write')
            self.issue_id._lock()
            if vals.keys() == {'approved_qty'} and all(i.state == 'submitted' for i in self.issue_id):
                self.issue_id._reviewer()
            else:
                self.issue_id._editable()
                if 'approved_qty' in vals and any(vals['approved_qty'] != vals.get('requested_qty', l.requested_qty) for l in self):
                    raise UserError(_('Only an independent reviewer may reduce quantities after submission.'))
                if 'requested_qty' in vals:
                    vals = dict(vals, approved_qty=vals['requested_qty'])
            return super().write(vals)

    def _reset_review(self):
        for line in self.filtered(lambda l: l.approved_qty != l.requested_qty):
            super(IssueLine, line).write({'approved_qty': line.requested_qty})

    def _snapshot(self):
        for line in self:
            planned = line.plan_line_id.normalized_qty if line.plan_line_id else 0
            super(IssueLine, line).write({'planned_qty_snapshot': line.normalized_uom_id._compute_quantity(planned, line.product_uom_id, round=False)})

    def unlink(self):
        self.issue_id._editable()
        return super().unlink()

