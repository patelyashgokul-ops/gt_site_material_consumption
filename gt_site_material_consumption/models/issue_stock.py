import math
from collections import defaultdict
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from .issue_common import native_scope, is_native


def reject_defaults(record, names):
    if any('default_' + n in record.env.context for n in names):
        raise UserError(record.env._('Inventory authorization cannot be supplied through context.'))


class Picking(models.Model):
    _inherit = 'stock.picking'

    gt_smc_issue_id = fields.Many2one('gt.smc.issue', index=True, copy=False, readonly=True, check_company=True, ondelete='restrict')
    gt_smc_original_issue_id = fields.Many2one('gt.smc.issue', index=True, copy=False, readonly=True, check_company=True, ondelete='restrict')
    _smc_original_unique = models.Constraint('UNIQUE(gt_smc_original_issue_id)', 'Only one original transfer is allowed per material issue.')

    @api.model_create_multi
    def create(self, vals_list):
        reject_defaults(self, ('gt_smc_issue_id', 'gt_smc_original_issue_id'))
        if not is_native():
            if any(v.get('gt_smc_issue_id') or v.get('gt_smc_original_issue_id') for v in vals_list):
                raise UserError(_('Create authorized transfers from the approved material issue.'))
        records = super().create(vals_list)
        records._smc_identity()
        return records

    def _smc_identity(self):
        for picking in self.filtered('gt_smc_issue_id'):
            issue = picking.gt_smc_issue_id
            if (picking.company_id != issue.company_id or picking.picking_type_id != issue.picking_type_id
                    or picking.location_id != issue.source_location_id or picking.location_dest_id != issue.destination_location_id
                    or picking.owner_id):
                raise ValidationError(_('Linked transfer company, operation, owner and locations must match its issue authorization.'))
            if picking.gt_smc_original_issue_id and picking.gt_smc_original_issue_id != issue:
                raise ValidationError(_('Original transfer identity must match its issue.'))

    def write(self, vals):
        if not is_native() and ({'gt_smc_issue_id', 'gt_smc_original_issue_id'} & vals.keys() or
                self.filtered('gt_smc_issue_id') and {'company_id', 'picking_type_id', 'location_id', 'location_dest_id', 'owner_id', 'backorder_id', 'state', 'return_id'} & vals.keys()):
            raise UserError(_('Linked inventory authorization and transfer scope are protected.'))
        result = super().write(vals)
        self._smc_identity()
        return result

    def copy_data(self, default=None):
        values = super().copy_data(default)
        if not is_native():
            for vals in values:
                vals['gt_smc_issue_id'] = False
                vals['gt_smc_original_issue_id'] = False
        return values

    def _create_backorder_picking(self):
        self.ensure_one()
        if not self.gt_smc_issue_id:
            return super()._create_backorder_picking()
        with native_scope():
            backorder = super()._create_backorder_picking()
            backorder.write({'gt_smc_issue_id': self.gt_smc_issue_id.id})
        self.gt_smc_issue_id._event('backorder_created', picking=backorder)
        return backorder

    def action_assign(self):
        issues = self.mapped('gt_smc_issue_id')
        if issues:
            issues._stock_authorize()
            issues._lock()
        return super().action_assign()

    def do_unreserve(self):
        issues = self.mapped('gt_smc_issue_id')
        if issues:
            issues._stock_authorize()
            issues._lock()
        return super().do_unreserve()

    def button_validate(self):
        issues = self.mapped('gt_smc_issue_id')
        if issues:
            issues._stock_authorize()
            issues._lock()
            self._smc_identity()
        with self.env.cr.savepoint(), native_scope():
            return super().button_validate()

    def _action_done(self):
        with self.env.cr.savepoint(), native_scope():
            issues = self.mapped('gt_smc_issue_id')
            pending = self.filtered(lambda p: p.gt_smc_issue_id and p.state not in ('done', 'cancel'))
            old_states = {issue.id: issue.state for issue in issues}
            result = super()._action_done()
            issues._sync_fulfillment()
            for picking in pending.filtered(lambda p: p.state == 'done'):
                picking.gt_smc_issue_id._event('transfer_delivered', old_states[picking.gt_smc_issue_id.id], picking=picking)
            return result

    def action_cancel(self):
        issues = self.mapped('gt_smc_issue_id')
        with self.env.cr.savepoint():
            if issues:
                issues._stock_authorize()
                issues._lock()
                if self.filtered(lambda p: p.gt_smc_issue_id and p.state == 'done'):
                    raise UserError(_('Completed issue transfers cannot be cancelled.'))
            pending = self.filtered(lambda p: p.gt_smc_issue_id and p.state not in ('cancel', 'done'))
            with native_scope():
                result = super().action_cancel()
            for picking in pending:
                picking.gt_smc_issue_id._event('transfer_cancelled', picking=picking)
            issues._sync_fulfillment()
            return result

    def unlink(self):
        if self.filtered('gt_smc_issue_id'):
            raise UserError(_('Authorized transfer history cannot be deleted.'))
        return super().unlink()


