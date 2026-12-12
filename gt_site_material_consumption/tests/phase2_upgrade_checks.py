"""Verify a real Phase 1 approval survives the first Phase 2 schema upgrade."""
import json
from pathlib import Path
root = Path.cwd()
prior = json.loads((root/'.test/phase2_legacy_snapshot.json').read_text())
assert env.cr.dbname == prior['database']
snapshot = prior['upgrade_snapshot']
plan = env['gt.smc.plan'].browse(snapshot['plan_id'])
actual = {'plan_id': plan.id, 'name': plan.name, 'state': plan.state,
          'qty': plan.line_ids.planned_qty, 'total': plan.total_planned_cost,
          'audit_count': env['gt.smc.audit'].search_count([('site_id', '=', plan.site_id.id)])}
assert actual == snapshot, (actual, snapshot)
assert plan.site_id.state == 'active'
assert not plan.site_id.source_location_id
assert not plan.site_id.issue_picking_type_id
assert plan.read(['name'])
from odoo.exceptions import ValidationError
try:
    plan.site_id._validate_issue_configuration()
except ValidationError:
    pass
else:
    raise AssertionError('Legacy site must block issue operations until configured')
env.cr.execute("SELECT indexdef FROM pg_indexes WHERE indexname='stock_picking_smc_original_unique'")
index = env.cr.fetchone()
assert index and 'UNIQUE' in index[0]
result = {'database': env.cr.dbname, 'before': snapshot, 'after': actual,
          'legacy_site_readable': True, 'missing_configuration_blocks_issue': True,
          'original_transfer_unique_index': index[0]}
(root/'.test/phase2_upgrade_preservation.json').write_text(json.dumps(result, indent=2))
print(json.dumps(result, indent=2))
