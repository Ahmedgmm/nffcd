"""Violation file «ملف مخالفة»: report → warning → grace → termination decision (Authority).

Sources: a funding contract in arrears (automatic after N days late, or the button
«إحالة للقانونية»), a vendor / purchase order, a follow-up report or other.
The final approval of «طلب فسخ» terminates the linked funding contract.
"""

from datetime import timedelta


from odoo import _, api, fields, models
from odoo.exceptions import UserError

SOURCES = [
    ("funding", "تعثر تمويل"),
    ("vendor", "مخالفة مورد"),
    ("followup", "تقرير متابعة / رقابة"),
    ("other", "أخرى"),
]
STATES = [
    ("new", "جديد"),
    ("warned", "تم الإنذار"),
    ("expired", "انتهت المهلة"),
    ("pending", "قيد الاعتماد"),
    ("terminated", "مفسوخ"),
    ("closed", "مغلق"),
]
OPEN_STATES = ("new", "warned", "expired", "pending")


class NffcdLegalViolation(models.Model):
    _name = "nffcd.legal.violation"
    _description = "ملف مخالفة"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    _citadel_guard_fields = {"partner_id", "funding_contract_id", "purchase_order_id", "recommendation", "claim_amount"}
    _citadel_amount_fields = {"claim_amount"}
    _citadel_auto_execute = True

    name = fields.Char(string="رقم الملف", default="جديد", readonly=True, copy=False, tracking=True)
    source = fields.Selection(SOURCES, string="مصدر المخالفة", required=True, default="other", tracking=True)
    partner_id = fields.Many2one("res.partner", string="الطرف المخالف", required=True, tracking=True,
                                 check_company=True)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    user_id = fields.Many2one("res.users", string="المسؤول القانوني", tracking=True,
                              default=lambda self: self.env.user if not self.env.su else False)
    date = fields.Date(string="تاريخ الإحالة", required=True, default=fields.Date.context_today, tracking=True)
    funding_contract_id = fields.Many2one("nffcd.funding.contract", string="عقد التمويل", tracking=True,
                                          check_company=True, index=True)
    purchase_order_id = fields.Many2one("purchase.order", string="طلب / أمر الشراء", tracking=True,
                                        check_company=True, index=True)
    description = fields.Text(string="وصف المخالفة")
    recommendation = fields.Text(string="التوصية", tracking=True,
                                 help="مطلوبة قبل «طلب فسخ»: سبب الفسخ وما يُطلب من الطرف.")
    grace_days = fields.Integer(string="مهلة الإنذار (يوم)", default=lambda self: self.env.company.nffcd_legal_grace_days or 15)
    warning_ids = fields.One2many("nffcd.legal.warning", "violation_id", string="الإنذارات", copy=False)
    grace_end = fields.Date(string="نهاية المهلة", compute="_compute_grace_end", store=True)
    state = fields.Selection(STATES, string="الحالة", default="new", required=True, tracking=True, copy=False)

    # Funding figures (live; read with sudo so legal users need no accounting rights).
    overdue_amount = fields.Monetary(string="المتأخرات", compute="_compute_funding_amounts")
    remaining_principal = fields.Monetary(string="أصل لم يستحق بعد", compute="_compute_funding_amounts",
                                          help="أصل الأقساط اللي لسه مطلعتش فاتورتها. بيستحق كله مرة واحدة لو اتفسخ العقد.")
    claim_amount = fields.Monetary(string="قيمة المطالبة", readonly=True, copy=False,
                                   help="تُثبت عند «طلب فسخ»: المتأخرات + أصل لم يستحق بعد.")
    requested_by_id = fields.Many2one("res.users", string="طلب الفسخ بواسطة", readonly=True, copy=False)
    decision_date = fields.Date(string="تاريخ قرار الفسخ", readonly=True, copy=False, tracking=True)
    termination_invoice_id = fields.Many2one(
        related="funding_contract_id.nffcd_legal_termination_invoice_id", string="فاتورة الفسخ")

    # ------------------------------------------------------------------ computes
    @api.depends("warning_ids.grace_end")
    def _compute_grace_end(self):
        for violation in self:
            violation.grace_end = max(violation.warning_ids.mapped("grace_end"), default=False)

    @api.depends("funding_contract_id")
    def _compute_funding_amounts(self):
        for violation in self:
            contract = violation.funding_contract_id.sudo()
            violation.overdue_amount = contract.overdue_amount if contract else 0.0
            unbilled = contract.line_ids.filtered(
                lambda l: not l.invoice_id and not l.rescheduled and not l.nffcd_legal_terminated) if contract else []
            violation.remaining_principal = sum(line.principal for line in unbilled)

    # ------------------------------------------------------------------ ORM
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            contract = self.env["nffcd.funding.contract"].sudo().browse(vals.get("funding_contract_id"))
            if contract:
                vals.setdefault("source", "funding")
                vals.setdefault("partner_id", contract.partner_id.id)
                vals.setdefault("company_id", contract.company_id.id)
            order = self.env["purchase.order"].sudo().browse(vals.get("purchase_order_id"))
            if order:
                vals.setdefault("source", "vendor")
                vals.setdefault("partner_id", order.partner_id.id)
                vals.setdefault("company_id", order.company_id.id)
        violations = super(NffcdLegalViolation, self.with_context(mail_create_nolog=True)).create(vals_list)
        for violation in violations:
            violation.message_post(body=_("فُتح ملف المخالفة. %s", violation.description or ""))
        violations = violations.with_env(self.env)
        for violation in violations:
            if violation.name in (False, "جديد"):
                violation.name = self.env["ir.sequence"].with_company(violation.company_id).next_by_code(
                    "nffcd.legal.violation") or "/"
            violation._nffcd_legal_subscribe_managers()
            if violation.funding_contract_id:
                violation.funding_contract_id.sudo().message_post(body=_(
                    "أُحيل العقد للشئون القانونية: ملف مخالفة %s.", violation.name))
            if violation.purchase_order_id:
                violation.purchase_order_id.sudo().message_post(body=_(
                    "سُجّلت مخالفة على المورد في الشئون القانونية: ملف %s.", violation.name))
        return violations

    def unlink(self):
        if self.filtered(lambda v: v.state != "new" or v.warning_ids):
            raise UserError(_("المشكلة: لا يُحذف ملف مخالفة بعد الإنذار.\nالحل: استخدم «تمت التسوية» لإغلاقه."))
        return super().unlink()

    def _nffcd_legal_subscribe_managers(self):
        group = self.env.ref("nffcd_legal.group_legal_manager")
        for violation in self:
            users = group.sudo().all_user_ids.filtered(
                lambda u: violation.company_id in u.company_ids and not u.share)
            if users:
                violation.sudo().message_subscribe(partner_ids=users.partner_id.ids)

    # ------------------------------------------------------------------ steps
    def action_send_warning(self):
        today = fields.Date.context_today(self)
        for violation in self:
            if violation.state != "new":
                raise UserError(_("المشكلة: الإنذار يُرسل للملف الجديد فقط.\nالحل: تابع المهلة الحالية."))
            if violation.grace_days <= 0:
                raise UserError(_("المشكلة: مهلة الإنذار لازم تكون يوم أو أكثر.\nالحل: اكتب المهلة في تبويب «خيارات»."))
            warning = self.env["nffcd.legal.warning"].create({
                "violation_id": violation.id,
                "date": today,
                "grace_end": today + timedelta(days=violation.grace_days),
            })
            violation.state = "warned"
            violation.message_post(body=_(
                "تم إرسال إنذار للطرف %(partner)s. المهلة تنتهي %(end)s. "
                "ارفع صورة الإنذار الموقّع في المحادثة.",
                partner=violation.partner_id.display_name, end=warning.grace_end))
            if violation.user_id:
                violation.activity_schedule(
                    "mail.mail_activity_data_todo", date_deadline=warning.grace_end, user_id=violation.user_id.id,
                    summary=_("انتهاء مهلة الإنذار"),
                    note=_("لو الطرف ما التزمش: «طلب فسخ». لو اتسوّت: «تمت التسوية»."))
        return True

    def action_settle(self):
        for violation in self:
            if violation.state not in ("new", "warned", "expired"):
                raise UserError(_("المشكلة: الملف ليس مفتوحاً للتسوية."))
            violation.state = "closed"
            violation.activity_unlink(["mail.mail_activity_data_todo"])
            violation.message_post(body=_("تمت التسوية وأُغلق الملف."))
        return True

    def action_request_termination(self):
        for violation in self:
            if violation.state != "expired":
                raise UserError(_("المشكلة: طلب الفسخ بعد انتهاء مهلة الإنذار فقط.\nالحل: «إرسال إنذار» وانتظر نهاية المهلة."))
            if not (violation.recommendation or "").strip():
                raise UserError(_("المشكلة: لا توجد توصية.\nالحل: اكتب «التوصية» (سبب الفسخ) ثم اضغط «طلب فسخ»."))
            violation.write({
                "claim_amount": violation.overdue_amount + violation.remaining_principal,
                "requested_by_id": self.env.user.id,
            })
            policy = violation._citadel_authority_matching_policy(create=False)[0]
            if not policy:
                self.env["citadel.authority.policy"]._nffcd_legal_default_policy(violation.company_id)
            violation._citadel_authority_start(require_policy=True)
            violation.state = "pending"
        return True

    def action_back_to_review(self):
        for violation in self:
            if violation.state != "pending" or violation.citadel_authority_state == "pending":
                raise UserError(_("المشكلة: الطلب لا يزال قيد الاعتماد.\nالحل: انتظر قرار المعتمد."))
            violation._citadel_authority_cancel_open()
            violation.state = "expired"
        return True

    # ------------------------------------------------------------------ approval
    def _citadel_authority_document_type(self):
        return "legal_termination"

    def _citadel_authority_amount(self):
        return self.claim_amount

    def _citadel_authority_requester(self):
        return self.requested_by_id or self.user_id or self.create_uid

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({
            "partner_id": self.partner_id.id,
            "funding_contract_id": self.funding_contract_id.id,
            "purchase_order_id": self.purchase_order_id.id,
            "recommendation": self.recommendation or "",
        })
        return values

    def _citadel_authority_on_final_approval(self):
        today = fields.Date.context_today(self)
        for violation in self.filtered(lambda v: v.state == "pending"):
            violation.write({"state": "terminated", "decision_date": today})
            violation._citadel_authority_complete()
            if violation.funding_contract_id:
                violation.funding_contract_id.sudo()._nffcd_legal_terminate(violation)
            if violation.purchase_order_id:
                violation.purchase_order_id.sudo().message_post(body=_(
                    "صدر قرار فسخ / إنهاء التعاقد مع المورد (ملف %s).", violation.name))
            violation.message_post(body=_("تم اعتماد قرار الفسخ."))
        return True

    # ------------------------------------------------------------------ cron
    @api.model
    def _cron_nffcd_legal_daily(self, today=None):
        today = today or fields.Date.context_today(self)
        self.sudo()._nffcd_legal_refer_funding(today)
        self.sudo()._nffcd_legal_auto_terminate_funding(today)
        Violation = self.sudo()
        # Grace ended → «انتهت المهلة».
        for violation in Violation.search([("state", "=", "warned"), ("grace_end", "<", today)]):
            violation.state = "expired"
            violation.message_post(body=_(
                "انتهت مهلة الإنذار. الخطوة التالية: اكتب «التوصية» واضغط «طلب فسخ»، أو «تمت التسوية»."))
        # Funding arrears fully paid → close automatically.
        for violation in Violation.search([("state", "in", ("new", "warned", "expired")),
                                           ("source", "=", "funding"), ("funding_contract_id", "!=", False)]):
            contract = violation.funding_contract_id
            if contract.state in ("active", "closed") and contract.currency_id.is_zero(contract.overdue_amount):
                violation.state = "closed"
                violation.activity_unlink(["mail.mail_activity_data_todo"])
                violation.message_post(body=_("سددت الجمعية كل المتأخرات، فأُغلق الملف تلقائياً."))
        return True

    @api.model
    def _nffcd_legal_refer_funding(self, today):
        """Open one violation file per active funding contract with an instalment late > N days."""
        Line = self.env["nffcd.funding.line"].sudo()
        created = self.browse()
        for company in self.env["res.company"].sudo().search([("nffcd_legal_referral_days", ">", 0)]):
            limit = today - timedelta(days=company.nffcd_legal_referral_days)
            lines = Line.search([
                ("company_id", "=", company.id), ("contract_id.state", "=", "active"),
                ("rescheduled", "=", False), ("invoice_id", "!=", False), ("date", "<", limit),
            ])
            lines = lines.filtered(lambda l: l.invoice_id.state == "posted"
                                   and not l.currency_id.is_zero(l.invoice_id.amount_residual))
            for contract in lines.contract_id:
                # programme contracts follow their own rule: automatic termination after N months
                if contract.nffcd_legal_open_violation_id or contract._termination_months():
                    continue
                late = lines.filtered(lambda l: l.contract_id == contract)
                days = (today - min(late.mapped("date"))).days
                created |= self.sudo().with_company(company).create({
                    "funding_contract_id": contract.id,
                    "date": today,
                    "description": _(
                        "إحالة تلقائية: %(count)s قسط متأخر، أقدمها متأخر %(days)s يوم (الحد %(limit)s يوم).",
                        count=len(late), days=days, limit=company.nffcd_legal_referral_days),
                })
        return created

    @api.model
    def _nffcd_legal_auto_terminate_funding(self, today):
        """Programme rule: an instalment late more than N months → the contract is terminated
        automatically (the contract itself says so). One legal file records it; the remaining
        principal is billed by `_nffcd_legal_terminate`. A file already waiting for approval is left alone."""
        Line = self.env["nffcd.funding.line"].sudo()
        lines = Line.search([
            ("contract_id.state", "=", "active"), ("rescheduled", "=", False),
            ("invoice_id.state", "=", "posted"), ("date", "<", today),
        ]).filtered(lambda l: not l.currency_id.is_zero(l.invoice_id.amount_residual))
        done = self.browse()
        for contract in lines.contract_id.filtered(lambda c: c._termination_months()):
            oldest = min(lines.filtered(lambda l: l.contract_id == contract).mapped("date"))
            if not contract._is_default_due(oldest, today):
                continue
            violation = contract.nffcd_legal_open_violation_id
            if violation.state == "pending":
                continue
            months = contract._termination_months()
            note = _("فسخ تلقائي حسب شروط البرنامج: قسط مستحق %(date)s متأخر أكثر من %(months)s شهور.",
                     date=oldest, months=months)
            if not violation:
                violation = self.sudo().with_company(contract.company_id).create({
                    "funding_contract_id": contract.id, "date": today, "description": note,
                })
            violation.write({"state": "terminated", "decision_date": today})
            violation.activity_unlink(["mail.mail_activity_data_todo"])
            violation.message_post(body=note)
            contract._nffcd_legal_terminate(violation, automatic=True)
            done |= violation
        return done


