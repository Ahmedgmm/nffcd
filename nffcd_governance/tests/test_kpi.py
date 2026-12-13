from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged
from ..models.gov_dashboard import fiscal_year_of


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceKpi(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, no_mail_to_attendees=True))
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار المؤشرات"})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.office = user("qa.kpi.office.t", "nffcd_governance.group_gov_office")
        cls.executive = user("qa.kpi.ed.t", "nffcd_governance.group_gov_executive")
        cls.manager = user("qa.kpi.manager.t")
        cls.stranger = user("qa.kpi.stranger.t")
        cls.dept = cls.env["hr.department"].create({"name": "إدارة المؤشرات (اختبار)", "company_id": cls.company.id})
        cls.dept.manager_id = cls.env["hr.employee"].create({
            "name": "مدير", "user_id": cls.manager.id, "department_id": cls.dept.id, "company_id": cls.company.id})
        cls.year = date.today().year

    def _kpi(self, **vals):
        values = {"name": "عدد الأسر المستفيدة", "department_id": self.dept.id, "target": 1200.0, "year": self.year}
        values.update(vals)
        return self.env["nffcd.gov.kpi"].with_user(self.office).with_company(self.company).create(values)

    def _enter(self, kpi, month, value, user=None):
        line = kpi.value_ids.filtered(lambda v: v.month == str(month))
        kpi.with_user(user or self.manager).with_company(self.company).write(
            {"value_ids": [Command.update(line.id, {"value": value})]})

    def test_defaults_and_months(self):
        kpi = self._kpi()
        self.assertEqual(len(kpi.value_ids), 12)
        self.assertEqual(kpi.owner_id, self.manager, "default owner = department manager")
        self.assertEqual(kpi.aggregation, "sum")
        self.assertEqual(kpi.status, "none")
        self.assertEqual(self._kpi(name="نسبة الرضا", unit="percent", target=90).aggregation, "average")

    def test_sum_prorated_status(self):
        kpi = self._kpi()
        self._enter(kpi, 1, 100)
        self._enter(kpi, 2, 100)  # 200 vs expected 200
        self.assertEqual((kpi.months_entered, kpi.actual, kpi.expected), (2, 200.0, 200.0))
        self.assertEqual((kpi.achievement, kpi.status), (100.0, "green"))
        self._enter(kpi, 3, 0)  # zero counts as entered: 200 vs 300
        self.assertEqual(kpi.months_entered, 3)
        self.assertEqual(kpi.status, "red")
        self._enter(kpi, 3, 60)  # 260 / 300 = 86.7%
        self.assertEqual(kpi.status, "yellow")
        self.assertEqual(kpi.value_ids.filtered(lambda v: v.month == "3").entered_by_id, self.manager)

    def test_average_and_lower_is_better(self):
        pct = self._kpi(name="نسبة الرضا", unit="percent", target=90)
        self._enter(pct, 1, 80)
        self._enter(pct, 2, 100)
        self.assertEqual((pct.actual, pct.status), (90.0, "green"))
        days = self._kpi(name="مدة الصرف", unit="days", target=10, direction="down", aggregation="last")
        self._enter(days, 1, 20)
        self.assertEqual((days.actual, days.achievement, days.status), (20.0, 50.0, "red"))
        self._enter(days, 2, 8)
        self.assertEqual(days.status, "green")

    def test_owner_rights(self):
        kpi = self._kpi()
        with self.assertRaises(UserError):
            kpi.with_user(self.manager).write({"target": 10})
        with self.assertRaises(AccessError):
            kpi.with_user(self.stranger).read(["name"])
        with self.assertRaises(AccessError):
            self._enter(kpi, 1, 5, user=self.stranger)
        with self.assertRaises(AccessError):
            self.env["nffcd.gov.kpi"].with_user(self.manager).with_company(self.company).create(
                {"name": "x", "department_id": self.dept.id, "target": 1})
        self.assertTrue(kpi.with_user(self.executive).read(["name"]))
        with self.assertRaises(AccessError):
            kpi.with_user(self.executive).write({"target": 1})

    def test_reminder_cron(self):
        kpi = self._kpi(year=2026)
        Kpi = self.env["nffcd.gov.kpi"]
        self.assertIn(kpi, Kpi._cron_nffcd_gov_kpi_reminder(today=date(2026, 4, 2)))
        activity = kpi.activity_ids.filtered(lambda a: a.user_id == self.manager)
        self.assertEqual((len(activity), activity.date_deadline), (1, date(2026, 4, 5)))
        self.assertNotIn(kpi, Kpi._cron_nffcd_gov_kpi_reminder(today=date(2026, 4, 3)), "once")
        self._enter(kpi, 3, 50)
        self.assertFalse(kpi.activity_ids, "entering March closes the reminder")
        self.assertNotIn(kpi, Kpi._cron_nffcd_gov_kpi_reminder(today=date(2026, 4, 4)))
        # January reminds December of last year
        self.assertIn(kpi, Kpi._cron_nffcd_gov_kpi_reminder(today=date(2027, 1, 2)))

    def test_copy_next_year(self):
        kpi = self._kpi()
        self._enter(kpi, 1, 100)
        action = kpi.with_user(self.office).action_copy_next_year()
        new = self.env["nffcd.gov.kpi"].search(action["domain"])
        self.assertEqual((new.name, new.year, len(new.value_ids), new.status), (kpi.name, self.year + 1, 12, "none"))
        again = kpi.with_user(self.office).action_copy_next_year()
        self.assertFalse(self.env["nffcd.gov.kpi"].search(again["domain"]), "no duplicate")

    def test_dashboard(self):
        kpi = self._kpi()
        self._enter(kpi, 1, 100)
        memo = self.env["nffcd.gov.memo"].with_user(self.manager).with_company(self.company).create(
            {"memo_type": "admin", "subject": "طلب", "body": "نص", "department_id": self.dept.id})
        memo.with_user(self.manager).with_company(self.company).action_submit()
        dev = self.env["nffcd.gov.deviation"].with_user(self.manager).with_company(self.company).create(
            {"subject": "انحراف", "description": "x", "department_id": self.dept.id, "severity": "high"})
        dev.with_user(self.manager).with_company(self.company).action_report()
        board = self.env["nffcd.gov.dashboard"].with_user(self.executive).with_company(self.company).create({})
        self.assertEqual(board.year, fiscal_year_of(self.company, date.today()))  # default = current fiscal year
        board.year = self.year  # KPIs are set on the calendar year in this test
        self.assertEqual((board.kpi_green, board.memo_waiting, board.dev_open, board.dev_high), (1, 1, 1, 1))
        action = board.with_context(card="dev_high").action_open_card()
        self.assertEqual(self.env[action["res_model"]].with_user(self.executive).search(action["domain"]), dev)
        for card in ("res_issued", "res_late", "memo_waiting", "kpi_red", "pol_active", "ed_decided"):
            action = board.with_context(card=card).action_open_card()
            self.env[action["res_model"]].with_user(self.executive).search(action["domain"])  # no access error
            self.env[action["res_model"]].with_user(self.office).search(action["domain"])
        board.year = self.year - 1
        self.assertEqual((board.kpi_green, board.memo_closed), (0, 0))
        office_board = self.env["nffcd.gov.dashboard"].with_user(self.office).with_company(self.company).create({})
        self.assertEqual(office_board.memo_waiting, 1)
        with self.assertRaises(AccessError):
            self.env["nffcd.gov.dashboard"].with_user(self.stranger).create({})
        opened = self.env["nffcd.gov.dashboard"].with_user(self.executive).action_open_dashboard()
        self.assertEqual(opened["res_model"], "nffcd.gov.dashboard")

    def test_memo_decision_days(self):
        memo = self.env["nffcd.gov.memo"].with_user(self.manager).with_company(self.company).create(
            {"memo_type": "admin", "subject": "طلب", "body": "نص", "department_id": self.dept.id,
             "date": date.today() - timedelta(days=4)})
        memo.with_user(self.manager).with_company(self.company).action_submit()
        memo.with_user(self.office).with_company(self.company).action_screen()
        memo.with_user(self.executive).with_company(self.company).action_decide_approve()
        self.assertEqual(memo.decision_days, 4)
