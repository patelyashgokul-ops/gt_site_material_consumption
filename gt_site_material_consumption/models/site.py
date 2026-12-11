import math
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from .common import PREFIX, require_manager, lock_sites


class Site(models.Model):
    _name = 'gt.smc.site'
    _description = 'Material Consumption Site'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _check_company_auto = True
    _order = 'code, id'

    name = fields.Char(required=True, tracking=True)
    code = fields.Char(required=True, index=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company, index=True, ondelete='restrict')
    project_id = fields.Many2one('project.project', required=True, check_company=True, ondelete='restrict', domain="[('company_id', '=', company_id)]")
    warehouse_id = fields.Many2one('stock.warehouse', required=True, check_company=True, ondelete='restrict', domain="[('company_id', '=', company_id)]")
    location_id = fields.Many2one('stock.location', required=True, check_company=True, ondelete='restrict', domain="[('company_id', '=', company_id), ('usage', '=', 'internal'), ('child_ids', '=', False)]")
    manager_id = fields.Many2one('res.users', required=True, ondelete='restrict', domain="[('company_ids', 'in', [company_id]), ('share', '=', False)]")
    supervisor_ids = fields.Many2many('res.users', 'gt_smc_site_supervisor_rel', domain="[('company_ids', 'in', [company_id]), ('share', '=', False)]")
    storekeeper_ids = fields.Many2many('res.users', 'gt_smc_site_storekeeper_rel', domain="[('company_ids', 'in', [company_id]), ('share', '=', False)]")
    engineer_ids = fields.Many2many('res.users', 'gt_smc_site_engineer_rel', domain="[('company_ids', 'in', [company_id]), ('share', '=', False)]")
    date_start = fields.Date()
    date_end = fields.Date()
    consumption_tolerance = fields.Float(default=0)
    state = fields.Selection([('draft', 'Draft'), ('active', 'Active'), ('closed', 'Closed')], default='draft', required=True, readonly=True, tracking=True, copy=False)
    notes = fields.Text()
    plan_ids = fields.One2many('gt.smc.plan', 'site_id', readonly=True)
    _code_unique = models.Constraint('UNIQUE(company_id, code)', 'Site code must be unique within a company.')
    _location_unique = models.Constraint('UNIQUE(location_id)', 'A stock location may belong to only one site.')

    @api.model_create_multi
    def create(self, vals_list):
        require_manager(self.env)
        if self.env.context.get('default_state', 'draft') != 'draft':
            raise UserError(_('Site workflow state cannot be supplied through context.'))
        for vals in vals_list:
            if vals.get('state', 'draft') != 'draft':
                raise UserError(_('Use site actions to change state.'))
        with self.env.cr.savepoint():
            sites = super().create(vals_list)
            sites._validate_configuration()
        return sites

    def write(self, vals):
        require_manager(self.env)
        self.check_access('write')
        lock_sites(self)
        if 'state' in vals:
            raise UserError(_('Use site workflow actions to change state.'))
        if {'company_id', 'project_id', 'warehouse_id', 'location_id', 'code'} & vals.keys() and any(s.state != 'draft' or s.plan_ids for s in self):
            raise UserError(_('Historical site identity and stock configuration cannot be changed.'))
        if any(s.state == 'closed' for s in self):
            raise UserError(_('Closed sites cannot be modified.'))
        with self.env.cr.savepoint():
            result = super().write(vals)
            self._validate_configuration()
        return result

    @api.constrains('company_id', 'project_id', 'warehouse_id', 'location_id', 'manager_id', 'supervisor_ids', 'storekeeper_ids', 'engineer_ids', 'date_start', 'date_end', 'consumption_tolerance')
    def _validate_configuration(self):
        for site in self:
            if not site.company_id or site.project_id.company_id != site.company_id:
                raise ValidationError(_('A site requires a project belonging to its company.'))
            if site.warehouse_id.company_id != site.company_id:
                raise ValidationError(_('The warehouse must belong to the site company.'))
            loc = site.location_id
            self.env.cr.execute('SELECT id FROM stock_location WHERE id = %s FOR UPDATE', [loc.id])
            if not loc.active or loc.company_id != site.company_id or loc.usage != 'internal':
                raise ValidationError(_('Select an active company-specific internal site location.'))
            if self.env['stock.location'].sudo().with_context(active_test=False).search_count([('location_id', '=', loc.id)]):
                raise ValidationError(_('A site must use a dedicated leaf stock location.'))
            if self.env['stock.warehouse'].sudo().search_count([('lot_stock_id', '=', loc.id)]):
                raise ValidationError(_('A warehouse general stock location cannot be a site.'))
            others = self.sudo().with_context(active_test=False).search([('id', '!=', site.id)])
            for other in others:
                if loc.parent_path.startswith(other.location_id.parent_path) or other.location_id.parent_path.startswith(loc.parent_path):
                    raise ValidationError(_('Site locations cannot overlap or be shared.'))
            if site.date_start and site.date_end and site.date_end < site.date_start:
                raise ValidationError(_('Site end date cannot precede its start date.'))
            if not math.isfinite(site.consumption_tolerance) or not 0 <= site.consumption_tolerance <= 100:
                raise ValidationError(_('Consumption tolerance must be between 0 and 100 percent.'))
            for users, roles in ((site.manager_id, ('manager', 'admin')), (site.supervisor_ids, ('supervisor',)), (site.storekeeper_ids, ('storekeeper',)), (site.engineer_ids, ('engineer',))):
                for user in users:
                    if not user.active or site.company_id not in user.company_ids or not any(user.has_group(PREFIX + 'group_' + role) for role in roles):
                        raise ValidationError(_('Assigned users require company access and the appropriate site role.'))

    def _ensure_operational(self):
        self.check_access('read')
        if any(site.state != 'active' or not site.active for site in self):
            raise UserError(_('The site must be active for new operational transactions.'))

    def _check_closure(self):
        # Later phases extend with pending operations and reconciliation checks.
        for site in self:
            if self.env['stock.quant'].sudo().search_count([('location_id', '=', site.location_id.id), '|', ('quantity', '!=', 0), ('reserved_quantity', '!=', 0)]):
                raise UserError(_('The site cannot close while physical or reserved stock remains.'))
            if self.env['gt.smc.plan'].search_count([('site_id', '=', site.id), ('state', 'in', ['draft', 'submitted', 'rejected'])]):
                raise UserError(_('Resolve open material plans before closing the site.'))

    def action_activate(self):
        require_manager(self.env)
        self.check_access('write')
        with self.env.cr.savepoint():
            lock_sites(self)
            if any(s.state != 'draft' for s in self):
                raise UserError(_('Only draft sites can be activated.'))
            self._validate_configuration()
            super().write({'state': 'active'})
            for site in self:
                self.env['gt.smc.audit']._log(site, 'site_activated', 'draft', 'active')
        return True

    def action_close(self):
        require_manager(self.env)
        self.check_access('write')
        with self.env.cr.savepoint():
            lock_sites(self)
            self._ensure_operational()
            self._check_closure()
            super().write({'state': 'closed'})
            for site in self:
                self.env['gt.smc.audit']._log(site, 'site_closed', 'active', 'closed')
        return True

    def action_approved_plan(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Approved Material Plan'), 'res_model': 'gt.smc.plan', 'view_mode': 'list,form', 'domain': [('site_id', '=', self.id), ('state', '=', 'approved')]}

    def action_history(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Approval History'), 'res_model': 'gt.smc.audit', 'view_mode': 'list,form', 'domain': [('site_id', '=', self.id)]}

    def unlink(self):
        require_manager(self.env)
        lock_sites(self)
        if any(s.state != 'draft' or s.plan_ids for s in self):
            raise UserError(_('Sites with business history cannot be deleted.'))
        return super().unlink()
