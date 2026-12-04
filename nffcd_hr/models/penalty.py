"""S7 penalties (bylaw part 2): violation → investigation minutes → Executive Director decision (Authority)
→ penalty; a salary deduction becomes a payroll adjustment; appeal goes to the Executive Director.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError

PENALTY_TYPE = [("hr_penalty", "جزاء إداري")]
PENALTIES = [
    ("notice", "لفت نظر"),
    ("warning", "إنذار"),
    ("delay_raise", "تأجيل موعد العلاوة"),
    ("deduction", "خصم من المرتب"),
    ("suspension", "وقف عن العمل"),
    ("no_raise", "الحرمان من العلاوة الدورية"),
    ("dismissal", "الفصل من الخدمة"),
]


class NffcdHrPenalty(models.Model):
    _name = "nffcd.hr.penalty"
    _description = "جزاء إداري"
    _inherit = ["mail.thread", "citadel.authority.mixin"]
    _order = "date desc, id desc"
    _citadel_guard_fields = {"employee_id", "penalty", "days"}
    _citadel_auto_execute = True

    name = fields.Char("رقم القرار", default="جديد", readonly=True, copy=False)
    employee_id = fields.Many2one("hr.employee", "العامل", required=True, tracking=True)
    company_id = fields.Many2one(related="employee_id.company_id", store=True)
    department_id = fields.Many2one(related="employee_id.department_id", store=True)
    date = fields.Date("تاريخ المخالفة", default=fields.Date.context_today, required=True)
    violation = fields.Text("المخالفة", required=True)
    investigator_id = fields.Many2one("hr.employee", "المحقق", help="اللي انتدبه مدير المؤسسة للتحقيق.")
    investigation_date = fields.Date("تاريخ التحقيق")
    investigation = fields.Html("محضر التحقيق", help="أقوال العامل ودفاعه وأقوال الشهود إن وجدوا.")
    recommendation = fields.Text("التوصية")
    penalty = fields.Selection(PENALTIES, "الجزاء", tracking=True)
    days = fields.Integer("عدد الأيام", tracking=True, help="للخصم من المرتب أو الوقف عن العمل.")
    amount = fields.Monetary("مبلغ الخصم", compute="_compute_amount", store=True,
                             help="أجر اليوم (الأجر الشهري ÷ 30) × عدد الأيام.")
    currency_id = fields.Many2one(related="company_id.currency_id")
    adjustment_id = fields.Many2one("hr.payroll.adjustment", "خصم المرتب", readonly=True, copy=False)
    appeal = fields.Text("التظلم", help="التظلم يكون للمدير التنفيذي.")
    state = fields.Selection([("draft", "المخالفة"), ("investigation", "التحقيق"), ("decision", "قرار المدير التنفيذي"),
                              ("done", "تم توقيع الجزاء"), ("cancel", "حفظ التحقيق")],
                             default="draft", tracking=True)

    @api.depends("penalty", "days", "employee_id")
    def _compute_amount(self):
        for rec in self:
            wage = rec.employee_id.sudo().wage if rec.penalty == "deduction" else 0.0
            rec.amount = round((wage or 0.0) / 30.0 * rec.days, 2)

    # ---------------------------------------------------------------- Authority
    def _citadel_authority_document_type(self):
        return "hr_penalty"

    def _citadel_authority_amount(self):
        return self.amount

    # ---------------------------------------------------------------- steps
    def action_investigate(self):
        self.filtered(lambda r: r.state == "draft").write(
            {"state": "investigation", "investigation_date": fields.Date.context_today(self)})
        return True

    def action_send_decision(self):
        for rec in self:
            if not rec.penalty:
                raise UserError("المشكلة: لسه ما اتحددش الجزاء.\nالحل: اكتب محضر التحقيق واختار «الجزاء» المقترح، "
                                "وبعدين «إرسال للمدير التنفيذي».")
            rec._nffcd_check_days()
            rec.state = "decision"
            if rec._citadel_authority_gate():
                rec._nffcd_apply()
            else:
                rec._citadel_authority_notify_blocked()
        return True

    def _citadel_authority_on_final_approval(self):
        self.filtered(lambda r: r.state == "decision")._nffcd_apply()
        return True

    def _nffcd_check_days(self):
        self.ensure_one()
        cap = self.company_id.nffcd_penalty_max_days or 5
        if self.penalty == "deduction" and not 0 < self.days <= cap:
            raise UserError("المشكلة: الخصم من المرتب لازم يكون من 1 لحد %s يوم للمخالفة.\nالحل: عدّل «عدد الأيام»." % cap)
        if self.penalty == "suspension" and not 0 < self.days <= 60:
            raise UserError("المشكلة: الوقف عن العمل ما يزيدش عن 60 يوم.\nالحل: عدّل «عدد الأيام».")

    def _nffcd_apply(self):
        for rec in self:
            vals = {"state": "done",
                    "name": self.env["ir.sequence"].next_by_code("nffcd.hr.penalty") or rec.name}
            if rec.penalty == "deduction" and rec.amount and not rec.adjustment_id:
                adj = self.env["hr.payroll.adjustment"].sudo().create({
                    "employee_id": rec.employee_id.id,
                    "type_id": self.env.ref("nffcd_hr.adjustment_type_penalty").id,
                    "description": "جزاء: خصم %s يوم" % rec.days,
                    "recurrence": "once", "amount_type": "fixed", "amount": rec.amount,
                })
                adj.action_confirm()
                vals["adjustment_id"] = adj.id
            rec.with_context(citadel_skip_invalidation=True).sudo().write(vals)
            rec._citadel_authority_complete()

    def action_cancel(self):
        self.filtered(lambda r: r.state != "done").write({"state": "cancel"})
        self._citadel_authority_cancel_open()
        return True

    def action_print(self):
        return self.env.ref("nffcd_hr.action_report_nffcd_penalty").report_action(self)


class ResCompany(models.Model):
    _inherit = "res.company"

    nffcd_penalty_max_days = fields.Integer("أقصى خصم للمخالفة (أيام)", default=5)
    nffcd_sitting_fee_member = fields.Monetary("بدل حضور جلسة: عضو", default=125)
    nffcd_sitting_fee_secretary = fields.Monetary("بدل حضور جلسة: أمانة اللجنة", default=75)
    nffcd_incentive_percent = fields.Float("حافز التحصيل %", default=2)
    nffcd_incentive_min_rate = fields.Float("أقل نسبة تحصيل للحافز %", default=95)
    nffcd_bonus_93 = fields.Monetary("مكافأة تحصيل 93%", default=325)
    nffcd_bonus_97 = fields.Monetary("مكافأة تحصيل 97%", default=500)
    nffcd_bonus_100 = fields.Monetary("مكافأة تحصيل 100%", default=600)


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=PENALTY_TYPE, ondelete={"hr_penalty": "cascade"})

    @api.depends("document_type")
    def _compute_res_model(self):
        super()._compute_res_model()
        for policy in self.filtered(lambda p: p.document_type == "hr_penalty"):
            policy.res_model = "nffcd.hr.penalty"


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=PENALTY_TYPE, ondelete={"hr_penalty": "cascade"})


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=PENALTY_TYPE, ondelete={"hr_penalty": "set default"})
