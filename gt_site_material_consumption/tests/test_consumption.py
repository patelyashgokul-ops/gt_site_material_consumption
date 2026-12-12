"""Phase 3 integration tests. All successful transfers use real Inventory APIs."""
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import new_test_user
from psycopg2 import IntegrityError

from .common import SmcCase, PREFIX
from . import test_issue

C = fields.Command.create


@tagged('post_install', '-at_install')
class TestConsumption(SmcCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.storekeeper.write({'group_ids': [fields.Command.link(cls.env.ref('stock.group_stock_user').id)]})
        cls.dest = cls.env['stock.location'].create(dict(name='Installed', usage='inventory', company_id=cls.a.id))
        cls.site.write(dict(consumption_picking_type_id=cls.warehouse.int_type_id.id, consumption_tolerance=5,
                            consumption_location_id=cls.dest.id, wastage_location_id=cls.a.scrap_location_id.id))
        cls.reasons = cls.env['gt.smc.wastage.reason'].with_user(cls.admin)
        cls.reason = cls.reasons.create(dict(code='CUT', name='Cut loss', description='Offcuts'))
        cls.doc = cls.env['gt.smc.consumption'].with_user(cls.engineer)
        cls.baseline = cls.env['gt.smc.plan'].with_user(cls.manager).create(dict(
            site_id=cls.site.id, line_ids=[C(dict(product_id=cls.product.id, product_uom_id=cls.unit.id,
                                                  planned_qty=1000, budget_unit_rate=2.35))]))
        cls.baseline.action_submit()
        cls.baseline.with_user(cls.approver).action_approve()
        test_issue.TestMaterialIssue.receive(cls, 1200)
        cls.issue = cls.env['gt.smc.issue'].with_user(cls.engineer).create(dict(site_id=cls.site.id, plan_id=cls.baseline.id,
            line_ids=[C(dict(plan_line_id=cls.baseline.line_ids.id, product_id=cls.product.id,
                             product_uom_id=cls.unit.id, requested_qty=1200))]))
        cls.issue.action_submit()
        cls.issue.with_user(cls.supervisor).action_approve()
        cls.issue.with_user(cls.storekeeper).action_create_transfer()
        picking = cls.issue.with_user(cls.storekeeper).picking_ids
        picking.move_ids.picked = True
        picking.button_validate()

    def line(self, qty=1, waste=0, **kw):
        vals = dict(product_id=self.product.id, plan_line_id=self.baseline.line_ids.id, product_uom_id=self.unit.id,
                    installed_qty=qty, wastage_qty=waste, wastage_reason_id=self.reason.id if waste else False)
        return dict(vals, **kw)

    def entry(self, qty=1, waste=0, **kw):
        return self.doc.create(dict(dict(site_id=self.site.id, plan_id=self.baseline.id,
            line_ids=[C(self.line(qty, waste))], excess_reason='Site change'), **kw))

    def proof(self, doc, kind):
        return doc.env['gt.smc.consumption.evidence'].create(dict(consumption_id=doc.id,
            evidence_type=kind, filename='inspection.txt', file='U2l0ZSBpbnNwZWN0aW9u'))

    def review(self, qty=1, waste=0, extra=False, **kw):
        doc = self.entry(qty, waste, **kw)
        if waste:
            self.proof(doc, 'wastage')
        if extra:
            self.proof(doc, 'excess')
        doc.action_submit()
        doc.with_user(self.supervisor).action_review()
        return doc

    def post(self, doc):
        doc.with_user(self.storekeeper).action_post()
        self.assertEqual(doc.state, 'posted')
        return doc.with_user(self.storekeeper)

    def physical(self):
        return test_issue.TestMaterialIssue.stock(self, self.site.location_id)

    def test_A_combined(self):
        doc = self.review(300, 20)
        self.assertEqual(doc.state, 'approved')
        self.assertEqual(self.physical(), 1200)
        self.assertEqual(doc.line_ids.live_projected, 320)
        posted = self.post(doc)
        self.assertEqual(self.physical(), 880)
        self.assertEqual(posted.picking_ids.move_ids.quantity_product_uom, 300)
        self.assertEqual(posted.scrap_ids.quantity_product_uom, 20)
        self.assertTrue(posted.scrap_ids.is_scrap)
        self.assertFalse(self.site.reconciliation_warning)
        usage = doc.line_ids._usage()[doc.line_ids._key()]
        self.assertEqual((usage['issued'], usage['installed'], usage['wastage'], usage['approved']), (1200, 300, 20, 0))
        self.assertEqual(doc.line_ids.with_user(self.controller).usage_cost, 752)
        self.assertTrue(doc.posting_datetime)
        self.assertEqual(doc.posted_by, self.storekeeper)

    def test_configuration_reasons(self):
        self.site._validate_consumption()
        self.assertTrue(self.site.require_excess_evidence and self.site.require_wastage_evidence)
        for vals in [dict(consumption_location_id=self.site.location_id.id),
                     dict(wastage_location_id=self.dest.id),
                     dict(consumption_location_id=self.site.wastage_location_id.id),
                     dict(consumption_location_id=self.b.scrap_location_id.id),
                     dict(consumption_picking_type_id=self.warehouse.in_type_id.id)]:
            with self.subTest(vals=vals), self.assertRaises(UserError), self.env.cr.savepoint():
                self.site.write(vals)
        with self.assertRaises(AccessError):
            self.site.with_user(self.manager).write({'require_wastage_evidence': False})
        with self.assertRaises(AccessError):
            self.reasons.with_user(self.engineer).create(dict(name='Bad', code='BAD'))
        self.reasons.action_add_examples()
        self.reasons.action_add_examples()
        other = self.reasons.search([('code', '=', 'OTHER')])
        with self.assertRaises(UserError):
            self.entry(line_ids=[C(self.line(1, 1, wastage_reason_id=other.id))])
        doc = self.review(0, 2)
        self.reason.active = False
        with self.assertRaises(UserError):
            self.entry(0, 2)
        self.assertIn('Offcuts', doc.line_ids.reason_snapshot)
        with self.assertRaises(UserError):
            self.reason.write(dict(name='Rewrite'))
        with self.assertRaises((UserError, IntegrityError)), self.env.cr.savepoint():
            self.reason.unlink()
        posted = self.post(doc)
        self.assertFalse(posted.picking_ids)
        self.assertEqual(posted.scrap_count, 1)
        register = self.env['gt.smc.wastage.register'].with_user(self.engineer).search([('consumption_id','=',doc.id)])
        self.assertEqual(register.quantity, 2)
        self.assertEqual(register.reference, posted.scrap_ids.reference)

    def test_input_contracts(self):
        with self.assertRaises(UserError):
            self.entry(plan_id=False)
        for overrides in [dict(task_id=self.task_b.id), dict(product_id=self.service.id),
                          dict(product_uom_id=self.incompatible.id), dict(installed_qty=-1),
                          dict(wastage_qty=-1), dict(installed_qty=0), dict(installed_qty=1e-10),
                          dict(installed_qty='NaN'), dict(wastage_qty=float('inf')), dict(wastage_qty=2),
                          dict(plan_line_id=False), dict(budget_rate_snapshot=4)]:
            with self.subTest(values=overrides), self.assertRaises(UserError):
                self.entry(line_ids=[C(self.line(**overrides))])
        with self.assertRaises((UserError, IntegrityError)), self.env.cr.savepoint():
            self.entry(line_ids=[C(self.line()), C(self.line())])
        doc = self.entry(line_ids=[C(self.line(2, 1, product_uom_id=self.dozen.id))])
        self.assertEqual(doc.line_ids.normalized_total_qty, 36)
        with self.assertRaises(UserError):
            doc.action_submit()
        self.proof(doc, 'wastage')
        doc.action_submit()
        with self.assertRaises(AccessError):
            doc.with_user(self.engineer).action_review()
        with self.assertRaises(AccessError):
            doc.with_user(self.admin).action_review()
        self.assertEqual(doc.state, 'submitted')
        self.assertEqual(len(doc.activity_ids), len(doc.activity_ids.user_id))
        with self.assertRaises(UserError):
            doc.action_submit()
        with self.assertRaises(UserError):
            doc.with_user(self.manager).action_reject('  ')
        doc.with_user(self.supervisor).action_reject('Recheck')
        self.assertFalse(doc.activity_ids)
        doc.action_reset_draft()
        self.assertEqual(doc.state, 'draft')
        self.assertFalse(doc.submitted_by)

    def test_B_commitments(self):
        self.remove(700)
        doc = self.review(200, 10)
        self.assertEqual(self.physical(), 500)
        peer = self.entry(1)
        self.assertEqual((peer.line_ids.live_posted, peer.line_ids.live_commitments), (0, 210))
        self.assertEqual(doc.line_ids.live_commitments, 0)
        self.post(doc)
        self.assertEqual(self.physical(), 290)
        self.assertEqual((peer.line_ids.live_posted, peer.line_ids.live_commitments), (210, 0))
        self.assertFalse(doc.activity_ids)

    def test_C_excess_and_boundary(self):
        self.post(self.review(1000))
        with self.assertRaises(UserError):
            self.entry(1).action_submit()
        exact = self.review(50, extra=True)
        self.assertEqual(exact.state, 'approved')
        self.assertEqual(exact.line_ids.excess_qty, 50)
        self.assertFalse(exact.requires_manager_approval)
        exact.with_user(self.manager).action_cancel('Removed')
        with self.assertRaises(UserError):
            self.review(51, extra=True, excess_reason=False)
        doc = self.review(60, 20, extra=True)
        self.assertEqual(doc.state, 'pending_manager')
        self.assertEqual((doc.line_ids.live_projected, doc.line_ids.live_excess, doc.line_ids.live_allowed,
                          doc.line_ids.live_breach), (1080, 80, 1050, 30))
        with self.assertRaises(AccessError):
            doc.with_user(self.approver).action_approve_excess()
        doc.with_user(self.manager).action_approve_excess()
        self.assertEqual(doc.excess_approved_by, self.manager)
        self.assertEqual(doc.line_ids.previous_posted_qty, 1000)
        self.post(doc)
        self.assertEqual(self.entry().line_ids.live_posted, 1080)

    def test_D_commitment_conversion(self):
        self.site.consumption_tolerance = 0
        self.post(self.review(800))
        older = self.review(150)
        doc = self.review(100, extra=True)
        self.assertEqual(doc.state, 'pending_manager')
        self.assertEqual(doc.line_ids.live_projected, 1050)
        self.post(older)
        self.assertEqual((doc.line_ids.live_posted, doc.line_ids.live_commitments, doc.line_ids.live_projected),
                         (950, 0, 1050))
        doc.with_user(self.manager).action_approve_excess()
        self.assertEqual(doc.line_ids.tolerance_breach_qty, 50)
        self.assertEqual(older.line_ids.projected_cumulative_qty, 950)

    def revise(self, future=False, task=False):
        plan = self.revision(self.baseline)
        plan.line_ids.planned_qty = 1200
        if future:
            plan.effective_date = fields.Date.today() + timedelta(days=5)
        if task:
            plan.write(dict(line_ids=[C(self.line_values(task_id=self.task.id, planned_qty=1200))]))
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        return plan

    def test_E_revision(self):
        self.post(self.review(800))
        stale = self.review(10)
        pending = self.entry()
        pending.action_submit()
        new = self.revise()
        with self.assertRaises(UserError):
            pending.with_user(self.supervisor).action_review()
        with self.assertRaises(UserError):
            self.post(stale)
        stale.with_user(self.manager).action_reauthorize('Reprice against revision')
        self.assertFalse(stale.approved_at)
        self.assertTrue(self.env['gt.smc.audit'].search([('consumption_id','=',stale.id),('event_type','=','quantity_approved')]))
        stale.write(dict(plan_id=new.id, line_ids=[fields.Command.update(stale.line_ids.id, dict(plan_line_id=new.line_ids.id))]))
        self.assertEqual(stale.line_ids.remaining_allowance, 400)
        stale.action_submit()
        stale.with_user(self.supervisor).action_review()
        self.assertEqual(stale.line_ids.previous_posted_qty, 800)
        self.assertEqual(stale.line_ids.other_approved_unposted_qty, 0)
        self.post(stale)

    def test_future_revision(self):
        plan = self.revise(future=True)
        self.assertEqual(self.site._effective_plan(), self.baseline)
        self.post(self.review(5))
        with self.assertRaises(UserError):
            self.entry(plan_id=plan.id, line_ids=[C(self.line(plan_line_id=plan.line_ids.id))])

    def remove(self, qty, reserve=False):
        picking = self.env['stock.picking'].create(dict(picking_type_id=self.warehouse.int_type_id.id,
            location_id=self.site.location_id.id, location_dest_id=self.warehouse.lot_stock_id.id,
            move_ids=[C(dict(product_id=self.product.id, uom_id=self.unit.id, product_uom_qty=qty,
                    location_id=self.site.location_id.id, location_dest_id=self.warehouse.lot_stock_id.id))]))
        picking.action_confirm()
        picking.action_assign()
        if not reserve:
            picking.move_ids.picked = True
            picking.button_validate()
            self.assertEqual(picking.state, 'done')
        return picking

    def test_F_stock_and_J_unclassified(self):
        doc = self.review(90, 20)
        pending = self.entry(111)
        pending.action_submit()
        self.remove(1100)
        self.assertTrue(self.site.reconciliation_warning)
        with self.assertRaises(UserError):
            pending.with_user(self.supervisor).action_review()
        with self.assertRaises(UserError):
            self.post(doc)
        self.assertEqual(self.physical(), 100)
        self.assertEqual(doc.state, 'approved')
        self.assertEqual(doc.line_ids.live_posted, 0)
        self.assertFalse(doc.sudo().picking_ids | self.env['stock.picking'])
        doc.with_user(self.manager).action_cancel('Unavailable')
        with self.assertRaises(UserError):
            self.review(90, 20)
        self.remove(80, reserve=True)
        with self.assertRaises(UserError):
            self.review(21)

    def test_multitask(self):
        plan = self.revise(task=True)
        first, second = plan.line_ids.sorted('id')
        doc = self.entry(plan_id=plan.id, line_ids=[C(self.line(650, plan_line_id=first.id)),
            C(self.line(600, task_id=self.task.id, plan_line_id=second.id))])
        with self.assertRaises(UserError):
            doc.action_submit()
        doc.line_ids.filtered('task_id').installed_qty = 550
        doc.action_submit()
        doc.with_user(self.supervisor).action_review()
        self.post(doc)
        self.assertEqual(self.physical(), 0)
        self.assertEqual(len(doc.sudo().picking_ids.move_ids), 2)

    def test_G_rollback(self):
        doc = self.review(100, 10)
        def fail_scrap(move):
            self.assertEqual(self.physical(), 1100)
            raise UserError('Induced scrap failure')
        for model, method, override in [('stock.move', 'action_scrap', fail_scrap),
                ('stock.picking', 'button_validate', lambda p: {'res_model':'stock.backorder.confirmation'}),
                ('stock.picking', '_action_done', lambda p: self._fail_install())]:
            with self.subTest(method=method), patch.object(type(self.env[model]), method, override):
                with self.assertRaises(UserError):
                    self.post(doc)
                self.assertEqual(doc.state, 'approved')
                self.assertEqual(self.physical(), 1200)
                self.assertFalse(doc.sudo().picking_ids)
                self.assertFalse(doc.sudo().scrap_ids)
                self.assertFalse(self.env['gt.smc.audit'].search([('consumption_id','=',doc.id),
                    ('event_type','in',['installed_posted','wastage_posted','consumption_posted'])]))
        self.post(doc)
        self.assertEqual(self.physical(), 1090)

    def _fail_install(self):
        raise UserError('Induced installation failure')

