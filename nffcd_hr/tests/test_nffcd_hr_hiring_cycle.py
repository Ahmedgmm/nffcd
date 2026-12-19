from datetime import date, timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestNffcdHrHiringCycle(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.env["citadel.authority.policy"].search([
            ("document_type", "in", ("hr_job_request", "hr_contract_renewal"))]).active = False
        groups = "base.group_user,hr.group_hr_user"
        cls.dept_mgr = new_test_user(cls.env, "qa.hr.dept.mgr", groups=groups)
        cls.hr_mgr = new_test_user(cls.env, "qa.hr.mgr", groups=groups + ",hr.group_hr_manager")
        cls.finance = new_test_user(cls.env, "qa.hr.fin", groups=groups + ",account.group_account_manager")
        cls.ed = new_test_user(cls.env, "qa.hr.ed", groups=groups + ",nffcd_hr.group_hr_executive")
        legal = cls.env.ref("nffcd_legal.group_legal_manager", raise_if_not_found=False)
        cls.legal = new_test_user(cls.env, "qa.hr.legal", groups=groups + ",nffcd_legal.group_legal_manager") \
            if legal else cls.env.user
        mgr_emp = cls.env["hr.employee"].create({"name": "مدير الإدارة", "user_id": cls.dept_mgr.id})
        cls.dept = cls.env["hr.department"].create({"name": "إدارة اختبار", "manager_id": mgr_emp.id})
        cls.today = fields.Date.context_today(cls.env["hr.employee"])

    def _approve_all(self, record, users):
        for user in users:
            if record.citadel_authority_state == "pending" and record.with_user(user).citadel_authority_can_approve:
                record.with_user(user).action_citadel_approve()

    def test_s10_job_request(self):
        job = self.env["hr.job"].create({"name": "محاسب طلب", "department_id": self.dept.id, "no_of_recruitment": 1})
        self.assertEqual(job.nffcd_request_status, "draft")
        with self.assertRaises(UserError):  # ad before approval
            job.nffcd_ad_date = self.today
        with self.assertRaises(UserError):  # cost missing
            job.action_nffcd_request_approval()
        job.nffcd_monthly_cost = 8000
        job.action_nffcd_request_approval()
        self.assertEqual(job.nffcd_request_status, "pending")
        policy = job.citadel_authority_request_id.policy_id
        self.assertEqual(len(policy.step_ids), 4)
        self._approve_all(job, [self.dept_mgr, self.hr_mgr, self.finance, self.ed])
        self.assertTrue(job.nffcd_request_approved)
        self.assertEqual(job.nffcd_request_status, "approved")
        job.nffcd_ad_date = self.today  # allowed now
        # HR-05: approved applicants ≤ open places; the extra goes to «احتياطي»
        ed_stage = self.env["hr.applicant"]._nffcd_ed_stage()
        after = self.env.ref("hr_recruitment.stage_job4")
        reserve = self.env.ref("nffcd_hr.stage_reserve")
        Applicant = self.env["hr.applicant"]
        self.env.user.group_ids |= self.env.ref("hr_recruitment.group_hr_recruitment_manager")
        a1, a2 = [Applicant.create({"partner_name": n, "job_id": job.id, "stage_id": ed_stage.id}) for n in ("أ", "ب")]
        a1.stage_id = after
        with self.assertRaises(UserError):
            a2.stage_id = after
        a2.stage_id = reserve
        self.assertTrue(a2.nffcd_ed_approval_date)

    def test_s11_probation(self):
        emp = self.env["hr.employee"].create({"name": "عامل اختبار", "parent_id": self.dept.manager_id.id,
                                              "contract_date_start": self.today - timedelta(days=70)})
        self.assertTrue(emp.version_id.trial_date_end)
        emp.version_id.trial_date_end = self.today + timedelta(days=20)
        self.env["hr.employee"]._cron_nffcd_hr_alerts()
        acts = self.env["mail.activity"].search([("res_model", "=", "hr.employee"), ("res_id", "=", emp.id)])
        self.assertIn(self.dept_mgr, acts.user_id)
        self.assertIn("30", acts[0].summary)
        self.env["hr.employee"]._cron_nffcd_hr_alerts()  # no duplicates
        self.assertEqual(len(acts), self.env["mail.activity"].search_count(
            [("res_model", "=", "hr.employee"), ("res_id", "=", emp.id)]))
        app = self.env["nffcd.hr.appraisal"].create({"employee_id": emp.id, "appraisal_type": "probation"})
        for line in app.line_ids:
            line.manager_score = line.max_score / 2
        app.action_send_ed()
        with self.assertRaises(UserError):  # decision + reason required
            app.with_user(self.ed).action_approve()
        app.write({"probation_decision": "not_confirm", "decision_reason": "ضعف الأداء",
                   "decision_date": self.today + timedelta(days=21)})
        app.with_user(self.ed).action_approve()
        self.assertEqual(app.state, "done")
        action = app.action_nffcd_open_exit()
        self.assertEqual(self.env["hr.exit"].browse(action["res_id"]).employee_id, emp)
        html = self.env["ir.actions.report"]._render_qweb_html("nffcd_hr.report_nffcd_probation_decision", app.ids)[0]
        self.assertIn("عدم تثبيتكم", html.decode())

    def test_s12_renewal(self):
        start = self.today - timedelta(days=300)
        emp = self.env["hr.employee"].create({"name": "عامل تجديد", "wage": 5000, "contract_date_start": start,
                                              "contract_date_end": self.today + timedelta(days=60)})
        self.env["hr.employee"]._cron_nffcd_hr_alerts()
        self.assertTrue(self.env["mail.activity"].search_count([
            ("res_model", "=", "hr.employee"), ("res_id", "=", emp.id), ("summary", "like", "العقد")]))
        old = emp.version_id
        ren = self.env["nffcd.hr.contract.renewal"].create({"employee_id": emp.id, "duration_months": 12,
                                                             "new_wage": 6000})
        self.assertEqual(ren.version_id, old)
        ren.action_submit()
        self.assertEqual(ren.state, "approval")
        self._approve_all(ren, [self.hr_mgr, self.legal, self.finance, self.ed])
        self.assertEqual(ren.state, "done")
        new = ren.new_version_id
        self.assertTrue(new and new != old and old.exists())
        self.assertEqual((new.wage, new.contract_date_start), (6000, old.contract_date_end + timedelta(days=1)))
        self.assertFalse(new.trial_date_end)
        html = self.env["ir.actions.report"]._render_qweb_html("nffcd_hr.report_nffcd_renewal_notice", ren.ids)[0]
        self.assertIn("بتجديد", html.decode())

    def test_s14_dashboard(self):
        emp = self.env["hr.employee"].create({"name": "عامل لوحة", "contract_date_start": self.today - timedelta(days=80),
                                              "contract_date_end": self.today + timedelta(days=40)})
        emp.version_id.trial_date_end = self.today + timedelta(days=10)
        self.env["hr.job"].create({"name": "وظيفة لوحة"})
        board = self.env["nffcd.hr.dashboard"].browse(self.env["nffcd.hr.dashboard"].action_open_dashboard()["res_id"])
        self.assertGreaterEqual(board.job_requests, 1)
        self.assertGreaterEqual(board.probation, 1)
        self.assertGreaterEqual(board.contracts, 1)
        for card in ("job_requests", "probation", "contracts", "approvals"):
            action = board.with_context(card=card).action_open_card()
            self.assertTrue(self.env[action["res_model"]].search_count(action["domain"]) >= 0)
        self.assertIn(emp, self.env["hr.employee"].search(board.with_context(card="contracts").action_open_card()["domain"]))
        self.assertEqual(emp.nffcd_appraisal_count, 0)
        self.assertEqual(emp.action_nffcd_open_renewals()["domain"], [("employee_id", "=", emp.id)])

    def test_s14_custody_button(self):
        """«العهد» on the employee form counts what the employee holds now (om_hr_asset)."""
        emp = self.env["hr.employee"].create({"name": "موظف عهدة"})
        laptop = self.env["maintenance.equipment"].create({"name": "لابتوب اختبار", "equipment_assign_to": "employee"})
        self.assertEqual(emp.nffcd_asset_count, 0)
        wizard = self.env["hr.asset.wizard"].create({"mode": "assign", "equipment_id": laptop.id, "employee_id": emp.id})
        wizard.action_confirm()
        emp.invalidate_recordset(["nffcd_asset_count"])
        self.assertEqual(emp.nffcd_asset_count, 1)
        action = emp.action_nffcd_open_assets()
        self.assertEqual(action["res_model"], "hr.asset.assignment")
        self.assertEqual(action["domain"], [("employee_id", "=", emp.id)])
        self.env["hr.asset.wizard"].create({"mode": "return", "equipment_id": laptop.id}).action_confirm()
        emp.invalidate_recordset(["nffcd_asset_count"])
        self.assertEqual(emp.nffcd_asset_count, 0)
