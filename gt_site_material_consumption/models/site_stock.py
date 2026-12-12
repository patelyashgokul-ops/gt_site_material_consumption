from odoo import fields, models


class SiteStock(models.Model):
    _name = 'gt.smc.site.stock'
    _description = 'Site Physical Inventory'
    _auto = False
    _rec_name = 'product_id'

    site_id = fields.Many2one('gt.smc.site', readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    location_id = fields.Many2one('stock.location', readonly=True)
    product_id = fields.Many2one('product.product', readonly=True)
    product_uom_id = fields.Many2one('uom.uom', readonly=True)
    lot_id = fields.Many2one('stock.lot', readonly=True, groups='stock.group_stock_user')
    lot_name = fields.Char(readonly=True)
    quantity = fields.Float(digits=0, min_display_digits='Product Unit', readonly=True)
    reserved_quantity = fields.Float(digits=0, min_display_digits='Product Unit', readonly=True)
    available_quantity = fields.Float(digits=0, min_display_digits='Product Unit', readonly=True)

    def init(self):
        self.env.cr.execute('''CREATE OR REPLACE VIEW gt_smc_site_stock AS
            SELECT q.id, s.id AS site_id, q.company_id, q.location_id,
                   q.product_id, t.uom_id AS product_uom_id, q.lot_id,
                   q.quantity, q.reserved_quantity,
                   q.quantity - q.reserved_quantity AS available_quantity,
                   lot.name AS lot_name
            FROM stock_quant q JOIN gt_smc_site s ON s.location_id = q.location_id AND s.company_id = q.company_id
            JOIN product_product p ON p.id = q.product_id
            JOIN product_template t ON t.id = p.product_tmpl_id
            LEFT JOIN stock_lot lot ON lot.id = q.lot_id
        ''')

