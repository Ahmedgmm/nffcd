from odoo import Command
from odoo.tests import tagged

from .test_budget_overrun import TestBudgetOverrunApproval


@tagged('post_install', '-at_install')
class TestBudgetDepartmentReport(TestBudgetOverrunApproval):
    """P1 Budget slice: budget vs billed per department + print (2026-12-04)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        plan = cls.env['account.analytic.plan'].create({'name': 'Dept Test Plan'})
        cls.dept_a, cls.dept_b = cls.env['account.analytic.account'].create([
            {'name': 'إدارة أ', 'plan_id': plan.id, 'company_id': cls.company.id},
            {'name': 'إدارة ب', 'plan_id': plan.id, 'company_id': cls.company.id}])
        cls.dept_budget = cls.env['eh.budget.budget'].create({
            'code': 'nffcd_dept', 'name': 'Dept Budget', 'company_id': cls.company.id,
            'date_from': '2025-01-01', 'date_to': '2025-12-31',
            'line_ids': [(0, 0, {'account_id': cls.account_expense.id, 'analytic_account_id': dept.id,
                                 'period_from': '2025-01-01', 'period_to': '2025-12-31',
                                 'budgeted_amount': amount})
                         for dept, amount in ((cls.dept_a, 500.0), (cls.dept_b, 200.0))]})
        cls.dept_budget.action_confirm()

    def _bill(self, dept, amount, post=True):
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.partner_a.id, 'invoice_date': '2025-03-10',
            'journal_id': self.purchase_journal.id,
            'invoice_line_ids': [Command.create({
                'name': 'x', 'account_id': self.account_expense.id, 'price_unit': amount, 'quantity': 1,
                'analytic_distribution': {str(dept.id): 100}})]})
        if post:
            bill.action_post()
        return bill

    def test_summary_counts_posted_bills_per_department(self):
        self._bill(self.dept_a, 450.0)
        self._bill(self.dept_b, 999.0, post=False)  # draft: not billed yet
        rows = {r['name']: r for r in self.dept_budget.nffcd_department_summary()}
        self.assertAlmostEqual(rows['إدارة أ']['actual'], 450.0)
        self.assertEqual(rows['إدارة أ']['status'], 'warn')  # 90% used
        self.assertAlmostEqual(rows['إدارة ب']['actual'], 0.0)
        self.assertAlmostEqual(rows['إدارة ب']['remaining'], 200.0)
        self.assertEqual(rows['إدارة ب']['status'], 'ok')

    def test_print_renders_with_company_name(self):
        self._bill(self.dept_a, 100.0)
        html, _fmt = self.env['ir.actions.report']._render_qweb_html(
            'nffcd_accounting_enhancement.nffcd_report_budget_department', self.dept_budget.ids)
        html = html.decode()
        self.assertIn('تقرير الميزانية مقابل الفعلي حسب الإدارة', html)
        self.assertIn(self.company.name, html)
        self.assertIn('إدارة أ', html)

    def test_department_menu_and_old_budget_menus_hidden(self):
        menu = self.env.ref('nffcd_accounting_enhancement.nffcd_menu_budget_dept_report')
        self.assertEqual(menu.action, self.env.ref('nffcd_accounting_enhancement.nffcd_action_budget_dept_report'))
        old = self.env.ref('om_account_budget.menu_account_budget', raise_if_not_found=False)
        if old:
            self.assertEqual(old.group_ids, self.env.ref('base.group_no_one'))