class NffcdLegalWarning(models.Model):
    _name = "nffcd.legal.warning"
    _description = "إنذار قانوني"
    _order = "date, id"

    violation_id = fields.Many2one("nffcd.legal.violation", string="ملف المخالفة", required=True,
                                   ondelete="cascade", index=True)
    company_id = fields.Many2one(related="violation_id.company_id", store=True)
    partner_id = fields.Many2one(related="violation_id.partner_id", store=True, string="الطرف")
    date = fields.Date(string="تاريخ الإنذار", required=True, default=fields.Date.context_today)
    grace_end = fields.Date(string="نهاية المهلة", required=True)
    note = fields.Char(string="ملاحظات")


class NffcdLegalViolationActions(models.Model):
    _inherit = "nffcd.legal.violation"

    @api.model
    def _nffcd_legal_new_action(self, purchase_order=None, partner=None):
        """Open a new violation form prefilled from a purchase order or a vendor."""
        context = {"default_source": "vendor"}
        if purchase_order:
            context.update({
                "default_purchase_order_id": purchase_order.id,
                "default_partner_id": purchase_order.partner_id.id,
                "default_company_id": purchase_order.company_id.id,
            })
        elif partner:
            context.update({"default_partner_id": partner.commercial_partner_id.id})
        return {
            "type": "ir.actions.act_window",
            "name": _("ملف مخالفة جديد"),
            "res_model": "nffcd.legal.violation",
            "view_mode": "form",
            "target": "current",
            "context": context,
        }
