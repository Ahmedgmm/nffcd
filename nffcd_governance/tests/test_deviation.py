from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceDeviation(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, no_mail_to_attendees=True))
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار الانحرافات"})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.monitor = user("qa.dev.monitor.t")
        cls.office = user("qa.dev.office.t", "nffcd_governance.group_gov_office")
        cls.executive = user("qa.dev.ed.t", "nffcd_governance.group_gov_executive")
        cls.manager = user("qa.dev.manager.t")
        cls.stranger = user("qa.dev.stranger.t")
        Dept = cls.env["hr.department"]
        cls.dept = Dept.create({"name": "إدارة الانحرافات (اختبار)", "company_id": cls.company.id})
        cls.monitor_dept = Dept.create({"name": "المتابعة والتوجيه (اختبار)", "company_id": cls.company.id})
        Emp = cls.env["hr.employee"]
        Emp.create({"name": "مراقب", "user_id": cls.monitor.id, "department_id": cls.monitor_dept.id,
                    "company_id": cls.company.id})
        cls.dept.manager_id = Emp.create({"name": "مدير الإدارة", "user_id": cls.manager.id,
                                          "department_id": cls.dept.id, "company_id": cls.company.id})

    def _as(self, record, user):
        return record.with_user(user).with_company(self.company)

    def _dev(self, **vals):
        values = {"subject": "تأخر صرف المساعدات", "description": "الصرف اتأخر أسبوعين", "source": "visit",
                  "department_id": self.dept.id}
        values.update(vals)
        return self.env["nffcd.gov.deviation"].with_user(self.monitor).with_company(self.company).create(values)

    def _to_correcting(self, dev, **decide):
        self._as(dev, self.monitor).action_report()
        self._as(dev, self.office).action_screen()
        self._as(dev, self.executive).write(dict({"decision": "انتظام الصرف خلال أسبوع"}, **decide))
        self._as(dev, self.executive).action_decide()
        return dev

    def test_default_department(self):
        defaults = self.env["nffcd.gov.deviation"].with_user(self.monitor).with_company(self.company).default_get(
            ["department_id"])
        self.assertEqual(defaults["department_id"], self.monitor_dept.id)

    def test_full_flow(self):
        dev = self._dev()
        self.assertEqual((dev.state, dev.name), ("draft", "/"))
        self._as(dev, self.monitor).action_report()
        self.assertEqual((dev.state, dev.stage), ("reported", "office"))
        self.assertTrue(dev.name.startswith("DEV/"))
        self.assertTrue(dev.activity_ids.filtered(lambda a: a.user_id == self.office))
        self.assertFalse(self._as(dev, self.office).can_decide)
        with self.assertRaises(UserError):
            self._as(dev, self.monitor).action_screen()
        self._as(dev, self.office).write({"screening_note": "مؤكد من الزيارة"})
        self._as(dev, self.office).action_screen()
        self.assertEqual(dev.stage, "executive")
        self.assertTrue(dev.activity_ids.filtered(lambda a: a.user_id == self.executive))
        with self.assertRaises(UserError):
            self._as(dev, self.executive).action_decide()  # decision text required
        self._as(dev, self.executive).write({"decision": "انتظام الصرف خلال أسبوع"})
        self._as(dev, self.executive).action_decide()
        self.assertEqual(dev.state, "correcting")
        self.assertEqual(dev.owner_id, self.manager, "default owner = department manager")
        self.assertEqual(dev.date_due, date.today() + timedelta(days=14))
        self.assertEqual(dev.decided_by_id, self.executive)
        self.assertTrue(dev.activity_ids.filtered(lambda a: a.user_id == self.manager))
        with self.assertRaises(UserError):
            self._as(dev, self.manager).action_close()  # result required
        self._as(dev, self.manager).write({"close_note": "اتصرفت كل الحالات"})
        self._as(dev, self.manager).action_close()
        self.assertEqual((dev.state, dev.close_reason), ("closed", "corrected"))
        self.assertFalse(dev.activity_ids)

    def test_ed_decides_directly_and_chosen_owner(self):
        dev = self._dev()
        self._as(dev, self.monitor).action_report()
        self._as(dev, self.executive).write({"decision": "مراجعة", "owner_id": self.office.id,
                                             "date_due": date.today() + timedelta(days=3)})
        self._as(dev, self.executive).action_decide()
        self.assertEqual((dev.owner_id, dev.date_due), (self.office, date.today() + timedelta(days=3)))

    def test_dismiss(self):
        dev = self._dev()
        self._as(dev, self.monitor).action_report()
        with self.assertRaises(UserError):
            self._as(dev, self.executive).action_dismiss()
        self._as(dev, self.executive).write({"decision": "مش انحراف، التأخير بقرار"})
        self._as(dev, self.executive).action_dismiss()
        self.assertEqual((dev.state, dev.close_reason), ("closed", "no_action"))

    def test_no_owner_without_manager(self):
        dept = self.env["hr.department"].create({"name": "بدون مدير", "company_id": self.company.id})
        dev = self._dev(department_id=dept.id)
        self._as(dev, self.monitor).action_report()
        self._as(dev, self.executive).write({"decision": "x"})
        with self.assertRaises(UserError):
            self._as(dev, self.executive).action_decide()

    def test_locked_and_empty(self):
        dev = self._dev(description=False)
        with self.assertRaises(UserError):
            self._as(dev, self.monitor).action_report()
        dev.description = "وصف"
        self._as(dev, self.monitor).action_report()
        with self.assertRaises(UserError):
            self._as(dev, self.office).write({"subject": "تغيير"})
        with self.assertRaises(UserError):
            dev.unlink()

    def test_late_cron(self):
        dev = self._to_correcting(self._dev())
        Dev = self.env["nffcd.gov.deviation"]
        self.assertFalse(Dev._cron_nffcd_gov_deviation_late(today=dev.date_due))
        late = Dev._cron_nffcd_gov_deviation_late(today=dev.date_due + timedelta(days=1))
        self.assertEqual(late, dev)
        self.assertTrue(dev.is_late)
        self.assertFalse(Dev._cron_nffcd_gov_deviation_late(today=dev.date_due + timedelta(days=2)), "once")

    def test_access(self):
        dev = self._dev()
        self._as(dev, self.monitor).action_report()
        Dev = self.env["nffcd.gov.deviation"]
        self.assertFalse(Dev.with_user(self.stranger).with_company(self.company).search([("id", "=", dev.id)]))
        with self.assertRaises(AccessError):
            dev.with_user(self.stranger).read(["subject"])
        with self.assertRaises(AccessError):
            dev.with_user(self.manager).read(["subject"])  # not the owner yet
        self.assertTrue(dev.with_user(self.monitor).read(["subject"]))
        self.assertTrue(dev.with_user(self.executive).read(["subject"]))
        self._as(dev, self.executive).write({"decision": "x"})
        self._as(dev, self.executive).action_decide()
        self.assertTrue(dev.with_user(self.manager).read(["subject"]), "owner reads")
        with self.assertRaises(AccessError):
            self._dev().with_user(self.executive).unlink()  # ED cannot delete, even a draft

    def test_late_memo_opens_delay_deviation(self):
        memo = self.env["nffcd.gov.memo"].with_user(self.monitor).with_company(self.company).create(
            {"memo_type": "admin", "subject": "طلب", "body": "نص"})
        self._as(memo, self.monitor).action_submit()
        self._as(memo, self.office).action_screen()
        self._as(memo, self.executive).write({"routed_department_id": self.dept.id})
        self._as(memo, self.executive).action_decide_route()
        self._as(memo, self.office).action_issue_assignments()
        Memo = self.env["nffcd.gov.memo"]
        Memo._cron_nffcd_gov_memo_late(today=memo.date_due + timedelta(days=1))
        dev = self.env["nffcd.gov.deviation"].search([("memo_id", "=", memo.id)])
        self.assertEqual(len(dev), 1)
        self.assertEqual((dev.source, dev.state, dev.stage, dev.department_id), ("delay", "reported", "office",
                                                                                  self.dept))
        memo.sudo().is_late = False
        Memo._cron_nffcd_gov_memo_late(today=memo.date_due + timedelta(days=2))
        self.assertEqual(self.env["nffcd.gov.deviation"].search_count([("memo_id", "=", memo.id)]), 1, "once")

    def test_late_resolution_opens_delay_deviation(self):
        secretary, chairman = self.office, self.executive
        board = self.env["nffcd.gov.board"].create({
            "name": "لجنة (اختبار الانحرافات)", "board_type": "committee", "company_id": self.company.id,
            "chairman_id": chairman.id, "secretary_id": secretary.id,
            "member_ids": [Command.set([self.monitor.id])]})
        meeting = self.env["nffcd.gov.meeting"].with_user(secretary).create(
            {"board_id": board.id, "agenda_ids": [Command.create({"name": "بند"})]})
        meeting.action_invite()
        meeting.action_start()
        resolution = self.env["nffcd.gov.resolution"].with_user(secretary).create({
            "agenda_id": meeting.agenda_ids.id, "text": "قرار", "owner_id": self.manager.id,
            "date_due": date.today() + timedelta(days=1)})
        resolution.action_open_voting()
        for member in (chairman, self.monitor):
            resolution.with_user(member).action_vote_yes()
        resolution.action_close_voting()
        self.assertEqual(resolution.state, "issued")
        self.env["nffcd.gov.resolution"]._cron_nffcd_gov_late(today=date.today() + timedelta(days=3))
        dev = self.env["nffcd.gov.deviation"].search([("resolution_id", "=", resolution.id)])
        self.assertEqual((len(dev), dev.source, dev.department_id), (1, "delay", self.dept))
