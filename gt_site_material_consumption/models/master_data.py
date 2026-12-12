from odoo import _, api, models
from odoo.exceptions import UserError
from .common import lock_locations


class StockLocation(models.Model):
    _inherit = 'stock.location'

    def _smc_check_change(self, parent_ids=()):
        # Read-only integrity lookup scoped to the affected hierarchy. Hidden
        # sites must still prevent a stock administrator from breaking a leaf.
        domain = []
        if self:
            domain = [('location_id', 'child_of', self.ids)]
        if parent_ids:
            parent_domain = [('location_id', 'in', list(parent_ids))]
            domain = ['|'] + domain + parent_domain if domain else parent_domain
        if domain and self.env['gt.smc.site'].sudo().with_context(active_test=False).search_count(domain):
            raise UserError(_('Site stock locations must remain dedicated leaves and their assigned hierarchies cannot change.'))

    @api.model_create_multi
    def create(self, vals_list):
        self.check_access('create')
        parents = [v['location_id'] for v in vals_list if v.get('location_id')]
        if parents:
            lock_locations(self.browse(parents))
            self._smc_check_change(parents)
        return super().create(vals_list)

    def write(self, vals):
        if {'location_id', 'company_id', 'usage', 'active'} & vals.keys():
            self.check_access('write')
            parent = self.browse(vals['location_id']) if vals.get('location_id') else self.browse()
            lock_locations(self | parent)
            if self.env['gt.smc.site'].sudo().with_context(active_test=False).search_count([
                    '|', ('consumption_location_id', 'in', self.ids), ('wastage_location_id', 'in', self.ids)]):
                raise UserError(_('Configured consumption destinations must retain their identity.'))
            self._smc_check_change([vals['location_id']] if vals.get('location_id') else [])
            if 'source_location_id' in self.env['gt.smc.site']._fields and self.env['gt.smc.site'].sudo().with_context(active_test=False).search_count([
                    '|', ('source_location_id', 'child_of', self.ids), ('return_location_id', 'child_of', self.ids)]):
                raise UserError(_('Configured issue source hierarchies cannot change.'))
        return super().write(vals)

    def unlink(self):
        self.check_access('unlink')
        lock_locations(self)
        self._smc_check_change()
        return super().unlink()


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    def write(self, vals):
        if {'uom_id', 'company_id', 'type', 'is_storable', 'tracking'} & vals.keys():
            if (any(self.env[model].sudo().search_count([('product_id.product_tmpl_id', 'in', self.ids)], limit=1)
                    for model in ('gt.smc.return.line', 'gt.smc.opening.line', 'gt.smc.reconciliation.line'))
                    or self.env['gt.smc.plan.line'].sudo().search_count([('product_id.product_tmpl_id', 'in', self.ids)])
                    or 'gt.smc.issue.line' in self.env and self.env['gt.smc.issue.line'].sudo().search_count([('product_id.product_tmpl_id', 'in', self.ids)])
                    or self.env['gt.smc.consumption.line'].sudo().search_count([('product_id.product_tmpl_id', 'in', self.ids)])):
                raise UserError(_('Products used in material plans cannot change inventory identity.'))
        return super().write(vals)


class Uom(models.Model):
    _inherit = 'uom.uom'

    def write(self, vals):
        if {'relative_factor', 'relative_uom_id', 'factor'} & vals.keys():
            descendants = self.sudo().search([('id', 'child_of', self.ids)])
            if (self.env['gt.smc.return.line'].sudo().search_count([
                    '|', ('product_uom_id', 'in', descendants.ids), ('normalized_uom_id', 'in', descendants.ids)])
                    or self.env['gt.smc.opening.line'].sudo().search_count([('normalized_uom_id', 'in', descendants.ids)])
                    or self.env['gt.smc.reconciliation.line'].sudo().search_count([('product_uom_id', 'in', descendants.ids)])):
                raise UserError(_('Inventory units in site balance history cannot change conversion factors.'))
            if (self.env['gt.smc.plan.line'].sudo().search_count(['|', ('product_uom_id', 'in', descendants.ids), ('normalized_uom_id', 'in', descendants.ids)])
                    or 'gt.smc.issue.line' in self.env and self.env['gt.smc.issue.line'].sudo().search_count(['|', ('product_uom_id', 'in', descendants.ids), ('normalized_uom_id', 'in', descendants.ids)])
                    or self.env['gt.smc.consumption.line'].sudo().search_count(['|', ('product_uom_id', 'in', descendants.ids), ('normalized_uom_id', 'in', descendants.ids)])):
                raise UserError(_('Units used in material plans cannot change conversion factors.'))
        return super().write(vals)


class Project(models.Model):
    _inherit = 'project.project'

    def write(self, vals):
        if 'company_id' in vals and self.env['gt.smc.site'].sudo().with_context(active_test=False).search_count([('project_id', 'in', self.ids)]):
            raise UserError(_('Projects assigned to sites cannot change company.'))
        return super().write(vals)


class Task(models.Model):
    _inherit = 'project.task'

    def write(self, vals):
        if {'project_id', 'company_id'} & vals.keys() and (self.env['gt.smc.plan.line'].sudo().search_count([('task_id', 'in', self.ids)]) or 'gt.smc.issue.line' in self.env and self.env['gt.smc.issue.line'].sudo().search_count([('task_id', 'in', self.ids)])
                    or self.env['gt.smc.consumption.line'].sudo().search_count([('task_id', 'in', self.ids)])):
            raise UserError(_('Tasks used in material plans cannot change project or company.'))
        return super().write(vals)

class Warehouse(models.Model):
    _inherit = 'stock.warehouse'

    def write(self, vals):
        if {'company_id', 'lot_stock_id', 'view_location_id'} & vals.keys():
            sites = self.env['gt.smc.site'].sudo().with_context(active_test=False)
            if sites.search_count([('warehouse_id', 'in', self.ids)]):
                raise UserError(_('Warehouses assigned to sites cannot change stock configuration or company.'))
            if vals.get('lot_stock_id') and sites.search_count([('location_id', '=', vals['lot_stock_id'])]):
                raise UserError(_('A dedicated site location cannot become general warehouse stock.'))
        return super().write(vals)


class Company(models.Model):
    _inherit = 'res.company'

    def write(self, vals):
        if 'currency_id' in vals and any(c.currency_id.id != vals['currency_id'] for c in self):
            if self.env['gt.smc.plan'].sudo().search_count([('company_id', 'in', self.ids)]):
                raise UserError(_('Companies with material plan history cannot change currency.'))
        return super().write(vals)


class PickingType(models.Model):
    _inherit = 'stock.picking.type'

    def write(self, vals):
        if {'company_id', 'warehouse_id', 'code'} & vals.keys():
            if self.env['gt.smc.site'].sudo().with_context(active_test=False).search_count([
                    '|', '|', ('issue_picking_type_id', 'in', self.ids), ('consumption_picking_type_id', 'in', self.ids),
                    ('return_picking_type_id', 'in', self.ids)]):
                raise UserError(_('Operation types configured for construction sites cannot change company, warehouse or transfer code.'))
        return super().write(vals)
