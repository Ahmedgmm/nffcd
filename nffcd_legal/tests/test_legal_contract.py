from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_legal")
class TestLegalContract(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.user = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "qa.legal.ctr", "login": "qa.legal.ctr.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("nffcd_legal.group_legal_user").id])],
        })
        cls.plain = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "qa.plain.ctr", "login": "qa.plain.ctr.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("base.group_user").id])],
        })
        cls.partner = cls.env["res.partner"].create({"name": "مورد عقد اختبار"})
        cls.today = fields.Date.context_today(cls.env["nffcd.legal.contract"])

    def _contract(self, **values):
        vals = {"subject": "توريد خامات", "partner_id": self.partner.id, "amount": 50000,
                "date_start": self.today - timedelta(days=300), "date_end": self.today + timedelta(days=65)}
        vals.update(values)
        return self.env["nffcd.legal.contract"].with_user(self.user).create(vals)

    def test_states_and_alert(self):
        contract = self._contract()
        self.assertTrue(contract.name.startswith("CTR/"))
        self.assertEqual(contract.state, "running")
        contract._nffcd_refresh_state(self.today + timedelta(days=40))
        self.assertEqual(contract.state, "expiring")
        self.assertTrue(contract.activity_ids.filtered(lambda a: a.user_id == self.user), "renewal alert to the responsible")
        contract._nffcd_refresh_state(self.today + timedelta(days=70))
        self.assertEqual(contract.state, "expired")
        open_ended = self._contract(date_end=False)
        open_ended._nffcd_refresh_state(self.today + timedelta(days=4000))
        self.assertEqual(open_ended.state, "running")

    def test_renew_makes_new_version(self):
        contract = self._contract()
        action = contract.action_renew()
        new = self.env["nffcd.legal.contract"].browse(action["res_id"])
        self.assertEqual(contract.state, "renewed")
        self.assertEqual(contract.next_id, new)
        self.assertEqual(new.previous_id, contract)
        self.assertEqual(new.version, 2)
        self.assertEqual(new.date_start, contract.date_end + timedelta(days=1))
        self.assertEqual(new.date_end - new.date_start, contract.date_end - contract.date_start)
        self.assertNotEqual(new.name, contract.name)
        with self.assertRaises(UserError):
            contract.action_renew()
        new.action_end()
        self.assertEqual(new.state, "ended")

    def test_dates_and_access(self):
        with self.assertRaises(UserError):
            self._contract(date_end=self.today - timedelta(days=400))
        with self.assertRaises(AccessError):
            self.env["nffcd.legal.contract"].with_user(self.plain).search([])
        self.assertEqual(self.env.ref("nffcd_legal.menu_legal_contracts").name, "سجل العقود")
        self.env["nffcd.legal.contract"]._cron_nffcd_contracts_daily()
