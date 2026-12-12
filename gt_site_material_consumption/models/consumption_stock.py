from collections import defaultdict
from contextvars import ContextVar
from math import isclose

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .consumption_line import KINDS

# Never shared with the issue/backorder capability or exposed through RPC context.
_posting = ContextVar('smc_authorized_posting', default=None)
LINK = 'gt_smc_consumption_id'
LINE = 'gt_smc_consumption_line_id'
KIND = 'gt_smc_consumption_type'
LOT = 'gt_smc_consumption_lot_id'


def protected(self):
    raise UserError(_('Consumption stock operations are controlled by Post Consumption. Posted history cannot be reversed here.'))


def guard_targets(records, vals, links, creating=False):
    if _posting.get():
        return
    for field, model in links.items():
        target = vals.get(field, records.env.context.get('default_' + field) if creating else False)
        if target and records.env[model].sudo().browse(target)[LINK]:
            protected(records)


class ConsumptionPosting(models.Model):
    _inherit = 'gt.smc.consumption'

    def _balances(self, lock=False):
        self.ensure_one()
        self.check_access('read')
        domain = [('company_id', '=', self.company_id.id), ('location_id', '=', self.site_id.location_id.id),
                  ('product_id', 'in', self.line_ids.product_id.ids), ('owner_id', '=', False), ('package_id', '=', False)]
        quant = self.env['stock.quant'].sudo()
        if lock:
            quants = quant.search(domain, order='id')
            if quants:
                quants.flush_recordset()
                self.env.cr.execute('SELECT id FROM stock_quant WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(quants.ids)])
                quants.invalidate_recordset()
        return {(product.id, lot.id): (qty, qty - reserved) for product, lot, qty, reserved in
                quant._read_group(domain, ['product_id', 'lot_id'], ['quantity:sum', 'reserved_quantity:sum'])}

    def _check_stock(self, include_commitments):
        lines = self.line_ids
        # Review reserves allowance for all approvals. At posting the locked
        # physical balance and outstanding returns constrain this document.
        if lines and include_commitments:
            lines = lines.sudo() | self.env['gt.smc.consumption.line'].sudo().search([
                ('site_id', '=', self.site_id.id), ('product_id', 'in', lines.product_id.ids),
                ('consumption_id', '!=', self.id), ('consumption_id.state', '=', 'approved')])
        required = defaultdict(float)
        serials = set()
        for line, kind, lot, qty in lines._parts():
            if line.product_id.tracking == 'serial':
                if lot in serials:
                    raise UserError(_('A serial can be committed only once, including wastage.'))
                serials.add(lot)
            required[line.product_id.id, lot] += qty
        if serials and self.env['stock.move.line'].sudo().search_count([
                ('lot_id', 'in', list(serials)), ('move_id.gt_smc_consumption_id', '!=', False),
                ('move_id.returned_move_ids', 'not any', [('state', '=', 'done'),
                    ('gt_smc_adjustment_line_id.adjustment_id.state', '=', 'posted')]),
                ('state', '=', 'done')], limit=1):
            raise UserError(_('A previously consumed serial cannot be reused.'))
        from .material_return import check_stock
        check_stock(self.site_id, lines.product_id, required)

    def _move_values(self, line, kind, lot, qty):
        dest = self.wastage_location_id if kind == 'wastage' else self.consumption_location_id
        return {LINK: self.id, LINE: line.id, KIND: kind, LOT: lot, 'product_id': line.product_id.id,
                'product_uom_qty': qty, 'uom_id': line.normalized_uom_id.id, 'origin': self.name,
                'company_id': self.company_id.id, 'location_id': self.source_location_id.id, 'location_dest_id': dest.id}

    def _install(self, parts):
        if not parts:
            return
        picking = self.env['stock.picking'].create({
            LINK: self.id, 'company_id': self.company_id.id, 'origin': self.name,
            'picking_type_id': self.picking_type_id.id, 'location_id': self.source_location_id.id,
            'location_dest_id': self.consumption_location_id.id,
            'move_ids': [fields.Command.create(self._move_values(*part)) for part in parts]})
        if picking.action_confirm() is not True:
            raise UserError(_('A confirmation wizard prevented full consumption.'))
        # Replace any automatic reservation with the exact approved buckets.
        picking.move_ids._do_unreserve()
        for move in picking.move_ids:
            qty = move.product_uom_qty
            taken = move._update_reserved_quantity(qty, self.source_location_id,
                                                    lot_id=move[LOT], strict=True)
            if not isclose(taken, qty, rel_tol=0, abs_tol=1e-9):
                raise UserError(_('The exact installed material could not be reserved.'))
        picking.move_ids.picked = True
        if picking.button_validate() is not True or picking.state != 'done' or picking.backorder_ids:
            raise UserError(_('Installation requires complete validation without a wizard or backorder.'))

    def _waste(self, parts):
        for line, kind, lot, qty in parts:
            values = self._move_values(line, kind, lot, qty)
            values.update(is_scrap=True, move_line_ids=[fields.Command.create(dict(
                product_id=line.product_id.id, uom_id=line.normalized_uom_id.id, quantity=qty,
                location_id=self.source_location_id.id, location_dest_id=self.wastage_location_id.id, lot_id=lot))])
            scrap = self.env['stock.move'].create(values)
            result = scrap.action_scrap()
            if isinstance(result, dict) or scrap.state != 'done':
                raise UserError(_('Wastage could not be fully validated. No consumption was posted.'))

    def _verify_posting(self, expected, before):
        self.invalidate_recordset(['picking_ids', 'scrap_ids'])
        moves = self.env['stock.move'].search([(LINK, '=', self.id)])
        required = defaultdict(float)
        if len(moves) != len(expected) or len(self.picking_ids) != int(any(k[1] == 'installed' for k in expected)):
            protected(self)
        for move in moves:
            line, kind, lot = move[LINE], move[KIND], move[LOT]
            qty = expected.pop((line.id, kind, lot.id), None)
            scrap = kind == 'wastage'
            dest = self.wastage_location_id if scrap else self.consumption_location_id
            if (not qty or move.state != 'done' or move.is_scrap != scrap or move.location_id != self.source_location_id
                    or move.location_dest_id != dest or move.product_id != line.product_id or move.company_id != self.company_id
                    or move.uom_id != line.normalized_uom_id or move.origin_returned_move_id or move.restrict_partner_id
                    or move.move_dest_ids or move.move_orig_ids or move.origin != self.name
                    or (scrap and move.picking_id) or (not scrap and move.picking_id != self.picking_ids)
                    or not isclose(move.quantity_product_uom, qty, rel_tol=0, abs_tol=1e-9)):
                protected(self)
            if any(ml.lot_id != lot or ml.owner_id or ml.package_id or ml.result_package_id or ml.state != 'done'
                   or ml.location_id != self.source_location_id or ml.location_dest_id != dest
                   or ml.product_id != line.product_id or ml.company_id != self.company_id or ml.quantity <= 0
                   for ml in move.move_line_ids):
                protected(self)
            required[line.product_id.id, lot.id] += qty
            self._event(kind + '_posted', line=line, move=move, data={'quantity': qty, 'lot': lot.id})
        after = self._balances()
        for key, qty in required.items():
            physical, free = after.get(key, (0, 0))
            if min(physical, free) < -1e-9 or not isclose(before[key][0] - physical, qty, rel_tol=0, abs_tol=1e-9):
                raise UserError(_('Site inventory did not reconcile to the approved quantities.'))

    def action_post(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._lock()
            self._authorize(('storekeeper', 'manager'))
            if not self.env.user.has_group('stock.group_stock_user'):
                raise AccessError(_('Standard Inventory user permission is required to post.'))
            if self.state == 'posted':
                return self.action_transfers() if self.picking_ids else self.action_scraps()
            self._expect('approved')
            doc = self.with_context({'allowed_company_ids': [self.company_id.id], 'lang': self.env.lang})
            doc._evaluate(posting=True)
            parts = list(doc.line_ids._parts())
            expected = {(line.id, kind, lot): qty for line, kind, lot, qty in parts}
            before = doc._balances()
            token = _posting.set(doc.id)
            try:
                doc._install([p for p in parts if p[1] == 'installed'])
                doc._waste([p for p in parts if p[1] == 'wastage'])
            finally:
                _posting.reset(token)
            doc._verify_posting(expected, before)
            doc._change('posted', 'consumption_posted', posted_by=self.env.uid, posting_datetime=fields.Datetime.now())
            doc._activities()
        return True


class Picking(models.Model):
    _inherit = 'stock.picking'

    gt_smc_consumption_id = fields.Many2one('gt.smc.consumption', check_company=True, readonly=True,
                                             copy=False, ondelete='restrict', index=True)
    _one_installation = models.Constraint('UNIQUE(gt_smc_consumption_id)', 'Only one installation transfer is authorized.')

    def _guard_consumption(self):
        if any(p[LINK] and p[LINK].id != _posting.get() for p in self.sudo()):
            protected(self)

    @api.model_create_multi
    def create(self, vals_list):
        for v in vals_list:
            guard_targets(self, v, {'return_id': 'stock.picking', 'backorder_id': 'stock.picking'}, True)
            if v.get(LINK, self.env.context.get('default_' + LINK)) and v.get(LINK) != _posting.get():
                protected(self)
            if self.env.context.get('default_' + LINK):
                protected(self)
        return super().create(vals_list)

    def write(self, vals):
        self._guard_consumption()
        guard_targets(self, vals, {'return_id': 'stock.picking', 'backorder_id': 'stock.picking'})
        if LINK in vals:
            protected(self)
        return super().write(vals)

    def unlink(self):
        self._guard_consumption()
        return super().unlink()

    def copy_data(self, default=None):
        self._guard_consumption()
        return super().copy_data(default)

    def button_validate(self):
        self._guard_consumption()
        return super().button_validate()

    def _action_done(self):
        self._guard_consumption()
        return super()._action_done()

    def action_cancel(self):
        self._guard_consumption()
        return super().action_cancel()


class Move(models.Model):
    _inherit = 'stock.move'

    gt_smc_consumption_id = fields.Many2one('gt.smc.consumption', check_company=True, readonly=True,
                                             copy=False, ondelete='restrict', index=True)
    gt_smc_consumption_line_id = fields.Many2one('gt.smc.consumption.line', check_company=True, readonly=True,
                                                  copy=False, ondelete='restrict', index=True)
    gt_smc_consumption_type = fields.Selection(KINDS, readonly=True, copy=False)
    gt_smc_consumption_lot_id = fields.Many2one('stock.lot', check_company=True, readonly=True, copy=False, ondelete='restrict')
    _one_bucket = models.UniqueIndex('(gt_smc_consumption_line_id, gt_smc_consumption_type, COALESCE(gt_smc_consumption_lot_id,0)) WHERE gt_smc_consumption_line_id IS NOT NULL',
                                      'This allocation has already been posted.')

    @api.model
    def _prepare_merge_moves_distinct_fields(self):
        return super()._prepare_merge_moves_distinct_fields() + [LINE, KIND, LOT]

    def _guard_consumption(self):
        if any(m[LINK] and m[LINK].id != _posting.get() for m in self.sudo()):
            protected(self)

    @api.model_create_multi
    def create(self, vals_list):
        for v in vals_list:
            from .return_stock import allowed, AL
            guard_targets(self, v, {'picking_id': 'stock.picking'}, True)
            if not v.get(AL) or not allowed(self.env['gt.smc.adjustment.line'].sudo().browse(v[AL]).adjustment_id):
                guard_targets(self, v, {'origin_returned_move_id': 'stock.move'}, True)
            if any(v.get(f) or self.env.context.get('default_' + f) for f in (LINK, LINE, KIND, LOT)):
                if not _posting.get() or v.get(LINK) != _posting.get():
                    protected(self)
        return super().create(vals_list)

    def write(self, vals):
        self._guard_consumption()
        guard_targets(self, vals, {'picking_id': 'stock.picking', 'origin_returned_move_id': 'stock.move'})
        if {LINK, LINE, KIND, LOT}.intersection(vals):
            protected(self)
        return super().write(vals)

    def unlink(self):
        self._guard_consumption()
        return super().unlink()

    def copy_data(self, default=None):
        self._guard_consumption()
        return super().copy_data(default)

    def _action_done(self, cancel_backorder=False):
        self._guard_consumption()
        return super()._action_done(cancel_backorder=cancel_backorder)

    def _action_scrap(self):
        self._guard_consumption()
        return super()._action_scrap()

    def action_scrap(self):
        self._guard_consumption()
        return super().action_scrap()


class MoveLine(models.Model):
    _inherit = 'stock.move.line'

    @api.model_create_multi
    def create(self, vals_list):
        for v in vals_list:
            guard_targets(self, v, {'move_id': 'stock.move', 'picking_id': 'stock.picking'}, True)
        return super().create(vals_list)

    def write(self, vals):
        self.sudo().move_id._guard_consumption()
        guard_targets(self, vals, {'move_id': 'stock.move', 'picking_id': 'stock.picking'})
        return super().write(vals)

    def unlink(self):
        self.sudo().move_id._guard_consumption()
        return super().unlink()

    def _action_done(self):
        self.sudo().move_id._guard_consumption()
        return super()._action_done()

    def action_revert(self):
        self.sudo().move_id._guard_consumption()
        return super().action_revert()


class Quant(models.Model):
    _inherit = 'stock.quant'

    @api.model
    def _update_available_quantity(self, product_id, location_id, quantity=False, reserved_quantity=False,
                                   lot_id=None, package_id=None, owner_id=None, in_date=None):
        # Native try_lock_for_update can skip locked quants and insert a second bucket.
        # Serialize competing withdrawals/reservations only at configured site sources.
        if (not _posting.get() and (quantity < 0 or reserved_quantity > 0) and location_id.usage == 'internal'
                and self.env['gt.smc.site'].sudo().with_context(active_test=False).search_count([
                    ('location_id', '=', location_id.id), ('consumption_location_id', '!=', False)], limit=1)):
            self.env.cr.execute('SELECT id FROM stock_quant WHERE location_id=%s AND product_id=%s ORDER BY id FOR UPDATE',
                                [location_id.id, product_id.id])
        return super()._update_available_quantity(product_id, location_id, quantity, reserved_quantity,
                                                  lot_id, package_id, owner_id, in_date)
