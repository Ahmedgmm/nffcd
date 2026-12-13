from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceMemo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار المذكرات"})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.employee = user("qa.memo.emp.t")
        cls.colleague = user("qa.memo.colleague.t")
        cls.stranger = user("qa.memo.stranger.t")
        cls.office = user("qa.memo.office.t", "nffcd_governance.group_gov_office")
        cls.executive = user("qa.memo.ed.t", "nffcd_governance.group_gov_executive")
        cls.target_manager = user("qa.memo.target.t")
        Dept = cls.env["hr.department"]
        cls.dept = Dept.create({"name": "إدارة المذكرات (اختبار)", "company_id": cls.company.id})
        cls.other_dept = Dept.create({"name": "إدارة أخرى (اختبار)", "company_id": cls.company.id})
        Emp = cls.env["hr.employee"]
        Emp.create({"name": "موظف", "user_id": cls.employee.id, "department_id": cls.dept.id,
                    "company_id": cls.company.id})
        Emp.create({"name": "زميل", "user_id": cls.colleague.id, "department_id": cls.dept.id,
                    "company_id": cls.company.id})
        target = Emp.create({"name": "مدير الإدارة الأخرى", "user_id": cls.target_manager.id,
                             "department_id": cls.other_dept.id, "company_id": cls.company.id})
        cls.other_dept.manager_id = target

    def _memo(self, **vals):
        values = {"memo_type": "admin", "subject": "طلب اعتماد خطة", "body": "نص المذكرة"}
        values.update(vals)
        return self.env["nffcd.gov.memo"].with_user(self.employee).with_company(self.company).create(values)

    def _as(self, memo, user):
        return memo.with_user(user).with_company(self.company)

    def _to_decision(self, memo):
        self._as(memo, self.employee).action_submit()
        self._as(memo, self.office).write({"screening_note": "مستوفية"})
        self._as(memo, self.office).action_screen()
        return memo

    def _issue(self, memo):
        self._as(memo, self.office).action_issue_assignments()
        return memo

    # ------------------------------------------------------------------ create / submit
    def test_authority_matrix_shows_memo_policy(self):
        """«مصفوفة الصلاحيات» draws «مذكرة عرض» once the company has its policy; unused addon types stay hidden."""
        Dashboard = self.env["citadel.authority.dashboard"].with_company(self.company)
        keys = [block["key"] for block in Dashboard.get_dashboard_data()["blocks"]]
        self.assertNotIn("gov_policy", keys)
        self.env["citadel.authority.policy"]._nffcd_gov_memo_default_policy(self.company)
        blocks = {block["key"]: block for block in Dashboard.get_dashboard_data()["blocks"]}
        self.assertIn("purchase_order", blocks)
        self.assertEqual(blocks["gov_memo"]["label"], "مذكرة عرض")
        self.assertEqual(blocks["gov_memo"]["policies"], 1)
        self.assertEqual(len(blocks["gov_memo"]["flows"][0]["steps"]), 2)

    def test_defaults_and_numbering(self):
        memo = self._memo()
        self.assertEqual(memo.department_id, self.dept, "default = requester's department")
        self.assertEqual(memo.user_id, self.employee)
        self.assertEqual(memo.name, "/")
        self.assertEqual(memo.display_name, "مذكرة جديدة - طلب اعتماد خطة")
        self.assertTrue(memo.can_submit)
        self._as(memo, self.employee).action_submit()
        self.assertEqual(memo.state, "registered")
        year = fields.Date.context_today(memo).year
        self.assertTrue(memo.name.startswith("MEMO/%s/" % year), memo.name)
        policy = self.env["citadel.authority.policy"].search(
            [("document_type", "=", "gov_memo"), ("company_id", "=", self.company.id)])
        self.assertEqual(len(policy), 1, "default policy created on first submit")
        self.assertEqual(policy.step_ids.sorted("sequence").role_id.mapped("code"), ["GOV_OFFICE", "GOV_EXECUTIVE"])
        self.assertEqual(memo.citadel_authority_state, "pending")
        # Second memo reuses the same policy and gets the next number.
        second = self._memo(subject="مذكرة ثانية")
        self._as(second, self.employee).action_submit()
        self.assertEqual(len(self.env["citadel.authority.policy"].search(
            [("document_type", "=", "gov_memo"), ("company_id", "=", self.company.id)])), 1)
        self.assertNotEqual(second.name, memo.name)

    def test_submit_needs_content_and_locks(self):
        memo = self._memo(body=False)
        with self.assertRaises(UserError):
            self._as(memo, self.employee).action_submit()
        memo.body = "نص"
        self._as(memo, self.employee).action_submit()
        with self.assertRaises(UserError):
            self._as(memo, self.office).write({"subject": "تغيير بعد الإرسال"})
        with self.assertRaises(UserError):
            memo.unlink()
        with self.assertRaises(UserError):
            self._as(memo, self.employee).action_submit()

    # ------------------------------------------------------------------ technical office / ED
    def test_screen_then_approve(self):
        memo = self._memo()
        self._as(memo, self.employee).action_submit()
        self.assertTrue(self._as(memo, self.office).can_screen)
        self.assertFalse(self._as(memo, self.office).can_decide)
        self.assertFalse(self._as(memo, self.executive).can_decide, "ED waits for the office")
        with self.assertRaises(UserError):
            self._as(memo, self.executive).action_decide_approve()
        with self.assertRaises(UserError):
            self._as(memo, self.employee).action_screen()
        self._as(memo, self.office).action_screen()
        self.assertEqual(memo.state, "decision")
        self.assertTrue(self._as(memo, self.executive).can_decide)
        self.assertFalse(self._as(memo, self.office).can_decide)
        self._as(memo, self.executive).action_decide_approve()
        self.assertEqual(memo.state, "assign", "G5: decision → «توزيع التكليفات»")
        self.assertEqual(memo.stage, "decided")
        self.assertEqual(memo.decision, "approve")
        self.assertEqual(memo.decided_by_id, self.executive)
        self.assertEqual(memo.owner_id, self.employee, "approve without owner → requester follows up")
        self.assertEqual(memo.date_due, fields.Date.context_today(memo) + timedelta(days=14))
        self.assertEqual(memo.citadel_authority_state, "completed")
        line = memo.assignment_ids
        self.assertEqual((len(line), line.user_id, line.date_due, line.department_id),
                         (1, self.employee, memo.date_due, self.dept), "one line pre-filled from the decision")
        self.assertTrue(memo.activity_ids.filtered(lambda a: a.user_id == self.office), "office distributes")
        self.assertTrue(self._as(memo, self.office).can_issue)
        self.assertFalse(self._as(memo, self.executive).can_issue)
        self._issue(memo)
        self.assertEqual(memo.state, "in_progress")
        activity = line.activity_ids.filtered(lambda a: a.user_id == self.employee)
        self.assertEqual(activity.date_deadline, line.date_due)

    def test_route_to_department(self):
        memo = self._to_decision(self._memo())
        with self.assertRaises(UserError):
            self._as(memo, self.executive).action_decide_route()  # no department chosen
        due = fields.Date.context_today(memo) + timedelta(days=5)
        self._as(memo, self.executive).write({"routed_department_id": self.other_dept.id, "date_due": due,
                                             "decision_note": "تنفذ الإدارة الأخرى"})
        self._as(memo, self.executive).action_decide_route()
        self.assertEqual(memo.state, "assign")
        self.assertEqual(memo.decision, "route")
        self.assertEqual(memo.owner_id, self.target_manager, "owner = routed department manager")
        line = memo.assignment_ids
        self.assertEqual((line.department_id, line.user_id, line.date_due, line.name),
                         (self.other_dept, self.target_manager, due, "تنفذ الإدارة الأخرى"))
        self._issue(memo)
        self.assertTrue(line.activity_ids.filtered(lambda a: a.user_id == self.target_manager))
        # The routed owner reads it and finishes the line; only the office closes the file.
        self.assertTrue(self._as(memo, self.target_manager).subject)
        with self.assertRaises(UserError):
            self._as(memo, self.employee).action_close()
        with self.assertRaises(UserError):
            self._as(memo, self.office).action_close()  # line still open
        with self.assertRaises(UserError):
            self._as(line, self.target_manager).action_done()  # no result / proof
        self._as(line, self.target_manager).write({"result": "تم"})
        self._as(line, self.target_manager).action_done()
        self.assertEqual(line.state, "done")
        self.assertFalse(line.activity_ids)
        self.assertTrue(memo.activity_ids.filtered(lambda a: a.user_id == self.office), "office: close the file")
        with self.assertRaises(UserError):
            self._as(memo, self.target_manager).action_close()  # office only
        self._as(memo, self.office).action_close()
        self.assertEqual(memo.state, "closed")
        self.assertIn("تم", memo.close_note)
        self.assertFalse(memo.activity_ids)

    def test_route_department_without_manager_needs_owner(self):
        dept = self.env["hr.department"].create({"name": "بدون مدير", "company_id": self.company.id})
        memo = self._to_decision(self._memo())
        self._as(memo, self.executive).write({"routed_department_id": dept.id})
        with self.assertRaises(UserError):
            self._as(memo, self.executive).action_decide_route()
        self._as(memo, self.executive).write({"owner_id": self.colleague.id})
        self._as(memo, self.executive).action_decide_route()
        self.assertEqual(memo.owner_id, self.colleague)

    def test_reject_needs_reason_and_closes(self):
        memo = self._to_decision(self._memo())
        with self.assertRaises(UserError):
            self._as(memo, self.executive).action_decide_reject()
        self._as(memo, self.executive).write({"decision_note": "خارج الموازنة"})
        self._as(memo, self.executive).action_decide_reject()
        self.assertEqual(memo.state, "closed")
        self.assertEqual(memo.decision, "reject")
        self.assertEqual(memo.citadel_authority_state, "rejected")
        self.assertFalse(memo.owner_id)

    def test_reject_from_authority_app_by_office(self):
        memo = self._memo()
        self._as(memo, self.employee).action_submit()
        memo.citadel_authority_request_id.with_user(self.office).sudo()._citadel_reject("ناقصة مستندات")
        self.assertEqual(memo.state, "closed")
        self.assertEqual(memo.decision, "reject")
        self.assertEqual(memo.decision_note, "ناقصة مستندات")

    def test_clarify_returns_to_requester(self):
        memo = self._to_decision(self._memo())
        number = memo.name
        with self.assertRaises(UserError):
            self._as(memo, self.executive).action_clarify()  # question missing
        self._as(memo, self.executive).write({"decision_note": "ما التكلفة؟"})
        self._as(memo, self.executive).action_clarify()
        self.assertEqual(memo.state, "draft")
        self.assertEqual(memo.decision, "clarify")
        self.assertEqual(memo.citadel_authority_state, "cancelled")
        self.assertTrue(memo.activity_ids.filtered(lambda a: a.user_id == self.employee))
        # Requester answers and re-sends: same number, new approval round.
        self._as(memo, self.employee).write({"body": "التكلفة 10,000"})
        self._as(memo, self.employee).action_submit()
        self.assertEqual(memo.name, number)
        self.assertEqual(memo.state, "registered")
        self.assertFalse(memo.decision)
        self.assertEqual(memo.citadel_authority_state, "pending")

    def test_office_clarify_uses_screening_note(self):
        memo = self._memo()
        self._as(memo, self.employee).action_submit()
        with self.assertRaises(UserError):
            self._as(memo, self.office).action_clarify()
        self._as(memo, self.office).write({"screening_note": "ارفق العرض"})
        self._as(memo, self.office).action_clarify()
        self.assertEqual(memo.state, "draft")

    def test_single_step_policy_ed_decides_from_registered(self):
        policy = self.env["citadel.authority.policy"]._nffcd_gov_memo_default_policy(self.company)
        policy.step_ids.filtered(lambda s: s.role_id.code == "GOV_OFFICE").unlink()
        memo = self._memo()
        self._as(memo, self.employee).action_submit()
        self.assertFalse(self._as(memo, self.office).can_screen)
        self.assertTrue(self._as(memo, self.executive).can_decide)
        self._as(memo, self.executive).action_decide_approve()
        self.assertEqual(memo.state, "assign")

    # ------------------------------------------------------------------ follow-up
    def test_late_cron(self):
        memo = self._to_decision(self._memo())
        self._as(memo, self.executive).action_decide_approve()
        self._issue(memo)
        model = self.env["nffcd.gov.memo"]
        mine = lambda memos: memos.filtered(lambda m: m.company_id == self.company)  # noqa: E731 (dev DB data)
        self.assertFalse(mine(model._cron_nffcd_gov_memo_late(today=memo.date_due)))
        late = model._cron_nffcd_gov_memo_late(today=memo.date_due + timedelta(days=1))
        self.assertEqual(mine(late), memo)
        self.assertTrue(memo.is_late)
        self.assertIn(self.office.partner_id, memo.message_follower_ids.partner_id)
        self.assertFalse(mine(model._cron_nffcd_gov_memo_late(today=memo.date_due + timedelta(days=2))))
        self.assertIn(memo, model.search([("state", "=", "in_progress"), ("is_late", "=", True)]))
        self.assertEqual(memo.assignment_ids.follow_status, "late")

    # ------------------------------------------------------------------ access
    def test_access(self):
        memo = self._memo()
        # Department colleague reads, stranger does not.
        self.assertTrue(self._as(memo, self.colleague).subject)
        with self.assertRaises(AccessError):
            self._as(memo, self.stranger).read(["subject"])
        self.assertFalse(self.env["nffcd.gov.memo"].with_user(self.stranger).search([("id", "=", memo.id)]))
        # Colleague cannot edit someone else's draft.
        with self.assertRaises(AccessError):
            self._as(memo, self.colleague).write({"body": "تعديل"})
        # Office and ED see everything.
        self.assertTrue(self._as(memo, self.office).subject)
        self.assertTrue(self._as(memo, self.executive).subject)
        # Requester cannot edit after sending (rule + lock).
        self._as(memo, self.employee).action_submit()
        with self.assertRaises((AccessError, UserError)):
            self._as(memo, self.employee).write({"body": "بعد الإرسال"})

    def test_menu_for_every_user(self):
        menus = self.env["ir.ui.menu"].with_user(self.stranger)._visible_menu_ids()
        self.assertIn(self.env.ref("nffcd_governance.menu_gov_memos").id, menus)
        self.assertIn(self.env.ref("nffcd_governance.menu_gov_root").id, menus)
        self.assertNotIn(self.env.ref("nffcd_governance.menu_gov_meetings").id, menus)

    def test_pdf_and_agenda_link(self):
        memo = self._to_decision(self._memo(body="أولاً: شراء أجهزة. ثانياً، تدريب الموظفين"))
        self._as(memo, self.executive).action_decide_approve()
        self._issue(memo)
        html = self.env["ir.actions.report"]._render_qweb_html(
            "nffcd_governance.action_report_gov_memo", memo.ids)[0].decode()
        self.assertIn(memo.name, html)
        self.assertIn("شراء أجهزة", html)
        self.assertIn("المدير التنفيذي", html)
        self.assertIn("التكليفات", html)
        self.assertEqual(memo._nffcd_gov_pdf_lines("أولاً: شراء. ثانياً، تدريب"), ["أولاً", "شراء", "ثانياً", "تدريب"])
        board = self.env["nffcd.gov.board"].with_company(self.company).create({
            "name": "مجلس (اختبار مذكرات)", "company_id": self.company.id,
            "chairman_id": self.executive.id, "secretary_id": self.office.id,
            "member_ids": [Command.set((self.executive | self.colleague).ids)],
        })
        meeting = self.env["nffcd.gov.meeting"].create({"board_id": board.id})
        item = self.env["nffcd.gov.agenda"].create({"meeting_id": meeting.id, "name": "عرض المذكرة",
                                                    "memo_id": memo.id})
        memo.invalidate_recordset(["agenda_ids"])
        self.assertEqual(memo.sudo().agenda_ids, item, "employee outside the board does not read agenda lines")

    def test_views_load(self):
        for view in ("view_gov_memo_form", "view_gov_memo_list", "view_gov_memo_search"):
            self.env.ref("nffcd_governance.%s" % view)
        self.env["nffcd.gov.memo"].with_user(self.employee).get_views([(False, "form"), (False, "list"),
                                                                        (False, "search")])

    # ------------------------------------------------------------------ G5 assignments
    def _assigned(self):
        memo = self._to_decision(self._memo())
        self._as(memo, self.executive).action_decide_approve()
        return memo

    def test_multi_assignments_issue(self):
        memo = self._assigned()
        office = self._as(memo, self.office)
        office.write({"assignment_ids": [Command.create({"name": "تجهيز العرض", "department_id": self.other_dept.id})]})
        second = memo.assignment_ids.filtered(lambda l: l.name == "تجهيز العرض")
        self.assertEqual(second.user_id, self.target_manager, "default owner = department manager")
        self.assertEqual(second.date_due, fields.Date.context_today(memo) + timedelta(days=14))
        second.with_user(self.office).date_due = False
        with self.assertRaises(UserError):
            office.action_issue_assignments()  # «المشكلة / الحل»: missing الموعد
        second.with_user(self.office).date_due = fields.Date.context_today(memo) + timedelta(days=3)
        with self.assertRaises(UserError):
            self._as(memo, self.employee).action_issue_assignments()
        self._issue(memo)
        self.assertEqual(memo.state, "in_progress")
        self.assertEqual(memo.stage, "executing")
        for line in memo.assignment_ids:
            self.assertTrue(line.activity_ids.filtered(lambda a: a.user_id == line.user_id))
        self.assertEqual(memo.date_due, max(memo.assignment_ids.mapped("date_due")))
        self.assertEqual(memo.assignment_progress, "0 من 2 تم")
        with self.assertRaises(UserError):
            memo.assignment_ids.with_user(self.office).unlink()  # issued → cancel instead

    def test_line_access_and_waiting(self):
        memo = self._assigned()
        self._as(memo, self.office).write({"assignment_ids": [
            Command.create({"name": "تكليف الإدارة الأخرى", "department_id": self.other_dept.id})]})
        self._issue(memo)
        mine = memo.assignment_ids.filtered(lambda l: l.user_id == self.target_manager)
        other = memo.assignment_ids - mine
        Line = self.env["nffcd.gov.memo.assignment"].with_user(self.target_manager)
        self.assertEqual(Line.search([("memo_id", "=", memo.id)]), mine, "owner sees only own line")
        self.assertTrue(self._as(memo, self.target_manager).subject, "owner reads the memo")
        with self.assertRaises((AccessError, UserError)):
            self._as(other, self.target_manager).write({"result": "ليس لي"})
        with self.assertRaises(UserError):
            self._as(mine, self.target_manager).write({"name": "تغيير الإجراء"})
        with self.assertRaises(UserError):
            self._as(other, self.target_manager).action_done()
        with self.assertRaises(AccessError):
            self._as(mine, self.stranger).read(["name"])
        with self.assertRaises(UserError):
            self._as(mine, self.target_manager).action_wait()  # G6: what is missing must be written
        self._as(mine, self.target_manager).write({"missing_note": "صورة العقد"})
        self._as(mine, self.target_manager).action_wait()
        self.assertEqual(mine.follow_status, "waiting")
        self._as(mine, self.target_manager).action_resume()
        self.assertEqual(mine.state, "open")
        # proof file instead of a written result
        proof = self.env["ir.attachment"].with_user(self.target_manager).create(
            {"name": "إثبات.pdf", "raw": b"%PDF-1.4", "res_model": mine._name, "res_id": mine.id})
        self._as(mine, self.target_manager).write({"attachment_ids": [Command.link(proof.id)]})
        self._as(mine, self.target_manager).action_done()
        self.assertEqual(mine.state, "done")
        self.assertFalse(self._as(memo, self.office).can_close, "other line still open")
        with self.assertRaises(UserError):
            self._as(other, self.employee).action_cancel()  # office only
        self._as(other, self.office).action_cancel()
        self.assertTrue(self._as(memo, self.office).can_close)
        self._as(memo, self.office).action_close()
        self.assertEqual(memo.state, "closed")
        with self.assertRaises(UserError):
            self._as(mine, self.office).write({"name": "بعد الإغلاق"})

    def test_line_depends_on(self):
        memo = self._assigned()
        first = memo.assignment_ids
        self._as(memo, self.office).write({"assignment_ids": [Command.create({
            "name": "بعد الأول", "department_id": self.other_dept.id, "depends_on_id": first.id})]})
        self._issue(memo)
        second = memo.assignment_ids - first
        self._as(second, self.target_manager).write({"result": "تم"})
        with self.assertRaises(UserError):
            self._as(second, self.target_manager).action_done()
        self._as(first, self.employee).write({"result": "تم"})
        self._as(first, self.employee).action_done()
        self._as(second, self.target_manager).action_done()
        self.assertTrue(memo.assignments_done)

    def test_line_added_after_issue_notifies(self):
        memo = self._issue(self._assigned())
        self._as(memo, self.office).write({"assignment_ids": [
            Command.create({"name": "إضافي", "department_id": self.other_dept.id})]})
        extra = memo.assignment_ids.filtered(lambda l: l.name == "إضافي")
        self.assertTrue(extra.activity_ids.filtered(lambda a: a.user_id == self.target_manager))

    def test_office_dashboard(self):
        fresh = self._memo(subject="وارد")
        self._as(fresh, self.employee).action_submit()
        waiting = self._to_decision(self._memo(subject="عند المدير"))
        assign = self._assigned()
        late = self._issue(self._assigned())
        self.env["nffcd.gov.memo"]._cron_nffcd_gov_memo_late(today=late.date_due + timedelta(days=1))
        board = self.env["nffcd.gov.office.dashboard"].with_user(self.office).with_company(self.company).create({})
        self.assertEqual((board.new_in, board.preparing, board.waiting, board.late_lines), (1, 1, 1, 1))
        self.assertIn(fresh, board.action_memo_ids)
        self.assertIn(assign, board.action_memo_ids)
        self.assertNotIn(waiting, board.action_memo_ids)
        self.assertIn(late, board.decided_memo_ids)
        for card in ("new_in", "preparing", "waiting", "late_lines"):
            action = board.with_context(card=card).action_open_card()
            self.env[action["res_model"]].with_user(self.office).search(action["domain"])
        with self.assertRaises(AccessError):
            self.env["nffcd.gov.office.dashboard"].with_user(self.stranger).create({})
        menus = self.env["ir.ui.menu"].with_user(self.stranger)._visible_menu_ids()
        self.assertIn(self.env.ref("nffcd_governance.menu_gov_memo_assignments").id, menus)
        self.assertNotIn(self.env.ref("nffcd_governance.menu_gov_office_dashboard").id, menus)
        self.assertNotIn(self.env.ref("nffcd_governance.menu_gov_office_root").id, menus)
        office_menus = self.env["ir.ui.menu"].with_user(self.office)._visible_menu_ids()
        for xid in ("menu_gov_office_root", "menu_gov_office_dashboard", "menu_gov_office_inbox", "menu_gov_office_files",
                    "menu_gov_office_decisions", "menu_gov_office_assignments", "menu_gov_office_closed"):
            self.assertIn(self.env.ref("nffcd_governance." + xid).id, office_menus)
        self.env["nffcd.gov.memo.assignment"].with_user(self.employee).get_views(
            [(False, "form"), (False, "list"), (False, "search")])
        self.env["nffcd.gov.office.dashboard"].with_user(self.office).get_views([(False, "form")])
