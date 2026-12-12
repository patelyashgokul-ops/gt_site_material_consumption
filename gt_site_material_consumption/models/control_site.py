from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .common import PREFIX, lock_sites, lock_locations
from .control import MANAGER, assigned, decision, reason_required
from .site import Site


class ControlSite(models.Model):
    _inherit = 'gt.smc.site'
    _key = 'site_id'

    return_picking_type_id = fields.Many2one('stock.picking.type', check_company=True, ondelete='restrict',
        domain="[('code','=','internal'),('company_id','=',company_id),('warehouse_id','=',warehouse_id)]")
    return_location_id = fields.Many2one('stock.location', check_company=True, ondelete='restrict',
        domain="[('company_id','=',company_id),('usage','=','internal'),('id','!=',location_id),('warehouse_id','=',warehouse_id)]")
    allow_partial_returns = fields.Boolean(default=True)
    require_return_evidence = fields.Boolean()
    require_reversal_evidence = fields.Boolean(default=True, readonly=True)
    _reversal_proof = models.Constraint('CHECK(require_reversal_evidence IS TRUE)',
                                         'All material reversals require evidence.')
    reconciliation_manager_id = fields.Many2one('res.users', string='Assigned material controller', ondelete='restrict',
        domain="[('company_ids','in',[company_id]), ('share','=',False)]")
    reconciliation_notes = fields.Text()
    adjustment_ids = fields.One2many('gt.smc.adjustment', 'site_id', readonly=True)
    closed_stock_exception = fields.Boolean(readonly=True, copy=False)
    opening_required = fields.Boolean(readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([dict(v, closed_stock_exception=False, opening_required=False) for v in vals_list])

    def action_activate(self):
        with self.env.cr.savepoint():
            result = super().action_activate()
            for site in self:
                if self.env['stock.quant'].sudo().search_count([
                        ('location_id', '=', site.location_id.id), ('quantity', '!=', 0)], limit=1):
                    super(Site, site).write({'opening_required': True})
            return result

    @api.constrains('return_location_id', 'return_picking_type_id', 'reconciliation_manager_id',
                    'warehouse_id', 'company_id', 'location_id')
    def _check_return_configuration(self):
        for site in self:
            op, loc = site.return_picking_type_id, site.return_location_id
            if op and (not op.active or op.code != 'internal' or op.company_id != site.company_id
                       or op.warehouse_id != site.warehouse_id):
                raise ValidationError(_('Choose an active internal transfer type in the site warehouse.'))
            if loc:
                lock_locations(loc)
                if (not loc.active or loc.usage != 'internal' or loc.company_id != site.company_id
                        or not loc._child_of(site.warehouse_id.view_location_id)
                        or self.sudo().with_context(active_test=False).search_count([('location_id', '=', loc.id)])):
                    raise ValidationError(_('Return goods to an internal warehouse location outside construction sites.'))
            if self.sudo().with_context(active_test=False).search_count([('return_location_id', '=', site.location_id.id)]):
                raise ValidationError(_('A return destination cannot become a site.'))
            if site.reconciliation_manager_id and not assigned(site, site.reconciliation_manager_id, ('controller',)):
                raise ValidationError(_('Assign an active company Material Controller.'))

    def _validate_return(self):
        self._ensure_operational()
        self._check_return_configuration()
        for site in self:
            if not site.return_picking_type_id or not site.return_location_id:
                raise UserError(_('Configure the return destination and operation type first.'))
            if (not site.location_id.active or site.location_id.usage != 'internal'
                    or site.location_id.company_id != site.company_id):
                raise UserError(_('The dedicated site source must be active and internal.'))
            if self.env['stock.rule'].sudo().search_count([
                    ('action', 'in', ['push', 'pull_push']), ('location_src_id', '=', site.return_location_id.id)]):
                raise UserError(_('Return to a direct destination without push rules.'))

    def write(self, vals):
        if {'closed_stock_exception', 'adjustment_ids', 'opening_required'} & vals.keys():
            raise AccessError(_('Use the controlled site workflow.'))
        if {'return_location_id', 'return_picking_type_id', 'allow_partial_returns', 'require_return_evidence'} & vals.keys():
            lock_sites(self)
            if self.env['gt.smc.return'].sudo().search_count([('site_id', 'in', self.ids)]):
                raise UserError(_('Return configuration is frozen once return history exists.'))
        return super().write(vals)

    def _closure_activity(self):
        return self.activity_ids.filtered(lambda a: a.automated and a.summary == 'Resolve site closure blockers')

    def action_check_closure(self):
        """Persist reminders on a successful preflight RPC. A failed close
        rolls back its whole transaction, including any new activities."""
        self.ensure_one()
        self.check_access('write')
        lock_sites(self)
        self._ensure_operational()
        if not assigned(self, self.env.user, MANAGER):
            raise AccessError(_('Only the assigned manager can review site closure.'))
        activity = self._closure_activity()
        try:
            self._check_closure()
        except UserError as error:
            if not activity:
                self.activity_schedule('mail.mail_activity_data_todo', user_id=self.manager_id.id,
                                       summary='Resolve site closure blockers')
            message = str(error)
            level = 'warning'
        else:
            activity.action_feedback()
            message = _('The site currently meets the closure requirements.')
            level = 'success'
        return dict(type='ir.actions.client', tag='display_notification',
                    params=dict(message=message, type=level, sticky=level == 'warning'))

    def action_close(self):
        with self.env.cr.savepoint():
            result = super().action_close()
            self._closure_activity().action_feedback()
            return result

    def _check_closure(self):
        result = super()._check_closure()
        for site in self:
            if not assigned(site, self.env.user, MANAGER):
                raise AccessError(_('Only the assigned Project Manager may close this site.'))
            for model, states in [('return', ('returned', 'closed_partial')), ('adjustment', ('posted',)),
                                  ('opening', ('approved',)), ('movement.review', ('approved', 'obsolete')),
                                  ('reconciliation', ('reconciled', 'exceptions'))]:
                if self.env['gt.smc.' + model].sudo().search_count([
                        ('site_id', '=', site.id), ('state', 'not in', states + ('cancelled', 'rejected'))], limit=1):
                    raise UserError(_('Resolve pending site documents and movement reviews before closure.'))
            if self.env['stock.move'].sudo().search_count([
                    ('state', 'not in', ('done', 'cancel')), '|', ('location_id', '=', site.location_id.id),
                    ('location_dest_id', '=', site.location_id.id)], limit=1):
                raise UserError(_('Resolve incomplete transfers and backorders at this site.'))
            latest = self.env['gt.smc.reconciliation'].search([
                ('site_id', '=', site.id), ('state', '!=', 'cancelled')], order='id desc', limit=1)
            if not latest or latest.state != 'reconciled' or latest._stale():
                raise UserError(_('Complete a current, fully reconciled site snapshot before closure.'))
        return result

    def action_reopen(self, reason=None):
        self.ensure_one()
        self.check_access('write')
        with self.env.cr.savepoint():
            lock_sites(self)
            if self.state != 'closed' or not assigned(self, self.env.user, MANAGER):
                raise AccessError(_('The assigned Project Manager may reopen a closed site.'))
            if reason is None:
                return decision(self, 'reopen')
            reason_required(self, reason)
            super(Site, self).write({'state': 'active', 'closed_stock_exception': False})
            self._validate_issue_configuration()
            self._check_consumption_locations()
            self._check_return_configuration()
            if self.return_location_id or self.return_picking_type_id:
                self._validate_return()
            if self.consumption_location_id or self.consumption_picking_type_id:
                self._validate_consumption()
            self.env['gt.smc.audit']._log(self, 'site_reopened', 'closed', 'active', reason=reason)
            self.activity_ids.filtered(lambda a: a.automated and a.summary == 'Review closed-site inventory').action_feedback()
        return True


class Quant(models.Model):
    _inherit = 'stock.quant'

    @api.model
    def _update_available_quantity(self, product_id, location_id, quantity=False, reserved_quantity=False,
                                   lot_id=None, package_id=None, owner_id=None, in_date=None):
        if location_id.usage == 'internal' and (quantity or reserved_quantity):
            site = self.env['gt.smc.site'].sudo().with_context(active_test=False).search([
                ('location_id', '=', location_id.id)], limit=1)
            if site:
                lock_sites(site.with_company(site.company_id))
                if site.state == 'closed' and not site.closed_stock_exception:
                    super(Site, site).write({'closed_stock_exception': True})
                    site.env['gt.smc.audit']._log(site, 'closed_site_activity', 'closed', 'closed')
                    if assigned(site, site.manager_id, MANAGER):
                        site.activity_schedule('mail.mail_activity_data_todo', summary='Review closed-site inventory',
                                               user_id=site.manager_id.id)
        return super()._update_available_quantity(product_id, location_id, quantity, reserved_quantity,
                                                  lot_id, package_id, owner_id, in_date)
