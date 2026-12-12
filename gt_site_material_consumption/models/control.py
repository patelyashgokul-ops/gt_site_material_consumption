"""Site-serialized decision, history and evidence primitives."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL

from .audit import Audit
from .common import PREFIX, lock_sites
from .consumption import identity, timestamp
from .consumption_history import _upload
from .consumption_line import clean_defaults

MANAGER = ('manager',)
REVIEW = ('controller', 'manager')
OPERATORS = ('storekeeper', 'manager')
DOCUMENTS = {'return_id': 'return', 'opening_id': 'opening', 'adjustment_id': 'adjustment',
             'reconciliation_id': 'reconciliation', 'review_id': 'movement.review'}
EVENTS = """
return_submitted return_approved return_rejected return_draft return_transfer return_partial return_returned
return_closed_partial return_cancelled opening_submitted opening_approved opening_cancelled opening_rejected
adjustment_submitted adjustment_approved adjustment_rejected adjustment_cancelled installed_reversed
wastage_reversed reference_corrected classification_corrected reversal_completed reconciliation_generated
discrepancy_found investigation_recorded reconciliation_completed reconciliation_exceptions reconciliation_cancelled
movement_reviewed movement_approved movement_cancelled movement_rejected site_reopened closed_site_activity
""".split()
COMMON = [('draft', 'Draft'), ('submitted', 'Submitted'), ('approved', 'Approved'),
          ('rejected', 'Rejected'), ('cancelled', 'Cancelled')]


def relation(model, **kw):
    return fields.Many2one('gt.smc.' + model, ondelete='restrict', index=True, **kw)


def assigned(site, user, roles):
    if not user.active or user.share or site.company_id not in user.company_ids:
        return False
    for role in roles:
        if not user.has_group(PREFIX + 'group_' + role):
            continue
        if role == 'controller':
            if user == site.reconciliation_manager_id:
                return True
        elif user in (site.manager_id if role == 'manager' else site[role + '_ids']):
            return True
    return False


def decision(doc, action):
    return dict(type='ir.actions.act_window', name=_('Record Decision'), target='new', view_mode='form',
                res_model='gt.smc.control.decision', context={'default_' + doc._key: doc.id, 'default_mode': action})


def reason_required(self, reason):
    if not isinstance(reason, str) or not reason.strip():
        raise UserError(_('A specific reason is required.'))


class ControlAudit(models.Model):
    _inherit = 'gt.smc.audit'

    return_id = relation('return', check_company=True)
    opening_id = relation('opening', check_company=True)
    adjustment_id = relation('adjustment', check_company=True)
    reconciliation_id = relation('reconciliation', check_company=True)
    review_id = relation('movement.review', check_company=True)
    event_type = fields.Selection(selection_add=[(e, e.replace('_', ' ').title()) for e in EVENTS],
                                  ondelete={e: 'cascade' for e in EVENTS})
    _unique_reversal = models.UniqueIndex(
        "(adjustment_id) WHERE event_type IN ('installed_reversed','wastage_reversed')",
        'A correction can only post once.')


class Control(models.AbstractModel):
    _name = 'gt.smc.control'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Controlled site document'
    _order = 'id desc'
    _check_company_auto = True
    _editors = REVIEW
    _approvers = MANAGER
    _inputs = set()
    _purposes = {}
    _key = None

    name = fields.Char(required=True, readonly=True, copy=False, index=True, default='/')
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company, index=True)
    site_id = relation('site', required=True, check_company=True,
                       domain="[('company_id','=',company_id), ('state','=','active')]")
    project_id = fields.Many2one(related='site_id.project_id', store=True)
    requested_by = identity()
    submitted_by = identity()
    submitted_at = timestamp()
    approved_by = identity()
    approved_at = timestamp()
    rejected_by = identity()
    rejected_at = timestamp()
    rejection_reason = fields.Text(readonly=True)
    cancellation_reason = fields.Text(readonly=True)
    notes = fields.Text()
    _reference_unique = models.Constraint('UNIQUE(company_id,name)', 'Document number already used.')

    def _auth(self, roles, independent=False):
        self.check_access('read')
        for doc in self:
            if (doc.company_id not in self.env.companies or doc.company_id != doc.site_id.company_id
                    or not assigned(doc.site_id, self.env.user, roles)):
                raise AccessError(_('The assigned site role and company access are required.'))
            if independent and self.env.user in (doc.requested_by | doc.submitted_by):
                raise UserError(_('An independent reviewer is required.'))

    def _check(self, states, roles, independent=False):
        self.check_access('read')
        lock_sites(self.site_id)
        if self:
            self.flush_recordset()
            self.env.cr.execute(SQL('SELECT id FROM %s WHERE id IN %s ORDER BY id FOR UPDATE',
                                    SQL.identifier(self._table), tuple(self.ids)))
            self.invalidate_recordset()
        self._auth(roles, independent)
        self.site_id._ensure_operational()
        if any(doc.state not in states for doc in self):
            raise UserError(_('This action is unavailable in the current state.'))

    def _operator(self, states):
        self._check(states, OPERATORS)
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Independent Inventory user permission is required.'))

    def _edit(self):
        self._check(('draft',), self._editors)
        if any(d.requested_by != self.env.user and not assigned(d.site_id, self.env.user, REVIEW + ('supervisor',))
               for d in self):
            raise AccessError(_('Only edit your own requests.'))

    def _number(self, company):
        seqs = clean_defaults(self.env['ir.sequence'].sudo())
        seq = seqs.search([('company_id', '=', company.id), ('code', '=', self._name)], limit=1)
        if not seq:
            # Serialize first use even for two different sites of a company.
            self.env.cr.execute('UPDATE res_company SET write_date=write_date WHERE id=%s', [company.id])
            seq = seqs.create(dict(company_id=company.id, name=self._description, code=self._name,
                                   prefix=self._prefix + '/%(year)s/', padding=6))
        return seq.next_by_id()

    @api.model_create_multi
    def create(self, vals_list):
        with self.env.cr.savepoint():
            sites = self.env['gt.smc.site']
            for v in vals_list:
                if set(v) - (self._inputs | {'site_id', 'company_id', 'notes', 'evidence_ids'}) or not v.get('site_id'):
                    raise UserError(_('Select a site and omit controlled workflow fields.'))
                sites |= sites.browse(v['site_id'])
            lock_sites(sites)
            sites._ensure_operational()
            values = []
            for v in vals_list:
                site = sites.browse(v['site_id'])
                if (v.get('company_id', site.company_id.id) != site.company_id.id
                        or not assigned(site, self.env.user, self._editors)):
                    raise AccessError(_('You cannot request this operation at the selected site.'))
                values.append(dict(v, name=self._number(site.company_id), company_id=site.company_id.id,
                                   requested_by=self.env.uid))
            docs = super(Control, clean_defaults(self)).create(values)
            docs._validate_draft()
            return docs

    def _validate_draft(self):
        pass

    def write(self, vals):
        with self.env.cr.savepoint():
            self._edit()
            if set(vals) - (self._inputs | {'notes', 'evidence_ids'}):
                raise UserError(_('Document identity, quantities and decisions are protected.'))
            result = super().write(vals)
            self._validate_draft()
            return result

    def unlink(self):
        raise UserError(_('Cancel the document to preserve history.'))

    def _save(self, **vals):
        return super().write(vals)

    def _event(self, event, old=None, reason=None, data=None, move=None, picking=None):
        self.ensure_one()
        audit = clean_defaults(self.env['gt.smc.audit'].sudo())
        return super(Audit, audit).create(dict(
            company_id=self.company_id.id, site_id=self.site_id.id, event_type=event,
            previous_state=old or self.state, new_state=self.state, reason=reason,
            user_id=self.env.uid, event_datetime=fields.Datetime.now(), quantity_details=data or {},
            stock_move_id=move.id if move else False, picking_id=picking.id if picking else False,
            **{self._key: self.id}))

    def _change(self, state, event, reason=None, data=None, move=None, picking=None, **values):
        old = self.state
        self._save(state=state, **values)
        self._event(event, old, reason, data, move, picking)
        self._activities()

    def _activities(self):
        self.activity_ids.filtered(lambda a: a.automated and a.summary in self._purposes.values()).action_feedback()
        if self.state not in self._purposes:
            return
        site = self.site_id
        users = site.manager_id
        roles = self._approvers
        if self.state == 'submitted':
            users = (users | site.supervisor_ids) - self.requested_by - self.submitted_by
        elif self.state in ('review', 'draft'):
            users |= site.reconciliation_manager_id
            roles = REVIEW
        elif self._key == 'adjustment_id' and self.adjustment_type not in ('installed', 'wastage'):
            roles = MANAGER
        else:
            roles = OPERATORS
            users = (users | site.storekeeper_ids).filtered(lambda u: u.has_group('stock.group_stock_user'))
        for user in users:
            if assigned(site, user, roles) and self.with_user(user).has_access('read'):
                self.activity_schedule('mail.mail_activity_data_todo', summary=self._purposes[self.state], user_id=user.id)

    def _notify_get_recipients(self, message, **kwargs):
        recipients = super()._notify_get_recipients(message, **kwargs)
        return [r for r in recipients if r.get('uid')
                and self.company_id in self.env['res.users'].sudo().browse(r['uid']).company_ids
                and self.with_user(r['uid']).with_context(allowed_company_ids=self.company_id.ids).has_access('read')]

    def _proof(self, mandatory=True):
        if mandatory and not self.evidence_ids:
            raise UserError(_('Attach supporting evidence before continuing.'))
        self.evidence_ids._verify_files()

    def _prepare_submission(self):
        raise UserError(_('Use the reconciliation review actions.'))

    def action_submit(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._edit()
            values = self._prepare_submission()
            self._change('submitted', self._key[:-3] + '_submitted', submitted_by=self.env.uid,
                         submitted_at=fields.Datetime.now(), **values)
        return True

    def action_approve(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._check(('submitted',), self._approvers, True)
            values = self._prepare_approval()
            self._change('approved', self._key[:-3] + '_approved', approved_by=self.env.uid,
                         approved_at=fields.Datetime.now(), **values)
        return True

    def action_reject(self, reason=None):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._check(('submitted',), self._approvers, True)
            if reason is None:
                return decision(self, 'reject')
            reason_required(self, reason)
            self._change('rejected', self._key[:-3] + '_rejected', reason, rejected_by=self.env.uid,
                         rejected_at=fields.Datetime.now(), rejection_reason=reason)
        return True

    def action_cancel(self, reason=None):
        self.ensure_one()
        with self.env.cr.savepoint():
            self._check(('draft', 'submitted', 'rejected') + self._cancellable(), MANAGER)
            if reason is None:
                return decision(self, 'cancel')
            reason_required(self, reason)
            self._cancel_operations()
            self._change('cancelled', self._key[:-3] + '_cancelled', reason, cancellation_reason=reason)
        return True

    def _cancellable(self):
        return ()

    def _cancel_operations(self):
        pass

    def action_history(self):
        self.ensure_one()
        self.check_access('read')
        return dict(type='ir.actions.act_window', res_model='gt.smc.audit', view_mode='list,form',
                    domain=[(self._key, '=', self.id)])


class Detail(models.AbstractModel):
    _name = 'gt.smc.control.line'
    _description = 'Site document detail'
    _check_company_auto = True
    _inputs = set()

    @api.model_create_multi
    def create(self, vals_list):
        with self.env.cr.savepoint():
            key = self._parent
            for v in vals_list:
                if not v.get(key) or set(v) - self._inputs - {key}:
                    raise UserError(_('Use the parent document and omit calculated fields.'))
            parents = self.env[self._fields[key].comodel_name].browse([v[key] for v in vals_list])
            self._documents(parents)._edit()
            lines = super(Detail, clean_defaults(self)).create(vals_list)
            lines._validate()
            return lines

    def _documents(self, parents):
        return parents

    def write(self, vals):
        with self.env.cr.savepoint():
            if set(vals) - self._inputs:
                raise UserError(_('Calculated values and line ownership are protected.'))
            self._documents(self[self._parent])._edit()
            result = super().write(vals)
            self._validate()
            return result

    def unlink(self):
        self._documents(self[self._parent])._edit()
        return super().unlink()

    def _save(self, **values):
        return super().write(values)


class Evidence(models.Model):
    _name = 'gt.smc.evidence'
    _description = 'Site investigation and decision evidence'
    _rec_name = 'filename'

    return_id = relation('return')
    opening_id = relation('opening')
    adjustment_id = relation('adjustment')
    reconciliation_id = relation('reconciliation')
    review_id = relation('movement.review')
    company_id = fields.Many2one('res.company', required=True, index=True)
    site_id = relation('site', required=True)
    file = fields.Binary(attachment=True, required=True, copy=False)
    filename = fields.Char(required=True)
    description = fields.Text()

    @api.model_create_multi
    def create(self, vals_list):
        with self.env.cr.savepoint():
            values = []
            for v in vals_list:
                keys = [k for k in DOCUMENTS if v.get(k)]
                if len(keys) != 1 or set(v) - {keys[0], 'file', 'filename', 'description'}:
                    raise AccessError(_('Attach evidence to exactly one site document.'))
                key = keys[0]
                doc = self.env['gt.smc.' + DOCUMENTS[key]].browse(v[key])
                if key == 'reconciliation_id':
                    doc._check(('draft', 'review'), REVIEW)
                else:
                    doc._edit()
                values.append(dict(v, company_id=doc.company_id.id, site_id=doc.site_id.id))
            token = _upload.set(True)
            try:
                rows = super(Evidence, clean_defaults(self)).create(values)
            finally:
                _upload.reset(token)
            rows._verify_files()
            return rows

    def _verify_files(self):
        if self:
            files = self.env['ir.attachment'].sudo().search([
                ('res_model', '=', self._name), ('res_field', '=', 'file'), ('res_id', 'in', self.ids)])
            if (len(files) != len(self) or set(files.mapped('res_id')) != set(self.ids)
                    or any(f.public or f.access_token or not f.file_size or f.type != 'binary'
                           or f.company_id != self.browse(f.res_id).company_id for f in files)):
                raise UserError(_('Evidence must be a private, nonempty company file.'))

    def write(self, vals):
        raise AccessError(_('Evidence is append-only.'))

    def unlink(self):
        raise AccessError(_('Evidence history is protected.'))


class Decision(models.TransientModel):
    _name = 'gt.smc.control.decision'
    _description = 'Site decision'

    return_id = relation('return')
    opening_id = relation('opening')
    adjustment_id = relation('adjustment')
    reconciliation_id = relation('reconciliation')
    site_id = relation('site')
    review_id = relation('movement.review')
    mode = fields.Selection([(k, k.replace('_', ' ').title()) for k in (
        'reject', 'cancel', 'close_partial', 'close_exceptions', 'reopen')], required=True)
    reason = fields.Text(required=True)

    @api.constrains('return_id', 'adjustment_id', 'opening_id', 'reconciliation_id', 'site_id', 'review_id', 'mode')
    def _check_target(self):
        modes = {'return_id': ('reject', 'cancel', 'close_partial'), 'opening_id': ('reject', 'cancel'),
                 'adjustment_id': ('reject', 'cancel'), 'site_id': ('reopen',), 'review_id': ('reject',),
                 'reconciliation_id': ('cancel', 'close_exceptions')}
        for wizard in self:
            keys = [key for key in modes if wizard[key]]
            if len(keys) != 1 or wizard.mode not in modes[keys[0]]:
                raise UserError(_('Choose one valid decision and document.'))
            target = wizard[keys[0]]
            target.check_access('read')
            if target.company_id not in self.env.companies:
                raise AccessError(_('Enable the document company.'))

    def action_confirm(self):
        self.ensure_one()
        self.check_access('read')
        for key in ('return_id', 'adjustment_id', 'opening_id', 'reconciliation_id', 'site_id', 'review_id'):
            if self[key]:
                getattr(self[key], 'action_' + self.mode)(self.reason)
                return {'type': 'ir.actions.act_window_close'}
        raise UserError(_('Select a document.'))
