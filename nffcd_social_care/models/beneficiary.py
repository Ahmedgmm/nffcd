"""Beneficiaries — kept inside the institution's own company only (privacy).

The central Social Care department has no access to these records; it sees the
counts on the institution (computed with sudo).
"""

import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class NffcdCareBeneficiary(models.Model):
    _name = "nffcd.care.beneficiary"
    _description = "مستفيد"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name"

    name = fields.Char(string="الاسم", required=True, tracking=True)
    institution_id = fields.Many2one(
        "nffcd.care.institution", string="المؤسسة", required=True, ondelete="restrict", index=True,
        domain="[('linked_company_id', 'in', allowed_company_ids)]",
        default=lambda self: self._default_institution())
    company_id = fields.Many2one(related="institution_id.linked_company_id", store=True, string="الجهة")
    national_id = fields.Char(string="الرقم القومي")
    birth_date = fields.Date(string="تاريخ الميلاد")
    age = fields.Integer(string="السن", compute="_compute_age")
    gender = fields.Selection([("male", "ذكر"), ("female", "أنثى")], string="النوع")
    entry_date = fields.Date(string="تاريخ الالتحاق", default=fields.Date.context_today)
    exit_date = fields.Date(string="تاريخ الخروج", readonly=True)
    state = fields.Selection([("active", "نشط"), ("left", "خرج")], string="الحالة", default="active",
                             required=True, tracking=True)
    case_study = fields.Html(string="دراسة الحالة")
    needs = fields.Text(string="الاحتياجات")
    attachment_ids = fields.Many2many("ir.attachment", "nffcd_care_beneficiary_attachment_rel",
                                      "beneficiary_id", "attachment_id", string="المستندات")
    enrolment_ids = fields.One2many("nffcd.care.enrolment", "beneficiary_id", string="البرامج")

    _national_id_unique = models.Constraint("UNIQUE(national_id, company_id)", "الرقم القومي متسجل قبل كده في نفس الجهة.")

    @api.model
    def _default_institution(self):
        return self.env["nffcd.care.institution"].search(
            [("linked_company_id", "=", self.env.company.id)], limit=1)

    @api.depends("birth_date")
    def _compute_age(self):
        today = fields.Date.context_today(self)
        for rec in self:
            b = rec.birth_date
            rec.age = (today.year - b.year - ((today.month, today.day) < (b.month, b.day))) if b else 0

    @api.constrains("national_id")
    def _check_national_id(self):
        for rec in self:
            if rec.national_id and not re.fullmatch(r"\d{14}", rec.national_id):
                raise ValidationError(_("الرقم القومي لازم يكون 14 رقم."))

    @api.constrains("institution_id")
    def _check_institution(self):
        for rec in self:
            if not rec.institution_id.linked_company_id:
                raise ValidationError(_(
                    "المشكلة: المؤسسة دي مش جهة تابعة على النظام، فمينفعش نسجل مستفيدين فيها.\n"
                    "الحل: اختار «الجهة التابعة» في ملف المؤسسة الأول."))

    def action_leave(self):
        self.filtered(lambda r: r.state == "active").write(
            {"state": "left", "exit_date": fields.Date.context_today(self)})
        return True

    def action_return(self):
        self.filtered(lambda r: r.state == "left").write({"state": "active", "exit_date": False})
        return True


class NffcdCareEnrolment(models.Model):
    _name = "nffcd.care.enrolment"
    _description = "تسجيل مستفيد في برنامج"
    _order = "start_date desc, id desc"

    beneficiary_id = fields.Many2one("nffcd.care.beneficiary", string="المستفيد", required=True,
                                     ondelete="cascade", index=True)
    company_id = fields.Many2one(related="beneficiary_id.company_id", store=True)
    program_id = fields.Many2one("account.analytic.account", string="البرنامج", required=True,
                                 domain="[('plan_id', '=', program_plan_id)]")
    program_plan_id = fields.Many2one("account.analytic.plan", compute="_compute_program_plan_id")
    start_date = fields.Date(string="من", default=fields.Date.context_today, required=True)
    end_date = fields.Date(string="إلى")
    result = fields.Char(string="النتيجة")

    def _compute_program_plan_id(self):
        plan = self.env["nffcd.care.institution"]._program_plan()
        for rec in self:
            rec.program_plan_id = plan