class Move(models.Model):
    _inherit = 'stock.move'

    gt_smc_issue_line_id = fields.Many2one('gt.smc.issue.line', index=True, copy=False, readonly=True, check_company=True, ondelete='restrict')

    @api.model
    def _prepare_merge_moves_distinct_fields(self):
        return super()._prepare_merge_moves_distinct_fields() + ['gt_smc_issue_line_id']

    @api.model_create_multi
    def create(self, vals_list):
        reject_defaults(self, ('gt_smc_issue_line_id',))
        if not is_native():
            if any(v.get('gt_smc_issue_line_id') or self.env['stock.picking'].browse(v.get('picking_id')).gt_smc_issue_id for v in vals_list):
                raise UserError(_('Unauthorized moves cannot be added to a material issue transfer.'))
        records = super().create(vals_list)
        records._smc_identity()
        return records

    def _smc_identity(self):
        for move in self:
            line = move.gt_smc_issue_line_id
            issue = move.picking_id.gt_smc_issue_id
            if not line and not issue:
                continue
            if not line or line.issue_id != issue:
                raise ValidationError(_('Every linked transfer move requires its own authorized issue line.'))
            if (move.company_id != issue.company_id or move.product_id != line.product_id
                    or not move.uom_id._has_common_reference(line.product_uom_id)
                    or move.location_id != issue.source_location_id or move.location_dest_id != issue.destination_location_id
                    or move.origin_returned_move_id or move.move_orig_ids or move.move_dest_ids or move.procure_method != 'make_to_stock'
                    or move.restrict_partner_id):
                raise ValidationError(_('Move identity, direct route and locations must match the approved issue line.'))
            if (not math.isfinite(move.product_uom_qty) or move.product_uom_qty < 0 or
                    line.normalized_uom_id.compare(move.uom_id._compute_quantity(move.product_uom_qty, line.normalized_uom_id, round=False), line.normalized_approved_qty) > 0):
                raise ValidationError(_('Move demand exceeds the approved issue quantity.'))

    def write(self, vals):
        linked = self.filtered('gt_smc_issue_line_id')
        if not is_native():
            if linked and {'quantity', 'picked', 'move_line_ids', 'lot_ids'} & vals.keys():
                linked.gt_smc_issue_line_id.issue_id._stock_authorize()
            if 'gt_smc_issue_line_id' in vals or linked and {'product_id', 'company_id', 'uom_id', 'location_id', 'location_dest_id', 'picking_id', 'move_orig_ids', 'move_dest_ids', 'origin_returned_move_id', 'procure_method', 'restrict_partner_id', 'state', 'product_uom_qty'} & vals.keys():
                raise UserError(_('Linked move authorization and demand are protected.'))
            if vals.get('picking_id') and self.env['stock.picking'].browse(vals['picking_id']).gt_smc_issue_id and not linked:
                raise UserError(_('Unrelated moves cannot be attached to an issue transfer.'))
            if linked and any(m.state in ('done', 'cancel') for m in linked):
                raise UserError(_('Completed issue movement history is immutable.'))
        elif linked and vals.get('picking_id') and vals.get('picked') is False:
            # Native backorder creation resets picked and reparents the move
            # before reparenting its details. Run the inverse while the old
            # picking still owns both, keeping every identity check active.
            super().write({'picked': False})
            vals = {key: value for key, value in vals.items() if key != 'picked'}
        result = super().write(vals)
        self._smc_identity()
        return result

    def _split(self, qty, restrict_partner_id=False):
        with native_scope():
            values = super()._split(qty, restrict_partner_id=restrict_partner_id)
            for vals in values:
                vals['gt_smc_issue_line_id'] = self.gt_smc_issue_line_id.id
            return values

    def _action_assign(self, force_qty=False):
        # Native non-strict quant gathering includes owners. Refuse consignment
        # sources rather than briefly reserving unsupported third-party stock.
        linked = self.filtered('gt_smc_issue_line_id')
        if linked:
            owned = self.env['stock.quant'].sudo()._read_group([
                ('location_id', 'child_of', linked.location_id.ids), ('product_id', 'in', linked.product_id.ids),
                ('owner_id', '!=', False), ('quantity', '>', 0)], ['location_id', 'product_id'])
            if any(location._child_of(move.location_id) and product == move.product_id
                   for location, product in owned for move in linked):
                raise UserError(_('Owner-specific stock is unsupported. Use a source without consignment stock for this material.'))
        with native_scope():
            return super()._action_assign(force_qty=force_qty)

    def _action_confirm(self, merge=True, merge_into=False, create_proc=True):
        with native_scope():
            return super()._action_confirm(merge=merge, merge_into=merge_into, create_proc=create_proc)

    def _recompute_state(self):
        with native_scope():
            return super()._recompute_state()

    def _action_cancel(self):
        issues = self.mapped('gt_smc_issue_line_id.issue_id')
        if issues:
            issues._stock_authorize()
            issues._lock()
        with native_scope():
            return super()._action_cancel()

    def _action_done(self, cancel_backorder=False):
        with self.env.cr.savepoint(), native_scope():
            issues = self.mapped('gt_smc_issue_line_id.issue_id')
            if issues:
                issues._stock_authorize()
                issues._lock()
                issues.site_id._ensure_operational()
                issues.site_id._validate_issue_configuration()
                if any(i.state not in ('approved', 'in_progress', 'partially_issued') for i in issues):
                    raise UserError(_('A valid outstanding issue approval is required.'))
                self._smc_identity()
            result = super()._action_done(cancel_backorder=cancel_backorder)
            issues._sync_fulfillment()
            return result

    def unlink(self):
        if self.filtered('gt_smc_issue_line_id'):
            raise UserError(_('Authorized stock moves cannot be deleted.'))
        return super().unlink()


