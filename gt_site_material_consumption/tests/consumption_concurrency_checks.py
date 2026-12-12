"""Execute through Odoo shell against the isolated runner database only."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from odoo import api, fields

assert env.cr.dbname.startswith('gt_smc_p1_')
registry = env.registry
stamp = datetime.now().strftime('%H%M%S%f')
prefix = 'gt_site_material_consumption.'
with registry.cursor() as cr:
    setup = api.Environment(cr, 1, {})
    company = setup.company
    warehouse = setup['stock.warehouse'].search([('company_id', '=', company.id)], limit=1)
    warehouse.int_type_id.active = True
    groups = setup.ref(prefix+'group_admin') | setup.ref(prefix+'group_supervisor') | setup.ref(prefix+'group_storekeeper') | setup.ref('stock.group_stock_user')
    users = setup['res.users'].with_context(no_reset_password=True).create([
        {'name': 'Issue race '+str(i), 'login': 'smc_use_race_'+stamp+'_'+str(i),
         'company_id': company.id, 'company_ids': [fields.Command.set(company.ids)],
         'group_ids': [fields.Command.set(groups.ids)]} for i in range(2)])
    location = setup['stock.location'].create({'name': 'Issue race '+stamp, 'company_id': company.id,
        'usage': 'internal', 'location_id': warehouse.view_location_id.id})
    project = setup['project.project'].create({'name': 'Issue race '+stamp, 'company_id': company.id, 'privacy_visibility': 'employees'})
    site = setup['gt.smc.site'].with_user(users[0]).create({'name': 'Issue race', 'code': 'USE-RACE'+stamp,
        'company_id': company.id, 'project_id': project.id, 'warehouse_id': warehouse.id,
        'location_id': location.id, 'manager_id': users[0].id,
        'supervisor_ids': [fields.Command.set(users[1].ids)], 'storekeeper_ids': [fields.Command.set(users.ids)],
        'source_location_id': warehouse.lot_stock_id.id, 'issue_picking_type_id': warehouse.int_type_id.id})
    site.action_activate()
    product = setup['product.product'].create({'name': 'Issue race material '+stamp, 'type': 'consu', 'is_storable': True})
    receipt = setup['stock.picking'].create({'picking_type_id': warehouse.in_type_id.id,
        'location_id': setup.ref('stock.stock_location_suppliers').id, 'location_dest_id': warehouse.lot_stock_id.id,
        'move_ids': [fields.Command.create({'product_id': product.id, 'uom_id': product.uom_id.id,
            'product_uom_qty': 2000, 'location_id': setup.ref('stock.stock_location_suppliers').id,
            'location_dest_id': warehouse.lot_stock_id.id})]})
    receipt.action_confirm()
    receipt.move_ids.quantity = 2000
    receipt.move_ids.picked = True
    receipt.button_validate()
    plan = setup['gt.smc.plan'].with_user(users[0]).create({'site_id': site.id, 'company_id': company.id,
        'line_ids': [fields.Command.create({'product_id': product.id, 'product_uom_id': product.uom_id.id, 'planned_qty': 100})]})
    plan.action_submit()
    plan.with_user(users[1]).action_approve()
    issue = setup['gt.smc.issue'].with_user(users[0]).create({'site_id': site.id, 'company_id': company.id, 'plan_id': plan.id,
        'line_ids': [fields.Command.create({'plan_line_id': plan.line_ids.id, 'product_id': product.id,
            'product_uom_id': product.uom_id.id, 'requested_qty': 500})]})
    issue.action_submit()
    issue.with_user(users[1]).action_approve()

