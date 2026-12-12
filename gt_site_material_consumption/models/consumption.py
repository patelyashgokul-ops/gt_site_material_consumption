from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from .common import PREFIX, lock_sites
from .consumption_line import clean_defaults

STATES = [('draft', 'Draft'), ('submitted', 'Submitted'), ('pending_manager', 'Pending Manager Approval'),
          ('approved', 'Approved'), ('posted', 'Posted'), ('rejected', 'Rejected'), ('cancelled', 'Cancelled')]
EDITORS = ('engineer', 'supervisor', 'manager')
PURPOSES = {'submitted': 'Review daily consumption', 'pending_manager': 'Approve exceptional consumption',
            'approved': 'Post approved consumption', 'draft': 'Reauthorize daily consumption'}
INPUTS = {'site_id', 'company_id', 'plan_id', 'consumption_date', 'line_ids', 'notes', 'excess_reason', 'evidence_ids'}


def identity():
    return fields.Many2one('res.users', readonly=True, copy=False, ondelete='restrict')


def timestamp():
    return fields.Datetime(readonly=True, copy=False)


class Consumption(models.Model):
    _name = 'gt.smc.consumption'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Daily Site Consumption'
    _check_company_auto = True
    _order = 'consumption_date desc, id desc'

    name = fields.Char(readonly=True, copy=False, required=True, index=True, default='/')
    site_id = fields.Many2one('gt.smc.site', required=True, check_company=True, index=True, ondelete='restrict',
        domain="[('company_id', '=', company_id), ('state', '=', 'active')]")
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    project_id = fields.Many2one(related='site_id.project_id', store=True)
    plan_id = fields.Many2one('gt.smc.plan', required=True, check_company=True, ondelete='restrict',
        domain="[('site_id', '=', site_id), ('state', 'in', ['approved','superseded'])]")
    warehouse_id = fields.Many2one(related='site_id.warehouse_id', store=True)
    picking_type_id = fields.Many2one('stock.picking.type', readonly=True, copy=False, check_company=True, ondelete='restrict')
    source_location_id = fields.Many2one('stock.location', readonly=True, copy=False, check_company=True, ondelete='restrict')
    consumption_location_id = fields.Many2one('stock.location', readonly=True, copy=False, check_company=True, ondelete='restrict')
    wastage_location_id = fields.Many2one('stock.location', readonly=True, copy=False, check_company=True, ondelete='restrict')
    consumption_date = fields.Date(required=True, default=fields.Date.context_today, index=True)
    posting_datetime = timestamp()
    requested_by = identity()
    submitted_by = identity()
    submitted_at = timestamp()
    reviewed_by = identity()
    reviewed_at = timestamp()
    approved_by = identity()
    approved_at = timestamp()
    excess_approved_by = identity()
    excess_approved_at = timestamp()
    posted_by = identity()
    rejected_by = identity()
    rejected_at = timestamp()
    rejection_reason = fields.Text(readonly=True, copy=False)
    cancellation_reason = fields.Text(readonly=True, copy=False)
    excess_reason = fields.Text()
    notes = fields.Text()
    has_excess_consumption = fields.Boolean(readonly=True, copy=False)
    has_unplanned_consumption = fields.Boolean(readonly=True, copy=False)
    requires_manager_approval = fields.Boolean(readonly=True, copy=False)
    line_ids = fields.One2many('gt.smc.consumption.line', 'consumption_id', copy=True)
    evidence_ids = fields.One2many('gt.smc.consumption.evidence', 'consumption_id', copy=False)
    picking_ids = fields.One2many('stock.picking', 'gt_smc_consumption_id', readonly=True)
    scrap_ids = fields.One2many('stock.move', 'gt_smc_consumption_id', domain=[('is_scrap', '=', True)], readonly=True)
    picking_count = fields.Integer(compute='_counts')
    scrap_count = fields.Integer(compute='_counts')
    state = fields.Selection(STATES, default='draft', readonly=True, copy=False, required=True, index=True, tracking=True)
    _unique_reference = models.Constraint('UNIQUE(company_id, name)', 'Consumption references must be unique per company.')

    @api.depends('picking_ids', 'scrap_ids')
    def _counts(self):
        for doc in self:
            doc.picking_count = len(doc.sudo().picking_ids)
            doc.scrap_count = len(doc.sudo().scrap_ids)

    @api.onchange('site_id')
    def _onchange_site(self):
        self.plan_id = self.site_id._effective_plan() if self.site_id else False

    @api.model
    def _reference(self, company):
        seqs = clean_defaults(self.env['ir.sequence'].sudo())
        domain = [('company_id', '=', company.id), ('code', '=', self._name)]
        seq = seqs.search(domain, limit=1)
        if not seq:
            self.env.cr.execute('SELECT pg_advisory_xact_lock(98100, %s)', [company.id])
            seq = seqs.search(domain, limit=1) or seqs.create(dict(name='Site consumption', company_id=company.id,
                code=self._name, prefix='USE/%(year)s/', padding=6))
        return seq.next_by_id()

    def _assigned(self, user, roles):
        site = self.site_id
        return user.active and self.company_id in user.company_ids and any(
            user in (site.manager_id if role == 'manager' else site[role + '_ids'])
            and user.has_group(PREFIX + 'group_' + role) for role in roles)

    def _authorize(self, roles, independent=False, own=False):
        self.check_access('read')
        user = self.env.user
        for doc in self:
            if doc.company_id not in self.env.companies or not doc._assigned(user, roles):
                raise AccessError(_('This operation requires the corresponding site assignment and role.'))
            if own and user != doc.requested_by and not doc._assigned(user, ('supervisor', 'manager')):
                raise AccessError(_('Engineers can edit only their own requests.'))
            if independent and user in (doc.requested_by | doc.submitted_by | doc.reviewed_by):
                raise UserError(_('An independent reviewer is required at each approval stage.'))

    def _lock(self):
        self.check_access('read')
        lock_sites(self.site_id)
        if self:
            self.flush_recordset()
            self.env.cr.execute('SELECT id FROM gt_smc_consumption WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
            self.invalidate_recordset()
            self.line_ids.invalidate_recordset()
            self.line_ids.allocation_ids.invalidate_recordset()

    def _expect(self, *states):
        if any(d.state not in states for d in self):
            raise UserError(_('This operation is unavailable in the current consumption state.'))

    def _editable(self):
        self._lock()
        self._authorize(EDITORS, own=True)
        self._expect('draft')
        self.site_id._ensure_operational()

    def _baseline(self):
        for doc in self:
            doc.site_id._ensure_operational()
            if doc.site_id.company_id != doc.company_id or not doc.plan_id or doc.plan_id != doc.site_id._effective_plan():
                raise ValidationError(_('Select the currently effective site plan. Return stale approvals for reauthorization.'))

    @api.model_create_multi
    def create(self, vals_list):
        with self.env.cr.savepoint():
            values = []
            sites = self.env['gt.smc.site']
            for v in vals_list:
                if set(v) - INPUTS or any(k.startswith('default_') and k[8:] in self._fields and k[8:] not in INPUTS for k in self.env.context):
                    raise UserError(_('Consumption metadata is controlled by workflow actions.'))
                if not v.get('site_id') or not v.get('plan_id'):
                    raise ValidationError(_('Select a site and an effective plan.'))
                sites |= sites.browse(v['site_id'])
            lock_sites(sites)
            for v in vals_list:
                site = sites.browse(v['site_id'])
                site._ensure_operational()
                values.append(dict(v, name=self._reference(site.company_id), requested_by=self.env.uid))
            docs = super(Consumption, clean_defaults(self)).create(values)
            docs._authorize(EDITORS)
            docs._baseline()
            docs.line_ids._validate_detail()
            return docs

    def write(self, vals):
        if set(vals) - (INPUTS - {'site_id', 'company_id'}):
            raise UserError(_('Document identity, stock links and workflow metadata cannot be edited directly.'))
        with self.env.cr.savepoint():
            if set(vals) == {'evidence_ids'} and self and all(d.state in ('submitted', 'pending_manager') for d in self):
                self._lock()
                self._authorize(EDITORS, own=True)
                if any(cmd[0] != fields.Command.CREATE for cmd in vals['evidence_ids']):
                    raise UserError(_('Only new evidence may be appended during review.'))
                return super().write(vals)
            self._editable()
            result = super().write(vals)
            self._baseline()
            self.line_ids._validate_detail()
            return result

    def unlink(self):
        self._editable()
        if self.env['gt.smc.audit'].sudo().search_count([('consumption_id', 'in', self.ids)], limit=1):
            raise UserError(_('Cancel documents with audit history instead of deleting them.'))
        return super().unlink()

    def _event(self, event, old=None, reason=None, line=None, move=None, data=None):
        self.env['gt.smc.audit']._log_consumption(self, event, old or self.state, reason, line, move, data)

    def _change(self, state, event, reason=None, **values):
        old = self.state
        super().write(dict(values, state=state))
        self._event(event, old, reason)

    def _notify_get_recipients(self, message, **kwargs):
        recipients = super()._notify_get_recipients(message, **kwargs)
        if not self or not recipients:
            return recipients
        # Recheck current site access even for mentions and former followers.
        recipients_by_id = {r['uid'] for r in recipients if r.get('uid')}
        allowed = {u.id for u in self.env['res.users'].sudo().browse(recipients_by_id)
                   if u.active and self.company_id in u.company_ids and not u.share
                   and self.with_user(u).with_context(allowed_company_ids=[self.company_id.id]).has_access('read')}
        return [r for r in recipients if r.get('uid') in allowed]

    def _activities(self):
        self.activity_ids.filtered(lambda a: a.automated and a.summary in PURPOSES.values()).action_feedback()
        if self.state not in PURPOSES:
            return
        site = self.site_id
        users = site.manager_id
        roles = ('manager',)
        if self.state == 'submitted':
            users |= site.supervisor_ids
            roles += ('supervisor',)
        if self.state in ('submitted', 'pending_manager'):
            users -= self.requested_by | self.submitted_by | self.reviewed_by
        elif self.state == 'approved':
            users |= site.storekeeper_ids
            roles += ('storekeeper',)
            users = users.filtered(lambda u: u.has_group('stock.group_stock_user'))
        elif self.state == 'draft':
            users |= self.requested_by
            roles = EDITORS
        users = users.filtered(lambda u: self._assigned(u, roles))
        if not users:
            raise UserError(_('Assign an eligible independent reviewer or inventory operator before continuing.'))
        for user in users:
            self.activity_schedule('mail.mail_activity_data_todo', user_id=user.id, summary=PURPOSES[self.state])

    def _configuration(self):
        site = self.site_id
        return dict(source_location_id=site.location_id.id, picking_type_id=site.consumption_picking_type_id.id,
                    consumption_location_id=site.consumption_location_id.id, wastage_location_id=site.wastage_location_id.id)

    def _evaluate(self, posting=False):
        self._baseline()
        self.site_id._validate_consumption()
        if not self.line_ids:
            raise UserError(_('Enter at least one material.'))
        self.line_ids._validate_detail(posting)
        self.line_ids.allocation_ids._validate_detail()
        comparisons = self.line_ids._comparisons()
        extra = any(v['excess_qty'] > 0 for v in comparisons.values())
        unplanned = any(self.line_ids.mapped('is_unplanned'))
        manager = unplanned or any(v['tolerance_breach_qty'] > 0 for v in comparisons.values())
        if posting:
            # Later, independently approved exceptions cannot invalidate a prior normal commitment.
            extra = self.has_excess_consumption
            # A released peer commitment may have removed the breach between
            # supervisor review and manager sign-off. Validate the actual route.
            manager = bool(self.excess_approved_by)
            if (self.has_unplanned_consumption != unplanned or not self.approved_by or not self.reviewed_by
                    or (self.requires_manager_approval and not manager)
                    or self.reviewed_by in (self.submitted_by | self.requested_by)
                    or (manager and (self.excess_approved_by != self.approved_by or
                         self.approved_by in (self.reviewed_by | self.requested_by | self.submitted_by)))
                    or (not manager and self.reviewed_by != self.approved_by)
                    or any(self[k].id != value for k, value in self._configuration().items())):
                raise UserError(_('The inventory authorization is no longer valid.'))
            for line, values in comparisons.items():
                if (any(line[key] != values[key] for key in ('planned_qty_snapshot', 'tolerance_snapshot', 'allowed_qty'))
                    or line.normalized_uom_id.compare(line.projected_cumulative_qty,
                        line.previous_posted_qty + line.other_approved_unposted_qty + line.normalized_total_qty)
                    or not manager and (line.is_unplanned or line.projected_cumulative_qty > line.allowed_qty)):
                    raise UserError(_('The approved allowance changed. Return for reauthorization.'))
        types = set(self.evidence_ids.mapped('evidence_type'))
        for line in self.line_ids:
            if line.wastage_qty and (self.site_id.require_wastage_evidence or line.wastage_reason_id.require_evidence) and 'wastage' not in types:
                raise UserError(_('Attach wastage evidence to this document.'))
        if (extra or unplanned) and self.site_id.require_excess_evidence and 'excess' not in types:
            raise UserError(_('Attach justification evidence for excess or unplanned use.'))
        if manager and not (self.excess_reason or '').strip():
            raise UserError(_('Explain why exceptional consumption is necessary.'))
        self.evidence_ids._verify_files()
        self._check_stock(include_commitments=not posting)
        return comparisons, dict(has_excess_consumption=extra, has_unplanned_consumption=unplanned,
                                 requires_manager_approval=manager)

    def action_submit(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._editable()
            _, flags = self._evaluate()
            self._change('submitted', 'consumption_submitted', submitted_by=self.env.uid,
                         submitted_at=fields.Datetime.now(), **flags)
            if self.has_excess_consumption:
                self._event('excess_detected')
            self._activities()
        return True

    def _approve(self, comparisons, flags, manager):
        now = fields.Datetime.now()
        meta = dict(approved_by=self.env.uid, approved_at=now, **self._configuration(), **flags)
        if manager:
            meta.update(excess_approved_by=self.env.uid, excess_approved_at=now)
        old = self.state
        self._change('approved', 'excess_approved' if manager else 'consumption_approved', self.excess_reason, **meta)
        if self.has_unplanned_consumption:
            self._event('unplanned_consumption_approved', old, self.excess_reason)
        for line, data in comparisons.items():
            line._snapshot(data)
            self._event('quantity_approved', old, self.excess_reason, line=line, data=dict(data,
                installed=line.normalized_installed_qty, wastage=line.normalized_wastage_qty,
                product=line.product_id.id, task=line.task_id.id, unit=line.normalized_uom_id.id,
                plan_line=line.plan_line_id.id, reason=line.reason_snapshot, justification=line.unplanned_reason))

    def action_review(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._lock()
            self._authorize(('supervisor', 'manager'), independent=True)
            self._expect('submitted')
            comparisons, flags = self._evaluate()
            super().write(dict(flags, reviewed_by=self.env.uid, reviewed_at=fields.Datetime.now()))
            self._event('consumption_reviewed')
            if flags['requires_manager_approval']:
                self._change('pending_manager', 'manager_requested', self.excess_reason)
            else:
                self._approve(comparisons, flags, False)
            self._activities()
        return True

    def action_approve_excess(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._lock()
            self._authorize(('manager',), independent=True)
            self._expect('pending_manager')
            comparisons, flags = self._evaluate()
            self._approve(comparisons, flags, True)
            self._activities()
        return True

    def _decision(self, mode, reason):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._lock()
            if mode == 'reject':
                self._expect('submitted', 'pending_manager')
                self._authorize(('manager',) if self.state == 'pending_manager' else ('manager', 'supervisor'), independent=True)
            else:
                self._authorize(('manager',))
                self._expect(*(['approved'] if mode == 'reauthorize' else ['draft', 'submitted', 'pending_manager', 'approved', 'rejected']))
            if reason is None:
                return dict(type='ir.actions.act_window', name=_('Consumption Decision'), target='new', view_mode='form',
                    res_model='gt.smc.consumption.decision', context={'default_consumption_id': self.id, 'default_mode': mode})
            if not isinstance(reason, str) or not reason.strip():
                raise UserError(_('A reason is required.'))
            if self.state == 'approved':
                self._event('commitment_released', reason=reason)
            if mode == 'reject':
                self._change('rejected', 'consumption_rejected', reason, rejected_by=self.env.uid,
                             rejected_at=fields.Datetime.now(), rejection_reason=reason)
            elif mode == 'cancel':
                self._change('cancelled', 'consumption_cancelled', reason, cancellation_reason=reason)
            else:
                self._draft(reason)
            self._activities()
        return True

    def _draft(self, reason):
        self.site_id._ensure_operational()
        reset = dict.fromkeys(['submitted_by', 'submitted_at', 'reviewed_by', 'reviewed_at', 'approved_by',
            'approved_at', 'excess_approved_by', 'excess_approved_at', 'rejected_by', 'rejected_at', 'rejection_reason',
            'requires_manager_approval', 'has_excess_consumption', 'has_unplanned_consumption', *self._configuration()], False)
        for line in self.line_ids:
            line._snapshot()
        self._change('draft', 'consumption_draft', reason, **reset)

    def action_reject(self, reason=None):
        return self._decision('reject', reason)

    def action_cancel(self, reason=None):
        return self._decision('cancel', reason)

    def action_reauthorize(self, reason=None):
        return self._decision('reauthorize', reason)

    def action_reset_draft(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._lock()
            self._authorize(EDITORS, own=True)
            self._expect('rejected')
            self._draft(self.rejection_reason)
        return True

    def _open(self, model, field):
        self.ensure_one()
        self.check_access('read')
        self.env[model].check_access('read')
        return dict(type='ir.actions.act_window', res_model=model, view_mode='list,form', domain=[(field, '=', self.id)])

    def action_transfers(self):
        return self._open('stock.picking', 'gt_smc_consumption_id')

    def action_scraps(self):
        action = self._open('stock.move', 'gt_smc_consumption_id')
        action['domain'].append(('is_scrap', '=', True))
        return action

    def action_history(self):
        return self._open('gt.smc.audit', 'consumption_id')

    def action_site_stock(self):
        self.check_access('read')
        return self.site_id.action_site_stock()

    def action_plan(self):
        self.check_access('read')
        return dict(type='ir.actions.act_window', res_model='gt.smc.plan', view_mode='form', res_id=self.plan_id.id)


class Decision(models.TransientModel):
    _name = 'gt.smc.consumption.decision'
    _description = 'Daily Consumption Decision'

    consumption_id = fields.Many2one('gt.smc.consumption', required=True, ondelete='cascade')
    mode = fields.Selection([('cancel', 'Cancel'), ('reject', 'Reject'), ('reauthorize', 'Return for Reauthorization')], required=True)
    reason = fields.Text(required=True)

    def action_confirm(self):
        self.ensure_one()
        self.check_access('read')
        self.consumption_id._decision(self.mode, self.reason)
        return {'type': 'ir.actions.act_window_close'}
