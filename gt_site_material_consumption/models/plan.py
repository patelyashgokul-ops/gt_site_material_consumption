from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from .common import FINANCE, require_manager, lock_sites


class Plan(models.Model):
    _name = 'gt.smc.plan'
    _description = 'Site Material Plan Revision'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _check_company_auto = True
    _order = 'site_id, revision_number desc, id desc'

    name = fields.Char(required=True, readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company, index=True, ondelete='restrict')
    site_id = fields.Many2one('gt.smc.site', required=True, check_company=True, index=True, ondelete='restrict', domain="[('company_id', '=', company_id), ('state', '=', 'active')]")
    project_id = fields.Many2one(related='site_id.project_id', store=True)
    revision_number = fields.Integer(required=True, default=1, readonly=True, copy=False)
    previous_revision_id = fields.Many2one('gt.smc.plan', readonly=True, copy=False, check_company=True, ondelete='restrict', index=True)
    revision_ids = fields.One2many('gt.smc.plan', 'previous_revision_id', readonly=True)
    effective_date = fields.Date(required=True, default=fields.Date.context_today)
    currency_id = fields.Many2one(related='company_id.currency_id', store=True)
    line_ids = fields.One2many('gt.smc.plan.line', 'plan_id', copy=True)
    total_planned_cost = fields.Monetary(compute='_compute_total', store=True, groups=FINANCE)
    requested_by = fields.Many2one('res.users', required=True, readonly=True, default=lambda s: s.env.user, ondelete='restrict')
    submitted_by = fields.Many2one('res.users', readonly=True, copy=False, ondelete='restrict')
    submitted_at = fields.Datetime(readonly=True, copy=False)
    approved_by = fields.Many2one('res.users', readonly=True, copy=False, ondelete='restrict')
    approved_at = fields.Datetime(readonly=True, copy=False)
    rejection_reason = fields.Text(readonly=True, copy=False, groups=FINANCE)
    revision_reason = fields.Text(readonly=True, copy=False, groups=FINANCE)
    state = fields.Selection([(s, s.title()) for s in ('draft', 'submitted', 'approved', 'rejected', 'superseded', 'cancelled')], required=True, default='draft', readonly=True, copy=False, tracking=True, index=True)
    notes = fields.Text()

    _revision_unique = models.Constraint('UNIQUE(site_id, revision_number)', 'Revision numbers must be unique per site.')
    _current_unique = models.UniqueIndex("(site_id) WHERE state = 'approved'", 'Only one current approved plan is allowed per site.')
    _open_unique = models.UniqueIndex("(site_id) WHERE state IN ('draft', 'submitted', 'rejected')", 'Only one open material plan revision is allowed per site.')

    @api.depends('line_ids.planned_subtotal')
    def _compute_total(self):
        for plan in self:
            plan.total_planned_cost = plan.currency_id.round(sum(plan.line_ids.mapped('planned_subtotal')))

    @api.model
    def _reference(self, company):
        # Serialize sequence provisioning across all sites of the company.
        self.env.cr.execute('SELECT pg_advisory_xact_lock(98098, %s)', [company.id])
        clean_context = {key: value for key, value in self.env.context.items() if not key.startswith('default_')}
        sequences = self.env['ir.sequence'].sudo().with_context(clean_context)
        sequence = sequences.search([('code', '=', 'gt.smc.plan'), ('company_id', '=', company.id)], limit=1)
        if not sequence:
            sequence = sequences.create({'name': 'Site Material Plan', 'code': 'gt.smc.plan', 'company_id': company.id, 'prefix': 'SMC/%(year)s/', 'padding': 6})
        return sequence.next_by_id()

    @api.model_create_multi
    def create(self, vals_list):
        require_manager(self.env)
        protected = {'name', 'revision_number', 'previous_revision_id', 'requested_by', 'submitted_by', 'submitted_at', 'approved_by', 'approved_at', 'rejection_reason', 'revision_reason', 'project_id', 'currency_id', 'total_planned_cost'}
        if any('default_' + key in self.env.context for key in protected | {'state'}):
            raise UserError(_('Workflow metadata cannot be supplied through context.'))
        vals_list = [dict(v, site_id=v.get('site_id') or self.env.context.get('default_site_id')) for v in vals_list]
        with self.env.cr.savepoint():
            sites = self.env['gt.smc.site'].browse([v.get('site_id') for v in vals_list if v.get('site_id')])
            sites.check_access('write')
            lock_sites(sites)
            sites._ensure_operational()
            prepared = []
            for vals in vals_list:
                if protected & vals.keys() or vals.get('state', 'draft') != 'draft':
                    raise UserError(_('Plan identity and workflow metadata are managed by business actions.'))
                site = self.env['gt.smc.site'].browse(vals.get('site_id'))
                site.check_access('read')
                existing = self.search([('site_id', '=', site.id)], order='revision_number desc')
                if existing.filtered(lambda p: p.state != 'cancelled' or p.previous_revision_id):
                    raise UserError(_('Use Create Revision on the approved plan to create subsequent baselines.'))
                data = dict(vals, name=self._reference(site.company_id), requested_by=self.env.uid, revision_number=(existing[:1].revision_number + 1) if existing else 1)
                prepared.append(data)
            plans = super().create(prepared)
            plans._validate_plan()
        return plans

    def _lock(self):
        self.check_access('write')
        lock_sites(self.site_id)
        self.invalidate_recordset()
        self.line_ids.invalidate_recordset()

    def _editable(self):
        require_manager(self.env)
        self._lock()
        if any(p.state != 'draft' for p in self):
            raise UserError(_('Only draft plans and their lines can be edited.'))
        self.site_id._ensure_operational()

    def write(self, vals):
        protected = {'state', 'name', 'company_id', 'site_id', 'project_id', 'currency_id', 'revision_number', 'previous_revision_id', 'requested_by', 'submitted_by', 'submitted_at', 'approved_by', 'approved_at', 'rejection_reason', 'revision_reason', 'total_planned_cost', 'revision_ids'}
        if protected & vals.keys():
            raise UserError(_('Plan identity and workflow metadata cannot be changed directly.'))
        with self.env.cr.savepoint():
            self._editable()
            result = super().write(vals)
            self._validate_plan()
        return result

    @api.constrains('company_id', 'site_id', 'effective_date', 'previous_revision_id', 'revision_number')
    def _validate_plan(self):
        for plan in self:
            if plan.company_id != plan.site_id.company_id:
                raise ValidationError(_('Plan and site must belong to the same company.'))
            if plan.previous_revision_id and (plan.previous_revision_id.site_id != plan.site_id or not plan.revision_reason or plan.revision_number <= plan.previous_revision_id.revision_number):
                raise ValidationError(_('A revision must preserve site identity and include a reason and a later revision number.'))
            plan.line_ids._validate_lines()

    def _transition(self, expected, state, event, extra=None, reason=None):
        # Called only by private, explicitly authorized business workflows.
        if any(p.state not in expected for p in self):
            raise UserError(_('This workflow action is not valid in the current state.'))
        for plan in self:
            old = plan.state
            super(Plan, plan).write(dict(extra or {}, state=state))
            self.env['gt.smc.audit']._log(plan.site_id, event, old, state, plan, reason)

    def action_submit(self):
        require_manager(self.env)
        with self.env.cr.savepoint():
            self._lock()
            self.site_id._ensure_operational()
            self._validate_plan()
            self.site_id._validate_configuration()
            if any(not p.line_ids for p in self):
                raise UserError(_('A material plan must contain at least one valid line.'))
            self._transition({'draft'}, 'submitted', 'plan_submitted', {'submitted_by': self.env.uid, 'submitted_at': fields.Datetime.now()})
        return True

    def action_approve(self):
        require_manager(self.env)
        with self.env.cr.savepoint():
            self._lock()
            self.site_id._ensure_operational()
            self._validate_plan()
            self.site_id._validate_configuration()
            for plan in self:
                if plan.state != 'submitted' or not plan.line_ids:
                    raise UserError(_('Only submitted nonempty plans can be approved.'))
                if plan.submitted_by == self.env.user:
                    raise UserError(_('The submitting user cannot approve their own plan.'))
                if plan.effective_date < fields.Date.context_today(plan):
                    raise UserError(_('Approval cannot create a retroactive baseline. Set a current or future effective date.'))
                current = self.search([('site_id', '=', plan.site_id.id), ('state', '=', 'approved')])
                if plan.previous_revision_id:
                    if current != plan.previous_revision_id:
                        raise UserError(_('This revision is stale; its predecessor is no longer the current approved plan.'))
                    if plan.effective_date < current.effective_date:
                        raise UserError(_('A revision cannot become effective before its predecessor.'))
                    current._transition({'approved'}, 'superseded', 'plan_superseded')
                elif current:
                    raise UserError(_('A current approved plan already exists.'))
                plan._transition({'submitted'}, 'approved', 'plan_approved', {'approved_by': self.env.uid, 'approved_at': fields.Datetime.now()})
        return True

    def _reason_action(self, mode):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Material Plan Decision'), 'res_model': 'gt.smc.decision', 'view_mode': 'form', 'target': 'new', 'context': {'default_plan_id': self.id, 'default_mode': mode}}

    def action_reject(self, reason=None):
        require_manager(self.env)
        self.check_access('write')
        if reason is None:
            return self._reason_action('reject')
        if not isinstance(reason, str) or not reason.strip():
            raise UserError(_('A rejection reason is required.'))
        with self.env.cr.savepoint():
            self._lock()
            self.site_id._ensure_operational()
            self._transition({'submitted'}, 'rejected', 'plan_rejected', {'rejection_reason': reason.strip()}, reason.strip())
        return True

    def action_reset_draft(self):
        require_manager(self.env)
        with self.env.cr.savepoint():
            self._lock()
            self.site_id._ensure_operational()
            if any(p.state != 'rejected' for p in self):
                raise UserError(_('Only rejected plans can return to draft.'))
            super().write({'state': 'draft', 'submitted_by': False, 'submitted_at': False, 'rejection_reason': False})
        return True

    def action_cancel(self):
        require_manager(self.env)
        with self.env.cr.savepoint():
            self._lock()
            self.site_id._ensure_operational()
            self._transition({'draft', 'rejected'}, 'cancelled', 'plan_cancelled')
        return True

    def action_create_revision(self, reason=None):
        require_manager(self.env)
        self.ensure_one()
        self.check_access('write')
        if reason is None:
            return self._reason_action('revise')
        if not isinstance(reason, str) or not reason.strip():
            raise UserError(_('A revision reason is required.'))
        with self.env.cr.savepoint():
            self._lock()
            self.site_id._ensure_operational()
            if self.state != 'approved':
                raise UserError(_('Create revisions only from the current approved plan.'))
            if self.search_count([('site_id', '=', self.site_id.id), ('state', 'in', ['draft', 'submitted', 'rejected'])]):
                raise UserError(_('Resolve the existing open revision first.'))
            latest = self.search([('site_id', '=', self.site_id.id)], order='revision_number desc', limit=1)
            # Controlled creation bypasses the public create override; discard
            # client defaults before ORM default_get can populate approval fields.
            clean_context = {key: value for key, value in self.env.context.items() if not key.startswith('default_')}
            revision_model = self.with_context(clean_context)
            revision = super(Plan, revision_model).create({
                'state': 'draft', 'submitted_by': False, 'submitted_at': False,
                'approved_by': False, 'approved_at': False, 'rejection_reason': False,
                'name': self._reference(self.company_id), 'site_id': self.site_id.id, 'company_id': self.company_id.id,
                'previous_revision_id': self.id, 'revision_number': latest.revision_number + 1,
                'requested_by': self.env.uid, 'revision_reason': reason.strip(),
                'effective_date': max(fields.Date.context_today(self), self.effective_date),
                'line_ids': [fields.Command.create(line._revision_values()) for line in self.line_ids],
            })
            self.env['gt.smc.audit']._log(self.site_id, 'revision_created', self.state, revision.state, revision, reason.strip())
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'view_mode': 'form', 'res_id': revision.id}

    def unlink(self):
        require_manager(self.env)
        self._lock()
        if any(p.state != 'draft' or p.previous_revision_id for p in self) or self.env['gt.smc.audit'].search_count([('plan_id', 'in', self.ids)]):
            raise UserError(_('Plans with workflow or revision history cannot be deleted.'))
        return super().unlink()


class Decision(models.TransientModel):
    _name = 'gt.smc.decision'
    _description = 'Material Plan Decision'

    plan_id = fields.Many2one('gt.smc.plan', required=True, ondelete='cascade')
    mode = fields.Selection([('reject', 'Reject'), ('revise', 'Create Revision')], required=True)
    reason = fields.Text(required=True)

    def action_confirm(self):
        self.ensure_one()
        require_manager(self.env)
        if self.mode == 'reject':
            self.plan_id.action_reject(self.reason)
            return {'type': 'ir.actions.act_window_close'}
        return self.plan_id.action_create_revision(self.reason)
