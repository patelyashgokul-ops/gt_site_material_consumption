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
         'group_ids': [fields.Command.set(groups.ids)]} for i in range(3)])
    location = setup['stock.location'].create({'name': 'Issue race '+stamp, 'company_id': company.id,
        'usage': 'internal', 'location_id': warehouse.view_location_id.id})
    project = setup['project.project'].create({'name': 'Issue race '+stamp, 'company_id': company.id, 'privacy_visibility': 'employees'})
    site = setup['gt.smc.site'].with_user(users[0]).create({'name': 'Issue race', 'code': 'USE-RACE'+stamp,
        'company_id': company.id, 'project_id': project.id, 'warehouse_id': warehouse.id,
        'location_id': location.id, 'manager_id': users[0].id,
        'supervisor_ids': [fields.Command.set(users[1:].ids)], 'storekeeper_ids': [fields.Command.set(users.ids)],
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

    issue.action_create_transfer()
    issue.picking_ids.move_ids.picked = True
    issue.picking_ids.button_validate()
    dest = setup['stock.location'].create(dict(name='Installed', company_id=company.id, usage='inventory'))
    site.write(dict(consumption_location_id=dest.id, wastage_location_id=company.scrap_location_id.id,
                    consumption_picking_type_id=warehouse.int_type_id.id, require_excess_evidence=False,
                    require_wastage_evidence=False))
    reason = setup['gt.smc.wastage.reason'].create(dict(name='Breakage', code='R'+stamp))
    user, reviewer = users[2].id, users[1].id
    base = dict(site_id=site.id, company_id=company.id, plan_id=plan.id, excess_reason='Changed specification')
    item = dict(plan_line_id=plan.line_ids.id, product_id=product.id, product_uom_id=product.uom_id.id)
    loc, prod, wh, site_id = location.id, product.id, warehouse.id, site.id
    reason_id = reason.id
    cr.commit()


def submit(local, qty, waste=0):
    doc = local['gt.smc.consumption'].with_user(user).create(dict(base, line_ids=[fields.Command.create(
        dict(item, installed_qty=qty, wastage_qty=waste, wastage_reason_id=reason_id if waste else False))]))
    doc.action_submit()
    return doc


def race(ids, action):
    from psycopg2.errors import SerializationFailure
    barrier = threading.Barrier(2)

    def worker(doc_id):
        with registry.cursor() as cr:
            local = api.Environment(cr, reviewer, {})
            cr.execute("SET LOCAL lock_timeout='30s'")
            doc = local['gt.smc.consumption'].browse(doc_id)
            state = doc.state
            barrier.wait(timeout=30)
            try:
                getattr(doc, action)()
                cr.commit()
                return [doc_id, state, 'committed']
            except SerializationFailure:
                cr.rollback()
                return [doc_id, state, 'serialization_retry']
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, ids))
    assert sorted(r[2] for r in results) == ['committed', 'serialization_retry'], results
    return results


def balance(local):
    quants = local['stock.quant'].search([('product_id', '=', prod), ('location_id', '=', loc)])
    assert all(q.quantity >= q.reserved_quantity >= 0 for q in quants)
    return sum(quants.mapped('quantity'))


with registry.cursor() as cr:
    local = api.Environment(cr, reviewer, {})
    initial = submit(local, 80)
    initial.with_user(reviewer).action_review()
    initial.action_post()
    ids = [submit(local, 12, 3).id for i in range(2)]
    cr.commit()
report = {'database': env.cr.dbname, 'site': site_id, 'T49': race(ids, 'action_review')}
with registry.cursor() as cr:
    local = api.Environment(cr, reviewer, {})
    docs = local['gt.smc.consumption'].browse(ids)
    winner = docs.filtered(lambda d: d.state == 'approved')
    assert len(winner) == 1 and balance(local) == 420
    loser = docs - winner
    assert loser.state == 'submitted'
    loser.action_review()
    assert loser.state == 'pending_manager' and loser.line_ids.live_breach == 10
    assert winner.line_ids.live_projected == 95
    report['approval_retry'] = [loser.state, loser.line_ids.live_projected]
    posted_id = winner.id
    cr.commit()
report['T71'] = race([posted_id, posted_id], 'action_post')
with registry.cursor() as cr:
    local = api.Environment(cr, reviewer, {})
    posted = local['gt.smc.consumption'].browse(posted_id)
    posted.action_post()
    assert posted.state == 'posted' and balance(local) == 405
    assert len(posted.picking_ids) == len(posted.scrap_ids) == 1
    assert len(posted.line_ids.stock_move_ids) == 2
    assert local['gt.smc.audit'].search_count([('consumption_id','=',posted_id),('event_type','=','consumption_posted')]) == 1
    report['duplicate_retry'] = dict(physical=balance(local), transfers=1, scraps=1, success_events=1)
    ids = [submit(local, 2).id for i in range(2)]
    for doc in local['gt.smc.consumption'].browse(ids):
        doc.action_review()
    warehouse = local['stock.warehouse'].browse(wh)
    pick = local['stock.picking'].create(dict(picking_type_id=warehouse.int_type_id.id,
        location_id=loc, location_dest_id=warehouse.lot_stock_id.id, move_ids=[fields.Command.create(dict(
            location_id=loc, location_dest_id=warehouse.lot_stock_id.id, product_id=prod,
            uom_id=item['product_uom_id'], product_uom_qty=402))]))
    pick.action_confirm()
    pick.action_assign()
    pick.move_ids.picked = True
    pick.button_validate()
    assert balance(local) == 3
    cr.commit()
report['T72'] = race(ids, 'action_post')
with registry.cursor() as cr:
    from odoo.exceptions import UserError
    local = api.Environment(cr, reviewer, {})
    docs = local['gt.smc.consumption'].browse(ids)
    assert sorted(docs.mapped('state')) == ['approved', 'posted']
    loser = docs.filtered(lambda d: d.state == 'approved')
    try:
        loser.action_post()
    except UserError as exc:
        assert 'Insufficient eligible' in str(exc)
    else:
        raise AssertionError('Insufficient-stock retry succeeded')
    assert not loser.picking_ids and not loser.line_ids.stock_move_ids
    assert balance(local) == 1
    totals = loser.line_ids._usage()[loser.line_ids._key()]
    assert totals['installed'] == 94 and totals['wastage'] == 3 and totals['approved'] == 2
    report['stock_retry'] = dict(physical=balance(local), **totals)
(Path.cwd()/'.test/consumption_concurrency.json').write_text(json.dumps(report, indent=2))
print(report)