class MoveLine(models.Model):
    _inherit = 'stock.move.line'

    def _smc_identity(self):
        for ml in self:
            move = ml.move_id
            if not move.gt_smc_issue_line_id and not ml.picking_id.gt_smc_issue_id:
                continue
            move._smc_identity()
            issue = move.gt_smc_issue_line_id.issue_id
            if (not move.gt_smc_issue_line_id or ml.picking_id != move.picking_id or ml.product_id != move.product_id
                    or ml.company_id != issue.company_id or not ml.location_id._child_of(issue.source_location_id)
                    or not ml.location_id.active or ml.location_id.company_id != issue.company_id or ml.location_id.usage != 'internal'
                    or ml.location_dest_id != issue.destination_location_id or ml.owner_id
                    or not ml.uom_id._has_common_reference(move.uom_id)
                    or not math.isfinite(ml.quantity) or ml.quantity < 0):
                raise ValidationError(_('Stock details must match the authorized material, company, source, destination and UoM; consignment is unsupported.'))
            if ml.lot_id and (ml.lot_id.product_id != ml.product_id or ml.lot_id.company_id and ml.lot_id.company_id != issue.company_id):
                raise ValidationError(_('Lot or serial must match the authorized product and company.'))
            if ml.product_id.tracking and ml.lot_name and not ml.lot_id:
                raise ValidationError(_('Select an existing lot or serial; material issues cannot create tracking identities.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            move = self.env['stock.move'].browse(vals.get('move_id') or self.env.context.get('default_move_id'))
            if not is_native() and move.gt_smc_issue_line_id:
                move.gt_smc_issue_line_id.issue_id._stock_authorize()
            if move.gt_smc_issue_line_id and move.state in ('done', 'cancel'):
                raise UserError(_('Tracking details cannot be added to completed issue moves.'))
        records = super().create(vals_list)
        records._smc_identity()
        return records

    def write(self, vals):
        linked = self.filtered(lambda ml: ml.move_id.gt_smc_issue_line_id)
        target = self.env['stock.move'].browse(vals.get('move_id'))
        if not is_native():
            issues = (linked.move_id | target).gt_smc_issue_line_id.issue_id
            if issues:
                issues._stock_authorize()
        if target.gt_smc_issue_line_id and target.state in ('done', 'cancel'):
            raise UserError(_('Tracking details cannot be attached to completed issue moves.'))
        if not is_native() and linked and (any(ml.state in ('done', 'cancel') for ml in linked) or {'move_id', 'picking_id', 'product_id', 'company_id'} & vals.keys()):
            raise UserError(_('Issue movement ownership and completed tracking history are protected.'))
        result = super().write(vals)
        self._smc_identity()
        return result

    def unlink(self):
        if not is_native():
            linked = self.filtered(lambda ml: ml.move_id.gt_smc_issue_line_id)
            if linked:
                linked.move_id.gt_smc_issue_line_id.issue_id._stock_authorize()
                if any(ml.state == 'done' for ml in linked):
                    raise UserError(_('Completed issue tracking history cannot be deleted.'))
        return super().unlink()

    def _action_done(self):
        linked = self.filtered(lambda ml: ml.move_id.gt_smc_issue_line_id)
        if linked:
            issues = linked.move_id.gt_smc_issue_line_id.issue_id
            issues._stock_authorize()
            issues._lock()
            issues.site_id._ensure_operational()
            if any(i.state not in ('approved', 'in_progress', 'partially_issued') for i in issues):
                raise UserError(_('Outstanding issue approval is required for completion.'))
            linked._smc_identity()
            needed = defaultdict(float)
            line_qty = defaultdict(float)
            for ml in linked:
                if not ml.picked:
                    continue
                if ml.product_id.tracking and not ml.lot_id:
                    raise UserError(_('Select a valid existing lot or serial before issuing tracked stock.'))
                key = (ml.product_id.id, ml.location_id.id, ml.lot_id.id, ml.package_id.id)
                needed[key] += ml.quantity_product_uom
                line_qty[ml.move_id.gt_smc_issue_line_id] += ml.quantity_product_uom
            for line, qty in line_qty.items():
                line.invalidate_recordset()
                if line.normalized_uom_id.compare(line.normalized_issued_qty + qty, line.normalized_approved_qty) > 0:
                    raise UserError(_('Cumulative completed stock would exceed the approved issue quantity.'))
            # Lock exact native quant buckets in a deterministic order before
            # checking physical eligibility. Native completion updates these rows.
            quants = self.env['stock.quant'].sudo().search([
                ('product_id', 'in', linked.product_id.ids), ('location_id', 'in', linked.location_id.ids),
                ('company_id', 'in', issues.company_id.ids), ('owner_id', '=', False)], order='id')
            if quants:
                quants.flush_recordset()
                self.env.cr.execute('SELECT id FROM stock_quant WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(quants.ids)])
                quants.invalidate_recordset()
            for (product, loc, lot, package), qty in sorted(needed.items()):
                bucket = quants.filtered(lambda q: q.product_id.id == product and q.location_id.id == loc and q.lot_id.id == lot and q.package_id.id == package)
                available = sum(q.quantity - q.reserved_quantity for q in bucket) + qty
                if self.env['product.product'].browse(product).uom_id.compare(min(sum(bucket.mapped('quantity')), available), qty) < 0:
                    raise UserError(_('Insufficient eligible source stock for the selected location, lot and package.'))
        with self.env.cr.savepoint(), native_scope():
            return super()._action_done()
