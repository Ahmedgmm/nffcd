"""Association funding contract «عقد تمويل».

Fixed annual rate, equal instalments on the reducing balance (annuity, paid in
arrears), first instalment date chosen by hand. Approval by Authority
(``funding_contract``). Tranches are standard outbound payments to the loans
account; a daily cron invoices each due instalment (principal → loans account,
interest → income) and late penalties.
"""

from dateutil.relativedelta import relativedelta

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .res_company import PENALTY_TYPES

FREQUENCIES = [
    ("monthly", "شهري"),
    ("quarterly", "ربع سنوي"),
    ("semiannual", "نصف سنوي"),
    ("annual", "سنوي"),
]
FREQUENCY_MONTHS = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12}

STATES = [
    ("draft", "مسودة"),
    ("pending", "قيد الاعتماد"),
    ("active", "ساري"),
    ("closed", "مغلق"),
    ("cancel", "ملغي"),
]
PAID_STATES = ("paid", "in_payment", "reversed")


def annuity_schedule(principal, annual_rate, frequency, count, first_date, round_fn, start_no=1):
    """Equal instalments on the reducing balance, in arrears.

    Period rate r = annual % / 100 / periods per year; instalment = P·r / (1 − (1+r)^−n),
    or P / n when r = 0. Each line: interest = opening × r, principal = instalment − interest.
    Amounts are rounded with ``round_fn``; the last line takes the remaining balance so the
    closing balance is exactly zero.
    """
    if count <= 0:
        raise UserError(_("المشكلة: عدد الأقساط لازم يكون 1 أو أكثر.\nالحل: اكتب عدد الأقساط ثم اضغط «احتساب الأقساط»."))
    if principal <= 0:
        raise UserError(_("المشكلة: قيمة التمويل لازم تكون أكبر من صفر.\nالحل: اكتب قيمة التمويل ثم اضغط «احتساب الأقساط»."))
    months = FREQUENCY_MONTHS[frequency]
    rate = (annual_rate or 0.0) / 100.0 / (12 // months)
    if rate:
        installment = principal * rate / (1 - (1 + rate) ** -count)
    else:
        installment = principal / count
    installment = round_fn(installment)
    lines = []
    balance = round_fn(principal)
    for index in range(count):
        interest = round_fn(balance * rate)
        last = index == count - 1
        line_principal = balance if last else round_fn(installment - interest)
        if not last and line_principal > balance:
            line_principal = balance
        closing = round_fn(balance - line_principal)
        lines.append({
            "number": start_no + index,
            "date": first_date + relativedelta(months=months * index),
            "opening_balance": balance,
            "principal": line_principal,
            "interest": interest,
            "installment": round_fn(line_principal + interest),
            "closing_balance": closing,
        })
        balance = closing
    return installment, lines


class NffcdFundingContract(models.Model):
    _name = "nffcd.funding.contract"
    _description = "عقد تمويل جمعية"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    _citadel_guard_fields = {"partner_id", "amount", "rate", "frequency", "installment_count", "first_date"}
    _citadel_amount_fields = {"amount"}
    _citadel_auto_execute = True

    name = fields.Char(string="رقم العقد", default="جديد", readonly=True, copy=False, tracking=True)
    partner_id = fields.Many2one(
        "res.partner", string="الجمعية", required=True, tracking=True, check_company=True,
        domain="[('is_company', '=', True)]",
    )
    company_id = fields.Many2one("res.company", string="الجهة", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    user_id = fields.Many2one("res.users", string="المسؤول", default=lambda self: self.env.user, tracking=True)
    date = fields.Date(string="تاريخ العقد", required=True, default=fields.Date.context_today, tracking=True)
    amount = fields.Monetary(string="قيمة التمويل", required=True, tracking=True)
    rate = fields.Float(string="نسبة العائد السنوية %", digits=(16, 4), tracking=True,
                        help="ثابتة من يوم توقيع العقد، غير مرتبطة بأي سعر آخر.")
    frequency = fields.Selection(FREQUENCIES, string="دورية السداد", required=True, default="monthly", tracking=True)
    installment_count = fields.Integer(string="عدد الأقساط", required=True, default=12, tracking=True)
    first_date = fields.Date(string="تاريخ أول قسط", required=True, tracking=True,
                             default=lambda self: fields.Date.context_today(self) + relativedelta(months=1))
    penalty_type = fields.Selection(
        PENALTY_TYPES, string="طريقة غرامة التأخير", required=True,
        default=lambda self: self.env.company.nffcd_funding_penalty_type or "daily_rate")
    penalty_rate = fields.Float(string="نسبة الغرامة %",
                                default=lambda self: self.env.company.nffcd_funding_penalty_rate)
    penalty_amount = fields.Monetary(string="مبلغ الغرامة الثابت",
                                     default=lambda self: self.env.company.nffcd_funding_penalty_amount)
    grace_days = fields.Integer(string="أيام السماح", default=lambda self: self.env.company.nffcd_funding_grace_days)
    analytic_account_id = fields.Many2one("account.analytic.account", string="البرنامج / المشروع", check_company=True)
    note = fields.Html(string="ملاحظات")
    state = fields.Selection(STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False)

    schedule_version = fields.Integer(string="إصدار الجدول", default=1, copy=False, readonly=True)
    all_line_ids = fields.One2many("nffcd.funding.line", "contract_id", string="كل الأقساط", copy=False)
    line_ids = fields.One2many("nffcd.funding.line", "contract_id", string="الأقساط",
                               domain=[("rescheduled", "=", False)], copy=False)
    history_line_ids = fields.One2many("nffcd.funding.line", "contract_id", string="السجل",
                                       domain=[("rescheduled", "=", True)], copy=False)
    tranche_ids = fields.One2many("nffcd.funding.tranche", "contract_id", string="دفعات الصرف", copy=False)
    penalty_ids = fields.One2many("nffcd.funding.penalty", "contract_id", string="الغرامات", copy=False)
    reschedule_ids = fields.One2many("nffcd.funding.reschedule", "contract_id", string="إعادات الجدولة", copy=False)

    installment_amount = fields.Monetary(string="قيمة القسط", readonly=True, copy=False)
    total_interest = fields.Monetary(string="إجمالي العائد", compute="_compute_totals")
    total_amount = fields.Monetary(string="إجمالي المستحق على الجمعية", compute="_compute_totals")
    disbursed_amount = fields.Monetary(string="تم صرفه", compute="_compute_totals")
    paid_amount = fields.Monetary(string="تم سداده", compute="_compute_totals")
    due_amount = fields.Monetary(string="مستحق غير مسدد", compute="_compute_totals")
    overdue_amount = fields.Monetary(string="متأخرات", compute="_compute_totals")
    remaining_principal = fields.Monetary(string="باقي أصل التمويل", compute="_compute_totals")
    invoice_count = fields.Integer(compute="_compute_counts")
    payment_count = fields.Integer(compute="_compute_counts")
    reschedule_count = fields.Integer(compute="_compute_counts")
    next_tranche_id = fields.Many2one("nffcd.funding.tranche", compute="_compute_counts")

    _amount_positive = models.Constraint("CHECK(amount > 0)", "قيمة التمويل لازم تكون أكبر من صفر.")
    _count_positive = models.Constraint("CHECK(installment_count > 0)", "عدد الأقساط لازم يكون 1 أو أكثر.")

    # ------------------------------------------------------------------ computes
    def _invoices(self):
        return (self.all_line_ids.invoice_id | self.penalty_ids.invoice_id).filtered(lambda m: m.state == "posted")

    @api.depends("line_ids.installment", "line_ids.interest", "line_ids.principal", "line_ids.invoice_id",
                 "tranche_ids.state", "tranche_ids.amount", "penalty_ids.invoice_id")
    def _compute_totals(self):
        today = fields.Date.context_today(self)
        for contract in self:
            lines = contract.line_ids
            contract.total_interest = sum(lines.mapped("interest"))
            contract.total_amount = sum(lines.mapped("installment"))
            contract.disbursed_amount = sum(contract.tranche_ids.filtered(lambda t: t.state == "paid").mapped("amount"))
            invoices = contract._invoices()
            contract.due_amount = sum(invoices.mapped("amount_residual"))
            contract.overdue_amount = sum(invoices.filtered(
                lambda m: (m.invoice_date_due or m.invoice_date) < today).mapped("amount_residual"))
            contract.paid_amount = sum(invoices.mapped("amount_total")) - contract.due_amount
            contract.remaining_principal = sum(lines.filtered(lambda line: line.state != "paid").mapped("principal"))

    @api.depends("tranche_ids.state", "reschedule_ids")
    def _compute_counts(self):
        for contract in self:
            contract.invoice_count = len(contract._invoices())
            contract.payment_count = len(contract._payments())
            contract.reschedule_count = len(contract.reschedule_ids)
            contract.next_tranche_id = contract.tranche_ids.filtered(lambda t: t.state == "planned")[:1]

    def _payments(self):
        invoices = self._invoices()
        collected = invoices.matched_payment_ids | invoices.line_ids.matched_credit_ids.credit_move_id.move_id.origin_payment_id
        return (self.tranche_ids.payment_id | collected).filtered(lambda p: p.state not in ("draft", "canceled"))

    # ------------------------------------------------------------------ ORM
    @api.model_create_multi
    def create(self, vals_list):
        contracts = super().create(vals_list)
        for contract in contracts:
            if contract.name in (False, "جديد"):
                contract.name = self.env["ir.sequence"].with_company(contract.company_id).next_by_code(
                    "nffcd.funding.contract") or "/"
            contract.partner_id.sudo().nffcd_is_association = True
        return contracts

    def write(self, vals):
        locked = {"partner_id", "amount", "rate", "frequency", "installment_count", "first_date", "company_id"}
        if locked & set(vals) and not self.env.context.get("nffcd_funding_internal"):
            if self.filtered(lambda c: c.state != "draft"):
                raise UserError(_(
                    "المشكلة: لا يمكن تعديل بيانات عقد بعد إرساله للاعتماد.\n"
                    "الحل: لتغيير الأقساط بعد السريان استخدم زر «إعادة جدولة»."))
        result = super().write(vals)
        if "partner_id" in vals:
            self.partner_id.sudo().nffcd_is_association = True
        return result

    def unlink(self):
        if self.filtered(lambda c: c.state not in ("draft", "cancel")):
            raise UserError(_("المشكلة: لا يمكن حذف عقد بعد إرساله للاعتماد.\nالحل: استخدم «إلغاء» بدلاً من الحذف."))
        return super().unlink()

    @api.constrains("first_date", "date")
    def _check_dates(self):
        for contract in self:
            if contract.first_date and contract.date and contract.first_date < contract.date:
                raise ValidationError(_("المشكلة: تاريخ أول قسط قبل تاريخ العقد.\nالحل: اختر تاريخ أول قسط بعد تاريخ العقد."))

    @api.constrains("rate", "penalty_rate", "grace_days")
    def _check_rates(self):
        for contract in self:
            if contract.rate < 0 or contract.penalty_rate < 0 or contract.grace_days < 0:
                raise ValidationError(_("المشكلة: النسبة أو أيام السماح بالسالب.\nالحل: اكتب صفر أو رقماً موجباً."))

    # ------------------------------------------------------------------ schedule
    def _round(self, value):
        return self.currency_id.round(value)

    def _schedule_values(self, principal, rate, frequency, count, first_date, start_no=1):
        self.ensure_one()
        return annuity_schedule(principal, rate, frequency, count, first_date, self._round, start_no=start_no)

    def action_compute_schedule(self):
        for contract in self:
            if contract.state != "draft":
                raise UserError(_("المشكلة: الجدول يُحتسب في المسودة فقط.\nالحل: لتغيير الأقساط بعد السريان استخدم «إعادة جدولة»."))
            installment, lines = contract._schedule_values(
                contract.amount, contract.rate, contract.frequency, contract.installment_count, contract.first_date)
            contract.all_line_ids.unlink()
            contract.write({
                "installment_amount": installment,
                "all_line_ids": [Command.create({**values, "version": contract.schedule_version}) for values in lines],
            })
        return True

    # ------------------------------------------------------------------ approval
    def _citadel_authority_document_type(self):
        return "funding_contract"

    def _citadel_authority_amount(self):
        return self.amount

    def _citadel_authority_date(self):
        return self.date or fields.Date.context_today(self)

    def _citadel_authority_requester(self):
        return self.user_id or self.create_uid

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({
            "partner_id": self.partner_id.id,
            "rate": self.rate,
            "frequency": self.frequency,
            "count": self.installment_count,
            "first_date": fields.Date.to_string(self.first_date),
            "lines": [[line.date.isoformat(), line.principal, line.interest] for line in self.line_ids],
            "tranches": [[t.date.isoformat(), t.amount] for t in self.tranche_ids],
        })
        return values

    def _check_ready(self):
        self.ensure_one()
        if not self.line_ids:
            self.action_compute_schedule()
        if not self.tranche_ids:
            self.tranche_ids = [Command.create({"date": self.date, "amount": self.amount})]
        total = sum(self.tranche_ids.mapped("amount"))
        if self.currency_id.compare_amounts(total, self.amount):
            raise UserError(_(
                "المشكلة: مجموع دفعات الصرف (%(total)s) لا يساوي قيمة التمويل (%(amount)s).\n"
                "الحل: عدّل مبالغ الدفعات في تبويب «دفعات الصرف» أو احذفها كلها ليُنشئ النظام دفعة واحدة بقيمة العقد.",
                total=total, amount=self.amount))

    def action_submit(self):
        for contract in self:
            if contract.state != "draft":
                continue
            contract._check_ready()
            policy = contract._citadel_authority_matching_policy(create=False)[0]
            if not policy:
                self.env["citadel.authority.policy"]._nffcd_funding_default_policy("funding_contract", contract.company_id)
            contract._citadel_authority_start(require_policy=True)
            contract.with_context(nffcd_funding_internal=True).state = "pending"
        return True

    def _citadel_authority_on_final_approval(self):
        for contract in self.filtered(lambda c: c.state == "pending"):
            contract.with_context(nffcd_funding_internal=True).state = "active"
            contract._citadel_authority_complete()
            contract._nffcd_funding_accounts()
            contract.message_post(body=_("تم اعتماد العقد وأصبح ساريًا. الخطوة التالية: «صرف دفعة»."))
        return True

    def _nffcd_funding_accounts(self):
        return self.company_id._nffcd_funding_accounts()

    def action_back_to_draft(self):
        for contract in self:
            if contract.state != "pending" or contract.citadel_authority_state == "pending":
                raise UserError(_("المشكلة: العقد لا يزال قيد الاعتماد.\nالحل: انتظر قرار المعتمد، أو اطلب منه الرفض لتعديله."))
            contract._citadel_authority_cancel_open()
            contract.with_context(nffcd_funding_internal=True).state = "draft"
        return True

    def action_cancel(self):
        for contract in self:
            if contract.state == "active" and (contract._invoices() or contract.tranche_ids.filtered(lambda t: t.state != "planned")):
                raise UserError(_("المشكلة: العقد عليه صرف أو فواتير.\nالحل: لا يُلغى عقد بدأ تنفيذه؛ استخدم «إعادة جدولة» أو أغلقه بعد السداد."))
            contract._citadel_authority_cancel_open()
            contract.with_context(nffcd_funding_internal=True).state = "cancel"
        return True

    # ------------------------------------------------------------------ disbursement
    def action_disburse(self):
        self.ensure_one()
        if self.state != "active":
            raise UserError(_("المشكلة: الصرف يتم بعد اعتماد العقد.\nالحل: اضغط «إرسال للاعتماد» وانتظر الاعتماد."))
        tranche = self.next_tranche_id
        if not tranche:
            raise UserError(_("المشكلة: كل دفعات الصرف تم إنشاؤها.\nالحل: تابع الدفعات من زر «المدفوعات»."))
        return tranche.action_disburse()

    # ------------------------------------------------------------------ invoices
    def _invoice_vals(self, partner_lines, date, ref):
        self.ensure_one()
        return {
            "move_type": "out_invoice",
            "partner_id": self.partner_id.id,
            "company_id": self.company_id.id,
            "journal_id": self.company_id._nffcd_funding_journal().id,
            "invoice_date": date,
            "date": date,
            "invoice_date_due": date,
            "invoice_payment_term_id": False,
            "ref": ref,
            "invoice_origin": self.name,
            "invoice_line_ids": [Command.create({
                "name": name,
                "account_id": account.id,
                "quantity": 1,
                "price_unit": amount,
                "tax_ids": [Command.clear()],
                "analytic_distribution": {str(self.analytic_account_id.id): 100} if self.analytic_account_id else False,
            }) for name, account, amount in partner_lines if amount],
        }

    def _create_due_invoices(self, today=None):
        today = today or fields.Date.context_today(self)
        lines = self.env["nffcd.funding.line"].search([
            ("contract_id", "in", self.ids), ("contract_id.state", "=", "active"),
            ("rescheduled", "=", False), ("invoice_id", "=", False), ("date", "<=", today),
        ], order="date, number")
        for line in lines:
            line._create_invoice()
        return lines

    def action_register_payment(self):
        self.ensure_one()
        invoices = self._invoices().filtered(lambda m: m.amount_residual > 0)
        if not invoices:
            raise UserError(_("المشكلة: لا توجد أقساط أو غرامات مستحقة غير مسددة.\nالحل: لا حاجة للسداد الآن."))
        return invoices.action_register_payment()

    # ------------------------------------------------------------------ cron
    @api.model
    def _cron_nffcd_funding_daily(self):
        today = fields.Date.context_today(self)
        contracts = self.sudo().search([("state", "=", "active")])
        for contract in contracts:
            company_env = contract.with_company(contract.company_id).with_context(
                allowed_company_ids=contract.company_id.ids)
            company_env._create_due_invoices(today)
            company_env.line_ids._create_penalties(today)
        contracts._check_closed()
        self._nffcd_refresh_aging(today)
        return True

    def _check_closed(self):
        for contract in self.filtered(lambda c: c.state == "active"):
            lines = contract.line_ids
            if lines and all(line.state == "paid" for line in lines) and not contract.due_amount:
                contract.with_context(nffcd_funding_internal=True).state = "closed"
                contract.message_post(body=_("تم سداد كل الأقساط وأُغلق العقد."))

    # ------------------------------------------------------------------ buttons
    def action_reschedule(self):
        self.ensure_one()
        if self.state != "active":
            raise UserError(_("المشكلة: إعادة الجدولة للعقود السارية فقط."))
        open_one = self.reschedule_ids.filtered(lambda r: r.state in ("draft", "pending"))[:1]
        reschedule = open_one or self.env["nffcd.funding.reschedule"].create({"contract_id": self.id})
        return {
            "type": "ir.actions.act_window",
            "name": _("إعادة جدولة"),
            "res_model": "nffcd.funding.reschedule",
            "res_id": reschedule.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_view_invoices(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("account.action_move_out_invoice_type")
        action.update({"domain": [("id", "in", self._invoices().ids)], "context": {"create": False}})
        return action

    def action_view_payments(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("المدفوعات"),
            "res_model": "account.payment",
            "view_mode": "list,form",
            "domain": [("id", "in", self._payments().ids)],
            "context": {"create": False},
        }

    def action_view_reschedules(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("إعادات الجدولة"),
            "res_model": "nffcd.funding.reschedule",
            "view_mode": "list,form",
            "domain": [("contract_id", "=", self.id)],
            "context": {"default_contract_id": self.id, "create": False},
        }
