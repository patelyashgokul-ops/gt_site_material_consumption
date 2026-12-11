"""Backend Form helper verifies real view-driven create and onchange flows."""
from pathlib import Path
from datetime import datetime
import json
from odoo.tests import Form
assert env.cr.dbname.startswith('gt_smc_p1_')
root=Path.cwd()
prior=json.loads((root/'.test/concurrency_results.json').read_text())
baseline=env['gt.smc.plan'].browse(prior['upgrade_snapshot']['plan_id'])
manager=baseline.requested_by
company=baseline.company_id
warehouse=baseline.site_id.warehouse_id
location=env['stock.location'].create({'name':'SMC Form fixture','usage':'internal','company_id':company.id,'location_id':warehouse.view_location_id.id})
context={'allowed_company_ids':company.ids,'lang':'en_US'}
site_form=Form(env['gt.smc.site'].with_user(manager).with_context(**context))
site_form.name='SMC Form Verification'
site_form.code='FORM'+datetime.now().strftime('%H%M%S%f')
site_form.project_id=baseline.project_id
site_form.warehouse_id=warehouse
site_form.location_id=location
site_form.manager_id=manager
site=site_form.save()
site.action_activate()
product=baseline.line_ids[:1].product_id
plan_form=Form(env['gt.smc.plan'].with_user(manager).with_context(**context))
plan_form.site_id=site
with plan_form.line_ids.new() as line:
    line.product_id=product
    line.planned_qty=2.5
    line.budget_unit_rate=7.25
plan=plan_form.save()
assert plan.line_ids.product_uom_id==product.uom_id
assert plan.total_planned_cost==company.currency_id.round(2.5*7.25)
plan.action_submit()
assert plan.state=='submitted' and plan.submitted_by==manager
result={'backend_form':'passed','site_create_activate':'passed','plan_create_onchange_currency_submit':'passed','visual_rendering':'not observed'}
(root/'.test/backend_form_results.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
env.cr.rollback()
env.invalidate_all()
exec((root/'tests/upgrade_checks.py').read_text(encoding='utf-8-sig'))
