from datetime import timedelta

from odoo.tests import tagged

from .test_funding import TestFundingFlow


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingAging(TestFundingFlow):
    """Arrears aging buckets + «متعثر» flag (default 60 days)."""

    def test_aging_and_default_flag(self):
        # first instalment due 120 days ago, then monthly: 120, 90, 60, 30 days late.
        contract = self._activate(self._contract())
        contract._create_due_invoices(self.today)
        Contract = self.env["nffcd.funding.contract"]
        Contract._nffcd_refresh_aging(self.today)
        lines = contract.line_ids.sorted("number")
        self.assertEqual(lines[0].nffcd_aging, "90_plus")
        self.assertEqual(lines[0].nffcd_late_days, (self.today - lines[0].date).days)
        self.assertEqual(lines[0].nffcd_late_amount, lines[0].invoice_id.amount_residual)
        self.assertTrue(contract.nffcd_is_defaulted)
        self.assertEqual(contract.nffcd_aging, "90_plus")
        self.assertIn(contract, Contract.search([("nffcd_is_defaulted", "=", True)]))
        # Pay every late instalment → flag and amounts clear.
        late = lines.filtered("nffcd_late_amount")
        self._pay(late.invoice_id)
        Contract._nffcd_refresh_aging(self.today)
        self.assertFalse(contract.nffcd_is_defaulted)
        self.assertFalse(lines.filtered("nffcd_late_amount"))
        self.assertFalse(contract.nffcd_aging)

    def test_not_defaulted_below_limit(self):
        contract = self._activate(self._contract(first_date=self.today - timedelta(days=20)))
        contract._create_due_invoices(self.today)
        self.env["nffcd.funding.contract"]._nffcd_refresh_aging(self.today)
        self.assertEqual(contract.line_ids.sorted("number")[0].nffcd_aging, "0_30")
        self.assertFalse(contract.nffcd_is_defaulted)
        self.company.nffcd_funding_default_days = 10
        self.env["nffcd.funding.contract"]._nffcd_refresh_aging(self.today)
        self.assertTrue(contract.nffcd_is_defaulted, "limit is a company setting")

    def test_aging_menu_action(self):
        action = self.env["nffcd.funding.contract"].with_user(self.officer).action_open_aging()
        self.assertEqual(action["res_model"], "nffcd.funding.line")
        self.assertEqual(self.env.ref("nffcd_funding.menu_funding_aging").name, "أعمار المتأخرات")
