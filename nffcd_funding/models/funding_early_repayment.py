"""Early repayment «سداد معجل» (P4a-2 step 6, customer procedure + regulation art. 60).

The association pays the remaining principal of the disbursed tranches now; the
future interest of those instalments is waived and a fee (programme
``early_repayment_rate``, default 5 %) on that principal is charged. Approval:
Authority type ``funding_early`` (default «مدير التمويل» → «المدير التنفيذي»).
On the last approval: the unbilled lines become history («اتسدد معجل»), one new
line is written for the principal and one invoice is posted
(Cr loans = principal, Cr activity income = fee). Arrears already invoiced stay
due as they are. Undisbursed tranches keep their own schedule.
"""

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

STATES = [
    ("draft", "مسودة"),
    ("pending", "عند المدير التنفيذي"),
    ("done", "تم السداد المعجل"),
    ("cancel", "ملغي"),
]


class NffcdFundingEarlyRepayment(models.Model):
    _name = "nffcd.funding.early.repayment"
    _description = "سداد معجل لتمويل"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "date desc, id desc"

    _citadel_guard_fields = {"contract_id", "date"}
    _citadel_auto_execute = True

    name = fields.Char(compute="_compute_name")
    contract_id = fields.Many2one("nffcd.funding.contract", string="العقد", required=True, ondelete="cascade",
                                  index=True, domain="[('state', '=', 'active')]")
    company_id = fields.Many2one(related="contract_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="contract_id.currency_id")
    partner_id = fields.Many2one(related="contract_id.partner_id", store=True, string="الجمعية")
    date = fields.Date(string="تاريخ السداد", required=True, default=fields.Date.context_today,
                       help="تاريخ فاتورة السداد المعجل.")
    reason = fields.Text(string="ملاحظات")
    state = fields.Selection(STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False)

    fee_rate = fields.Float(string="نسبة الرسم %", compute="_compute_amounts", digits=(16, 4))
    remaining_principal = fields.Monetary(string="باقي الأصل", compute="_compute_amounts")
    fee_amount = fields.Monetary(string="رسم السداد المعجل", compute="_compute_amounts")
    waived_interest = fields.Monetary(string="العائد المُعفى", compute="_compute_amounts",
                                      help="عائد الأقساط اللي لسه ماجتش، بيتشال عن الجمعية.")
    overdue_amount = fields.Monetary(string="متأخرات لسه عليها", compute="_compute_amounts",
                                     help="أقساط اتفوترت ولسه ماتدفعتش؛ بتتدفع زي ما هي.")
    total_amount = fields.Monetary(string="المطلوب من الجمعية", compute="_compute_amounts")
    applied_values = fields.Json(readonly=True, copy=False)
    applied_waived_interest = fields.Monetary(string="العائد المُعفى (المعتمد)", readonly=True, copy=False,
                                              help="اتحسب وقت الاعتماد (لتقرير الفوائد المعفاة).")
    invoice_id = fields.Many2one("account.move", string="فاتورة السداد المعجل", readonly=True, copy=False)
    line_id = fields.Many2one("nffcd.funding.line", string="قسط السداد المعجل", readonly=True, copy=False)

    def _compute_name(self):
        for record in self:
            record.name = _("سداد معجل %s", record.contract_id.name or "")

    def _target_lines(self):
        """Unbilled instalments of disbursed tranches: paid now, their interest waived."""
        self.ensure_one()
        return self.contract_id.line_ids.filtered(
            lambda l: not l.invoice_id and not l.rescheduled
            and (not l.tranche_id or l.tranche_id.state != "planned"))

    @api.depends("contract_id", "state", "applied_values")
    def _compute_amounts(self):
        for record in self:
            if record.state == "done" and record.applied_values:
                record.update(record.applied_values)  # frozen at approval
                continue
            contract = record.contract_id
            terms = contract._terms() if contract else False
            lines = record._target_lines() if contract else self.env["nffcd.funding.line"]
            rate = terms.early_repayment_rate if terms else 0.0
            principal = sum(lines.mapped("principal"))
            fee = contract._round(principal * rate / 100.0) if contract else 0.0
            overdue = sum(contract._invoices().mapped("amount_residual")) if contract else 0.0
            record.update({
                "fee_rate": rate,
                "remaining_principal": principal,
                "fee_amount": fee,
                "waived_interest": sum(lines.mapped("interest")),
                "overdue_amount": overdue,
                "total_amount": principal + fee + overdue,
            })

    def write(self, vals):
        if {"contract_id", "date"} & set(vals) and self.filtered(lambda r: r.state != "draft") \
                and not self.env.context.get("nffcd_funding_internal"):
            raise UserError(_("المشكلة: لا يمكن تعديل السداد المعجل بعد إرساله للاعتماد.\n"
                              "الحل: اضغط «رجوع للمسودة» بعد قرار المعتمد، أو ألغِه وابدأ من جديد."))
        return super().write(vals)

    def action_open_guide(self):
        return self.env["nffcd.funding.contract"]._nffcd_open_guide("doc_funding_early")

    # ------------------------------------------------------------------ approval
    def _citadel_authority_document_type(self):
        return "funding_early"

    def _citadel_authority_amount(self):
        return self.remaining_principal

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({"contract_id": self.contract_id.id, "date": fields.Date.to_string(self.date)})
        return values

    def _check_can_repay(self):
        self.ensure_one()
        contract = self.contract_id
        if contract.state != "active":
            raise UserError(_("المشكلة: العقد مش ساري.\nالحل: السداد المعجل للعقود السارية بس."))
        if not contract._terms():
            raise UserError(_("المشكلة: العقد ده قديم ومش على برنامج تمويل، فمفيش نسبة رسم محفوظة له.\n"
                              "الحل: سجّل السداد بـ«تسجيل سداد» أو اعمل «إعادة جدولة»."))
        if not self._target_lines():
            raise UserError(_("المشكلة: مفيش أقساط جاية على دفعات اتصرفت.\n"
                              "الحل: مفيش حاجة تتسدد معجل؛ لو فيه متأخرات استخدم «تسجيل سداد»."))

    def action_submit(self):
        for record in self.filtered(lambda r: r.state == "draft"):
            record._check_can_repay()
            other = record.contract_id.early_repayment_ids.filtered(
                lambda r: r != record and r.state == "pending")
            if other:
                raise UserError(_("المشكلة: فيه سداد معجل تاني للعقد ده عند الاعتماد.\nالحل: استنى قراره."))
            if not record._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._nffcd_funding_default_policy("funding_early", record.company_id)
            record._citadel_authority_start(require_policy=True)
            record.with_context(nffcd_funding_internal=True).state = "pending"
        return True

    def _citadel_authority_on_final_approval(self):
        for record in self.filtered(lambda r: r.state == "pending"):
            record._apply()
            record._citadel_authority_complete()
        return True

    def action_back_to_draft(self):
        for record in self.filtered(lambda r: r.state == "pending"):
            if record.citadel_authority_state == "pending":
                raise UserError(_("المشكلة: الطلب لسه عند الاعتماد.\nالحل: استنى قرار المعتمد."))
            record._citadel_authority_cancel_open()
            record.with_context(nffcd_funding_internal=True).state = "draft"
        return True

    def action_cancel(self):
        for record in self.filtered(lambda r: r.state in ("draft", "pending")):
            record._citadel_authority_cancel_open()
            record.with_context(nffcd_funding_internal=True).state = "cancel"
        return True

    def _apply(self):
        self.ensure_one()
        self._check_can_repay()
        contract = self.contract_id
        lines = self._target_lines()
        applied = {name: self[name] for name in (
            "fee_rate", "remaining_principal", "fee_amount", "waived_interest", "overdue_amount", "total_amount")}
        principal, fee = self.remaining_principal, self.fee_amount
        loans, income, _penalty = contract._nffcd_funding_accounts()
        label = _("سداد معجل - %s", contract.name)
        vals = contract._invoice_vals([
            (_("أصل %s", label), loans, principal),
            (_("رسم سداد معجل %(rate)s%% - %(contract)s", rate="{:g}".format(self.fee_rate), contract=contract.name),
             income, fee),
        ], self.date, label)
        move = self.env["account.move"].sudo().with_company(contract.company_id).create(vals)
        move.with_context(citadel_business_action=True)._post(soft=False)
        lines.write({"rescheduled": True})
        number = max(contract.all_line_ids.mapped("number") or [0]) + 1
        new_line = self.env["nffcd.funding.line"].sudo().create({
            "contract_id": contract.id, "version": contract.schedule_version, "number": number,
            "date": self.date, "opening_balance": principal, "installment": principal, "principal": principal,
            "interest": 0.0, "closing_balance": 0.0, "invoice_id": move.id, "early_repayment_id": self.id,
        })
        # Guarantee cheques of the paid-early instalments still in the vault go back to the association.
        self.env["nffcd.funding.cheque"].sudo().search([
            ("line_id", "in", lines.ids), ("state", "=", "vault")]).unlink()
        self.with_context(nffcd_funding_internal=True).write({
            "state": "done", "invoice_id": move.id, "line_id": new_line.id,
            "applied_values": applied, "applied_waived_interest": applied["waived_interest"]})
        contract.message_post(body=_(
            "اتعمد السداد المعجل: باقي الأصل %(principal)s + رسم %(fee)s (%(rate)s%%)، "
            "والعائد المُعفى %(waived)s. الفاتورة %(invoice)s مستنية «تسجيل سداد».",
            principal="{:,.2f}".format(principal), fee="{:,.2f}".format(fee),
            rate="{:g}".format(self.fee_rate), waived="{:,.2f}".format(self.waived_interest),
            invoice=move.name))
        return True
