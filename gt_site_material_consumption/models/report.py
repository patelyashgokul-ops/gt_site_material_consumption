"""User-owned report slices. Never persist workflow or stock changes here."""
from collections import defaultdict
from datetime import timedelta
from uuid import uuid4

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools import format_amount, format_datetime

from .common import FINANCE, PREFIX
from .consumption_line import clean_defaults

TYPES = [('summary', 'Site Material Summary'), ('comparison', 'Approved vs Actual Consumption'),
         ('waste', 'Wastage Analysis'), ('transfers', 'Material Issue and Return Statement'),
         ('snapshot', 'Stock Reconciliation Statement'), ('finance', 'Material Usage Cost Variance'),
         ('stock', 'Unused Material'), ('issue', 'Material Issues'), ('return', 'Material Returns'),
         ('excess', 'Excess Consumption'), ('history', 'Consumption History'),
         ('desk', 'Approval Desk'), ('exceptions', 'Stock Exceptions'),
         ('closure', 'Site Closure and Review')]
STAGES = {
    'plan': ('submitted',), 'issue': ('submitted', 'approved', 'in_progress', 'partially_issued'),
    'consumption': ('submitted', 'pending_manager', 'approved'),
    'return': ('submitted', 'approved', 'in_progress', 'partial'),
    'adjustment': ('submitted', 'approved'), 'opening': ('submitted',),
    'movement.review': ('submitted', 'draft'), 'reconciliation': ('review',),
}
MONEY = 'rate budget installed_value waste_value usage_value variance_value historical_value gross_waste_value reversed_waste_value historical_waste unused_value residual_value'.split()
QUANTITY = ('planned gross_installed installed_reversal installed gross_waste waste_reversal waste consumed '
            'commitment pending projected remaining variance excess tolerance breach requested approved reserved '
            'completed cancelled opening issued returned expected physical available difference explained adjusted residual count_difference').split()


def financial(env):
    return any(env.user.has_group(group) for group in FINANCE.split(','))


def percent(numerator, denominator):
    return f'{100 * numerator / denominator:.2f}%' if denominator else 'N/A'


def dashboard(env, **context):
    return dict(type='ir.actions.act_window', name=env._('Material dashboard'),
                res_model='gt.smc.report.wizard', views=[(False, 'form')], context=context)


def net(row):
    row['installed'] = row['gross_installed'] - row['installed_reversal']
    row['waste'] = row['gross_waste'] - row['waste_reversal']
    row['consumed'] = row['installed'] + row['waste']
    row['waste_percent'] = percent(row['waste'], row['consumed'])


def compare(row, product, site, currency):
    net(row)
    planned, actual = row['planned'], row['consumed']
    variance = product.uom_id.round(actual - planned)
    limit = product.uom_id.round(planned * (1 + site.consumption_tolerance / 100))
    row.update(variance=variance, remaining=-variance, excess=max(variance, 0), tolerance=limit,
               breach=max(0, product.uom_id.round(actual - limit)), unplanned=not planned,
               projected=actual + row['commitment'], variance_percent=percent(variance, planned),
               utilization=percent(actual, planned))
    if currency:
        row.setdefault('basis', 'missing')
        if row['basis'] == 'available':
            for key, qty in [('budget', planned), ('installed_value', row['installed']),
                             ('waste_value', row['waste']), ('usage_value', actual)]:
                row[key] = currency.round(row['rate'] * qty)
            row['variance_value'] = currency.round(row['usage_value'] - row['budget'])


