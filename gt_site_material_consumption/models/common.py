from odoo.exceptions import AccessError

PREFIX = 'gt_site_material_consumption.'
FINANCE = PREFIX + 'group_manager,' + PREFIX + 'group_controller,' + PREFIX + 'group_admin'


def require_manager(env):
    if not (env.user.has_group(PREFIX + 'group_manager') or
            env.user.has_group(PREFIX + 'group_admin')):
        raise AccessError(env._('Only a Site Material manager or administrator may perform this action.'))


def lock_sites(sites):
    sites.check_access('read')
    if set(sites.company_id.ids) - set(sites.env.companies.ids):
        raise AccessError(sites.env._('The site company must be enabled.'))
    sites.flush_recordset()
    if sites:
        sites.env.cr.execute('SELECT id FROM gt_smc_site WHERE id IN %s ORDER BY id FOR UPDATE',
                             [tuple(sites.ids)])
        # Advance the MVCC row version: Odoo uses REPEATABLE READ, so a mere
        # FOR UPDATE lock can leave a waiting editor with a stale plan snapshot.
        sites.env.cr.execute('UPDATE gt_smc_site SET write_date = write_date WHERE id IN %s',
                             [tuple(sites.ids)])
        sites.invalidate_recordset()


def lock_locations(locations):
    """Serialize location hierarchy changes against site binding under MVCC."""
    if not locations:
        return
    locations.flush_recordset()
    locations.env.cr.execute(
        'SELECT id FROM stock_location WHERE id IN %s ORDER BY id FOR UPDATE',
        [tuple(locations.ids)],
    )
    locations.env.cr.execute(
        'UPDATE stock_location SET write_date = write_date WHERE id IN %s',
        [tuple(locations.ids)],
    )
    locations.invalidate_recordset()
