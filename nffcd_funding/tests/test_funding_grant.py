from dateutil.relativedelta import relativedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from . import test_funding
from .test_funding_programme import TestGuaranteeCheques


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingGrant(test_funding.FundingCase):
    """P4a-2 Phase B step 1: association grant 1 % (Higher Committee), auto-refused on breach / delays / court."""

    _programme = TestGuaranteeCheques._programme
    _disbursed = TestGuaranteeCheques._disbursed

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.committee = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "QA grant committee", "login": "qa.grant.committee.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("nffcd_funding.group_funding_committee").id])],
        })

    def _closed(self, late=0, **programme_values):
        """Fully repaid programme contract; the first ``late`` instalments are paid 3 months late."""
        programme = self._programme(min_registered_years=0, **programme_values)
        contract = self._disbursed(programme, start=self.today - relativedelta(years=4))
        contract.tranche_ids.payment_id.filtered(lambda p: p.state == "draft").action_post()
        contract._create_due_invoices(self.today)
        lines = contract.line_ids.filtered("invoice_id").sorted("date")
        self.assertTrue(lines and all(lines.mapped("invoice_id")))
        for index, line in enumerate(lines):
            when = line.date + relativedelta(months=3) if index < late else line.date
            self.env["account.payment.register"].with_user(self.manager).with_context(
                active_model="account.move", active_ids=line.invoice_id.ids,
            ).create({"payment_date": min(when, self.today)})._create_payments()
        contract._check_closed()
        self.assertEqual(contract.state, "closed")
        return contract

    def _grant(self, contract):
        action = contract.with_user(self.officer).action_grant()
        return self.env["nffcd.funding.grant"].browse(action["res_id"])

    def test_grant_by_committee_then_cheque(self):
        contract = self._closed(late=2)  # twice late is still allowed (customer: «أكثر من مرتين»)
        grant = self._grant(contract)
        self.assertFalse(grant.refusal_reason)
        self.assertEqual(grant.rate, 1.0)
        self.assertAlmostEqual(grant.amount, contract.disbursed_amount / 100)
        grant.with_user(self.officer).action_submit()
        request = grant.citadel_authority_request_id
        self.assertEqual(request.document_type, "funding_grant")
        self.assertEqual(len(request.policy_id.step_ids), 2, "manager → higher committee")
        grant.with_user(self.manager).action_citadel_approve()
        self.assertEqual(grant.state, "pending", "still waiting for the committee")
        grant.with_user(self.committee).action_citadel_approve()
        self.assertEqual(grant.state, "approved")
        payment = grant.payment_id
        self.assertEqual(payment.state, "draft")
        self.assertEqual(payment.destination_account_id.code, "5140")
        self.assertAlmostEqual(payment.amount, grant.amount)
        payment.action_post()
        self.assertEqual(grant.state, "paid")
        expense = payment.move_id.line_ids.filtered(lambda l: l.account_id.code == "5140")
        self.assertAlmostEqual(expense.debit, grant.amount)
        # one grant per contract
        self.assertEqual(contract.with_user(self.officer).action_grant()["res_id"], grant.id)

    def test_refused_when_late_more_than_twice(self):
        contract = self._closed(late=3)
        grant = self._grant(contract)
        self.assertIn("3", grant.refusal_reason)
        grant.with_user(self.officer).action_submit()
        self.assertEqual(grant.state, "refused")
        self.assertFalse(grant.citadel_authority_request_id)
        self.assertTrue(grant.refused_reason)
        # the programme decides: 5 allowed delays → eligible, 2 % grant
        contract2 = self._closed(late=3, grant_late_times=5, grant_rate=2.0)
        grant2 = self._grant(contract2)
        self.assertFalse(grant2.refusal_reason)
        self.assertAlmostEqual(grant2.amount, contract2.disbursed_amount * 2 / 100)

    def test_refused_on_court_and_open_contract(self):
        contract = self._closed()
        contract.with_user(self.officer).judgment_date = self.today
        grant = self._grant(contract)
        self.assertIn("حكم", grant.refusal_reason)
        active = self._disbursed(self._programme(min_registered_years=0))
        with self.assertRaisesRegex(UserError, "المشكلة"):
            active.with_user(self.officer).action_grant()
