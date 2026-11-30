import base64
from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernancePolicy(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, no_mail_to_attendees=True))
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار السياسات"})
        cls.child = cls.env["res.company"].create({"name": "جهة فرعية (اختبار السياسات)",
                                                   "parent_id": cls.company.id})
        cls.other = cls.env["res.company"].create({"name": "جهة أخرى (اختبار السياسات)"})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids, company=None):
            company = company or cls.company
            return Users.create({
                "name": login, "login": login, "company_id": company.id,
                "company_ids": [Command.set(company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.office = user("qa.pol.office.t", "nffcd_governance.group_gov_office")
        cls.executive = user("qa.pol.ed.t", "nffcd_governance.group_gov_executive")
        cls.employee = user("qa.pol.emp.t")
        cls.child_employee = user("qa.pol.child.t", company=cls.child)
        cls.other_employee = user("qa.pol.other.t", company=cls.other)
        cls.secretary = user("qa.pol.secretary.t")
        cls.chairman = user("qa.pol.chairman.t")
        cls.members = [user("qa.pol.member%s.t" % i) for i in range(2)]
        cls.board = cls.env["nffcd.gov.board"].create({
            "name": "مجلس أمناء (اختبار السياسات)", "company_id": cls.company.id,
            "chairman_id": cls.chairman.id, "secretary_id": cls.secretary.id,
            "member_ids": [Command.set([u.id for u in cls.members])],
        })

    def _as(self, record, user):
        return record.with_user(user).with_company(self.company)

    def _policy(self, code="POL-T-01", **vals):
        values = {"code": code, "name": "سياسة الموارد البشرية", "policy_type": "policy",
                  "summary": "بند أول. بند ثاني"}
        values.update(vals)
        return self.env["nffcd.gov.policy"].with_user(self.office).with_company(self.company).create(values)

    def _to_board(self, policy):
        self._as(policy, self.office).action_submit()
        self._as(policy, self.executive).action_approve()
        return policy

    def _vote(self, policy, vote="yes"):
        meeting = policy.sudo().agenda_id.meeting_id.with_user(self.secretary)
        if meeting.state == "draft":
            meeting.action_invite()
            meeting.action_start()
        Resolution = self.env["nffcd.gov.resolution"].with_user(self.secretary).with_context(
            default_agenda_id=policy.sudo().agenda_id.id)
        defaults = Resolution.default_get(["text", "meeting_id"])
        resolution = Resolution.create({
            "agenda_id": policy.sudo().agenda_id.id, "text": defaults["text"],
            "owner_id": self.office.id, "date_due": date.today() + timedelta(days=7)})
        resolution.action_open_voting()
        for member in [self.chairman] + self.members:
            getattr(resolution.with_user(member), "action_vote_%s" % vote)()
        resolution.action_close_voting()
        return resolution

    # ------------------------------------------------------------------ flow
    def test_full_flow_to_active(self):
        policy = self._policy()
        self.assertEqual(policy.state, "draft")
        self.assertEqual(policy.version, 1)
        self.assertTrue(policy.can_submit)
        self._as(policy, self.office).action_submit()
        self.assertEqual(policy.state, "approval")
        self.assertEqual(policy.approval_stage, "executive")
        auth = self.env["citadel.authority.policy"].sudo().search(
            [("document_type", "=", "gov_policy"), ("company_id", "=", self.company.id)])
        self.assertEqual(len(auth), 1, "default Authority policy created on first submit")
        self.assertEqual(auth.step_ids.role_id.code, "GOV_EXECUTIVE")
        self.assertFalse(self._as(policy, self.office).can_decide, "office cannot approve")
        self.assertTrue(self._as(policy, self.executive).can_decide)
        self._as(policy, self.executive).action_approve()
        self.assertEqual(policy.approval_stage, "board")
        agenda = policy.sudo().agenda_id
        self.assertTrue(agenda)
        self.assertEqual(agenda.policy_id, policy)
        self.assertEqual(agenda.meeting_id.board_id, self.board)
        self.assertEqual(agenda.meeting_id.state, "draft")
        self.assertTrue(agenda.meeting_id.activity_ids.filtered(lambda a: a.user_id == self.secretary),
                        "secretary gets an activity")
        self.assertEqual(policy.sudo().citadel_authority_request_id.state, "completed")
        resolution = self._vote(policy)
        self.assertIn("سياسة الموارد البشرية", resolution.text, "resolution text pre-filled")
        self.assertEqual(resolution.policy_id, policy)
        self.assertEqual(resolution.state, "issued")
        self.assertEqual(policy.state, "active")
        self.assertEqual(policy.resolution_id, resolution)
        self.assertEqual(policy.date_effective, date.today())

    def test_second_policy_joins_same_draft_meeting(self):
        first = self._to_board(self._policy("POL-T-02"))
        second = self._to_board(self._policy("POL-T-03"))
        self.assertEqual(first.sudo().agenda_id.meeting_id, second.sudo().agenda_id.meeting_id)

    def test_board_of_parent_company(self):
        policy = self.env["nffcd.gov.policy"].with_user(self.office).with_company(self.company).create({
            "code": "POL-CH-01", "name": "سياسة فرعية", "summary": "x"})
        self.assertEqual(self.env["nffcd.gov.policy"]._nffcd_gov_policy_board(self.child), self.board)
        self.assertEqual(self.env["nffcd.gov.policy"]._nffcd_gov_policy_board(self.other),
                         self.env["nffcd.gov.board"])
        self.assertTrue(policy)

    def test_submit_needs_content(self):
        policy = self._policy(summary=False)
        with self.assertRaises(UserError):
            self._as(policy, self.office).action_submit()
        policy.write({"file": base64.b64encode(b"%PDF-1.4 test").decode(), "file_name": "policy.pdf"})
        self._as(policy, self.office).action_submit()
        self.assertEqual(policy.state, "approval")

    def test_locked_after_submit(self):
        policy = self._policy()
        self._as(policy, self.office).action_submit()
        with self.assertRaises(UserError):
            self._as(policy, self.office).write({"name": "تغيير"})
        with self.assertRaises(UserError):
            self._as(policy, self.office).unlink()

    def test_ed_reject_back_to_draft(self):
        policy = self._policy()
        self._as(policy, self.office).action_submit()
        with self.assertRaises(UserError):
            self._as(policy, self.executive).action_reject()  # reason required
        self._as(policy, self.executive).write({"reject_note": "ناقص بند الجزاءات"})
        self._as(policy, self.executive).action_reject()
        self.assertEqual(policy.state, "draft")
        self.assertEqual(policy.reject_note, "ناقص بند الجزاءات")
        self.assertFalse(policy.sudo().agenda_id)
        self._as(policy, self.office).write({"summary": "بعد التعديل"})
        self._as(policy, self.office).action_submit()
        self.assertEqual(policy.state, "approval")

    def test_reject_from_authority_app(self):
        policy = self._policy()
        self._as(policy, self.office).action_submit()
        policy.sudo().citadel_authority_request_id.with_user(self.executive)._citadel_reject("مرفوضة من التطبيق")
        self.assertEqual(policy.state, "draft")
        self.assertEqual(policy.reject_note, "مرفوضة من التطبيق")

    def test_board_rejects(self):
        policy = self._to_board(self._policy())
        resolution = self._vote(policy, "no")
        self.assertEqual(resolution.state, "rejected")
        self.assertEqual(policy.state, "draft")
        self.assertIn(resolution.name, policy.reject_note)

    def test_new_version_replaces_old(self):
        v1 = self._to_board(self._policy())
        self._vote(v1)
        self.assertTrue(self._as(v1, self.office).can_new_version)
        action = self._as(v1, self.office).action_new_version()
        v2 = self.env["nffcd.gov.policy"].browse(action["res_id"])
        self.assertEqual((v2.code, v2.name, v2.version, v2.previous_id, v2.state), (v1.code, v1.name, 2, v1, "draft"))
        self.assertFalse(self._as(v1, self.office).can_new_version, "one open version at a time")
        with self.assertRaises(UserError):
            self._as(v1, self.office).action_new_version()
        self._as(v2, self.office).write({"summary": "بنود معدلة"})
        self._to_board(v2)
        self.assertIn("بدلا من الإصدار 1", v2.sudo().agenda_id and v2._nffcd_gov_resolution_text())
        self._vote(v2)
        self.assertEqual(v2.state, "active")
        self.assertEqual(v1.state, "cancelled")
        self.assertFalse(v1.active, "old version archived")
        self.assertEqual(v1.replaced_by_id, v2)
        self.assertEqual(self.env["nffcd.gov.policy"].with_user(self.employee).search(
            [("code", "=", v1.code)]), v2, "readers see only the current version")

    def test_cancel_by_ed_only(self):
        policy = self._to_board(self._policy())
        self._vote(policy)
        self.assertFalse(self._as(policy, self.office).can_cancel)
        with self.assertRaises(UserError):
            self._as(policy, self.office).action_cancel()
        with self.assertRaises(UserError):
            self._as(policy, self.executive).action_cancel()  # reason required
        self._as(policy, self.executive).write({"cancel_note": "اتدمجت في لائحة أخرى"})
        self._as(policy, self.executive).action_cancel()
        self.assertEqual(policy.state, "cancelled")

    # ------------------------------------------------------------------ access
    def test_readers_see_active_only(self):
        draft = self._policy("POL-T-10")
        active = self._to_board(self._policy("POL-T-11"))
        self._vote(active)
        Policy = self.env["nffcd.gov.policy"]
        seen = Policy.with_user(self.employee).search([("code", "in", ("POL-T-10", "POL-T-11"))])
        self.assertEqual(seen, active)
        with self.assertRaises(AccessError):
            draft.with_user(self.employee).read(["name"])
        with self.assertRaises(AccessError):
            Policy.with_user(self.employee).create({"code": "X", "name": "x"})
        with self.assertRaises(AccessError):
            active.with_user(self.employee).write({"date_effective": date.today()})
        child_seen = Policy.with_user(self.child_employee).with_company(self.child).search(
            [("code", "=", "POL-T-11")])
        self.assertEqual(child_seen, active, "a subsidiary sees the parent company's active policies")
        other_seen = Policy.with_user(self.other_employee).with_company(self.other).search(
            [("code", "=", "POL-T-11")])
        self.assertFalse(other_seen)

    def test_member_reads_policy_on_agenda(self):
        policy = self._to_board(self._policy())
        self.assertTrue(policy.with_user(self.members[0]).read(["name"]))

    def test_executive_can_edit_but_not_delete(self):
        policy = self.env["nffcd.gov.policy"].with_user(self.executive).with_company(self.company).create(
            {"code": "POL-ED-01", "name": "لائحة", "policy_type": "regulation", "summary": "x"})
        self.assertTrue(policy.can_submit)
        with self.assertRaises(AccessError):
            policy.with_user(self.executive).unlink()

    def test_print(self):
        policy = self._to_board(self._policy())
        self._vote(policy)
        html = self.env["ir.actions.report"]._render_qweb_html("nffcd_governance.report_gov_policy", policy.ids)[0]
        self.assertIn("POL-T-01", html.decode())
