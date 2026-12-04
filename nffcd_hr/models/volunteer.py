"""P2b volunteers (HLD cycle 5: register → assign → execute → evaluate → end).
A volunteer is a std employee flagged «متطوع» (no Odoo login, no contract/payroll). Each assignment «تكليف متطوع»
links him to a program (= std project); the supervisor enters hours as std timesheet lines on the assignment;
at the end a short evaluation, then «شهادة إتمام» prints only after Authority approval (unit head → ED).
Ending the volunteering itself = std employee archive with reason «انتهاء التطوع».
"""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

VOLUNTEER_TYPE = [("hr_volunteer_certificate", "شهادة إتمام تطوع")]
EVAL_ITEMS = ["الالتزام بالمواعيد", "جودة العمل", "التعاون مع الفريق", "المبادرة", "السلوك العام"]
GRADES = [("excellent", "ممتاز"), ("very_good", "جيد جداً"), ("good", "جيد"), ("pass", "مقبول"), ("weak", "ضعيف")]


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    nffcd_is_volunteer = fields.Boolean("متطوع", tracking=True, help="المتطوع ملوش مرتب ولا دخول على السيستم.")
    nffcd_volunteer_assignment_ids = fields.One2many("nffcd.hr.volunteer.assignment", "employee_id", "التكليفات")
    nffcd_volunteer_hours = fields.Float("ساعات التطوع", compute="_compute_nffcd_volunteer_hours")

    def _compute_nffcd_volunteer_hours(self):
        for emp in self:
            emp.nffcd_volunteer_hours = sum(emp.nffcd_volunteer_assignment_ids.mapped("hours"))

    def action_nffcd_volunteer_assign(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "nffcd.hr.volunteer.assignment", "view_mode": "form",
                "context": {"default_employee_id": self.id}, "name": "تكليف متطوع"}


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    nffcd_volunteer_assignment_id = fields.Many2one("nffcd.hr.volunteer.assignment", "تكليف متطوع",
                                                    index="btree_not_null", ondelete="restrict")


