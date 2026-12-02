from datetime import timedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from . import test_funding


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingFollowupForm(test_funding.FundingCase):
    """P4a-2 C2: follow-up visit on a programme contract = real «نموذج متابعة الجمعيات»."""

    def _programme(self, **values):
        return self.env["nffcd.funding.programme"].with_user(self.manager).create({"name": "برنامج متابعة", **values})

    def _setup(self, **programme_values):
        programme = self._programme(followup_sample_size=3, followup_days=20, **programme_values)
        contract = self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 1000000,
            "date": self.today - timedelta(days=1), "first_date": self.today, "programme_id": programme.id,
            "tranche_ids": [Command.create({"date": self.today, "amount": 300000}),
                            Command.create({"date": self.today, "amount": 300000}),
                            Command.create({"date": self.today, "amount": 400000})]})
        self._activate(contract)
        return contract

    def _disburse(self, contract):
        action = contract.with_user(self.manager).action_disburse()
        self.env["account.payment"].browse(action["res_id"]).with_user(self.manager).action_post()

    def _fill(self, visit, decision="release", **values):
        visit.write({
            "sample_ids": [Command.create({"name": f"مستفيد {i}", "address": "القرية", "sector": "trade",
                                           "amount": 10000}) for i in range(3)],
            "registered": "yes", "disbursed_total": 300000, "decision": decision, **values})
        visit.followup_line_ids.write({"complete": "yes"})

    def test_seeded_programmes_and_items(self):
        programme = self.env.ref("nffcd_funding.programme_upper_egypt")
        self.assertTrue(programme.followup_form)
        self.assertEqual((programme.followup_sample_size, programme.followup_days), (7, 30))
        items = self.env["nffcd.funding.visit.item"].search([("kind", "=", "followup")])
        self.assertEqual(len(items), 5)
        self.assertIn("كشف تنفيذ الدفعة", items.mapped("name"))

    def test_followup_form_release_amount(self):
        contract = self._setup()
        self._disburse(contract)
        visit = contract.followup_visit_ids.with_user(self.officer)
        self.assertTrue(visit.is_followup_form)
        self.assertEqual(len(visit.followup_line_ids), 5)
        self.assertFalse(visit.line_ids - visit.followup_line_ids)
        self.assertEqual(visit.sample_size, 3)
        self.assertEqual(visit.approved_amount, 300000)  # filled from the next tranche
        self.assertEqual(visit.date, self.today + timedelta(days=20))

        # Every block is a plain «المشكلة / الحل» message.
        with self.assertRaises(UserError) as error:
            visit.action_done()
        self.assertIn("العينة العشوائية", str(error.exception))
        self._fill(visit, decision=False)
        with self.assertRaises(UserError) as error:
            visit.action_done()
        self.assertIn("توصية اللجنة", str(error.exception))

        visit.write({"decision": "release", "approved_amount": 350000})
        with self.assertRaises(UserError) as error:  # more than the next tranche
            visit.action_done()
        self.assertIn("أكبر من الدفعة التالية", str(error.exception))
        visit.write({"approved_amount": 250000})
        visit.action_done()
        self.assertEqual((visit.state, visit.recommendation, visit.use_percent), ("done", "continue", 100.0))
        self.assertEqual(contract.followup_state, "ok")
        tranche = contract.next_tranche_id
        self._disburse(contract)  # only the approved 250,000 goes out
        self.assertEqual(tranche.amount, 250000)
        self.assertEqual(tranche.payment_id.amount, 250000)
        self.assertEqual(contract.disbursed_amount, 550000)

    def test_followup_form_withhold_and_postpone(self):
        contract = self._setup()
        self._disburse(contract)
        visit = contract.followup_visit_ids.with_user(self.officer)
        self._fill(visit, decision="postpone")
        with self.assertRaises(UserError) as error:
            visit.action_done()
        self.assertIn("الأسباب", str(error.exception))
        visit.reasons = "١. الكشوف ناقصة"
        visit.action_done()
        self.assertEqual((visit.recommendation, contract.followup_state), ("postpone", "postponed"))
        with self.assertRaises(UserError) as error:
            contract.with_user(self.manager).action_disburse()
        self.assertIn("إرجاء", str(error.exception))

        action = contract.with_user(self.officer).action_followup_visit()
        again = self.env["nffcd.funding.visit"].with_user(self.officer).browse(action["res_id"])
        self.assertTrue(again.is_followup_form)
        self._fill(again, decision="withhold", reasons="مخالفة")
        again.action_done()
        self.assertEqual(contract.followup_state, "stopped")
        with self.assertRaises(UserError):
            contract.with_user(self.manager).action_disburse()

    def test_sample_follows_projects_count(self):
        contract = self._setup()
        self._disburse(contract)
        visit = contract.followup_visit_ids.with_user(self.officer)
        self._fill(visit)
        visit.sample_ids[1:].unlink()
        with self.assertRaises(UserError):
            visit.action_done()
        visit.projects_count = 1  # only one project executed → one beneficiary is enough
        visit.action_done()
        self.assertEqual(visit.state, "done")

    def test_programme_without_form_keeps_old_followup(self):
        contract = self._setup(followup_form=False)
        self._disburse(contract)
        visit = contract.followup_visit_ids.with_user(self.officer)
        self.assertFalse(visit.is_followup_form)
        self.assertFalse(visit.followup_line_ids)
        visit.line_ids.write({"answer": "yes"})
        visit.write({"rating": "4", "recommendation": "continue", "use_percent": 100})
        visit.action_done()
        self.assertEqual(contract.followup_state, "ok")
