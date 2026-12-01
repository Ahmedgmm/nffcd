from odoo.tests import tagged

from .test_funding import TestFundingFlow

REPORT_MENUS = {
    "menu_funding_report_disbursement": "الصرف",
    "menu_funding_report_visit": "المتابعة الميدانية",
    "menu_funding_report_collection": "التحصيل",
    "menu_funding_report_aging": "أعمار المتأخرات",
    "menu_funding_report_portfolio": "المحفظة حسب المحافظة",
    "menu_funding_report_performance": "أداء الجمعيات",
    "menu_funding_report_impact": "الأثر الاجتماعي",
}


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingReport(TestFundingFlow):
    """«تقارير»: snapshot amounts, governorate, beneficiaries and one-click report actions."""

    def test_report_snapshot_and_groupby(self):
        state = self.env["res.country.state"].search([], limit=1)
        self.association.state_id = state
        contract = self._activate(self._contract())
        payment = self.env["account.payment"].browse(contract.with_user(self.officer).action_disburse()["res_id"])
        payment.with_user(self.manager).action_post()
        contract._create_due_invoices(self.today)
        first = contract.line_ids.sorted("number")[0]
        self._pay(first.invoice_id)
        Contract = self.env["nffcd.funding.contract"]
        Contract._nffcd_refresh_aging(self.today)
        Contract._nffcd_refresh_report()
        self.assertEqual(contract.nffcd_state_id, state)
        self.assertEqual(contract.nffcd_rep_disbursed, 12000)
        self.assertAlmostEqual(contract.nffcd_rep_paid, first.invoice_id.amount_total, places=2)
        self.assertAlmostEqual(first.nffcd_paid_amount, first.invoice_id.amount_total, places=2)
        self.assertAlmostEqual(contract.nffcd_rep_overdue, contract.overdue_amount, places=2)
        self.assertAlmostEqual(contract.nffcd_rep_outstanding, contract.remaining_principal, places=2)
        self.assertTrue(0 < contract.nffcd_rep_collection_rate < 100)
        # Portfolio by governorate: grouped sums work (stored fields).
        groups = Contract.with_user(self.officer)._read_group(
            [("id", "=", contract.id)], ["nffcd_state_id"], ["nffcd_rep_outstanding:sum"])
        self.assertEqual(groups[0][0], state)
        self.assertAlmostEqual(groups[0][1], contract.remaining_principal, places=2)
        # Disbursement report on tranches, by governorate.
        self.assertEqual(contract.tranche_ids.nffcd_state_id, state)

    def test_beneficiaries_flow_to_contract(self):
        request = self.env["nffcd.funding.request"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 5000,
            "purpose": "مشروع اختبار", "nffcd_beneficiaries": 40})
        contract = self._contract()
        contract.sudo().request_id = request
        self.assertEqual(contract.nffcd_beneficiaries, 40)

    def test_report_menus_and_actions(self):
        for xmlid, name in REPORT_MENUS.items():
            menu = self.env.ref("nffcd_funding." + xmlid)
            self.assertEqual(menu.name, name)
            self.assertEqual(menu.parent_id, self.env.ref("nffcd_funding.menu_funding_reports"))
        self.assertEqual(self.env.ref("nffcd_funding.menu_funding_reports").name, "تقارير")
        Contract = self.env["nffcd.funding.contract"].with_user(self.officer)
        visit_action = self.env.ref("nffcd_funding.action_funding_report_visit")._get_action_dict()
        self.env["nffcd.funding.visit"].with_user(self.officer).get_views(visit_action["views"])
        for key in ("disbursement", "collection", "portfolio", "performance", "impact"):
            server = self.env.ref("nffcd_funding.action_funding_report_%s_server" % key)
            action = server.with_user(self.officer).run()
            self.assertEqual(action["xml_id"], "nffcd_funding.action_funding_report_%s" % key)
            model = self.env[action["res_model"]].with_user(self.officer)
            model.get_views(action["views"])
        with self.assertRaises(ValueError):
            Contract.action_open_funding_report("base.action_res_users")
