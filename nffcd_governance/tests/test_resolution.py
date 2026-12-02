from datetime import date, timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.nffcd_governance.models.gov_resolution import vote_result


class GovResolutionCase(TransactionCase):
    """Shared board/users/helpers (also used by test_statute)."""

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

        cls.manager = user("qa.gov.rmanager.t", "nffcd_governance.group_gov_manager")
        cls.secretary = user("qa.gov.rsecretary.t")
        cls.chairman = user("qa.gov.rchairman.t")
        cls.members = [user("qa.gov.rmember%s.t" % i) for i in range(4)]
        cls.owner = user("qa.gov.rowner.t")
        cls.colleague = user("qa.gov.rcolleague.t")
        cls.stranger = user("qa.gov.rstranger.t")
        cls.department = cls.env["hr.department"].create({"name": "إدارة اختبار القرارات"})
        cls.env["hr.employee"].create([
            {"name": "owner", "user_id": cls.owner.id, "department_id": cls.department.id},
            {"name": "colleague", "user_id": cls.colleague.id, "department_id": cls.department.id},
        ])
        cls.board = cls.env["nffcd.gov.board"].with_user(cls.manager).create({
            "name": "مجلس قرارات اختبار",
            "chairman_id": cls.chairman.id,
            "secretary_id": cls.secretary.id,
            "member_ids": [Command.set([u.id for u in cls.members])],
        })
        cls.Resolution = cls.env["nffcd.gov.resolution"]

    def _held_meeting(self):
        meeting = self.env["nffcd.gov.meeting"].with_user(self.secretary).create({
            "board_id": self.board.id,
            "agenda_ids": [Command.create({"name": "اعتماد الخطة السنوية"})],
        })
        meeting.action_invite()
        meeting.action_start()
        return meeting

    def _resolution(self, meeting, **vals):
        values = {"agenda_id": meeting.agenda_ids[0].id, "text": "اعتماد الخطة السنوية للجمعية",
                  "owner_id": self.owner.id, "date_due": date.today() + timedelta(days=30)}
        values.update(vals)
        return self.Resolution.with_user(self.secretary).create(values)

    def _vote(self, resolution, votes):
        """votes: list of 'yes'/'no'/'abstain' for chairman, member0..3 (None = skip)."""
        for user, vote in zip([self.chairman] + self.members, votes):
            if vote:
                getattr(resolution.with_user(user), "action_vote_%s" % vote)()



