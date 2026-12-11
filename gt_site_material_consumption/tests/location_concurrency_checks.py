"""Site binding versus child-location creation, using real independent transactions."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from datetime import datetime
import json
from odoo import api
root=Path.cwd()
assert env.cr.dbname.startswith('gt_smc_p1_')
registry=env.registry
prior=json.loads((root/'.test/concurrency_results.json').read_text())
with registry.cursor() as cr:
    setup=api.Environment(cr,1,{})
    baseline=setup['gt.smc.plan'].browse(prior['upgrade_snapshot']['plan_id'])
    company_id=baseline.company_id.id
    manager_id=baseline.requested_by.id
    project_id=baseline.project_id.id
    warehouse_id=baseline.site_id.warehouse_id.id
    stamp=datetime.now().strftime('%H%M%S%f')
    location=setup['stock.location'].create({'name':'SMC leaf race '+stamp,'usage':'internal','company_id':company_id,'location_id':baseline.site_id.warehouse_id.view_location_id.id})
    location_id=location.id
    cr.commit()  # Isolated test fixture only.
created=Event()
snapshot_ready=Event()
def bind_site():
    with registry.cursor() as cr:
        local=api.Environment(cr,manager_id,{'allowed_company_ids':[company_id]})
        cr.execute("SET LOCAL lock_timeout='15s'")
        site=local['gt.smc.site'].create({'name':'SMC Leaf Race','code':'LEAF'+stamp,'company_id':company_id,'project_id':project_id,'warehouse_id':warehouse_id,'location_id':location_id,'manager_id':manager_id})
        created.set()
        assert snapshot_ready.wait(15)
        cr.commit()
        return site.id

def add_child():
    assert created.wait(15)
    with registry.cursor() as cr:
        local=api.Environment(cr,1,{})
        cr.execute("SET LOCAL lock_timeout='15s'")
        local['gt.smc.site'].search_count([])  # Establish snapshot before binding commits.
        snapshot_ready.set()
        try:
            child=local['stock.location'].create({'name':'SMC forbidden child','usage':'internal','company_id':company_id,'location_id':location_id})
            cr.commit()
            return {'outcome':'committed','child_id':child.id}
        except Exception as exc:
            cr.rollback()
            return {'outcome':'rejected','exception':type(exc).__name__}
with ThreadPoolExecutor(max_workers=2) as pool:
    binder=pool.submit(bind_site)
    child=pool.submit(add_child)
    site_id=binder.result(timeout=30)
    child_result=child.result(timeout=30)
with registry.cursor() as cr:
    local=api.Environment(cr,1,{})
    children=local['stock.location'].with_context(active_test=False).search([('location_id','=',location_id)])
    result={'database':cr.dbname,'binding':'committed','child_creation':child_result,'children_after_race':len(children)}
    # Remove only the test-owned draft site and empty location fixture.
    local['gt.smc.site'].browse(site_id).with_user(manager_id).with_context(allowed_company_ids=[company_id]).unlink()
    children.unlink()
    local['stock.location'].browse(location_id).unlink()
    cr.commit()
(root/'.test/location_concurrency_results.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
assert child_result['outcome']=='rejected' and result['children_after_race']==0,result
