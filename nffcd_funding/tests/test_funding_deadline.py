from datetime import timedelta

from odoo import Command
from odoo.tests import tagged

from . import test_funding

DEADLINE = "nffcd_funding.activity_alert_deadline"


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingDeadline(test_funding.FundingCase):
    """P4a-2 C3: programme deadlines (call/study 30, cheque 30, association 45, lists 30) → «موعد فات»."""

    def _programme(self, **values):
        return self.env["nffcd.funding.programme"].with_user(self.manager).create({"name": "برنامج مواعيد", **values})

    def _contract(self, programme, **values):
        contract = self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 1000000,
            "date": self.today - timedelta(days=1), "first_date": self.today, "programme_id": programme.id,
            "tranche_ids": [Command.create({"date": self.today, "amount": 600000}),
                            Command.create({"date": self.today, "amount": 400000})], **values})
        self._activate(contract)
        return contract

    def _disburse(self, contract):
        action = contract.with_user(self.manager).action_disburse()
        self.env["account.payment"].browse(action["res_id"]).with_user(self.manager).action_post()
        return contract.tranche_ids.filtered("payment_id")[:1]

    def test_programme_defaults_and_dates(self):
        programme = self._programme()
        self.assertEqual((programme.call_days, programme.review_days, programme.cheque_days,
                          programme.spend_days, programme.lists_days), (30, 30, 30, 45, 30))
        self.assertFalse(programme.review_end_date)
        programme.call_date = self.today
        self.assertEqual(programme.call_end_date, self.today + timedelta(days=30))
        self.assertEqual(programme.review_end_date, self.today + timedelta(days=60))

    def test_cheque_not_issued_alert(self):
        contract = self._contract(self._programme(cheque_days=10))
        contract._nffcd_refresh_alerts(self.today + timedelta(days=5))
        self.assertFalse(contract.activity_search([DEADLINE]))
        contract._nffcd_refresh_alerts(self.today + timedelta(days=12))
        alert = contract.activity_search([DEADLINE])
        self.assertTrue(alert)
        self.assertIn("شيك التمويل", alert.note)
        self._disburse(contract)
        contract._nffcd_refresh_alerts(self.today + timedelta(days=12))
        self.assertFalse(contract.activity_search([DEADLINE]), "issuing the cheque closes the alert")

    def test_spend_and_lists_alerts(self):
        contract = self._contract(self._programme(spend_days=45, lists_days=30, lists_form=False))
        tranche = self._disburse(contract)
        self.assertEqual(tranche.state, "paid")
        contract._nffcd_refresh_alerts(self.today + timedelta(days=31))
        alert = contract.activity_search([DEADLINE])
        self.assertIn("كشوف التنفيذ", alert.note)
        self.assertNotIn("ما صرفتش", alert.note)
        contract._nffcd_refresh_alerts(self.today + timedelta(days=46))
        self.assertIn("ما صرفتش", contract.activity_search([DEADLINE]).note)
        tranche.with_user(self.officer).action_mark_lists()
        tranche.with_user(self.officer).action_mark_spent()
        self.assertEqual((tranche.lists_date, tranche.spent_date), (self.today, self.today))
        contract._nffcd_refresh_alerts(self.today + timedelta(days=46))
        self.assertFalse(contract.activity_search([DEADLINE]))

    def test_zero_days_and_no_programme_keep_old_behaviour(self):
        contract = self._contract(self._programme(spend_days=0, lists_days=0))
        self._disburse(contract)
        contract._nffcd_refresh_alerts(self.today + timedelta(days=100))
        self.assertFalse(contract.activity_search([DEADLINE]), "0 days = no alert")
        old = self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 100000, "rate": 10,
            "date": self.today - timedelta(days=1), "first_date": self.today})
        self.assertFalse(old._nffcd_deadline_problems(self.today + timedelta(days=100)))

    def test_request_study_deadline(self):
        programme = self._programme(call_date=self.today - timedelta(days=70))
        request = self.env["nffcd.funding.request"].with_user(self.officer).create({
            "partner_id": self.association.id, "amount": 50000, "purpose": "مشروع خياطة",
            "programme_id": programme.id})
        self.assertTrue(request.after_call, "submitted after the 30-day call")
        request.sudo().state = "review"
        request._nffcd_refresh_alerts(self.today)
        alert = request.activity_search([DEADLINE])
        self.assertIn("دراسة الملف", alert.note)
        request.sudo().state = "committee"
        request._nffcd_refresh_alerts(self.today)
        self.assertFalse(request.activity_search([DEADLINE]), "sent to committee = study done")
