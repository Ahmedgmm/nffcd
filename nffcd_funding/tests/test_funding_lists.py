from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from . import test_funding, test_funding_deadline
from ..models.funding_beneficiary import national_id_info


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingLists(test_funding.FundingCase):
    """P4a-2 C4: execution lists (new/existing, female/male, sector) with the programme age limits."""

    _programme = test_funding_deadline.TestFundingDeadline._programme
    _contract = test_funding_deadline.TestFundingDeadline._contract
    _disburse = test_funding_deadline.TestFundingDeadline._disburse

    def _paid(self, **programme_values):
        contract = self._contract(self._programme(**programme_values))
        return contract, self._disburse(contract)

    def test_national_id_info(self):
        self.assertEqual(national_id_info("29001011234567", date(2026, 12, 2)), (36, "female"))
        self.assertEqual(national_id_info("26001011234575", date(2026, 12, 2)), (66, "male"))
        self.assertEqual(national_id_info("123", date(2026, 12, 2)), (None, None))

    def test_lists_counts_ages_and_alert(self):
        contract, tranche = self._paid(lists_days=30)
        action = tranche.with_user(self.officer).action_mark_lists()
        self.assertEqual(action["res_model"], "nffcd.funding.tranche", "programme lists open the list first")
        self.assertFalse(tranche.lists_date)
        with self.assertRaises(UserError):
            tranche.with_user(self.officer).action_confirm_lists()
        tranche.with_user(self.officer).beneficiary_ids = [
            Command.create({"name": "منى", "national_id": "29001011234567", "kind": "new", "sector": "craft",
                            "amount": 20000}),
            Command.create({"name": "حسن", "national_id": "26001011234575", "kind": "existing", "sector": "agri",
                            "amount": 15000}),
        ]
        old = tranche.beneficiary_ids.filtered(lambda b: b.name == "حسن")
        self.assertEqual((old.gender, old.age_ok), ("male", False))
        with self.assertRaisesRegex(UserError, "حسن"):
            tranche.with_user(self.officer).action_confirm_lists()
        old.age = 45
        tranche.with_user(self.officer).action_confirm_lists()
        self.assertEqual(tranche.lists_date, self.today)
        self.assertEqual((tranche.list_count, tranche.list_female, tranche.list_male, tranche.list_new,
                          tranche.list_existing, tranche.list_agri, tranche.list_craft, tranche.list_total),
                         (2, 1, 1, 1, 1, 1, 1, 35000))
        self.assertEqual(contract.beneficiary_ids, tranche.beneficiary_ids)
        contract._nffcd_refresh_alerts(self.today + timedelta(days=31))
        self.assertFalse(contract.activity_search(["nffcd_funding.activity_alert_deadline"]))

    def test_age_limits_from_programme(self):
        _contract, tranche = self._paid(beneficiary_min_age=18, beneficiary_max_age=70)
        tranche.beneficiary_ids = [Command.create({"name": "كبير", "national_id": "26001011234575",
                                                   "sector": "trade", "amount": 1000})]
        self.assertTrue(tranche.beneficiary_ids.age_ok)
        with self.assertRaises(ValidationError):
            tranche.beneficiary_ids = [Command.create({"name": "خطأ", "national_id": "29013401234567",
                                                       "sector": "trade"})]

    def test_no_lists_form_keeps_one_click(self):
        _contract, tranche = self._paid(lists_form=False)
        tranche.with_user(self.officer).action_mark_lists()
        self.assertEqual(tranche.lists_date, self.today)

    def test_followup_sample_from_lists(self):
        contract, tranche = self._paid()
        tranche.beneficiary_ids = [Command.create({"name": f"مستفيد {i}", "age": 30, "gender": "female",
                                                   "sector": "service", "amount": 5000}) for i in range(10)]
        action = contract.with_user(self.officer).action_followup_visit()
        visit = self.env["nffcd.funding.visit"].with_user(self.officer).browse(action["res_id"])
        self.assertEqual(visit.lists_count, 10)
        visit.action_sample_from_lists()
        self.assertEqual(len(visit.sample_ids), visit.sample_size)
        self.assertTrue(set(visit.sample_ids.mapped("name")) <= set(tranche.beneficiary_ids.mapped("name")))
        # Pilot 2026-12-04: spent total, projects and use % come from the lists (no retyping).
        self.assertEqual((visit.disbursed_total, visit.projects_count), (50000, 10))
        self.assertAlmostEqual(visit.use_percent, round(50000 * 100.0 / tranche.amount, 2))
