from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from .common import PREFIX, lock_sites
from .issue_common import native_scope

STATES = ('draft', 'submitted', 'approved', 'in_progress', 'partially_issued', 'issued', 'closed_partial', 'rejected', 'cancelled')


class Issue(models.Model):
    _name = 'gt.smc.issue'
    _description = 'Site Material Issue Authorization'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(default='/', required=True, readonly=True, copy=False)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company, index=True, ondelete='restrict')
    site_id = fields.Many2one('gt.smc.site', required=True, check_company=True, ondelete='restrict', index=True, domain="[('company_id', '=', company_id), ('state', '=', 'active')]")
    project_id = fields.Many2one(related='site_id.project_id', store=True)
    plan_id = fields.Many2one('gt.smc.plan', required=True, check_company=True, ondelete='restrict', domain="[('site_id', '=', site_id), ('state', 'in', ['approved', 'superseded'])]")
    warehouse_id = fields.Many2one('stock.warehouse', readonly=True, check_company=True, ondelete='restrict')
    picking_type_id = fields.Many2one('stock.picking.type', readonly=True, check_company=True, ondelete='restrict')
    source_location_id = fields.Many2one('stock.location', readonly=True, check_company=True, ondelete='restrict')
    destination_location_id = fields.Many2one('stock.location', readonly=True, check_company=True, ondelete='restrict')
    requested_by = fields.Many2one('res.users', readonly=True, required=True, default=lambda s: s.env.user, ondelete='restrict')
    requested_date = fields.Datetime(default=fields.Datetime.now, required=True)
    required_date = fields.Datetime(required=True, default=fields.Datetime.now)
    submitted_by = fields.Many2one('res.users', readonly=True, ondelete='restrict', copy=False)
    submitted_at = fields.Datetime(readonly=True, copy=False)
    approved_by = fields.Many2one('res.users', readonly=True, ondelete='restrict', copy=False)
    approved_at = fields.Datetime(readonly=True, copy=False)
    rejected_by = fields.Many2one('res.users', readonly=True, ondelete='restrict', copy=False)
    rejected_at = fields.Datetime(readonly=True, copy=False)
    rejection_reason = fields.Text(readonly=True, copy=False)
    cancellation_reason = fields.Text(readonly=True, copy=False)
    partial_closure_reason = fields.Text(readonly=True, copy=False)
    unplanned_issue_reason = fields.Text()
    line_ids = fields.One2many('gt.smc.issue.line', 'issue_id', copy=True)
    picking_ids = fields.One2many('stock.picking', 'gt_smc_issue_id', readonly=True)
    picking_count = fields.Integer(compute='_compute_fulfillment')
    first_issue_date = fields.Datetime(compute='_compute_fulfillment')
    last_issue_date = fields.Datetime(compute='_compute_fulfillment')
    state = fields.Selection([(s, s.replace('_', ' ').title()) for s in STATES], default='draft', required=True, readonly=True, tracking=True, copy=False, index=True)
    has_unplanned = fields.Boolean(compute='_compute_unplanned', store=True)
    over_plan_warning = fields.Boolean(compute='_compute_over_plan_warning')
    notes = fields.Text()

    @api.depends('line_ids.is_unplanned')
    def _compute_unplanned(self):
        for issue in self:
            issue.has_unplanned = any(issue.line_ids.mapped('is_unplanned'))

    @api.depends('line_ids.requested_qty', 'line_ids.approved_qty', 'line_ids.planned_qty_snapshot', 'line_ids.stock_move_ids.state')
    def _compute_over_plan_warning(self):
        for issue in self:
            issue.over_plan_warning = any(qty > 0 for qty in issue.line_ids.mapped('over_plan_qty'))

    @api.depends('picking_ids', 'picking_ids.move_ids.state', 'picking_ids.move_ids.date')
    def _compute_fulfillment(self):
        for issue in self:
            picks = issue.sudo().picking_ids
            dates = picks.move_ids.filtered(lambda m: m.state == 'done').mapped('date')
            issue.picking_count = len(picks)
            issue.first_issue_date = min(dates) if dates else False
            issue.last_issue_date = max(dates) if dates else False

    def _authorize(self, roles, own=False):
        self.check_access('read')
        user = self.env.user
        if not any(user.has_group(PREFIX + 'group_' + r) for r in roles):
            raise AccessError(_('Your site material role does not authorize this action.'))
        for issue in self:
            site = issue.site_id
            if issue.company_id not in self.env.companies:
                raise AccessError(_('Enable the issue company.'))
            admin = user.has_group(PREFIX + 'group_admin')
            assigned = user == site.manager_id or user in (site.engineer_ids | site.supervisor_ids | site.storekeeper_ids)
            if not admin and not assigned:
                raise AccessError(_('This action requires assignment to the site.'))
            if own and user.has_group(PREFIX + 'group_engineer') and not any(user.has_group(PREFIX + 'group_' + r) for r in ('manager', 'admin', 'supervisor')) and issue.requested_by != user:
                raise AccessError(_('Engineers may edit and submit only their own requests.'))

    def _lock(self):
        self.check_access('read')
        lock_sites(self.site_id)
        self.invalidate_recordset()
        self.line_ids.invalidate_recordset()

    def _editable(self):
        self._authorize(('engineer', 'supervisor', 'manager', 'admin'), own=True)
        self._lock()
        if any(i.state != 'draft' for i in self):
            raise UserError(_('Only draft issues may be edited.'))

    @api.model
    def _reference(self, company):
        self.env.cr.execute('SELECT pg_advisory_xact_lock(98099, %s)', [company.id])
        sequences = self.env['ir.sequence'].sudo().with_context({k: v for k, v in self.env.context.items() if not k.startswith('default_')})
        seq = sequences.search([('code', '=', 'gt.smc.issue'), ('company_id', '=', company.id)], limit=1)
        if not seq:
            seq = sequences.create({'name': 'Site Material Issue', 'code': 'gt.smc.issue', 'company_id': company.id, 'prefix': 'SMI/%(year)s/', 'padding': 6})
        return seq.next_by_id()

    @api.model
    def _protected(self):
        return {'name', 'state', 'project_id', 'warehouse_id', 'picking_type_id', 'source_location_id', 'destination_location_id', 'requested_by', 'submitted_by', 'submitted_at', 'approved_by', 'approved_at', 'rejected_by', 'rejected_at', 'rejection_reason', 'cancellation_reason', 'partial_closure_reason', 'picking_ids', 'picking_count', 'first_issue_date', 'last_issue_date', 'has_unplanned', 'over_plan_warning'}

    @api.model_create_multi
    def create(self, vals_list):
        if any('default_' + k in self.env.context for k in self._protected()):
            raise UserError(_('Issue metadata cannot be supplied through context.'))
        with self.env.cr.savepoint():
            prepared = []
            sites = self.env['gt.smc.site'].browse([v.get('site_id') or self.env.context.get('default_site_id') for v in vals_list])
            lock_sites(sites)
            for vals in vals_list:
                if self._protected() & vals.keys():
                    raise UserError(_('Issue metadata is managed by workflow actions.'))
                site = self.env['gt.smc.site'].browse(vals.get('site_id') or self.env.context.get('default_site_id'))
                site._ensure_operational()
                site._validate_issue_configuration()
                prepared.append(dict(vals, site_id=site.id, name=self._reference(site.company_id), requested_by=self.env.uid,
                                     warehouse_id=site.warehouse_id.id, picking_type_id=site.issue_picking_type_id.id,
                                     source_location_id=site.source_location_id.id, destination_location_id=site.location_id.id))
            issues = super().create(prepared)
            issues._authorize(('engineer', 'supervisor', 'manager', 'admin'))
            issues._validate_identity()
        return issues

    def write(self, vals):
        if self._protected() & vals.keys() or {'company_id', 'site_id'} & vals.keys():
            raise UserError(_('Issue identity, snapshots and workflow metadata cannot be changed directly.'))
        with self.env.cr.savepoint():
            if vals.keys() == {'line_ids'} and self and all(i.state == 'submitted' for i in self):
                # The inline list saves reviewer edits through the parent form.
                self.ensure_one()
                self._lock()
                self._reviewer()
                for command in vals['line_ids']:
                    if (len(command) != 3 or command[0] != fields.Command.UPDATE
                            or command[1] not in self.line_ids.ids
                            or not isinstance(command[2], dict) or command[2].keys() != {'approved_qty'}):
                        raise UserError(_('Review may change only the approved quantity of existing issue lines.'))
            else:
                self._editable()
            result = super().write(vals)
            self._validate_identity()
        return result

    @api.constrains('company_id', 'site_id', 'plan_id')
    def _validate_identity(self):
        for issue in self:
            if issue.company_id != issue.site_id.company_id or issue.plan_id.site_id != issue.site_id or issue.plan_id.company_id != issue.company_id:
                raise ValidationError(_('Issue, site and plan must share the same site and company.'))

    def _validate_request(self):
        self._validate_identity()
        for issue in self:
            site = issue.site_id
            site._ensure_operational()
            site._validate_issue_configuration()
            if (issue.warehouse_id != site.warehouse_id or issue.picking_type_id != site.issue_picking_type_id or issue.source_location_id != site.source_location_id or issue.destination_location_id != site.location_id):
                raise UserError(_('The inventory configuration changed; create a new request.'))
            now = fields.Datetime.now()
            baseline = self.env['gt.smc.plan'].search([
                ('site_id', '=', site.id), ('state', 'in', ['approved', 'superseded']),
                ('effective_date', '<=', fields.Date.context_today(issue)), ('approved_at', '<=', now),
            ], order='effective_date desc, approved_at desc, revision_number desc', limit=1)
            if not baseline or issue.plan_id != baseline:
                raise UserError(_('Select the applicable approved plan revision; this request has a stale or ineffective baseline.'))
            if not issue.line_ids:
                raise UserError(_('Add at least one material line.'))
            issue.line_ids._validate_lines()

    def _event(self, event, old=None, reason=None, picking=None):
        for issue in self:
            self.env['gt.smc.audit']._log_issue(issue, event, old or issue.state, reason, picking)

    def _transition(self, expected, state, event, extra=None, reason=None):
        if any(i.state not in expected for i in self):
            raise UserError(_('This action is not valid in the current issue state.'))
        for issue in self:
            old = issue.state
            super(Issue, issue).write(dict(extra or {}, state=state))
            issue._event(event, old, reason)

    def _activities(self, purpose=None):
        self.activity_ids.filtered(lambda a: a.summary in ['Review material issue', 'Process material issue', 'Resolve partial issue']).action_feedback()
        if not purpose:
            return
        for issue in self:
            users = issue.site_id.manager_id if purpose != 'Process material issue' else issue.site_id.storekeeper_ids
            if purpose == 'Review material issue':
                users = (issue.site_id.manager_id | issue.site_id.supervisor_ids).filtered(
                    lambda u: u not in (issue.requested_by | issue.submitted_by)
                    and (not issue.has_unplanned or u.has_group(PREFIX + 'group_manager') or u.has_group(PREFIX + 'group_admin')))
            for user in users.filtered(lambda u: u.active and issue.company_id in u.company_ids):
                issue.activity_schedule('mail.mail_activity_data_todo', user_id=user.id, summary=purpose)

    def action_submit(self):
        with self.env.cr.savepoint():
            self._editable()
            self._validate_request()
            self._transition({'draft'}, 'submitted', 'issue_submitted', {'submitted_by': self.env.uid, 'submitted_at': fields.Datetime.now()})
            self._activities('Review material issue')
        return True

    def _reviewer(self):
        self._authorize(('supervisor', 'manager', 'admin'))
        for issue in self:
            if issue.requested_by == self.env.user or issue.submitted_by == self.env.user:
                raise UserError(_('Requesters and submitters cannot approve or review their own issues.'))
            if issue.has_unplanned and not any(self.env.user.has_group(PREFIX + 'group_' + r) for r in ('manager', 'admin')):
                raise AccessError(_('Unplanned material requires independent Project Manager approval.'))

    def action_approve(self):
        with self.env.cr.savepoint():
            self._lock()
            self._reviewer()
            self._validate_request()
            self.line_ids._snapshot()
            self._transition({'submitted'}, 'approved', 'issue_approved', {'approved_by': self.env.uid, 'approved_at': fields.Datetime.now()})
            self.filtered('has_unplanned')._event('unplanned_approved')
            self._activities('Process material issue')
        return True

    def _decision(self, mode):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Material Issue Decision'), 'res_model': 'gt.smc.issue.decision', 'view_mode': 'form', 'target': 'new', 'context': {'default_issue_id': self.id, 'default_mode': mode}}

    def action_reject(self, reason=None):
        self._reviewer()
        if reason is None:
            return self._decision('reject')
        if not isinstance(reason, str) or not reason.strip():
            raise UserError(_('A rejection reason is required.'))
        with self.env.cr.savepoint():
            self._lock()
            self._transition({'submitted'}, 'rejected', 'issue_rejected', {'rejected_by': self.env.uid, 'rejected_at': fields.Datetime.now(), 'rejection_reason': reason.strip()}, reason)
            self._activities()
        return True

    def action_reset_draft(self):
        with self.env.cr.savepoint():
            self._authorize(('engineer', 'supervisor', 'manager', 'admin'), own=True)
            self._lock()
            self._transition({'submitted', 'rejected'}, 'draft', 'issue_draft', {'submitted_by': False, 'submitted_at': False})
            self.line_ids._reset_review()
            self._activities()
        return True

    def _stock_authorize(self):
        self._authorize(('storekeeper', 'manager', 'admin'))
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Standard Inventory user permissions are also required.'))

    def action_create_transfer(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._stock_authorize()
            self._lock()
            existing = self.env['stock.picking'].search([('gt_smc_original_issue_id', '=', self.id)])
            if existing:
                return self.action_transfers()
            if self.state != 'approved':
                raise UserError(_('Only an approved issue can create its original transfer.'))
            self.site_id._ensure_operational()
            self.site_id._validate_issue_configuration()
            with native_scope():
                clean = {k: v for k, v in self.env.context.items() if not k.startswith('default_')}
                picking = self.env['stock.picking'].with_context(clean).create({
                    'company_id': self.company_id.id, 'picking_type_id': self.picking_type_id.id,
                    'location_id': self.source_location_id.id, 'location_dest_id': self.destination_location_id.id,
                    'origin': self.name, 'scheduled_date': self.required_date,
                    'gt_smc_issue_id': self.id, 'gt_smc_original_issue_id': self.id,
                    'move_ids': [fields.Command.create({'product_id': l.product_id.id, 'uom_id': l.product_uom_id.id,
                        'product_uom_qty': l.approved_qty, 'company_id': self.company_id.id,
                        'location_id': self.source_location_id.id, 'location_dest_id': self.destination_location_id.id,
                        'gt_smc_issue_line_id': l.id}) for l in self.line_ids],
                })
                picking.action_confirm()
                picking.action_assign()
            self._transition({'approved'}, 'in_progress', 'transfer_created')
            self._event('transfer_linked', picking=picking)
        return self.action_transfers()

    def _sync_fulfillment(self):
        for issue in self:
            if issue.state not in ('approved', 'in_progress', 'partially_issued', 'issued'):
                continue
            issue.line_ids.invalidate_recordset()
            lines = issue.line_ids
            full = all(l.normalized_uom_id.compare(l.normalized_issued_qty, l.normalized_approved_qty) == 0 for l in lines)
            partial = any(l.issued_qty > 0 for l in lines)
            target = 'issued' if full else 'partially_issued' if partial else 'in_progress'
            if issue.state != target:
                issue._transition({issue.state}, target, 'transfer_completed' if full else 'transfer_partial' if partial else 'transfer_progress')
                issue._activities(None if full else 'Resolve partial issue' if partial else 'Process material issue')

    def _finish(self, partial, reason):
        self._authorize(('manager', 'admin'))
        if reason is None:
            return self._decision('close' if partial else 'cancel')
        if not isinstance(reason, str) or not reason.strip():
            raise UserError(_('A reason is required.'))
        with self.env.cr.savepoint():
            self._lock()
            if partial and self.state != 'partially_issued':
                raise UserError(_('Only a partially issued document can be closed partial.'))
            if not partial and (self.state in ('cancelled', 'closed_partial', 'issued') or any(self.line_ids.mapped('issued_qty'))):
                raise UserError(_('Completed issues cannot be cancelled; use controlled partial closure.'))
            pending = self.picking_ids.filtered(lambda p: p.state not in ('done', 'cancel'))
            if pending:
                self._stock_authorize()
                pending.action_cancel()
            self._transition({self.state}, 'closed_partial' if partial else 'cancelled', 'issue_closed_partial' if partial else 'issue_cancelled',
                             {'partial_closure_reason' if partial else 'cancellation_reason': reason.strip()}, reason)
            self._activities()
        return True

    def action_cancel(self, reason=None):
        self.ensure_one()
        return self._finish(False, reason)

    def action_close_partial(self, reason=None):
        self.ensure_one()
        return self._finish(True, reason)

    def action_transfers(self):
        self.ensure_one()
        self.check_access('read')
        self.env['stock.picking'].check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Issue Transfers'), 'res_model': 'stock.picking', 'view_mode': 'list,form', 'domain': [('gt_smc_issue_id', '=', self.id)]}

    def action_site_stock(self):
        return self.site_id.action_site_stock()

    def action_plan(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.smc.plan', 'view_mode': 'form', 'res_id': self.plan_id.id}

    def action_history(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Issue Audit History'), 'res_model': 'gt.smc.audit', 'view_mode': 'list,form', 'domain': [('issue_id', '=', self.id)]}

    def unlink(self):
        self._editable()
        if self.env['gt.smc.audit'].sudo().search_count([('issue_id', 'in', self.ids)]):
            raise UserError(_('Issues with workflow history cannot be deleted.'))
        return super().unlink()


class IssueDecision(models.TransientModel):
    _name = 'gt.smc.issue.decision'
    _description = 'Material Issue Decision'
    issue_id = fields.Many2one('gt.smc.issue', required=True, ondelete='cascade')
    mode = fields.Selection([('reject', 'Reject'), ('cancel', 'Cancel'), ('close', 'Close Partial')], required=True)
    reason = fields.Text(required=True)

    def action_confirm(self):
        self.ensure_one()
        if self.mode == 'reject':
            self.issue_id.action_reject(self.reason)
        elif self.mode == 'cancel':
            self.issue_id.action_cancel(self.reason)
        else:
            self.issue_id.action_close_partial(self.reason)
        return {'type': 'ir.actions.act_window_close'}
