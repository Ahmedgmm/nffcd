from dateutil.relativedelta import relativedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from . import test_funding


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingPoverty(test_funding.FundingCase):
    """P4a-2 Phase B step 2: Upper Egypt conditional grant, 2 % share, idle-funds withdrawal."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.committee = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "QA poverty committee", "login": "qa.poverty.committee.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("nffcd_funding.group_funding_committee").id])],
        })

    def _programme(self, **values):
        return self.env["nffcd.funding.programme"].with_user(self.manager).create({
            "name": "منحة مشروطة اختبار", "conditional_grant": True, "min_amount": 0, "max_amount": 0,
            "max_tranches": 0, "min_registered_years": 0, "guarantee_cheques": False, **values})

    def _granted(self, programme=None, amount=500000):
        contract = self._activate(self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": amount,
            "programme_id": (programme or self._programme()).id, "date": self.today}))
        contract.tranche_ids.with_user(self.manager).action_disburse()
        contract.tranche_ids.payment_id.action_post()
        return contract

    def test_seeded_programme(self):
        seeded = self.env.ref("nffcd_funding.programme_upper_egypt_grant")
        self.assertTrue(seeded.conditional_grant)
        self.assertEqual((seeded.interest_share_rate, seeded.idle_limit, seeded.idle_months), (2.0, 150000.0, 3))

    def test_grant_no_schedule_reserve_entry(self):
        contract = self._granted()
        self.assertTrue(contract.is_conditional_grant)
        self.assertFalse(contract.line_ids, "conditional grant: no instalments")
        self.assertIn("منحة مشروطة", contract.programme_summary)
        payment = contract.tranche_ids.payment_id
        self.assertEqual(payment.destination_account_id.code, "308")
        reserve = payment.move_id.line_ids.filtered(lambda l: l.account_id.code == "308")
        self.assertAlmostEqual(reserve.debit, 500000)
        self.assertEqual(contract.net_grant_amount, 500000)
        # nothing to invoice, never auto-closed
        contract._create_due_invoices(self.today + relativedelta(years=3))
        contract._check_closed()
        self.assertEqual(contract.state, "active")
        # additional funding = new tranche (annex), same reserve entry
        action = contract.with_user(self.officer).action_additional_funding()
        self.assertEqual(action["target"], "new")
        self.env["nffcd.funding.tranche"].with_user(self.officer).create({
            "contract_id": contract.id, "amount": 100000, "date": self.today})
        self.assertEqual(contract.next_tranche_id.amount, 100000)
        with self.assertRaises(UserError, msg="follow-up visit first (تقرير متابعة التنفيذ)"):
            contract.with_user(self.manager).action_disburse()

    def test_interest_share_two_percent(self):
        contract = self._granted()
        move = self.env["nffcd.funding.grant.move"].browse(
            contract.with_user(self.officer).action_interest_share()["res_id"])
        self.assertEqual(move.rate, 2.0)
        self.assertAlmostEqual(move.amount, 10000)
        move.with_user(self.officer).action_submit()
        self.assertEqual(move.state, "approved")
        self.assertFalse(move.citadel_authority_request_id, "share needs no committee")
        payment = move.payment_id
        self.assertEqual(payment.payment_type, "inbound")
        payment.action_post()
        self.assertEqual(move.state, "done")
        income = payment.move_id.line_ids.filtered(lambda l: l.account_id.code == "457003")
        self.assertAlmostEqual(income.credit, 10000)

    def test_idle_alert_and_withdrawal_by_committee(self):
        contract = self._granted(self._programme(idle_limit=150000, idle_months=3))
        self.assertFalse(contract.idle_alert)
        for months, balance in ((5, 100000), (4, 200000), (3, 220000), (2, 210000), (1, 250000)):
            self.env["nffcd.funding.bank.balance"].with_user(self.officer).create({
                "contract_id": contract.id, "date": self.today - relativedelta(months=months), "balance": balance})
        contract.invalidate_recordset()
        self.assertTrue(contract.idle_alert)
        self.assertEqual(contract.idle_since, self.today - relativedelta(months=4))
        contract._nffcd_refresh_alerts(self.today)
        alert = contract.activity_search(["nffcd_funding.activity_alert_idle"])
        self.assertTrue(alert)
        move = self.env["nffcd.funding.grant.move"].browse(
            contract.with_user(self.officer).action_withdraw_idle()["res_id"])
        self.assertAlmostEqual(move.amount, 100000, msg="latest balance − limit")
        move.with_user(self.officer).action_submit()
        self.assertEqual(move.state, "pending")
        self.assertEqual(move.citadel_authority_request_id.document_type, "funding_withdraw")
        contract._nffcd_refresh_alerts(self.today)
        self.assertFalse(contract.activity_search(["nffcd_funding.activity_alert_idle"]),
                         "open withdrawal closes the alert")
        move.with_user(self.manager).action_citadel_approve()
        move.with_user(self.committee).action_citadel_approve()
        self.assertEqual(move.state, "approved")
        move.payment_id.action_post()
        self.assertEqual(move.state, "done")
        reserve = move.payment_id.move_id.line_ids.filtered(lambda l: l.account_id.code == "308")
        self.assertAlmostEqual(reserve.credit, 100000)
        self.assertEqual(contract.withdrawn_amount, 100000)
        self.assertEqual(contract.net_grant_amount, 400000)

    def test_short_idle_no_alert_and_blocks(self):
        contract = self._granted()
        self.env["nffcd.funding.bank.balance"].create({
            "contract_id": contract.id, "date": self.today - relativedelta(months=2), "balance": 300000})
        self.assertFalse(contract.idle_alert, "above the limit for 2 months only")
        move = self.env["nffcd.funding.grant.move"].browse(contract.action_withdraw_idle()["res_id"])
        move.amount = 900000
        with self.assertRaises(UserError) as error:
            move.action_submit()
        self.assertIn("الحل", str(error.exception))

    def test_loan_programme_untouched(self):
        programme = self.env["nffcd.funding.programme"].with_user(self.manager).create({
            "name": "قرض عادي", "min_registered_years": 0})
        contract = self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 1000000,
            "programme_id": programme.id, "date": self.today})
        contract.action_compute_schedule()
        self.assertFalse(contract.is_conditional_grant)
        self.assertTrue(contract.line_ids)
        self._activate(contract)
        with self.assertRaises(UserError):
            contract.action_interest_share()
