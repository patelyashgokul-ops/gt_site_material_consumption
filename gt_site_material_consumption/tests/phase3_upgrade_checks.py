"""Verify committed Phase 1/2 data using the original isolated fixture snapshots."""
import json
from pathlib import Path
from odoo.exceptions import UserError

root = Path.cwd()
assert env.cr.dbname.startswith('gt_smc_p1_')
prior = json.loads((root/'.test/previous_issue_result.json').read_text())
assert prior['database'] == env.cr.dbname
for rel in ('tests/phase2_upgrade_checks.py', '.test/recheck_issue_history.py'):
    exec(compile((root/rel).read_text(), rel, 'exec'), {'env': env})
issue = env['gt.smc.issue'].browse(prior['issue_id'])
site = issue.site_id
assert site.read(['name', 'company_id', 'consumption_location_id'])
assert not site.consumption_location_id and not site.wastage_location_id
assert site.require_wastage_evidence and site.require_excess_evidence
try:
    site._validate_consumption()
except UserError:
    pass
else:
    raise AssertionError('Unconfigured site must reject consumption')
indexes = ['gt_smc_audit_posted_once', 'stock_move_one_bucket', 'stock_picking_one_installation']
env.cr.execute('SELECT indexname, indexdef FROM pg_indexes WHERE indexname IN %s', [tuple(indexes)])
found = dict(env.cr.fetchall())
assert len(found) == len(indexes) and all('UNIQUE' in d for d in found.values()), found
result = dict(database=env.cr.dbname, site=site.id, issue=issue.id, issued=issue.line_ids.issued_qty,
              historical_stock=json.loads((root/'.test/rechecked_issue_history.json').read_text())['site_stock'],
              plan=json.loads((root/'.test/phase2_upgrade_preservation.json').read_text())['after'],
              stock_account=env['ir.module.module'].search([('name','=','stock_account')]).state,
              legacy_readable=True, unconfigured_blocked=True, indexes=found)
(root/'.test/phase3_upgrade.json').write_text(json.dumps(result, indent=2))
print(result)
