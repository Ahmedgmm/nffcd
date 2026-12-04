from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestNffcdHrVolunteer(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.env["citadel.authority.policy"].search([("document_type", "=", "hr_volunteer_certificate")]).active = False
        cls.volunteer = cls.env["hr.employee"].create({"name": "متطوع تجربة", "company_id": cls.company.id,
                                                       "nffcd_is_volunteer": True})
        cls.project = cls.env["project.project"].create({"name": "برنامج محو الأمية", "allow_timesheets": True,
                                                         "company_id": cls.company.id})

    def _assignment(self):
        a = self.env["nffcd.hr.volunteer.assignment"].create({
            "employee_id": self.volunteer.id, "project_id": self.project.id, "date_start": date(2026, 11, 1)})
        a.write({"timesheet_ids": [(0, 0, {"date": date(2026, 11, 2), "name": "تدريس", "unit_amount": 3,
                                            "employee_id": self.volunteer.id, "project_id": self.project.id})]})
        return a

    def test_flow_without_policy(self):
        a = self._assignment()
        self.assertEqual(a.hours, 3)
        self.assertEqual(self.volunteer.nffcd_volunteer_hours, 3)
        with self.assertRaises(UserError):  # certificate before approval
            self.env["ir.actions.report"]._render_qweb_html("nffcd_hr.report_nffcd_volunteer_certificate", a.ids)
        a.action_evaluate()
        self.assertEqual((a.state, len(a.line_ids)), ("evaluation", 5))
        with self.assertRaises(UserError):
            a.action_send_approval()
        a.line_ids.write({"score": "5"})
        self.assertEqual((a.score, a.grade), (100, "excellent"))
        a.action_send_approval()
        self.assertEqual(a.state, "done")
        self.assertTrue(a.name.startswith("تطوع/"))
        html = self.env["ir.actions.report"]._render_qweb_html(
            "nffcd_hr.report_nffcd_volunteer_certificate", a.ids)[0].decode()
        self.assertIn("شهادة إتمام", html)
        self.assertIn("برنامج محو الأمية", html)

    def test_needs_authority_approval(self):
        approver = new_test_user(self.env, "vol_ed", groups="base.group_user,hr.group_hr_user")
        role = self.env["citadel.authority.role"].create({"code": "VOL_T", "name": "المدير التنفيذي",
                                                          "company_id": self.company.id, "resolver": "users",
                                                          "user_ids": [(6, 0, approver.ids)]})
        self.env["citadel.authority.policy"].create({
            "name": "اعتماد شهادة إتمام تطوع", "company_id": self.company.id,
            "document_type": "hr_volunteer_certificate", "min_amount": 0.0, "max_amount": 0.0,
            "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "action": "approve", "approval_mode": "any"})]})
        a = self._assignment()
        a.action_evaluate()
        a.line_ids.write({"score": "3"})
        a.action_send_approval()
        self.assertEqual(a.state, "approval")
        a.with_user(approver).action_citadel_approve()
        self.assertEqual(a.state, "done")
        self.assertEqual(a.grade, "pass")  # 60%
        self.assertTrue(self.env.ref("nffcd_hr.departure_reason_volunteer_end"))
