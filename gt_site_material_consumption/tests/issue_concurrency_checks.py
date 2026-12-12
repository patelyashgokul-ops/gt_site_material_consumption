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
    groups = setup.ref(prefix+'group_manager') | setup.ref(prefix+'group_supervisor') | setup.ref(prefix+'group_storekeeper') | setup.ref('stock.group_stock_user')
    users = setup['res.users'].with_context(no_reset_password=True).create([
        {'name': 'Issue race '+str(i), 'login': 'smc_issue_race_'+stamp+'_'+str(i),
         'company_id': company.id, 'company_ids': [fields.Command.set(company.ids)],
         'group_ids': [fields.Command.set(groups.ids)]} for i in range(2)])
    location = setup['stock.location'].create({'name': 'Issue race '+stamp, 'company_id': company.id,
        'usage': 'internal', 'location_id': warehouse.view_location_id.id})
    project = setup['project.project'].create({'name': 'Issue race '+stamp, 'company_id': company.id, 'privacy_visibility': 'employees'})
    site = setup['gt.smc.site'].with_user(users[0]).create({'name': 'Issue race', 'code': 'ISSUE-RACE'+stamp,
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
        'line_ids': [fields.Command.create({'product_id': product.id, 'product_uom_id': product.uom_id.id, 'planned_qty': 500})]})
    plan.action_submit()
    plan.with_user(users[1]).action_approve()
    issue = setup['gt.smc.issue'].with_user(users[0]).create({'site_id': site.id, 'company_id': company.id, 'plan_id': plan.id,
        'line_ids': [fields.Command.create({'plan_line_id': plan.line_ids.id, 'product_id': product.id,
            'product_uom_id': product.uom_id.id, 'requested_qty': 500})]})
    issue.action_submit()
    issue.with_user(users[1]).action_approve()
    issue_id, uid, company_id, product_id, location_id = issue.id, users[0].id, company.id, product.id, location.id
    cr.commit()  # Isolated test fixtures only.


def race(operation):
    barrier = threading.Barrier(2)
    def worker(number):
        with registry.cursor() as cr:
            local = api.Environment(cr, uid, {'allowed_company_ids': [company_id]})
            cr.execute("SET LOCAL lock_timeout='20s'")
            issue = local['gt.smc.issue'].browse(issue_id)
            initial = issue.state
            barrier.wait(timeout=30)
            try:
                if operation == 'create':
                    issue.action_create_transfer()
                else:
                    issue.picking_ids.filtered(lambda p: p.state != 'cancel').button_validate()
                cr.commit()
                return {'worker': number, 'initial': initial, 'outcome': 'committed'}
            except Exception as exc:
                cr.rollback()
                return {'worker': number, 'initial': initial, 'outcome': 'rejected', 'exception': type(exc).__name__}
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(worker, range(2)))
    assert sum(r['outcome'] == 'committed' for r in result) == 1, result
    return result


results = {'database': env.cr.dbname, 'creation_race': race('create')}
with registry.cursor() as cr:
    local = api.Environment(cr, uid, {'allowed_company_ids': [company_id]})
    issue = local['gt.smc.issue'].browse(issue_id)
    assert len(issue.picking_ids) == 1
    issue.picking_ids.move_ids.picked = True
    cr.commit()
results['completion_race'] = race('complete')
with registry.cursor() as cr:
    local = api.Environment(cr, uid, {'allowed_company_ids': [company_id]})
    issue = local['gt.smc.issue'].browse(issue_id)
    assert issue.state == 'issued'
    assert issue.line_ids.issued_qty == 500
    assert len(issue.picking_ids) == 1
    physical = sum(local['stock.quant'].search([('product_id', '=', product_id), ('location_id', '=', location_id)]).mapped('quantity'))
    assert physical == 500
    audit = local['gt.smc.audit'].search([('issue_id', '=', issue_id)])
    assert len(audit.filtered(lambda a: a.event_type == 'transfer_created')) == 1
    assert len(audit.filtered(lambda a: a.event_type == 'transfer_delivered')) == 1
    results.update({'issue_id': issue_id, 'original_transfers': len(issue.picking_ids), 'gross_issued': issue.line_ids.issued_qty, 'site_stock': physical,
                    'original_creation_events': 1, 'delivery_events': 1})
(Path.cwd()/'.test/issue_concurrency_results.json').write_text(json.dumps(results, indent=2))
print(json.dumps(results, indent=2))
