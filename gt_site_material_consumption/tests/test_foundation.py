import math
from psycopg2 import IntegrityError
from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from .common import SmcCase, PREFIX


@tagged('post_install', '-at_install')
class TestFoundation(SmcCase):
    def denied(self, call, exception=(AccessError, UserError, ValidationError, IntegrityError)):
        with self.assertRaises(exception), self.cr.savepoint():
            call()

    def test_T01_install(self):
        self.assertEqual(self.env['ir.module.module'].search([('name','=','gt_site_material_consumption')]).state,'installed')

    def test_T02_site(self):
        self.assertEqual(self.new_site().state,'draft')

    def test_T03_missing_company(self):
        self.denied(lambda:self.new_site(company_id=False))

    def test_T04_cross_project(self):
        self.denied(lambda:self.new_site(project_id=self.project_b.id))

    def test_T05_cross_warehouse(self):
        self.denied(lambda:self.new_site(warehouse_id=self.warehouse_b.id))

    def test_T06_location(self):
        for vals in ({'location_id':self.warehouse.lot_stock_id.id}, {'location_id':self.warehouse.view_location_id.id}):
            self.denied(lambda:self.new_site(**vals))
        neutral=self.env['stock.location'].create({'name':'Neutral','usage':'internal','company_id':False})
        self.denied(lambda:self.new_site(location_id=neutral.id))
        self.denied(lambda:self.env['stock.location'].create({'name':'Child','location_id':self.site.location_id.id}))

    def test_T07_duplicate_location(self):
        self.denied(lambda:self.new_site(location_id=self.site.location_id.id))

    def test_T08_duplicate_code(self):
        self.denied(lambda:self.new_site(code=self.site.code))

    def test_T09_dates(self):
        self.denied(lambda:self.new_site(date_start='2026-12-12',date_end='2026-12-11'))

    def test_T10_tolerance(self):
        for value in (-1,101,math.inf,math.nan):
            self.denied(lambda:self.new_site(consumption_tolerance=value))

    def test_T11_unauthorized_activation(self):
        site=self.new_site()
        for user in (self.engineer,self.supervisor,self.storekeeper,self.controller,self.outsider):
            self.denied(lambda:site.with_user(user).action_activate())

    def test_T12_plan(self):
        self.assertEqual(self.plan().state,'draft')

    def test_T13_quantity(self):
        for value in (0,-1,math.inf,math.nan):
            self.denied(lambda:self.plan(line_ids=[fields.Command.create(self.line_values(planned_qty=value))]))

    def test_T14_rate(self):
        for value in (-1,math.inf,math.nan):
            self.denied(lambda:self.plan(line_ids=[fields.Command.create(self.line_values(budget_unit_rate=value))]))

    def test_T15_product(self):
        self.denied(lambda:self.plan(line_ids=[fields.Command.create(self.line_values(product_id=self.service.id))]))

    def test_T16_uom(self):
        self.denied(lambda:self.plan(line_ids=[fields.Command.create(self.line_values(product_uom_id=self.incompatible.id))]))

    def test_T17_quantity_normalization(self):
        plan=self.plan(line_ids=[fields.Command.create(self.line_values(product_uom_id=self.dozen.id,planned_qty=2.12345))])
        self.assertAlmostEqual(plan.line_ids.normalized_qty,25.4814)

    def test_T18_rate_normalization(self):
        plan=self.plan(line_ids=[fields.Command.create(self.line_values(product_uom_id=self.dozen.id,budget_unit_rate=60))])
        self.assertEqual(plan.line_ids.normalized_budget_rate,5)

    def test_T19_duplicate_lines(self):
        for task in (False,self.task.id):
            self.denied(lambda:self.plan(line_ids=[fields.Command.create(self.line_values(task_id=task)),fields.Command.create(self.line_values(task_id=task))]))

    def test_T20_task(self):
        self.denied(lambda:self.plan(line_ids=[fields.Command.create(self.line_values(task_id=self.task_b.id))]))

    def test_T21_cost(self):
        plan=self.plan()
        self.assertEqual(plan.total_planned_cost,10)
        self.assertEqual(plan.line_ids.planned_subtotal,10)

    def test_T22_submit(self):
        plan=self.plan()
        plan.action_submit()
        self.assertEqual(plan.submitted_by,self.manager)
        self.assertTrue(plan.submitted_at)
        self.assertEqual(plan.state,'submitted')

    def test_T23_empty_submit(self):
        self.denied(lambda:self.plan(empty=True).action_submit())

    def test_T24_unauthorized_approve(self):
        plan=self.plan()
        plan.action_submit()
        for user in (self.engineer,self.supervisor,self.storekeeper,self.controller,self.outsider):
            self.denied(lambda:plan.with_user(user).action_approve())

    def test_T25_self_approve(self):
        plan=self.plan()
        plan.action_submit()
        self.denied(plan.action_approve)

    def test_T26_approve(self):
        plan=self.approved()
        self.assertEqual(plan.state,'approved')
        self.assertEqual(plan.approved_by,self.approver)
        self.assertTrue(plan.approved_at)

    def test_T27_header_immutable(self):
        self.denied(lambda:self.approved().write({'notes':'changed'}))

    def test_T28_line_immutable(self):
        self.denied(lambda:self.approved().line_ids.write({'planned_qty':999}))

    def test_T29_child_create(self):
        plan=self.approved()
        self.denied(lambda:self.env['gt.smc.plan.line'].with_user(self.manager).create(dict(self.line_values(),plan_id=plan.id)))
        self.denied(lambda:plan.write({'line_ids':[fields.Command.create(self.line_values())]}))

    def test_T30_child_delete(self):
        self.denied(lambda:self.approved().line_ids.unlink())

    def test_T31_state_and_metadata_bypass(self):
        plan=self.plan()
        for field,value in [('state','approved'),('approved_by',self.approver.id),('revision_number',2),('requested_by',self.approver.id)]:
            self.denied(lambda:plan.with_context(smc_trusted=True).write({field:value}))
        self.denied(lambda:self.plan(state='approved'))
        self.denied(lambda:self.site.write({'state':'closed'}))

    def test_T32_revision(self):
        old=self.approved()
        rev=self.revision(old)
        self.assertEqual(rev.previous_revision_id,old)
        self.assertEqual(rev.revision_number,2)
        self.assertEqual(rev.state,'draft')
        self.assertEqual(rev.line_ids.planned_qty,old.line_ids.planned_qty)

    def test_T33_history(self):
        old=self.approved()
        rev=self.revision(old)
        rev.line_ids.write({'planned_qty':100})
        self.assertEqual(old.line_ids.planned_qty,2)
        self.assertEqual(old.state,'approved')

    def test_T34_supersession(self):
        old=self.approved()
        rev=self.revision(old)
        rev.action_submit()
        rev.with_user(self.approver).action_approve()
        self.assertEqual(old.state,'superseded')
        self.assertEqual(rev.state,'approved')
        self.denied(lambda:old.line_ids.write({'notes':'changed'}))

    def test_T35_failed_revision_rollback(self):
        old=self.approved()
        rev=self.revision(old)
        rev.action_submit()
        self.denied(rev.action_approve)
        self.assertEqual(old.state,'approved')
        self.assertEqual(rev.state,'submitted')
        self.assertFalse(rev.approved_at)

    def test_T36_unique_current_database(self):
        old=self.approved()
        rev=self.revision(old)
        # Exercise the database index itself, independently of Python guards.
        from psycopg2 import IntegrityError
        with self.assertRaises(IntegrityError),self.cr.savepoint():
            self.cr.execute("UPDATE gt_smc_plan SET state='approved' WHERE id=%s",[rev.id])
        self.assertEqual(old.state,'approved')

    def test_T37_stale_revision(self):
        old=self.approved()
        rev=self.revision(old)
        rev.action_submit()
        # Simulate a stale baseline using SQL only inside the rolled-back test.
        self.cr.execute("UPDATE gt_smc_plan SET state='superseded' WHERE id=%s",[old.id])
        old.invalidate_recordset()
        self.denied(lambda:rev.with_user(self.approver).action_approve())

    def test_T38_company_isolation(self):
        site=self.new_site(company_id=self.b.id,manager_id=self.admin.id,supervisor_ids=[],engineer_ids=[],storekeeper_ids=[])
        self.denied(lambda:site.with_user(self.manager).with_context(allowed_company_ids=[self.a.id]).read(['name']))
        self.assertFalse(self.env['gt.smc.site'].with_user(self.manager).search([('id','=',site.id)]))

    def test_T39_assignment(self):
        other=self.new_site(manager_id=self.admin.id,supervisor_ids=[],engineer_ids=[],storekeeper_ids=[])
        self.denied(lambda:other.with_user(self.engineer).read(['name']))
        self.denied(lambda:other.with_user(self.manager).action_activate())
        self.assertEqual(self.site.with_user(self.engineer).name,self.site.name)

    def test_T40_financial_access(self):
        plan=self.plan()
        for user in (self.engineer,self.supervisor,self.storekeeper):
            self.denied(lambda:plan.with_user(user).read(['total_planned_cost']),AccessError)
            self.denied(lambda:plan.line_ids.with_user(user).read(['budget_unit_rate']),AccessError)
            self.assertNotIn('budget_unit_rate',plan.line_ids.with_user(user).fields_get())
        self.assertEqual(plan.with_user(self.controller).total_planned_cost,10)

    def test_T41_audit(self):
        plan=self.approved()
        audit=self.env['gt.smc.audit'].search([('plan_id','=',plan.id),('event_type','=','plan_approved')])
        self.assertEqual(len(audit),1)
        self.assertEqual(audit.user_id,self.approver)
        self.assertEqual((audit.previous_state,audit.new_state),('submitted','approved'))
        self.assertEqual(audit.company_id,self.a)

    def test_T42_audit_tamper(self):
        plan=self.approved()
        audit=self.env['gt.smc.audit'].search([('plan_id','=',plan.id)],limit=1)
        self.denied(lambda:audit.write({'reason':'tampered'}),AccessError)
        self.denied(audit.unlink,AccessError)
        self.denied(lambda:self.env['gt.smc.audit'].with_user(self.manager).create({}),AccessError)

    def test_T43_delete_approved(self):
        self.denied(self.approved().unlink)

    def test_T44_no_stock(self):
        before=(self.env['stock.move'].search_count([]),self.env['stock.quant'].search_count([]))
        self.approved()
        self.assertEqual(before,(self.env['stock.move'].search_count([]),self.env['stock.quant'].search_count([])))

    def test_T45_closed_site(self):
        self.site.action_close()
        self.denied(self.plan)
        self.denied(self.site.action_activate)

    def test_T48_batch_protection(self):
        plan=self.approved()
        rev=self.revision(plan)
        self.denied(lambda:(plan|rev).write({'notes':'batch'}))
        self.assertFalse(rev.notes)
        self.denied(lambda:(plan.line_ids|rev.line_ids).unlink())
        self.assertTrue(rev.line_ids.exists())

    def test_T49_rejection_reason(self):
        plan=self.plan()
        plan.action_submit()
        self.denied(lambda:plan.with_user(self.approver).action_reject(' '))
        plan.with_user(self.approver).action_reject('Needs review')
        self.assertEqual(plan.rejection_reason,'Needs review')
        plan.action_reset_draft()
        self.assertEqual(plan.state,'draft')

    def test_backend_ui_contract(self):
        from lxml import etree
        for user in (self.engineer,self.supervisor,self.storekeeper,self.manager,self.controller,self.admin):
            for model,view in [('gt.smc.site','view_site_form'),('gt.smc.plan','view_plan_form')]:
                data=self.env[model].with_user(user).get_view(self.env.ref(PREFIX+view).id,'form')
                arch=etree.fromstring(data['arch'])
                self.assertTrue(arch.xpath('//field[@name="state"]'))
                if user in (self.engineer,self.supervisor,self.storekeeper):
                    self.assertFalse(arch.xpath('//field[@name="total_planned_cost"]'))
                    self.assertFalse(arch.xpath('//field[@name="budget_unit_rate"]'))
        plan=self.plan()
        line=self.env['gt.smc.plan.line'].new({'plan_id':plan.id,'product_id':self.product.id})
        line._onchange_product()
        self.assertEqual(line.product_uom_id,self.unit)

    def test_master_data_protection(self):
        self.approved()
        self.denied(lambda:self.product.write({'uom_id':self.dozen.id}))
        self.denied(lambda:self.unit.write({'relative_factor':2}))
        self.denied(lambda:self.site.location_id.write({'usage':'inventory'}))
    def test_context_default_bypasses(self):
        plan=self.approved()
        self.denied(lambda:self.env['gt.smc.plan.line'].with_user(self.manager).with_context(default_plan_id=plan.id).create(self.line_values()))
        self.denied(lambda:self.env['gt.smc.plan'].with_user(self.manager).with_context(default_state='approved').create({'site_id':self.site.id,'company_id':self.a.id}))
        self.denied(lambda:self.env['gt.smc.site'].with_user(self.admin).with_context(default_state='active').create({}))

    def test_role_administration(self):
        roles=self.env['gt.smc.role.assignment'].with_user(self.admin)
        wizard=roles.create({'user_id':self.outsider.id,'role_ids':[fields.Command.set(self.env.ref(PREFIX+'group_engineer').ids)]})
        wizard.action_apply()
        self.assertTrue(self.outsider.has_group(PREFIX+'group_engineer'))
        self.denied(lambda:roles.create({'user_id':self.outsider.id,'role_ids':[fields.Command.set(self.env.ref('stock.group_stock_manager').ids)]}).action_apply(),(AccessError,ValueError))
        self.denied(lambda:wizard.with_user(self.manager).action_apply(),AccessError)

    def test_closed_stock_balance(self):
        # Fixture receipt uses the installed stock workflow; production planning
        # never creates or posts a move and never directly changes quants.
        move=self.env['stock.move'].create({'product_id':self.product.id,'product_uom_qty':1,'uom_id':self.unit.id,'location_id':self.env.ref('stock.stock_location_suppliers').id,'location_dest_id':self.site.location_id.id,'company_id':self.a.id})
        move._action_confirm()
        move.quantity=1
        move.picked=True
        move._action_done()
        self.denied(self.site.action_close)
        self.assertEqual(self.site.state,'active')

    def test_audit_failure_atomicity(self):
        from unittest.mock import patch
        plan=self.plan()
        with patch.object(type(self.env['gt.smc.audit']), '_log', side_effect=UserError('Forced audit failure')):
            self.denied(plan.action_submit)
        self.assertEqual(plan.state,'draft')
        self.assertFalse(plan.submitted_at)
        self.assertFalse(self.env['gt.smc.audit'].search([('plan_id','=',plan.id)]))

    def test_supersession_failure_atomicity(self):
        from unittest.mock import patch
        old=self.approved()
        rev=self.revision(old)
        rev.action_submit()
        original=type(self.env['gt.smc.audit'])._log
        def fail_approval(audit,site,event,*args,**kwargs):
            if event=='plan_approved':
                raise UserError('Forced approval audit failure')
            return original(audit,site,event,*args,**kwargs)
        with patch.object(type(self.env['gt.smc.audit']), '_log', fail_approval):
            self.denied(lambda:rev.with_user(self.approver).action_approve())
        self.assertEqual(old.state,'approved')
        self.assertEqual(rev.state,'submitted')
        self.assertFalse(self.env['gt.smc.audit'].search([('plan_id','=',old.id),('event_type','=','plan_superseded')]))

    def test_financial_search_aggregate_export(self):
        plan=self.plan()
        self.engineer.write({'group_ids':[fields.Command.link(self.env.ref('base.group_allow_export').id)]})
        model=plan.with_user(self.engineer)
        self.denied(lambda:model.export_data(['total_planned_cost']),AccessError)
        self.denied(lambda:model._read_group([],[],['total_planned_cost:sum']),AccessError)
        self.denied(lambda:model.search([('total_planned_cost','>',1)]),AccessError)
        lines=plan.line_ids.with_user(self.engineer)
        self.denied(lambda:lines.search([('budget_unit_rate','>',1)]),AccessError)
        self.denied(lambda:model.search([('line_ids.budget_unit_rate','>',1)]),AccessError)

    def test_normalized_fractional_rate(self):
        plan=self.plan(line_ids=[fields.Command.create(self.line_values(product_uom_id=self.dozen.id,budget_unit_rate=1))])
        self.assertAlmostEqual(plan.line_ids.normalized_budget_rate,1/12)
        self.assertAlmostEqual(plan.line_ids.normalized_qty * plan.line_ids.normalized_budget_rate,plan.line_ids.planned_qty * plan.line_ids.budget_unit_rate)

    def test_cancelled_initial_replacement(self):
        first=self.plan()
        first.action_cancel()
        second=self.plan()
        self.assertEqual(second.revision_number,2)
        self.assertFalse(second.previous_revision_id)

    def test_retroactive_baseline(self):
        from datetime import timedelta
        plan=self.plan(effective_date=fields.Date.today()-timedelta(days=1))
        plan.action_submit()
        self.denied(lambda:plan.with_user(self.approver).action_approve())

    def test_cross_company_plan_line_audit(self):
        site=self.new_site(company_id=self.b.id,manager_id=self.admin.id,supervisor_ids=[],engineer_ids=[],storekeeper_ids=[])
        site.action_activate()
        plan=self.env['gt.smc.plan'].with_user(self.admin).with_context(allowed_company_ids=[self.b.id]).create({'site_id':site.id,'company_id':self.b.id,'line_ids':[fields.Command.create(self.line_values())]})
        plan.action_submit()
        audit=self.env['gt.smc.audit'].search([('plan_id','=',plan.id)],limit=1)
        for record in (plan,plan.line_ids,audit):
            restricted=record.with_user(self.manager).with_context(allowed_company_ids=[self.a.id])
            self.denied(lambda:restricted.read(['id']),AccessError)
            self.assertFalse(restricted.search([('id','=',record.id)]))
    def test_role_list_search_menu_contracts(self):
        from lxml import etree
        for user in (self.engineer,self.supervisor,self.storekeeper,self.manager,self.controller,self.admin):
            for model,view,kind in [('gt.smc.site','view_site_list','list'),('gt.smc.site','view_site_search','search'),('gt.smc.plan','view_plan_list','list'),('gt.smc.plan','view_plan_search','search'),('gt.smc.audit','view_audit_list','list')]:
                arch=etree.fromstring(self.env[model].with_user(user).get_view(self.env.ref(PREFIX+view).id,kind)['arch'])
                self.assertEqual(arch.tag,kind)
                if user in (self.engineer,self.supervisor,self.storekeeper):
                    self.assertFalse(arch.xpath('//field[@name="total_planned_cost"]'))
            visible=self.env['ir.ui.menu'].with_user(user)._visible_menu_ids()
            self.assertIn(self.env.ref(PREFIX+'menu_root').id,visible)
            if user in (self.engineer,self.supervisor,self.storekeeper):
                self.assertNotIn(self.env.ref(PREFIX+'menu_configuration').id,visible)
                self.assertFalse(self.env['gt.smc.site'].with_user(user).has_access('write'))
        self.assertIn('company_id',self.env['gt.smc.site']._fields['project_id'].domain)
        self.assertIn('project_id',self.env['gt.smc.plan.line']._fields['task_id'].domain)
        self.assertEqual(self.env['gt.smc.plan']._fields['total_planned_cost'].get_currency_field(self.env['gt.smc.plan']),'currency_id')
    def test_negative_uom_conversion(self):
        unit=self.env['uom.uom'].create({'name':'SMC Negative Unit','relative_uom_id':self.unit.id,'relative_factor':-2})
        self.denied(lambda:self.plan(line_ids=[fields.Command.create(self.line_values(product_uom_id=unit.id))]))
    def test_combined_controller_manager_assignment(self):
        self.controller.write({'group_ids':[fields.Command.link(self.env.ref(PREFIX+'group_manager').id)]})
        site=self.new_site(manager_id=self.admin.id,supervisor_ids=[],engineer_ids=[],storekeeper_ids=[])
        restricted=site.with_user(self.controller)
        self.assertEqual(restricted.name,site.name)
        self.denied(lambda:restricted.write({'notes':'Unassigned change'}),AccessError)
        self.denied(restricted.action_activate,AccessError)
        self.denied(lambda:self.env['gt.smc.plan'].with_user(self.controller).create({'site_id':self.site.id,'company_id':self.a.id}),AccessError)
        plan=self.plan()
        plan.action_submit()
        self.denied(lambda:plan.with_user(self.controller).action_approve(),AccessError)

    def test_assigned_combined_controller_manager(self):
        self.approver.write({'group_ids':[fields.Command.link(self.env.ref(PREFIX+'group_controller').id)]})
        self.site.with_user(self.approver).write({'notes':'Assigned manager change'})
        plan=self.plan()
        plan.action_submit()
        plan.with_user(self.approver).action_approve()
        self.assertEqual(plan.state,'approved')
    def test_revision_discards_client_approval_defaults(self):
        old=self.approved()
        action=old.with_context(default_approved_by=self.manager.id,default_approved_at='2026-12-11 01:00:00',default_submitted_by=self.manager.id,default_submitted_at='2026-12-11 01:00:00').action_create_revision('Metadata integrity')
        revision=self.env['gt.smc.plan'].browse(action['res_id'])
        self.assertEqual(revision.state,'draft')
        self.assertFalse(revision.approved_by)
        self.assertFalse(revision.approved_at)
        self.assertFalse(revision.submitted_by)
        self.assertFalse(revision.submitted_at)
        self.assertEqual(revision.requested_by,self.manager)

    def test_revision_forces_draft_despite_context(self):
        old=self.approved()
        action=old.with_context(default_state='cancelled').action_create_revision('State integrity')
        revision=self.env['gt.smc.plan'].browse(action['res_id'])
        self.assertEqual(revision.state,'draft')
        self.assertTrue(revision.line_ids)
    def test_chatter_attachment_assignment_isolation(self):
        import base64
        private=self.new_site(manager_id=self.admin.id,supervisor_ids=[],engineer_ids=[],storekeeper_ids=[])
        message=private.message_post(body='Private site verification note',subtype_xmlid='mail.mt_note')
        attachment=self.env['ir.attachment'].create({'name':'site-verification.txt','datas':base64.b64encode(b'Private site fixture'),'res_model':private._name,'res_id':private.id})
        self.denied(lambda:message.with_user(self.engineer).read(['body']),AccessError)
        self.denied(lambda:attachment.with_user(self.engineer).read(['datas']),AccessError)
        self.assertTrue(attachment.with_user(self.admin).datas)
        public_attachment=self.env['ir.attachment'].create({'name':'assigned-site.txt','datas':base64.b64encode(b'Assigned site fixture'),'res_model':self.site._name,'res_id':self.site.id})
        self.assertTrue(public_attachment.with_user(self.engineer).datas)

    def test_chatter_attachment_company_isolation(self):
        import base64
        private=self.new_site(company_id=self.b.id,manager_id=self.admin.id,supervisor_ids=[],engineer_ids=[],storekeeper_ids=[])
        message=private.message_post(body='Other company verification note',subtype_xmlid='mail.mt_note')
        attachment=self.env['ir.attachment'].create({'name':'company-verification.txt','datas':base64.b64encode(b'Other company fixture'),'res_model':private._name,'res_id':private.id})
        self.denied(lambda:message.with_user(self.manager).with_context(allowed_company_ids=[self.a.id]).read(['body']),AccessError)
        self.denied(lambda:attachment.with_user(self.manager).with_context(allowed_company_ids=[self.a.id]).read(['datas']),AccessError)
