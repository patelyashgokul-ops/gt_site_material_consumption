"""Real separate-transaction races; run only on the runner-owned isolated DB."""
import json
from pathlib import Path
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT.parents[1]/'odoo-20.0'
sys.path.insert(0,str(SOURCE))
import odoo
from odoo import api, fields
from odoo.tools import config
name=json.loads((ROOT/'.test/database.json').read_text())['database']
assert name.startswith('gt_smc_p1_')
config.parse_config(['-c',str(ROOT/'.test/odoo-test.conf'),'-d',name,'--no-http','--data-dir='+str(ROOT/'.test/odoo-data')])
registry=odoo.registry(name)
P='gt_site_material_consumption.'
with registry.cursor() as cr:
    env=api.Environment(cr,1,{})
    company=env.company
    stamp=datetime.now().strftime('%H%M%S%f')
    groups=env.ref(P+'group_manager')|env.ref(P+'group_supervisor')
    users=env['res.users'].create([{'name':'SMC Race '+str(i),'login':f'smc_race_{stamp}_{i}','company_id':company.id,'company_ids':[fields.Command.set(company.ids)],'group_ids':[fields.Command.set(groups.ids)]} for i in range(3)])
    warehouse=env['stock.warehouse'].search([('company_id','=',company.id)],limit=1)
    project=env['project.project'].create({'name':'SMC Race '+stamp,'company_id':company.id,'privacy_visibility':'employees'})
    location=env['stock.location'].create({'name':'SMC Race '+stamp,'company_id':company.id,'usage':'internal','location_id':warehouse.view_location_id.id})
    site=env['gt.smc.site'].with_user(users[0]).create({'name':'SMC Race','code':'RACE'+stamp,'company_id':company.id,'project_id':project.id,'warehouse_id':warehouse.id,'location_id':location.id,'manager_id':users[0].id,'supervisor_ids':[fields.Command.set(users[1:].ids)]})
    site.action_activate()
    product=env['product.product'].create({'name':'SMC Race Material','type':'consu','is_storable':True})
    plan=env['gt.smc.plan'].with_user(users[0]).create({'site_id':site.id,'company_id':company.id,'line_ids':[fields.Command.create({'product_id':product.id,'product_uom_id':product.uom_id.id,'planned_qty':10,'budget_unit_rate':2})]})
    plan.action_submit()
    plan_id=plan.id
    user_ids=users.ids
    company_id=company.id
    cr.commit()  # Test setup only; no commits in production business methods.

def race(operation):
    barrier=threading.Barrier(2)
    def worker(uid):
        with registry.cursor() as cr:
            env=api.Environment(cr,uid,{'allowed_company_ids':[company_id]})
            cr.execute("SET LOCAL lock_timeout='15s'")
            plan=env['gt.smc.plan'].browse(plan_id)
            # Establish independent snapshots before either worker mutates.
            state=plan.state
            barrier.wait(timeout=20)
            try:
                if operation=='approve':
                    plan.action_approve()
                else:
                    plan.action_create_revision('Concurrent revision '+str(uid))
                cr.commit()
                return {'user':uid,'snapshot_state':state,'outcome':'committed'}
            except Exception as exc:
                cr.rollback()
                return {'user':uid,'snapshot_state':state,'outcome':'rejected','exception':type(exc).__name__}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(worker,user_ids[1:]))
    assert sum(r['outcome']=='committed' for r in results)==1,results
    return results

results={'database':name,'T46_approval':race('approve'),'T47_revision':race('revision')}
with registry.cursor() as cr:
    env=api.Environment(cr,1,{})
    plan=env['gt.smc.plan'].browse(plan_id)
    assert plan.state=='approved'
    assert env['gt.smc.plan'].search_count([('previous_revision_id','=',plan_id)])==1
    results['current_approved']=env['gt.smc.plan'].search_count([('site_id','=',plan.site_id.id),('state','=','approved')])
    assert results['current_approved']==1
    results['upgrade_snapshot']={'plan_id':plan_id,'name':plan.name,'state':plan.state,'qty':plan.line_ids.planned_qty,'total':plan.total_planned_cost,'audit_count':env['gt.smc.audit'].search_count([('site_id','=',plan.site_id.id)])}
(ROOT/'.test/concurrency_results.json').write_text(json.dumps(results,indent=2))
print(json.dumps(results,indent=2))
