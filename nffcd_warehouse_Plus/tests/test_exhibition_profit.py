from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestExhibitionProfit(TransactionCase):
    """P3a-2 C1: quarterly profit view + distribution print."""

    def test_profit_from_analytic_expense(self):
        env = self.env
        company = env.company
        if not env["account.journal"].search_count([("type", "=", "bank"), ("company_id", "=", company.id)]):
            env["account.journal"].create({"name": "EXP bank", "code": "EXPB", "type": "bank", "company_id": company.id})
        location = env["stock.location"]._nffcd_exhibition_create(company, "EXP test")
        analytic = location.nffcd_analytic_account_id
        expense = env["account.account"].search([("account_type", "=", "expense"), ("company_ids", "in", company.id)], limit=1)
        other = env["account.account"].search([("account_type", "=", "liability_current"), ("company_ids", "in", company.id)], limit=1)
        journal = env["account.journal"].search([("type", "=", "general"), ("company_id", "=", company.id)], limit=1)
        move = env["account.move"].create({
            "journal_id": journal.id, "date": "2026-11-15",
            "line_ids": [
                (0, 0, {"account_id": expense.id, "debit": 600.0, "analytic_distribution": {str(analytic.id): 100}}),
                (0, 0, {"account_id": other.id, "credit": 600.0}),
            ],
        })
        move.action_post()
        env.flush_all()
        row = env["nffcd.exhibition.profit"].search([("location_id", "=", location.id)])
        self.assertEqual(len(row), 1)
        self.assertEqual(str(row.quarter), "2026-10-01")
        self.assertEqual(row.expenses, 600.0)
        self.assertEqual(row.net_profit, -600.0)
        self.assertEqual(row.staff_pool, 0.0)
        self.assertEqual(sum(r[1] for r in row._nffcd_pool_split()), 100.0)
        html = env["ir.actions.report"]._render_qweb_html(
            "nffcd_warehouse_Plus.report_nffcd_exhibition_profit", row.ids)[0].decode()
        self.assertIn("أمناء المعارض", html)