class NffcdVolunteerAssignment(models.Model):
    _name = "nffcd.hr.volunteer.assignment"
    _description = "تكليف متطوع"
    _inherit = ["mail.thread", "citadel.authority.mixin"]
    _order = "date_start desc, id desc"
    _citadel_guard_fields = {"employee_id", "project_id", "date_start", "date_end", "grade"}
    _citadel_auto_execute = True

    name = fields.Char("رقم الشهادة", default="جديد", readonly=True, copy=False)
    employee_id = fields.Many2one("hr.employee", "المتطوع", required=True, tracking=True,
                                  domain="[('nffcd_is_volunteer', '=', True)]")
    company_id = fields.Many2one(related="employee_id.company_id", store=True)
    project_id = fields.Many2one("project.project", "البرنامج", required=True, tracking=True,
                                 help="البرنامج = مشروع في تطبيق المشاريع.")
    supervisor_id = fields.Many2one("res.users", "المشرف", default=lambda self: self.env.user,
                                    help="اللي بيسجل الساعات ويقيّم المتطوع.")
    date_start = fields.Date("من", default=fields.Date.context_today, required=True)
    date_end = fields.Date("إلى")
    tasks = fields.Text("المطلوب من المتطوع")
    timesheet_ids = fields.One2many("account.analytic.line", "nffcd_volunteer_assignment_id", "الساعات")
    hours = fields.Float("إجمالي الساعات", compute="_compute_hours", store=True)
    line_ids = fields.One2many("nffcd.hr.volunteer.eval.line", "assignment_id", "التقييم")
    score = fields.Float("الدرجة من 100", compute="_compute_score", store=True)
    grade = fields.Selection(GRADES, "التقدير", compute="_compute_score", store=True)
    notes = fields.Text("ملاحظات المشرف")
    state = fields.Selection([("active", "جاري التنفيذ"), ("evaluation", "التقييم"), ("approval", "اعتماد الشهادة"),
                              ("done", "تمت")], default="active", tracking=True)

    @api.depends("timesheet_ids.unit_amount")
    def _compute_hours(self):
        for rec in self:
            rec.hours = sum(rec.timesheet_ids.mapped("unit_amount"))

    @api.depends("line_ids.score")
    def _compute_score(self):
        for rec in self:
            n = len(rec.line_ids)
            rec.score = round(sum(int(x or 0) for x in rec.line_ids.mapped("score")) * 100.0 / (5 * n), 1) if n else 0.0
            s = rec.score
            rec.grade = n and (s >= 90 and "excellent" or s >= 80 and "very_good" or s >= 65 and "good"
                               or s >= 50 and "pass" or "weak") or False

    @api.constrains("date_start", "date_end")
    def _check_dates(self):
        for rec in self:
            if rec.date_end and rec.date_end < rec.date_start:
                raise ValidationError("المشكلة: تاريخ «إلى» قبل «من».\nالحل: صحّح التواريخ.")

    # ---------------------------------------------------------------- Authority
    def _citadel_authority_document_type(self):
        return "hr_volunteer_certificate"

    def _citadel_authority_amount(self):
        return 0.0

    # ---------------------------------------------------------------- steps
    def action_evaluate(self):
        for rec in self.filtered(lambda r: r.state == "active"):
            if not rec.hours:
                raise UserError("المشكلة: مفيش ساعات متسجلة للمتطوع.\nالحل: سجّل الساعات في صفحة «الساعات» الأول.")
            vals = {"state": "evaluation", "date_end": rec.date_end or fields.Date.context_today(self)}
            if not rec.line_ids:
                vals["line_ids"] = [(0, 0, {"sequence": i, "name": n}) for i, n in enumerate(EVAL_ITEMS)]
            rec.write(vals)
        return True

    def action_send_approval(self):
        for rec in self:
            if rec.state != "evaluation":
                continue
            if any(not line.score for line in rec.line_ids):
                raise UserError("المشكلة: فيه بنود تقييم من غير درجة.\nالحل: اختار درجة من 1 لـ 5 لكل بند.")
            rec.state = "approval"
            if rec._citadel_authority_gate():
                rec._nffcd_done()
            else:
                rec._citadel_authority_notify_blocked()
        return True

    def _citadel_authority_on_final_approval(self):
        self.filtered(lambda r: r.state == "approval")._nffcd_done()
        return True

    def _nffcd_done(self):
        for rec in self:
            rec.with_context(citadel_skip_invalidation=True).sudo().write({
                "state": "done",
                "name": self.env["ir.sequence"].next_by_code("nffcd.hr.volunteer.certificate") or rec.name})
            rec._citadel_authority_complete()

    def action_print(self):
        return self.env.ref("nffcd_hr.action_report_nffcd_volunteer_certificate").report_action(self)


class NffcdVolunteerEvalLine(models.Model):
    _name = "nffcd.hr.volunteer.eval.line"
    _description = "بند تقييم متطوع"
    _order = "sequence, id"

    assignment_id = fields.Many2one("nffcd.hr.volunteer.assignment", required=True, ondelete="cascade")
    sequence = fields.Integer()
    name = fields.Char("البند", required=True)
    score = fields.Selection([("1", "1 ضعيف"), ("2", "2 مقبول"), ("3", "3 جيد"), ("4", "4 جيد جداً"), ("5", "5 ممتاز")],
                             "الدرجة")


class NffcdVolunteerCertificateReport(models.AbstractModel):
    _name = "report.nffcd_hr.report_nffcd_volunteer_certificate"
    _description = "شهادة إتمام تطوع"

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env["nffcd.hr.volunteer.assignment"].browse(docids)
        if docs.filtered(lambda d: d.state != "done"):
            raise UserError("المشكلة: الشهادة لسه ما اتعتمدتش.\nالحل: «إرسال للاعتماد» واستنى موافقة رئيس الوحدة والمدير التنفيذي.")
        return {"doc_ids": docids, "doc_model": "nffcd.hr.volunteer.assignment", "docs": docs}


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=VOLUNTEER_TYPE, ondelete={"hr_volunteer_certificate": "cascade"})

    @api.depends("document_type")
    def _compute_res_model(self):
        super()._compute_res_model()
        for policy in self.filtered(lambda p: p.document_type == "hr_volunteer_certificate"):
            policy.res_model = "nffcd.hr.volunteer.assignment"


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=VOLUNTEER_TYPE, ondelete={"hr_volunteer_certificate": "cascade"})


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=VOLUNTEER_TYPE, ondelete={"hr_volunteer_certificate": "set default"})
