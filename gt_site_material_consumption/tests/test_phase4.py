"""Phase 4 integration scenarios. All transfers use actual Odoo stock operations."""
from unittest.mock import patch

from psycopg2 import IntegrityError
from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged, Form
from odoo.tests.common import new_test_user

from .common import PREFIX
from . import test_consumption, test_issue

C = fields.Command.create


def proof():
    return [C(dict(filename='inspection.txt', file='U2l0ZSBpbnNwZWN0aW9u'))]


@tagged('post_install', '-at_install')
class TestPhase4(test_consumption.ConsumptionCase):
    remove = test_consumption.TestConsumption.remove
    tracked = test_consumption.TestConsumption.tracked
    receive_site = test_consumption.TestConsumption.receive_site
    complete = test_issue.TestMaterialIssue.complete

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site.write(dict(return_picking_type_id=cls.warehouse.int_type_id.id,
                            return_location_id=cls.warehouse.lot_stock_id.id,
                            reconciliation_manager_id=cls.controller.id))
        cls.returns = cls.env['gt.smc.return'].with_user(cls.engineer)
        cls.corrections = cls.env['gt.smc.adjustment'].with_user(cls.engineer)
        cls.openings = cls.env['gt.smc.opening'].with_user(cls.controller)
        cls.recs = cls.env['gt.smc.reconciliation'].with_user(cls.controller)

    def request(self, qty=100, **kw):
        line = dict(self.line_values(), requested_qty=qty, return_reason='Unused')
        for k in ('planned_qty', 'budget_unit_rate'):
            del line[k]
        return self.returns.create(dict(site_id=self.site.id, return_reason='Excess',
                                        line_ids=[C(dict(line, **kw))]))

    def approve_return(self, qty=100, **kw):
        doc = self.request(qty, **kw)
        doc.action_submit()
        doc.with_user(self.supervisor).action_approve()
        return doc.with_user(self.storekeeper)

    def correction(self, doc, qty=20, kind='installed', **kw):
        move = (doc.scrap_ids if kind == 'wastage' else doc.picking_ids.move_ids)[:1]
        return self.corrections.create(dict(dict(site_id=self.site.id, original_consumption_id=doc.id,
            adjustment_type=kind, reason='Verified reusable on site', recoverable=True, quality_verified=True,
            evidence_ids=proof(), line_ids=[C(dict(source_id=move.id, requested_reversal_qty=qty))]), **kw))

    def authorize(self, adj):
        adj.action_submit()
        adj.with_user(self.manager).action_approve()
        return adj.with_user(self.storekeeper)

    def opening(self):
        doc = self.openings.create(dict(site_id=self.site.id, evidence_ids=proof()))
        doc.action_submit()
        doc.with_user(self.manager).action_approve()
        return doc

    def reconcile(self):
        doc = self.recs.create(dict(site_id=self.site.id))
        doc.action_generate()
        return doc

    def test_A_return(self):
        self.post(self.review(900))
        self.assertEqual(self.physical(), 300)
        doc = self.approve_return()
        self.assertEqual(self.physical(), 300)
        doc.action_create_transfer()
        p = doc.picking_ids
        self.assertEqual(doc.line_ids.reserved_qty, 100)
        self.assertEqual(doc.line_ids.returned_qty, 0)
        for fn in (doc.action_create_transfer, p.copy, p.with_user(self.engineer).button_validate,
                   lambda: p.write(dict(location_dest_id=self.site.location_id.id))):
            with self.assertRaises(UserError):
                fn()
        self.complete(p)
        self.assertEqual((self.physical(), doc.line_ids.returned_qty, doc.state), (200, 100, 'returned'))
        self.assertEqual(test_issue.TestMaterialIssue.stock(self, self.warehouse.lot_stock_id), 100)
        with self.assertRaises(UserError):
            doc.with_user(self.manager).action_cancel('Revert')
        row = self.reconcile().line_ids
        self.assertEqual((row.net_consumption_qty, row.returned_qty, row.expected_balance_qty), (900, 100, 200))

    def test_B_partial(self):
        kg = self.env.ref('uom.product_uom_kgm')
        steel = self.env['product.product'].create(dict(name='Steel', type='consu', is_storable=True, uom_id=kg.id))
        self.receive_site(steel, 500)
        doc = self.approve_return(500, product_id=steel.id, product_uom_id=kg.id)
        doc.action_create_transfer()
        p = doc.picking_ids
        p.write({'move_ids': [fields.Command.update(p.move_ids.id, {'quantity': 300})]})
        self.complete(p)
        self.assertEqual((doc.state, doc.line_ids.returned_qty, doc.line_ids.remaining_qty), ('partial', 300, 200))
        self.assertEqual(p.backorder_ids.gt_smc_return_id, doc)
        p.backorder_ids.action_assign()
        self.complete(p.backorder_ids)
        self.assertEqual((doc.state, doc.line_ids.returned_qty, doc.line_ids.remaining_qty), ('returned', 500, 0))

    def test_partial_close(self):
        doc = self.approve_return(200)
        doc.action_create_transfer()
        self.complete(doc.picking_ids, 120)
        with self.assertRaises(UserError):
            doc.with_user(self.manager).action_close_partial(' ')
        doc.with_user(self.manager).action_close_partial('Retain on site')
        self.assertEqual((doc.line_ids.cancelled_qty, doc.line_ids.remaining_qty, doc.state), (80, 0, 'closed_partial'))
        self.assertEqual(doc.picking_ids.backorder_ids.state, 'cancel')
        other = self.approve_return(50)
        other.action_create_transfer()
        other.with_user(self.manager).action_cancel('Cancelled')
        self.assertEqual(other.picking_ids.state, 'cancel')

    def test_return_contract(self):
        self.assertTrue(self.site.allow_partial_returns and self.site.require_reversal_evidence)
        for location in (self.warehouse_b.lot_stock_id, self.dest, self.site.location_id, self.a.scrap_location_id):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                self.site.return_location_id = location
        for kw in (dict(product_id=self.service.id), dict(product_uom_id=self.incompatible.id),
                   dict(return_reason=' '), dict(qty=0), dict(qty=-1), dict(qty=float('nan')), dict(qty=float('inf'))):
            with self.subTest(kw=kw), self.assertRaises((UserError, ValueError)), self.env.cr.savepoint():
                self.request(**kw)
        doc = self.request(120)
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.env['gt.smc.return.line'].with_user(self.engineer).create(dict(
                return_id=doc.id, product_id=self.product.id, product_uom_id=self.unit.id, requested_qty=1,
                return_reason='Repeated material'))
        for vals in (dict(state='approved'), dict(requested_by=self.manager.id)):
            with self.assertRaises(UserError):
                doc.write(vals)
        doc.action_submit()
        for user in (self.engineer, self.controller, self.storekeeper):
            with self.assertRaises(UserError):
                doc.with_user(user).action_approve()
        with self.assertRaises(UserError):
            doc.line_ids.write(dict(requested_qty=121))
        with self.assertRaises(UserError):
            doc.line_ids.with_user(self.supervisor).write(dict(approved_qty=121))
        doc.line_ids.with_user(self.supervisor).write(dict(approved_qty=100))
        doc.with_user(self.supervisor).action_approve()
        self.assertEqual(doc.line_ids.normalized_approved_qty, 100)
        self.assertEqual(len(doc.activity_ids), 1)
        with self.assertRaises(UserError):
            self.approve_return(1101)
        with self.assertRaises(UserError):
            self.approve_return(1201)
        self.site.write(dict(supervisor_ids=[fields.Command.link(self.supervisor.id)]))
        own = self.returns.with_user(self.supervisor).create(dict(site_id=self.site.id, return_reason='Excess',
            line_ids=[C(dict(product_id=self.product.id, product_uom_id=self.unit.id, requested_qty=1, return_reason='Excess'))]))
        own.action_submit()
        with self.assertRaises(UserError):
            own.action_approve()
        own.with_user(self.manager).action_reject('Revise')
        own.action_reset_draft()
        self.assertEqual(own.state, 'draft')

    def test_commitments_and_original(self):
        self.review(600)
        with self.assertRaises(UserError):
            self.approve_return(601)
        doc = self.approve_return(600, original_issue_line_id=self.issue.line_ids.id,
                                  original_stock_move_id=self.issue.sudo().picking_ids.move_ids.id)
        doc.action_create_transfer()
        self.assertEqual(doc.picking_ids.move_ids.origin_returned_move_id, self.issue.sudo().picking_ids.move_ids)
        self.assertEqual(self.reconcile().line_ids.available_qty, 600)
        self.complete(doc.picking_ids)
        self.assertEqual(self.physical(), 600)
        with self.assertRaises(UserError):
            self.approve_return(601, original_issue_line_id=self.issue.line_ids.id,
                                original_stock_move_id=self.issue.sudo().picking_ids.move_ids.id)

    def test_C_D_E_F_reversals(self):
        source = self.post(self.review(100, 30))
        before = source.line_ids.projected_cumulative_qty
        doc = self.authorize(self.correction(source))
        self.assertEqual(self.physical(), 1070)
        self.assertEqual(source.line_ids.remaining_allowance, 870)
        with self.assertRaises(UserError):
            self.authorize(self.correction(source, 81))
        doc.action_post()
        doc.action_post()
        self.assertEqual(doc.line_ids.actual_reversed_qty, 20)
        self.assertEqual(self.physical(), 1090)
        scrap = self.authorize(self.correction(source, 5, 'wastage'))
        scrap.action_post()
        self.assertEqual(self.physical(), 1095)
        row = self.reconcile().line_ids
        self.assertEqual((row.gross_installed_qty, row.installed_reversal_qty, row.net_installed_qty), (100, 20, 80))
        self.assertEqual((row.gross_wastage_qty, row.wastage_reversal_qty, row.net_wastage_qty), (30, 5, 25))
        self.assertEqual((row.net_consumption_qty, row.discrepancy_qty), (105, 0))
        self.assertEqual((source.line_ids.live_posted, source.line_ids.live_projected), (0, 105))
        self.authorize(self.correction(source, 50)).action_post()
        with self.assertRaises(UserError):
            self.authorize(self.correction(source, 40))
        self.assertEqual(source.line_ids.projected_cumulative_qty, before)
        self.assertEqual((source.line_ids.installed_qty, source.line_ids.wastage_qty), (100, 30))
        self.assertEqual(source.scrap_ids.quantity_product_uom, 30)
        for rec, vals in ((source.scrap_ids, dict(quantity=10)), (source.line_ids, dict(installed_qty=3)),
                          (doc, dict(reason='changed')), (doc.line_ids, dict(actual_reversed_qty=20))):
            with self.assertRaises(UserError):
                rec.write(vals)
        with self.assertRaises(UserError):
            doc.picking_ids.action_return()

    def test_atomic_and_security(self):
        source = self.post(self.review(100))
        with self.assertRaises(UserError):
            self.correction(source, reason='  ')
        for kw in (dict(recoverable=False), dict(quality_verified=False), dict(evidence_ids=[]),
                   dict(original_consumption_id=False)):
            with self.assertRaises(UserError):
                self.correction(source, **kw).action_submit()
        doc = self.correction(source)
        doc.action_submit()
        for user in (self.engineer, self.storekeeper, self.supervisor, self.controller):
            with self.assertRaises(UserError):
                doc.with_user(user).action_approve()
        doc.with_user(self.manager).action_approve()
        with self.assertRaises(UserError):
            doc.with_user(self.manager).action_post()
        doc = doc.with_user(self.storekeeper)
        before = self.env['stock.move'].search_count([])
        original = type(doc)._restore

        def interrupted(record):
            original(record)
            raise UserError('Injected after validation')

        with patch.object(type(doc), '_restore', interrupted), self.assertRaisesRegex(UserError, 'Injected'):
            doc.action_post()
        self.assertEqual((doc.state, self.physical(), self.env['stock.move'].search_count([])), ('approved', 1100, before))
        self.assertFalse(doc.picking_ids)
        self.assertFalse(self.env['gt.smc.audit'].search_count([('adjustment_id', '=', doc.id),
            ('event_type', 'in', ['installed_reversed', 'reversal_completed'])]))
        doc.action_post()
        self.assertEqual(self.physical(), 1120)

    def test_I_allowance(self):
        source = self.post(self.review(900, 50))
        rev = self.revision(self.baseline)
        rev.action_submit()
        rev.with_user(self.approver).action_approve()
        self.authorize(self.correction(source, 100)).action_post()
        self.assertEqual((source.line_ids.net_consumption, source.line_ids.remaining_allowance), (850, 150))
        self.assertEqual(source.line_ids.planned_qty_snapshot, 1000)
        nxt = self.entry(150, plan_id=rev.id, line_ids=[C(self.line(150, plan_line_id=rev.line_ids.id))])
        nxt.action_submit()
        nxt.with_user(self.supervisor).action_review()
        self.assertEqual((nxt.line_ids.previous_posted_qty, nxt.line_ids.projected_cumulative_qty), (850, 1000))

    def test_J_opening(self):
        self.post(self.review(1000))
        opening = self.opening()
        self.assertEqual((opening.line_ids.opening_qty, self.physical()), (200, 200))
        with self.assertRaises(UserError):
            self.opening()
        with self.assertRaises(UserError):
            opening.line_ids.write(dict(opening_qty=1))
        test_issue.TestMaterialIssue.receive(self, 100)
        self.issue_more(100)
        use = self.review(50, extra=True)
        self.assertEqual(use.line_ids.previous_posted_qty, 1000)
        self.post(use)
        row = self.reconcile().line_ids
        self.assertEqual((row.opening_qty, row.gross_issued_qty, row.net_consumption_qty,
                          row.expected_balance_qty, row.physical_on_hand_qty), (200, 100, 50, 250, 250))
        doc = self.approve_return(100)
        doc.action_create_transfer()
        self.complete(doc.picking_ids)
        self.assertEqual(self.physical(), 150)

    def issue_more(self, qty):
        issue = self.env['gt.smc.issue'].with_user(self.engineer).create(dict(site_id=self.site.id,
            plan_id=self.baseline.id, line_ids=[C(dict(plan_line_id=self.baseline.line_ids.id,
            product_id=self.product.id, product_uom_id=self.unit.id, requested_qty=qty))]))
        issue.action_submit()
        issue.with_user(self.supervisor).action_approve()
        issue = issue.with_user(self.storekeeper)
        issue.action_create_transfer()
        self.complete(issue.picking_ids)

    def test_G_H_K_discrepancies(self):
        self.remove(1150)
        self.opening()
        test_issue.TestMaterialIssue.receive(self, 1200)
        self.issue_more(1200)
        source = self.review(1050, 30, extra=True)
        source.with_user(self.manager).action_approve_excess()
        self.authorize(self.correction(self.post(source), 10)).action_post()
        doc = self.approve_return(20)
        doc.action_create_transfer()
        self.complete(doc.picking_ids)
        rec = self.reconcile()
        row = rec.line_ids
        self.assertEqual((row.opening_qty, row.gross_issued_qty, row.net_installed_qty, row.net_wastage_qty,
                          row.expected_balance_qty, row.discrepancy_qty), (50, 1200, 1040, 30, 160, 0))
        self.remove(5)
        with self.assertRaises(UserError):
            rec.with_user(self.manager).action_reconcile()
        rec.action_generate()
        row = rec.line_ids
        row.write(dict(count_recorded=True, counted_qty=150, investigation_notes='Independent measurement'))
        self.assertEqual((row.discrepancy_qty, row.count_discrepancy_qty, row.unclassified_outbound_qty,
                          row.estimated_discrepancy_value), (-5, -5, 5, -11.75))
        rec.with_user(self.manager).action_close_exceptions('Count needs verification')
        other = self.reconcile()
        self.assertEqual(other.unclassified_movement_count, 1)
        review = self.env['gt.smc.movement.review'].with_user(self.controller).search([('site_id', '=', self.site.id)])
        self.assertEqual(len(review), 1)
        review.write(dict(classification='transfer', explanation='Verified external removal', evidence_ids=proof()))
        review.action_submit()
        with self.assertRaises(UserError):
            review.action_approve()
        review.with_user(self.manager).action_approve()
        other.action_generate()
        row = other.line_ids
        self.assertEqual((row.discrepancy_qty, row.explained_external_net_qty, row.residual_discrepancy_qty), (-5, -5, 0))
        self.assertTrue(row.recount_required)
        with self.assertRaises(UserError):
            other.with_user(self.manager).action_reconcile()
        row.write(dict(count_recorded=True, counted_qty=155, investigation_notes='Verified recount'))
        other.with_user(self.manager).action_reconcile()
        self.assertEqual(rec.line_ids.count_discrepancy_qty, -5)
        with self.assertRaises(UserError):
            row.write(dict(investigation_notes='rewrite'))
        correction = self.corrections.with_user(self.controller).create(dict(site_id=self.site.id,
            adjustment_type='classification', review_id=review.id, classification='unresolved', reason='Investigate',
            evidence_ids=proof()))
        self.authorize(correction).with_user(self.manager).action_post()
        self.assertEqual(self.reconcile().line_ids.residual_discrepancy_qty, -5)
        self.assertEqual(self.physical(), 155)

    def test_L_closure(self):
        self.remove(1180)
        self.opening()
        doc = self.approve_return(20)
        site = self.site.with_user(self.manager)
        with self.assertRaises(UserError):
            site.action_close()
        doc.action_create_transfer()
        self.complete(doc.picking_ids)
        with self.assertRaises(UserError):
            site.action_close()
        self.reconcile().with_user(self.manager).action_reconcile()
        site.action_close()
        self.assertEqual(site.state, 'closed')
        with self.assertRaises(UserError):
            self.request()
        self.receive_site(self.product, 1)
        self.assertTrue(site.closed_stock_exception)
        with self.assertRaises(UserError):
            site.action_reopen(' ')
        site.action_reopen('Investigate late delivery')
        self.assertEqual(site.state, 'active')

    def test_tracking(self):
        for tracking in ('lot', 'serial'):
            product, lots, plan, line = self.tracked(tracking)
            stock = self.env['gt.smc.site.stock'].search([('site_id', '=', self.site.id), ('lot_id', '=', lots[0].id)])
            doc = self.approve_return(1, product_id=product.id, allocation_ids=[C(dict(site_stock_id=stock.id, quantity=1))])
            doc.action_create_transfer()
            self.complete(doc.picking_ids)
            self.assertEqual(doc.picking_ids.move_line_ids.lot_id, lots[0])
            if tracking == 'serial':
                with self.assertRaises(UserError):
                    self.request(1, product_id=product.id, allocation_ids=[C(dict(site_stock_id=stock.id, quantity=1))])
            use = self.doc.create(dict(site_id=self.site.id, plan_id=plan.id, line_ids=[C(dict(
                installed_qty=1, product_id=product.id, product_uom_id=product.uom_id.id,
                plan_line_id=line.id, allocation_ids=[C(dict(lot_id=lots[1].id, quantity=1))]))]))
            use.action_submit()
            use.with_user(self.supervisor).action_review()
            posted = self.post(use)
            adj = self.authorize(self.correction(posted, 1))
            adj.action_post()
            self.assertEqual(adj.picking_ids.move_line_ids.lot_id, lots[1])
            with self.assertRaises(UserError):
                self.authorize(self.correction(posted, 1))
            self.baseline = plan

    def test_access(self):
        stranger = new_test_user(self.env, login='smc_no_assignment',
                                 groups=PREFIX+'group_engineer,stock.group_stock_user,base.group_allow_export')
        doc = self.request()
        doc.write(dict(evidence_ids=proof()))
        doc.action_submit()
        doc.with_user(self.manager).action_approve()
        attachment = self.env['ir.attachment'].search([('res_model', '=', 'gt.smc.evidence'),
            ('res_field', '=', 'file'), ('res_id', '=', doc.evidence_ids.id)])
        self.assertTrue(attachment)
        for fn in (lambda: attachment.write(dict(public=True)), attachment.unlink, attachment.generate_access_token,
                   lambda: self.env['ir.binary'].with_user(stranger)._find_record(res_id=attachment.id, field='raw'),
                   lambda: doc.evidence_ids.write(dict(file='YWJj')),
                   lambda: doc.with_user(stranger).read(['site_id']), lambda: doc.with_user(stranger).export_data(['name'])):
            with self.assertRaises(AccessError):
                fn()
        audit = self.env['gt.smc.audit'].search([('return_id', '=', doc.id)])
        self.assertEqual(set(audit.mapped('event_type')), {'return_submitted', 'return_approved'})
        decision = audit.filtered(lambda event: event.event_type == 'return_approved')
        self.assertEqual((decision.previous_state, decision.new_state, decision.user_id, decision.site_id),
                         ('submitted', 'approved', self.manager, self.site))
        self.assertEqual(decision.quantity_details[str(doc.line_ids.id)], 100)
        self.assertTrue(decision.event_datetime)
        with self.assertRaises(AccessError):
            audit.write(dict(reason='replace'))
        rec = self.reconcile()
        with self.assertRaises(AccessError):
            rec.line_ids.with_user(self.engineer).read(['estimated_discrepancy_value'])
        other = self.new_site(company_id=self.b.id, project_id=self.project_b.id, manager_id=self.admin.id,
                              supervisor_ids=[], storekeeper_ids=[], engineer_ids=[])
        for model in (self.returns, self.corrections, self.recs, self.openings):
            with self.assertRaises(UserError):
                model.create(dict(site_id=other.id, company_id=self.b.id))
        with self.assertRaises(UserError):
            self.openings.create(dict(site_id=self.site.id, effective_datetime='2001-01-01'))

    def test_reference_and_reservation(self):
        correction = self.corrections.create(dict(site_id=self.site.id, adjustment_type='issue',
            original_issue_id=self.issue.id, corrected_reference='IR 1', evidence_ids=proof(), reason='Transcription'))
        self.authorize(correction).with_user(self.manager).action_post()
        self.assertEqual(self.physical(), 1200)
        self.assertFalse(correction.sudo().picking_ids)
        self.remove(35, reserve=True)
        rec = self.reconcile()
        row = rec.line_ids
        self.assertEqual((row.physical_on_hand_qty, row.reserved_qty, row.available_qty, row.discrepancy_qty),
                         (1200, 35, 1165, 0))
        self.receive_site(self.product, 4)
        rec.action_generate()
        self.assertEqual((rec.line_ids.discrepancy_qty, rec.line_ids.unclassified_inbound_qty), (4, 4))

    def test_backend_views(self):
        from lxml import etree
        for model in ('return', 'adjustment', 'reconciliation', 'opening', 'movement.review'):
            self.assertEqual(self.env.ref(PREFIX + 'menu_' + model.replace('.', '_')).action.res_model,
                             'gt.smc.' + model)
            for user in (self.engineer, self.supervisor, self.storekeeper, self.controller, self.manager, self.admin):
                obj = self.env['gt.smc.' + model].with_user(user)
                for view in ('form', 'list', 'search'):
                    arch = etree.fromstring(obj.get_view(view_type=view)['arch'])
                    self.assertEqual(arch.tag, view)
                    if view != 'form':
                        continue
                    if model == 'return':
                        self.assertEqual(bool(arch.xpath("//button[@name='action_approve']")),
                                         user in (self.supervisor, self.manager, self.admin))
                        self.assertEqual(bool(arch.xpath("//button[@name='action_create_transfer']")),
                                         user in (self.manager, self.admin, self.storekeeper))
                    if model == 'reconciliation':
                        self.assertEqual(bool(arch.xpath("//field[@name='estimated_discrepancy_value']")),
                                         user in (self.controller, self.manager, self.admin))
        meta = self.env['gt.smc.reconciliation.line'].with_user(self.controller).fields_get()
        self.assertEqual(meta['estimated_discrepancy_value']['currency_field'], 'currency_id')
        self.assertTrue(self.returns.fields_get()['return_reason']['required'])
        self.assertIn('warehouse_id', self.site.fields_get()['return_location_id']['domain'])
        with Form(self.returns) as form:
            form.site_id = self.site.with_user(self.engineer)
            form.return_reason = 'Work complete'
            with form.line_ids.new() as line:
                line.product_id = self.product.with_user(self.engineer)
                self.assertEqual(line.product_uom_id, self.unit)
                line.requested_qty = 5
                line.return_reason = 'Unused'
        doc = form.record
        doc.action_submit()
        review = doc.with_user(self.supervisor)
        review.write({'line_ids': [fields.Command.update(doc.line_ids.id, dict(approved_qty=3))]})
        review.action_approve()
        self.assertEqual(doc.line_ids.approved_qty, 3)

    def test_review_basis_and_legacy(self):
        opening = self.openings.create(dict(site_id=self.site.id, evidence_ids=proof()))
        opening.action_submit()
        with self.assertRaises(AccessError):
            opening.with_user(self.supervisor).action_approve()
        original = self.issue.with_user(self.storekeeper).picking_ids
        native = original.browse(original.action_return()['res_id'])
        native.action_confirm()
        native.action_assign()
        self.complete(native, 4)
        with self.assertRaises(UserError):
            opening.with_user(self.manager).action_approve()
        rec = self.reconcile()
        self.assertEqual((rec.line_ids.gross_issued_qty, rec.line_ids.unclassified_outbound_qty,
                          rec.line_ids.returned_qty, rec.line_ids.discrepancy_qty), (1200, 4, 0, -4))
        review = self.env['gt.smc.movement.review'].search([('site_id', '=', self.site.id)])
        self.assertEqual(review.movement_type, 'Legacy return')
        with self.assertRaises(UserError):
            review.with_user(self.engineer).write(dict(classification='receipt'))
        with self.assertRaises(UserError):
            rec.with_user(self.manager).action_reconcile()
        with self.assertRaises(UserError):
            self.approve_return(1197, original_issue_line_id=self.issue.line_ids.id,
                                original_stock_move_id=original.move_ids.id)

    def test_external_scrap_and_adjustment(self):
        item = self.env['product.product'].create(dict(name='Unplanned', type='consu', is_storable=True))
        self.receive_site(item, 8)
        values = dict(product_id=item.id, uom_id=item.uom_id.id, location_id=self.site.location_id.id,
                      location_dest_id=self.a.scrap_location_id.id)
        scrap = self.env['stock.move'].create(dict(values, is_scrap=True, product_uom_qty=3,
            move_line_ids=[C(dict(values, quantity=3))]))
        scrap.action_scrap()
        self.assertEqual(scrap.state, 'done')
        quant = self.env['stock.quant'].search([('product_id', '=', item.id), ('location_id', '=', self.site.location_id.id)])
        quant.with_context(inventory_mode=True).inventory_quantity = 6
        quant.with_context(inventory_mode=True).action_apply_inventory()
        rec = self.reconcile()
        row = rec.line_ids.filtered(lambda x: x.product_id == item)
        self.assertEqual(row.cost_basis, 'missing')
        self.assertEqual((row.gross_wastage_qty, row.unclassified_inbound_qty, row.unclassified_outbound_qty,
                          row.physical_on_hand_qty), (0, 9, 3, 6))
        reviews = self.env['gt.smc.movement.review'].search([('site_id', '=', self.site.id)])
        self.assertEqual(set(reviews.mapped('movement_type')), {'Inventory adjustment', 'Native scrap', 'External movement'})
        rec.action_generate()
        self.assertEqual(rec.unclassified_movement_count, 3)
        with self.assertRaises(AccessError):
            self.env['gt.smc.movement.review'].with_user(self.controller).create({
                'site_id': self.site.id, 'stock_move_line_id': reviews[0].stock_move_line_id.id})

    def test_ambiguous_cost_basis(self):
        rev = self.revision(self.baseline)
        rev.write(dict(line_ids=[C(self.line_values(task_id=self.task.id, planned_qty=7, budget_unit_rate=47))]))
        rev.action_submit()
        rev.with_user(self.approver).action_approve()
        self.remove(1)
        row = self.reconcile().line_ids
        self.assertEqual((row.discrepancy_qty, row.cost_basis), (-1, 'ambiguous'))

    def test_adoption_requires_baseline(self):
        self.site = self.new_site(reconciliation_manager_id=self.controller.id,
                                  return_location_id=self.warehouse.lot_stock_id.id,
                                  return_picking_type_id=self.warehouse.int_type_id.id)
        self.receive_site(self.product, 15)
        self.site.action_activate()
        rec = self.reconcile()
        self.assertTrue(rec.missing_baseline)
        self.assertEqual(rec.line_ids.discrepancy_status, 'missing')
        with self.assertRaises(UserError):
            rec.with_user(self.manager).action_reconcile()
        self.opening()
        detail = self.env['stock.move.line'].search([('location_dest_id', '=', self.site.location_id.id),
                                                    ('state', '=', 'done')], limit=1)
        with self.assertRaisesRegex(UserError, 'approved site opening'):
            detail.write(dict(quantity=16))
        rec.action_generate()
        self.assertEqual((rec.line_ids.opening_qty, rec.line_ids.gross_issued_qty,
                          rec.line_ids.discrepancy_qty), (15, 0, 0))
        rec.with_user(self.manager).action_reconcile()
        doc = self.approve_return(15)
        doc.action_create_transfer()
        self.complete(doc.picking_ids)
        self.assertEqual(self.physical(), 0)

    def test_company_and_site_boundaries(self):
        source = self.post(self.review(60))
        adj = self.correction(source, 10)
        ret = self.request()
        rec = self.reconcile()
        for obj in (adj, ret, rec, ret.line_ids, rec.line_ids, adj.line_ids, adj.evidence_ids):
            other = obj.with_user(self.admin).with_context(allowed_company_ids=[self.b.id])
            self.assertFalse(other.search([('id', '=', obj.id)]))
            with self.assertRaises(AccessError):
                other.read(['id', 'site_id'])
        other_site = self.new_site()
        other_site.action_activate()
        with self.assertRaises(UserError):
            self.correction(source, 1, site_id=other_site.id)
        with self.assertRaises(UserError):
            self.correction(source, 1, company_id=self.b.id)
        with self.assertRaises(UserError):
            self.correction(source, 1, line_ids=[C(dict(source_id=self.issue.sudo().picking_ids.move_ids.id,
                                                       requested_reversal_qty=1))])
        self.manager.write({'group_ids': [fields.Command.link(self.env.ref(PREFIX+'group_supervisor').id)]})
        self.site.write(dict(supervisor_ids=[fields.Command.link(self.manager.id)]))
        adj.with_user(self.manager).action_submit()
        with self.assertRaisesRegex(UserError, 'independent'):
            adj.with_user(self.manager).action_approve()

    def test_closure_blockers_and_activities(self):
        site = self.site.with_user(self.manager)
        self.remove(1200)
        self.opening()
        self.reconcile().with_user(self.manager).action_reconcile()
        ret = self.request()
        for i in range(2):
            self.assertEqual(site.action_check_closure()['params']['type'], 'warning')
        self.assertEqual(len(site._closure_activity()), 1)
        with self.assertRaisesRegex(UserError, 'pending site'):
            site.action_close()
        ret.with_user(self.manager).action_cancel('Never submitted')
        draft = self.corrections.create(dict(site_id=self.site.id, adjustment_type='issue',
            original_issue_id=self.issue.id, reason='Traceability', corrected_reference='Correct reference'))
        with self.assertRaisesRegex(UserError, 'pending site'):
            site.action_close()
        draft.with_user(self.manager).action_cancel('Not needed')
        site.action_close()
        self.assertFalse(site._closure_activity())

    def test_reservations_and_partial_policy(self):
        self.site.write(dict(allow_partial_returns=False, require_return_evidence=True))
        doc = self.request(500)
        with self.assertRaises(UserError):
            doc.action_submit()
        doc.write(dict(evidence_ids=proof()))
        doc.action_submit()
        doc.with_user(self.manager).action_approve()
        doc = doc.with_user(self.storekeeper)
        doc.action_create_transfer()
        p = doc.picking_ids
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.complete(p, 300)
        self.assertEqual((self.physical(), doc.line_ids.returned_qty), (1200, 0))
        site = self.site.with_user(self.manager)
        with self.assertRaises(UserError):
            site.action_close()
        self.review(700)
        with self.assertRaises(UserError):
            self.review(1)
        self.complete(p)
        self.assertEqual(self.physical(), 700)

    def test_invalid_serial_restoration(self):
        product, lots, plan, line = self.tracked('serial')
        doc = self.entry(plan_id=plan.id, line_ids=[C(self.line(1, product_id=product.id, plan_line_id=line.id,
            allocation_ids=[C(dict(lot_id=lots[0].id, quantity=1))]))])
        doc.action_submit()
        doc.with_user(self.supervisor).action_review()
        source = self.post(doc)
        with self.assertRaises(UserError):
            self.correction(source, 0.5)
        adj = self.authorize(self.correction(source, 1))
        self.receive_site(product, 1, lots[0])
        with self.assertRaisesRegex(UserError, 'already exists'):
            adj.action_post()
        self.assertFalse(adj.picking_ids)
        self.assertEqual(adj.state, 'approved')
        adj.with_user(self.manager).action_cancel('Physically restored outside the module')

    def test_exception_never_closes_site(self):
        self.remove(1200)
        rec = self.reconcile()
        self.assertEqual(self.physical(), 0)
        self.assertEqual(rec.line_ids.discrepancy_qty, -1200)
        with self.assertRaises(UserError):
            rec.with_user(self.manager).action_close_exceptions(' ')
        rec.with_user(self.manager).action_close_exceptions('Outstanding investigation')
        with self.assertRaises(UserError):
            self.site.with_user(self.manager).action_close()
        later = self.reconcile()
        self.assertEqual(later.unclassified_movement_count, 1)
        self.assertEqual(later.line_ids.residual_discrepancy_qty, -1200)

    def test_protected_transfer_inputs(self):
        source = self.post(self.review(20))
        with self.assertRaises(UserError):
            source.picking_ids.action_return()
        doc = self.approve_return()
        doc.action_create_transfer()
        p = doc.picking_ids
        m = p.move_ids
        for obj, vals in [(m, {'gt_smc_return_line_id': False}), (m, {'product_uom_qty': 110}),
                          (m, {'location_id': self.warehouse.lot_stock_id.id}), (m, {'quantity': 101}),
                          (m.move_line_ids, {'lot_id': False}), (p, {'gt_smc_return_id': False})]:
            with self.assertRaises(UserError), self.env.cr.savepoint():
                obj.write(vals)
        with self.assertRaises(UserError):
            self.env['stock.move'].with_context(default_gt_smc_return_line_id=doc.line_ids.id).create({})
        self.assertEqual(self.physical(), 1180)
        self.assertEqual(doc.line_ids.returned_qty, 0)
