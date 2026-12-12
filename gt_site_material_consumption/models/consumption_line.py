import math
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from .common import FINANCE, PREFIX

KINDS = [('installed', 'Installed'), ('wastage', 'Wastage')]
SNAPSHOT = ('planned_qty_snapshot', 'tolerance_snapshot', 'previous_posted_qty',
            'other_approved_unposted_qty', 'projected_cumulative_qty', 'allowed_qty',
            'excess_qty', 'tolerance_breach_qty')


def measure(**kwargs):
    return fields.Float(digits=0, min_display_digits='Product Unit', aggregator=False, **kwargs)


def normalize(unit, base, qty):
    if not unit or not base or not unit.active or not base.active or not unit._has_common_reference(base):
        raise ValidationError(unit.env._('Choose an active unit compatible with the inventory unit.'))
    raw = unit._compute_quantity(qty, base, round=False)
    if (not math.isfinite(qty) or not math.isfinite(raw) or qty < 0 or
            (qty and (unit.is_zero(qty) or base.is_zero(raw) or raw < 0))):
        raise ValidationError(unit.env._('Use finite nonnegative quantities that remain positive after conversion and rounding.'))
    return base.round(raw)


def clean_defaults(records):
    return records.with_context({k: v for k, v in records.env.context.items() if not k.startswith('default_')})


class Detail(models.AbstractModel):
    _name = 'gt.smc.consumption.detail'
    _description = 'Controlled consumption detail'
    _check_company_auto = True
    _parent_key = 'consumption_id'
    _editable_fields = set()

    def _documents(self):
        return self.consumption_id

    def _check_inputs(self, vals, creating=False):
        if set(vals) - self._editable_fields - ({self._parent_key} if creating else set()):
            raise UserError(_('Ownership, calculated fields and approval snapshots are protected.'))
        for key in ('installed_qty', 'wastage_qty', 'quantity'):
            if key in vals:
                try:
                    number = float(vals[key])
                except (TypeError, ValueError, OverflowError):
                    raise ValidationError(_('Enter a numeric quantity.')) from None
                if not math.isfinite(number) or number < 0:
                    raise ValidationError(_('Quantities must be finite and nonnegative.'))

    @api.model_create_multi
    def create(self, vals_list):
        key = self._parent_key
        values = [dict(v, **{key: v.get(key) or self.env.context.get('default_' + key)}) for v in vals_list]
        for vals in values:
            self._check_inputs(vals, True)
            if not vals[key]:
                raise ValidationError(_('A parent record is required.'))
        parents = self.env[self._fields[key].comodel_name].browse([v[key] for v in values])
        with self.env.cr.savepoint():
            (parents if key == 'consumption_id' else parents.consumption_id)._editable()
            records = super(Detail, clean_defaults(self)).create(values)
            records._validate_detail()
            return records

    def write(self, vals):
        self._check_inputs(vals)
        with self.env.cr.savepoint():
            self._documents()._editable()
            result = super().write(vals)
            self._validate_detail()
            return result

    def unlink(self):
        self._documents()._editable()
        return super().unlink()


