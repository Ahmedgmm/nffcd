from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_legal")
class TestLegalComplaints(TransactionCase):
    """Complaint → investigation → referral; case departments → request → «إرسال الإفادة»."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in xmlids])],
            })

        cls.lawyer = user("qa.legal.cmp.lawyer.t", "nffcd_legal.group_legal_user")
        cls.dept_head = user("qa.legal.cmp.head.t", "base.group_user")
        cls.other = user("qa.legal.cmp.other.t", "base.group_user")
        cls.accountant = user("qa.legal.cmp.acc.t", "account.group_account_invoice")
        head_emp = cls.env["hr.employee"].create({"name": "مدير المشتريات", "user_id": cls.dept_head.id,
                                                  "company_id": cls.company.id})
        cls.department = cls.env["hr.department"].create({"name": "المشتريات (اختبار)", "manager_id": head_emp.id,
                                                          "company_id": cls.company.id})
        cls.employee = cls.env["hr.employee"].create({"name": "محمد السيد", "department_id": cls.department.id,
                                                      "company_id": cls.company.id})
        cls.vendor = cls.env["res.partner"].create({"name": "مورد مشكو في حقه", "is_company": True})

    def _complaint(self, **vals):
        values = {"subject": "تأخير غير مبرر في إنهاء معاملة", "complainant": "أحمد محمد علي",
                  "against_type": "employee", "employee_id": self.employee.id}
        values.update(vals)
        return self.env["nffcd.legal.complaint"].with_user(self.lawyer).create(values)

    def test_complaint_flow_and_referral(self):
        complaint = self._complaint()
        self.assertTrue(complaint.name.startswith("CMP/"))
        self.assertEqual(complaint.against_name, "محمد السيد")
        complaint.action_start()
        self.assertEqual(complaint.state, "investigating")
        with self.assertRaises(UserError):
            complaint.action_finish()  # no minutes yet
        complaint.write({"session_ids": [Command.create({"attendees": "المستشار خالد", "question": "ما سبب التأخير؟",
                                                         "answer": "ضغط العمل"})],
                         "result": "ثبوت تقصير إداري", "recommendation": "إجراء تأديبي"})
        complaint.action_finish()
        self.assertEqual(complaint.state, "done")
        action = complaint.action_refer_violation()
        ctx = action["context"]
        self.assertEqual(ctx["default_partner_id"], self.employee.work_contact_id.id)
        violation = self.env["nffcd.legal.violation"].with_user(self.lawyer).with_context(ctx).create({})
        self.assertEqual(violation.complaint_id, complaint)
        self.assertEqual(complaint.state, "closed")
        self.assertEqual(complaint.violation_count, 1)

    def test_external_party_must_be_clear(self):
        complaint = self._complaint(against_type="external", employee_id=False)
        with self.assertRaises(UserError):
            complaint.action_start()
        complaint.partner_id = self.vendor
        complaint.action_start()
        self.assertEqual(complaint.against_name, "مورد مشكو في حقه")

    def test_department_request_answer(self):
        case = self.env["nffcd.legal.case"].with_user(self.lawyer).create({
            "court": "محكمة الاختبار", "partner_id": self.vendor.id, "subject": "تمويل وتوريد معدات",
            "owner_department_id": self.department.id, "department_ids": [Command.set(self.department.ids)]})
        request = self.env["nffcd.legal.case.request"].with_user(self.lawyer).create({
            "case_id": case.id, "department_id": self.department.id, "name": "إرفاق مستندات التمويل"})
        self.assertEqual(request.user_id, self.dept_head)
        self.assertEqual(case.open_request_count, 1)
        self.assertTrue(request.activity_ids.filtered(lambda a: a.user_id == self.dept_head))
        # Another employee cannot see it; the department head can, with the case summary.
        with self.assertRaises(AccessError):
            request.with_user(self.other).read(["name"])
        mine = request.with_user(self.dept_head)
        self.assertEqual(mine.case_subject, "تمويل وتوريد معدات")
        with self.assertRaises(UserError):
            mine.action_send_answer()
        attachment = self.env["ir.attachment"].with_user(self.dept_head).create({
            "name": "funding.pdf", "raw": b"%PDF-1.4", "res_model": "nffcd.legal.case.request", "res_id": request.id})
        mine.write({"answer": "مرفق عقد التمويل", "attachment_ids": [Command.set(attachment.ids)]})
        mine.action_send_answer()
        self.assertEqual(request.state, "answered")
        self.assertEqual(case.open_request_count, 0)
        self.assertTrue(self.env["ir.attachment"].search([("res_model", "=", "nffcd.legal.case"),
                                                          ("res_id", "=", case.id)]))
        # Finance reads every case from registration.
        self.assertEqual(case.with_user(self.accountant).subject, "تمويل وتوريد معدات")