class Report(models.TransientModel):
    _name = 'gt.smc.report'
    _description = 'Site material analysis'
    _rec_name = 'site_id'
    _order = 'site_id, product_id, task_id, id'

    company_id = fields.Many2one('res.company', required=True)
    currency_id = fields.Many2one('res.currency')
    site_id = fields.Many2one('gt.smc.site', required=True, index=True)
    project_id = fields.Many2one('project.project')
    warehouse_id = fields.Many2one('stock.warehouse')
    product_id = fields.Many2one('product.product')
    category_id = fields.Many2one('product.category')
    task_id = fields.Many2one('project.task')
    uom_id = fields.Many2one('uom.uom', string='UoM')
    plan_id = fields.Many2one('gt.smc.plan')
    reference = fields.Char()
    source_model = fields.Char()
    source_id = fields.Integer(aggregator=False)
    stage = fields.Char()
    reason = fields.Char()
    responsible_id = fields.Many2one('res.users')
    reviewer = fields.Char()
    activities = fields.Char()
    waiting = fields.Char()
    event_at = fields.Datetime('Event date')
    observation = fields.Date()
    approved_at = fields.Datetime()
    posting_at = fields.Datetime()
    transfer = fields.Char()
    unplanned = fields.Boolean()
    variance_percent = fields.Char()
    utilization = fields.Char()
    waste_percent = fields.Char()
    unresolved = fields.Integer()
    baseline = fields.Char()
    status = fields.Char()
    scope = fields.Char()
    batch = fields.Char(index=True)
    basis = fields.Char(groups=FINANCE)
    historical_basis = fields.Char(groups=FINANCE)
    for key in MONEY:
        locals()[key] = fields.Monetary(groups=FINANCE) if key != 'rate' else fields.Float(groups=FINANCE, digits=0, aggregator=False)
    for key in QUANTITY:
        locals()[key] = fields.Float(digits=0)
    del key

    def _check_measures(self, domain, aggregates):
        measures = {spec.split(':')[0] for spec in aggregates}
        if measures.intersection(MONEY) and not financial(self.env):
            raise AccessError(_('Financial access required.'))
        if measures.intersection(QUANTITY + MONEY):
            rows = self.search(domain)
            if len(set(rows.mapped('batch'))) > 1 or len(rows.company_id) > 1:
                raise UserError(_('Select a single report run and company.'))
            if measures.intersection(QUANTITY) and len(rows.product_id) > 1:
                raise UserError(_('Filter to one product to aggregate quantities.'))
            if 'rate' in measures:
                raise UserError(_('Unit rates cannot be aggregated.'))

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), *args, **kwargs):
        self._check_measures(domain, aggregates)
        return super()._read_group(domain, groupby, aggregates, *args, **kwargs)

    @api.model
    def _read_grouping_sets(self, domain, grouping_sets, aggregates=(), order=None):
        self._check_measures(domain, aggregates)
        return super()._read_grouping_sets(domain, grouping_sets, aggregates, order)

    def export_data(self, fields_to_export):
        # Odoo floats read as 0.0 even when the basis is absent. Keep an
        # approved zero numeric while leaving unavailable cells blank.
        financial_cols = [(i, key) for i, key in enumerate(fields_to_export) if key in MONEY]
        if financial_cols and not financial(self.env):
            raise AccessError(_('Financial access required.'))
        if financial_cols and any('/' in key for key in fields_to_export):
            raise UserError(_('Select direct report columns for financial exports.'))
        result = super().export_data(fields_to_export)
        if financial_cols:
            for record, values in zip(self, result['datas'], strict=True):
                for i, key in financial_cols:
                    historical = key in ('historical_value', 'gross_waste_value', 'reversed_waste_value', 'historical_waste')
                    if (record.historical_basis if historical else record.basis) != 'available':
                        values[i] = ''
        return result

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Generate rows through Material Analysis.'))

    def write(self, vals):
        raise AccessError(_('Report rows are read-only.'))

    def unlink(self):
        if not self.env.su:
            raise AccessError(_('Report rows are read-only.'))
        return super().unlink()

    def action_source(self):
        self.ensure_one()
        self.check_access('read')
        if not self.source_model or not self.source_id:
            raise UserError(_('This row has no single source document.'))
        doc = self.env[self.source_model].browse(self.source_id)
        doc.check_access('read')
        return dict(type='ir.actions.act_window', res_model=doc._name, res_id=doc.id, views=[(False, 'form')])


STOCK_FIELDS = dict(opening='opening_qty', issued='gross_issued_qty', installed='net_installed_qty',
                    waste='net_wastage_qty', consumed='net_consumption_qty', returned='returned_qty',
                    expected='expected_balance_qty', physical='physical_on_hand_qty', reserved='reserved_qty',
                    available='available_qty', difference='discrepancy_qty', explained='explained_external_net_qty',
                    adjusted='adjusted_expected_qty', residual='residual_discrepancy_qty')
CARDS = dict(issue_review=('issue', 'submitted'), partial=('issue', 'partially_issued'),
             issue_ready=('issue', 'approved'), review=('consumption', 'submitted'),
             manager_review=('consumption', 'pending_manager'), to_post=('consumption', 'approved'),
             returns=('return', 'submitted'), corrections=('adjustment', 'submitted'))
TOTALS = ('budget', 'usage_value', 'variance_value', 'historical_value', 'historical_waste')


