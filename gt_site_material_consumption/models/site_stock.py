from odoo import api, fields, models


class SiteStock(models.Model):
    _name = 'gt.smc.site.stock'
    _description = 'Site Physical Inventory'
    _auto = False
    _rec_name = 'product_id'
    # Flush pending ORM updates to the source tables before SQL view queries.
    _depends = {
        'stock.quant': ('company_id', 'location_id', 'product_id', 'lot_id', 'quantity', 'reserved_quantity', 'owner_id', 'package_id'),
        'gt.smc.site': ('location_id', 'company_id'),
        'product.product': ('product_tmpl_id',),
        'product.template': ('uom_id',),
        'stock.lot': ('name',),
    }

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

    @api.depends('lot_name', 'product_id', 'available_quantity')
    def _compute_display_name(self):
        for row in self:
            row.display_name = '%s · %s · %s' % (row.product_id.display_name, row.lot_name or '-', row.available_quantity)

    eligible_quantity = fields.Float(string='Available for Consumption', digits=0,
                                     min_display_digits='Product Unit', readonly=True, aggregator=False)

    def init(self):
        self.env.cr.execute('''CREATE OR REPLACE VIEW gt_smc_site_stock AS
            SELECT q.id, s.id AS site_id, q.company_id, q.location_id,
                   q.product_id, t.uom_id AS product_uom_id, q.lot_id,
                   q.quantity, q.reserved_quantity,
                   q.quantity - q.reserved_quantity AS available_quantity,
                   lot.name AS lot_name,
                   CASE WHEN q.owner_id IS NULL AND q.package_id IS NULL
                        THEN q.quantity - q.reserved_quantity ELSE 0 END AS eligible_quantity
            FROM stock_quant q JOIN gt_smc_site s ON s.location_id = q.location_id AND s.company_id = q.company_id
            JOIN product_product p ON p.id = q.product_id
            JOIN product_template t ON t.id = p.product_tmpl_id
            LEFT JOIN stock_lot lot ON lot.id = q.lot_id
        ''')


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    def write(self, vals):
        result = super().write(vals)
        # SQL view rows share quant IDs. _depends handles flushing, but it
        # cannot refresh rows already read in the current ORM transaction.
        if vals.keys() & set(SiteStock._depends['stock.quant']):
            self.env['gt.smc.site.stock'].browse(self.ids).invalidate_recordset(flush=False)
        return result

