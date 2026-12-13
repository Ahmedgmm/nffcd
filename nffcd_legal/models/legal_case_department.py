"""Departments on a case + requests «طلبات الإدارات» answered with «إفادة».

* The case shows «الإدارة صاحبة الموضوع» and «الإدارات المشاركة».
* Legal asks a department for something («المطلوب») with a deadline → a to-do goes
  to the department manager (changeable) → he sees it in «قضايا إدارتي», writes the
  reply, attaches files and presses «إرسال الإفادة» → the reply lands on the case.
* Department users never need access to the case itself: the request shows the
  case number, subject, court and next hearing.
* Finance can always read cases (from registration), see security.
Complaints / violations / cases created from a complaint link back to it.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

REQUEST_STATES = [("open", "مطلوب الرد"), ("answered", "تم الرد")]


class NffcdLegalCaseDepartments(models.Model):
    _inherit = "nffcd.legal.case"

    complaint_id = fields.Many2one("nffcd.legal.complaint", string="الشكوى", check_company=True, readonly=True)
    owner_department_id = fields.Many2one("hr.department", string="الإدارة صاحبة الموضوع", tracking=True)
    department_ids = fields.Many2many("hr.department", "nffcd_legal_case_department_rel", "case_id",
                                      "department_id", string="الإدارات المشاركة")
    request_ids = fields.One2many("nffcd.legal.case.request", "case_id", string="طلبات الإدارات")
    open_request_count = fields.Integer(string="طلبات مفتوحة", compute="_compute_open_request_count")

    @api.depends("request_ids.state")
    def _compute_open_request_count(self):
        for case in self:
            case.open_request_count = len(case.request_ids.filtered(lambda r: r.state == "open"))

    @api.model_create_multi
    def create(self, vals_list):
        cases = super().create(vals_list)
        for case in cases.filtered("complaint_id"):
            case.complaint_id._on_referred(case)
        return cases


class NffcdLegalViolationComplaint(models.Model):
    _inherit = "nffcd.legal.violation"

    complaint_id = fields.Many2one("nffcd.legal.complaint", string="الشكوى", check_company=True, readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records.filtered("complaint_id"):
            rec.complaint_id._on_referred(rec)
        return records


class NffcdLegalCaseRequest(models.Model):
    _name = "nffcd.legal.case.request"
    _description = "طلب من إدارة على قضية"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "state, deadline, id desc"

    case_id = fields.Many2one("nffcd.legal.case", string="القضية", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="case_id.company_id", store=True)
    department_id = fields.Many2one("hr.department", string="الإدارة", required=True, tracking=True)
    user_id = fields.Many2one("res.users", string="المسؤول عن الرد", required=True, tracking=True,
                              compute="_compute_user_id", store=True, readonly=False, precompute=True)
    name = fields.Char(string="المطلوب", required=True, tracking=True)
    deadline = fields.Date(string="آخر موعد للرد", required=True,
                           default=lambda self: fields.Date.add(fields.Date.context_today(self), days=7))
    state = fields.Selection(REQUEST_STATES, string="الحالة", default="open", required=True, tracking=True)
    answer = fields.Text(string="الإفادة")
    attachment_ids = fields.Many2many("ir.attachment", string="المستندات المرفقة")
    answer_date = fields.Date(string="تاريخ الرد", readonly=True)
    is_late = fields.Boolean(string="متأخر", compute="_compute_is_late")
    # Case summary for the department (no access to the case itself needed).
    case_name = fields.Char(related="case_id.name", string="رقم الملف")
    case_number = fields.Char(related="case_id.case_number", string="رقم الدعوى")
    case_subject = fields.Char(related="case_id.subject", string="موضوع القضية")
    case_court = fields.Char(related="case_id.court", string="المحكمة")
    case_state = fields.Selection(related="case_id.state", string="حالة القضية")
    case_next_hearing = fields.Datetime(related="case_id.next_hearing", string="الجلسة القادمة")
    lawyer_id = fields.Many2one(related="case_id.user_id", string="المحامي المسؤول")

    @api.depends("department_id")
    def _compute_user_id(self):
        for req in self:
            manager_user = req.department_id.sudo().manager_id.user_id
            if manager_user:
                req.user_id = manager_user

    def _compute_is_late(self):
        today = fields.Date.context_today(self)
        for req in self:
            req.is_late = req.state == "open" and bool(req.deadline) and req.deadline < today

    @api.model_create_multi
    def create(self, vals_list):
        requests = super().create(vals_list)
        for req in requests:
            req.activity_schedule("mail.mail_activity_data_todo", date_deadline=req.deadline, user_id=req.user_id.id,
                                  summary=_("مطلوب إفادة للقضية %s", req.case_id.name),
                                  note=req.name)
            req.case_id.message_post(body=_("طُلب من %(dept)s: %(what)s", dept=req.department_id.name, what=req.name))
        return requests

    def action_send_answer(self):
        for req in self:
            if req.state != "open":
                raise UserError(_("المشكلة: الطلب ده اترد عليه بالفعل."))
            if not req.answer and not req.attachment_ids:
                raise UserError(_("المشكلة: الإفادة فاضية.\nالحل: اكتب الرد في «الإفادة» أو أرفق مستند ثم اضغط «إرسال الإفادة»."))
            req.write({"state": "answered", "answer_date": fields.Date.context_today(req)})
            case = req.case_id.sudo()
            attachments = req.attachment_ids.sudo().copy({"res_model": case._name, "res_id": case.id})
            case.message_post(
                body=_("إفادة %(dept)s على «%(what)s»: %(answer)s", dept=req.department_id.name, what=req.name,
                       answer=req.answer or ""),
                attachment_ids=attachments.ids,
                partner_ids=case.user_id.partner_id.ids,
            )
            req.activity_ids.action_feedback(feedback=_("تم إرسال الإفادة"))
        return True
