"""Phase 3 integration tests. All successful transfers use real Inventory APIs."""
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import HttpCase, new_test_user
from psycopg2 import IntegrityError

from .common import SmcCase, PREFIX
from . import test_issue

C = fields.Command.create


class ConsumptionCase(SmcCase):
    rate = 2.35
    inventory_unit = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.inventory_unit:
            cls.unit = cls.env['uom.uom'].create({'name': cls.inventory_unit, 'rounding': 1})
            cls.product = cls.env['product.product'].create(dict(name='Cement', type='consu',
                                                                  is_storable=True, uom_id=cls.unit.id))
        cls.storekeeper.write({'group_ids': [fields.Command.link(cls.env.ref('stock.group_stock_user').id)]})
        cls.dest = cls.env['stock.location'].create(dict(name='Installed', usage='inventory', company_id=cls.a.id))
        cls.site.write(dict(consumption_picking_type_id=cls.warehouse.int_type_id.id, consumption_tolerance=5,
                            consumption_location_id=cls.dest.id, wastage_location_id=cls.a.scrap_location_id.id))
        cls.reasons = cls.env['gt.smc.wastage.reason'].with_user(cls.admin)
        cls.reason = cls.reasons.create(dict(code='CUT', name='Cut loss', description='Offcuts'))
        cls.doc = cls.env['gt.smc.consumption'].with_user(cls.engineer)
        cls.baseline = cls.env['gt.smc.plan'].with_user(cls.manager).create(dict(
            site_id=cls.site.id, line_ids=[C(dict(product_id=cls.product.id, product_uom_id=cls.unit.id,
                                                  planned_qty=1000, budget_unit_rate=cls.rate))]))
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
        cls.finish_issue(picking)

    @classmethod
    def finish_issue(cls, picking):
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


