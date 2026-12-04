from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceStrategy(TransactionCase):
    """SP1–SP3 strategic plan + SD1–SD3 strategic proposals."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, no_mail_to_attendees=True))
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار الاستراتيجية"})
        cls.child = cls.env["res.company"].create({"name": "فرع اختبار الاستراتيجية", "parent_id": cls.company.id})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids, company=None):
            company = company or cls.company
            return Users.create({
                "name": login, "login": login, "company_id": company.id,
                "company_ids": [Command.set(company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.office = user("qa.str.office.t", "nffcd_governance.group_gov_office")
        cls.executive = user("qa.str.ed.t", "nffcd_governance.group_gov_executive")
        cls.manager = user("qa.str.mgr.t")
        cls.child_manager = user("qa.str.childmgr.t", company=cls.child)
        cls.secretary = user("qa.str.sec.t")
        cls.chairman = user("qa.str.chair.t")
        cls.members = [user("qa.str.member%s.t" % i) for i in range(2)]
        cls.board = cls.env["nffcd.gov.board"].create({
            "name": "مجلس أمناء (اختبار الاستراتيجية)", "company_id": cls.company.id, "board_type": "board",
            "chairman_id": cls.chairman.id, "secretary_id": cls.secretary.id,
            "member_ids": [Command.set([u.id for u in cls.members])],
        })
        Dept, Emp = cls.env["hr.department"], cls.env["hr.employee"]
        cls.dept = Dept.create({"name": "إدارة البرامج (اختبار)", "company_id": cls.company.id})
        cls.dept.manager_id = Emp.create({"name": "مدير البرامج", "user_id": cls.manager.id,
                                          "department_id": cls.dept.id, "company_id": cls.company.id})
        cls.child_dept = Dept.create({"name": "إدارة الفرع (اختبار)", "company_id": cls.child.id})
        cls.child_dept.manager_id = Emp.create({"name": "مدير الفرع", "user_id": cls.child_manager.id,
                                                "department_id": cls.child_dept.id, "company_id": cls.child.id})
        Dept.create({"name": "إدارة بدون مدير (اختبار)", "company_id": cls.company.id})

    def _as(self, record, user, company=None):
        return record.with_user(user).with_company(company or self.company)

    def _vote(self, agenda, vote="yes"):
        meeting = agenda.sudo().meeting_id.with_user(self.secretary)
        if meeting.state == "draft":
            meeting.action_invite()
            meeting.action_start()
        Resolution = self.env["nffcd.gov.resolution"].with_user(self.secretary).with_context(
            default_agenda_id=agenda.id)
        defaults = Resolution.default_get(["text", "owner_id"])
        resolution = Resolution.create({
            "agenda_id": agenda.id, "text": defaults["text"],
            "owner_id": defaults.get("owner_id") or self.office.id, "date_due": date.today() + timedelta(days=30)})
        resolution.action_open_voting()
        for member in [self.chairman] + self.members:
            getattr(resolution.with_user(member), "action_vote_%s" % vote)()
        resolution.action_close_voting()
        return resolution

    def _active_plan(self):
        plan = self.env["nffcd.gov.policy"].with_user(self.office).with_company(self.company).create({
            "code": "STR-T-01", "name": "الخطة الاستراتيجية 2026-2030", "policy_type": "strategy",
            "summary": "رؤية ورسالة وأهداف"})
        self._as(plan, self.office).action_submit()
        self._as(plan, self.executive).action_approve()
        self._vote(plan.sudo().agenda_id)
        self.assertEqual(plan.state, "active")
        return plan

    # ------------------------------------------------------------------ SP1 / SP2
    def test_years_default_and_check(self):
        plan = self.env["nffcd.gov.policy"].with_user(self.office).with_company(self.company).create({
            "code": "STR-T-02", "name": "خطة", "policy_type": "strategy", "summary": "x",
            "date_effective": date(2027, 1, 1)})
        self.assertEqual((plan.year_from, plan.year_to), (2027, 2031), "5 years from the effective year")
        with self.assertRaises(UserError):
            plan.write({"year_to": 2026})
        policy = self.env["nffcd.gov.policy"].with_user(self.office).with_company(self.company).create({
            "code": "POL-T-STR", "name": "سياسة", "summary": "x"})
        self.assertFalse(policy.year_from, "only strategic plans have years")

    def test_active_plan_sent_to_managers(self):
        plan = self._active_plan()
        acks = plan.sudo().ack_ids
        self.assertEqual(acks.user_id, self.manager | self.child_manager, "every department manager incl. subsidiaries")
        self.assertEqual((plan.ack_total, plan.ack_done), (2, 0))
        self.assertEqual(len(plan.sudo().activity_ids.filtered(lambda a: a.user_id == self.manager)), 1)
        mine = self._as(plan, self.manager)
        self.assertTrue(mine.can_ack)
        mine.action_acknowledge()
        self.assertTrue(acks.filtered(lambda a: a.user_id == self.manager).date_ack)
        self.assertFalse(plan.sudo().activity_ids.filtered(lambda a: a.user_id == self.manager))
        with self.assertRaises(UserError):
            self._as(plan, self.manager).action_acknowledge()
        # the subsidiary manager closes the activity from the chatter: counts as «تم الاطلاع»
        activity = plan.sudo().activity_ids.filtered(lambda a: a.user_id == self.child_manager)
        activity.with_user(self.child_manager).action_feedback(feedback="تمام")
        plan.invalidate_recordset()
        self.assertEqual(plan.ack_done, 2)
        with self.assertRaises(UserError):
            self._as(plan, self.office).action_acknowledge()

    # ------------------------------------------------------------------ SP2 / SP3
    def test_kpis_and_execution_rate(self):
        plan = self._active_plan()
        Kpi = self.env["nffcd.gov.kpi"].with_user(self.office).with_company(self.company)
        kpi = Kpi.create({"name": "أسر مستفيدة", "department_id": self.dept.id, "target": 120,
                          "year": plan.year_from})
        self.assertEqual(kpi.strategy_id, plan, "default = the active plan of the company")
        kpi.value_ids.filtered(lambda v: v.month == "1").write({"value": 10})
        self.assertTrue(kpi.achievement)
        outside = Kpi.create({"name": "خارج المدة", "department_id": self.dept.id, "target": 10,
                              "year": plan.year_to + 1, "strategy_id": plan.id})
        plan.invalidate_recordset()
        self.assertEqual(plan.kpi_count, 1, "only KPIs inside the plan years")
        self.assertEqual(plan.execution_rate, round(kpi.achievement))
        self.assertGreaterEqual(plan.decision_count, 1, "the approval resolution")
        copies = kpi.action_copy_next_year()
        new = self.env["nffcd.gov.kpi"].search([("name", "=", kpi.name), ("year", "=", kpi.year + 1),
                                                 ("company_id", "=", self.company.id)])
        self.assertEqual(new.strategy_id, plan, "kept on «نسخ للسنة التالية»")
        self.assertTrue(copies)
        self.assertTrue(outside)
        action = plan.action_open_strategy_kpis()
        self.assertIn(kpi.id, action["domain"][0][2])
        dashboard = self.env["nffcd.gov.dashboard"].with_user(self.executive).with_company(self.company).create({
            "year": date.today().year})
        self.assertEqual(dashboard.strategy_plan_id, plan)
        self.assertEqual(dashboard.strategy_rate, plan.execution_rate)
        self.assertEqual(dashboard.action_open_strategy()["res_id"], plan.id)
        policy = self.env["nffcd.gov.policy"].with_user(self.office).with_company(self.company).create({
            "code": "POL-T-NS", "name": "سياسة عادية", "summary": "x"})
        with self.assertRaises(UserError):
            Kpi.create({"name": "خطأ", "department_id": self.dept.id, "target": 1, "strategy_id": policy.id})

    # ------------------------------------------------------------------ SD
    def _proposal(self):
        memo = self.env["nffcd.gov.memo"].with_user(self.manager).with_company(self.company).create({
            "memo_type": "strategic", "proposal_kind": "program", "subject": "برنامج تمكين اقتصادي للأسر",
            "body": "مقترح", "department_id": self.dept.id})
        self._as(memo, self.manager).action_submit()
        self._as(memo, self.office).write({"screening_note": "مستوفي"})
        self._as(memo, self.office).action_screen()
        return memo

    def test_proposal_needs_kind_and_board_button(self):
        memo = self.env["nffcd.gov.memo"].with_user(self.manager).with_company(self.company).create({
            "memo_type": "strategic", "subject": "توسع", "body": "x", "department_id": self.dept.id})
        with self.assertRaises(UserError):
            self._as(memo, self.manager).action_submit()
        memo.with_user(self.manager).write({"proposal_kind": "expansion"})
        self._as(memo, self.manager).action_submit()
        self._as(memo, self.office).action_screen()
        ed = self._as(memo, self.executive)
        self.assertTrue(ed.can_send_board)
        with self.assertRaises(UserError):
            ed.action_decide_approve()
        with self.assertRaises(UserError):
            self._as(memo, self.office).action_send_board()

    def test_proposal_board_approves(self):
        memo = self._proposal()
        self.assertEqual(memo.proposal_kind, "program", "default kind")
        self._as(memo, self.executive).action_send_board()
        self.assertEqual(memo.state, "in_progress")
        self.assertEqual(memo.board_state, "board")
        self.assertFalse(memo.date_due, "no memo late follow-up while the board decides")
        self.assertFalse(self._as(memo, self.manager).can_close)
        agenda = memo.sudo().agenda_ids
        self.assertEqual(len(agenda), 1)
        self.assertEqual(agenda.meeting_id.board_id, self.board)
        resolution = self._vote(agenda)
        self.assertIn("برنامج تمكين", resolution.text, "resolution pre-filled")
        self.assertEqual(resolution.owner_id, self.manager, "owner = proposing department manager")
        self.assertEqual(resolution.state, "issued")
        self.assertEqual((memo.state, memo.board_state, memo.board_resolution_id), ("closed", "issued", resolution))
        self.assertEqual(resolution.execution_state, "in_progress", "execution follows the resolution")

    def test_proposal_board_rejects(self):
        memo = self._proposal()
        self._as(memo, self.executive).action_send_board()
        self._vote(memo.sudo().agenda_ids, vote="no")
        self.assertEqual((memo.state, memo.board_state), ("closed", "rejected"))
        self.assertIn("رفض", memo.close_note)

    def test_proposal_carried_to_next_meeting(self):
        memo = self._proposal()
        self._as(memo, self.executive).action_send_board()
        agenda = memo.sudo().agenda_ids
        meeting = agenda.meeting_id.with_user(self.secretary)
        meeting.action_invite()
        meeting.action_start()
        meeting.write({"minutes": "تم التأجيل"})
        meeting.action_end()
        self.assertEqual(agenda.status, "postponed")
        new = memo.sudo().agenda_ids - agenda
        self.assertEqual(len(new), 1)
        self.assertNotEqual(new.meeting_id, meeting)
        self.assertEqual(new.meeting_id.state, "draft")
        self.assertEqual(memo.board_state, "board")

    def test_views_load(self):
        for model in ("nffcd.gov.policy", "nffcd.gov.memo", "nffcd.gov.kpi", "nffcd.gov.dashboard"):
            self.env[model].get_views([(False, "form")])
