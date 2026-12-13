"""Complaint «شكوى» + investigation «تحقيق».

جديدة → «بدء التحقيق» → قيد التحقيق (محاضر الجلسات) → «إنهاء التحقيق» (النتيجة + التوصية)
→ تم التحقيق → «إغلاق الشكوى» / «إحالة إلى مخالفة» / «إحالة إلى قضية» → مغلقة.
* The person complained about is always clear: «موظف» (an employee) or
  «جهة / شخص من خارج المؤسسة» (a vendor, association, citizen…) — one field each.
* A violation file or case created from the complaint links back and closes it.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

STATES = [
    ("new", "جديدة"),
    ("investigating", "قيد التحقيق"),
    ("done", "تم التحقيق"),
    ("closed", "مغلقة"),
]
AGAINST_TYPES = [
    ("employee", "موظف"),
    ("external", "جهة / شخص من خارج المؤسسة"),
]


class NffcdLegalComplaint(models.Model):
    _name = "nffcd.legal.complaint"
    _description = "شكوى / تحقيق"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="رقم الشكوى", default="جديد", readonly=True, copy=False)
    subject = fields.Char(string="موضوع الشكوى", required=True, tracking=True)
    date = fields.Date(string="تاريخ الشكوى", required=True, default=fields.Date.context_today)
    complainant = fields.Char(string="مقدم الشكوى", required=True, tracking=True)
    description = fields.Text(string="تفاصيل الشكوى")
    department_id = fields.Many2one("hr.department", string="الإدارة المعنية", tracking=True)
    against_type = fields.Selection(AGAINST_TYPES, string="المشكو في حقه", required=True, default="employee",
                                    tracking=True)
    employee_id = fields.Many2one("hr.employee", string="الموظف", tracking=True)
    partner_id = fields.Many2one("res.partner", string="الجهة / الشخص", tracking=True)
    against_name = fields.Char(string="المشكو في حقه (الاسم)", compute="_compute_against_name", store=True)
    investigator_id = fields.Many2one("res.users", string="مسؤول التحقيق", tracking=True,
                                      default=lambda self: self.env.user)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, default=lambda self: self.env.company)
    state = fields.Selection(STATES, string="الحالة", default="new", required=True, tracking=True, copy=False)
    session_ids = fields.One2many("nffcd.legal.complaint.session", "complaint_id", string="محاضر التحقيق")
    result = fields.Text(string="النتيجة", tracking=True)
    recommendation = fields.Text(string="التوصية", tracking=True)
    violation_ids = fields.One2many("nffcd.legal.violation", "complaint_id", string="المخالفات")
    case_ids = fields.One2many("nffcd.legal.case", "complaint_id", string="القضايا")
    violation_count = fields.Integer(compute="_compute_counts")
    case_count = fields.Integer(compute="_compute_counts")

    @api.depends("against_type", "employee_id", "partner_id")
    def _compute_against_name(self):
        for rec in self:
            person = rec.employee_id if rec.against_type == "employee" else rec.partner_id
            rec.against_name = person.name or False

    @api.depends("violation_ids", "case_ids")
    def _compute_counts(self):
        for rec in self:
            rec.violation_count = len(rec.violation_ids)
            rec.case_count = len(rec.case_ids)

    @api.onchange("against_type")
    def _onchange_against_type(self):
        if self.against_type == "employee":
            self.partner_id = False
        else:
            self.employee_id = False

    @api.onchange("employee_id")
    def _onchange_employee_id(self):
        if self.employee_id.department_id and not self.department_id:
            self.department_id = self.employee_id.department_id

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records:
            rec.name = self.env["ir.sequence"].with_company(rec.company_id).next_by_code("nffcd.legal.complaint") or "/"
        return records

    # ------------------------------------------------------------------ helpers
    def _against_partner(self):
        """Partner used when the complaint goes on to a violation or a case."""
        self.ensure_one()
        if self.against_type == "employee":
            return self.employee_id.sudo().work_contact_id
        return self.partner_id

    def _check_against(self):
        for rec in self:
            if rec.against_type == "employee" and not rec.employee_id:
                raise UserError(_("المشكلة: لم يتحدد الموظف المشكو في حقه.\nالحل: اختار الموظف في خانة «الموظف»."))
            if rec.against_type == "external" and not rec.partner_id:
                raise UserError(_("المشكلة: لم تتحدد الجهة أو الشخص المشكو في حقه.\n"
                                  "الحل: اختار الاسم في خانة «الجهة / الشخص»."))

    # ------------------------------------------------------------------ steps
    def action_start(self):
        self._check_against()
        for rec in self:
            if rec.state != "new":
                raise UserError(_("المشكلة: التحقيق بدأ بالفعل."))
            if not rec.investigator_id:
                raise UserError(_("المشكلة: لم يتحدد مسؤول التحقيق.\nالحل: اختار «مسؤول التحقيق» ثم اضغط «بدء التحقيق»."))
            rec.state = "investigating"
            if rec.investigator_id != self.env.user:
                rec.activity_schedule("mail.mail_activity_data_todo", user_id=rec.investigator_id.id,
                                      summary=_("تحقيق في الشكوى %s", rec.name))
        return True

    def action_finish(self):
        for rec in self:
            if rec.state != "investigating":
                raise UserError(_("المشكلة: الشكوى ليست قيد التحقيق."))
            if not rec.session_ids:
                raise UserError(_("المشكلة: لا يوجد محضر تحقيق.\nالحل: أضف محضر جلسة واحد على الأقل في «محاضر التحقيق»."))
            if not rec.result or not rec.recommendation:
                raise UserError(_("المشكلة: النتيجة أو التوصية فاضية.\nالحل: اكتب «النتيجة» و«التوصية» ثم اضغط «إنهاء التحقيق»."))
            rec.state = "done"
            rec.activity_ids.action_feedback(feedback=_("انتهى التحقيق"))
        return True

    def action_close(self):
        for rec in self:
            if rec.state == "investigating":
                raise UserError(_("المشكلة: التحقيق لسه مفتوح.\nالحل: اكتب النتيجة والتوصية واضغط «إنهاء التحقيق» أولاً."))
            rec.state = "closed"
        return True

    def action_reopen(self):
        self.write({"state": "investigating"})
        return True

    def _refer(self, model, title, extra):
        self.ensure_one()
        if self.state != "done":
            raise UserError(_("المشكلة: الإحالة بعد انتهاء التحقيق فقط.\nالحل: اضغط «إنهاء التحقيق» أولاً."))
        partner = self._against_partner()
        context = {"default_complaint_id": self.id, "default_company_id": self.company_id.id}
        if partner:
            context["default_partner_id"] = partner.id
        context.update(extra)
        return {"type": "ir.actions.act_window", "name": title, "res_model": model,
                "view_mode": "form", "target": "current", "context": context}

    def action_refer_violation(self):
        return self._refer("nffcd.legal.violation", _("إحالة إلى مخالفة"),
                           {"default_description": self.result or self.subject})

    def action_refer_case(self):
        return self._refer("nffcd.legal.case", _("إحالة إلى قضية"), {"default_subject": self.subject})

    def action_view_violations(self):
        return {"type": "ir.actions.act_window", "name": _("المخالفات"), "res_model": "nffcd.legal.violation",
                "view_mode": "list,form", "domain": [("complaint_id", "=", self.id)]}

    def action_view_cases(self):
        return {"type": "ir.actions.act_window", "name": _("القضايا"), "res_model": "nffcd.legal.case",
                "view_mode": "list,form", "domain": [("complaint_id", "=", self.id)]}

    def _on_referred(self, record):
        """Called by a new violation / case created from this complaint."""
        for rec in self:
            rec.message_post(body=_("أُحيلت الشكوى إلى %s.", record.display_name))
            if rec.state == "done":
                rec.state = "closed"


class NffcdLegalComplaintSession(models.Model):
    _name = "nffcd.legal.complaint.session"
    _description = "محضر تحقيق"
    _order = "date, id"

    complaint_id = fields.Many2one("nffcd.legal.complaint", string="الشكوى", required=True, ondelete="cascade",
                                   index=True)
    company_id = fields.Many2one(related="complaint_id.company_id", store=True)
    date = fields.Date(string="تاريخ الجلسة", required=True, default=fields.Date.context_today)
    attendees = fields.Text(string="الحضور وصفاتهم")
    question = fields.Text(string="الأسئلة")
    answer = fields.Text(string="الإجابات")
    statements = fields.Text(string="الأقوال والمستندات")
    attachment_ids = fields.Many2many("ir.attachment", string="المرفقات")
