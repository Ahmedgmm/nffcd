from datetime import timedelta

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from . import test_funding
from .test_funding_programme import TestGuaranteeCheques


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingReturnSplit(test_funding.FundingCase):
    """P4a-2 Phase B step 3: revolving-programme return split 3/2/6/1/2 with automatic entries."""

    _programme = TestGuaranteeCheques._programme
    _disbursed = TestGuaranteeCheques._disbursed

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.env["account.journal"].search([("type", "=", "general"), ("company_id", "=", cls.company.id)]):
            cls.env["account.journal"].create({"name": "QA misc", "code": "QAMI", "type": "general",
                                               "company_id": cls.company.id})

    def _interest_line(self, contract):
        lines = contract.line_ids.filtered(lambda l: l.invoice_id and l.interest > 0).sorted("date")
        self.assertTrue(lines, "a due interest instalment is invoiced")
        return lines[0]

    def test_paid_interest_is_split_by_programme(self):
        programme = self._programme(return_split=True, min_registered_years=0)
        contract = self._disbursed(programme)
        line = self._interest_line(contract)
        # Half paid → nothing yet; fully paid → one split + one balanced posted entry.
        self._pay(line.invoice_id, amount=line.invoice_id.amount_residual / 2)
        self.assertFalse(contract.return_split_ids)
        self._pay(line.invoice_id)
        split = contract.return_split_ids
        self.assertEqual(len(split), 1)
        self.assertEqual((split.source, split.line_id), ("interest", line))
        base = line.interest
        self.assertAlmostEqual(split.base_amount, base)
        self.assertAlmostEqual(split.capital_amount, contract._round(base * 3 / 14), delta=0.02)
        self.assertAlmostEqual(split.operating_amount, contract._round(base * 6 / 14), delta=0.02)
        self.assertAlmostEqual(split.nffcd_amount, contract._round(base * 2 / 14), delta=0.02)
        self.assertAlmostEqual(split.capital_amount + split.bad_debt_amount + split.operating_amount
                               + split.association_amount + split.nffcd_amount, base, places=2)
        move = split.move_id
        self.assertEqual(move.state, "posted")
        _loans, interest_account, _penalty = self.company._nffcd_funding_accounts()
        debit = move.line_ids.filtered(lambda l: l.debit)
        self.assertEqual((debit.account_id, debit.debit), (interest_account, base))
        codes = set(move.line_ids.filtered("credit").account_id.mapped("code"))
        self.assertEqual(codes, {"309", "310", "457004", "2154", "457003"})
        self.assertEqual(contract.return_split_total, base)
        # Running again (cron) never splits twice.
        contract._nffcd_split_returns()
        contract._cron_nffcd_funding_daily()
        self.assertEqual(len(contract.return_split_ids), 1)

    def test_live_contract_keeps_its_percentages(self):
        programme = self._programme(return_split=True, min_registered_years=0)
        contract = self._disbursed(programme)
        programme.with_user(self.manager).write({"split_capital": 0, "split_nffcd": 11})
        line = self._interest_line(contract)
        self._pay(line.invoice_id)
        split = contract.return_split_ids
        self.assertAlmostEqual(split.capital_amount, contract._round(line.interest * 3 / 14), delta=0.02)

    def test_penalties_follow_the_switch(self):
        programme = self._programme(return_split=True, min_registered_years=0)
        contract = self._disbursed(programme, start=self.today - timedelta(days=140))
        penalties = contract.line_ids._create_penalties(self.today)
        self.assertTrue(penalties)
        self._pay(penalties[:1].invoice_id)
        split = contract.return_split_ids.filtered(lambda s: s.source == "penalty")
        self.assertEqual(split.penalty_id, penalties[:1])
        self.assertAlmostEqual(split.base_amount, penalties[:1].amount)
        # Switch off on another contract → late fees stay with the penalty income.
        other = self._disbursed(self._programme(return_split=True, split_penalties=False, min_registered_years=0),
                                start=self.today - timedelta(days=140))
        penalties = other.line_ids._create_penalties(self.today)
        self._pay(penalties[:1].invoice_id)
        self.assertFalse(other.return_split_ids)

    def test_no_split_without_switch_or_programme(self):
        contract = self._disbursed(self._programme(min_registered_years=0))
        line = self._interest_line(contract)
        self._pay(line.invoice_id)
        self.assertFalse(contract.return_split_ids)
        old = self._activate(self._contract())
        old._create_due_invoices(self.today)
        self._pay(old.line_ids.filtered("invoice_id").invoice_id)
        self.assertFalse(old.return_split_ids)

    def test_plain_blocks(self):
        with self.assertRaises(ValidationError) as error:
            self._programme(return_split=True, conditional_grant=True, max_tranches=0)
        self.assertIn("المشكلة", str(error.exception))
        with self.assertRaises(ValidationError) as error:
            self._programme(return_split=True, split_capital=0, split_bad_debt=0, split_operating=0,
                            split_association=0, split_nffcd=0)
        self.assertIn("الحل", str(error.exception))
