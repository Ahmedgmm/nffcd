from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.nffcd_governance.models.gov_board import special_needed
from odoo.addons.nffcd_governance.models.gov_statute import ANNUAL_AGENDA

from .test_resolution import GovResolutionCase


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceStatute(GovResolutionCase):
    """G2: special decision 75% of all members, board term reminder, annual meeting + auditor reminders."""

    def _special_meeting(self):
        meeting = self.env["nffcd.gov.meeting"].with_user(self.secretary).create({
            "board_id": self.board.id,
            "agenda_ids": [Command.create({"name": "تعديل النظام الأساسي", "special_decision": True})],
        })
        meeting.action_invite()
        return meeting

    def test_special_needed_math_and_defaults(self):
        self.assertEqual(special_needed(75, 5), 4)
        self.assertEqual(special_needed(75, 8), 6)
        self.assertEqual(special_needed(75, 0), 0)
        self.assertEqual(self.board.special_percent, 75)
        self.assertEqual(self.board.special_needed, 4)
        self.assertEqual((self.board.term_years, self.board.term_reminder_days, self.board.agm_months,
                          self.board.auditor_days), (4, 60, 4, 30))

    def test_special_decision_needs_75_percent_of_all(self):
        meeting = self._special_meeting()
        meeting.action_start()
        res = self._resolution(meeting, text="تعديل المادة 5 من النظام الأساسي")
        self.assertTrue(res.is_special)
        res.action_open_voting()
        self._vote(res, ["yes", "yes", "yes", "no", "no"])  # 3/5 = simple majority but < 75 %
        res.action_close_voting()
        self.assertEqual(res.state, "rejected")
        self.assertIn("قرار خاص", res.result_note)
        res2 = self._resolution(meeting, text="تعديل المادة 6 من النظام الأساسي")
        res2.action_open_voting()
        self._vote(res2, ["yes", "yes", "yes", "yes", "no"])
        res2.action_close_voting()
        self.assertEqual(res2.state, "issued")

    def test_special_blocked_without_enough_present(self):
        meeting = self._special_meeting()
        meeting.attendance_ids.filtered(lambda a: a.user_id in self.members[:2]).with_user(self.secretary).write(
            {"status": "absent"})
        meeting.action_start()
        res = self._resolution(meeting)
        with self.assertRaisesRegex(UserError, "المشكلة.*قرار خاص"):
            res.action_open_voting()

    def test_special_line_must_be_on_agenda_before_invite(self):
        meeting = self._held_meeting()
        with self.assertRaisesRegex(UserError, "قبل إرسال الدعوة"):
            meeting.agenda_ids[0].with_user(self.secretary).write({"special_decision": True})
        with self.assertRaisesRegex(UserError, "الحل"):
            self.env["nffcd.gov.agenda"].with_user(self.secretary).create(
                {"meeting_id": meeting.id, "name": "حل المؤسسة", "special_decision": True})

    def test_annual_meeting_prefills_agenda(self):
        meeting = self.env["nffcd.gov.meeting"].with_user(self.secretary).create(
            {"board_id": self.board.id, "is_annual": True})
        self.assertEqual(meeting.agenda_ids.mapped("name"), ANNUAL_AGENDA)

    def test_term_and_annual_meeting_reminders(self):
        Activity = self.env["mail.activity"]
        self.board.term_start = date(2023, 1, 1)
        self.assertEqual(self.board.term_end, date(2027, 1, 1))
        self.assertEqual(self.board._nffcd_gov_agm_deadline(date(2026, 9, 1))[1], date(2026, 10, 31))
        self.assertEqual(self.board._nffcd_gov_agm_deadline(date(2026, 3, 1))[1], date(2025, 10, 31))
        Board = self.env["nffcd.gov.board"]

        def summaries():
            return Activity.search([("res_model", "=", "nffcd.gov.board"), ("res_id", "=", self.board.id)]).mapped("summary")

        Board._cron_nffcd_gov_statute(today=date(2026, 8, 1))  # before both windows
        self.assertFalse(summaries())
        Board._cron_nffcd_gov_statute(today=date(2026, 9, 5))  # AGM window (31/10 - 60 days)
        self.assertTrue(any("الاجتماع السنوي" in s for s in summaries()))
        self.assertTrue(any("مراقب الحسابات" in s for s in summaries()))
        count = len(summaries())
        Board._cron_nffcd_gov_statute(today=date(2026, 9, 6))  # no duplicates
        self.assertEqual(len(summaries()), count)
        Board._cron_nffcd_gov_statute(today=date(2026, 11, 5))  # term window (1/1/2027 - 60 days)
        self.assertTrue(any("دورة المجلس" in s for s in summaries()))

    def test_annual_meeting_held_skips_reminder(self):
        self.env["nffcd.gov.meeting"].with_user(self.secretary).create(
            {"board_id": self.board.id, "is_annual": True, "date_start": "2026-10-10 10:00:00"})
        self.env["nffcd.gov.board"]._cron_nffcd_gov_statute(today=date(2026, 9, 5))
        acts = self.env["mail.activity"].search([("res_model", "=", "nffcd.gov.board"), ("res_id", "=", self.board.id)])
        self.assertFalse(acts)
