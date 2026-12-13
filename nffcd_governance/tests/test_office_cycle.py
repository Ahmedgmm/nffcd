import base64

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

SCAN = base64.b64encode(b"%PDF-1.4 signed paper").decode()


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceOfficeCycle(TransactionCase):
    """G6 «دورة حياة المكتب الفني»: paper ED decision recorded by the office, opinion round 2,
    sender to-dos, department cards, archive on close."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار دورة المكتب الفني"})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.employee = user("qa.g6.emp.t")
        cls.boss = user("qa.g6.boss.t")
        cls.office = user("qa.g6.office.t", "nffcd_governance.group_gov_office")
        cls.ed = user("qa.g6.ed.t", "nffcd_governance.group_gov_executive")
        cls.target = user("qa.g6.target.t")
        Dept = cls.env["hr.department"]
        cls.dept = Dept.create({"name": "إدارة الطالب (G6)", "company_id": cls.company.id})
        cls.other = Dept.create({"name": "إدارة الرأي (G6)", "company_id": cls.company.id})
        Emp = cls.env["hr.employee"]
        boss = Emp.create({"name": "مدير الطالب", "user_id": cls.boss.id, "department_id": cls.dept.id,
                           "company_id": cls.company.id})
        Emp.create({"name": "موظف", "user_id": cls.employee.id, "department_id": cls.dept.id,
                    "company_id": cls.company.id, "parent_id": boss.id})
        target = Emp.create({"name": "مدير الرأي", "user_id": cls.target.id, "department_id": cls.other.id,
                             "company_id": cls.company.id})
        cls.dept.manager_id = boss
        cls.other.manager_id = target

    # ------------------------------------------------------------------ helpers
    def _as(self, rec, user):
        return rec.with_user(user).with_company(self.company)

    def _memo(self, **vals):
        att = self.env["ir.attachment"].with_user(self.employee).create({"name": "مستند.pdf", "datas": SCAN})
        values = {"memo_type": "purchase", "subject": "شراء أجهزة", "body": "نص",
                  "attachment_ids": [Command.set(att.ids)]}
        values.update(vals)
        return self.env["nffcd.gov.memo"].with_user(self.employee).with_company(self.company).create(values)

    def _presented(self, memo=None):
        memo = memo or self._memo()
        self._as(memo, self.employee).action_submit()
        self._as(memo, self.office).write({"screening_note": "مستوفية"})
        self._as(memo, self.office).action_screen()
        self.assertEqual(memo.state, "decision")
        return memo

    def _record(self, memo, decision, **vals):
        values = {"memo_id": memo.id, "decision": decision, "scan": SCAN, "scan_name": "قرار.pdf"}
        values.update(vals)
        wiz = self.env["nffcd.gov.memo.decision.wizard"].with_user(self.office).with_company(self.company).create(values)
        return wiz.action_confirm()

    # ------------------------------------------------------------------ tests
    def test_print_folder_and_record_approve(self):
        memo = self._presented()
        self.assertFalse(self._as(memo, self.ed).can_record, "the ED gets no buttons")
        self.assertTrue(self._as(memo, self.office).can_record)
        with self.assertRaises(UserError):
            self._as(memo, self.employee).action_print_folder()
        action = self._as(memo, self.office).action_print_folder()
        self.assertEqual(action["report_name"], "nffcd_governance.report_gov_memo_folder")
        self.assertEqual(memo.state, "paper")
        self.assertTrue(memo.presented_date)
        html = self.env["ir.actions.report"]._render_qweb_html("nffcd_governance.report_gov_memo_folder", memo.ids)[0]
        self.assertIn("حافظة العرض".encode(), html)
        with self.assertRaises(UserError):
            self._record(memo, "approve", scan=False)
        self._record(memo, "approve", department_id=self.other.id)
        self.assertEqual(memo.state, "assign")
        self.assertEqual(memo.decision, "approve")
        self.assertEqual(memo.decided_by_id, self.ed, "decided_by = ED")
        self.assertEqual(memo.recorded_by_id, self.office, "recorded_by = office")
        self.assertEqual(memo.decision_round, 1)
        self.assertEqual(len(memo.decision_attachment_ids), 1)
        line = memo.assignment_ids
        self.assertEqual(line.line_type, "execute")
        self.assertEqual(line.department_id, self.other)
        self.assertEqual(line.user_id, self.target)
        self.assertEqual(line.file_ids, memo.attachment_ids, "memo files go with the referral")
        self.assertEqual(memo.citadel_authority_state, "completed")

    def test_opinion_round_two(self):
        memo = self._presented()
        self._as(memo, self.office).action_print_folder()
        with self.assertRaises(UserError):
            self._record(memo, "opinion")  # no departments
        self._record(memo, "opinion", department_ids=[Command.set(self.other.ids)], note="رأيكم في المواصفات")
        self.assertEqual(memo.state, "opinion")
        self.assertEqual(memo.citadel_authority_state, "pending", "ED step stays open until the final round")
        line = memo.assignment_ids
        self.assertEqual((line.line_type, line.user_id, line.name), ("opinion", self.target, "رأيكم في المواصفات"))
        self.assertTrue(line.activity_ids.filtered(lambda a: a.user_id == self.target))
        self.assertTrue(self._as(line, self.target).can_act)
        self._as(line, self.target).write({"result": "موافقين بشرط الضمان"})
        self.assertTrue(line.ref_name.startswith("REF/"), "a sent referral gets a REF number")
        self.assertFalse(line.reply_name)
        self._as(line, self.target).action_done()
        self.assertTrue(line.reply_name.startswith("REP/"), "a reply gets a REP number")
        self.assertEqual(memo.state, "decision", "last opinion reply → back to «بانتظار العرض»")
        self.assertIn(line.reply_name, "".join(str(b) for b in memo.message_ids.mapped("body")))
        html = self.env["ir.actions.report"]._render_qweb_html(
            "nffcd_governance.action_report_gov_memo_folder", memo.ids)[0].decode()
        for text in (line.ref_name, line.reply_name, "موافقين بشرط الضمان", "ردود الإدارات"):
            self.assertIn(text, html, "round-2 folder prints the department replies")
        self._as(memo, self.office).action_print_folder()
        self._record(memo, "approve")
        self.assertEqual(memo.decision_round, 2)
        self.assertEqual(memo.state, "assign")
        self.assertEqual(len(memo.decision_attachment_ids), 2)
        exec_line = memo.assignment_ids.filtered(lambda l: l.line_type == "execute")
        self.assertEqual(len(exec_line), 1)
        self._as(memo, self.office).action_issue_assignments()
        self.assertEqual(memo.state, "in_progress")
        self.assertFalse(line.activity_ids, "done opinion lines are not re-sent")

    def test_reject_closes_and_archives(self):
        memo = self._presented()
        with self.assertRaises(UserError):
            self._record(memo, "reject")  # no reason
        self._record(memo, "reject", note="مش أولوية")
        self.assertEqual((memo.state, memo.decision, memo.decided_by_id), ("closed", "reject", self.ed))
        archive = self.env["nffcd.gov.archive"].search([("source_ref", "=", "nffcd.gov.memo,%s" % memo.id)])
        self.assertEqual(len(archive), 1)
        self.assertTrue(archive.title.startswith("قرار رفض"), archive.title)
        self.assertEqual(archive.big_file, "purchase")
        self.assertEqual(len(archive.attachment_ids), 2, "memo file + signed decision")

    def test_close_archives_bundle(self):
        memo = self._presented(self._memo(memo_type="project"))
        self._record(memo, "approve")
        self._as(memo, self.office).action_issue_assignments()
        line = memo.assignment_ids
        self._as(line, line.user_id).write({"result": "اتنفذ"})
        self._as(line, line.user_id).action_done()
        self._as(memo, self.office).action_close()
        archive = self.env["nffcd.gov.archive"].search([("source_ref", "=", "nffcd.gov.memo,%s" % memo.id)])
        self.assertEqual(archive.big_file, "project")
        self.assertEqual(archive.doc_type, "memo")
        self.assertIn("قرار قبول", archive.title)
        self.assertEqual(memo.archive_count, 1)

    def test_approve_with_copies(self):
        memo = self._presented()
        self._record(memo, "approve_copies", department_ids=[Command.set(self.other.ids)])
        self.assertEqual(memo.decision, "approve_copies")
        self.assertEqual(memo.copy_department_ids, self.other)
        self.assertTrue(memo.activity_ids.filtered(lambda a: a.user_id == self.target and "للعلم" in a.summary))
        self._as(memo, self.target).check_access("read")

    def test_waiting_documents_to_sender(self):
        memo = self._presented()
        self._record(memo, "approve", department_id=self.other.id)
        self._as(memo, self.office).action_issue_assignments()
        line = memo.assignment_ids
        with self.assertRaises(UserError):
            self._as(line, self.target).action_wait()  # nothing written
        self._as(line, self.target).write({"missing_note": "عروض أسعار"})
        self._as(line, self.target).action_wait()
        self.assertEqual(line.state, "waiting")
        self.assertTrue(line.activity_ids.filtered(lambda a: a.user_id == self.employee))
        sender_line = self._as(line, self.employee)
        self.assertTrue(sender_line.can_send_docs)
        with self.assertRaises(UserError):
            sender_line.action_send_docs()
        att = self.env["ir.attachment"].with_user(self.employee).create({"name": "عرض.pdf", "datas": SCAN})
        sender_line.write({"sender_reply": "مرفق العروض", "sender_attachment_ids": [Command.link(att.id)]})
        sender_line.action_send_docs()
        self.assertEqual(line.state, "open")
        self.assertTrue(line.activity_ids.filtered(lambda a: a.user_id == self.target))

    def test_manager_step_before_office(self):
        self.env["citadel.authority.policy"]._nffcd_gov_memo_add_manager_step(self.company)
        memo = self._memo()
        self._as(memo, self.employee).action_submit()
        self.assertEqual(memo.state, "manager")
        self.assertFalse(self._as(memo, self.office).can_screen)
        self.assertTrue(self._as(memo, self.boss).can_screen)
        self._as(memo, self.boss).action_screen()
        self.assertEqual(memo.state, "registered")
        self._as(memo, self.office).action_screen()
        self.assertEqual(memo.state, "decision")

    def test_department_cards(self):
        memo = self._presented()
        self._record(memo, "opinion", department_ids=[Command.set(self.other.ids)])
        board = self.env["nffcd.gov.office.dashboard"].with_user(self.office).with_company(self.company).create({})
        self.assertIn(self.other, board.department_ids)
        self.assertEqual(self.other.gov_open_lines, 1)
        self.assertEqual(self.other.gov_late_lines, 0)
        self.assertEqual(board.paper, 1)
        action = self.other.action_gov_open_lines()
        self.assertEqual(self.env[action["res_model"]].search_count(action["domain"]), 1)

    def test_office_menus_match_design(self):
        names = [self.env.ref("nffcd_governance.%s" % x).name for x in (
            "menu_gov_office_dashboard", "menu_gov_office_inbox", "menu_gov_office_files",
            "menu_gov_office_assignments", "menu_gov_office_waiting_docs", "menu_gov_office_replies",
            "menu_gov_office_decisions", "menu_gov_office_closed")]
        self.assertEqual(names, ["لوحة العمل", "الوارد", "حافظات العرض", "الإحالات", "طلبات الاستكمال",
                                 "ردود الإحالات", "البت", "الأرشيف"])

    def test_views_load(self):
        for model in ("nffcd.gov.memo.decision.wizard", "nffcd.gov.memo", "nffcd.gov.memo.assignment",
                      "nffcd.gov.office.dashboard", "nffcd.gov.archive"):
            self.env[model].get_views([(False, "form")])
