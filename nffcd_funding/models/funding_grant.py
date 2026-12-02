"""Association grant «منحة الجمعية» (P4a-2 Phase B step 1, customer procedure p.7).

A programme contract that is fully repaid («مغلق») earns a grant of ``terms.grant_rate`` %
(default 1 %) of the amount actually disbursed. The Higher Committee approves it (Authority
``funding_grant``: funding manager → Higher Committee); then a draft outbound payment
Dr «م.نشاط - منح جمعيات» (5140) / Cr bank is prepared for finance to issue the cheque.

No grant (automatic «عدم الصرف», plain reason) when:
 - the contract was breached (terminated, or — with nffcd_legal — a termination file), or
 - an instalment was paid ``terms.grant_late_months`` months late (default 2) more than
   ``terms.grant_late_times`` times (default 2), or
 - judicial action was taken (first-instance judgment, or a legal file in court).
Every number comes from the contract's frozen programme copy (``contract._terms()``).
"""

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .funding_contract import PAID_STATES

GRANT_STATES = [
    ("draft", "مسودة"),
    ("pending", "عند اللجنة العليا"),
    ("approved", "معتمدة - الشيك عند المالية"),
    ("paid", "اتصرفت"),
    ("refused", "غير مستحقة"),
    ("cancel", "ملغية"),
]


class NffcdFundingContractGrant(models.Model):
    _inherit = "nffcd.funding.contract"

    grant_ids = fields.One2many("nffcd.funding.grant", "contract_id", string="منحة الجمعية", copy=False)
    grant_count = fields.Integer(compute="_compute_grant_count")

    @api.depends("grant_ids")
    def _compute_grant_count(self):
        for contract in self:
            contract.grant_count = len(contract.grant_ids)

    # ------------------------------------------------------------------ rules
    def _nffcd_late_times(self, months):
        """How many instalments were (or still are) paid ``months`` months or more after their due date."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        count = 0
        for line in self.all_line_ids.filtered(lambda l: l.invoice_id and not l.rescheduled):
            invoice = line.invoice_id
            end = today
            if invoice.payment_state in PAID_STATES:
                receivable = invoice.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")
                dates = receivable.matched_credit_ids.mapped("max_date")
                end = max(dates) if dates else line.date
            if end >= line.date + relativedelta(months=months):
                count += 1
        return count

    def _nffcd_grant_breach(self):
        """Plain reason when the contract was breached, else False (nffcd_legal adds its files)."""
        self.ensure_one()
        if self.state == "terminated":
            return _("العقد اتفسخ لمخالفة شروطه.")
        return False

    def _nffcd_grant_litigation(self):
        """Plain reason when judicial action was taken against the association, else False."""
        self.ensure_one()
        if self.judgment_date or self.provision_reason == "judgment":
            return _("فيه حكم قضائي على الجمعية في العقد ده.")
        if self.bad_debt_ids.filtered(lambda r: r.state == "done"):
            return _("العقد اتعمله تسوية أو إعدام دين.")
        return False

    def _nffcd_grant_refusal(self):
        """Plain reason why this contract earns no grant, else False."""
        self.ensure_one()
        terms = self._terms()
        reason = self._nffcd_grant_breach() or self._nffcd_grant_litigation()
        if reason:
            return reason
        times = self._nffcd_late_times(terms.grant_late_months)
        if times > terms.grant_late_times:
            return _("الجمعية اتأخرت %(months)s شهر أو أكتر في %(times)s أقساط (المسموح %(allowed)s مرات بس).",
                     months=terms.grant_late_months, times=times, allowed=terms.grant_late_times)
        return False

    # ------------------------------------------------------------------ buttons
    def action_grant(self):
        """«منحة الجمعية»: open the contract's grant card (one per contract)."""
        self.ensure_one()
        if self.state != "closed" or not self.terms_id:
            raise UserError(_("المشكلة: المنحة بتتصرف بعد ما العقد يخلص ويتسدد بالكامل.\n"
                              "الحل: استنى لحد ما حالة العقد تبقى «مغلق»."))
        if not self.terms_id.grant_rate:
            raise UserError(_("المشكلة: البرنامج ده مالوش منحة (النسبة صفر).\nالحل: مفيش حاجة تتعمل."))
        record = self.grant_ids.filtered(lambda g: g.state != "cancel")[:1] \
            or self.env["nffcd.funding.grant"].create({"contract_id": self.id})
        return {
            "type": "ir.actions.act_window",
            "name": _("منحة الجمعية"),
            "res_model": "nffcd.funding.grant",
            "res_id": record.id,
            "view_mode": "form",
            "target": "current",
        }


