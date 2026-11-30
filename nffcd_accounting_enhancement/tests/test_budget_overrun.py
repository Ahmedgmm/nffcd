from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestBudgetOverrunApproval(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({
            'name': 'Budget Overrun Test Company', 'currency_id': cls.env.ref('base.USD').id,
            'account_fiscal_country_id': cls.env.ref('base.us').id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.account_expense = cls.env['account.account'].create({
            'name': 'Overrun Expense', 'code': '5999', 'account_type': 'expense',
            'company_ids': [Command.set(cls.company.ids)]})
        cls.payable = cls.env['account.account'].create({
            'name': 'Overrun Payable', 'code': '2999', 'account_type': 'liability_payable',
            'reconcile': True, 'company_ids': [Command.set(cls.company.ids)]})
        cls.purchase_journal = cls.env['account.journal'].create({
            'name': 'Overrun Bills', 'code': 'OVB', 'type': 'purchase', 'company_id': cls.company.id,
            'default_account_id': cls.account_expense.id})
        cls.partner_a = cls.env['res.partner'].create({'name': 'Overrun Vendor'})
        cls.partner_a.with_company(cls.company).property_account_payable_id = cls.payable
        cls.product = cls.env['product.product'].with_company(cls.company).create({
            'name': 'Overrun Product', 'type': 'consu', 'purchase_ok': True,
            'property_account_expense_id': cls.account_expense.id})
        budget = cls.env['eh.budget.budget'].create({
            'code': 'nffcd_overrun', 'name': 'NFFCD Overrun Budget', 'company_id': cls.company.id,
            'date_from': '2026-01-01', 'date_to': '2026-12-31',
            'line_ids': [(0, 0, {
                'account_id': cls.account_expense.id,
                'period_from': '2026-01-01', 'period_to': '2026-12-31',
                'budgeted_amount': 1000.0})],
        })
        budget.action_confirm()
        cls.budget = budget
        groups = 'purchase.group_purchase_manager,base.group_user,eh_account_base.group_eh_user'
        cls.approver = new_test_user(
            cls.env, login='nffcd_overrun_approver', company_id=cls.company.id, company_ids=cls.company.ids,
            groups=groups + ',nffcd_accounting_enhancement.group_budget_overrun_approver')
        cls.buyer = new_test_user(cls.env, login='nffcd_overrun_buyer',
                                  company_id=cls.company.id, company_ids=cls.company.ids, groups=groups)

    def _po(self, amount):
        form = Form(self.env['purchase.order'])
        form.partner_id = self.partner_a
        with form.order_line.new() as line:
            line.product_id = self.product
            line.product_qty = 1
            line.price_unit = amount
        return form.save()

    def test_default_policy_is_block(self):
        self.assertEqual(self.budget.overrun_policy, 'block')

    def test_within_budget_confirms(self):
        po = self._po(400.0)
        self.assertFalse(po.nffcd_budget_overrun)
        po.button_confirm()
        self.assertIn(po.state, ('purchase', 'done'))

    def test_overrun_blocked_until_approved(self):
        po = self._po(1500.0)
        self.assertTrue(po.nffcd_budget_overrun)
        self.assertIn('1,000', po.nffcd_budget_overrun_detail.replace('٬', ','))
        with self.assertRaisesRegex(UserError, 'الحل'):
            po.button_confirm()
        with self.assertRaises(AccessError):
            po.with_user(self.buyer).action_nffcd_approve_budget_overrun()
        po.with_user(self.approver).action_nffcd_approve_budget_overrun()
        self.assertEqual(po.nffcd_overrun_approved_by, self.approver)
        self.assertTrue(po.nffcd_overrun_approved)
        po.button_confirm()
        self.assertIn(po.state, ('purchase', 'done'))

    def test_amount_increase_invalidates_approval(self):
        po = self._po(1500.0)
        po.with_user(self.approver).action_nffcd_approve_budget_overrun()
        po.order_line.price_unit = 2000.0
        self.assertFalse(po.nffcd_overrun_approved)
        with self.assertRaises(UserError):
            po.button_confirm()

    def test_approval_refused_when_no_overrun(self):
        po = self._po(100.0)
        with self.assertRaises(UserError):
            po.with_user(self.approver).action_nffcd_approve_budget_overrun()

    def test_analytic_plans_exist(self):
        for xmlid, ar in (('nffcd_accounting_enhancement.analytic_plan_departments', 'الإدارات'),
                          ('nffcd_accounting_enhancement.analytic_plan_programs', 'البرامج'),
                          ('analytic.analytic_plan_projects', 'المشروعات')):
            plan = self.env.ref(xmlid).with_context(lang='ar_001')
            self.assertEqual(plan.name, ar)

    def _bill(self, amount):
        return self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.partner_a.id,
            'company_id': self.company.id, 'journal_id': self.purchase_journal.id,
            'invoice_date': '2026-06-30',
            'invoice_line_ids': [Command.create({
                'name': 'Direct expense', 'account_id': self.account_expense.id,
                'quantity': 1, 'price_unit': amount, 'tax_ids': [Command.clear()]})],
        })

    def test_bill_within_budget_posts(self):
        bill = self._bill(300.0)
        self.assertFalse(bill.nffcd_budget_overrun)
        bill.action_post()
        self.assertEqual(bill.state, 'posted')

    def test_bill_overrun_blocked_until_approved(self):
        bill = self._bill(1200.0)
        self.assertTrue(bill.nffcd_budget_overrun)
        with self.assertRaisesRegex(UserError, 'الحل'):
            bill.action_post()
        with self.assertRaises(AccessError):
            bill.with_user(self.buyer).action_nffcd_approve_budget_overrun()
        bill.with_user(self.approver).action_nffcd_approve_budget_overrun()
        self.assertTrue(bill.nffcd_overrun_approved)
        bill.action_post()
        self.assertEqual(bill.state, 'posted')

    def test_posted_bills_consume_budget(self):
        self._bill(700.0).action_post()
        bill = self._bill(400.0)
        self.assertTrue(bill.nffcd_budget_overrun)

    def test_overrun_stops_at_submission_with_authority_message(self):
        po = self._po(1500.0)
        with self.assertRaisesRegex(UserError, 'لن يُرسل للاعتماد'):
            po.button_confirm()
        self.assertEqual(po.state, 'draft')

    def test_overrun_stops_request_approval_button_too(self):
        po = self._po(1500.0)
        with self.assertRaisesRegex(UserError, 'لن يُرسل للاعتماد'):
            po.action_citadel_request_approval()
        self.assertFalse(po.citadel_authority_request_id)
