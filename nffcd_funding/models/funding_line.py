from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

from .funding_contract import PAID_STATES

LINE_STATES = [
    ("upcoming", "قادم"),
    ("due", "مستحق"),
    ("late", "متأخر"),
    ("paid", "مسدد"),
    ("rescheduled", "أُعيد جدولته"),
]


class NffcdFundingLine(models.Model):
    _name = "nffcd.funding.line"
    _description = "قسط تمويل"
    _order = "contract_id, version, date, number, id"

    contract_id = fields.Many2one("nffcd.funding.contract", string="العقد", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="contract_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="contract_id.currency_id")
    partner_id = fields.Many2one(related="contract_id.partner_id", store=True, string="الجمعية")
    version = fields.Integer(string="إصدار الجدول", default=1, readonly=True)
    tranche_id = fields.Many2one("nffcd.funding.tranche", string="الدفعة", readonly=True, ondelete="set null",
                                 index=True, help="كل دفعة صرف قرض مستقل بجدول خاص بها.")
    number = fields.Integer(string="رقم القسط", readonly=True)
    date = fields.Date(string="تاريخ الاستحقاق", required=True, readonly=True)
    opening_balance = fields.Monetary(string="رصيد أول المدة", readonly=True)
    installment = fields.Monetary(string="القسط", readonly=True)
    principal = fields.Monetary(string="الأصل", readonly=True)
    interest = fields.Monetary(string="العائد", readonly=True)
    closing_balance = fields.Monetary(string="الرصيد بعد القسط", readonly=True)
    invoice_id = fields.Many2one("account.move", string="الفاتورة", readonly=True, copy=False, index=True)
    residual = fields.Monetary(related="invoice_id.amount_residual", string="المتبقي")
    rescheduled = fields.Boolean(string="أُعيد جدولته", readonly=True, copy=False, index=True)
    early_repayment_id = fields.Many2one("nffcd.funding.early.repayment", string="سداد معجل", readonly=True,
                                         copy=False, ondelete="set null")
    penalty_ids = fields.One2many("nffcd.funding.penalty", "line_id", string="الغرامات")
    state = fields.Selection(LINE_STATES, string="الحالة", compute="_compute_state")

    @api.depends("number", "contract_id.name")
    def _compute_display_name(self):
        for line in self:
            line.display_name = _("القسط %(no)s - %(contract)s", no=line.number, contract=line.contract_id.name or "")

    @api.depends("rescheduled", "invoice_id.payment_state", "invoice_id.state", "date")
    def _compute_state(self):
        today = fields.Date.context_today(self)
        for line in self:
            invoice = line.invoice_id
            if line.rescheduled:
                line.state = "rescheduled"
            elif invoice and invoice.payment_state in PAID_STATES:
                line.state = "paid"
            elif invoice and line.date < today:
                line.state = "late"
            elif invoice:
                line.state = "due"
            else:
                line.state = "upcoming"

    def _create_invoice(self):
        """Post one invoice: principal → loans account, interest → interest income.

        Already covered by the contract's Authority approval, so it is posted directly.
        """
        for line in self.filtered(lambda l: not l.invoice_id and not l.rescheduled):
            contract = line.contract_id
            loans, interest_account, _penalty = contract._nffcd_funding_accounts()
            label = _("القسط رقم %(no)s - %(contract)s", no=line.number, contract=contract.name)
            vals = contract._invoice_vals([
                (_("أصل %s", label), loans, line.principal),
                (_("عائد %s", label), interest_account, line.interest),
            ], line.date, label)
            move = self.env["account.move"].sudo().with_company(contract.company_id).create(vals)
            move.with_context(citadel_business_action=True)._post(soft=False)
            line.invoice_id = move
        return self.invoice_id

    def _penalty_amount(self, residual, days):
        contract = self.contract_id
        if contract.penalty_type == "daily_rate":
            return contract._round(residual * (contract.penalty_rate or 0.0) / 100.0 * days / 365.0)
        if contract.penalty_type == "monthly_rate":
            # programme rule: monthly % on the unpaid amount, per 30 days late
            return contract._round(residual * (contract.penalty_rate or 0.0) / 100.0 * days / 30.0)
        if contract.penalty_type == "percent_once":
            return contract._round(residual * (contract.penalty_rate or 0.0) / 100.0)
        return contract._round(contract.penalty_amount or 0.0)

    def _create_penalties(self, today=None):
        """Late penalty after the grace days.

        - annual % × days / monthly % × months: first invoice when the grace ends (counted from the due date),
          then every 30 days while the instalment stays unpaid.
        - one-off % or fixed amount: once per instalment.
        """
        today = today or fields.Date.context_today(self)
        created = self.env["nffcd.funding.penalty"]
        for line in self.filtered(lambda l: l.invoice_id.state == "posted" and not l.rescheduled):
            contract = line.contract_id
            residual = line.invoice_id.amount_residual
            if contract.currency_id.is_zero(residual) or (today - line.date).days <= contract.grace_days:
                continue
            done = line.penalty_ids.filtered(lambda p: p.invoice_id.state == "posted")
            if contract.penalty_type in ("daily_rate", "monthly_rate"):
                date_from = max(done.mapped("date_to")) if done else line.date
                if done and (today - date_from).days < 30:
                    continue
            elif done:
                continue
            else:
                date_from = line.date
            days = (today - date_from).days
            amount = line._penalty_amount(residual, days)
            if contract.currency_id.is_zero(amount):
                continue
            created |= self.env["nffcd.funding.penalty"].sudo().create({
                "line_id": line.id, "date_from": date_from, "date_to": today,
                "days": days, "base_amount": residual, "amount": amount,
            })
        created = created.sudo()
        created._create_invoice()
        return created.with_env(self.env)


class NffcdFundingPenalty(models.Model):
    _name = "nffcd.funding.penalty"
    _description = "غرامة تأخير تمويل"
    _order = "date_to desc, id desc"

    line_id = fields.Many2one("nffcd.funding.line", string="القسط", required=True, ondelete="cascade", index=True)
    contract_id = fields.Many2one(related="line_id.contract_id", store=True, index=True, string="العقد")
    company_id = fields.Many2one(related="line_id.company_id", store=True)
    currency_id = fields.Many2one(related="line_id.currency_id")
    partner_id = fields.Many2one(related="line_id.partner_id", store=True, string="الجمعية")
    date_from = fields.Date(string="من", required=True)
    date_to = fields.Date(string="إلى", required=True)
    days = fields.Integer(string="أيام التأخير")
    base_amount = fields.Monetary(string="المبلغ المتأخر")
    amount = fields.Monetary(string="الغرامة")
    invoice_id = fields.Many2one("account.move", string="الفاتورة", readonly=True, copy=False)
    payment_state = fields.Selection(related="invoice_id.payment_state", string="السداد")

    def _create_invoice(self):
        for penalty in self.filtered(lambda p: not p.invoice_id):
            contract = penalty.contract_id
            _loans, _interest, penalty_account = contract._nffcd_funding_accounts()
            label = _("غرامة تأخير القسط رقم %(no)s - %(contract)s (%(days)s يوم)",
                      no=penalty.line_id.number, contract=contract.name, days=penalty.days)
            vals = contract._invoice_vals([(label, penalty_account, penalty.amount)], penalty.date_to, label)
            move = self.env["account.move"].sudo().with_company(contract.company_id).create(vals)
            move.with_context(citadel_business_action=True)._post(soft=False)
            penalty.invoice_id = move


TRANCHE_STATES = [
    ("planned", "لم تُصرف"),
    ("waiting", "بانتظار ترحيل الدفعة"),
    ("paid", "تم الصرف"),
]


class NffcdFundingTranche(models.Model):
    _name = "nffcd.funding.tranche"
    _description = "دفعة صرف تمويل"
    _order = "contract_id, date, id"

    contract_id = fields.Many2one("nffcd.funding.contract", string="العقد", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="contract_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="contract_id.currency_id")
    partner_id = fields.Many2one(related="contract_id.partner_id", store=True, string="الجمعية")
    date = fields.Date(string="التاريخ المخطط", required=True, default=fields.Date.context_today)
    amount = fields.Monetary(string="المبلغ", required=True)
    payment_id = fields.Many2one("account.payment", string="الدفعة", readonly=True, copy=False)
    state = fields.Selection(TRANCHE_STATES, string="الحالة", compute="_compute_state", store=True)
    cheque_date = fields.Date(string="تاريخ الشيك", related="payment_id.date")
    spent_date = fields.Date(string="الجمعية صرفت للمستفيدين", copy=False,
                             help="اليوم اللي الجمعية صرفت فيه التمويل للمستفيدين (مهلة البرنامج من تاريخ الشيك).")
    lists_date = fields.Date(string="استلام كشوف التنفيذ", copy=False,
                             help="اليوم اللي استلمنا فيه كشوف التنفيذ بأسماء المستفيدين (مهلة البرنامج من تاريخ الشيك).")

    _amount_positive = models.Constraint("CHECK(amount > 0)", "مبلغ دفعة الصرف لازم يكون أكبر من صفر.")

    @api.depends("contract_id.tranche_ids", "date")
    def _compute_display_name(self):
        for tranche in self:
            ordered = tranche.contract_id.tranche_ids.sorted(lambda t: (t.date or fields.Date.today(), t.id))
            index = list(ordered).index(tranche) + 1 if tranche in ordered else 1
            tranche.display_name = _("الدفعة %s", index)

    @api.depends("payment_id.state")
    def _compute_state(self):
        for tranche in self:
            state = tranche.payment_id.state
            if not tranche.payment_id or state in ("canceled", "rejected"):
                tranche.state = "planned"
            elif state == "draft":
                tranche.state = "waiting"
            else:
                tranche.state = "paid"

    def write(self, vals):
        if {"amount", "date"} & set(vals) and self.contract_id.filtered(lambda c: c.state != "draft") \
                and not self.env.context.get("nffcd_funding_internal"):
            raise UserError(_("المشكلة: دفعات الصرف تُعدّل في المسودة فقط.\nالحل: لا تعديل بعد إرسال العقد للاعتماد."))
        return super().write(vals)

    def action_mark_spent(self):
        """«الجمعية صرفت»: closes the 45-day deadline alert of this cheque."""
        self.filtered(lambda t: t.state == "paid" and not t.spent_date).write(
            {"spent_date": fields.Date.context_today(self)})
        self.contract_id._nffcd_refresh_alerts()
        return True

    def action_mark_lists(self):
        """«استلمنا الكشوف»: closes the execution-lists deadline alert of this cheque."""
        self.filtered(lambda t: t.state == "paid" and not t.lists_date).write(
            {"lists_date": fields.Date.context_today(self)})
        self.contract_id._nffcd_refresh_alerts()
        return True

    def action_disburse(self):
        """Create (or reopen) the draft outbound payment: Dr loans account / Cr bank.

        The accountant posts it; the standard «دفعة» Authority policy applies there.
        """
        self.ensure_one()
        contract = self.contract_id
        if contract.state != "active":
            raise UserError(_("المشكلة: الصرف يتم بعد اعتماد العقد.\nالحل: انتظر اعتماد العقد."))
        if self.state == "planned":
            loans = contract._nffcd_disburse_account()
            payment = self.env["account.payment"].with_company(contract.company_id).create({
                "payment_type": "outbound",
                "partner_type": "customer",
                "partner_id": contract.partner_id.id,
                "amount": self.amount,
                "currency_id": contract.currency_id.id,
                "date": fields.Date.context_today(self),
                "journal_id": contract.company_id._nffcd_funding_bank_journal().id,
                "memo": _("صرف دفعة تمويل - %s", contract.name),
                "nffcd_funding_tranche_id": self.id,
            })
            payment.destination_account_id = loans
            self.payment_id = payment
            contract._reissue_tranche_schedule(self, payment.date)
            contract.message_post(body=_("أُنشئت دفعة صرف %(amount)s بانتظار ترحيل المحاسب.",
                                         amount="{:,.2f}".format(self.amount)))
        return {
            "type": "ir.actions.act_window",
            "name": _("دفعة صرف"),
            "res_model": "account.payment",
            "res_id": self.payment_id.id,
            "view_mode": "form",
            "target": "current",
        }


class AccountPayment(models.Model):
    _inherit = "account.payment"

    nffcd_funding_tranche_id = fields.Many2one("nffcd.funding.tranche", string="دفعة صرف تمويل",
                                               readonly=True, copy=False, index=True)

    @api.depends("nffcd_funding_tranche_id")
    def _compute_destination_account_id(self):
        super()._compute_destination_account_id()
        for payment in self.filtered("nffcd_funding_tranche_id"):
            payment.destination_account_id = payment.nffcd_funding_tranche_id.contract_id._nffcd_disburse_account()
