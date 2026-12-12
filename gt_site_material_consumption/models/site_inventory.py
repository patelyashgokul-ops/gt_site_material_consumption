from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from .common import lock_sites, lock_locations


class SiteInventory(models.Model):
    _inherit = 'gt.smc.site'

    issue_picking_type_id = fields.Many2one('stock.picking.type', check_company=True, ondelete='restrict', domain="[('code', '=', 'internal'), ('warehouse_id', '=', warehouse_id), ('company_id', '=', company_id)]")
    source_location_id = fields.Many2one('stock.location', check_company=True, ondelete='restrict', domain="[('usage', '=', 'internal'), ('company_id', '=', company_id)]")
    allow_unplanned_issue = fields.Boolean(default=False)
    inventory_notes = fields.Text()
    issue_ids = fields.One2many('gt.smc.issue', 'site_id', readonly=True)
    reconciliation_warning = fields.Boolean(compute='_compute_reconciliation')

    def _compute_reconciliation(self):
        locations = self.mapped('location_id')
        groups = self.env['stock.move'].sudo()._read_group([
            ('state', '=', 'done'), ('gt_smc_issue_line_id', '=', False), ('gt_smc_consumption_line_id', '=', False),
            ('gt_smc_return_line_id', '=', False), ('gt_smc_adjustment_line_id', '=', False),
            '|', ('location_id', 'in', locations.ids), ('location_dest_id', 'in', locations.ids),
        ], ['location_id', 'location_dest_id'], ['__count'])
        affected = {loc.id for source, dest, count in groups for loc in (source, dest) if count}
        for site in self:
            site.reconciliation_warning = site.location_id.id in affected

    @api.constrains('issue_picking_type_id', 'source_location_id', 'warehouse_id', 'location_id')
    def _check_inventory_optional(self):
        self.filtered(lambda s: s.issue_picking_type_id and s.source_location_id)._validate_issue_configuration()

    def _validate_configuration(self):
        # Binding a new site and selecting a source both advance shared
        # ancestor row versions. Under REPEATABLE READ a racing transaction
        # must retry instead of accepting an obsolete hierarchy snapshot.
        paths = self.mapped('location_id') | self.mapped('source_location_id')
        ancestors = set()
        for loc in paths:
            ancestors.update(int(part) for part in (loc.parent_path or '').split('/') if part)
        lock_locations(self.env['stock.location'].sudo().browse(sorted(ancestors)))
        result = super()._validate_configuration()
        sites = self.sudo().with_context(active_test=False)
        if ancestors and sites.search_count([('source_location_id', 'in', list(ancestors)),
                                             ('source_location_id', 'parent_of', self.location_id.ids)], limit=1):
            raise ValidationError(_('A construction site location cannot be inside any configured issue source subtree.'))
        return result

    def _validate_issue_configuration(self):
        for site in self:
            op, source = site.issue_picking_type_id, site.source_location_id
            if not op or not source:
                raise ValidationError(_('Complete the site internal operation type and safe source location.'))
            if not op.active or op.code != 'internal' or op.warehouse_id != site.warehouse_id or op.company_id != site.company_id:
                raise ValidationError(_('Use an active internal operation type from the site warehouse and company.'))
            if (not source.active or source.usage != 'internal' or source.company_id != site.company_id
                    or not source._child_of(site.warehouse_id.view_location_id) or source == site.location_id):
                raise ValidationError(_('The source must be a different company-specific internal location within the warehouse.'))
            if self.sudo().with_context(active_test=False).search_count([('location_id', 'child_of', source.id)]):
                raise ValidationError(_('The source reservation subtree must exclude every construction site location.'))
            site._validate_configuration()
            if self.env['stock.rule'].sudo().search_count([
                    ('action', 'in', ['push', 'pull_push']), ('location_src_id', '=', site.location_id.id)]):
                raise ValidationError(_('Chained push transfers from the site are unsupported; configure a direct internal transfer.'))

    def action_activate(self):
        self._validate_issue_configuration()
        return super().action_activate()

    def write(self, vals):
        if {'source_location_id', 'issue_picking_type_id'} & vals.keys():
            lock_sites(self)
            if self.sudo().mapped('issue_ids'):
                raise UserError(_('Inventory configuration is frozen once issue history exists.'))
        return super().write(vals)

    def _check_closure(self):
        if self.env['gt.smc.issue'].sudo().search_count([
                ('site_id', 'in', self.ids), ('state', 'not in', ['issued', 'closed_partial', 'rejected', 'cancelled'])]):
            raise UserError(_('Resolve pending material issues before closing the site.'))
        if self.env['stock.picking'].sudo().search_count([
                ('gt_smc_issue_id.site_id', 'in', self.ids), ('state', 'not in', ['done', 'cancel'])]):
            raise UserError(_('Complete or cancel all site issue transfers before closing.'))
        return super()._check_closure()

    def action_site_stock(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Site Physical Stock'),
                'res_model': 'gt.smc.site.stock', 'view_mode': 'list',
                'domain': [('site_id', '=', self.id), ('company_id', '=', self.company_id.id)],
                'context': {'create': False, 'edit': False}}