class ConsumptionLine(models.Model):
    _name = 'gt.smc.consumption.line'
    _inherit = 'gt.smc.consumption.detail'
    _description = 'Daily Material Consumption Line'
    _rec_name = 'product_id'
    _editable_fields = {'product_id', 'product_uom_id', 'plan_line_id', 'task_id', 'installed_qty',
                        'wastage_qty', 'wastage_reason_id', 'wastage_notes', 'unplanned_reason', 'notes', 'allocation_ids'}

    consumption_id = fields.Many2one('gt.smc.consumption', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='consumption_id.company_id', store=True, index=True)
    site_id = fields.Many2one(related='consumption_id.site_id', store=True, index=True)
    project_id = fields.Many2one(related='consumption_id.project_id')
    plan_id = fields.Many2one(related='consumption_id.plan_id')
    plan_line_id = fields.Many2one('gt.smc.plan.line', check_company=True, ondelete='restrict',
                                  domain="[('plan_id', '=', plan_id)]")
    task_id = fields.Many2one('project.task', check_company=True, ondelete='restrict',
                             domain="[('project_id', '=', project_id)]")
    product_id = fields.Many2one('product.product', check_company=True, required=True, ondelete='restrict', index=True,
        domain="[('is_storable', '=', True), ('type', '=', 'consu'), '|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    product_uom_id = fields.Many2one('uom.uom', required=True, ondelete='restrict')
    normalized_uom_id = fields.Many2one(related='product_id.uom_id', store=True)
    installed_qty = measure()
    wastage_qty = measure()
    total_consumption_qty = measure(compute='_quantities', store=True)
    normalized_installed_qty = measure(compute='_quantities', store=True)
    normalized_wastage_qty = measure(compute='_quantities', store=True)
    normalized_total_qty = measure(compute='_quantities', store=True)
    wastage_reason_id = fields.Many2one('gt.smc.wastage.reason', check_company=True, ondelete='restrict',
        domain="[('company_id', '=', company_id), ('active', '=', True)]")
    wastage_notes = fields.Text()
    reason_snapshot = fields.Text(readonly=True, copy=False)
    is_unplanned = fields.Boolean(compute='_unplanned', store=True)
    unplanned_reason = fields.Text()
    notes = fields.Text()
    allocation_ids = fields.One2many('gt.smc.consumption.allocation', 'consumption_line_id', copy=False)
    stock_move_ids = fields.One2many('stock.move', 'gt_smc_consumption_line_id', readonly=True)
    scrap_ids = fields.One2many('stock.move', 'gt_smc_consumption_line_id',
                                domain=[('gt_smc_consumption_type', '=', 'wastage')], readonly=True)
    planned_qty_snapshot = measure(readonly=True, copy=False)
    tolerance_snapshot = measure(readonly=True, copy=False)
    previous_posted_qty = measure(readonly=True, copy=False)
    other_approved_unposted_qty = measure(readonly=True, copy=False)
    projected_cumulative_qty = measure(readonly=True, copy=False)
    allowed_qty = measure(readonly=True, copy=False)
    excess_qty = measure(readonly=True, copy=False)
    tolerance_breach_qty = measure(readonly=True, copy=False)
    gross_issued = measure(compute='_live')
    gross_installed = measure(compute='_live')
    gross_wasted = measure(compute='_live')
    net_installed = measure(compute='_live')
    net_wastage = measure(compute='_live')
    net_consumption = measure(compute='_live')
    pending_qty = measure(compute='_live', groups=','.join(
        [FINANCE, PREFIX + 'group_engineer', PREFIX + 'group_supervisor']))
    live_planned = measure(compute='_live')
    live_posted = measure(compute='_live')
    live_commitments = measure(compute='_live')
    live_projected = measure(compute='_live')
    live_allowed = measure(compute='_live')
    live_excess = measure(compute='_live')
    live_breach = measure(compute='_live')
    remaining_allowance = measure(compute='_live')
    currency_id = fields.Many2one(related='company_id.currency_id')
    budget_rate_snapshot = fields.Float(digits=0, readonly=True, copy=False, groups=FINANCE, aggregator=False)
    cost_available = fields.Boolean(readonly=True, copy=False, groups=FINANCE)
    installed_cost = fields.Monetary(compute='_costs', groups=FINANCE)
    wastage_cost = fields.Monetary(compute='_costs', groups=FINANCE)
    usage_cost = fields.Monetary(compute='_costs', groups=FINANCE)
    _unique_product_task = models.UniqueIndex('(consumption_id, product_id, COALESCE(task_id, 0))',
                                               'Use one line per material and task.')

    @api.onchange('plan_line_id')
    def _onchange_plan_line(self):
        if self.plan_line_id:
            self.product_id = self.plan_line_id.product_id
            self.task_id = self.plan_line_id.task_id
            self.product_uom_id = self.plan_line_id.product_uom_id

    @api.onchange('product_id')
    def _onchange_product(self):
        self.product_uom_id = self.product_id.uom_id

    @api.depends('plan_line_id')
    def _unplanned(self):
        for line in self:
            line.is_unplanned = not line.plan_line_id

    @api.depends('installed_qty', 'wastage_qty', 'product_uom_id', 'product_id.uom_id')
    def _quantities(self):
        for line in self:
            unit, base = line.product_uom_id, line.product_id.uom_id
            line.total_consumption_qty = line.installed_qty + line.wastage_qty
            line.normalized_installed_qty = normalize(unit, base, line.installed_qty) if unit and base else 0
            line.normalized_wastage_qty = normalize(unit, base, line.wastage_qty) if unit and base else 0
            line.normalized_total_qty = line.normalized_installed_qty + line.normalized_wastage_qty

    @api.depends('cost_available', 'budget_rate_snapshot', 'normalized_installed_qty', 'normalized_wastage_qty')
    def _costs(self):
        for line in self:
            for key in ('installed', 'wastage', 'total'):
                amount = line['normalized_' + key + '_qty'] * line.budget_rate_snapshot
                line[('usage' if key == 'total' else key) + '_cost'] = line.currency_id.round(amount) if line.cost_available else False

    def _validate_detail(self, posting=False):
        for line in self:
            product, plan_line = line.product_id, line.plan_line_id
            if (not product.active or product.type != 'consu' or not product.is_storable
                    or product.company_id and product.company_id != line.company_id):
                raise ValidationError(_('Use active inventory-tracked goods in the site company.'))
            if line.task_id and (line.task_id.project_id != line.project_id or
                    line.task_id.company_id and line.task_id.company_id != line.company_id):
                raise ValidationError(_('The task must belong to the site project and company.'))
            amounts = [normalize(line.product_uom_id, product.uom_id, q) for q in (line.installed_qty, line.wastage_qty)]
            if not sum(amounts) or not math.isfinite(sum(amounts)) or not math.isfinite(line.total_consumption_qty):
                raise ValidationError(_('Enter a positive installed or wasted quantity.'))
            if amounts != [line.normalized_installed_qty, line.normalized_wastage_qty]:
                raise ValidationError(_('The inventory conversion changed. Recheck the quantities.'))
            if plan_line:
                if (plan_line.plan_id != line.plan_id or plan_line.product_id != product or plan_line.task_id != line.task_id):
                    raise ValidationError(_('Material and task must match the selected revision line.'))
            elif (not line.site_id.allow_unplanned_issue or not (line.unplanned_reason or '').strip()
                  or any(p.product_id == product and p.task_id == line.task_id for p in line.plan_id.line_ids)):
                raise ValidationError(_('Select the matching plan line. Absent materials require site permission and a reason.'))
            reason = line.wastage_reason_id
            if line.wastage_qty:
                if not reason or reason.company_id != line.company_id or (not posting and not reason.active):
                    raise ValidationError(self.env._('Choose an active wastage reason from the site company.'))
                if (reason.code == 'OTHER' or reason.name.lower() == 'other') and not (line.wastage_notes or '').strip():
                    raise ValidationError(_('Explain the Other wastage reason.'))
            elif reason:
                raise ValidationError(_('Only wasted material can have a wastage reason.'))
        for doc in self.consumption_id:
            for lines in doc.line_ids.grouped('product_id').values():
                if len(lines) > 1 and (any(lines.mapped('is_unplanned')) or len(lines.plan_line_id) != len(lines)):
                    raise ValidationError(_('Repeated materials require distinct planned tasks.'))

    def _key(self):
        return self.site_id.id, self.product_id.id, self.task_id.id

    def _usage(self):
        """Gross native completions and separate requests, indexed by site/product/task."""
        self.check_access('read')
        totals = defaultdict(lambda: defaultdict(float))
        domain = [('site_id', 'in', self.site_id.ids), ('product_id', 'in', self.product_id.ids)]
        groups = self.sudo()._read_group(domain + [('consumption_id.state', 'in', ['approved', 'submitted', 'pending_manager'])],
            ['site_id', 'product_id', 'task_id', 'consumption_id'], ['normalized_total_qty:sum'])
        for site, product, task, doc, qty in groups:
            totals[site.id, product.id, task.id]['approved' if doc.state == 'approved' else 'pending'] += qty
        moves = self.env['stock.move'].sudo()
        for field, issue in [('gt_smc_consumption_line_id', False), ('gt_smc_issue_line_id', True)]:
            filters = [(field + '.' + name, op, val) for name, op, val in domain] + [('state', '=', 'done')]
            if not issue:
                filters.append((field + '.consumption_id.state', '=', 'posted'))
            for detail, kind, qty in moves._read_group(filters, [field, 'gt_smc_consumption_type'], ['quantity_product_uom:sum']):
                totals[detail.site_id.id, detail.product_id.id, detail.task_id.id]['issued' if issue else kind] += qty
        link = 'gt_smc_adjustment_line_id'
        for detail, qty in moves._read_group([
                (link + '.site_id', 'in', self.site_id.ids), ('product_id', 'in', self.product_id.ids),
                (link + '.adjustment_id.state', '=', 'posted'), ('state', '=', 'done')],
                [link], ['quantity_product_uom:sum']):
            source = detail.original_consumption_line_id
            totals[source._key()][detail.adjustment_id.adjustment_type + '_reversal'] += qty
            totals[source._key()]['reversed', source.id] += qty
        return totals

    def _net(self, amounts):
        return amounts['installed'] + amounts['wastage'] - amounts['installed_reversal'] - amounts['wastage_reversal']

    def _comparisons(self, usage=None):
        if usage is None:
            usage = self._usage()
        effective = {site.id: {(p.product_id.id, p.task_id.id): p.normalized_qty
                     for p in site._effective_plan().line_ids} for site in self.site_id}
        result = {}
        for line in self:
            site, unit, qty = line.site_id, line.product_id.uom_id, line.normalized_total_qty
            amounts = usage[line._key()]
            if line.consumption_id.state == 'posted':
                qty -= amounts['reversed', line.id]
            posted = line._net(amounts) - (qty if line.consumption_id.state == 'posted' else 0)
            other = amounts['approved'] - (qty if line.consumption_id.state == 'approved' else 0)
            planned = effective.get(site.id, {}).get((line.product_id.id, line.task_id.id), 0)
            projected = posted + other + qty
            allowed = planned * (1 + site.consumption_tolerance / 100)
            rounded = unit.round if unit else float
            result[line] = dict(zip(SNAPSHOT, [rounded(planned), site.consumption_tolerance,
                rounded(posted), rounded(other), rounded(projected), rounded(allowed),
                max(0, rounded(projected) - rounded(planned)), max(0, rounded(projected) - rounded(allowed))]))
        return result

    @api.depends('normalized_total_qty', 'site_id.consumption_tolerance', 'task_id', 'product_id',
                 'consumption_id.state', 'site_id.consumption_ids.state', 'site_id.plan_ids.state',
                 'site_id.adjustment_ids.state')
    def _live(self):
        usage = self._usage()
        for line, data in self._comparisons(usage).items():
            totals = usage[line._key()]
            line.gross_issued = totals['issued']
            line.gross_installed = totals['installed']
            line.gross_wasted = totals['wastage']
            line.net_installed = totals['installed'] - totals['installed_reversal']
            line.net_wastage = totals['wastage'] - totals['wastage_reversal']
            line.net_consumption = line._net(totals)
            line.pending_qty = totals['pending']
            line.live_planned, _, line.live_posted, line.live_commitments, line.live_projected, line.live_allowed, line.live_excess, line.live_breach = data.values()
            # Projection excludes the current line before adding it back.
            # Remaining base must instead count every active commitment exactly once.
            remaining = line.live_planned - line._net(totals) - totals['approved']
            line.remaining_allowance = max(0, line.product_id.uom_id.round(remaining) if line.product_id else 0)

    def _snapshot(self, data=None):
        self.ensure_one()
        reason = self.wastage_reason_id
        values = dict(data or dict.fromkeys(SNAPSHOT, False))
        values.update(cost_available=bool(data and self.plan_line_id),
                      budget_rate_snapshot=self.plan_line_id.sudo().normalized_budget_rate if data else False,
                      reason_snapshot=' | '.join(filter(None, [reason.code, reason.name, reason.description])) if data and reason else False)
        # Only these server-derived financial fields need elevated write access.
        super(Detail, self.sudo()).write(values)

    def _parts(self):
        """Yield exact approved stock buckets, including a single implicit untracked bucket."""
        for line in self:
            for kind, label in KINDS:
                qty = line['normalized_' + kind + '_qty']
                parts = line.allocation_ids.filtered(lambda a: a.allocation_type == kind)
                if parts or line.product_id.tracking:
                    if line.normalized_uom_id.compare(sum(parts.mapped('normalized_qty')), qty):
                        raise ValidationError(_('Tracking quantities must match installed and wasted quantities separately.'))
                    for part in parts:
                        yield line, kind, part.lot_id.id, part.normalized_qty
                elif qty:
                    yield line, kind, False, qty


class ConsumptionAllocation(models.Model):
    _name = 'gt.smc.consumption.allocation'
    _inherit = 'gt.smc.consumption.detail'
    _description = 'Consumption Tracking Allocation'
    _parent_key = 'consumption_line_id'
    _editable_fields = {'lot_id', 'allocation_type', 'quantity', 'package_id', 'site_stock_id'}

    consumption_line_id = fields.Many2one('gt.smc.consumption.line', required=True, ondelete='cascade', index=True)
    consumption_id = fields.Many2one(related='consumption_line_id.consumption_id', store=True, index=True)
    company_id = fields.Many2one(related='consumption_line_id.company_id', store=True)
    site_id = fields.Many2one(related='consumption_line_id.site_id', store=True, index=True)
    product_id = fields.Many2one(related='consumption_line_id.product_id', store=True)
    allocation_type = fields.Selection(KINDS, required=True, default='installed')
    lot_id = fields.Many2one('stock.lot', ondelete='restrict', required=True, index=True)
    lot_name = fields.Char(related='lot_id.name')
    package_id = fields.Many2one('stock.package')
    site_stock_id = fields.Many2one('gt.smc.site.stock', store=False, compute='_stock_choice', inverse='_set_choice',
        domain="[('site_id', '=', site_id), ('product_id', '=', product_id), ('eligible_quantity', '>', 0), ('lot_name','!=',False)]")
    quantity = measure(required=True, default=1)
    normalized_qty = measure(compute='_normalized', store=True)
    _unique_lot = models.Constraint('UNIQUE(consumption_line_id, allocation_type, lot_id)',
                                    'Combine quantities for the same lot and allocation type.')

    def _stock_choice(self):
        for row in self:
            row.site_stock_id = False

    def _set_choice(self):
        # Transient selector. Only the permanent lot identity is stored.
        pass

    def _check_inputs(self, vals, creating=False):
        super()._check_inputs(vals, creating)
        if choice := vals.pop('site_stock_id', False):
            stock = self.env['gt.smc.site.stock'].browse(choice)
            stock.check_access('read')
            parents = (self.env['gt.smc.consumption.line'].browse(vals['consumption_line_id'])
                       if creating else self.consumption_line_id)
            if (not stock.exists() or stock.eligible_quantity <= 0 or stock.site_id != parents.site_id
                    or stock.product_id != parents.product_id):
                raise ValidationError(_('Choose an available unpackaged lot without a third-party owner.'))
            vals['lot_id'] = stock.sudo().lot_id.id
        if vals.get('package_id'):
            raise UserError(_('Unpack the material at the site before consuming it. Packaged stock is unsupported.'))

    @api.depends('quantity', 'consumption_line_id.product_uom_id', 'consumption_line_id.product_id')
    def _normalized(self):
        for row in self:
            line = row.consumption_line_id
            row.normalized_qty = normalize(line.product_uom_id, line.product_id.uom_id, row.quantity)

    def _validate_detail(self):
        if not self:
            return
        # Also check direct lot_id inputs before accepting a draft. A lot name
        # must never become visible just because it exists in the same company.
        stock = self.env['gt.smc.site.stock'].sudo()._read_group([
            ('site_id', 'in', self.site_id.ids), ('lot_id', 'in', self.lot_id.ids),
            ('product_id', 'in', self.product_id.ids)],
            ['site_id', 'product_id', 'lot_id'], ['eligible_quantity:sum'])
        available = {(site.id, product.id, lot.id) for site, product, lot, qty in stock if qty > 0}
        for row in self:
            if (row.site_id.id, row.product_id.id, row.lot_id.id) not in available:
                raise ValidationError(_('Select a lot or serial with eligible stock at this site.'))
            lot = row.sudo().lot_id
            if (not row.product_id.tracking or not lot or lot.product_id != row.product_id
                    or lot.company_id and lot.company_id != row.company_id or row.package_id or row.normalized_qty <= 0):
                raise ValidationError(_('Use a positive allocation for an existing site lot of this material and company.'))
            if row.product_id.tracking == 'serial' and row.normalized_qty != 1:
                raise ValidationError(_('Allocate exactly one inventory unit per serial number.'))
