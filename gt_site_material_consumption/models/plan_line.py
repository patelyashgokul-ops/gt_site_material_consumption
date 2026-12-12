import math
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from .common import FINANCE


class PlanLine(models.Model):
    _name = 'gt.smc.plan.line'
    _description = 'Site Material Plan Line'
    _check_company_auto = True
    _order = 'id'
    _rec_name = 'product_id'

    plan_id = fields.Many2one('gt.smc.plan', required=True, ondelete='cascade', index=True, check_company=True)
    company_id = fields.Many2one(related='plan_id.company_id', store=True)
    site_id = fields.Many2one(related='plan_id.site_id', store=True, index=True)
    project_id = fields.Many2one(related='plan_id.project_id')
    currency_id = fields.Many2one(related='plan_id.currency_id')
    task_id = fields.Many2one('project.task', check_company=True, ondelete='restrict', domain="[('project_id', '=', project_id)]")
    product_id = fields.Many2one('product.product', required=True, check_company=True, ondelete='restrict', domain="[('is_storable', '=', True), ('type', '=', 'consu'), '|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    product_uom_id = fields.Many2one('uom.uom', required=True, ondelete='restrict')
    planned_qty = fields.Float(required=True, default=1, digits=0, min_display_digits='Product Unit')
    normalized_qty = fields.Float(compute='_compute_values', store=True, digits=0, min_display_digits='Product Unit')
    normalized_uom_id = fields.Many2one('uom.uom', compute='_compute_values', store=True, ondelete='restrict')
    budget_unit_rate = fields.Float(required=True, default=0, digits=0, groups=FINANCE)
    normalized_budget_rate = fields.Float(compute='_compute_values', store=True, digits=0, groups=FINANCE)
    planned_subtotal = fields.Monetary(compute='_compute_values', store=True, groups=FINANCE)
    notes = fields.Text()
    _material_unique = models.UniqueIndex('(plan_id, product_id, COALESCE(task_id, 0))', 'Duplicate product and task combinations are not allowed in a plan.')

    @api.depends('planned_qty', 'budget_unit_rate', 'product_uom_id', 'product_id')
    def _compute_values(self):
        for line in self:
            unit = line.product_id.uom_id
            line.normalized_uom_id = unit
            line.normalized_qty = line.product_uom_id._compute_quantity(line.planned_qty, unit, round=False) if line.product_uom_id and unit else 0
            line.normalized_budget_rate = line.product_uom_id._compute_price(line.budget_unit_rate, unit) if line.product_uom_id and unit else 0
            amount = line.planned_qty * line.budget_unit_rate
            line.planned_subtotal = line.currency_id.round(amount) if line.currency_id and math.isfinite(amount) else 0

    @api.onchange('product_id')
    def _onchange_product(self):
        self.product_uom_id = self.product_id.uom_id

    @api.constrains('plan_id', 'task_id', 'product_id', 'product_uom_id', 'planned_qty', 'budget_unit_rate')
    def _validate_lines(self):
        for line in self:
            product = line.product_id
            if not product or product.type != 'consu' or not product.is_storable or not product.active:
                raise ValidationError(_('Select an active inventory-tracked goods product.'))
            if product.company_id and product.company_id != line.company_id:
                raise ValidationError(_('The product must be shared or belong to the plan company.'))
            if not math.isfinite(line.planned_qty) or line.planned_qty <= 0:
                raise ValidationError(_('Planned quantity must be finite and strictly positive.'))
            if not math.isfinite(line.budget_unit_rate) or line.budget_unit_rate < 0 or not math.isfinite(line.planned_qty * line.budget_unit_rate):
                raise ValidationError(_('Budget rate and subtotal must be finite and nonnegative.'))
            if (not line.product_uom_id or not line.product_uom_id.active
                    or not math.isfinite(line.product_uom_id.factor) or line.product_uom_id.factor <= 0
                    or not math.isfinite(product.uom_id.factor) or product.uom_id.factor <= 0
                    or not line.product_uom_id._has_common_reference(product.uom_id)):
                raise ValidationError(_('The unit of measure must have a finite positive conversion and share the product inventory reference unit.'))
            normalized = line.product_uom_id._compute_quantity(line.planned_qty, product.uom_id, round=False)
            if not math.isfinite(normalized) or normalized <= 0 or not math.isfinite(line.product_uom_id._compute_price(line.budget_unit_rate, product.uom_id)):
                raise ValidationError(_('Normalized quantity and rate must be finite.'))
            if line.task_id and line.task_id.project_id != line.site_id.project_id:
                raise ValidationError(_('The task must belong to the site project.'))

    @api.model
    def _check_numbers(self, vals):
        for key, positive in (('planned_qty', True), ('budget_unit_rate', False)):
            if key in vals:
                value = float(vals[key] or 0)
                if not math.isfinite(value) or value < 0 or (positive and value == 0):
                    raise ValidationError(_('Planned quantity must be positive and budget rate nonnegative; both must be finite.'))

    @api.model_create_multi
    def create(self, vals_list):
        calculated = {'company_id', 'site_id', 'project_id', 'currency_id', 'normalized_qty', 'normalized_uom_id', 'normalized_budget_rate', 'planned_subtotal'}
        if any('default_' + key in self.env.context for key in calculated):
            raise UserError(_('Calculated line fields cannot be supplied through context.'))
        vals_list = [dict(v, plan_id=v.get('plan_id') or self.env.context.get('default_plan_id')) for v in vals_list]
        if any({'company_id', 'site_id', 'project_id', 'currency_id', 'normalized_qty', 'normalized_uom_id', 'normalized_budget_rate', 'planned_subtotal'} & v.keys() for v in vals_list):
            raise UserError(_('Calculated line fields cannot be supplied directly.'))
        for vals in vals_list:
            self._check_numbers(vals)
        with self.env.cr.savepoint():
            plans = self.env['gt.smc.plan'].browse([v.get('plan_id') for v in vals_list if v.get('plan_id')])
            plans._editable()
            lines = super().create(vals_list)
            lines._validate_lines()
        return lines

    def write(self, vals):
        self._check_numbers(vals)
        if {'plan_id', 'company_id', 'site_id', 'project_id', 'currency_id', 'normalized_qty', 'normalized_uom_id', 'normalized_budget_rate', 'planned_subtotal'} & vals.keys():
            raise UserError(_('Line ownership and calculated fields cannot be changed directly.'))
        with self.env.cr.savepoint():
            self.check_access('write')
            self.plan_id._editable()
            result = super().write(vals)
            self._validate_lines()
        return result

    def unlink(self):
        self.check_access('unlink')
        self.plan_id._editable()
        return super().unlink()

    def _revision_values(self):
        return {key: self[key].id if self._fields[key].type == 'many2one' else self[key] for key in ('task_id', 'product_id', 'product_uom_id', 'planned_qty', 'budget_unit_rate', 'notes')}