class NffcdFundingGrant(models.Model):
    _name = "nffcd.funding.grant"
    _description = "منحة جمعية ملتزمة"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "date desc, id desc"

    _citadel_guard_fields = {"contract_id", "date"}
    _citadel_auto_execute = True

    name = fields.Char(compute="_compute_name")
    contract_id = fields.Many2one("nffcd.funding.contract", string="العقد", required=True, ondelete="cascade",
                                  index=True)
    company_id = fields.Many2one(related="contract_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="contract_id.currency_id")
    partner_id = fields.Many2one(related="contract_id.partner_id", store=True, string="الجمعية")
    contract_date = fields.Date(related="contract_id.date", string="تاريخ العقد")
    contract_amount = fields.Monetary(string="المبلغ المصروف للجمعية", compute="_compute_amount", store=True)
    rate = fields.Float(string="نسبة المنحة %", compute="_compute_amount", store=True)
    amount = fields.Monetary(string="مبلغ المنحة", compute="_compute_amount", store=True, tracking=True)
    date = fields.Date(string="التاريخ", required=True, default=fields.Date.context_today)
    refusal_reason = fields.Char(string="سبب عدم الاستحقاق", compute="_compute_refusal_reason")
    refused_reason = fields.Char(string="سبب عدم الصرف", readonly=True, copy=False)
    note = fields.Text(string="ملاحظات")
    state = fields.Selection(GRANT_STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False)
    payment_id = fields.Many2one("account.payment", string="دفعة شيك المنحة", readonly=True, copy=False)

    @api.depends("contract_id.name")
    def _compute_name(self):
        for record in self:
            record.name = _("منحة %s", record.contract_id.name or "")

    @api.depends("contract_id")
    def _compute_amount(self):
        for record in self:
            contract = record.contract_id
            terms = contract._terms() if contract else False
            base = contract.disbursed_amount if contract else 0.0
            rate = terms.grant_rate if terms else 0.0
            record.contract_amount = base
            record.rate = rate
            record.amount = contract.currency_id.round(base * rate / 100.0) if contract else 0.0

    @api.depends("contract_id", "state")
    def _compute_refusal_reason(self):
        for record in self:
            reason = False
            if record.state == "draft" and record.contract_id:
                reason = record.contract_id._nffcd_grant_refusal()
            record.refusal_reason = reason or record.refused_reason

    def write(self, vals):
        if {"contract_id", "date"} & set(vals) and self.filtered(lambda r: r.state != "draft") \
                and not self.env.context.get("nffcd_funding_internal"):
            raise UserError(_("المشكلة: لا يمكن التعديل بعد الإرسال للاعتماد.\n"
                              "الحل: اضغط «رجوع للمسودة» بعد قرار اللجنة، أو ألغِها."))
        return super().write(vals)

    def action_open_guide(self):
        return self.env["nffcd.funding.contract"]._nffcd_open_guide("doc_funding_grant")

    # ------------------------------------------------------------------ approval
    def _citadel_authority_document_type(self):
        return "funding_grant"

    def _citadel_authority_amount(self):
        return self.amount

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({"contract_id": self.contract_id.id, "amount": self.amount,
                       "date": fields.Date.to_string(self.date)})
        return values

    def _check_can_submit(self):
        self.ensure_one()
        contract = self.contract_id
        if contract.state != "closed" or not contract.terms_id:
            raise UserError(_("المشكلة: المنحة بتتصرف بعد ما العقد يخلص ويتسدد بالكامل.\n"
                              "الحل: استنى لحد ما حالة العقد تبقى «مغلق»."))
        if self.amount <= 0:
            raise UserError(_("المشكلة: مبلغ المنحة صفر (مفيش مبلغ اتصرف أو البرنامج مالوش منحة).\n"
                              "الحل: مفيش حاجة تتعمل؛ اضغط «إلغاء»."))
        other = contract.grant_ids.filtered(lambda g: g != self and g.state in ("pending", "approved", "paid"))
        if other:
            raise UserError(_("المشكلة: العقد ده ليه منحة تانية.\nالحل: افتح المنحة الموجودة من زرار «منحة» في العقد."))

    def action_submit(self):
        """Eligible → Higher Committee; not eligible → recorded «غير مستحقة» with the plain reason."""
        for record in self.filtered(lambda r: r.state == "draft"):
            record._check_can_submit()
            reason = record.contract_id._nffcd_grant_refusal()
            if reason:
                record.with_context(nffcd_funding_internal=True).write({"state": "refused", "refused_reason": reason})
                record.message_post(body=_("المنحة غير مستحقة: %s", reason))
                continue
            if not record._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._nffcd_funding_default_policy("funding_grant", record.company_id)
            record._citadel_authority_start(require_policy=True)
            record.with_context(nffcd_funding_internal=True).state = "pending"
        return True

    def _citadel_authority_on_final_approval(self):
        for record in self.filtered(lambda r: r.state == "pending"):
            record._create_payment()
            record._citadel_authority_complete()
        return True

    def action_back_to_draft(self):
        for record in self.filtered(lambda r: r.state == "pending"):
            if record.citadel_authority_state == "pending":
                raise UserError(_("المشكلة: المنحة لسه عند اللجنة العليا.\nالحل: استنى قرار اللجنة."))
            record._citadel_authority_cancel_open()
            record.with_context(nffcd_funding_internal=True).state = "draft"
        return True

    def action_cancel(self):
        for record in self.filtered(lambda r: r.state in ("draft", "pending", "refused")):
            record._citadel_authority_cancel_open()
            record.with_context(nffcd_funding_internal=True).state = "cancel"
        return True

    def action_view_payment(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("دفعة شيك المنحة"),
            "res_model": "account.payment",
            "res_id": self.payment_id.id,
            "view_mode": "form",
            "target": "current",
        }

    def _create_payment(self):
        """Draft outbound payment Dr grant expense / Cr bank; finance posts it and issues the cheque."""
        self.ensure_one()
        contract = self.contract_id
        company = contract.company_id
        payment = self.env["account.payment"].sudo().with_company(company).create({
            "payment_type": "outbound",
            "partner_type": "supplier",
            "partner_id": contract.partner_id.id,
            "amount": self.amount,
            "currency_id": contract.currency_id.id,
            "date": fields.Date.context_today(self),
            "journal_id": company._nffcd_funding_bank_journal().id,
            "memo": _("منحة جمعيات %(rate)s%% - %(contract)s", rate="{:g}".format(self.rate), contract=contract.name),
            "nffcd_funding_grant_id": self.id,
        })
        payment.destination_account_id = company._nffcd_funding_grant_account()
        self.with_context(nffcd_funding_internal=True).write({"payment_id": payment.id, "state": "approved"})
        self.message_post(body=_("اعتمدت اللجنة العليا المنحة؛ اتعملت دفعة شيك %s بانتظار ترحيل المالية.",
                                 contract.currency_id.format(self.amount)))


class AccountPaymentGrant(models.Model):
    _inherit = "account.payment"

    nffcd_funding_grant_id = fields.Many2one("nffcd.funding.grant", string="منحة جمعية", readonly=True,
                                             copy=False, index=True)

    @api.depends("nffcd_funding_grant_id")
    def _compute_destination_account_id(self):
        super()._compute_destination_account_id()
        for payment in self.filtered("nffcd_funding_grant_id"):
            payment.destination_account_id = payment.company_id._nffcd_funding_grant_account()

    def action_post(self):
        result = super().action_post()
        grants = self.filtered(lambda p: p.state != "draft").nffcd_funding_grant_id
        grants.filtered(lambda g: g.state == "approved").with_context(nffcd_funding_internal=True).write(
            {"state": "paid"})
        return result