class Wizard(models.TransientModel):
    _name = 'gt.smc.report.wizard'
    _description = 'Material dashboard'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    site_id = fields.Many2one('gt.smc.site')
    project_id = fields.Many2one('project.project')
    task_id = fields.Many2one('project.task')
    warehouse_id = fields.Many2one('stock.warehouse')
    category_id = fields.Many2one('product.category')
    product_id = fields.Many2one('product.product')
    snapshot_id = fields.Many2one('gt.smc.reconciliation')
    mode = fields.Selection([('current', 'Current Position'), ('period', 'Period Activity')], required=True, default='current')
    date_from = fields.Date()
    date_to = fields.Date()
    observation_dates = fields.Boolean('Filter consumption by observation date')
    report_type = fields.Selection(TYPES, default='comparison', required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')

    @api.depends('site_id.name')
    @api.depends_context('lang')
    def _compute_display_name(self):
        for wizard in self:
            wizard.display_name = (_('Material dashboard · %s') % wizard.site_id.name
                                   if wizard.site_id else _('Material dashboard'))

    @api.onchange('company_id')
    def _reset_company(self):
        self.warehouse_id = self.project_id = self.site_id = self.product_id = False
        self.task_id = self.snapshot_id = False

    @api.onchange('warehouse_id', 'project_id')
    def _reset_project(self):
        self.site_id = self.task_id = self.snapshot_id = False

    @api.onchange('site_id')
    def _reset_site(self):
        self.snapshot_id = self.task_id = False

    @api.onchange('category_id')
    def _reset_product(self):
        self.product_id = False

    def _sites(self):
        self.ensure_one()
        if self.id:
            self.check_access('read')
        if not self.env.user.has_group(PREFIX + 'group_user') or self.company_id not in self.env.companies:
            raise AccessError(_('Select an enabled company.'))
        for name in ('site_id', 'project_id', 'warehouse_id', 'task_id', 'product_id', 'category_id', 'snapshot_id'):
            item = self[name]
            if item:
                item.check_access('read')
                if not item.exists() or 'company_id' in item._fields and item.company_id and item.company_id != self.company_id:
                    raise AccessError(_('Invalid or inaccessible filter.'))
        domain = [('company_id', '=', self.company_id.id), '|', '|', '|', '|',
                  ('manager_id', '=', self.env.uid), ('reconciliation_manager_id', '=', self.env.uid),
                  ('supervisor_ids', 'in', [self.env.uid]), ('engineer_ids', 'in', [self.env.uid]),
                  ('storekeeper_ids', 'in', [self.env.uid])]
        if self.env.user.has_group(PREFIX + 'group_admin'):
            domain = domain[:1]
        if self.project_id:
            domain.append(('project_id', '=', self.project_id.id))
        if self.warehouse_id:
            domain.append(('warehouse_id', '=', self.warehouse_id.id))
        if self.site_id:
            domain.append(('id', '=', self.site_id.id))
        sites = self.env['gt.smc.site'].search(domain)
        if self.site_id and not sites or self.task_id and self.task_id.project_id not in sites.project_id:
            raise AccessError(_('Choose an assigned site and a task in its project.'))
        if self.product_id and self.category_id and self.product_id.categ_id != self.category_id:
            raise UserError(_('Choose a product in this category.'))
        if self.snapshot_id and (self.snapshot_id.site_id not in sites or self.snapshot_id.state not in ('reconciled', 'exceptions')):
            raise UserError(_('Choose a reviewed snapshot for this site.'))
        return sites

    def _match(self, product, task=None):
        return (not self.product_id or self.product_id == product) and (
            not self.category_id or self.category_id == product.categ_id) and (
            task is None or not self.task_id or task == self.task_id)

    def _includes(self, stamp, observation=None):
        if self.mode == 'current':
            return True
        day = observation if observation and self.observation_dates else fields.Datetime.context_timestamp(self, stamp).date()
        return self.date_from <= day <= self.date_to

    def _row(self, site, product=None, task=None, doc=None):
        row = defaultdict(float, company_id=self.company_id.id, currency_id=self.currency_id.id,
                          site_id=site.id, project_id=site.project_id.id, warehouse_id=site.warehouse_id.id,
                          scope=self.mode)
        if product:
            row.update(product_id=product.id, category_id=product.categ_id.id,
                       uom_id=product.uom_id.id, task_id=task.id if task else False)
        if doc:
            row.update(reference=doc.name, source_model=doc._name, source_id=doc.id, stage=doc.state)
        return row

    def _usage(self, sites, kind):
        current = kind in ('comparison', 'summary', 'finance', 'excess')
        currency = self.currency_id if financial(self.env) else None
        groups, history = {}, {}
        plans = sites._effective_plans() if current else {}

        def bucket(line):
            site, product, task = line.site_id, line.product_id, line.task_id
            key = site, product, task
            if key not in groups:
                groups[key] = self._row(site, product, task)
                groups[key]['plan_id'] = plans[site.id].id
            return groups[key]

        if current:
            for line in self.env['gt.smc.plan.line'].search([('plan_id', 'in', [p.id for p in plans.values() if p])]):
                if self._match(line.product_id, line.task_id):
                    row = bucket(line)
                    row['planned'] = line.normalized_qty
                    if currency:
                        row.update(rate=line.normalized_budget_rate, basis='available')
        domain = [('site_id', 'in', sites.ids), ('consumption_id.state', 'in',
                  ['approved', 'posted', 'submitted', 'pending_manager'] if current else ['posted'])]
        if self.product_id:
            domain.append(('product_id', '=', self.product_id.id))
        if self.task_id:
            domain.append(('task_id', '=', self.task_id.id))
        if self.mode == 'period' and self.observation_dates:
            domain += [('consumption_id.consumption_date', '>=', self.date_from),
                       ('consumption_id.consumption_date', '<=', self.date_to)]
        lines = self.env['gt.smc.consumption.line'].search(domain).filtered(
            lambda line: self._match(line.product_id, line.task_id))
        if current:
            decisions = defaultdict(dict)
            for line in lines:
                doc = line.consumption_id
                state = doc.state
                if state != 'posted':
                    bucket(line)['commitment' if state == 'approved' else 'pending'] += line.normalized_total_qty
                if kind == 'excess' and (line.excess_qty or (state == 'pending_manager' and
                                                            (line.is_unplanned or line.live_excess))):
                    key = line.site_id, line.product_id, line.task_id
                    decisions[key][doc.id] = doc
        # Only inspect completed movement quantities for accessible, posted source lines.
        posted = lines.filtered(lambda line: line.consumption_id.state == 'posted')
        adjustments = self.env['gt.smc.adjustment.line'].search([
            ('original_consumption_line_id', 'in', posted.ids), ('adjustment_id.state', '=', 'posted')])
        filters = [('state', '=', 'done'), ('company_id', '=', self.company_id.id), '|',
                   ('gt_smc_consumption_line_id', 'in', posted.ids),
                   ('gt_smc_adjustment_line_id', 'in', adjustments.ids)]
        if self.mode == 'period' and not self.observation_dates:
            # Prune in SQL, then apply the exact local calendar day including
            # DST transitions with context_timestamp.
            filters += [('date', '>=', self.date_from - timedelta(days=1)),
                        ('date', '<', self.date_to + timedelta(days=2))]
        by_id = {line.id: line for line in posted}
        by_adj = {line.id: line for line in adjustments}
        for move in self.env['stock.move'].sudo().search(filters, order='date,id'):
            adj = by_adj.get(move.gt_smc_adjustment_line_id.id)
            line = by_id[adj.original_consumption_line_id.id if adj else move.gt_smc_consumption_line_id.id]
            doc = line.consumption_id
            if not self._includes(move.date, doc.consumption_date):
                continue
            event = adj.adjustment_id if adj else doc
            waste = (event.adjustment_type if adj else move.gt_smc_consumption_type) == 'wastage'
            if kind == 'waste' and not waste:
                continue
            qty = move.quantity_product_uom
            key = ('waste' if waste else 'installed') + '_reversal' if adj else ('gross_waste' if waste else 'gross_installed')
            if current:
                row = bucket(line)
            else:
                identity = (event._name, event.id, line.id)
                if identity not in history:
                    history[identity] = self._row(line.site_id, line.product_id, line.task_id, event)
                row = history[identity]
            row[key] += qty
            if currency:
                if line.cost_available:
                    row.setdefault('historical_basis', 'available')
                    amount = currency.round(qty * line.budget_rate_snapshot)
                    row['historical_value'] += -amount if adj else amount
                    if waste:
                        row['reversed_waste_value' if adj else 'gross_waste_value'] += amount
                        row['historical_waste'] += -amount if adj else amount
                else:
                    row['historical_basis'] = 'missing'
            if not current:
                net(row)
                row.update(plan_id=doc.plan_id.id, event_at=move.date, observation=doc.consumption_date,
                           posting_at=event.posting_datetime, approved_at=doc.approved_at,
                           responsible_id=doc.requested_by.id, reason=line.reason_snapshot if waste else row.get('reason') or doc.excess_reason,
                           reviewer=doc.excess_approved_by.name, transfer=doc.name)
        for (site, product, task), row in groups.items():
            compare(row, product, site, currency)
            if currency:
                row.setdefault('historical_basis', 'available')
                if row['historical_basis'] == 'missing':
                    for name in ('historical_value', 'gross_waste_value', 'reversed_waste_value', 'historical_waste'):
                        row.pop(name, None)
        if kind == 'excess':
            result = []
            stages = dict(self.env['gt.smc.consumption']._fields['state']._description_selection(self.env))
            for key, row in groups.items():
                docs = decisions.get(key, {}).values()
                if not (docs or row['unplanned'] or row['excess'] or row['projected'] > row['planned']):
                    continue
                # Preserve a single quantitative row even after several approvals.
                row.update(stage=', '.join(f'{d.name} ({stages[d.state]})' for d in docs),
                           reason=', '.join(f'{d.name} · {d.excess_reason}' for d in docs if d.excess_reason),
                           reviewer=', '.join(f'{d.name} · {d.excess_approved_by.name}' for d in docs
                                              if d.excess_approved_by))
                result.append(row)
            return result
        return list(groups.values()) if current else list(history.values())

    def _transfers(self, sites, kind):
        result = []
        for name in ('issue', 'return'):
            if kind not in (name, 'transfers'):
                continue
            if name == 'return' and self.task_id:
                raise UserError(_('Returns belong to shared site stock. Clear the task filter.'))
            lines = self.env['gt.smc.' + name + '.line'].search([('site_id', 'in', sites.ids)])
            for line in lines:
                task = line.task_id if name == 'issue' else None
                if not self._match(line.product_id, task):
                    continue
                doc = line[name + '_id']
                moves = line.sudo().stock_move_ids.filtered(lambda m: m.state == 'done' and self._includes(m.date))
                if self.mode == 'period':
                    # A backorder may close in a different month. Never copy
                    # request quantities across individual completion rows.
                    for move in moves:
                        row = self._row(line.site_id, line.product_id, task, doc)
                        row.update(completed=move.quantity_product_uom, event_at=move.date,
                                   transfer=move.picking_id.name, status=name,
                                   reason=line.return_reason if name == 'return' else False)
                        result.append(row)
                    continue
                row = self._row(line.site_id, line.product_id, task, doc)
                for key in ('requested', 'approved', 'reserved', 'remaining', 'cancelled'):
                    row[key] = line.product_uom_id._compute_quantity(line[key + '_qty'], line.product_id.uom_id, round=False)
                row.update(completed=sum(moves.mapped('quantity_product_uom')),
                           event_at=max(moves.mapped('date'), default=False),
                           transfer=', '.join(moves.picking_id.mapped('name')),
                           reason=line.return_reason if name == 'return' else False,
                           status=name)
                result.append(row)
        return result

    def _stock(self, sites, kind):
        if self.task_id or self.mode != 'current':
            raise UserError(_('Stock is shared across tasks. Use Current Position or select a reviewed snapshot.'))
        result = []
        frozen = kind == 'snapshot'
        recs = self.env['gt.smc.reconciliation']
        reviewed = self.snapshot_id if frozen and self.snapshot_id else recs.search([
            ('site_id', 'in', sites.ids), ('state', 'in', ('reconciled', 'exceptions'))], order='id')
        by_site = {review.site_id.id: review for review in reviewed}
        for site in sites:
            latest = by_site.get(site.id, recs)
            if frozen:
                if not latest or latest.site_id != site:
                    continue
                values = [{k: line[k] for k in (*STOCK_FIELDS.values(), 'unresolved_count', 'discrepancy_status',
                          'count_discrepancy_qty', 'count_recorded')} | {'product_id': line.product_id.id}
                          for line in latest.line_ids]
                opening, missing = latest.opening_id, latest.missing_baseline
            else:
                preview = recs.new({'site_id': site.id, 'company_id': self.company_id.id})
                values, header = preview._calculate(preview=True)
                opening = self.env['gt.smc.opening'].browse(header['opening_id'])
                missing = header['missing_baseline']
            stale = latest and (latest.stale if frozen else latest.fingerprint != header['fingerprint'])
            products = self.env['product.product'].browse([r['product_id'] for r in values])
            for product, data in zip(products, values, strict=True):
                if not self._match(product):
                    continue
                if kind == 'exceptions' and not (missing or data.get('unresolved_count') or data['residual_discrepancy_qty']
                                                or data['coverage_difference']):
                    continue
                row = self._row(site, product, doc=latest)
                row.update({key: data.get(value, 0) for key, value in STOCK_FIELDS.items()})
                row.update(unresolved=data.get('unresolved_count', 0), event_at=latest.reconciliation_datetime,
                           baseline=_('Missing or invalid') if missing else opening.name or _('From inception'),
                           status=data['discrepancy_status'], reviewer=latest.reviewed_by.name,
                           stage=(_('%s · stale') % latest.state if stale else latest.state) or _('No review'))
                if data.get('count_recorded'):
                    row['count_difference'] = data['count_discrepancy_qty']
                if not frozen and financial(self.env):
                    row['basis'] = 'missing' if missing else data['cost_basis']
                    if row['basis'] == 'available':
                        row['rate'] = data['budget_unit_rate']
                        row['unused_value'] = self.currency_id.round(row['expected'] * row['rate'])
                        row['residual_value'] = self.currency_id.round(row['residual'] * row['rate'])
                result.append(row)
        return result

    def _desk(self, sites):
        result = []
        now = fields.Datetime.now()
        for name, states in STAGES.items():
            domain = [('site_id', 'in', sites.ids), ('state', 'in', states)]
            if self.product_id or self.category_id or self.task_id:
                if self.task_id and name not in ('issue', 'plan', 'consumption'):
                    continue
                prefix = '' if name == 'movement.review' else 'line_ids.'
                criteria = []
                if self.product_id:
                    criteria.append(('product_id', '=', self.product_id.id))
                if self.category_id:
                    criteria.append(('product_id.categ_id', '=', self.category_id.id))
                if self.task_id:
                    criteria.append(('task_id', '=', self.task_id.id))
                domain.extend([('line_ids', 'any', criteria)] if prefix else criteria)
            for doc in self.env['gt.smc.' + name].search(domain):
                row = self._row(doc.site_id, doc=doc)
                stamp = doc.prepared_at if name == 'reconciliation' else doc.submitted_at
                activities = doc.activity_ids
                row.update(status=name, event_at=stamp, responsible_id=doc.requested_by.id,
                           reviewer=', '.join(activities.user_id.mapped('name')),
                           activities=', '.join(f'{a.summary or a.activity_type_id.name} · {a.date_deadline}' for a in activities),
                           waiting=_('%s days') % (now - stamp).days if stamp else False,
                           reason=doc.excess_reason if name == 'consumption' else False)
                result.append(row)
        return result

    def _reviews(self, sites):
        result = []
        for site in sites.filtered(lambda s: s.state == 'active'):
            latest = site.last_review_id
            row = self._row(site, doc=site)
            row.update(stage=latest.state or _('Not reviewed'), event_at=latest.reconciliation_datetime,
                       reviewer=latest.reviewed_by.name, status=site.closure_status,
                       responsible_id=site.manager_id.id, reason=latest.name)
            result.append(row)
        return result

    def _rows(self, kind):
        sites = self._sites()
        if kind not in dict(TYPES):
            raise UserError(_('Unknown analysis.'))
        if kind == 'finance' and not financial(self.env):
            raise AccessError(_('Financial access required.'))
        if kind == 'desk':
            return self._desk(sites)
        if kind == 'closure':
            return self._reviews(sites)
        if self.mode == 'period':
            if not self.date_from or not self.date_to or self.date_from > self.date_to:
                raise UserError(_('Set an inclusive start and end date.'))
            if kind not in ('history', 'issue', 'return', 'transfers', 'waste'):
                raise UserError(_('Choose a movement report for period activity. Historical stock and budget comparisons are unavailable.'))
        if kind in ('stock', 'snapshot', 'exceptions'):
            return self._stock(sites, kind)
        if kind in ('issue', 'return', 'transfers'):
            return self._transfers(sites, kind)
        return self._usage(sites, kind)

    @api.depends('company_id', 'project_id', 'site_id', 'warehouse_id', 'category_id', 'product_id',
                 'task_id', 'mode', 'date_from', 'date_to', 'observation_dates', 'snapshot_id')
    def _dashboard(self):
        for w in self:
            sites = w._sites()
            w.active_sites = len(sites.filtered(lambda site: site.state == 'active'))
            desk = w._desk(sites)
            for key, (model, stage) in CARDS.items():
                w[key] = sum(1 for row in desk if row['status'] == model and row['stage'] == stage)
            w.backlog = len(desk)
            w.pending_approvals = sum(r['stage'] in ('submitted', 'pending_manager') for r in desk)
            w.ready_returns = sum(r['status'] == 'return' and r['stage'] in ('approved', 'partial', 'in_progress') for r in desk)
            stock = w._stock(sites, 'stock') if w.mode == 'current' and not w.task_id else []
            w.exceptions = sum(1 for r in stock if r['unresolved'] or r['residual'] or
                               r['status'] in ('missing', 'investigate'))
            valid = w.mode == 'current' or w.date_from and w.date_to and w.date_from <= w.date_to
            rows = w._usage(sites, 'comparison' if w.mode == 'current' else 'history') if valid else []
            w.material_rows = len(rows)
            if financial(w.env):
                w.coverage = w._coverage(rows)
                w.stock_coverage = w._coverage(stock)
                w.ambiguous = sum(r.get('basis') == 'ambiguous' for r in stock)
                w.stock_costed = sum(r.get('basis') == 'available' for r in stock)
                w.history_costed = sum(r.get('historical_basis') == 'available' for r in rows)
                w.uncosted = sum(r.get('basis') == 'missing' for r in rows)
                w.costed = sum(r.get('basis') == 'available' for r in rows)
                w.cost_variance_percent = percent(sum(r.get('variance_value', 0) for r in rows),
                                                  sum(r.get('budget', 0) for r in rows)) if not w.uncosted else 'N/A'
                for key in ('unused_value', 'residual_value'):
                    w[key] = w.currency_id.round(sum(r.get(key, 0) for r in stock))
                for key in TOTALS:
                    w[key] = w.currency_id.round(sum(row.get(key, 0) for row in rows))

    def _coverage(self, rows):
        missing = [r for r in rows if r.get('basis') in ('missing', 'ambiguous') or r.get('historical_basis') == 'missing']
        return _('Partial totals · %(n)s of %(all)s rows lack a complete rate. Unavailable values are excluded.',
                 n=len(missing), all=len(rows)) if missing else False

    active_sites = fields.Integer(compute='_dashboard')
    pending_approvals = fields.Integer(compute='_dashboard')
    ready_returns = fields.Integer(compute='_dashboard')
    cost_variance_percent = fields.Char(compute='_dashboard', groups=FINANCE)
    exceptions = fields.Integer(compute='_dashboard')
    backlog = fields.Integer(compute='_dashboard')
    material_rows = fields.Integer(compute='_dashboard')
    coverage = fields.Char(compute='_dashboard', groups=FINANCE)
    stock_coverage = fields.Char(compute='_dashboard', groups=FINANCE)
    ambiguous = fields.Integer(compute='_dashboard', groups=FINANCE)
    stock_costed = fields.Integer(compute='_dashboard', groups=FINANCE)
    history_costed = fields.Integer(compute='_dashboard', groups=FINANCE)
    uncosted = fields.Integer(compute='_dashboard', groups=FINANCE)
    costed = fields.Integer(compute='_dashboard', groups=FINANCE)
    unused_value = fields.Monetary(compute='_dashboard', groups=FINANCE)
    residual_value = fields.Monetary(compute='_dashboard', groups=FINANCE)
    for key in CARDS:
        locals()[key] = fields.Integer(compute='_dashboard')
    for key in TOTALS:
        locals()[key] = fields.Monetary(compute='_dashboard', groups=FINANCE)
    del key

    def action_view(self):
        self.ensure_one()
        card = self.env.context.get('smc_card')
        if card and not isinstance(card, str):
            raise UserError(_('Invalid dashboard selection.'))
        kind = 'desk' if card in CARDS or card in ('ready_returns', 'pending_approvals') else card or self.report_type
        rows = self._rows(kind)
        if card in CARDS:
            rows = [r for r in rows if (r['status'], r['stage']) == CARDS[card]]
        elif card == 'pending_approvals':
            rows = [r for r in rows if r['stage'] in ('submitted', 'pending_manager')]
        elif card == 'ready_returns':
            rows = [r for r in rows if r['status'] == 'return' and r['stage'] in ('approved', 'partial', 'in_progress')]
        batch = uuid4().hex
        if rows:
            super(Report, clean_defaults(self.env['gt.smc.report'])).create([dict(row, batch=batch) for row in rows])
        layout = ('desk' if kind == 'closure' else 'comparison' if kind in ('summary', 'finance', 'excess') else
                  'stock' if kind == 'exceptions' else 'history' if kind == 'waste' else
                  'transfers' if kind in ('issue', 'return') else kind)
        view = self.env.ref(PREFIX + 'analysis_' + layout)
        title = dict(self._fields['report_type']._description_selection(self.env))[kind]
        if financial(self.env) and layout in ('comparison', 'history', 'stock'):
            title += ' · ' + self.currency_id.name
        if financial(self.env) and self._coverage(rows):
            title += _(' · Partial cost coverage')
        views = [(view.id, 'list'), (False, 'graph'), (False, 'pivot')]
        if self.env.context.get('smc_chart'):
            chart = {'desk': 'stage', 'history': 'period', 'transfers': 'period',
                     'comparison': 'project' if financial(self.env) else 'site'}.get(layout, 'site')
            views = [(self.env.ref(PREFIX + 'chart_' + chart).id, 'graph'), views[0], views[2]]
        return dict(type='ir.actions.act_window', name=title, res_model='gt.smc.report',
                    views=views,
                    domain=[('batch', '=', batch)],
                    context={'create': False, 'edit': False, 'delete': False, 'smc_excess': kind == 'excess'},
                    help=_('No authorized rows match the selected scope.'))

    def action_reset(self):
        self.check_access('read')
        return dashboard(self.env)

    def action_print(self):
        self.ensure_one()
        self._sites()
        if self.report_type not in PDF_COLUMNS:
            raise UserError(_('Choose one of the six printable statements.'))
        if self.report_type == 'finance' and not financial(self.env):
            raise AccessError(_('Financial access required.'))
        return self.env.ref(PREFIX + 'statement').report_action(self, config=False)


class Site(models.Model):
    _inherit = 'gt.smc.site'

    reporting_plan_id = fields.Many2one('gt.smc.plan', compute='_report_status')
    last_review_id = fields.Many2one('gt.smc.reconciliation', compute='_report_status')
    closure_status = fields.Char(compute='_report_status')

    @api.depends_context('uid')
    def _report_status(self):
        for site in self:
            site.reporting_plan_id = site._effective_plan() if site.id else False
            latest = self.env['gt.smc.reconciliation'].search([
                ('site_id', '=', site.id), ('state', 'in', ['reconciled', 'exceptions'])],
                order='id desc', limit=1) if site.id else False
            site.last_review_id = latest
            site.closure_status = _('No review') if not latest else _('Stale review') if latest.stale else latest.state
            if site.state == 'active' and site.manager_id == self.env.user:
                try:
                    site._check_closure()
                    site.closure_status = _('Ready for closure check')
                except UserError as error:
                    site.closure_status = str(error)

    def action_documents(self):
        self.ensure_one()
        self.check_access('read')
        key = self.env.context.get('smc_documents')
        if key not in ('issue', 'consumption', 'return', 'adjustment', 'reconciliation', 'waste', 'exceptions'):
            raise UserError(_('Select a material document type.'))
        if key in ('waste', 'exceptions'):
            return self.env['gt.smc.report.wizard'].create(dict(
                company_id=self.company_id.id, site_id=self.id, report_type=key)).action_view()
        model = self.env['gt.smc.' + key]
        model.check_access('read')
        return dict(type='ir.actions.act_window', name=model._description, res_model=model._name,
                    views=[(False, 'list'), (False, 'form')], domain=[('site_id', '=', self.id)],
                    context={'default_site_id': self.id, 'default_company_id': self.company_id.id})

    def action_analysis(self):
        self.ensure_one()
        self.check_access('read')
        return dashboard(self.env, default_company_id=self.company_id.id, default_site_id=self.id)


PDF_COLUMNS = {
    'summary': 'planned installed waste consumed commitment remaining',
    'comparison': 'planned installed waste consumed variance variance_percent breach',
    'waste': 'reference event_at reason gross_waste waste_reversal waste',
    'transfers': 'reference status transfer event_at completed',
    'snapshot': 'reference opening issued consumed returned expected physical difference explained residual unresolved',
    'finance': 'basis rate budget usage_value variance_value historical_value',
}


class Statement(models.AbstractModel):
    _name = 'report.gt_site_material_consumption.statement_body'
    _description = 'Site material statements'

    @api.model
    def _get_report_values(self, docids, data=None):
        wizard = self.env['gt.smc.report.wizard'].browse(docids).exists()
        if len(wizard) != 1:
            raise AccessError(_('Select one valid report request.'))
        wizard.check_access('read')
        kind = wizard.report_type
        if kind not in PDF_COLUMNS:
            raise UserError(_('This report is available on screen only.'))
        rows = wizard._rows(kind)
        cols = PDF_COLUMNS[kind].split()
        report = self.env['gt.smc.report']
        labels = report.fields_get(cols, ['string'])
        currency = wizard.currency_id
        def display(row, key):
            value = row.get(key)
            if key in MONEY:
                if value is None and (key != 'historical_value' or row.get('historical_basis') == 'missing'):
                    return _('N/A')
                return format_amount(self.env, value or 0, currency) if key != 'rate' else str(value)
            if key == 'event_at' and value:
                return format_datetime(self.env, value)
            if key in QUANTITY or key == 'unresolved':
                return str(value or 0)
            return value or '–'
        sites = {s.id: s for s in self.env['gt.smc.site'].browse({r['site_id'] for r in rows})}
        products = {p.id: p for p in self.env['product.product'].browse({r['product_id'] for r in rows})}
        tasks = {t.id: t for t in self.env['project.task'].browse({r['task_id'] for r in rows if r.get('task_id')})}
        lines, subtotals = [], defaultdict(float)
        measure = {'waste': 'waste', 'transfers': 'completed', 'comparison': 'consumed', 'summary': 'consumed'}.get(kind)
        for row in rows:
            site = sites[row['site_id']]
            product = products[row['product_id']]
            task = tasks.get(row.get('task_id'))
            if measure:
                key = (product.id, row.get('status') or labels[measure]['string'])
                subtotals[key] += row.get(measure, 0)
            detail = task.name if task else ''
            if kind == 'snapshot':
                detail = '%s · %s' % (format_datetime(self.env, row['event_at']), row['stage'])
            lines.append((site.name, site.project_id.name, product.display_name, product.uom_id.name,
                          detail, [display(row, c) for c in cols]))
        quantities = [(products[p].display_name, label, products[p].uom_id.round(value), products[p].uom_id.name)
                      for (p, label), value in subtotals.items()] if len(subtotals) < len(rows) else []
        totals = []
        for key in cols:
            if key in MONEY and key != 'rate':
                basis = 'historical_basis' if key == 'historical_value' else 'basis'
                covered = [r for r in rows if r.get(basis) == 'available']
                amount = format_amount(self.env, sum(r.get(key, 0) for r in covered), currency) if covered else _('N/A')
                totals.append((labels[key]['string'], amount))
        return dict(docs=wizard, doc_ids=wizard.ids, doc_model=wizard._name, company=wizard.company_id,
                    title=dict(wizard._fields['report_type']._description_selection(self.env))[kind],
                    headings=[labels[c]['string'] for c in cols], lines=lines, totals=totals, quantities=quantities,
                    warning=wizard._coverage(rows) if kind == 'finance' else False,
                    generated=format_datetime(self.env, fields.Datetime.now()))
