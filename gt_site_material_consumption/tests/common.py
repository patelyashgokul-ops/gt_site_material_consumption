"""Reusable real-ORM phase-one fixtures; no customer database or browser access."""
from odoo import fields
from odoo.tests.common import TransactionCase, new_test_user

PREFIX = 'gt_site_material_consumption.'


class SmcCase(TransactionCase):
    company_currency = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.a = cls.env.company
        if cls.company_currency:
            currency = cls.env.ref(cls.company_currency)
            currency.active = True
            cls.a = cls.env['res.company'].create(dict(name='Test Construction Company', currency_id=currency.id))
        cls.b = cls.env['res.company'].create({'name': 'SMC Second Company'})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.a.id]))
        cls.unit = cls.env.ref('uom.product_uom_unit')
        cls.dozen = cls.env['uom.uom'].create({'name': 'SMC dozen', 'relative_uom_id': cls.unit.id, 'relative_factor': 12})
        cls.incompatible = cls.env['uom.uom'].create({'name': 'SMC Other Reference'})
        cls.product = cls.env['product.product'].create({'name': 'SMC Material', 'type': 'consu', 'is_storable': True, 'uom_id': cls.unit.id})
        cls.service = cls.env['product.product'].create({'name': 'SMC Service', 'type': 'service'})
        cls.project = cls.env['project.project'].create({'name': 'SMC Project A', 'company_id': cls.a.id, 'privacy_visibility': 'employees'})
        cls.project_b = cls.env['project.project'].create({'name': 'SMC Project B', 'company_id': cls.b.id, 'privacy_visibility': 'employees'})
        cls.task = cls.env['project.task'].create({'name': 'SMC Task A', 'project_id': cls.project.id})
        cls.task_b = cls.env['project.task'].create({'name': 'SMC Task B', 'project_id': cls.project_b.id})
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.a.id)], limit=1)
        cls.warehouse_b = cls.env['stock.warehouse'].search([('company_id', '=', cls.b.id)], limit=1)
        (cls.warehouse | cls.warehouse_b).mapped('int_type_id').active = True
        def user(login, roles, companies=None):
            return new_test_user(cls.env, login='smc_'+login, groups=','.join(PREFIX+'group_'+r for r in roles), company_id=cls.a.id, company_ids=[fields.Command.set((companies or cls.a).ids)])
        cls.manager = user('manager', ['manager'])
        cls.approver = user('approver', ['manager', 'supervisor'])
        cls.engineer = user('engineer', ['engineer'])
        cls.supervisor = user('supervisor', ['supervisor'])
        cls.storekeeper = user('storekeeper', ['storekeeper'])
        cls.controller = user('controller', ['controller'])
        cls.admin = user('administrator', ['admin'], cls.a | cls.b)
        cls.outsider = new_test_user(cls.env, login='smc_outsider', groups='base.group_user', company_id=cls.a.id)
        cls.site = cls.new_site()
        cls.site.action_activate()

    @classmethod
    def new_site(cls, **overrides):
        count = cls.env['gt.smc.site'].with_context(active_test=False).search_count([])
        company = cls.env['res.company'].browse(overrides.get('company_id', cls.a.id))
        warehouse = cls.warehouse if company == cls.a else cls.warehouse_b
        location = cls.env['stock.location'].create({'name': 'SMC Site '+str(count), 'usage': 'internal', 'company_id': company.id, 'location_id': warehouse.view_location_id.id})
        values = {'name': 'SMC Site '+str(count), 'code': 'SITE'+str(count), 'company_id': company.id, 'project_id': cls.project.id if company == cls.a else cls.project_b.id, 'warehouse_id': warehouse.id, 'location_id': location.id, 'manager_id': cls.manager.id, 'supervisor_ids': [fields.Command.set((cls.approver|cls.supervisor).ids)], 'engineer_ids': [fields.Command.set(cls.engineer.ids)], 'storekeeper_ids': [fields.Command.set(cls.storekeeper.ids)]}
        values.update(overrides)
        values.setdefault('source_location_id', warehouse.lot_stock_id.id)
        values.setdefault('issue_picking_type_id', warehouse.int_type_id.id)
        return cls.env['gt.smc.site'].with_user(cls.admin).with_context(allowed_company_ids=[cls.a.id, cls.b.id]).create(values).with_context(allowed_company_ids=[company.id])

    def line_values(self, **overrides):
        vals={'product_id':self.product.id,'product_uom_id':self.unit.id,'planned_qty':2,'budget_unit_rate':5}
        vals.update(overrides)
        return vals

    def plan(self, empty=False, **overrides):
        vals={'site_id':self.site.id,'company_id':self.a.id}
        if not empty:
            vals['line_ids']=[fields.Command.create(self.line_values())]
        vals.update(overrides)
        return self.env['gt.smc.plan'].with_user(self.manager).create(vals)

    def approved(self):
        plan=self.plan()
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        return plan

    def close_reconciled(self):
        """Existing closure scenarios now require a real reviewed balance."""
        self.site.write(dict(reconciliation_manager_id=self.controller.id))
        doc = self.env['gt.smc.reconciliation'].with_user(self.controller).create({'site_id': self.site.id})
        doc.action_generate()
        for review in self.env['gt.smc.movement.review'].with_user(self.controller).search([('site_id', '=', self.site.id)]):
            review.write(dict(explanation='Verified test stock removal', classification='transfer',
                              evidence_ids=[fields.Command.create(dict(filename='check.txt', file='Y2hlY2s='))]))
            review.action_submit()
            review.with_user(self.manager).action_approve()
        doc.action_generate()
        doc.with_user(self.manager).action_reconcile()
        self.site.with_user(self.manager).action_close()

    def revision(self, plan=None):
        plan=plan or self.approved()
        action=plan.action_create_revision('Revised material requirements')
        return self.env['gt.smc.plan'].with_user(self.manager).browse(action['res_id'])
