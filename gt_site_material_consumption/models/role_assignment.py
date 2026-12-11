from odoo import _, fields, models
from odoo.exceptions import AccessError, UserError
from .common import PREFIX


class RoleAssignment(models.TransientModel):
    _name = 'gt.smc.role.assignment'
    _description = 'Site Material Role Administration'

    user_id = fields.Many2one('res.users', required=True, domain=[('share', '=', False)])
    role_ids = fields.Many2many('res.groups', domain=lambda s: [('id', 'in', s._allowed_roles().ids)])

    def _allowed_roles(self):
        return self.env['res.groups'].browse([self.env.ref(PREFIX+'group_'+role).id for role in ('engineer','supervisor','storekeeper','manager','controller','admin')])

    def action_apply(self):
        self.ensure_one()
        if not self.env.user.has_group(PREFIX+'group_admin'):
            raise AccessError(_('Only Site Material Administrators can administer these roles.'))
        self.check_access('read')
        user = self.user_id
        user.check_access('read')
        # Narrow elevation: only the module's own groups, on an internal user
        # entirely within the administrator's enabled company scope.
        if user.share or not user.active or set(user.company_ids.ids) - set(self.env.companies.ids):
            raise AccessError(_('Choose an active internal user within your enabled companies.'))
        allowed = self._allowed_roles()
        if self.role_ids - allowed:
            raise AccessError(_('Only Site Material roles can be assigned here.'))
        if user == self.env.user and self.env.ref(PREFIX+'group_admin') not in self.role_ids:
            raise UserError(_('Administrators cannot remove their own administrator role here.'))
        managed = allowed | self.env.ref(PREFIX+'group_user')
        desired = self.role_ids
        if desired:
            desired |= self.env.ref(PREFIX+'group_user')
        commands = [fields.Command.unlink(g.id) for g in managed - desired]
        commands += [fields.Command.link(g.id) for g in desired]
        with self.env.cr.savepoint():
            user.sudo().write({'group_ids': commands})
            sites = self.env['gt.smc.site'].sudo().with_context(active_test=False).search(['|','|','|',('manager_id','=',user.id),('engineer_ids','in',[user.id]),('supervisor_ids','in',[user.id]),('storekeeper_ids','in',[user.id])])
            sites._validate_configuration()
        return {'type': 'ir.actions.act_window_close'}
