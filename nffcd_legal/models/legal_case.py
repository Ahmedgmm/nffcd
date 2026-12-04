"""Court case «قضية»: court, parties, hearings calendar, status, amounts; money via Finance drafts.

متداولة → حكم أول درجة → حكم نهائي → مغلقة.
* Each hearing «جلسة» is also a calendar event for the lawyer (reminder).
* A first-instance judgment in our favour on a funding contract fills its
  «تاريخ حكم أول درجة», so Funding books the provision by itself.
* «إرسال للمالية» turns money lines into drafts: fees/fines → vendor bill,
  awarded amount → customer invoice. Finance reviews and posts them.
"""

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

CASE_TYPES = [
    ("civil", "مدني (مطالبة)"),
    ("criminal", "جنائي (شيكات)"),
    ("labour", "عمالي"),
    ("administrative", "إداري / مجلس دولة"),
    ("other", "أخرى"),
]
ROLES = [("plaintiff", "المؤسسة مدعية"), ("defendant", "المؤسسة مدعى عليها")]
RESULTS = [("for_us", "لصالح المؤسسة"), ("against_us", "ضد المؤسسة"), ("partial", "جزئي")]
STATES = [
    ("open", "متداولة"),
    ("first", "حكم أول درجة"),
    ("final", "حكم نهائي"),
    ("closed", "مغلقة"),
]
OPEN_STATES = ("open", "first", "final")
MONEY_TYPES = [
    ("fee", "رسوم / أتعاب (علينا)"),
    ("fine", "غرامة / تعويض (علينا)"),
    ("award", "مبلغ محكوم لنا"),
]


