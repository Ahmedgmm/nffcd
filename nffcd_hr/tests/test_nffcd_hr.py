from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestNffcdHr(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.dep_a = cls.env["hr.department"].create({"name": "قسم أ", "company_id": cls.company.id})
        cls.dep_b = cls.env["hr.department"].create({"name": "قسم ب", "company_id": cls.company.id})
        cls.job = cls.env["hr.job"].create({"name": "محاسب", "company_id": cls.company.id, "nffcd_ad_date": date(2025, 9, 21),
                                         "nffcd_request_approved": True})
        cls.employee = cls.env["hr.employee"].create({
            "name": "موظف تجربة", "company_id": cls.company.id, "department_id": cls.dep_a.id,
            "job_id": cls.job.id, "contract_date_start": date(2026, 1, 1),
        })

    def test_s2_probation_and_documents(self):
        self.assertEqual(self.employee.trial_date_end, date(2026, 3, 31))
        docs = self.env["nffcd.hr.hiring.document"].search([])
        self.assertGreaterEqual(len(docs), 10)
        self.assertEqual(self.employee.nffcd_missing_doc_count, len(docs))
        self.employee.nffcd_hiring_doc_ids = docs[:3]
        self.assertEqual(self.employee.nffcd_missing_doc_count, len(docs) - 3)
        html = self.env["ir.actions.report"]._render_qweb_html("nffcd_hr.report_nffcd_work_start", self.employee.ids)[0]
        self.assertIn("إقرار استلام عمل", html.decode())
        self.assertIn("2026/01/01", html.decode())

    def test_s3_ed_approval_stage(self):
        ed_stage = self.env.ref("nffcd_hr.stage_ed_approval")
        proposal = self.env.ref("hr_recruitment.stage_job4")
        self.assertGreater(proposal.sequence, ed_stage.sequence)
        first = self.env["hr.recruitment.stage"].search([("sequence", "<", ed_stage.sequence)], order="sequence", limit=1)
        applicant = self.env["hr.applicant"].create({
            "partner_name": "متقدم", "job_id": self.job.id, "stage_id": first.id, "nffcd_exam_score": 156})
        recruiter = new_test_user(self.env, "nffcd_recruiter", groups="hr_recruitment.group_hr_recruitment_user")
        with self.assertRaises(UserError):
            applicant.with_user(recruiter).write({"stage_id": proposal.id})
        applicant.with_user(recruiter).write({"stage_id": ed_stage.id})
        with self.assertRaises(UserError):
            applicant.with_user(recruiter).write({"stage_id": proposal.id})
        applicant.write({"stage_id": proposal.id})  # admin = recruitment manager
        self.assertTrue(applicant.nffcd_ed_approval_date)
        html = self.env["ir.actions.report"]._render_qweb_html("nffcd_hr.report_nffcd_exam_result", self.job.ids)[0]
        self.assertIn("متقدم", html.decode())

    def test_s4_mission(self):
        mission_type = self.env.ref("nffcd_hr.work_entry_type_mission")
        self.assertFalse(mission_type.requires_allocation)
        self.assertEqual(mission_type.count_as, "working_time")
        leave = self.env["hr.leave"].create({
            "employee_id": self.employee.id, "work_entry_type_id": mission_type.id,
            "request_date_from": date(2026, 2, 2), "request_date_to": date(2026, 2, 2),
            "nffcd_mission_place": "وزارة التضامن", "private_name": "متابعة",
        })
        self.assertTrue(leave.nffcd_is_mission)
        action = leave.action_nffcd_mission_expense()
        expense = self.env["hr.expense"].with_context(action["context"]).create({"total_amount_currency": 150})
        self.assertEqual(expense.nffcd_mission_id, leave)
        self.assertEqual(expense.product_id, self.env.ref("nffcd_hr.product_mission_expense"))
        self.assertEqual(leave.nffcd_expense_count, 1)
        html = self.env["ir.actions.report"]._render_qweb_html("nffcd_hr.report_nffcd_mission", leave.ids)[0]
        self.assertIn("وزارة التضامن", html.decode())

    def test_s5_transfer(self):
        order = self.env["nffcd.hr.transfer"].create({
            "employee_id": self.employee.id, "new_company_id": self.company.id,
            "new_department_id": self.dep_b.id, "date_effective": date(2026, 6, 1),
        })
        self.assertEqual(order.old_department_id, self.dep_a)
        with self.assertRaises(UserError):  # needs ED approval date
            order.action_confirm()
        order.ed_approval_date = date(2026, 5, 20)
        order.action_confirm()
        self.assertEqual(order.state, "done")
        self.assertNotEqual(order.name, "جديد")
        self.assertEqual(self.employee._get_version(date(2026, 6, 2)).department_id, self.dep_b)
        self.assertEqual(self.employee._get_version(date(2026, 5, 1)).department_id, self.dep_a)
        self.assertEqual(self.employee.nffcd_transfer_count, 1)
        html = self.env["ir.actions.report"]._render_qweb_html("nffcd_hr.report_nffcd_transfer", order.ids)[0]
        self.assertIn("قسم ب", html.decode())
