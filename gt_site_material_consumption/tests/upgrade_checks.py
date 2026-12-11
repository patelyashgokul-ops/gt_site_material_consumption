"""Read-only persisted-business-data and index verification after module upgrade."""
from pathlib import Path
import json
ROOT=Path.cwd()
reference=ROOT/'.test/concurrency_initial_baseline.json'
prior=json.loads((reference if reference.exists() else ROOT/'.test/concurrency_results.json').read_text())
assert env.cr.dbname==prior['database'] and env.cr.dbname.startswith('gt_smc_p1_')
snapshot=prior['upgrade_snapshot']
plan=env['gt.smc.plan'].browse(snapshot['plan_id'])
actual={'plan_id':plan.id,'name':plan.name,'state':plan.state,'qty':plan.line_ids.planned_qty,'total':plan.total_planned_cost,'audit_count':env['gt.smc.audit'].search_count([('site_id','=',plan.site_id.id)])}
assert actual==snapshot,(actual,snapshot)
module=env['ir.module.module'].search([('name','=','gt_site_material_consumption')])
assert module.url.startswith('mailto:patelyash.gokul@gmail.com?subject=Schedule%20Demo')
assert 'Site%20Material%20Consumption' in module.url
env.cr.execute("SELECT indexname,indexdef FROM pg_indexes WHERE tablename IN ('gt_smc_plan','gt_smc_plan_line','gt_smc_site') AND indexdef LIKE 'CREATE UNIQUE%' ORDER BY indexname")
indexes=dict(env.cr.fetchall())
assert 'WHERE' in indexes['gt_smc_plan_current_unique'] and 'approved' in indexes['gt_smc_plan_current_unique']
assert 'WHERE' in indexes['gt_smc_plan_open_unique']
assert 'COALESCE' in indexes['gt_smc_plan_line_material_unique']
assert 'gt_smc_plan_revision_unique' in indexes
result={'T50':'passed','database':env.cr.dbname,'before':snapshot,'after':actual,'verified_unique_indexes':indexes}
(ROOT/'.test/upgrade_preservation.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
