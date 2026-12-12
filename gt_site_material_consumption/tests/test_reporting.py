"""Phase 5 real inventory, report contracts and permission checks."""
from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile
import logging
import os
from pathlib import Path
from time import perf_counter

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged
from odoo.tests.common import HttpCase
from odoo.addons.web.controllers import export

from .common import PREFIX
from . import test_consumption, test_phase4
from ..models.report import PDF_COLUMNS

C = fields.Command.create
_logger = logging.getLogger(__name__)


@tagged('post_install', '-at_install')
class TestReporting(test_consumption.ConsumptionCase, HttpCase):
    request = test_phase4.TestPhase4.request
    approve_return = test_phase4.TestPhase4.approve_return
    correction = test_phase4.TestPhase4.correction
    authorize = test_phase4.TestPhase4.authorize
    reconcile = test_phase4.TestPhase4.reconcile
    complete = test_phase4.TestPhase4.complete
    remove = test_phase4.TestPhase4.remove
    rate = 400
    inventory_unit = 'Bags'
    company_currency = 'base.INR'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.returns = cls.env['gt.smc.return'].with_user(cls.engineer)
        cls.corrections = cls.env['gt.smc.adjustment'].with_user(cls.engineer)
        cls.recs = cls.env['gt.smc.reconciliation'].with_user(cls.controller)
        cls.controller.write({'group_ids': [fields.Command.link(cls.env.ref('base.group_allow_export').id)]})
        cls.engineer.write({'group_ids': [fields.Command.link(cls.env.ref('base.group_allow_export').id)]})

    @classmethod
    def finish_issue(cls, picking):
        cls.project.name = 'Commercial Building Project'
        cls.site.name = 'Site A'
        cls.site.write(dict(return_picking_type_id=cls.warehouse.int_type_id.id,
                            return_location_id=cls.warehouse.lot_stock_id.id,
                            reconciliation_manager_id=cls.controller.id))
        # Receive the independently verified existing balance before completing the issue.
        src = cls.env.ref('stock.stock_location_suppliers')
        dest = cls.site.location_id
        receipt = cls.env['stock.picking'].create(dict(
            picking_type_id=cls.warehouse.in_type_id.id, location_id=src.id, location_dest_id=dest.id,
            move_ids=[C(dict(product_id=cls.product.id, uom_id=cls.unit.id, product_uom_qty=50,
                             location_id=src.id, location_dest_id=dest.id))]))
        receipt.action_confirm()
        receipt.move_ids.quantity = 50
        receipt.move_ids.picked = True
        receipt.button_validate()
        opening = cls.env['gt.smc.opening'].with_user(cls.controller).create(
            dict(site_id=cls.site.id, evidence_ids=test_phase4.proof()))
        opening.action_submit()
        opening.with_user(cls.manager).action_approve()
        cls.complete(cls, picking, 800)
        picking.backorder_ids.action_assign()
        cls.complete(cls, picking.backorder_ids)

    def wizard(self, user=None, **kw):
        return self.env['gt.smc.report.wizard'].with_user(user or self.controller).create(
            dict(dict(company_id=self.a.id, site_id=self.site.id), **kw))

    def test_workflow(self):
        w = self.wizard()
        self.assertEqual(w.currency_id.name, 'INR')
        self.assertEqual(self.physical(), 1250)
        self.assertEqual(w._rows('issue')[0]['completed'], 1200)
        doc = self.review(1050, 30, extra=True)
        self.assertEqual(doc.state, 'pending_manager')
        self.assertEqual(w.manager_review, 1)
        action = w.with_context(smc_card='manager_review').action_view()
        report = w.env[action['res_model']]
        self.assertEqual(report.search(action['domain']).source_id, doc.id)
        doc.with_user(self.manager).action_approve_excess()
        self.assertEqual(w._rows('comparison')[0]['commitment'], 1080)
        self.assertEqual(self.physical(), 1250)
        posted = self.post(doc)
        self.assertEqual(w._rows('finance')[0]['variance_value'], 32000)
        ret = self.approve_return(20)
        ret.action_create_transfer()
        self.complete(ret.picking_ids)
        self.authorize(self.correction(posted, 10)).action_post()
        rec = self.reconcile()
        rec.with_user(self.manager).action_reconcile()
        w.invalidate_recordset()
        row, = w._rows('finance')
        expected = dict(planned=1000, gross_installed=1050, installed_reversal=10, installed=1040,
                        waste=30, consumed=1070, variance=70, variance_percent='7.00%', remaining=-70,
                        excess=70, tolerance=1050, breach=20, commitment=0, projected=1070,
                        budget=400000, installed_value=416000, waste_value=12000, usage_value=428000,
                        variance_value=28000, historical_value=428000)
        for name, value in expected.items():
            self.assertEqual(row[name], value, name)
        self.assertEqual((w.variance_value, w.historical_waste, w.exceptions), (28000, 12000, 0))
        for kind in ('stock', 'snapshot'):
            stock, = w._rows(kind)
            self.assertEqual([stock[k] for k in ('opening', 'issued', 'returned', 'expected', 'physical',
                                                'difference', 'residual')], [50, 1200, 20, 160, 160, 0, 0])
        self.assertEqual(w._rows('waste')[0]['historical_waste'], 12000)
        action = w.action_view()
        records = report.search(action['domain'])
        data = records.with_context(import_compat=False).export_data(['variance_value'])['datas']
        self.assertEqual(data, [[28000]])
        args = ([dict(type='monetary', name='variance_value')], ['Usage variance'], data)
        self.assertIn('28000', export.CSVExport().from_data(*args))
        with patch.object(export, 'request', SimpleNamespace(env=w.env)):
            xlsx = export.ExcelExport().from_data(*args)
        with ZipFile(BytesIO(xlsx)) as workbook:
            self.assertIn(b'28000', workbook.read('xl/worksheets/sheet1.xml'))
        self.assertEqual(report._read_group(action['domain'], ['site_id'], ['__count'])[0][1], 1)
        for view in ('graph', 'pivot', 'search'):
            self.assertIn(view, report.get_view(view_type=view)['arch'])
        with self.assertRaises(UserError):
            self.site.with_user(self.manager).action_close()
        ret = self.approve_return(160)
        ret.action_create_transfer()
        self.complete(ret.picking_ids)
        self.assertEqual(w._rows('snapshot')[0]['physical'], 160)
        self.assertEqual(w._rows('stock')[0]['physical'], 0)
        self.reconcile().with_user(self.manager).action_reconcile()
        self.site.with_user(self.manager).action_close()
        self.assertEqual(w._rows('finance')[0]['variance_value'], 28000)

    def test_security(self):
        for user in (self.manager, self.controller, self.admin, self.engineer, self.supervisor, self.storekeeper):
            w = self.wizard(user)
            self.assertIn('action_view', w.get_view(view_type='form')['arch'])
            self.assertEqual(w.active_sites, 1)
            self.assertEqual(w.action_reset()['context'], {})
        w = self.wizard(self.engineer)
        self.assertNotIn('budget', w._rows('comparison')[0])
        records = w.env['gt.smc.report'].search(w.action_view()['domain'])
        self.assertTrue(records)
        self.assertNotIn('budget', records.fields_get())
        w.report_type = 'finance'
        for fn in (w.action_view, w.action_print, lambda: records.read(['budget']),
                   lambda: records.export_data(['budget']), lambda: records._read_group([], [], ['budget:sum']),
                   lambda: records.create({}), lambda: records.write({'planned': 2}), records.unlink,
                   lambda: w.env['ir.actions.report']._render_qweb_html(PREFIX + 'statement', w.ids),
                   lambda: self.wizard(self.engineer, company_id=self.b.id)._sites(),
                   lambda: self.wizard(self.engineer, site_id=self.new_site(engineer_ids=[]).id)._sites()):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                fn()
        self.assertFalse(records.with_user(self.controller).search([('id', 'in', records.ids)]))

    def test_revision(self):
        self.post(self.review(800))
        plan = self.revision(self.baseline)
        plan.line_ids.write(dict(planned_qty=1200, budget_unit_rate=450))
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        self.baseline = plan
        self.post(self.review(200))
        w = self.wizard()
        row, = w._rows('finance')
        self.assertEqual([row[k] for k in ('historical_value', 'budget', 'usage_value', 'variance_value')],
                         [410000, 540000, 450000, -90000])
        w.mode = 'period'
        with self.assertRaises(UserError):
            w._rows('comparison')
        w = w.with_context(tz='Asia/Kolkata')
        w.date_from = w.date_to = fields.Date.context_today(w)
        self.assertEqual(sum(r['consumed'] for r in w._rows('history')), 1000)
        self.assertFalse(w._includes(fields.Datetime.to_datetime(w.date_from) - timedelta(hours=6)))
        self.assertTrue(w._includes(fields.Datetime.to_datetime(w.date_from) - timedelta(hours=5, minutes=30)))
        self.assertEqual([r['completed'] for r in w._rows('issue')], [800, 400])

    def test_report_contracts(self):
        for user in (self.engineer, self.supervisor, self.storekeeper, self.controller, self.manager, self.admin):
            wizard = self.wizard(user)
            site = self.site.with_user(user)
            self.assertEqual(site.action_analysis()['context']['default_site_id'], self.site.id)
            self.assertEqual(site.reporting_plan_id, self.baseline)
            self.assertEqual(len(wizard._rows('closure')), 1)
            allowed = user in (self.controller, self.manager, self.admin)
            self.assertEqual('budget' in wizard.fields_get(), allowed)
            if allowed:
                self.assertEqual(wizard.fields_get(['budget'])['budget']['currency_field'], 'currency_id')
            graph = wizard.with_context(smc_card='desk', smc_chart=True).action_view()
            self.assertEqual(graph['views'][0], (self.env.ref(PREFIX + 'chart_stage').id, 'graph'))
            for layout in ('comparison', 'desk', 'transfers', 'stock', 'snapshot', 'history'):
                arch = wizard.env['gt.smc.report'].get_view(
                    view_id=self.env.ref(PREFIX + 'analysis_' + layout).id, view_type='list')['arch']
                if not allowed:
                    for field in ('budget', 'rate', 'historical_value', 'usage_value', 'variance_value'):
                        self.assertNotIn('name="%s"' % field, arch)
        form = Form(self.env['gt.smc.report.wizard'].with_user(self.controller))
        form.project_id = self.project
        form.site_id = self.site
        form.task_id = self.task
        form.site_id = self.env['gt.smc.site']
        self.assertFalse(form.task_id)
        form.product_id = self.product
        form.category_id = self.product.categ_id
        self.assertFalse(form.product_id)
        self.assertEqual(form.save().company_id, self.a)

    def test_enabled_companies(self):
        self.b.currency_id = self.env.ref('base.INR') if self.a.currency_id != self.env.ref('base.INR') else self.env.ref('base.USD')
        other = self.new_site(company_id=self.b.id, manager_id=self.admin.id,
                              engineer_ids=[], supervisor_ids=[], storekeeper_ids=[])
        both = self.env['gt.smc.report.wizard'].with_user(self.admin).with_context(
            allowed_company_ids=[self.a.id, self.b.id])
        wizard = both.create(dict(company_id=self.b.id, site_id=other.id))
        self.assertEqual(wizard.currency_id, self.b.currency_id)
        self.assertFalse(wizard.material_rows)
        self.assertFalse(wizard._rows('finance'))
        other.action_activate()
        first = both.create(dict(company_id=self.a.id, site_id=self.site.id, report_type='finance'))
        rows = both.env['gt.smc.report']
        combined = (rows.search(first.action_view()['domain']) |
                    rows.search(wizard.with_context(smc_card='closure').action_view()['domain']))
        self.assertEqual(set(combined.currency_id.mapped('name')), {'INR', 'USD'})
        scope = [('id', 'in', combined.ids)]
        with self.assertRaises(UserError):
            rows._read_group(scope, [], ['budget:sum'])
        self.assertEqual(rows.with_context(allowed_company_ids=[self.a.id]).search(scope).site_id, self.site)
        with self.assertRaises(AccessError):
            wizard.with_context(allowed_company_ids=[self.a.id]).action_view()
        with self.assertRaises(AccessError):
            both.create(dict(company_id=self.a.id, site_id=other.id)).action_view()

    def test_removed_line(self):
        self.post(self.review(100))
        plan = self.revision(self.baseline)
        plan.line_ids.write(dict(task_id=self.task.id))
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        w = self.wizard()
        current = w._rows('finance')
        self.assertEqual(len(current), 2)
        old, = [r for r in current if not r['task_id']]
        self.assertEqual((old['consumed'], old['historical_value'], old['basis']), (100, 40000, 'missing'))
        self.assertNotIn('usage_value', old)
        self.assertTrue(w.coverage)

    def test_unplanned(self):
        self.site.allow_unplanned_issue = True
        vals = self.line(5, task_id=self.task.id, plan_line_id=False, unplanned_reason='Extra works')
        doc = self.review(extra=True, line_ids=[C(vals)])
        doc.with_user(self.manager).action_approve_excess()
        self.post(doc)
        w = self.wizard(task_id=self.task.id)
        row, = w._rows('finance')
        self.assertTrue(row['unplanned'])
        self.assertEqual((row['variance'], row['basis'], row['variance_percent']), (5, 'missing', 'N/A'))
        self.assertNotIn('usage_value', row)
        action = w.action_view()
        records = w.env['gt.smc.report'].search(action['domain'])
        self.assertEqual(records.export_data(['usage_value'])['datas'], [['']])
        self.assertTrue(w.coverage)
        with self.assertRaises(UserError):
            w._rows('stock')

    def test_pdfs(self):
        doc = self.review(1050, 30, extra=True)
        doc.with_user(self.manager).action_approve_excess()
        source = self.post(doc)
        self.authorize(self.correction(source, 10)).action_post()
        ret = self.approve_return(20)
        ret.action_create_transfer()
        self.complete(ret.picking_ids)
        self.reconcile().with_user(self.manager).action_reconcile()
        w = self.wizard()
        for kind in PDF_COLUMNS:
            with self.subTest(statement=kind):
                w.report_type = kind
                action = w.action_print()
                engine = w.env['ir.actions.report']
                html = engine._render_qweb_html(action['report_name'], w.ids)[0]
                self.assertIn(self.product.name.encode(), html)
                self.assertEqual(b'Operational budget-rate' in html, kind == 'finance')
                if kind == 'finance':
                    self.assertIn(b'28,000', html)
                    self.assertIn(b'428,000', html)
                if kind == 'snapshot':
                    self.assertIn(b'160', html)
                if os.getenv('SMC_PDF_EVIDENCE') == '1':
                    self.render_pdf(w, kind)

    def render_pdf(self, wizard, kind):
        start = perf_counter()
        engine = wizard.env['ir.actions.report'].with_context(force_report_rendering=True)
        pdf, fmt = engine._render_qweb_pdf(PREFIX + 'statement', wizard.ids)
        self.assertEqual(fmt, 'pdf')
        self.assertTrue(pdf.startswith(b'%PDF'))
        (Path(__file__).resolve().parents[1] / '.test' / (kind + '.pdf')).write_bytes(pdf)
        _logger.info('Statement %s generated in %.3fs', kind, perf_counter() - start)

    def test_analysis_scale(self):
        units = [self.unit, self.env.ref('uom.product_uom_kgm'), self.env.ref('uom.product_uom_meter')]
        products = self.env['product.product'].create([
            dict(name=f'Site material {i:03}', type='consu', is_storable=True, uom_id=units[i % 3].id)
            for i in range(100)])
        plan = self.revision(self.baseline)
        plan.write({'line_ids': [C(dict(product_id=p.id, product_uom_id=p.uom_id.id,
                                         planned_qty=100, budget_unit_rate=i)) for i, p in enumerate(products)]})
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        w = self.wizard()
        def measure(label, fn):
            start, sql = perf_counter(), self.env.cr.sql_log_count
            value = fn()
            _logger.info('SMC bench %s %.3fs %s SQL', label, perf_counter() - start,
                         self.env.cr.sql_log_count - sql)
            return value
        self.assertEqual(measure('dashboard', lambda: w.material_rows), 101)
        self.assertEqual(len(measure('comparison', lambda: w._rows('comparison'))), 101)
        action = measure('finance-list', lambda: w.with_context(smc_card='finance').action_view())
        report = w.env[action['res_model']]
        self.assertEqual(report._read_group(action['domain'], [], ['budget:sum']), [(895000,)])
        with self.assertRaises(UserError):
            report._read_group(action['domain'], [], ['planned:sum'])
        self.assertEqual(report._read_grouping_sets(action['domain'], [[]], ['budget:sum']), [[(895000,)]])
        zero = report.search(action['domain'] + [('product_id', '=', products[0].id)])
        self.assertEqual((zero.basis, zero.budget), ('available', 0))
        measure('stock', lambda: w._rows('stock'))
        if os.getenv('SMC_PDF_EVIDENCE') == '1':
            self.render_pdf(w, 'multipage')
        w.product_id = products[0]
        self.assertEqual(measure('filter', lambda: w.material_rows), 1)

        # Reuse the inventory catalogue on several sites without duplicating stock.
        for _ in range(4):
            site = self.new_site(reconciliation_manager_id=self.controller.id)
            site.action_activate()
            extra = self.plan(site_id=site.id, line_ids=[
                C(dict(product_id=p.id, product_uom_id=p.uom_id.id, planned_qty=100,
                       budget_unit_rate=i)) for i, p in enumerate(products)])
            extra.action_submit()
            extra.with_user(self.approver).action_approve()
        portfolio = self.wizard(site_id=False, project_id=self.project.id)
        data = measure('five-site-comparison', lambda: portfolio._rows('comparison'))
        self.assertEqual(len(data), 501)
        self.assertEqual(len({r['site_id'] for r in data}), 5)
        self.assertEqual(measure('five-site-dashboard', lambda: portfolio.budget), 2875000)
        self.assertEqual(portfolio.active_sites, 5)


    def test_external_and_reversal(self):
        posted = self.post(self.review(100, 30))
        self.authorize(self.correction(posted, 10, 'wastage')).action_post()
        w = self.wizard()
        waste = w._rows('waste')
        self.assertEqual(len(waste), 2)
        self.assertEqual(waste[0]['reason'], waste[1]['reason'])
        self.assertEqual(sum(r['historical_waste'] for r in waste), 8000)
        self.remove(5)
        reviews = w.env['gt.smc.movement.review']
        scope = [('site_id', '=', self.site.id)]
        self.assertFalse(reviews.search(scope))
        row, = w._rows('exceptions')
        self.assertEqual((row['difference'], row['residual'], row['unresolved']), (-5, -5, 1))
        self.assertFalse(reviews.search(scope))
        self.reconcile()
        review = reviews.search(scope)
        review.write(dict(classification='transfer', explanation='Verified external removal', evidence_ids=test_phase4.proof()))
        review.action_submit()
        review.with_user(self.manager).action_approve()
        row, = w._rows('stock')
        self.assertEqual((row['difference'], row['explained'], row['residual'], row['consumed']), (-5, -5, 0, 120))
        self.assertFalse(w._rows('exceptions'))

    def test_ambiguous(self):
        plan = self.revision(self.baseline)
        plan.write(dict(line_ids=[C(self.line_values(task_id=self.task.id, planned_qty=1200, budget_unit_rate=450))]))
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        w = self.wizard(project_id=self.project.id, warehouse_id=self.warehouse.id, product_id=self.product.id)
        self.assertEqual(len(w._rows('comparison')), 2)
        row, = w._rows('stock')
        self.assertEqual(row['basis'], 'ambiguous')
        self.assertNotIn('unused_value', row)
        self.assertEqual(w.ambiguous, 1)
        w.task_id = self.task
        item, = w._rows('finance')
        self.assertEqual(item['rate'], 450)


    def test_card_routes_and_audit(self):
        from ..models.report import CARDS

        doc = self.review(1050, 30, extra=True)
        w = self.wizard()
        for card in (*CARDS, 'pending_approvals', 'ready_returns', 'exceptions', 'desk'):
            action = w.with_context(smc_card=card).action_view()
            count = w.env[action['res_model']].search_count(action['domain'])
            self.assertEqual(count, w['backlog' if card == 'desk' else card], card)
        for user in (self.engineer, self.supervisor, self.storekeeper, self.manager, self.controller, self.admin):
            audit = self.env['gt.smc.audit'].with_user(user)
            arch = audit.get_view(view_id=self.env.ref(PREFIX + 'audit_analysis_search').id,
                                  view_type='search')['arch']
            for name in ('events', 'usage', 'plan', 'issues', 'returns', 'adjustments', 'group_user', 'group_event'):
                self.assertIn('name="%s"' % name, arch)
            scope = [('site_id', '=', self.site.id), ('consumption_id', '=', doc.id)]
            self.assertTrue(audit._read_group(scope, ['event_type', 'user_id'], ['__count']))
        with self.assertRaises(UserError):
            w.with_context(smc_card=['invalid']).action_view()

    def test_fractional_reporting(self):
        plan = self.revision(self.baseline)
        plan.line_ids.write(dict(planned_qty=3, budget_unit_rate=12.35))
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        self.baseline = plan
        self.post(self.review(2))
        w = self.wizard()
        row, = w._rows('finance')
        self.assertEqual((row['budget'], row['usage_value'], row['historical_value'],
                          row['variance_value']), (37.05, 24.70, 24.70, -12.35))
        self.assertEqual(w.cost_variance_percent, '-33.33%')

    def test_excess_decisions(self):
        w = self.wizard(report_type='excess')
        within = self.review(1010, extra=True)
        self.assertEqual(within.state, 'approved')
        row, = w._rows('excess')
        self.assertEqual((row['commitment'], row['excess'], row['breach']), (1010, 0, 0))
        self.assertIn(within.name, row['stage'])
        pending = self.review(60, extra=True)
        self.assertEqual(pending.state, 'pending_manager')
        row, = w._rows('excess')
        self.assertIn(pending.name, row['stage'])
        self.assertEqual((row['pending'], row['projected']), (60, 1010))
        pending.with_user(self.manager).action_approve_excess()
        self.post(within)
        self.post(pending)
        action = w.action_view()
        self.assertTrue(action['context']['smc_excess'])
        record = w.env[action['res_model']].search(action['domain'])
        self.assertEqual((record.consumed, record.excess, record.breach), (1070, 70, 20))
        self.assertIn(self.manager.name, record.reviewer)
        self.assertIn(pending.excess_reason, record.reason)

    def test_report_access_changes(self):
        w = self.wizard(report_type='finance')
        records = w.env['gt.smc.report'].search(w.action_view()['domain'])
        self.assertEqual(records.budget, 400000)
        self.authenticate(self.engineer.login, self.engineer.login)
        for request_id in (w.id, self.wizard(self.engineer, report_type='finance').id):
            response = self.url_open('/report/pdf/' + PREFIX + 'statement_body/%s' % request_id)
            self.assertIn(response.status_code, (403, 404))
            self.assertNotIn(b'400,000', response.content)
            self.assertFalse(response.content.startswith(b'%PDF'))
        self.controller.write({'group_ids': [
            fields.Command.link(self.env.ref(PREFIX + 'group_engineer').id),
            fields.Command.unlink(self.env.ref(PREFIX + 'group_controller').id)]})
        for fn in (w.action_print, w.action_view, lambda: records.export_data(['budget']),
                   lambda: records.read(['budget'])):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                fn()

    def test_isolated_rendering(self):
        path = Path(__file__).resolve().parents[1] / '.test' / 'headless.py'
        exec(compile(path.read_text(encoding='utf8'), str(path), 'exec'), dict(self=self))
