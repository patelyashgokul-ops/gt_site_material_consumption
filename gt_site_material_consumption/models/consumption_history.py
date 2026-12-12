from contextvars import ContextVar

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .audit import Audit
from .consumption_line import clean_defaults
from .consumption import EDITORS

EVENTS = ('consumption_submitted', 'consumption_reviewed', 'excess_detected', 'manager_requested',
          'consumption_approved', 'quantity_approved', 'excess_approved', 'unplanned_consumption_approved',
          'consumption_rejected', 'consumption_draft', 'commitment_released', 'consumption_cancelled',
          'evidence_appended', 'installed_posted', 'wastage_posted', 'consumption_posted')
EVIDENCE = 'gt.smc.consumption.evidence'
_upload = ContextVar('smc_evidence_upload', default=False)


class ConsumptionAudit(models.Model):
    _inherit = 'gt.smc.audit'

    consumption_id = fields.Many2one('gt.smc.consumption', ondelete='restrict', check_company=True, index=True)
    consumption_line_id = fields.Many2one('gt.smc.consumption.line', check_company=True, ondelete='set null')
    stock_move_id = fields.Many2one('stock.move', check_company=True, ondelete='restrict')
    scrap_id = fields.Many2one('stock.move', check_company=True, ondelete='restrict')
    approval_stage = fields.Char()
    quantity_details = fields.Json()
    event_type = fields.Selection(selection_add=[(e, e.replace('_', ' ').title()) for e in EVENTS],
                                  ondelete={e: 'cascade' for e in EVENTS})
    _posted_once = models.UniqueIndex("(consumption_id) WHERE event_type = 'consumption_posted'",
                                       'The consumption was already posted.')

    @api.model
    def _log_consumption(self, doc, event, old, reason, line, move, data):
        doc.check_access('read')
        return super(Audit, clean_defaults(self.sudo())).create(dict(
            company_id=doc.company_id.id, site_id=doc.site_id.id, plan_id=doc.plan_id.id,
            consumption_id=doc.id, consumption_line_id=line.id if line else False,
            stock_move_id=move.id if move else False, picking_id=move.picking_id.id if move else False,
            scrap_id=move.id if move and move.is_scrap else False, event_type=event,
            previous_state=old, new_state=doc.state, user_id=self.env.uid, event_datetime=fields.Datetime.now(),
            reason=reason, approval_stage=old, quantity_details=data or {}))


class Evidence(models.Model):
    _name = EVIDENCE
    _description = 'Consumption Evidence'
    _rec_name = 'filename'

    consumption_id = fields.Many2one('gt.smc.consumption', required=True, ondelete='restrict', index=True)
    site_id = fields.Many2one(related='consumption_id.site_id', store=True, index=True)
    company_id = fields.Many2one(related='consumption_id.company_id', store=True)
    evidence_type = fields.Selection([('installation', 'Installation photo'), ('wastage', 'Wastage photo'),
        ('measurement', 'Site measurement'), ('inspection', 'Supervisor inspection'),
        ('excess', 'Excess justification'), ('document', 'Supporting document'), ('other', 'Other')], required=True)
    filename = fields.Char(required=True)
    file = fields.Binary(required=True, attachment=True, copy=False)
    description = fields.Text()
    uploaded_by = fields.Many2one(related='create_uid')
    uploaded_at = fields.Datetime(related='create_date')

    @api.model_create_multi
    def create(self, vals_list):
        with self.env.cr.savepoint():
            for vals in vals_list:
                if set(vals) - {'consumption_id', 'evidence_type', 'file', 'filename', 'description'} or not vals.get('consumption_id'):
                    raise AccessError(_('Upload a new file directly to a consumption entry.'))
            docs = self.env['gt.smc.consumption'].browse([v['consumption_id'] for v in vals_list])
            docs._lock()
            docs._authorize(EDITORS, own=True)
            docs._expect('draft', 'submitted', 'pending_manager')
            docs.site_id._ensure_operational()
            token = _upload.set(True)
            try:
                records = super(Evidence, clean_defaults(self)).create(vals_list)
            finally:
                _upload.reset(token)
            records._verify_files()
            for record in records:
                record.consumption_id._event('evidence_appended', data={'evidence': record.id, 'type': record.evidence_type})
            return records

    def _verify_files(self):
        if not self:
            return
        files = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', EVIDENCE), ('res_field', '=', 'file'), ('res_id', 'in', self.ids)])
        by_id = {r.id: r.company_id.id for r in self}
        if (len(files) != len(self) or set(files.mapped('res_id')) != set(self.ids)
                or any(f.public or f.access_token or f.type != 'binary' or not f.file_size
                       or f.company_id.id != by_id[f.res_id] for f in files)):
            raise UserError(_('A private, nonempty evidence file is required for each upload.'))

    def write(self, vals):
        raise AccessError(_('Evidence is append-only.'))

    def unlink(self):
        raise AccessError(_('Evidence history cannot be deleted.'))


class EvidenceAttachment(models.Model):
    _inherit = 'ir.attachment'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('res_model', self.env.context.get('default_res_model')) == EVIDENCE:
                if not _upload.get() or vals.get('res_field') != 'file':
                    raise AccessError(_('Use the consumption evidence upload.'))
                doc = self.env[EVIDENCE].sudo().browse(vals['res_id']).consumption_id
                vals.update(company_id=doc.company_id.id, public=False, access_token=False)
        return super().create(vals_list)

    def _guard_evidence(self):
        if any(a.res_model == EVIDENCE for a in self.sudo()):
            raise AccessError(_('Consumption evidence cannot be replaced, shared or deleted.'))

    def write(self, vals):
        self._guard_evidence()
        if vals.get('res_model') == EVIDENCE:
            raise AccessError(_('Existing attachments cannot be linked as consumption evidence.'))
        return super().write(vals)

    def unlink(self):
        self._guard_evidence()
        return super().unlink()

    def generate_access_token(self):
        self._guard_evidence()
        return super().generate_access_token()