class NffcdLegalCase(models.Model):
    _name = "nffcd.legal.case"
    _description = "قضية"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="رقم الملف", default="جديد", readonly=True, copy=False)
    case_number = fields.Char(string="رقم الدعوى", tracking=True)
    court = fields.Char(string="المحكمة / الدائرة", required=True, tracking=True)
    case_type = fields.Selection(CASE_TYPES, string="نوع القضية", required=True, default="civil", tracking=True)
    our_role = fields.Selection(ROLES, string="صفة المؤسسة", required=True, default="plaintiff", tracking=True)
    partner_id = fields.Many2one("res.partner", string="الخصم", required=True, tracking=True)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    user_id = fields.Many2one("res.users", string="المحامي المسؤول", default=lambda self: self.env.user, tracking=True)
    date = fields.Date(string="تاريخ رفع الدعوى", required=True, default=fields.Date.context_today)
    subject = fields.Char(string="موضوع الدعوى")
    violation_id = fields.Many2one("nffcd.legal.violation", string="ملف المخالفة", check_company=True)
    funding_contract_id = fields.Many2one("nffcd.funding.contract", string="عقد التمويل", check_company=True)
    contract_id = fields.Many2one("nffcd.legal.contract", string="العقد", check_company=True)
    claim_amount = fields.Monetary(string="قيمة المطالبة", tracking=True)
    judgment_result = fields.Selection(RESULTS, string="نتيجة الحكم", tracking=True)
    judgment_date = fields.Date(string="تاريخ الحكم", tracking=True)
    judgment_amount = fields.Monetary(string="المبلغ المحكوم به", tracking=True)
    judgment_text = fields.Char(string="منطوق الحكم")
    state = fields.Selection(STATES, string="الحالة", default="open", required=True, tracking=True, copy=False)
    hearing_ids = fields.One2many("nffcd.legal.hearing", "case_id", string="الجلسات")
    next_hearing = fields.Datetime(string="الجلسة القادمة", compute="_compute_next_hearing", store=True)
    money_ids = fields.One2many("nffcd.legal.case.money", "case_id", string="المبالغ المالية")
    # Funding analytic report «تحليلي قضايا الجمعيات»
    funding_amount = fields.Monetary(related="funding_contract_id.amount", string="قيمة عقد التمويل")
    funding_date = fields.Date(related="funding_contract_id.date", string="تاريخ عقد التمويل")
    funding_debt = fields.Monetary(string="المديونية", compute="_compute_funding_debt")

    @api.depends("hearing_ids.date")
    def _compute_next_hearing(self):
        now = fields.Datetime.now()
        for case in self:
            case.next_hearing = min((d for d in case.hearing_ids.mapped("date") if d and d >= now), default=False)

    @api.depends("funding_contract_id")
    def _compute_funding_debt(self):
        for case in self:
            contract = case.funding_contract_id.sudo()
            case.funding_debt = contract.remaining_principal + contract.overdue_amount if contract else 0.0

    @api.onchange("violation_id")
    def _onchange_violation_id(self):
        violation = self.violation_id
        if violation:
            self.partner_id = violation.partner_id
            self.funding_contract_id = violation.funding_contract_id
            self.claim_amount = self.claim_amount or violation.claim_amount

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            violation = self.env["nffcd.legal.violation"].browse(vals.get("violation_id"))
            if violation:
                vals.setdefault("partner_id", violation.partner_id.id)
                vals.setdefault("company_id", violation.company_id.id)
                if violation.funding_contract_id:
                    vals.setdefault("funding_contract_id", violation.funding_contract_id.id)
        cases = super().create(vals_list)
        for case in cases:
            case.name = self.env["ir.sequence"].with_company(case.company_id).next_by_code("nffcd.legal.case") or "/"
            if case.violation_id:
                case.violation_id.message_post(body=_("رُفعت دعوى قضائية: %s.", case.name))
        return cases

    # ------------------------------------------------------------------ steps
    def _check_judgment(self):
        for case in self:
            if not case.judgment_result or not case.judgment_date:
                raise UserError(_("المشكلة: بيانات الحكم ناقصة.\nالحل: اكتب «نتيجة الحكم» و«تاريخ الحكم» ثم اضغط الزر."))

    def action_first_judgment(self):
        self._check_judgment()
        for case in self:
            if case.state != "open":
                raise UserError(_("المشكلة: القضية ليست متداولة."))
            case.state = "first"
            contract = case.funding_contract_id.sudo()
            if case.judgment_result in ("for_us", "partial") and contract and not contract.judgment_date:
                contract.judgment_date = case.judgment_date
                contract.message_post(body=_("حكم أول درجة في القضية %s؛ اتسجل تاريخ الحكم للمخصص.", case.name))
        return True

    def action_final_judgment(self):
        self._check_judgment()
        for case in self:
            if case.state not in ("open", "first"):
                raise UserError(_("المشكلة: القضية ليس فيها حكم مفتوح."))
            case.state = "final"
        return True

    def action_close(self):
        for case in self:
            if case.money_ids.filtered(lambda m: not m.move_id):
                raise UserError(_("المشكلة: فيه مبالغ لم تُرسل للمالية.\nالحل: اضغط «إرسال للمالية» أولاً، أو امسح السطر."))
            case.state = "closed"
        return True

    def action_reopen(self):
        self.write({"state": "open"})
        return True

    def action_send_to_finance(self):
        for case in self:
            lines = case.money_ids.filtered(lambda m: not m.move_id)
            if not lines:
                raise UserError(_("المشكلة: لا توجد مبالغ جديدة.\nالحل: أضف سطر في «المبالغ المالية» ثم اضغط «إرسال للمالية»."))
            for line in lines:
                line._create_draft_move()
            case.message_post(body=_("أُرسلت %s مسودة للمالية للمراجعة والترحيل.", len(lines)))
        return True

    def action_view_moves(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": _("قيود القضية"), "res_model": "account.move",
            "view_mode": "list,form", "domain": [("id", "in", self.money_ids.move_id.ids)],
        }


