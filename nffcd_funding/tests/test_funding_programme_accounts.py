from odoo.tests import tagged

from . import test_funding
from .test_funding_programme import TestGuaranteeCheques


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingProgrammeAccounts(test_funding.FundingCase):
    """P4a-2 Phase B step 4: separate final accounts per programme (analytic + one report)."""

    _programme = TestGuaranteeCheques._programme
    _disbursed = TestGuaranteeCheques._disbursed

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.env["account.journal"].search([("type", "=", "general"), ("company_id", "=", cls.company.id)]):
            cls.env["account.journal"].create({"name": "QA misc", "code": "QAMI", "type": "general",
                                               "company_id": cls.company.id})

    def _key(self, programme):
        return {str(programme.analytic_account_id.id): 100}

    def test_programme_gets_its_own_analytic(self):
        programme = self._programme(name="برنامج ختامي")
        analytic = programme.analytic_account_id
        self.assertTrue(analytic)
        self.assertEqual(analytic.name, "برنامج ختامي")
        self.assertEqual(analytic.plan_id, self.env.ref("nffcd_funding.analytic_plan_funding_programmes"))
        # the frozen copy of a live contract shares the programme analytic
        copy = programme._freeze_copy()
        self.assertEqual(copy.analytic_account_id, analytic)
        for xmlid in ("programme_upper_egypt", "programme_giza"):
            self.assertTrue(self.env.ref("nffcd_funding." + xmlid).analytic_account_id)

    def test_every_entry_carries_the_programme(self):
        programme = self._programme(return_split=True, min_registered_years=0)
        contract = self._disbursed(programme)
        key = self._key(programme)
        # disbursement payment (posted by the accountant)
        payment = contract.tranche_ids.payment_id
        payment.with_user(self.manager).action_post()
        self.assertTrue(payment.move_id.line_ids)
        for line in payment.move_id.line_ids:
            self.assertEqual(line.analytic_distribution, key, "disbursement: bank + loans lines")
        # instalment invoice: income AND receivable lines
        line = contract.line_ids.filtered(lambda l: l.invoice_id and l.interest > 0).sorted("date")[0]
        invoice = line.invoice_id
        self.assertEqual(invoice.nffcd_funding_contract_id, contract)
        for aml in invoice.line_ids:
            self.assertEqual(aml.analytic_distribution, key)
        # collection payment reconciled with it + the automatic return split entry
        collection = self._pay(invoice)
        for aml in collection.move_id.line_ids:
            self.assertEqual(aml.analytic_distribution, key, "collection payment follows the invoice")
        self.assertTrue(contract.return_split_ids.move_id, "paid interest was split")
        for aml in contract.return_split_ids.move_id.line_ids:
            self.assertEqual(aml.analytic_distribution, key, "split entry: every line incl. reserves")
        # one report: this programme has its own balance sheet and income & expenses
        Statement = self.env["nffcd.funding.programme.statement"].with_user(self.manager)
        rows = Statement.search([("programme_id", "=", programme.id)])
        self.assertEqual(set(rows.mapped("statement")), {"balance", "pnl"})
        self.assertIn("1_asset", rows.mapped("section"))
        self.assertTrue(rows.filtered(lambda r: r.move_id == contract.return_split_ids.move_id),
                        "split entry (309 / 310 / 2154 ...) is in the programme accounts")
        assets = sum(rows.filtered(lambda r: r.section == "1_asset").mapped("amount"))
        others = sum(rows.filtered(lambda r: r.section in ("2_liability", "3_equity")).mapped("amount"))
        result = sum(rows.mapped("result_amount"))
        self.assertAlmostEqual(assets, others + result, places=2, msg="programme balance sheet balances")
        self.assertFalse(Statement.search([("move_id", "=", invoice.id), ("programme_id", "!=", programme.id)]))
        action = programme.action_view_final_accounts()
        self.assertEqual(action["res_model"], "nffcd.funding.programme.statement")

    def test_back_fill_and_old_contracts(self):
        programme = self._programme(min_registered_years=0)
        contract = self._disbursed(programme)
        invoice = contract.line_ids.filtered("invoice_id")[:1].invoice_id
        invoice.line_ids.with_context(skip_analytic_sync=True).write({"analytic_distribution": False})
        contract._nffcd_stamp_programme_analytic()
        self.assertTrue(all(l.analytic_distribution == self._key(programme) for l in invoice.line_ids))
        # contracts without a programme: unchanged (only the contract's own analytic on income lines)
        old = self._activate(self._contract())
        old._create_due_invoices(self.today)
        old_invoice = old.line_ids.filtered("invoice_id")[:1].invoice_id
        self.assertTrue(old_invoice)
        self.assertFalse(any(old_invoice.line_ids.mapped("analytic_distribution")))
        self.assertFalse(self.env["nffcd.funding.programme.statement"].search([("move_id", "=", old_invoice.id)]))
