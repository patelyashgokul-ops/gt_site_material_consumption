"""Native transfers. Only a server-side operation may create business links."""
from contextlib import contextmanager
from contextvars import ContextVar
from math import isfinite

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .control import relation
from .material_return import OPEN

_scope = ContextVar('smc_return_scope', default=None)
RET, ADJ = 'gt_smc_return_id', 'gt_smc_adjustment_id'
RL, AL, LOT = 'gt_smc_return_line_id', 'gt_smc_adjustment_line_id', 'gt_smc_return_lot_id'
ROOT = 'gt_smc_original_return_id'


@contextmanager
def authorized(doc):
    token = _scope.set((doc._name, doc.id))
    try:
        yield
    finally:
        _scope.reset(token)


def allowed(doc):
    return doc and _scope.get() == (doc._name, doc.id)


def deny(self):
    raise UserError(_('Use the authorized site return or correction. Stock identity and completed history are protected.'))


def guard_defaults(records, vals, keys):
    if any(records.env.context.get('default_' + key) or vals.get(key) and not _scope.get() for key in keys):
        deny(records)


def target(records, vals, key, model, create=False):
    value = vals.get(key, records.env.context.get('default_' + key) if create else False)
    return records.env[model].sudo().browse(value)


class ReturnTransfer(models.Model):
    _inherit = 'gt.smc.return'

    def action_create_transfer(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._operator(('approved',))
            doc = self.with_context({'allowed_company_ids': self.company_id.ids, 'lang': self.env.lang})
            doc._verify()
            if doc.picking_ids:
                deny(self)
            with authorized(doc):
                picking = doc._make_transfer()
            doc._change('in_progress', 'return_transfer', picking=picking)
            return dict(type='ir.actions.act_window', res_model='stock.picking', res_id=picking.id, view_mode='form')

    def _make_transfer(self):
        originals = self.line_ids.original_stock_move_id.picking_id
        if len(originals) > 1:
            raise UserError(_('Use separate return documents for different original transfers.'))
        vals = originals._prepare_return_picking_default_values() if originals else {}
        vals.update({RET: self.id, ROOT: self.id, 'origin': self.name, 'company_id': self.company_id.id,
                     'picking_type_id': self.picking_type_id.id, 'location_id': self.source_location_id.id,
                     'location_dest_id': self.destination_location_id.id})
        picking = self.env['stock.picking'].create(vals)
        moves = []
        for line in self.line_ids:
            for lot, qty in line._approved().items():
                orig = line.original_stock_move_id
                values = picking._prepare_return_move_default_values(orig) if orig else {}
                values.update({RL: line.id, LOT: lot, 'product_id': line.product_id.id, 'uom_id': line.normalized_uom_id.id,
                    'product_uom_qty': qty, 'picking_id': picking.id, 'company_id': self.company_id.id,
                    'origin': self.name, 'location_id': self.source_location_id.id,
                    'location_dest_id': self.destination_location_id.id})
                moves.append(values)
        self.env['stock.move'].create(moves)
        picking.action_confirm()
        picking.action_assign()
        picking._verify_return()
        if any(abs(m.quantity - m.product_uom_qty) > 1e-9 for m in picking.move_ids):
            raise UserError(_('Could not reserve all authorized return allocations.'))
        return picking

    def _sync(self, picking):
        self.line_ids.invalidate_recordset()
        completed = self.picking_ids.move_ids.filtered(lambda m: m.state == 'done')
        for line in self.line_ids:
            line._outstanding()
        if not completed or picking.state != 'done':
            deny(self)
        partial = any(l.remaining_qty > 1e-9 for l in self.line_ids)
        if partial and (not self.site_id.allow_partial_returns or not self.picking_ids.filtered(
                lambda p: p.state not in ('cancel', 'done'))):
            raise UserError(_('Complete in full or retain the outstanding quantity on an authorized backorder.'))
        for backorder in picking.backorder_ids:
            backorder._verify_return()
        dates = completed.mapped('date')
        self._change('partial' if partial else 'returned', 'return_partial' if partial else 'return_returned',
                     picking=picking, data={str(m.id): m.quantity_product_uom for m in completed},
                     first_return_date=min(dates), last_return_date=max(dates))


class Picking(models.Model):
    _inherit = 'stock.picking'

    gt_smc_return_id = relation('return', copy=False, readonly=True, check_company=True)
    gt_smc_original_return_id = relation('return', copy=False, readonly=True, check_company=True)
    gt_smc_adjustment_id = relation('adjustment', copy=False, readonly=True, check_company=True)
    _single_return = models.Constraint('UNIQUE(gt_smc_original_return_id)', 'This return already has a transfer.')
    _single_reversal = models.Constraint('UNIQUE(gt_smc_adjustment_id)', 'This correction already has a transfer.')

    def _protected(self):
        return self.sudo().filtered(lambda p: p[RET] or p[ADJ])

    def _guard(self):
        for picking in self._protected():
            if not allowed(picking[RET] or picking[ADJ]):
                deny(self)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            guard_defaults(self, vals, [RET, ROOT, ADJ])
            for key in ('backorder_id', 'return_id'):
                target(self, vals, key, 'stock.picking', True)._guard()
        records = super().create(vals_list)
        records._guard()
        return records

    def write(self, vals):
        guard_defaults(self, vals, [RET, ROOT, ADJ])
        if {RET, ROOT, ADJ} & vals.keys() and not _scope.get():
            deny(self)
        if len(self) == 1 and self[RET] and not allowed(self[RET]) and set(vals) <= {'move_ids', 'move_line_ids'}:
            self[RET]._operator(('in_progress', 'partial'))
            for field, commands in vals.items():
                for command in commands:
                    if (command[0] != fields.Command.UPDATE or command[1] not in self[field].ids
                            or set(command[2]) - {'quantity', 'picked'}):
                        deny(self)
            with self.env.cr.savepoint():
                result = super().write(vals)
                self._verify_return()
                return result
        self._guard()
        for key in ('backorder_id', 'return_id'):
            target(self, vals, key, 'stock.picking')._guard()
        return super().write(vals)

    def copy_data(self, default=None):
        self._guard()
        return super().copy_data(default)

    def unlink(self):
        if self._protected():
            deny(self)
        return super().unlink()

    def action_cancel(self):
        self._guard()
        return super().action_cancel()

    def _create_backorder_picking(self):
        picking = super()._create_backorder_picking()
        if self[RET]:
            picking.write({RET: self[RET].id})
        return picking

    def _verify_return(self):
        self.ensure_one()
        doc = self[RET]
        if (not doc or self.location_id != doc.source_location_id or self.location_dest_id != doc.destination_location_id
                or self.company_id != doc.company_id or self.picking_type_id != doc.picking_type_id or self.owner_id
                or doc.site_id.return_location_id != self.location_dest_id or doc.site_id.location_id != self.location_id
                or doc.site_id.return_picking_type_id != self.picking_type_id):
            deny(self)
        outstanding = {line.id: line._outstanding() for line in doc.line_ids}
        for m in self.move_ids:
            line = m[RL]
            if (not line or line.return_id != doc or m.product_id != line.product_id or m.uom_id != line.normalized_uom_id
                    or m.company_id != self.company_id or m.location_id != self.location_id
                    or m.location_dest_id != self.location_dest_id or m.restrict_partner_id or m.is_scrap
                    or m.origin_returned_move_id != line.original_stock_move_id or m.move_dest_ids
                    or not isfinite(m.quantity) or m.quantity < 0 or m.quantity > m.product_uom_qty + 1e-9):
                deny(self)
            m.move_line_ids._verify_details()
            lot = m[LOT].id
            if m.quantity > outstanding[line.id].get(lot, -1) + 1e-9:
                deny(self)
            outstanding[line.id][lot] -= m.quantity

    def _eligible_on_hand(self):
        self.ensure_one()
        groups = self.env['stock.quant'].sudo()._read_group([
            ('company_id', '=', self.company_id.id), ('location_id', '=', self.location_id.id),
            ('product_id', 'in', self.move_ids.product_id.ids), ('owner_id', '=', False), ('package_id', '=', False)],
            ['product_id', 'lot_id'], ['quantity:sum', 'reserved_quantity:sum'])
        return {(p.id, lot.id): (qty, reserved) for p, lot, qty, reserved in groups}

    def button_validate(self):
        protected = self._protected()
        if not protected:
            return super().button_validate()
        self.ensure_one()
        if self[ADJ]:
            self._guard()
            return super().button_validate()
        with self.env.cr.savepoint():
            doc = self[RET]
            doc._operator(('in_progress', 'partial'))
            if self.state in ('done', 'cancel'):
                deny(self)
            doc._verify()
            self._verify_return()
            before = self._eligible_on_hand()
            with authorized(doc):
                result = super().button_validate()
                if self.state == 'done':
                    after = self._eligible_on_hand()
                    for move in self.move_ids.filtered(lambda m: m.state == 'done'):
                        key = move.product_id.id, move[LOT].id
                        qty, reserved = after.get(key, (0, 0))
                        if (qty < reserved - 1e-9 or qty < -1e-9
                                or abs(before.get(key, (0, 0))[0] - qty - move.quantity_product_uom) > 1e-9):
                            raise UserError(_('Return stock did not match the completed movement.'))
                    doc._sync(self)
            return result

    def _action_done(self):
        self._guard()
        return super()._action_done()


class Move(models.Model):
    _inherit = 'stock.move'

    gt_smc_return_line_id = relation('return.line', readonly=True, copy=False, check_company=True)
    gt_smc_adjustment_line_id = relation('adjustment.line', readonly=True, copy=False, check_company=True)
    gt_smc_return_lot_id = fields.Many2one('stock.lot', ondelete='restrict', copy=False, readonly=True, check_company=True)
    _single_compensation = models.Constraint('UNIQUE(gt_smc_adjustment_line_id)', 'This correction line already posted.')

    @api.model
    def _prepare_merge_moves_distinct_fields(self):
        return super()._prepare_merge_moves_distinct_fields() + [RL, AL, LOT]

    def _guard_move(self, edit=False):
        for move in self.sudo().filtered(lambda m: m[RL] or m[AL]):
            doc = move[RL].return_id or move[AL].adjustment_id
            if allowed(doc):
                continue
            if not edit or move[AL] or move.state in ('cancel', 'done'):
                deny(self)
            doc.with_env(self.env)._operator(('in_progress', 'partial'))

    @api.model_create_multi
    def create(self, vals_list):
        for v in vals_list:
            guard_defaults(self, v, [RL, AL, LOT])
            target(self, v, 'picking_id', 'stock.picking', True)._guard()
            target(self, v, 'origin_returned_move_id', 'stock.move', True)._guard_move()
        records = super().create(vals_list)
        records._guard_move()
        return records

    def write(self, vals):
        if set(vals) & {RL, AL, LOT}:
            deny(self)
        if {'date', 'product_id', 'location_id', 'location_dest_id', 'uom_id', 'is_scrap',
                'is_inventory', 'origin_returned_move_id', 'quantity', 'state'} & vals.keys():
            self.sudo().filtered(lambda m: m.state == 'done').move_line_ids._protect_cutoff()
        self._guard_move(set(vals) <= {'quantity', 'picked', 'move_line_ids'})
        target(self, vals, 'picking_id', 'stock.picking')._guard()
        target(self, vals, 'origin_returned_move_id', 'stock.move')._guard_move()
        return super().write(vals)

    def unlink(self):
        self._guard_move()
        return super().unlink()

    def _action_done(self, cancel_backorder=False):
        self._guard_move()
        for doc in self[RL].return_id:
            doc._operator(('in_progress', 'partial'))
            doc._verify()
            for p in self.picking_id.filtered(lambda p: p[RET] == doc):
                p._verify_return()
        return super()._action_done(cancel_backorder=cancel_backorder)

    def _split(self, qty, restrict_partner_id=False):
        self._guard_move()
        values = super()._split(qty, restrict_partner_id=restrict_partner_id)
        if self[RL]:
            for v in values:
                v.update({RL: self[RL].id, LOT: self[LOT].id})
        return values

    def _recompute_state(self):
        # Inventory recomputes reservation state during legitimate picked
        # quantity edits. Never accept a state supplied by the caller.
        linked = self.filtered(RL)
        if not linked:
            return super()._recompute_state()
        for doc, moves in linked.grouped(lambda m: m[RL].return_id).items():
            with authorized(doc):
                super(Move, moves)._recompute_state()
        if self - linked:
            return super(Move, self - linked)._recompute_state()

    def _action_assign(self, force_qty=False):
        linked = self.filtered(RL)
        if not linked:
            return super()._action_assign(force_qty=force_qty)
        result = super(Move, self - linked)._action_assign(force_qty=force_qty) if self - linked else None
        for move in linked.filtered(lambda m: m.state not in ('done', 'cancel')):
            doc = move[RL].return_id
            if not allowed(doc):
                doc._operator(('in_progress', 'partial'))
            with authorized(doc):
                need = move.product_uom_qty - move.quantity
                if need > 1e-9:
                    move._update_reserved_quantity(need, move.location_id, lot_id=move[LOT], strict=True)
                    move._recompute_state()
        return result


class MoveLine(models.Model):
    _inherit = 'stock.move.line'

    def _protect_cutoff(self):
        history = self.sudo().filtered(lambda ml: ml.state == 'done')
        if not history:
            return
        locations = history.location_id | history.location_dest_id
        sites = self.env['gt.smc.site'].sudo().with_context(active_test=False).search([
            ('location_id', 'in', locations.ids)])
        if sites:
            from .common import lock_sites
            lock_sites(sites.with_context(allowed_company_ids=sites.company_id.ids))
            openings = self.env['gt.smc.opening'].sudo().search([
                ('site_id', 'in', sites.ids), ('state', '=', 'approved')])
            if any(str(ml.id) in (opening.members or {}) for opening in openings for ml in history):
                raise UserError(_('The movement belongs to an approved site opening. Use a new stock operation.'))

    def _verify_details(self):
        for ml in self.sudo():
            m = ml.move_id
            if not m[RL] and not ml.picking_id[RET]:
                continue
            if (not m[RL] or ml.picking_id != m.picking_id or ml.product_id != m.product_id
                    or ml.company_id != m.company_id or ml.lot_id != m[LOT] or ml.uom_id != m.uom_id
                    or ml.lot_name or ml.owner_id or ml.package_id or ml.result_package_id
                    or ml.location_id != m.location_id or ml.location_dest_id != m.location_dest_id
                    or not isfinite(ml.quantity) or ml.quantity < 0 or ml.quantity > m.product_uom_qty + 1e-9):
                deny(self)

    @api.model_create_multi
    def create(self, vals_list):
        for v in vals_list:
            target(self, v, 'move_id', 'stock.move', True)._guard_move()
            target(self, v, 'picking_id', 'stock.picking', True)._guard()
        lines = super().create(vals_list)
        lines._verify_details()
        return lines

    def write(self, vals):
        if {'date', 'state', 'move_id', 'picking_id', 'product_id', 'location_id', 'location_dest_id',
                'quantity', 'lot_id', 'uom_id', 'owner_id', 'package_id', 'result_package_id'} & vals.keys():
            self._protect_cutoff()
        self.move_id._guard_move(set(vals) <= {'quantity', 'picked'})
        target(self, vals, 'move_id', 'stock.move')._guard_move()
        target(self, vals, 'picking_id', 'stock.picking')._guard()
        result = super().write(vals)
        # During native splitting the move changes picking before its details.
        # Check the finished backorder in _sync, after both writes.
        if not _scope.get():
            self._verify_details()
        return result

    def unlink(self):
        self._protect_cutoff()
        self.move_id._guard_move()
        return super().unlink()

    def _action_done(self):
        self.move_id._guard_move()
        self._verify_details()
        return super()._action_done()