@tagged('post_install', '-at_install')
class TestConsumption(ConsumptionCase):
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


    def receive_site(self, product, qty, lot=None, **details):
        source = self.env.ref('stock.stock_location_suppliers')
        loc = self.site.location_id
        values = dict(product_id=product.id, uom_id=product.uom_id.id,
                      location_id=source.id, location_dest_id=loc.id)
        pick = self.env['stock.picking'].create(dict(picking_type_id=self.warehouse.in_type_id.id,
            location_id=source.id, location_dest_id=loc.id, move_ids=[C(dict(values, product_uom_qty=qty))]))
        pick.action_confirm()
        pick.move_line_ids.unlink()
        self.env['stock.move.line'].create(dict(values, move_id=pick.move_ids.id, picking_id=pick.id,
            quantity=qty, lot_id=lot.id if lot else False, **details))
        pick.move_ids.picked = True
        pick.button_validate()
        self.assertEqual(pick.state, 'done')

    def tracked(self, tracking):
        product = self.env['product.product'].create(dict(name='Tracked', type='consu', is_storable=True,
                                                         tracking=tracking))
        lots = self.env['stock.lot'].create([dict(name='Use '+s, product_id=product.id, company_id=self.a.id)
                                             for s in 'ABC'])
        for lot in lots:
            self.receive_site(product, 1 if tracking == 'serial' else 20, lot)
        plan = self.revision(self.baseline)
        plan.write(dict(line_ids=[C(self.line_values(product_id=product.id, planned_qty=100))]))
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        line = plan.line_ids.filtered(lambda l: l.product_id == product)
        return product, lots, plan, line

    def test_H_serial(self):
        product, lots, plan, line = self.tracked('serial')
        def entry(first, second, n=1):
            return self.entry(plan_id=plan.id, line_ids=[C(self.line(1, 1, product_id=product.id,
                plan_line_id=line.id, allocation_ids=[C(dict(lot_id=first.id, quantity=n)),
                    C(dict(lot_id=second.id, allocation_type='wastage'))]))])
        with self.assertRaises(UserError):
            entry(lots[0], lots[1], 2)
        duplicate = entry(lots[0], lots[0])
        self.proof(duplicate, 'wastage')
        with self.assertRaises(UserError):
            duplicate.action_submit()
        doc = entry(lots[0], lots[1])
        reuse = entry(lots[0], lots[2])
        self.proof(reuse, 'wastage')
        self.proof(doc, 'wastage')
        doc.action_submit()
        doc.with_user(self.supervisor).action_review()
        posted = self.post(doc)
        self.assertEqual(posted.picking_ids.move_line_ids.lot_id, lots[0])
        self.assertEqual(posted.scrap_ids.move_line_ids.lot_id, lots[1])
        self.assertEqual(self.env['stock.quant'].search([('product_id','=',product.id),
            ('location_id','=',self.site.location_id.id),('quantity','>',0)]).lot_id, lots[2])
        self.assertFalse(doc.copy().line_ids.allocation_ids)
        with self.assertRaises(UserError):
            entry(lots[0], lots[2])
        with self.assertRaises(UserError):
            reuse.action_submit()

    def test_draft_lot_must_be_present_at_site(self):
        product, lots, plan, line = self.tracked('lot')
        absent = self.env['stock.lot'].create(dict(name='Offsite lot', product_id=product.id, company_id=self.a.id))
        test_issue.TestMaterialIssue.receive(self, 4, product=product, lot=absent)
        def allocate(lot):
            return self.entry(plan_id=plan.id, line_ids=[C(self.line(product_id=product.id, plan_line_id=line.id,
                allocation_ids=[C(dict(lot_id=lot.id, quantity=1))]))])
        with self.assertRaises(UserError):
            allocate(absent)
        valid = allocate(lots[0])
        with self.assertRaises(UserError):
            valid.line_ids.allocation_ids.lot_id = absent
        self.assertEqual(valid.line_ids.allocation_ids.lot_id, lots[0])

    def test_lot_allocations(self):
        product, lots, plan, line = self.tracked('lot')
        row = self.env['gt.smc.site.stock'].search([('site_id','=',self.site.id),('lot_id','=',lots[1].id)])
        doc = self.entry(plan_id=plan.id, line_ids=[C(self.line(10, 3, product_id=product.id, plan_line_id=line.id,
            allocation_ids=[C(dict(site_stock_id=row.id, quantity=9)), C(dict(lot_id=lots[0].id, quantity=3,
                                                                            allocation_type='wastage'))]))])
        self.proof(doc, 'wastage')
        with self.assertRaises(UserError):
            doc.action_submit()
        part = doc.line_ids.allocation_ids.filtered(lambda a: a.allocation_type == 'installed')
        self.assertEqual(part.lot_id, lots[1])
        part.quantity = 10
        doc.action_submit()
        doc.with_user(self.supervisor).action_review()
        with self.assertRaises(UserError):
            part.quantity = 11
        posted = self.post(doc)
        self.assertEqual(posted.picking_ids.move_line_ids.lot_id, lots[1])
        self.assertEqual(posted.scrap_ids.move_line_ids.lot_id, lots[0])
        self.assertEqual(row.quantity, 10)

    def test_owner_and_package(self):
        self.receive_site(self.product, 10, owner_id=self.env.user.partner_id.id)
        package = self.env['stock.package'].create({})
        self.receive_site(self.product, 10, result_package_id=package.id)
        self.assertEqual(self.physical(), 1220)
        doc = self.entry(1201)
        self.proof(doc, 'excess')
        with self.assertRaisesRegex(UserError, 'Insufficient eligible'):
            doc.action_submit()
        with self.assertRaisesRegex(UserError, 'Unpack'):
            self.entry(line_ids=[C(self.line(allocation_ids=[C(dict(package_id=package.id))]))])

    def test_I_security(self):
        doc = self.review(10, 2)
        for func in (lambda: doc.write({'state':'posted'}), lambda: doc.write({'notes':'bypass'}),
                     lambda: doc.line_ids.write({'installed_qty':1}), doc.line_ids.unlink,
                     lambda: doc.with_context(default_state='posted').copy()):
            with self.assertRaises(UserError):
                func()
        with self.assertRaises(AccessError):
            doc.with_user(self.manager).action_post()
        posted = self.post(doc)
        posted.action_post()
        self.assertEqual(self.physical(), 1188)
        pick, scrap = posted.picking_ids, posted.scrap_ids
        move, detail = pick.move_ids, pick.move_line_ids
        for func in (pick.button_validate, pick.copy, move.copy, scrap.copy, scrap.action_scrap,
                lambda: move.write(dict(product_id=self.service.id)), lambda: move.write(dict(quantity=3)),
                lambda: pick.write(dict(location_dest_id=self.site.location_id.id)),
                lambda: detail.write(dict(quantity=3)), detail.action_revert, detail.unlink,
                lambda: doc.with_user(self.manager).action_cancel('Invalid'), doc.unlink,
                lambda: doc.line_ids.write(dict(notes='Invalid')), lambda: doc.write(dict(notes='Invalid')),
                lambda: pick.write(dict(gt_smc_consumption_id=False)),
                lambda: self.env['stock.move'].create(dict(gt_smc_consumption_line_id=doc.line_ids.id)),
                lambda: self.env['stock.move.line'].create(dict(move_id=move.id)),
                lambda: self.env['stock.move'].create(dict(origin_returned_move_id=move.id)),
                lambda: self.env['stock.picking'].with_context(default_gt_smc_consumption_id=doc.id).create({}),
                lambda: self.env['stock.move'].with_context(smc_posting=True).create(dict(picking_id=pick.id))):
            with self.subTest(func=func), self.assertRaises(UserError):
                func()
        copy = doc.copy()
        self.assertEqual(copy.state, 'draft')
        self.assertFalse(copy.approved_by or copy.evidence_ids or copy.picking_count or copy.line_ids.allowed_qty)
        events = self.env['gt.smc.audit'].search([('consumption_id', '=', doc.id)])
        self.assertEqual(len(events.filtered(lambda a: a.event_type == 'consumption_posted')), 1)
        self.assertEqual(events.stock_move_id, move | scrap)
        self.assertEqual(events.filtered(lambda a: a.event_type == 'quantity_approved').quantity_details['installed'], 10)
        self.assertFalse(doc.activity_ids)

    def test_unplanned(self):
        vals = self.line(5, task_id=self.task.id, plan_line_id=False, unplanned_reason='Extra works')
        with self.assertRaises(UserError):
            self.entry(line_ids=[C(vals)])
        self.site.allow_unplanned_issue = True
        with self.assertRaises(UserError):
            self.entry(line_ids=[C(dict(vals, unplanned_reason=''))])
        doc = self.review(extra=True, line_ids=[C(vals)])
        self.assertTrue(doc.has_unplanned_consumption)
        self.assertEqual(doc.state, 'pending_manager')
        doc.with_user(self.manager).action_approve_excess()
        self.assertFalse(doc.line_ids.with_user(self.controller).cost_available)
        self.post(doc)
        self.assertEqual(self.entry().line_ids.live_posted, 0)

    def test_independence_closure(self):
        own = self.doc.with_user(self.supervisor).create(dict(site_id=self.site.id, plan_id=self.baseline.id,
             line_ids=[C(self.line())]))
        own.action_submit()
        with self.assertRaises(UserError):
            own.action_review()
        with self.assertRaisesRegex(UserError, 'outstanding consumption'):
            self.site.action_close()
        own.with_user(self.manager).action_review()
        self.site.active = False
        with self.assertRaises(UserError):
            self.post(own)
        self.site.active = True
        own.with_user(self.manager).action_cancel('Release')
        self.assertEqual(self.entry().line_ids.live_commitments, 0)
        with self.assertRaises(UserError):
            self.site.write(dict(require_wastage_evidence=False))

    def test_evidence_security(self):
        doc = self.review(3, 2)
        evidence = doc.evidence_ids
        att = self.env['ir.attachment'].search([('res_model','=',evidence._name),
            ('res_field','=','file'), ('res_id','=',evidence.id)]).with_user(self.engineer)
        self.assertTrue(att)
        binary = self.env['ir.binary']
        self.assertTrue(binary.with_user(self.engineer)._find_record(res_id=att.id, field='raw').raw)
        self.assertTrue(binary.with_user(self.supervisor)._find_record(res_model=evidence._name,
            res_id=evidence.id, field='file').file)
        for func in (att.generate_access_token, att.unlink, lambda: att.write({'public':True}),
                     lambda: att.write({'raw':'ZmFrZQ=='}), lambda: evidence.write({'file':'ZmFrZQ=='}),
                     lambda: evidence.unlink(), lambda: self.proof(doc, 'other'),
                     lambda: self.env['ir.attachment'].create(dict(name='forged', res_model=evidence._name,
                        res_id=evidence.id, res_field='file', public=True))):
            with self.assertRaises(UserError):
                func()
        posted = self.post(doc)
        stranger = new_test_user(self.env, login='smc_unassigned', groups=PREFIX+'group_engineer,stock.group_stock_user')
        for user in (stranger, self.outsider):
            with self.assertRaises(AccessError):
                binary.with_user(user)._find_record(res_id=att.id, field='raw', access_token='fake')
            with self.assertRaises(AccessError):
                binary.with_user(user)._find_record(res_model=evidence._name, res_id=evidence.id, field='file')
            for records in [doc, doc.line_ids, evidence, posted.picking_ids, posted.scrap_ids,
                            posted.picking_ids.move_line_ids, self.env['gt.smc.audit'].search([('consumption_id','=',doc.id)])]:
                with self.assertRaises(AccessError):
                    records.with_user(user).check_access('read')
            with self.assertRaises(AccessError):
                doc.with_user(user).action_history()
        with self.assertRaises(AccessError):
            doc.with_user(self.admin).with_context(allowed_company_ids=[self.b.id]).read(['name'])
        self.assertFalse(self.env['gt.smc.wastage.register'].with_user(stranger).search([('consumption_id','=',doc.id)]))
        with self.assertRaises(AccessError):
            doc.line_ids.read(['usage_cost'])
        self.engineer.write({'group_ids': [fields.Command.link(self.env.ref('base.group_allow_export').id)]})
        with self.assertRaises(UserError):
            doc.line_ids.export_data(['budget_rate_snapshot'])

    def test_closed_site_and_zero_tolerance(self):
        self.site.consumption_tolerance = 0
        self.post(self.review(1000))
        next_doc = self.review(1, extra=True)
        self.assertTrue(next_doc.requires_manager_approval)
        next_doc.with_user(self.manager).action_cancel('Unused')
        self.remove(200)
        self.close_reconciled()
        self.assertEqual(self.site.state, 'closed')
        with self.assertRaises(UserError):
            self.entry()
        with self.assertRaises(UserError):
            next_doc.with_user(self.storekeeper).action_post()

    def test_review_evidence_and_reauthorization(self):
        doc = self.entry(50)
        doc.action_submit()
        doc.with_user(self.supervisor).write(dict(evidence_ids=[C(dict(
            evidence_type='inspection', filename='review.txt', file='U2l0ZQ=='))]))
        self.assertEqual(doc.evidence_ids.uploaded_by, self.supervisor)
        doc.with_user(self.supervisor).action_review()
        self.site.consumption_tolerance = 2
        with self.assertRaisesRegex(UserError, 'allowance changed'):
            self.post(doc)
        doc.with_user(self.manager).action_reauthorize('New policy')
        self.assertFalse(doc.approved_by)
        with self.assertRaises(UserError):
            self.site.write(dict(require_excess_evidence=False))
        doc.line_ids.installed_qty = 40
        doc.action_submit()
        doc.with_user(self.supervisor).action_review()
        self.post(doc)
        self.assertEqual(doc.line_ids.tolerance_snapshot, 2)
        self.assertEqual(self.physical(), 1160)

    def test_unconfigured_and_insufficient_commitments(self):
        self.site.write(dict(consumption_location_id=False))
        doc = self.entry(700)
        with self.assertRaisesRegex(UserError, 'configuration'):
            doc.action_submit()
        self.site.write(dict(consumption_location_id=self.dest.id))
        doc.action_submit()
        other = self.review(550)
        self.proof(doc, 'excess')
        with self.assertRaisesRegex(UserError, 'Insufficient eligible'):
            doc.with_user(self.supervisor).action_review()
        other.with_user(self.manager).action_cancel('No longer needed')
        doc.with_user(self.supervisor).action_review()
        self.assertEqual(doc.state, 'approved')

    def test_manager_review_after_other_commitment_released(self):
        older = self.review(1000)
        doc = self.review(80, extra=True)
        self.assertEqual(doc.state, 'pending_manager')
        older.with_user(self.manager).action_cancel('Scope reduced')
        doc.with_user(self.manager).action_approve_excess()
        self.assertEqual(doc.line_ids.projected_cumulative_qty, 80)
        self.assertFalse(doc.has_excess_consumption)
        self.post(doc)
        self.assertEqual(self.physical(), 1120)

    def test_remaining_base_includes_active_document(self):
        doc = self.review(300, 20)
        self.assertEqual(doc.line_ids.remaining_allowance, 680)
        self.post(doc)
        self.assertEqual(doc.line_ids.remaining_allowance, 680)
        self.assertEqual(self.entry(100).line_ids.remaining_allowance, 680)

    def test_closed_site_rejected_document_stays_rejected(self):
        doc = self.entry(1)
        doc.action_submit()
        doc.with_user(self.supervisor).action_reject('Incorrect observation')
        self.remove(1200)
        self.close_reconciled()
        with self.assertRaises(UserError):
            doc.action_reset_draft()
        self.assertEqual(doc.state, 'rejected')

    def test_storekeeper_cannot_read_pending_totals(self):
        doc = self.review(10)
        pending = self.entry(5)
        pending.action_submit()
        self.assertEqual(doc.line_ids.pending_qty, 5)
        with self.assertRaises(AccessError):
            pending.with_user(self.storekeeper).read(['name'])
        with self.assertRaises(AccessError):
            doc.line_ids.with_user(self.storekeeper).read(['pending_qty'])

    def test_backend_contract(self):
        from odoo.tests import Form
        from lxml import etree
        for user in (self.engineer, self.supervisor, self.manager, self.storekeeper, self.controller, self.admin):
            model = self.doc.with_user(user)
            for kind in ('list','form','search'):
                arch = etree.fromstring(model.get_view(view_type=kind)['arch'])
                self.assertEqual(arch.tag, kind)
                if kind == 'form':
                    self.assertEqual(bool(arch.xpath("//field[@name='usage_cost']")), user in (self.manager,self.controller,self.admin))
                    self.assertEqual(bool(arch.xpath("//button[@name='action_review']")), user in (self.supervisor,self.manager,self.admin))
                    self.assertEqual(bool(arch.xpath("//button[@name='action_post']")), user in (self.storekeeper,self.manager,self.admin))
            self.assertTrue(model.fields_get()['plan_id']['required'])
            self.assertIn('site_id', model.fields_get()['plan_id']['domain'])
            line_fields = self.env['gt.smc.consumption.line'].with_user(user).fields_get()
            self.assertIn('project_id', line_fields['task_id']['domain'])
            if 'usage_cost' in line_fields:
                self.assertEqual(line_fields['usage_cost']['currency_field'], 'currency_id')
        self.assertEqual(self.env.ref(PREFIX+'menu_consumption').action.res_model, self.doc._name)
        self.assertEqual(self.env.ref(PREFIX+'menu_wastage').action.res_model, 'gt.smc.wastage.register')
        with Form(self.doc) as form:
            form.site_id = self.site.with_user(self.engineer)
            self.assertEqual(form.plan_id, self.baseline)
            with form.line_ids.new() as line:
                line.plan_line_id = self.baseline.line_ids.with_user(self.engineer)
                self.assertEqual(line.product_id, self.product)
                self.assertEqual(line.product_uom_id, self.unit)
                line.installed_qty = 5
        doc = form.record
        doc.action_submit()
        doc.with_user(self.supervisor).action_review()
        self.post(doc)
        self.assertEqual(doc.line_ids.with_user(self.controller).installed_cost, self.a.currency_id.round(5*2.35))



@tagged('post_install', '-at_install')
class TestConsumptionDownload(SmcCase, HttpCase):
    def test_evidence_http(self):
        plan = self.approved()
        doc = self.env['gt.smc.consumption'].with_user(self.engineer).create(dict(
            site_id=self.site.id, plan_id=plan.id, line_ids=[C(dict(product_id=self.product.id,
                product_uom_id=self.unit.id, plan_line_id=plan.line_ids.id, installed_qty=1))]))
        proof = doc.env['gt.smc.consumption.evidence'].create(dict(consumption_id=doc.id, filename='proof.txt',
            evidence_type='measurement', file='U2l0ZSBpbnNwZWN0aW9u'))
        att = self.env['ir.attachment'].search([('res_model','=',proof._name), ('res_id','=',proof.id),
                                                ('res_field','=','file')])
        paths = ['/web/content/%s' % att.id, '/web/content/%s/%s/file' % (proof._name, proof.id)]
        for who, status in [(self.engineer, 200), (self.outsider, 404)]:
            self.authenticate(who.login, who.login)
            for path in paths:
                response = self.url_open(path)
                self.assertEqual(response.status_code, status)
                self.assertEqual(b'Site inspection' in response.content, status == 200)

