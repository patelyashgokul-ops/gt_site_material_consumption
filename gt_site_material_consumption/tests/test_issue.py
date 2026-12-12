"""Real native stock execution and role-specific authorization regression tests."""
from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import new_test_user
from psycopg2 import IntegrityError
from unittest.mock import patch
from .common import SmcCase


@tagged('post_install', '-at_install')
class TestMaterialIssue(SmcCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        group = cls.env.ref('stock.group_stock_user')
        (cls.storekeeper | cls.approver | cls.manager).write({'group_ids': [fields.Command.link(group.id)]})

    def issue(self, qty=500, **line_overrides):
        plan = self.approved()
        vals = {'plan_line_id': plan.line_ids.id, 'product_id': self.product.id,
                'product_uom_id': self.unit.id, 'requested_qty': qty}
        vals.update(line_overrides)
        return self.env['gt.smc.issue'].with_user(self.engineer).create({
            'site_id': self.site.id, 'company_id': self.a.id, 'plan_id': plan.id,
            'line_ids': [fields.Command.create(vals)]})

    def authorized(self, qty=500, **overrides):
        issue = self.issue(qty, **overrides)
        issue.action_submit()
        issue.with_user(self.approver).action_approve()
        return issue

    def receive(self, qty, product=None, lot=None):
        product = product or self.product
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': self.env.ref('stock.stock_location_suppliers').id,
            'location_dest_id': self.warehouse.lot_stock_id.id,
            'move_ids': [fields.Command.create({'product_id': product.id,
                'uom_id': product.uom_id.id, 'product_uom_qty': qty,
                'location_id': self.env.ref('stock.stock_location_suppliers').id,
                'location_dest_id': self.warehouse.lot_stock_id.id})]})
        picking.action_confirm()
        if lot:
            picking.move_line_ids.unlink()
            self.env['stock.move.line'].create({'move_id': picking.move_ids.id,
                'picking_id': picking.id, 'product_id': product.id, 'uom_id': product.uom_id.id,
                'quantity': qty, 'lot_id': lot.id, 'location_id': picking.location_id.id,
                'location_dest_id': picking.location_dest_id.id})
        else:
            picking.move_ids.quantity = qty
        picking.move_ids.picked = True
        picking.button_validate()

    def transfer(self, issue):
        issue.with_user(self.storekeeper).action_create_transfer()
        return issue.with_user(self.storekeeper).picking_ids

    def complete(self, picking, qty=None):
        if qty is not None:
            picking.move_ids.quantity = qty
        picking.move_ids.picked = True
        result = picking.button_validate()
        if isinstance(result, dict) and result.get('res_model') == 'stock.backorder.confirmation':
            self.env['stock.backorder.confirmation'].with_user(picking.env.user).with_context(result['context']).create({}).process()
        return result

    def stock(self, location):
        return sum(self.env['stock.quant'].search([('product_id', '=', self.product.id), ('location_id', '=', location.id)]).mapped('quantity'))

    def test_full_issue_and_physical_stock(self):
        self.receive(2000)
        issue = self.authorized()
        self.assertFalse(issue.sudo().picking_ids)
        picking = self.transfer(issue)
        self.assertEqual(issue.line_ids.reserved_qty, 500)
        self.assertEqual(issue.line_ids.issued_qty, 0)
        self.complete(picking)
        self.assertEqual(issue.state, 'issued')
        self.assertEqual(issue.line_ids.issued_qty, 500)
        self.assertEqual(self.stock(self.warehouse.lot_stock_id), 1500)
        self.assertEqual(self.stock(self.site.location_id), 500)
        self.assertEqual(issue.line_ids.remaining_qty, 0)
        self.assertEqual(issue.line_ids.over_plan_qty, 498)
        self.assertEqual(issue.first_issue_date, issue.last_issue_date)
        self.assertTrue(self.env['gt.smc.site.stock'].with_user(self.engineer).search([('site_id', '=', self.site.id)]))

    def test_partial_native_wizard_and_backorder(self):
        self.receive(300)
        issue = self.authorized()
        picking = self.transfer(issue)
        self.assertEqual(issue.line_ids.reserved_qty, 300)
        picking.move_ids.picked = True
        result = picking.button_validate()
        self.assertIsInstance(result, dict)
        self.assertEqual(result.get('res_model'), 'stock.backorder.confirmation')
        self.assertEqual(issue.line_ids.issued_qty, 0)
        self.env['stock.backorder.confirmation'].with_user(self.storekeeper).with_context(result['context']).create({}).process()
        self.assertEqual(issue.state, 'partially_issued')
        self.assertEqual(issue.line_ids.issued_qty, 300)
        self.assertEqual(issue.line_ids.remaining_qty, 200)
        backorder = picking.backorder_ids
        self.assertEqual(backorder.gt_smc_issue_id, issue)
        self.assertEqual(backorder.move_ids.gt_smc_issue_line_id, issue.line_ids)
        self.assertFalse(backorder.gt_smc_original_issue_id)
        self.receive(200)
        backorder.action_assign()
        self.complete(backorder)
        self.assertEqual(issue.line_ids.issued_qty, 500)
        self.assertEqual(issue.state, 'issued')

    def test_partial_closure(self):
        self.receive(700)
        issue = self.authorized(1000)
        picking = self.transfer(issue)
        self.complete(picking)
        picking.backorder_ids.action_cancel()
        self.assertEqual(issue.state, 'partially_issued')
        self.assertEqual(issue.line_ids.cancelled_qty, 300)
        self.assertEqual(issue.line_ids.remaining_qty, 0)
        with self.assertRaises(AccessError):
            issue.with_user(self.supervisor).action_close_partial('Unauthorized closure')
        issue.with_user(self.approver).action_close_partial('Remaining material no longer required')
        self.assertEqual(issue.state, 'closed_partial')
        self.assertEqual(issue.line_ids.issued_qty, 700)
        with self.assertRaises(UserError):
            issue.with_user(self.approver).action_cancel('Invalid full cancellation')

    def test_idempotent_transfer_and_cancelled_original(self):
        issue = self.authorized()
        self.transfer(issue)
        self.transfer(issue)
        self.assertEqual(len(issue.sudo().picking_ids), 1)
        issue.with_user(self.storekeeper).picking_ids.action_cancel()
        self.transfer(issue)
        self.assertEqual(len(issue.sudo().picking_ids), 1)
        self.assertEqual(issue.sudo().picking_ids.state, 'cancel')

    def test_review_permissions_and_reduction(self):
        issue = self.issue()
        with self.assertRaises(UserError):
            issue.write({'state': 'approved'})
        issue.action_submit()
        with self.assertRaises(AccessError):
            issue.action_approve()
        with self.assertRaises((AccessError, UserError)):
            issue.with_user(self.storekeeper).line_ids.write({'approved_qty': 300})
        issue.with_user(self.supervisor).line_ids.write({'approved_qty': 300})
        issue.with_user(self.supervisor).action_approve()
        self.assertEqual(issue.line_ids.approved_qty, 300)
        with self.assertRaises(UserError):
            issue.line_ids.write({'requested_qty': 600})

    def test_draft_and_reviewer_form_edits(self):
        from odoo.tests import Form
        issue = self.issue(500)
        with Form(issue) as request:
            with request.line_ids.edit(0) as line:
                line.requested_qty = 400
        self.assertEqual(issue.line_ids.approved_qty, 400)
        issue.action_submit()
        reviewer = issue.with_user(self.supervisor)
        with Form(reviewer) as review:
            with review.line_ids.edit(0) as line:
                line.approved_qty = 300
        self.assertEqual(issue.line_ids.approved_qty, 300)
        for command in (fields.Command.delete(issue.line_ids.id),
                        fields.Command.update(issue.line_ids.id, {'requested_qty': 600}),
                        fields.Command.update(issue.line_ids.id, {'approved_qty': 401})):
            with self.assertRaises(UserError):
                reviewer.write({'line_ids': [command]})
        issue.action_reset_draft()
        self.assertEqual(issue.line_ids.approved_qty, 400)
        issue.action_submit()
        reviewer.write({'line_ids': [fields.Command.update(issue.line_ids.id, {'approved_qty': 250})]})
        reviewer.action_approve()
        self.assertEqual(self.transfer(issue).move_ids.product_uom_qty, 250)

    def test_draft_cannot_preapprove_reduction(self):
        with self.assertRaises(UserError):
            self.issue(500, approved_qty=300)

    def test_stock_user_without_issue_processing_role(self):
        self.engineer.group_ids |= self.env.ref('stock.group_stock_user')
        self.receive(10)
        issue = self.authorized(10)
        picking = self.transfer(issue).with_user(self.engineer)
        for action in (picking.do_unreserve, picking.action_assign, picking.button_validate):
            with self.assertRaises(AccessError):
                action()
        with self.assertRaises(AccessError):
            picking.move_ids.quantity = 5
        with self.assertRaises(AccessError):
            picking.move_line_ids.quantity = 5
        with self.assertRaises(AccessError):
            picking.move_line_ids.unlink()
        self.assertEqual(issue.line_ids.reserved_qty, 10)
        self.assertEqual(issue.line_ids.issued_qty, 0)

    def test_over_plan_and_nonzero_site_reservation(self):
        plan = self.plan(empty=True, line_ids=[fields.Command.create(self.line_values(planned_qty=1000))])
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        self.receive(1200)
        for qty in (700, 500):
            issue = self.env['gt.smc.issue'].with_user(self.engineer).create({
                'site_id': self.site.id, 'company_id': self.a.id, 'plan_id': plan.id,
                'line_ids': [fields.Command.create({'plan_line_id': plan.line_ids.id,
                    'product_id': self.product.id, 'product_uom_id': self.unit.id, 'requested_qty': qty})]})
            issue.action_submit()
            if qty == 500:
                self.assertEqual(issue.line_ids.over_plan_qty, 200)
            issue.with_user(self.approver).action_approve()
            self.complete(self.transfer(issue))
        self.assertEqual(issue.line_ids.cumulative_gross_qty, 1200)
        self.assertEqual(issue.line_ids.over_plan_qty, 200)
        self.assertFalse(issue.line_ids.quantity_discrepancy)
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.int_type_id.id,
            'location_id': self.site.location_id.id, 'location_dest_id': self.warehouse.lot_stock_id.id,
            'move_ids': [fields.Command.create({'product_id': self.product.id, 'uom_id': self.unit.id,
                'product_uom_qty': 75, 'location_id': self.site.location_id.id,
                'location_dest_id': self.warehouse.lot_stock_id.id})]})
        picking.action_confirm()
        picking.action_assign()
        self.assertEqual(picking.move_ids.quantity, 75)
        summary = self.env['gt.smc.site.stock'].with_user(self.engineer).search([('site_id', '=', self.site.id)])
        self.assertEqual(sum(summary.mapped('quantity')), 1200)
        self.assertEqual(sum(summary.mapped('reserved_quantity')), 75)
        self.assertEqual(sum(summary.mapped('available_quantity')), 1125)
        picking.do_unreserve()
        self.assertEqual(sum(summary.mapped('reserved_quantity')), 0)
        self.assertEqual(sum(summary.mapped('available_quantity')), 1200)

    def test_negative_stock_and_overissue_rejected(self):
        self.receive(100)
        issue = self.authorized()
        picking = self.transfer(issue)
        picking.move_ids.quantity = 200
        picking.move_ids.picked = True
        with self.assertRaises(UserError):
            picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(issue.line_ids.issued_qty, 0)
        self.assertEqual(self.stock(self.site.location_id), 0)
        picking.move_ids.quantity = 501
        with self.assertRaises(UserError):
            picking.with_context(skip_backorder=True).button_validate()

    def test_inventory_identity_rpc_and_copy(self):
        issue = self.authorized()
        picking = self.transfer(issue)
        for vals in ({'gt_smc_issue_id': False}, {'location_dest_id': self.warehouse.lot_stock_id.id}):
            with self.assertRaises(UserError):
                picking.write(vals)
        with self.assertRaises(UserError):
            picking.move_ids.write({'gt_smc_issue_line_id': False})
        with self.assertRaises(UserError):
            picking.move_ids.write({'product_uom_qty': 900})
        duplicate = picking.copy()
        self.assertFalse(duplicate.gt_smc_issue_id)
        self.assertFalse(duplicate.move_ids.gt_smc_issue_line_id)
        with self.assertRaises(UserError):
            self.env['stock.picking'].with_context(default_gt_smc_issue_id=issue.id).create({'picking_type_id': self.warehouse.int_type_id.id})

    def test_unplanned_manager_only(self):
        self.site.write({'allow_unplanned_issue': True})
        issue = self.issue(is_unplanned=True, plan_line_id=False, unplanned_reason='Additional site safety material')
        issue.action_submit()
        with self.assertRaises(AccessError):
            issue.with_user(self.supervisor).action_approve()
        issue.with_user(self.approver).action_approve()
        self.assertTrue(issue.has_unplanned)

    def test_quantity_normalization(self):
        self.receive(24)
        issue = self.authorized(2, product_uom_id=self.dozen.id)
        self.assertEqual(issue.line_ids.normalized_approved_qty, 24)
        self.assertAlmostEqual(issue.line_ids.planned_qty_snapshot, 2 / 12)
        self.complete(self.transfer(issue))
        self.assertEqual(issue.line_ids.issued_qty, 2)
        self.assertEqual(issue.line_ids.normalized_issued_qty, 24)

    def test_stale_baseline(self):
        issue = self.issue()
        issue.action_submit()
        revision = self.revision(issue.plan_id.with_user(self.manager))
        revision.action_submit()
        revision.with_user(self.approver).action_approve()
        with self.assertRaises(UserError):
            issue.with_user(self.approver).action_approve()
        issue.action_reset_draft()
        issue.line_ids.unlink()
        issue.write({'plan_id': revision.id})

    def test_lot_issue_native(self):
        self.product.tracking = 'lot'
        lot = self.env['stock.lot'].create({'name': 'SMC LOT', 'product_id': self.product.id, 'company_id': self.a.id})
        second = self.env['stock.lot'].create({'name': 'SMC LOT 2', 'product_id': self.product.id, 'company_id': self.a.id})
        self.receive(6, lot=lot)
        self.receive(4, lot=second)
        issue = self.authorized(10)
        picking = self.transfer(issue)
        self.assertEqual(picking.move_line_ids.lot_id, lot | second)
        self.complete(picking)
        self.assertEqual(issue.line_ids.issued_qty, 10)

    def test_serial_issue_native(self):
        self.product.tracking = 'serial'
        lot = self.env['stock.lot'].create({'name': 'SMC SERIAL', 'product_id': self.product.id, 'company_id': self.a.id})
        self.receive(1, lot=lot)
        issue = self.authorized(1)
        self.complete(self.transfer(issue))
        self.assertEqual(issue.state, 'issued')

    def test_site_configuration_and_history(self):
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.site.write({'source_location_id': self.warehouse.view_location_id.id})
        issue = self.authorized()
        with self.assertRaises(UserError):
            self.site.write({'source_location_id': self.warehouse.lot_stock_id.id})
        with self.assertRaises(UserError):
            issue.with_user(self.approver).line_ids.write({'issued_qty': 1})

    def test_unclassified_movement(self):
        self.receive(10)
        picking = self.env['stock.picking'].create({'picking_type_id': self.warehouse.int_type_id.id,
            'location_id': self.warehouse.lot_stock_id.id, 'location_dest_id': self.site.location_id.id,
            'move_ids': [fields.Command.create({'product_id': self.product.id, 'uom_id': self.unit.id,
                'product_uom_qty': 10, 'location_id': self.warehouse.lot_stock_id.id, 'location_dest_id': self.site.location_id.id})]})
        picking.action_confirm()
        picking.action_assign()
        self.complete(picking)
        self.assertTrue(self.site.reconciliation_warning)
        self.assertEqual(self.stock(self.site.location_id), 10)

    def test_backend_issue_view_contract(self):
        for user in (self.engineer, self.supervisor, self.manager, self.storekeeper, self.controller):
            for kind in ('list', 'form', 'search'):
                result = self.env['gt.smc.issue'].with_user(user).get_view(view_type=kind)
                self.assertTrue(result['arch'])
        self.assertFalse(self.env['gt.smc.issue'].with_user(self.outsider).has_access('read'))
        self.assertFalse(self.env['gt.smc.site.stock'].with_user(self.engineer).has_access('create'))

    def test_invalid_line_contracts(self):
        plan = self.approved()
        original = {'plan_line_id': plan.line_ids.id, 'product_id': self.product.id,
                    'product_uom_id': self.unit.id, 'requested_qty': 10}
        for change in ({'requested_qty': 0}, {'requested_qty': -1}, {'requested_qty': float('nan')},
                       {'requested_qty': float('inf')}, {'requested_qty': 0.000001},
                       {'approved_qty': 11}, {'approved_qty': 0},
                       {'product_uom_id': self.incompatible.id}, {'product_id': self.service.id},
                       {'task_id': self.task_b.id}, {'plan_line_id': False},
                       {'is_unplanned': True, 'plan_line_id': False, 'unplanned_reason': 'Disabled'}):
            with self.subTest(change=change), self.assertRaises((UserError, ValidationError, AccessError)), self.env.cr.savepoint():
                self.env['gt.smc.issue'].with_user(self.engineer).create({'site_id': self.site.id,
                    'company_id': self.a.id, 'plan_id': plan.id,
                    'line_ids': [fields.Command.create(dict(original, **change))]})
        with self.assertRaises((IntegrityError, ValidationError)), self.env.cr.savepoint():
            self.env['gt.smc.issue'].with_user(self.engineer).create({'site_id': self.site.id,
                'company_id': self.a.id, 'plan_id': plan.id,
                'line_ids': [fields.Command.create(original), fields.Command.create(original)]})

    def test_empty_self_approval_and_rejection(self):
        plan = self.approved()
        issue = self.env['gt.smc.issue'].with_user(self.manager).create({'site_id': self.site.id,
            'company_id': self.a.id, 'plan_id': plan.id})
        with self.assertRaises(UserError):
            issue.action_submit()
        self.env['gt.smc.issue.line'].with_user(self.manager).create({'issue_id': issue.id,
            'plan_line_id': plan.line_ids.id, 'product_id': self.product.id,
            'product_uom_id': self.unit.id, 'requested_qty': 1})
        issue.action_submit()
        with self.assertRaises(UserError):
            issue.action_approve()
        with self.assertRaises(UserError):
            issue.with_user(self.approver).action_reject(' ')
        issue.with_user(self.approver).action_reject('Correct quantities')
        self.assertEqual(issue.rejected_by, self.approver)
        issue.action_reset_draft()
        self.assertEqual(issue.state, 'draft')

    def test_multiple_backorders_and_audit(self):
        self.receive(100)
        issue = self.authorized(500)
        first = self.transfer(issue)
        self.complete(first)
        self.receive(200)
        second = first.backorder_ids
        second.action_assign()
        self.complete(second)
        third = second.backorder_ids
        self.assertEqual(issue.line_ids.issued_qty, 300)
        self.assertEqual(issue.line_ids.remaining_qty, 200)
        self.receive(200)
        third.action_assign()
        self.complete(third)
        self.assertEqual(issue.line_ids.issued_qty, 500)
        self.assertEqual(len(issue.sudo().picking_ids), 3)
        audit = self.env['gt.smc.audit'].search([('issue_id', '=', issue.id)])
        self.assertEqual(len(audit.filtered(lambda a: a.event_type == 'backorder_created')), 2)
        self.assertEqual(len(audit.filtered(lambda a: a.event_type == 'transfer_completed')), 1)
        self.assertFalse(issue.sudo().activity_ids)

    def test_cancel_backorder_wizard(self):
        self.receive(300)
        issue = self.authorized(500)
        picking = self.transfer(issue)
        picking.move_ids.picked = True
        result = picking.button_validate()
        self.env['stock.backorder.confirmation'].with_user(self.storekeeper).with_context(result['context']).create({}).process_cancel_backorder()
        self.assertEqual(issue.state, 'partially_issued')
        self.assertEqual(issue.line_ids.issued_qty, 300)
        self.assertEqual(issue.line_ids.cancelled_qty, 200)
        self.assertEqual(issue.line_ids.remaining_qty, 0)

    def test_transfer_creation_atomicity(self):
        issue = self.authorized()
        before = self.env['gt.smc.audit'].search_count([('issue_id', '=', issue.id)])
        def failed(record, *args, **kwargs):
            raise UserError('Injected reservation failure')
        with patch.object(type(self.env['stock.picking']), 'action_assign', failed):
            with self.assertRaises(UserError):
                self.transfer(issue)
        self.assertEqual(issue.state, 'approved')
        self.assertFalse(issue.sudo().picking_ids)
        self.assertEqual(self.env['gt.smc.audit'].search_count([('issue_id', '=', issue.id)]), before)

    def test_pending_closure_and_unfulfilled_cancellation(self):
        issue = self.authorized()
        with self.assertRaises(UserError):
            self.site.action_close()
        with self.assertRaises(AccessError):
            issue.action_create_transfer()
        picking = self.transfer(issue)
        issue.with_user(self.approver).action_cancel('Material no longer required')
        self.assertEqual(picking.state, 'cancel')
        self.assertEqual(issue.state, 'cancelled')
        self.assertEqual(issue.line_ids.cancelled_qty, 500)

    def test_cross_company_and_other_site_visibility(self):
        issue = self.authorized()
        other = self.new_site()
        other.action_activate()
        with self.assertRaises(AccessError):
            issue.with_user(self.outsider).read(['name'])
        self.receive(5)
        self.complete(self.transfer(issue), 5)
        self.assertFalse(self.env['gt.smc.site.stock'].with_user(self.engineer).search([('site_id', '=', other.id)]))
        with self.assertRaises((AccessError, UserError, ValidationError)), self.env.cr.savepoint():
            self.env['gt.smc.issue'].with_user(self.engineer).create({'site_id': self.site.id,
                'company_id': self.b.id, 'plan_id': issue.plan_id.id})
        with self.assertRaises(UserError):
            issue.with_user(self.storekeeper).picking_ids.move_ids.write({'company_id': self.b.id})

    def test_future_plan_and_missing_plan(self):
        from datetime import timedelta
        plan = self.plan(effective_date=fields.Date.context_today(self.site) + timedelta(days=1))
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        issue = self.env['gt.smc.issue'].with_user(self.engineer).create({'site_id': self.site.id,
            'company_id': self.a.id, 'plan_id': plan.id,
            'line_ids': [fields.Command.create({'plan_line_id': plan.line_ids.id, 'product_id': self.product.id,
                'product_uom_id': self.unit.id, 'requested_qty': 10})]})
        with self.assertRaises(UserError):
            issue.action_submit()
        with self.assertRaises((IntegrityError, UserError, ValidationError)), self.env.cr.savepoint():
            self.env['gt.smc.issue'].with_user(self.engineer).create({'site_id': self.site.id,
                'company_id': self.a.id, 'plan_id': False})

    def test_invalid_inventory_details(self):
        self.receive(10)
        issue = self.authorized(10)
        picking = self.transfer(issue)
        ml = picking.move_line_ids
        for vals in ({'location_id': self.site.location_id.id}, {'location_dest_id': self.warehouse.lot_stock_id.id},
                     {'product_id': self.service.id}):
            with self.assertRaises((UserError, ValidationError)), self.env.cr.savepoint():
                ml.write(vals)
        with self.assertRaises(UserError):
            self.env['stock.move'].with_user(self.storekeeper).create({'picking_id': picking.id,
                'product_id': self.product.id, 'uom_id': self.unit.id, 'product_uom_qty': 1,
                'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id})

    def test_history_survives_new_plan(self):
        issue = self.authorized(10)
        original = issue.plan_id
        revision = self.revision(original.with_user(self.manager))
        revision.line_ids.write({'planned_qty': 15})
        revision.action_submit()
        revision.with_user(self.approver).action_approve()
        self.receive(10)
        self.complete(self.transfer(issue))
        self.assertEqual(issue.plan_id, original)
        self.assertEqual(issue.line_ids.planned_qty_snapshot, 2)

    def test_native_return_preserves_gross_issue(self):
        self.receive(10)
        issue = self.authorized(10)
        picking = self.transfer(issue)
        self.complete(picking)
        action = picking.action_return()
        returned = self.env['stock.picking'].with_user(self.storekeeper).browse(action['res_id'])
        self.assertFalse(returned.gt_smc_issue_id)
        returned.action_confirm()
        returned.action_assign()
        returned.move_ids.quantity = 4
        self.complete(returned)
        self.assertEqual(issue.line_ids.issued_qty, 10)
        self.assertEqual(self.stock(self.site.location_id), 6)
        self.assertTrue(self.site.reconciliation_warning)

    def test_existing_legacy_site_requires_configuration(self):
        site = self.new_site(source_location_id=False, issue_picking_type_id=False)
        self.assertTrue(site.read(['name']))
        with self.assertRaises(ValidationError):
            site.action_activate()

    def test_wrong_operation_and_unsafe_subtree(self):
        for vals in ({'issue_picking_type_id': self.warehouse.in_type_id.id},
                     {'source_location_id': self.site.location_id.id},
                     {'source_location_id': self.warehouse.view_location_id.id}):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.site.write(vals)
        safe = self.env['stock.location'].create({'name': 'Internal parent', 'company_id': self.a.id,
            'usage': 'internal', 'location_id': self.warehouse.view_location_id.id})
        nested = self.new_site(location_id=self.env['stock.location'].create({'name': 'Nested site', 'company_id': self.a.id,
            'usage': 'internal', 'location_id': safe.id}).id)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.site.write({'source_location_id': safe.id})

    def test_invalid_lot_and_duplicate_serial(self):
        self.product.tracking = 'serial'
        lots = self.env['stock.lot'].create([{'name': 'SMC S'+str(n), 'product_id': self.product.id, 'company_id': self.a.id} for n in range(2)])
        for lot in lots:
            self.receive(1, lot=lot)
        issue = self.authorized(2)
        picking = self.transfer(issue)
        other_product = self.env['product.product'].create({'name': 'Other tracked material', 'type': 'consu', 'is_storable': True, 'tracking': 'lot'})
        wrong = self.env['stock.lot'].create({'name': 'Wrong lot', 'product_id': other_product.id, 'company_id': self.a.id})
        with self.assertRaises((UserError, ValidationError)), self.env.cr.savepoint():
            picking.move_line_ids[:1].lot_id = wrong
        picking.move_line_ids[-1].lot_id = picking.move_line_ids[:1].lot_id
        with self.assertRaises((UserError, ValidationError)), self.env.cr.savepoint():
            self.complete(picking)
        self.assertEqual(issue.line_ids.issued_qty, 0)

    def test_missing_unplanned_reason_and_activities(self):
        self.site.allow_unplanned_issue = True
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.issue(is_unplanned=True, plan_line_id=False)
        issue = self.issue()
        issue.action_submit()
        count = len(issue.sudo().activity_ids)
        with self.assertRaises(UserError):
            issue.action_submit()
        self.assertEqual(len(issue.sudo().activity_ids), count)
        self.assertTrue(count)
        self.assertNotIn(issue.requested_by.id, issue.sudo().activity_ids.user_id.ids)

    def test_full_multicompany_issue_isolation(self):
        prefix = 'gt_site_material_consumption.'
        def user(login, roles):
            return new_test_user(self.env, login='smc_p2_b_'+login, company_id=self.b.id,
                company_ids=[fields.Command.set(self.b.ids)],
                groups=','.join(prefix+'group_'+r for r in roles))
        manager = user('manager', ('manager',))
        reviewer = user('reviewer', ('manager', 'supervisor'))
        engineer = user('engineer', ('engineer',))
        keeper = user('keeper', ('storekeeper',))
        keeper.group_ids |= self.env.ref('stock.group_stock_user')
        site = self.new_site(company_id=self.b.id, manager_id=manager.id,
            supervisor_ids=[fields.Command.set(reviewer.ids)], engineer_ids=[fields.Command.set(engineer.ids)],
            storekeeper_ids=[fields.Command.set(keeper.ids)])
        site.action_activate()
        ctx = {'allowed_company_ids': self.b.ids}
        plan = self.env['gt.smc.plan'].with_user(manager).with_context(ctx).create({
            'site_id': site.id, 'company_id': self.b.id,
            'line_ids': [fields.Command.create(self.line_values(planned_qty=10))]})
        plan.action_submit()
        plan.with_user(reviewer).action_approve()
        issue = self.env['gt.smc.issue'].with_user(engineer).with_context(ctx).create({
            'site_id': site.id, 'company_id': self.b.id, 'plan_id': plan.id,
            'line_ids': [fields.Command.create({'plan_line_id': plan.line_ids.id, 'product_id': self.product.id,
                'product_uom_id': self.unit.id, 'requested_qty': 10})]})
        issue.action_submit()
        issue.with_user(reviewer).action_approve()
        receipt = self.env['stock.picking'].with_company(self.b).create({'company_id': self.b.id,
            'picking_type_id': self.warehouse_b.in_type_id.id, 'location_id': self.env.ref('stock.stock_location_suppliers').id,
            'location_dest_id': self.warehouse_b.lot_stock_id.id,
            'move_ids': [fields.Command.create({'product_id': self.product.id, 'uom_id': self.unit.id,
                'company_id': self.b.id, 'product_uom_qty': 10, 'location_id': self.env.ref('stock.stock_location_suppliers').id,
                'location_dest_id': self.warehouse_b.lot_stock_id.id})]})
        receipt.action_confirm()
        receipt.move_ids.quantity = 10
        receipt.move_ids.picked = True
        receipt.button_validate()
        issue.with_user(keeper).action_create_transfer()
        picking = issue.with_user(keeper).picking_ids
        self.complete(picking)
        self.assertEqual(issue.line_ids.issued_qty, 10)
        with self.assertRaises(AccessError):
            issue.with_user(self.engineer).with_context(allowed_company_ids=self.a.ids).read(['name'])
        with self.assertRaises(AccessError):
            picking.with_user(self.storekeeper).with_context(allowed_company_ids=self.a.ids).read(['name'])
        self.assertFalse(self.env['gt.smc.site.stock'].with_user(self.engineer).search([('site_id', '=', site.id)]))
        self.assertEqual(sum(self.env['gt.smc.site.stock'].with_user(engineer).with_context(ctx).search([('site_id', '=', site.id)]).mapped('quantity')), 10)

    def test_same_company_other_site_stock_hidden(self):
        other = self.new_site(engineer_ids=[fields.Command.clear()], storekeeper_ids=[fields.Command.clear()])
        other.action_activate()
        plan = self.plan(site_id=other.id)
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        issue = self.env['gt.smc.issue'].with_user(self.manager).create({'site_id': other.id,
            'company_id': self.a.id, 'plan_id': plan.id,
            'line_ids': [fields.Command.create({'plan_line_id': plan.line_ids.id, 'product_id': self.product.id,
                'product_uom_id': self.unit.id, 'requested_qty': 10})]})
        issue.action_submit()
        issue.with_user(self.approver).action_approve()
        self.receive(10)
        issue.action_create_transfer()
        self.complete(issue.picking_ids)
        self.assertEqual(self.stock(other.location_id), 10)
        with self.assertRaises(AccessError):
            issue.with_user(self.engineer).read(['name'])
        with self.assertRaises(AccessError):
            issue.picking_ids.with_user(self.storekeeper).read(['name'])
        self.assertFalse(self.env['gt.smc.site.stock'].with_user(self.engineer).search([('site_id', '=', other.id)]))

    def test_backend_form_onchange_and_stock_summary(self):
        from odoo.tests import Form
        plan = self.approved()
        with Form(self.env['gt.smc.issue'].with_user(self.engineer)) as form:
            form.site_id = self.site.with_user(self.engineer)
            form.plan_id = plan.with_user(self.engineer)
            with form.line_ids.new() as line:
                line.plan_line_id = plan.with_user(self.engineer).line_ids
                self.assertEqual(line.product_id, self.product.with_user(self.engineer))
                self.assertEqual(line.product_uom_id, self.unit.with_user(self.engineer))
                line.requested_qty = 5
        issue = form.record
        self.assertEqual(issue.line_ids.approved_qty, 5)
        issue.action_submit()
        issue.with_user(self.approver).action_approve()
        self.receive(5)
        self.complete(self.transfer(issue))
        summary = self.env['gt.smc.site.stock'].with_user(self.engineer).search([('site_id', '=', self.site.id)])
        data = summary.read(['quantity', 'reserved_quantity', 'available_quantity', 'product_uom_id', 'lot_name'])
        self.assertEqual(sum(d['quantity'] for d in data), 5)
        self.assertEqual(sum(d['reserved_quantity'] for d in data), 0)
        self.assertEqual(sum(d['available_quantity'] for d in data), 5)

    def test_closed_site_and_consignment(self):
        issue = self.authorized(10)
        owner = self.env['res.partner'].create({'name': 'SMC Stock Owner'})
        receipt = self.env['stock.picking'].create({'picking_type_id': self.warehouse.in_type_id.id,
            'owner_id': owner.id, 'location_id': self.env.ref('stock.stock_location_suppliers').id,
            'location_dest_id': self.warehouse.lot_stock_id.id,
            'move_ids': [fields.Command.create({'product_id': self.product.id, 'uom_id': self.unit.id,
                'product_uom_qty': 10, 'location_id': self.env.ref('stock.stock_location_suppliers').id,
                'location_dest_id': self.warehouse.lot_stock_id.id})]})
        receipt.action_confirm()
        receipt.move_ids.quantity = 10
        receipt.move_ids.picked = True
        receipt.button_validate()
        self.assertEqual(issue.line_ids.available_qty, 0)
        with self.assertRaises(UserError):
            self.transfer(issue)
        self.assertFalse(issue.sudo().picking_ids)
        issue.with_user(self.approver).action_cancel('No eligible company-owned stock')
        self.site.action_close()
        with self.assertRaises(UserError):
            self.env['gt.smc.issue'].with_user(self.engineer).create({'site_id': self.site.id,
                'company_id': self.a.id, 'plan_id': issue.plan_id.id})

    def test_task_specific_plan_comparisons(self):
        second_task = self.env['project.task'].create({'name': 'Second material task', 'project_id': self.project.id})
        plan = self.plan(empty=True, line_ids=[fields.Command.create(self.line_values(task_id=task.id)) for task in (self.task, second_task)])
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        for plan_line in plan.line_ids:
            issue = self.env['gt.smc.issue'].with_user(self.engineer).create({'site_id': self.site.id,
                'company_id': self.a.id, 'plan_id': plan.id,
                'line_ids': [fields.Command.create({'plan_line_id': plan_line.id, 'task_id': plan_line.task_id.id,
                    'product_id': self.product.id, 'product_uom_id': self.unit.id, 'requested_qty': 2})]})
            issue.action_submit()
            issue.with_user(self.approver).action_approve()
            self.assertEqual(issue.line_ids.over_plan_qty, 0)
            self.assertEqual(issue.line_ids.outstanding_approved_qty, 2)
