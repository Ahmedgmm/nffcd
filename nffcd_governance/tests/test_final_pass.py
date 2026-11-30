"""Step 8 (final pass): fixes found in the end-to-end review."""

import glob
import os
import re
from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceFinalPass(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, no_mail_to_attendees=True))
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار المراجعة النهائية"})
        cls.child = cls.env["res.company"].create({"name": "فرع (اختبار المراجعة النهائية)",
                                                   "parent_id": cls.company.id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids, company=None):
            company = company or cls.company
            return Users.create({
                "name": login, "login": login, "company_id": company.id,
                "company_ids": [Command.set(company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.accountant = user("qa.fin8.acc.t", "eh_account_base.group_eh_manager")
        cls.office = user("qa.fin8.office.t", "nffcd_governance.group_gov_office")
        cls.executive = user("qa.fin8.ed.t", "nffcd_governance.group_gov_executive")
        cls.child_office = user("qa.fin8.childoffice.t", "nffcd_governance.group_gov_office", company=cls.child)
        cls.secretary = user("qa.fin8.sec.t")
        cls.chairman = user("qa.fin8.chair.t")
        cls.members = [user("qa.fin8.m%s.t" % i) for i in range(2)]
        cls.late_member = user("qa.fin8.late.t")
        cls.account = cls.env["account.account"].create({
            "name": "مصروف اختبار المراجعة", "code": "5997", "account_type": "expense",
            "company_ids": [Command.set(cls.company.ids)]})
        cls.board = cls.env["nffcd.gov.board"].create({
            "name": "مجلس أمناء (اختبار المراجعة)", "company_id": cls.company.id,
            "chairman_id": cls.chairman.id, "secretary_id": cls.secretary.id,
            "member_ids": [Command.set([u.id for u in cls.members])],
        })

    def _budget(self, code="FP1"):
        budget = self.env["eh.budget.budget"].with_user(self.accountant).create({
            "code": code, "name": "موازنة %s" % code, "company_id": self.company.id,
            "date_from": "2027-01-01", "date_to": "2027-12-31",
            "line_ids": [Command.create({"account_id": self.account.id, "period_from": "2027-01-01",
                                         "period_to": "2027-12-31", "budgeted_amount": 1000.0})],
        })
        budget.with_user(self.accountant).action_nffcd_gov_submit_board()
        return budget

    def _policy(self, code="POL-FP-1"):
        policy = self.env["nffcd.gov.policy"].with_user(self.office).create(
            {"code": code, "name": "لائحة اختبار", "summary": "بند"})
        policy.with_user(self.office).action_submit()
        policy.with_user(self.executive).action_approve()
        return policy

    # ------------------------------------------------------------------ messages
    def test_every_error_has_a_solution(self):
        """Every user error says «المشكلة:» and «الحل:» (plain Arabic for non-technical users)."""
        root = os.path.dirname(os.path.dirname(__file__))
        missing = []
        for path in glob.glob(os.path.join(root, "models", "*.py")):
            source = open(path, encoding="utf-8").read()
            for match in re.finditer(r"raise UserError\(_\((.*?)\)\s*(?:\)|,)", source, re.S):
                if "المشكلة" not in match.group(1) or "الحل" not in match.group(1):
                    missing.append("%s:%s" % (os.path.basename(path), source[:match.start()].count("\n") + 1))
        self.assertFalse(missing, "errors without «المشكلة / الحل»: %s" % missing)

    # ------------------------------------------------------------------ invitation
    def test_invite_follows_current_members(self):
        meeting = self.env["nffcd.gov.meeting"].with_user(self.secretary).create(
            {"board_id": self.board.id, "agenda_ids": [Command.create({"name": "بند"})]})
        self.board.write({"member_ids": [Command.link(self.late_member.id),
                                         Command.unlink(self.members[1].id)]})
        meeting.action_invite()
        self.assertIn(self.late_member, meeting.attendance_ids.user_id, "member added after the draft is invited")
        self.assertNotIn(self.members[1], meeting.attendance_ids.user_id, "removed member is not invited")
        self.assertIn(self.late_member.partner_id, meeting.calendar_event_id.partner_ids)

    # ------------------------------------------------------------------ carry-over
    def test_budget_not_decided_moves_to_next_meeting(self):
        budget = self._budget()
        line = budget.nffcd_gov_agenda_id
        meeting = line.meeting_id.with_user(self.secretary)
        meeting.action_invite()
        meeting.action_start()
        meeting.write({"minutes": "<p>اتأجل بند الموازنة</p>"})
        meeting.action_end()
        new_line = budget.nffcd_gov_agenda_id
        self.assertNotEqual(new_line, line)
        self.assertEqual(new_line.meeting_id.state, "draft")
        self.assertNotEqual(new_line.meeting_id, meeting)
        self.assertEqual(line.status, "postponed")
        self.assertEqual(new_line.name, line.name, "no «(copy)» in the moved line")
        self.assertIn("اتنقل لوحده", budget.message_ids[:1].body)
        self.assertEqual(budget.nffcd_gov_board_status, "on_agenda")
        self.assertTrue(new_line.meeting_id.activity_ids.filtered(lambda a: a.user_id == self.secretary))
        # decided in the next meeting → confirm works
        nxt = new_line.meeting_id.with_user(self.secretary)
        nxt.action_invite()
        nxt.action_start()
        resolution = self.env["nffcd.gov.resolution"].with_user(self.secretary).create({
            "agenda_id": new_line.id, "text": "اعتماد", "owner_id": self.accountant.id,
            "date_due": date.today() + timedelta(days=7)})
        resolution.action_open_voting()
        for member in [self.chairman] + self.members:
            resolution.with_user(member).action_vote_yes()
        resolution.action_close_voting()
        self.assertEqual(budget.nffcd_gov_board_status, "approved")

    def test_policy_moves_when_meeting_cancelled(self):
        policy = self._policy()
        line = policy.agenda_id
        line.meeting_id.with_user(self.secretary).action_cancel()
        self.assertNotEqual(policy.agenda_id, line)
        self.assertEqual(policy.agenda_id.meeting_id.state, "draft")
        self.assertEqual(policy.state, "approval")
        self.assertEqual(policy.agenda_id.policy_id, policy)

    def test_decided_lines_do_not_move(self):
        budget = self._budget("FP2")
        line = budget.nffcd_gov_agenda_id
        meeting = line.meeting_id.with_user(self.secretary)
        meeting.action_invite()
        meeting.action_start()
        resolution = self.env["nffcd.gov.resolution"].with_user(self.secretary).create({
            "agenda_id": line.id, "text": "اعتماد", "owner_id": self.accountant.id,
            "date_due": date.today() + timedelta(days=7)})
        resolution.action_open_voting()
        for member in [self.chairman] + self.members:
            resolution.with_user(member).action_vote_no()
        resolution.action_close_voting()
        meeting.write({"minutes": "<p>محضر</p>"})
        meeting.action_end()
        self.assertEqual(budget.nffcd_gov_agenda_id, line)
        self.assertEqual(budget.nffcd_gov_board_status, "rejected")

    def test_pending_line_cannot_be_deleted(self):
        policy = self._policy("POL-FP-2")
        with self.assertRaises(UserError):
            policy.agenda_id.with_user(self.secretary).unlink()
        with self.assertRaises(UserError):
            policy.agenda_id.meeting_id.with_user(self.secretary).unlink()

    # ------------------------------------------------------------------ company isolation
    def test_subsidiary_reads_but_cannot_edit_parent_policy(self):
        policy = self.env["nffcd.gov.policy"].with_user(self.office).create(
            {"code": "POL-FP-3", "name": "مسودة الأم", "summary": "x"})
        Policy = self.env["nffcd.gov.policy"].with_user(self.child_office).with_context(allowed_company_ids=[self.child.id])
        self.assertTrue(Policy.search([("id", "=", policy.id)]), "the parent's policy stays readable")
        with self.assertRaises(AccessError):
            policy.with_user(self.child_office).with_context(allowed_company_ids=[self.child.id]).write({"name": "تعديل من الفرع"})
        with self.assertRaises(AccessError):
            policy.with_user(self.child_office).with_context(allowed_company_ids=[self.child.id]).unlink()
        own = Policy.create({"code": "POL-FP-4", "name": "لائحة الفرع", "summary": "x"})
        self.assertEqual(own.company_id, self.child)