class NffcdLegalHearing(models.Model):
    _name = "nffcd.legal.hearing"
    _description = "جلسة"
    _order = "date"

    case_id = fields.Many2one("nffcd.legal.case", string="القضية", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="case_id.company_id", store=True)
    date = fields.Datetime(string="موعد الجلسة", required=True)
    decision = fields.Char(string="قرار الجلسة")
    user_id = fields.Many2one(related="case_id.user_id", string="المحامي")
    court = fields.Char(related="case_id.court")
    partner_id = fields.Many2one(related="case_id.partner_id", string="الخصم")
    event_id = fields.Many2one("calendar.event", string="موعد التقويم", readonly=True, copy=False)

    @api.depends("case_id", "date")
    def _compute_display_name(self):
        for hearing in self:
            hearing.display_name = _("جلسة %(case)s - %(court)s", case=hearing.case_id.name or "",
                                     court=hearing.case_id.court or "")

    def _event_values(self):
        self.ensure_one()
        user = self.case_id.user_id or self.env.user
        return {
            "name": self.display_name,
            "start": self.date,
            "stop": self.date + timedelta(hours=2),
            "user_id": user.id,
            "partner_ids": [(6, 0, user.partner_id.ids)],
            "location": self.case_id.court,
            "res_model_id": self.env["ir.model"]._get_id("nffcd.legal.case"),
            "res_id": self.case_id.id,
        }

    @api.model_create_multi
    def create(self, vals_list):
        hearings = super().create(vals_list)
        for hearing in hearings:
            hearing.event_id = self.env["calendar.event"].sudo().with_context(
                no_mail_to_attendees=True).create(hearing._event_values())
        return hearings

    def write(self, vals):
        result = super().write(vals)
        if "date" in vals:
            for hearing in self.filtered("event_id"):
                hearing.event_id.sudo().with_context(no_mail_to_attendees=True).write({
                    "start": hearing.date, "stop": hearing.date + timedelta(hours=2)})
        return result

    def unlink(self):
        self.event_id.sudo().unlink()
        return super().unlink()


class NffcdLegalCaseMoney(models.Model):
    _name = "nffcd.legal.case.money"
    _description = "مبلغ مالي على قضية"

    case_id = fields.Many2one("nffcd.legal.case", string="القضية", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="case_id.company_id", store=True)
    currency_id = fields.Many2one(related="case_id.currency_id")
    money_type = fields.Selection(MONEY_TYPES, string="النوع", required=True, default="fee")
    partner_id = fields.Many2one("res.partner", string="لمن / من مين",
                                 help="للرسوم والغرامات: المحكمة أو المحامي المستفيد. للمبلغ المحكوم لنا: الخصم.")
    name = fields.Char(string="البيان", required=True)
    amount = fields.Monetary(string="المبلغ", required=True)
    move_id = fields.Many2one("account.move", string="المسودة في المالية", readonly=True, copy=False)
    move_state = fields.Selection(related="move_id.state", string="حالة القيد")

    def unlink(self):
        if self.filtered("move_id"):
            raise UserError(_("المشكلة: السطر اتبعت للمالية.\nالحل: اطلب من المالية إلغاء المسودة."))
        return super().unlink()

    def _create_draft_move(self):
        self.ensure_one()
        case = self.case_id
        if self.amount <= 0:
            raise UserError(_("المشكلة: المبلغ لازم يكون أكبر من صفر في «%s».", self.name))
        award = self.money_type == "award"
        if award and case.funding_contract_id.sudo().nffcd_legal_termination_invoice_id:
            raise UserError(_(
                "المشكلة: مديونية عقد التمويل عليها فاتورة فسخ بالفعل.\n"
                "الحل: لا تضف «مبلغ محكوم لنا» بأصل الدين؛ أضف فقط ما زاد عنه (فوائد/تعويض) أو امسح السطر."))
        partner = self.partner_id or (case.partner_id if award else False)
        if not partner:
            raise UserError(_("المشكلة: مش محدد لمين المبلغ في «%s».\nالحل: اختار «لمن / من مين».", self.name))
        move = self.env["account.move"].sudo().with_company(case.company_id).create({
            "move_type": "out_invoice" if award else "in_invoice",
            "partner_id": partner.id,
            "company_id": case.company_id.id,
            "invoice_date": fields.Date.context_today(self) if award else False,
            "ref": "%s - %s" % (case.name, case.case_number or ""),
            "narration": _("من الشئون القانونية - قضية %s", case.name),
            "invoice_line_ids": [(0, 0, {"name": "%s (%s)" % (self.name, case.name),
                                         "quantity": 1, "price_unit": self.amount})],
        })
        self.move_id = move
        return move