@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceResolution(GovResolutionCase):

    # ------------------------------------------------------------------ rule math
    def test_vote_rule_math(self):
        self.assertEqual(vote_result("simple", 3, 2, 0, 5), (True, False))
        self.assertEqual(vote_result("simple", 2, 2, 1, 5, chairman_vote="yes"), (True, True), "casting vote")
        self.assertEqual(vote_result("simple", 2, 2, 1, 5, chairman_vote="no"), (False, True))
        self.assertEqual(vote_result("simple", 2, 2, 1, 5, chairman_casting=False, chairman_vote="yes"),
                         (False, False), "tie without casting vote is rejected")
        self.assertEqual(vote_result("simple", 2, 1, 2, 5), (True, False), "abstain not counted")
        self.assertEqual(vote_result("simple", 2, 1, 2, 5, abstain_as_against=True), (False, False))
        self.assertEqual(vote_result("two_thirds", 2, 1, 0, 5), (True, False))
        self.assertEqual(vote_result("two_thirds", 3, 2, 0, 5), (False, False))
        self.assertEqual(vote_result("absolute", 3, 0, 1, 5), (True, False))
        self.assertEqual(vote_result("absolute", 2, 0, 2, 5), (False, False), "needs more than half of all")
        self.assertEqual(vote_result("unanimous", 4, 0, 1, 5), (True, False))
        self.assertEqual(vote_result("unanimous", 4, 0, 1, 5, abstain_as_against=True), (False, False))
        self.assertEqual(vote_result("unanimous", 4, 1, 0, 5), (False, False))
        self.assertEqual(vote_result("simple", 0, 0, 5, 5), (False, False), "no yes vote → rejected")

    # ------------------------------------------------------------------ flow
    def test_create_only_while_held_and_numbering(self):
        meeting = self.env["nffcd.gov.meeting"].with_user(self.secretary).create({
            "board_id": self.board.id, "agenda_ids": [Command.create({"name": "بند"})]})
        with self.assertRaises(UserError):
            meeting.agenda_ids.action_add_resolution()
        with self.assertRaises(UserError):
            self._resolution(meeting)
        meeting.action_invite()
        meeting.action_start()
        action = meeting.agenda_ids.with_user(self.secretary).action_add_resolution()
        self.assertEqual(action["context"]["default_agenda_id"], meeting.agenda_ids.id)
        with self.assertRaises(UserError):
            meeting.agenda_ids.with_user(self.members[0]).action_add_resolution()
        first = self._resolution(meeting)
        second = self._resolution(meeting)
        year = meeting.date_start.year
        self.assertTrue(first.name.startswith("BRD/%s/" % year))
        self.assertNotEqual(first.name, second.name)
        self.assertEqual(first.meeting_id, meeting)
        self.assertEqual(first.department_id, self.department, "department from the owner's employee")
        self.assertEqual(meeting.resolution_count, 2)
        with self.assertRaises(AccessError):
            self.Resolution.with_user(self.members[0]).create({"agenda_id": meeting.agenda_ids.id, "text": "x"})

    def test_open_voting_needs_quorum_and_owner(self):
        meeting = self._held_meeting()
        resolution = self._resolution(meeting, owner_id=False)
        with self.assertRaises(UserError):
            resolution.action_open_voting()
        resolution.owner_id = self.owner
        meeting.attendance_ids[:3].write({"status": "absent"})
        self.assertFalse(meeting.quorum_ok)
        with self.assertRaises(UserError):
            resolution.action_open_voting()
        meeting.attendance_ids[:3].write({"status": "present"})
        with self.assertRaises(UserError):
            resolution.with_user(self.members[0]).action_open_voting()
        resolution.with_user(self.secretary).action_open_voting()
        self.assertEqual(resolution.state, "voting")
        self.assertEqual(len(resolution.vote_ids), 5, "one vote line per present member")
        self.assertEqual(len(resolution.activity_ids), 5, "each voter gets «صوّت على القرار»")

    def test_member_votes_own_vote_and_result(self):
        meeting = self._held_meeting()
        meeting.attendance_ids.filtered(lambda a: a.user_id == self.members[3]).status = "absent"
        resolution = self._resolution(meeting)
        resolution.action_open_voting()
        self.assertEqual(len(resolution.vote_ids), 4, "absent member gets no vote line")
        member = self.members[0]
        to_vote = self.Resolution.with_user(member).search(
            [("state", "=", "voting"), ("vote_ids", "any", [("user_id", "=", member.id), ("vote", "=", False)])])
        self.assertEqual(to_vote, resolution, "filter «قرارات تنتظر صوتي»")
        self.assertTrue(resolution.with_user(member).can_vote)
        resolution.with_user(member).action_vote_no()
        resolution.with_user(member).action_vote_yes()  # may change until close
        mine = resolution.vote_ids.filtered(lambda v: v.user_id == member)
        self.assertEqual(mine.vote, "yes")
        self.assertFalse(mine.recorded_by_id)
        self.assertFalse(resolution.activity_ids.filtered(lambda a: a.user_id == member), "activity cleared")
        # A member cannot write another member's vote directly.
        other = resolution.vote_ids.filtered(lambda v: v.user_id == self.members[1])
        with self.assertRaises((AccessError, UserError)):
            other.with_user(member).write({"vote": "no"})
        # An absent member (no line) cannot vote.
        with self.assertRaises(UserError):
            resolution.with_user(self.members[3]).action_vote_yes()
        # Secretary records on behalf in the room.
        other.with_user(self.secretary).write({"vote": "no"})
        self.assertEqual(other.recorded_by_id, self.secretary)
        resolution.with_user(self.chairman).action_vote_yes()
        # members[2] stays silent → counted «ممتنع» at close.
        with self.assertRaises(UserError):
            resolution.with_user(member).action_close_voting()
        resolution.with_user(self.chairman).action_close_voting()
        self.assertEqual(resolution.state, "issued")
        self.assertEqual((resolution.yes_count, resolution.no_count, resolution.abstain_count), (2, 1, 1))
        self.assertEqual(resolution.execution_state, "in_progress")
        self.assertIn("موافق 2", resolution.result_note)
        # Votes locked after close.
        with self.assertRaises(UserError):
            resolution.with_user(member).action_vote_no()
        with self.assertRaises(UserError):
            other.with_user(self.secretary).write({"vote": "yes"})
        with self.assertRaises(UserError):
            resolution.text = "تعديل"
        with self.assertRaises(UserError):
            resolution.unlink()
        # Owner follow-up activity with the due date.
        activity = resolution.activity_ids
        self.assertEqual(activity.user_id, self.owner)
        self.assertEqual(activity.date_deadline, resolution.date_due)

    def test_board_rules_on_close(self):
        meeting = self._held_meeting()
        # Tie 2-2 + abstain: chairman's «موافق» decides.
        tie = self._resolution(meeting)
        tie.action_open_voting()
        self._vote(tie, ["yes", "yes", "no", "no", "abstain"])
        tie.action_close_voting()
        self.assertEqual(tie.state, "issued")
        self.assertIn("صوت الرئيس مرجح", tie.result_note)
        # Same votes without the casting option → rejected.
        self.board.with_user(self.manager).chairman_casting = False
        no_cast = self._resolution(meeting)
        no_cast.action_open_voting()
        self._vote(no_cast, ["yes", "yes", "no", "no", "abstain"])
        no_cast.action_close_voting()
        self.assertEqual(no_cast.state, "rejected")
        self.assertFalse(no_cast.execution_state)
        self.assertFalse(no_cast.activity_ids, "no follow-up for a rejected resolution")
        # Abstain counted as against: 2 yes vs 1 no + 2 abstain → rejected.
        self.board.with_user(self.manager).write({"abstain_as_against": True})
        against = self._resolution(meeting)
        against.action_open_voting()
        self._vote(against, ["yes", "yes", "no", "abstain", "abstain"])
        against.action_close_voting()
        self.assertEqual(against.state, "rejected")
        # Unanimous.
        self.board.with_user(self.manager).write({"abstain_as_against": False, "majority_rule": "unanimous"})
        unanimous = self._resolution(meeting)
        unanimous.action_open_voting()
        self._vote(unanimous, ["yes", "yes", "yes", "yes", "no"])
        unanimous.action_close_voting()
        self.assertEqual(unanimous.state, "rejected")
        # Absolute majority of all members (5): 3 yes needed.
        self.board.with_user(self.manager).write({"majority_rule": "absolute"})
        absolute = self._resolution(meeting)
        absolute.action_open_voting()
        self._vote(absolute, ["yes", "yes", "yes", "abstain", "abstain"])
        absolute.action_close_voting()
        self.assertEqual(absolute.state, "issued")

    def test_meeting_end_blocked_and_minutes_lock(self):
        meeting = self._held_meeting()
        resolution = self._resolution(meeting)
        meeting.minutes = "<p>تمت المناقشة.</p>"
        with self.assertRaises(UserError):
            meeting.action_end()  # proposed resolution still open
        resolution.action_open_voting()
        with self.assertRaises(UserError):
            meeting.action_end()  # voting open
        with self.assertRaises(UserError):
            meeting.action_cancel()
        self._vote(resolution, ["yes", "yes", "yes", None, None])
        resolution.action_close_voting()
        meeting.action_end()
        html = self.env["ir.actions.report"]._render_qweb_html(
            "nffcd_governance.report_gov_minutes", meeting.ids)[0].decode()
        self.assertIn(resolution.name, html)
        self.assertIn('موافق <span dir="ltr" style="unicode-bidi: embed;">3</span>', html)
        self.assertIn("اعتماد الخطة السنوية للجمعية", html)
        meeting.with_user(self.chairman).action_approve_minutes()
        with self.assertRaises(UserError):
            resolution.write({"owner_id": self.colleague.id})
        with self.assertRaises(UserError):
            resolution.write({"date_due": date.today()})
        # Follow-up still works after the lock.
        resolution.with_user(self.owner).action_mark_done()
        self.assertEqual(resolution.execution_state, "done")
        self.assertEqual(resolution.done_by_id, self.owner)
        self.assertFalse(resolution.activity_ids)

    def test_follow_up_late_cron_and_access(self):
        meeting = self._held_meeting()
        resolution = self._resolution(meeting, date_due=date.today() + timedelta(days=3))
        resolution.action_open_voting()
        self._vote(resolution, ["yes", "yes", "yes", "no", None])
        resolution.action_close_voting()
        # Owner and his department colleagues read it; a stranger does not.
        self.assertEqual(self.Resolution.with_user(self.owner).search([("id", "=", resolution.id)]), resolution)
        self.assertEqual(self.Resolution.with_user(self.colleague).search([("id", "=", resolution.id)]), resolution)
        self.assertFalse(self.Resolution.with_user(self.stranger).search([("id", "=", resolution.id)]))
        with self.assertRaises(UserError):
            resolution.with_user(self.colleague).action_mark_done()
        with self.assertRaises(UserError):
            resolution.with_user(self.members[0]).action_mark_done()
        # Not late yet.
        self.Resolution._cron_nffcd_gov_late(today=fields.Date.today())
        self.assertEqual(resolution.execution_state, "in_progress")
        late = self.Resolution._cron_nffcd_gov_late(today=date.today() + timedelta(days=4))
        self.assertIn(resolution, late)
        self.assertEqual(resolution.execution_state, "late")
        self.assertIn(self.owner.partner_id, resolution.message_follower_ids.partner_id)
        self.assertIn(self.secretary.partner_id, resolution.message_follower_ids.partner_id)
        # Secretary can close it too.
        resolution.with_user(self.secretary).action_mark_done()
        self.assertEqual(resolution.execution_state, "done")
        # Running the cron again leaves it done.
        self.Resolution._cron_nffcd_gov_late(today=date.today() + timedelta(days=10))
        self.assertEqual(resolution.execution_state, "done")

    def test_views_load(self):
        for view_type in ("form", "list", "search"):
            self.Resolution.get_view(view_type=view_type)
        self.env["nffcd.gov.meeting"].get_view(view_type="form")
