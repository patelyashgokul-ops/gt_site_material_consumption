from collections import defaultdict
from math import isfinite

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .consumption import identity
from .consumption_line import measure
from .control import COMMON, relation, reason_required
from .return_stock import authorized, ADJ, AL

PHYSICAL = ('installed', 'wastage')
CLASSES = [('receipt', 'Authorized external receipt'), ('transfer', 'Authorized external transfer'),
           ('inventory', 'Native inventory adjustment'), ('legacy', 'Legacy native return'),
           ('scrap', 'External native scrap'), ('other', 'Other explained movement'), ('unresolved', 'Unresolved')]


class Source(models.Model):
    """Restricted non-financial selector for requesters without Inventory ACLs."""
    _name = 'gt.smc.reversal.source'
    _description = 'Completed consumption movement'
    _auto = False
    _rec_name = 'reference'
    _depends = {'stock.move': ('state', 'quantity_product_uom', 'gt_smc_consumption_id'),
                'gt.smc.consumption': ('state',)}

    reference = fields.Char(readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    site_id = fields.Many2one('gt.smc.site', readonly=True)
    consumption_id = fields.Many2one('gt.smc.consumption', readonly=True)
    product_id = fields.Many2one('product.product', readonly=True)
    kind = fields.Char(readonly=True)
    quantity = measure(readonly=True)

    def init(self):
        self.env.cr.execute("""CREATE OR REPLACE VIEW gt_smc_reversal_source AS
            SELECT m.id, m.company_id, c.site_id, c.id AS consumption_id, m.product_id,
                   m.gt_smc_consumption_type AS kind, m.quantity_product_uom AS quantity,
                   concat_ws(' / ', c.name, m.reference, m.gt_smc_consumption_type, t.name, m.id) AS reference
              FROM stock_move m JOIN gt_smc_consumption c ON m.gt_smc_consumption_id=c.id
              LEFT JOIN stock_lot t ON t.id=m.gt_smc_consumption_lot_id
             WHERE c.state='posted' AND m.state='done'""")


class Adjustment(models.Model):
    _name = 'gt.smc.adjustment'
    _inherit = 'gt.smc.control'
    _description = 'Site Material Correction'
    _prefix = 'COR'
    _key = 'adjustment_id'
    _editors = ('engineer', 'supervisor', 'controller')
    _inputs = {'adjustment_type', 'original_consumption_id', 'original_issue_id', 'original_return_id',
               'review_id', 'classification', 'adjustment_date', 'reason', 'line_ids', 'recoverable',
               'quality_verified', 'corrected_reference'}
    _purposes = {'submitted': 'Review material correction', 'approved': 'Post verified material reversal'}

    state = fields.Selection(COMMON + [('posted', 'Posted')], default='draft', readonly=True, tracking=True,
                             required=True, index=True)
    adjustment_type = fields.Selection([('installed', 'Installed consumption reversal'), ('wastage', 'Wastage reversal'),
        ('issue', 'Issue reference correction'), ('return', 'Return reference correction'),
        ('classification', 'Movement classification correction')], required=True, default='installed')
    original_consumption_id = relation('consumption', check_company=True,
        domain="[('site_id','=',site_id),('state','=','posted')]")
    original_issue_id = relation('issue', check_company=True,
        domain="[('site_id','=',site_id),('state','in',['issued','partially_issued','closed_partial'])]")
    original_return_id = relation('return', check_company=True,
        domain="[('site_id','=',site_id),('state','in',['returned','partial','closed_partial'])]")
    review_id = relation('movement.review', check_company=True,
        domain="[('site_id','=',site_id),('state','=','approved')]")
    classification = fields.Selection(CLASSES)
    corrected_reference = fields.Char()
    adjustment_date = fields.Date(default=fields.Date.context_today, required=True, index=True)
    reason = fields.Text(required=True)
    recoverable = fields.Boolean(string='Physically verified present and reusable')
    quality_verified = fields.Boolean(string='All applicable quality checks completed')
    evidence_ids = fields.One2many('gt.smc.evidence', 'adjustment_id')
    line_ids = fields.One2many('gt.smc.adjustment.line', 'adjustment_id')
    picking_ids = fields.One2many('stock.picking', 'gt_smc_adjustment_id', readonly=True)
    posted_by = identity()
    posting_datetime = fields.Datetime(index=True, readonly=True)

    def _cancellable(self):
        return ('approved',)

    def _validate_draft(self):
        for doc in self:
            reason_required(self, doc.reason)
            for key in ('original_issue_id', 'original_return_id', 'original_consumption_id', 'review_id'):
                ref = doc[key]
                if ref and (ref.site_id != doc.site_id or ref.company_id != doc.company_id):
                    raise UserError(_('The original record must belong to this site and company.'))
            doc.line_ids._validate()

    def _verify(self):
        self._validate_draft()
        self._proof()
        kind = self.adjustment_type
        if sum(bool(r) for r in (self.original_consumption_id, self.original_issue_id,
                                 self.original_return_id, self.review_id)) != 1:
            raise UserError(_('Specify exactly one original document.'))
        if kind in PHYSICAL:
            self.site_id._validate_consumption()
            if (not self.recoverable or not self.quality_verified or not self.line_ids
                    or self.original_consumption_id.state != 'posted'):
                raise UserError(_('Confirm physical recovery and applicable quality checks for posted consumption.'))
            self.line_ids._check_limits()
        elif self.line_ids:
            raise UserError(_('Reference and classification corrections cannot move materials.'))
        elif kind == 'classification':
            self._auth_for_classification()
            if not self.classification or self.review_id.state != 'approved':
                raise UserError(_('Choose an approved explanation and the corrected classification.'))
            self.review_id._verify_movement()
        else:
            reason_required(self, self.corrected_reference)
            record = self.original_issue_id if kind == 'issue' else self.original_return_id
            if not record or not record.sudo().picking_ids.move_ids.filtered(lambda m: m.state == 'done'):
                raise UserError(_('Select an original document with a completed transfer.'))

    def _auth_for_classification(self):
        if self.requested_by != self.site_id.reconciliation_manager_id or (
                self.submitted_by and self.submitted_by != self.site_id.reconciliation_manager_id):
            raise UserError(_('The assigned controller must submit classification corrections.'))

    def _prepare_submission(self):
        self._verify()
        if self.adjustment_type == 'classification' and self.env.user != self.site_id.reconciliation_manager_id:
            raise UserError(_('The assigned controller must submit this correction.'))
        return {}

    def _prepare_approval(self):
        self._verify()
        for line in self.line_ids:
            line._save(approved_reversal_qty=line.requested_reversal_qty)
        return dict(reason=self.reason, data={str(l.original_stock_move_id.id): l.requested_reversal_qty
                                             for l in self.line_ids})

    def action_post(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            physical = self.adjustment_type in PHYSICAL
            if physical:
                self._operator(('approved', 'posted'))
            else:
                self._check(('approved', 'posted'), self._approvers)
            if self.state == 'posted':
                return True
            doc = self.with_context({'allowed_company_ids': self.company_id.ids, 'lang': self.env.lang})
            doc._verify()
            if physical:
                with authorized(doc):
                    picking = doc._restore()
                event = doc.adjustment_type + '_reversed'
            else:
                picking = None
                event = 'classification_corrected' if doc.review_id else 'reference_corrected'
            doc._change('posted', event, doc.reason, picking=picking, posted_by=self.env.uid,
                        posting_datetime=fields.Datetime.now(), data={'reference': doc.corrected_reference,
                                                                     'classification': doc.classification})
        return True

    def _restore(self):
        site = self.site_id
        def on_hand():
            groups = self.env['stock.quant'].sudo()._read_group([
                ('company_id', '=', site.company_id.id), ('location_id', '=', site.location_id.id),
                ('product_id', 'in', self.line_ids.product_id.ids), ('owner_id', '=', False), ('package_id', '=', False)],
                ['product_id', 'lot_id'], ['quantity:sum'])
            return {(p.id, lot.id): qty for p, lot, qty in groups}

        before = on_hand()
        expected = defaultdict(float)
        source = site.consumption_location_id if self.adjustment_type == 'installed' else site.wastage_location_id
        transfer = self.env['stock.picking'].create({
            ADJ: self.id, 'picking_type_id': site.consumption_picking_type_id.id, 'origin': self.name,
            'company_id': self.company_id.id, 'location_id': source.id, 'location_dest_id': site.location_id.id})
        for line in self.line_ids:
            origin = line.original_stock_move_id
            self.env['stock.move'].create({
                AL: line.id, 'origin_returned_move_id': origin.id, 'picking_id': transfer.id, 'origin': self.name,
                'company_id': self.company_id.id, 'location_id': source.id, 'location_dest_id': site.location_id.id,
                'product_id': line.product_id.id, 'uom_id': line.product_uom_id.id,
                'product_uom_qty': line.approved_reversal_qty})
        transfer.action_confirm()
        transfer.move_ids._do_unreserve()
        for move in transfer.move_ids:
            line = move[AL]
            move.move_line_ids = [fields.Command.clear(), fields.Command.create(dict(
                move_id=move.id, picking_id=transfer.id, product_id=line.product_id.id, uom_id=line.product_uom_id.id,
                quantity=line.approved_reversal_qty, lot_id=line.lot_id.id, location_id=source.id,
                location_dest_id=site.location_id.id))]
        transfer.move_ids.picked = True
        if (transfer.button_validate() is not True or transfer.state != 'done' or transfer.backorder_ids
                or transfer.move_ids[AL] != self.line_ids):
            raise UserError(_('Every approved reversal must complete together.'))
        for m in transfer.move_ids:
            line = m[AL]
            expected[m.product_id.id, line.lot_id.id] += m.quantity_product_uom
            if (m.state != 'done' or m.move_dest_ids or m.is_scrap or m.company_id != self.company_id
                    or m.origin_returned_move_id != line.original_stock_move_id or m.product_id != line.product_id
                    or abs(m.quantity_product_uom - line.approved_reversal_qty) > 1e-9 or not m.move_line_ids
                    or any(ml.state != 'done' or ml.picking_id != transfer or ml.lot_id != line.lot_id or ml.location_id != source
                           or ml.product_id != line.product_id or ml.location_dest_id != site.location_id
                           or ml.owner_id or ml.package_id or ml.result_package_id for ml in m.move_line_ids)):
                raise UserError(_('The completed reversal does not match its authorization.'))
            self._event('reversal_completed', move=line.original_stock_move_id, picking=transfer,
                        data={'reversal': m.id, 'quantity': m.quantity_product_uom, 'lot': line.lot_id.id})
        after = on_hand()
        if any(abs(after.get(k, 0) - before.get(k, 0) - qty) > 1e-9 for k, qty in expected.items()):
            raise UserError(_('The verified physical increase does not match the reversal.'))
        return transfer


class AdjustmentLine(models.Model):
    _name = 'gt.smc.adjustment.line'
    _inherit = 'gt.smc.control.line'
    _description = 'Original material reversal allocation'
    _parent = 'adjustment_id'
    _inputs = {'source_id', 'requested_reversal_qty', 'notes'}

    adjustment_id = relation('adjustment', required=True)
    site_id = fields.Many2one(related='adjustment_id.site_id', store=True, index=True)
    company_id = fields.Many2one(related='adjustment_id.company_id', store=True, index=True)
    source_id = fields.Many2one('gt.smc.reversal.source', required=True, index=True, ondelete='no action')
    original_stock_move_id = fields.Many2one('stock.move', compute='_original', store=True, index=True, ondelete='restrict')
    original_stock_move_line_id = fields.Many2one('stock.move.line', compute='_original', store=True, ondelete='restrict')
    original_consumption_line_id = fields.Many2one(related='original_stock_move_id.gt_smc_consumption_line_id', store=True)
    product_id = fields.Many2one(related='original_stock_move_id.product_id', store=True, index=True)
    product_uom_id = fields.Many2one(related='original_stock_move_id.uom_id', store=True)
    original_qty = measure(related='original_stock_move_id.quantity_product_uom', store=True)
    lot_id = fields.Many2one(related='original_stock_move_id.gt_smc_consumption_lot_id', store=True)
    lot_name = fields.Char(related='lot_id.name')
    previously_reversed_qty = measure(compute='_limits')
    available_reversal_qty = measure(compute='_limits')
    requested_reversal_qty = measure(required=True)
    approved_reversal_qty = measure(readonly=True)
    actual_reversed_qty = measure(compute='_limits')
    notes = fields.Text()
    _source_once = models.Constraint('UNIQUE(adjustment_id,source_id)', 'Use an original move only once per request.')

    @api.depends('source_id')
    def _original(self):
        for line in self:
            move = self.env['stock.move'].sudo().browse(line.source_id.id)
            line.original_stock_move_id = move
            line.original_stock_move_line_id = move.move_line_ids if len(move.move_line_ids) == 1 else False

    def _validate(self):
        for line in self:
            line.source_id.check_access('read')
            origin = line.sudo().original_stock_move_id
            doc, site = line.adjustment_id, line.site_id
            dest = site.wastage_location_id if doc.adjustment_type == 'wastage' else site.consumption_location_id
            qty = line.requested_reversal_qty
            if (not line.source_id.exists() or origin.state != 'done' or origin.company_id != doc.company_id
                    or origin.gt_smc_consumption_id != doc.original_consumption_id or doc.original_consumption_id.state != 'posted'
                    or origin.gt_smc_consumption_type != doc.adjustment_type or origin.location_id != site.location_id
                    or origin.location_dest_id != dest or origin.is_scrap != (doc.adjustment_type == 'wastage')
                    or origin.uom_id != origin.product_id.uom_id or origin.gt_smc_consumption_line_id.site_id != site
                    or not origin.move_line_ids or any(ml.lot_id != line.lot_id or ml.package_id or ml.owner_id
                        or ml.result_package_id or ml.state != 'done' or ml.location_dest_id != dest
                        or ml.location_id != site.location_id for ml in origin.move_line_ids)
                    or not isfinite(qty) or qty <= 0 or origin.uom_id.round(qty) != qty
                    or origin.product_id.tracking == 'serial' and qty != 1):
                raise UserError(_('Choose a compatible completed consumption movement and positive inventory units.'))

    @api.depends('source_id', 'adjustment_id.state', 'site_id.adjustment_ids.state')
    def _limits(self):
        totals = defaultdict(float)
        posted = defaultdict(float)
        ids = self.original_stock_move_id.ids
        for line, qty in self.env['stock.move'].sudo()._read_group([
                ('state', '=', 'done'), (AL + '.adjustment_id.state', '=', 'posted'),
                ('origin_returned_move_id', 'in', ids)], [AL], ['quantity_product_uom:sum']):
            posted[line.id] += qty
            totals[line.original_stock_move_id.id] += qty
        commitments = dict((m.id, q) for m, q in self.sudo()._read_group([
            ('original_stock_move_id', 'in', ids), ('adjustment_id.state', '=', 'approved')],
            ['original_stock_move_id'], ['approved_reversal_qty:sum']))
        for line in self:
            key = line.original_stock_move_id.id
            line.actual_reversed_qty = posted[line.id]
            line.previously_reversed_qty = totals[key] - posted[line.id]
            own = line.approved_reversal_qty if line.adjustment_id.state == 'approved' else 0
            line.available_reversal_qty = line.original_qty - totals[key] - commitments.get(key, 0) + own

    def _check_limits(self):
        self.env.cr.execute('SELECT id FROM gt_smc_consumption WHERE id IN %s ORDER BY id FOR UPDATE',
                            [tuple(self.adjustment_id.original_consumption_id.ids)])
        self.env.cr.execute('SELECT id FROM stock_move WHERE id IN %s ORDER BY id FOR UPDATE',
                            [tuple(self.original_stock_move_id.ids)])
        self.invalidate_recordset(['actual_reversed_qty', 'previously_reversed_qty', 'available_reversal_qty'])
        serials = self.filtered(lambda l: l.product_id.tracking == 'serial').lot_id
        if serials:
            self.env.cr.execute('SELECT id FROM stock_lot WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(serials.ids)])
            self.env.cr.execute('UPDATE stock_lot SET write_date=write_date WHERE id IN %s', [tuple(serials.ids)])
            if self.env['stock.quant'].sudo().search_count([
                    ('lot_id', 'in', serials.ids), ('location_id.usage', 'in', ['internal', 'transit']),
                    ('quantity', '>', 0)], limit=1):
                raise UserError(_('This serial already exists in physical inventory.'))
        for line in self:
            if (line.requested_reversal_qty > line.available_reversal_qty + 1e-9
                    or line.sudo().original_stock_move_id.returned_move_ids.filtered(
                        lambda m: not m[AL] and m.state != 'cancel')):
                raise UserError(_('The reversal exceeds the remaining verified quantity.'))
