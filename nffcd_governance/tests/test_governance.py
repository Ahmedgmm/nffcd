from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceMeeting(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, no_mail_to_attendees=True))
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.manager = user("qa.gov.manager.t", "nffcd_governance.group_gov_manager")
        cls.secretary = user("qa.gov.secretary.t")
        cls.chairman = user("qa.gov.chairman.t")
        cls.members = [user("qa.gov.member%s.t" % i) for i in range(4)]
        cls.outsider = user("qa.gov.outsider.t", "nffcd_governance.group_gov_member")
        cls.board = cls.env["nffcd.gov.board"].with_user(cls.manager).create({
            "name": "مجلس اختبار",
            "chairman_id": cls.chairman.id,
            "secretary_id": cls.secretary.id,
            "member_ids": [Command.set([u.id for u in cls.members])],
        })
        cls.Meeting = cls.env["nffcd.gov.meeting"]

    def _meeting(self, with_agenda=True):
        vals = {"board_id": self.board.id, "location": "قاعة الاجتماعات"}
        if with_agenda:
            vals["agenda_ids"] = [Command.create({"name": "اعتماد محضر الاجتماع السابق"}),
                                  Command.create({"name": "عرض الموازنة", "presenter_id": self.chairman.id})]
        return self.Meeting.with_user(self.secretary).create(vals)

    def test_board_people_and_quorum(self):
        self.assertIn(self.chairman, self.board.member_ids, "chairman is added to members")
        self.assertEqual(self.board.member_count, 5)
        self.assertEqual(self.board.quorum_needed, 3)
        for member in self.members + [self.chairman]:
            self.assertTrue(member.has_group("nffcd_governance.group_gov_member"))
        self.assertTrue(self.secretary.has_group("nffcd_governance.group_gov_secretary"))
        self.assertFalse(self.members[0].has_group("nffcd_governance.group_gov_secretary"))
        self.board.quorum_rule = "two_thirds"
        self.assertEqual(self.board.quorum_needed, 4)
        self.board.quorum_rule = "all"
        self.assertEqual(self.board.quorum_needed, 5)
        self.assertEqual(self.board.majority_rule, "simple")
        self.assertTrue(self.board.chairman_casting)
        self.assertFalse(self.board.abstain_as_against)

    def test_full_meeting_flow_and_lock(self):
        default = self.Meeting.with_user(self.secretary).new({})
        self.assertEqual(default.board_id, self.board, "secretary's board is the default")
        empty = self._meeting(with_agenda=False)
        self.assertEqual(len(empty.attendance_ids), 5, "members pre-filled as invitees")
        with self.assertRaises(UserError):
            empty.action_invite()
        meeting = self._meeting()
        self.assertIn("أضف", empty.next_step)
        with self.assertRaises(UserError):
            meeting.with_user(self.members[0]).action_invite()
        meeting.action_invite()
        self.assertEqual(meeting.state, "invited")
        self.assertEqual(meeting.number, 1)
        self.assertIn("اجتماع رقم 1", meeting.name)
        event = meeting.calendar_event_id
        self.assertTrue(event)
        self.assertEqual(set(event.partner_ids.ids), set(meeting.attendance_ids.user_id.partner_id.ids))
        self.assertFalse(meeting.activity_ids, "no extra calendar activity on the meeting")
        self.assertEqual(event.location, "قاعة الاجتماعات")
        # Moving the date moves the calendar event.
        new_date = meeting.date_start + timedelta(days=1)
        meeting.date_start = new_date
        self.assertEqual(event.start, new_date)
        second = self._meeting()
        second.action_invite()
        self.assertEqual(second.number, 2, "numbering per board and year")

        meeting.action_start()
        self.assertEqual(meeting.state, "held")
        self.assertTrue(meeting.quorum_ok)
        meeting.attendance_ids[:3].write({"status": "absent"})
        self.assertEqual(meeting.present_count, 2)
        self.assertFalse(meeting.quorum_ok)
        with self.assertRaises(UserError):
            meeting.action_end()
        meeting.attendance_ids[0].write({"status": "proxy", "proxy_id": self.members[3].id})
        self.assertTrue(meeting.quorum_ok, "proxy counts for quorum")
        with self.assertRaises(UserError):
            meeting.action_end()  # no minutes yet
        meeting.minutes = "<p>تمت مناقشة البنود.</p>"
        meeting.agenda_ids.write({"status": "discussed"})
        meeting.action_end()
        self.assertEqual(meeting.state, "minutes")
        self.assertTrue(meeting.activity_ids.filtered(lambda a: a.user_id == self.chairman))

        with self.assertRaises(UserError):
            meeting.with_user(self.members[1]).action_approve_minutes()
        meeting.with_user(self.chairman).action_approve_minutes()
        self.assertEqual(meeting.state, "approved")
        self.assertEqual(meeting.approved_by_id, self.chairman)
        self.assertFalse(meeting.activity_ids)
        with self.assertRaises(UserError):
            meeting.minutes = "<p>تعديل</p>"
        with self.assertRaises(UserError):
            meeting.agenda_ids[0].name = "تعديل"
        with self.assertRaises(UserError):
            meeting.attendance_ids[0].status = "absent"
        with self.assertRaises(UserError):
            meeting.unlink()

    def test_member_access(self):
        draft = self._meeting()
        member = self.members[0]
        self.assertFalse(self.Meeting.with_user(member).search([("id", "=", draft.id)]),
                         "members do not see drafts")
        draft.action_invite()
        self.assertTrue(self.Meeting.with_user(member).search([("id", "=", draft.id)]))
        self.assertEqual(len(draft.with_user(member).agenda_ids), 2)
        self.assertFalse(self.Meeting.with_user(self.outsider).search([("id", "=", draft.id)]),
                         "a member of another board does not see it")
        with self.assertRaises(AccessError):
            draft.with_user(member).write({"location": "x"})
        with self.assertRaises(AccessError):
            self.env["nffcd.gov.board"].with_user(self.secretary).create({
                "name": "x", "chairman_id": self.chairman.id, "secretary_id": self.secretary.id})

    def test_agenda_files_visible_to_members(self):
        meeting = self._meeting()
        att = self.env["ir.attachment"].with_user(self.secretary).create(
            {"name": "الموازنة.pdf", "raw": b"%PDF-1.4 test", "res_model": "nffcd.gov.agenda", "res_id": 0})
        meeting.agenda_ids[1].attachment_ids = [Command.link(att.id)]
        self.assertEqual((att.res_model, att.res_id), ("nffcd.gov.meeting", meeting.id))
        meeting.action_invite()
        self.assertEqual(att.with_user(self.members[0]).read(["name"])[0]["name"], "الموازنة.pdf")

    def test_cancel_reset_and_reports(self):
        meeting = self._meeting()
        meeting.action_invite()
        with self.assertRaises(UserError):
            meeting.unlink()
        meeting.action_cancel()
        self.assertEqual(meeting.state, "cancelled")
        self.assertFalse(meeting.calendar_event_id.active)
        meeting.action_reset_draft()
        self.assertEqual(meeting.state, "draft")
        self.assertFalse(meeting.calendar_event_id)
        meeting.action_invite()
        Report = self.env["ir.actions.report"]
        html = Report._render_qweb_html("nffcd_governance.report_gov_agenda", meeting.ids)[0]
        self.assertIn("عرض الموازنة", html.decode())
        meeting.action_start()
        meeting.minutes = "<p>محضر تجريبي</p>"
        html = Report._render_qweb_html("nffcd_governance.report_gov_minutes", meeting.ids)[0]
        self.assertIn("محضر تجريبي", html.decode())
        self.assertIn("لم يعتمد", html.decode())

    def test_views_load(self):
        for model in ("nffcd.gov.meeting", "nffcd.gov.board"):
            for view_type in ("form", "list"):
                self.env[model].get_view(view_type=view_type)
        self.env["nffcd.gov.meeting"].get_view(view_type="kanban")
        self.env["nffcd.gov.meeting"].get_view(view_type="calendar")

    def test_pdf_lines_drop_clipping_punctuation(self):
        lines = self.Meeting._nffcd_gov_lines("انعقد المجلس. تم التصديق، ونوقش البند: الموازنة 3.5 مليون.")
        self.assertEqual(lines, ["انعقد المجلس", "تم التصديق", "ونوقش البند", "الموازنة 3.5 مليون"])
        self.assertTrue(all(len(line) <= 20 for line in self.Meeting._nffcd_gov_lines("كلمة " * 20, 20)))
