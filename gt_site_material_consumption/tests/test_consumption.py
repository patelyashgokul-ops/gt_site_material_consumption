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
