from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceBudget(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, no_mail_to_attendees=True))
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار الموازنة والمجلس"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.accountant = user("qa.bud.manager.t", "eh_account_base.group_eh_manager")
        cls.clerk = user("qa.bud.clerk.t", "eh_account_base.group_eh_user")
        cls.secretary = user("qa.bud.secretary.t")
        cls.chairman = user("qa.bud.chairman.t")
        cls.members = [user("qa.bud.member%s.t" % i) for i in range(2)]
        cls.account = cls.env["account.account"].create({
            "name": "مصروف اختبار المجلس", "code": "5998", "account_type": "expense",
            "company_ids": [Command.set(cls.company.ids)]})
        cls.board = cls.env["nffcd.gov.board"].create({
            "name": "مجلس أمناء (اختبار الموازنة)", "company_id": cls.company.id,
            "chairman_id": cls.chairman.id, "secretary_id": cls.secretary.id,
            "member_ids": [Command.set([u.id for u in cls.members])],
        })

    def _budget(self, code="GB1", amount=1000.0):
        return self.env["eh.budget.budget"].with_user(self.accountant).create({
            "code": code, "name": "موازنة %s" % code, "company_id": self.company.id,
            "date_from": "2027-01-01", "date_to": "2027-12-31",
            "line_ids": [Command.create({"account_id": self.account.id, "period_from": "2027-01-01",
                                         "period_to": "2027-12-31", "budgeted_amount": amount})],
        })

    def _decide(self, budget, vote="yes"):
        """Secretary runs the meeting; members vote; returns the resolution."""
        meeting = budget.sudo().nffcd_gov_agenda_id.meeting_id.with_user(self.secretary)
        if meeting.state == "draft":
            meeting.action_invite()
            meeting.action_start()
        Resolution = self.env["nffcd.gov.resolution"].with_user(self.secretary).with_context(
            default_agenda_id=budget.nffcd_gov_agenda_id.id)
        defaults = Resolution.default_get(["text", "meeting_id"])
        resolution = Resolution.create({
            "agenda_id": budget.nffcd_gov_agenda_id.id, "text": defaults["text"],
            "owner_id": self.accountant.id, "date_due": date.today() + timedelta(days=7)})
        resolution.action_open_voting()
        for member in [self.chairman] + self.members:
            getattr(resolution.with_user(member), "action_vote_%s" % vote)()
        resolution.action_close_voting()
        return resolution

    def test_board_defaults(self):
        self.assertTrue(self.board.approves_budget, "board of trustees approves budgets by default")
        committee = self.env["nffcd.gov.board"].create({
            "name": "لجنة", "board_type": "committee", "company_id": self.company.id,
            "chairman_id": self.chairman.id, "secretary_id": self.secretary.id})
        self.assertFalse(committee.approves_budget)

    def test_confirm_blocked_until_issued(self):
        budget = self._budget()
        self.assertEqual(budget.nffcd_gov_board_status, "to_submit")
        with self.assertRaises(UserError):
            budget.with_user(self.accountant).action_confirm()
        with self.assertRaises(Exception):
            budget.with_user(self.clerk).action_nffcd_gov_submit_board()  # budget manager only
        budget.with_user(self.accountant).action_nffcd_gov_submit_board()
        budget = budget.sudo()
        agenda = budget.nffcd_gov_agenda_id
        self.assertEqual(agenda.meeting_id.board_id, self.board)
        self.assertEqual(agenda.meeting_id.state, "draft")
        self.assertEqual(agenda.budget_id, budget)
        self.assertEqual(budget.nffcd_gov_board_status, "on_agenda")
        self.assertTrue(agenda.meeting_id.activity_ids.filtered(lambda a: a.user_id == self.secretary))
        with self.assertRaises(UserError):
            budget.with_user(self.accountant).action_nffcd_gov_submit_board()  # already on the agenda
        with self.assertRaises(UserError):
            budget.with_user(self.accountant).action_confirm()
        # A second budget goes to the same upcoming draft meeting.
        second = self._budget("GB2")
        second.with_user(self.accountant).action_nffcd_gov_submit_board()
        self.assertEqual(second.sudo().nffcd_gov_agenda_id.meeting_id, agenda.meeting_id)
        resolution = self._decide(budget)
        self.assertEqual(resolution.state, "issued")
        self.assertIn(budget.name, resolution.text, "resolution text pre-filled from the budget")
        self.assertEqual(resolution.budget_id, budget)
        self.assertEqual(budget.nffcd_gov_resolution_id, resolution)
        self.assertEqual(budget.nffcd_gov_approved_total, 1000.0)
        self.assertEqual(budget.nffcd_gov_board_status, "approved")
        budget.with_user(self.accountant).action_confirm()
        self.assertEqual(budget.state, "confirmed")
        self.assertEqual(budget.nffcd_gov_board_status, "approved")

    def test_rejected_then_resubmitted(self):
        budget = self._budget()
        budget.with_user(self.accountant).action_nffcd_gov_submit_board()
        budget = budget.sudo()
        first_agenda = budget.nffcd_gov_agenda_id
        resolution = self._decide(budget, vote="no")
        self.assertEqual(resolution.state, "rejected")
        self.assertEqual(budget.nffcd_gov_board_status, "rejected")
        with self.assertRaises(UserError):
            budget.with_user(self.accountant).action_confirm()
        budget.with_user(self.accountant).action_nffcd_gov_submit_board()
        self.assertNotEqual(budget.nffcd_gov_agenda_id, first_agenda)
        self.assertNotEqual(budget.nffcd_gov_agenda_id.meeting_id, first_agenda.meeting_id,
                            "the held meeting is not reused; a new draft meeting is made")
        self.assertEqual(budget.nffcd_gov_board_status, "on_agenda")

    def test_changed_after_approval(self):
        budget = self._budget()
        budget.with_user(self.accountant).action_nffcd_gov_submit_board()
        self._decide(budget)
        budget.line_ids.with_user(self.accountant).write({"budgeted_amount": 1500.0})
        budget.invalidate_recordset()
        self.assertEqual(budget.nffcd_gov_board_status, "changed")
        with self.assertRaises(UserError):
            budget.with_user(self.accountant).action_confirm()
        budget.with_user(self.accountant).action_nffcd_gov_submit_board()
        self.assertEqual(budget.nffcd_gov_board_status, "on_agenda")

    def test_switch_off_per_company(self):
        self.board.approves_budget = False
        budget = self._budget()
        self.assertEqual(budget.nffcd_gov_board_status, "not_needed")
        with self.assertRaises(UserError):
            budget.with_user(self.accountant).action_nffcd_gov_submit_board()
        budget.with_user(self.accountant).action_confirm()
        self.assertEqual(budget.state, "confirmed")

    def test_other_company_not_affected(self):
        other = self.env["res.company"].create({"name": "جهة من غير مجلس"})
        account = self.env["account.account"].create({
            "name": "مصروف", "code": "5997", "account_type": "expense", "company_ids": [Command.set(other.ids)]})
        budget = self.env["eh.budget.budget"].with_company(other).create({
            "code": "GB9", "name": "موازنة جهة أخرى", "company_id": other.id,
            "date_from": "2027-01-01", "date_to": "2027-12-31",
            "line_ids": [Command.create({"account_id": account.id, "period_from": "2027-01-01",
                                         "period_to": "2027-12-31", "budgeted_amount": 10.0})]})
        self.assertEqual(budget.nffcd_gov_board_status, "not_needed")

    def test_views_load(self):
        self.env["eh.budget.budget"].with_user(self.accountant).get_views([(False, "form")])
