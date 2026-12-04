"""P4d plan R (2026-12-04): dashboard period on the fiscal year, «تقرير الأداء الدوري», board report memo."""

from datetime import date

from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceReports(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, no_mail_to_attendees=True))
        cls.company = cls.env["res.company"].create({
            "name": "جهة اختبار التقارير", "fiscalyear_last_month": "6", "fiscalyear_last_day": 30})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.office = user("qa.rep.office.t", "nffcd_governance.group_gov_office")
        cls.office2 = user("qa.rep.office2.t", "nffcd_governance.group_gov_office")
        cls.executive = user("qa.rep.ed.t", "nffcd_governance.group_gov_executive")
        cls.secretary = user("qa.rep.secretary.t")
        cls.chairman = user("qa.rep.chairman.t")
        cls.dept = cls.env["hr.department"].create({"name": "المكتب الفني (اختبار)", "company_id": cls.company.id})
        cls.env["hr.employee"].create({"name": "مكتب", "user_id": cls.office.id, "department_id": cls.dept.id,
                                       "company_id": cls.company.id})
        cls.board = cls.env["nffcd.gov.board"].create({
            "name": "مجلس أمناء (اختبار التقارير)", "company_id": cls.company.id,
            "chairman_id": cls.chairman.id, "secretary_id": cls.secretary.id,
        })

    def _dashboard(self, user=None, **vals):
        user = user or self.executive
        return self.env["nffcd.gov.dashboard"].with_user(user).with_company(self.company).create(vals)

    def test_fiscal_periods(self):
        board = self._dashboard(year=2026, period="year")
        self.assertEqual(board._nffcd_gov_period(), (date(2025, 7, 1), date(2026, 6, 30)))
        self.assertIn("2025/2026", board._nffcd_gov_period_name())
        board.write({"period": "quarter", "quarter": "1"})
        self.assertEqual(board._nffcd_gov_period(), (date(2025, 7, 1), date(2025, 9, 30)))
        board.quarter = "4"
        self.assertEqual(board._nffcd_gov_period(), (date(2026, 4, 1), date(2026, 6, 30)))
        board.write({"period": "month", "month": "8"})
        self.assertEqual(board._nffcd_gov_period(), (date(2025, 8, 1), date(2025, 8, 31)))
        board.month = "3"
        self.assertEqual(board._nffcd_gov_period(), (date(2026, 3, 1), date(2026, 3, 31)))
        self.assertEqual(board.period_label, "من 01/03/2026 إلى 31/03/2026")
        Dash = self.env["nffcd.gov.dashboard"]
        self.assertEqual(Dash._nffcd_gov_default("year", self.company, date(2026, 12, 4)), 2027)
        self.assertEqual(Dash._nffcd_gov_default("quarter", self.company, date(2026, 12, 4)), "2")

    def test_print_and_board_flow(self):
        board = self._dashboard(period="quarter")
        html = self.env["ir.actions.report"]._render_qweb_html(
            "nffcd_governance.report_gov_dashboard", board.ids)[0].decode()
        self.assertIn("تقرير الأداء الدوري", html)
        self.assertIn("الموازنة مقابل الفعلي", html)
        action = board.with_user(self.office).action_board_report()
        memo = self.env["nffcd.gov.memo"].browse(action["res_id"])
        self.assertEqual((memo.memo_type, memo.user_id, memo.department_id), ("board_report", self.office, self.dept))
        self.assertEqual(len(memo.attachment_ids), 1)
        self.assertEqual(board.with_user(self.office).action_board_report()["res_id"], memo.id, "no duplicate")
        memo.with_user(self.office).with_company(self.company).action_submit()
        memo.with_user(self.office2).with_company(self.company).action_screen()  # not the preparer
        memo.with_user(self.executive).with_company(self.company).action_decide_approve()
        self.assertEqual(memo.state, "in_progress")
        agenda = memo.agenda_ids
        self.assertEqual(len(agenda), 1)
        self.assertEqual((agenda.meeting_id.board_id, agenda.meeting_id.state), (self.board, "draft"))
        self.assertEqual(len(agenda.attachment_ids), 1)

    def test_quarter_cron(self):
        Dash = self.env["nffcd.gov.dashboard"]
        Memo = self.env["nffcd.gov.memo"]
        Dash._cron_nffcd_gov_quarter_report(today=date(2026, 9, 15))
        self.assertFalse(Memo.search([("company_id", "=", self.company.id), ("memo_type", "=", "board_report")]))
        Dash._cron_nffcd_gov_quarter_report(today=date(2026, 10, 1))
        memo = Memo.search([("company_id", "=", self.company.id), ("memo_type", "=", "board_report")])
        self.assertEqual(len(memo), 1)
        self.assertIn("الربع الأول 2026/2027", memo.subject)
        self.assertEqual(memo.state, "draft")
        self.assertTrue(memo.activity_ids.filtered(lambda a: a.user_id in (self.office | self.office2)))
