from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from .common import PREFIX, lock_sites


CONFIG = {'consumption_location_id', 'wastage_location_id', 'consumption_picking_type_id',
          'require_wastage_evidence', 'require_excess_evidence', 'consumption_approval_notes'}


class ConsumptionSite(models.Model):
    _inherit = 'gt.smc.site'

    consumption_picking_type_id = fields.Many2one('stock.picking.type', check_company=True, ondelete='restrict',
        domain="[('company_id', '=', company_id), ('warehouse_id', '=', warehouse_id), ('code', '=', 'internal'), ('use_existing_lots', '=', True)]")
    consumption_location_id = fields.Many2one('stock.location', check_company=True, ondelete='restrict',
        domain="[('company_id', '=', company_id), ('usage', '=', 'inventory'), ('id', '!=', wastage_location_id)]")
    wastage_location_id = fields.Many2one('stock.location', check_company=True, ondelete='restrict',
        domain="[('company_id', '=', company_id), ('usage', '=', 'inventory'), ('id', '=', native_scrap_location_id)]")
    native_scrap_location_id = fields.Many2one(related='company_id.scrap_location_id')
    require_wastage_evidence = fields.Boolean(default=True)
    require_excess_evidence = fields.Boolean(default=True)
    consumption_approval_notes = fields.Text()
    consumption_ids = fields.One2many('gt.smc.consumption', 'site_id', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.user.has_group(PREFIX + 'group_admin') and any(
                CONFIG.intersection(v) or any('default_' + k in self.env.context for k in CONFIG) for v in vals_list):
            raise AccessError(_('Only a Site Material Administrator can configure consumption.'))
        return super().create(vals_list)

    def write(self, vals):
        if CONFIG.intersection(vals):
            if not self.env.user.has_group(PREFIX + 'group_admin'):
                raise AccessError(_('Only a Site Material Administrator can configure consumption.'))
            lock_sites(self)
            if self.env['gt.smc.audit'].sudo().search_count([
                    ('site_id', 'in', self.ids), ('event_type', '=', 'consumption_submitted')], limit=1):
                raise UserError(_('Consumption configuration is frozen after submission.'))
        return super().write(vals)

    @api.constrains('consumption_picking_type_id', 'consumption_location_id', 'wastage_location_id', 'company_id', 'warehouse_id')
    def _check_consumption_locations(self):
        for site in self:
            op = site.consumption_picking_type_id
            if op and (not op.active or op.company_id != site.company_id or op.code != 'internal'
                       or op.warehouse_id != site.warehouse_id or not op.use_existing_lots):
                raise ValidationError(_('Choose an active internal operation supporting existing lots in the site warehouse.'))
            dest, scrap = site.consumption_location_id, site.wastage_location_id
            if any(not loc.active or loc.usage != 'inventory' or loc.company_id != site.company_id
                   for loc in dest | scrap):
                raise ValidationError(_('Consumption requires active, company-specific Inventory Loss destinations.'))
            native = site.company_id.sudo().scrap_location_id
            if (dest and dest == native) or (scrap and scrap != native):
                raise ValidationError(_('Use the company scrap location for wastage and a separate Inventory Loss location for installation.'))

    def _validate_consumption(self):
        self.ensure_one()
        self._ensure_operational()
        if not (self.consumption_picking_type_id and self.consumption_location_id and self.wastage_location_id):
            raise UserError(_('Complete the site consumption configuration before submission.'))
        self._check_consumption_locations()
        if self.location_id.usage != 'internal' or not self.location_id.active or self.location_id.company_id != self.company_id:
            raise UserError(_('The dedicated site source must be an active internal location.'))
        if self.env['stock.rule'].sudo().search_count([
                ('action', 'in', ['push', 'pull_push']),
                ('location_src_id', 'in', (self.consumption_location_id | self.wastage_location_id).ids)], limit=1):
            raise UserError(_('Consumption requires direct destinations without push rules.'))

    def _check_closure(self):
        if self.env['gt.smc.consumption'].sudo().search_count([
                ('site_id', 'in', self.ids), ('state', 'not in', ['posted', 'cancelled', 'rejected'])], limit=1):
            raise UserError(_('Resolve outstanding consumption before closing the site.'))
        return super()._check_closure()

    def _effective_plan(self):
        self.ensure_one()
        return self._effective_plans()[self.id]

    def _effective_plans(self):
        """Select all effective revisions on each company's own calendar."""
        self.check_access('read')
        plans = self.env['gt.smc.plan']
        selected = dict.fromkeys(self.ids, plans)
        now = fields.Datetime.now()
        for company, sites in self.grouped('company_id').items():
            today = fields.Date.context_today(sites.with_context(tz=company.partner_id.tz or 'UTC'))
            effective = plans.search([
                ('site_id', 'in', sites.ids), ('company_id', '=', company.id),
                ('state', 'in', ['approved', 'superseded']), ('effective_date', '<=', today),
                ('approved_at', '<=', now)], order='revision_number desc', limit=1 if len(sites) == 1 else None)
            for plan in effective:
                if not selected[plan.site_id.id]:
                    selected[plan.site_id.id] = plan
        return selected


class WastageReason(models.Model):
    _name = 'gt.smc.wastage.reason'
    _description = 'Site Wastage Reason'
    _order = 'code'

    name = fields.Char(required=True)
    code = fields.Char(required=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    active = fields.Boolean(default=True)
    require_evidence = fields.Boolean()
    description = fields.Text()
    _unique_code = models.Constraint('UNIQUE(company_id, code)', 'Reason codes must be unique within a company.')

    @api.constrains('code', 'name')
    def _check_text(self):
        if any(not r.name.strip() or not r.code.strip() or r.code != r.code.strip().upper() for r in self):
            raise ValidationError(_('Provide a name and an uppercase reason code without surrounding spaces.'))

    def write(self, vals):
        if set(vals) - {'active'} and self.env['gt.smc.consumption.line'].sudo().search_count([
                ('wastage_reason_id', 'in', self.ids)], limit=1):
            raise UserError(_('Archive used reasons and create a new code to preserve their meaning.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _check_used(self):
        if self.env['gt.smc.consumption.line'].sudo().search_count([('wastage_reason_id', 'in', self.ids)], limit=1):
            raise UserError(_('Archive referenced wastage reasons to preserve consumption history.'))

    @api.model
    def action_add_examples(self):
        self.check_access('create')
        existing = set(self.with_context(active_test=False).search([
            ('company_id', '=', self.env.company.id)]).mapped('code'))
        examples = [('BREAK', 'Material breakage'), ('HANDLING', 'Handling damage'), ('CUT', 'Cutting loss'),
                    ('INSTALL', 'Installation damage'), ('WEATHER', 'Weather damage'), ('EXPIRED', 'Expired material'),
                    ('CONTAMINATION', 'Contamination'), ('OTHER', 'Other')]
        self.create([dict(code=code, name=name, company_id=self.env.company.id)
                     for code, name in examples if code not in existing])
        return {'type': 'ir.actions.client', 'tag': 'reload'}
