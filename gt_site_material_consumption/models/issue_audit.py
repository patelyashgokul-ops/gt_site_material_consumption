from odoo import api, fields, models
from .audit import Audit


class IssueAudit(models.Model):
    _inherit = 'gt.smc.audit'

    issue_id = fields.Many2one('gt.smc.issue', index=True, check_company=True, ondelete='restrict')
    issue_line_id = fields.Many2one('gt.smc.issue.line', check_company=True, ondelete='restrict')
    picking_id = fields.Many2one('stock.picking', check_company=True, ondelete='restrict')
    event_type = fields.Selection(selection_add=[(s, s.replace('_', ' ').title()) for s in (
        'issue_submitted', 'issue_approved', 'issue_rejected', 'issue_draft', 'unplanned_approved',
        'transfer_created', 'transfer_linked', 'transfer_completed', 'transfer_partial', 'transfer_progress',
        'backorder_created', 'transfer_cancelled', 'issue_cancelled', 'issue_closed_partial', 'transfer_delivered')],
        ondelete={s: 'cascade' for s in ('issue_submitted', 'issue_approved', 'issue_rejected', 'issue_draft', 'unplanned_approved',
        'transfer_created', 'transfer_linked', 'transfer_completed', 'transfer_partial', 'transfer_progress',
        'backorder_created', 'transfer_cancelled', 'issue_cancelled', 'issue_closed_partial', 'transfer_delivered')})

    @api.model
    def _log_issue(self, issue, event, old, reason=None, picking=None):
        issue.check_access('read')
        return super(Audit, self.sudo()).create({
            'company_id': issue.company_id.id, 'site_id': issue.site_id.id, 'plan_id': issue.plan_id.id,
            'issue_id': issue.id, 'picking_id': picking.id if picking else False,
            'event_type': event, 'previous_state': old, 'new_state': issue.state,
            'user_id': self.env.uid, 'event_datetime': fields.Datetime.now(), 'reason': reason,
        })
