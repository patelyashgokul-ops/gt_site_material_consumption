from odoo import _, api, fields, models
from odoo.exceptions import AccessError
from .common import FINANCE


class Audit(models.Model):
    _name = 'gt.smc.audit'
    _description = 'Site Material Approval History'
    _order = 'event_datetime desc, id desc'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, index=True, ondelete='restrict')
    site_id = fields.Many2one('gt.smc.site', required=True, index=True, ondelete='restrict', check_company=True)
    plan_id = fields.Many2one('gt.smc.plan', index=True, ondelete='restrict', check_company=True)
    event_type = fields.Selection([(s, s.replace('_', ' ').title()) for s in (
        'site_activated', 'site_closed', 'plan_submitted', 'plan_approved', 'plan_rejected',
        'plan_cancelled', 'revision_created', 'plan_superseded')], required=True)
    previous_state = fields.Char()
    new_state = fields.Char()
    user_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    event_datetime = fields.Datetime(required=True)
    reason = fields.Text(groups=FINANCE)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Audit events are generated only by business actions.'))

    def write(self, vals):
        raise AccessError(_('Audit history is immutable.'))

    def unlink(self):
        raise AccessError(_('Audit history is immutable.'))

    @api.model
    def _log(self, site, event, old, new, plan=None, reason=None):
        # Private helper; business actions authorize and lock before calling it.
        site.check_access('read')
        if site.company_id not in self.env.companies:
            raise AccessError(_('The site company must be enabled.'))
        return super(Audit, self.sudo()).create({
            'company_id': site.company_id.id, 'site_id': site.id,
            'plan_id': plan.id if plan else False, 'event_type': event,
            'previous_state': old, 'new_state': new, 'user_id': self.env.uid,
            'event_datetime': fields.Datetime.now(), 'reason': reason,
        })
