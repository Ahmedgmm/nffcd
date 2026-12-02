"""Association funding contract «عقد تمويل».

With a programme (P4a-2): every tranche is its own loan, schedule built from the
programme numbers by ``programme_schedule`` («إصدار الجدول»). Without a programme
(old contracts): fixed annual rate, equal instalments on the reducing balance
(annuity, paid in arrears), first instalment date chosen by hand. Approval by Authority
(``funding_contract``). Tranches are standard outbound payments to the loans
account; a daily cron invoices each due instalment (principal → loans account,
interest → income) and late penalties.
"""

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date, formatLang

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


def first_due_date(start, due_day_1, due_day_2=0):
    """First programme due day (e.g. the 1st or the 15th) on or after ``start``."""
    days = sorted({day for day in (due_day_1, due_day_2) if day})
    for day in days:
        candidate = start.replace(day=day)
        if candidate >= start:
            return candidate
    return (start + relativedelta(months=1)).replace(day=days[0])


def programme_schedule(amount, start, terms, round_fn, start_no=1):
    """One tranche = one loan, all numbers from the programme ``terms``.

    - Anchor = first due day (``due_day_1``/``due_day_2``) on or after ``start``.
    - Principal: ``principal_count`` equal instalments every ``principal_frequency``;
      the first one after max(grace months, one period) so nothing is due in the grace.
    - Interest: ``interest_count`` instalments every ``interest_frequency``;
      flat = on the original amount, reducing = on the principal still unpaid at the
      start of each period.
    Principal and interest on the same date share one line. Returns
    ``(first_installment, lines)`` like ``annuity_schedule``.
    """
    if amount <= 0:
        raise UserError(_("المشكلة: قيمة التمويل لازم تكون أكبر من صفر.\nالحل: اكتب قيمة التمويل ثم اضغط «إصدار الجدول»."))
    if terms.principal_count < 1 or terms.interest_count < 1:
        raise UserError(_("المشكلة: عدد الأقساط في البرنامج صفر.\nالحل: مدير التمويل يصحّح البرنامج «%s».", terms.name))
    anchor = first_due_date(start, terms.due_day_1, terms.due_day_2)
    p_months = FREQUENCY_MONTHS[terms.principal_frequency]
    i_months = FREQUENCY_MONTHS[terms.interest_frequency]
    first_principal = max(terms.grace_months or 0, p_months)
    part = round_fn(amount / terms.principal_count)
    principal_dates = {}
    for index in range(terms.principal_count):
        due = anchor + relativedelta(months=first_principal + p_months * index)
        last = index == terms.principal_count - 1
        principal_dates[due] = round_fn(amount - part * index) if last else part
    period_rate = (terms.rate or 0.0) / 100.0 * i_months / 12.0
    interest_dates = {}
    previous = anchor
    for index in range(terms.interest_count):
        due = anchor + relativedelta(months=i_months * (index + 1))
        if terms.interest_method == "reducing":
            base = amount - sum(value for day, value in principal_dates.items() if day <= previous)
        else:
            base = amount
        interest_dates[due] = round_fn(base * period_rate)
        previous = due
    balance = round_fn(amount)
    lines = []
    for number, due in enumerate(sorted(set(principal_dates) | set(interest_dates)), start=start_no):
        principal = principal_dates.get(due, 0.0)
        interest = interest_dates.get(due, 0.0)
        closing = round_fn(balance - principal)
        lines.append({
            "number": number,
            "date": due,
            "opening_balance": balance,
            "principal": principal,
            "interest": interest,
            "installment": round_fn(principal + interest),
            "closing_balance": closing,
        })
        balance = closing
    return (lines[0]["installment"] if lines else 0.0), lines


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
    default_days = fields.Integer(
        string="فسخ بعد تأخير (يوم)",
        help="صفر = إعداد الجهة. من البرنامج: لو أقدم قسط متأخر عدّى العدد ده من الأيام، العقد يتعلّم «متعثر».")
    programme_id = fields.Many2one(
        "nffcd.funding.programme", string="برنامج التمويل", tracking=True,
        domain="[('is_copy', '=', False), '|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        help="اختار البرنامج، وكل الأرقام (العائد، الأقساط، الغرامة) بتتملا لوحدها.")
    terms_id = fields.Many2one(
        "nffcd.funding.programme", string="شروط العقد المحفوظة", readonly=True, copy=False,
        help="نسخة من البرنامج اتحفظت وقت الإرسال للاعتماد؛ تعديل البرنامج بعد كده مش بيأثر على العقد ده.")
    schedule_preview = fields.Html(string="ملخص الجدول", compute="_compute_schedule_preview", sanitize=False)
    programme_summary = fields.Char(string="شروط البرنامج", compute="_compute_programme_summary")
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
    early_repayment_ids = fields.One2many("nffcd.funding.early.repayment", "contract_id", string="السداد المعجل",
                                          copy=False)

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
    early_repayment_count = fields.Integer(compute="_compute_counts")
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

    @api.depends("tranche_ids.state", "reschedule_ids", "early_repayment_ids")
    def _compute_counts(self):
        for contract in self:
            contract.early_repayment_count = len(contract.early_repayment_ids)
            contract.invoice_count = len(contract._invoices())
            contract.payment_count = len(contract._payments())
            contract.reschedule_count = len(contract.reschedule_ids)
            contract.next_tranche_id = contract.tranche_ids.filtered(lambda t: t.state == "planned")[:1]

    def _payments(self):
        invoices = self._invoices()
        collected = invoices.matched_payment_ids | invoices.line_ids.matched_credit_ids.credit_move_id.move_id.origin_payment_id
        return (self.tranche_ids.payment_id | collected).filtered(lambda p: p.state not in ("draft", "canceled"))

    @api.depends("programme_id", "terms_id")
    def _compute_programme_summary(self):
        frequencies = dict(FREQUENCIES)
        for contract in self:
            p = contract.terms_id or contract.programme_id
            contract.programme_summary = p and _(
                "عائد %(rate)s%% سنوياً — %(count)s قسط عائد %(freq)s — سماح %(grace)s شهور — "
                "غرامة %(fee)s%% شهرياً بعد %(days)s أيام — فسخ تلقائي بعد تأخير %(months)s شهور",
                rate=f"{p.rate:g}", count=p.interest_count, freq=frequencies.get(p.interest_frequency, ""),
                grace=p.grace_months, fee=f"{p.late_fee_rate:g}", days=p.late_fee_grace_days,
                months=p.termination_months) or False

    @api.onchange("programme_id")
    def _onchange_programme_id(self):
        if self.programme_id:
            self.update(self.programme_id._contract_values())

    @api.model
    def _with_programme_values(self, vals):
        """Fill the programme numbers unless the caller gave them explicitly."""
        if vals.get("programme_id"):
            programme = self.env["nffcd.funding.programme"].browse(vals["programme_id"])
            vals = {**programme._contract_values(), **vals}
        return vals

    @api.model
    def _nffcd_open_guide(self, article):
        """«دليل» button: open the system-guide article when the guide module is installed."""
        record = self.env.ref(f"nffcd_system_docs.{article}", raise_if_not_found=False)
        if not record:
            return {"type": "ir.actions.client", "tag": "display_notification", "params": {
                "message": _("الدليل مش متسطّب على النظام ده."), "type": "warning"}}
        return record.action_open_article()

    def action_open_guide(self):
        return self._nffcd_open_guide("doc_funding_programme")

    # ------------------------------------------------------------------ ORM
    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._with_programme_values(vals) for vals in vals_list]
        contracts = super().create(vals_list)
        for contract in contracts:
            if contract.name in (False, "جديد"):
                contract.name = self.env["ir.sequence"].with_company(contract.company_id).next_by_code(
                    "nffcd.funding.contract") or "/"
            contract.partner_id.sudo().nffcd_is_association = True
        return contracts

    def write(self, vals):
        locked = {"partner_id", "amount", "rate", "frequency", "installment_count", "first_date", "company_id",
                  "programme_id"}
        if locked & set(vals) and not self.env.context.get("nffcd_funding_internal"):
            if self.filtered(lambda c: c.state != "draft"):
                raise UserError(_(
                    "المشكلة: لا يمكن تعديل بيانات عقد بعد إرساله للاعتماد.\n"
                    "الحل: لتغيير الأقساط بعد السريان استخدم زر «إعادة جدولة»."))
        if "programme_id" in vals:
            vals = {**self._with_programme_values(vals), "terms_id": False}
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
            # With a programme the dates come from the schedule (field hidden), so no hand check.
            if not contract.programme_id and contract.first_date and contract.date \
                    and contract.first_date < contract.date:
                raise ValidationError(_("المشكلة: تاريخ أول قسط قبل تاريخ العقد.\nالحل: اختر تاريخ أول قسط بعد تاريخ العقد."))

    @api.constrains("rate", "penalty_rate", "grace_days", "default_days")
    def _check_rates(self):
        for contract in self:
            if min(contract.rate, contract.penalty_rate, contract.grace_days, contract.default_days) < 0:
                raise ValidationError(_("المشكلة: النسبة أو أيام السماح بالسالب.\nالحل: اكتب صفر أو رقماً موجباً."))

    # ------------------------------------------------------------------ schedule
    def _round(self, value):
        return self.currency_id.round(value)

    def _schedule_values(self, principal, rate, frequency, count, first_date, start_no=1):
        self.ensure_one()
        return annuity_schedule(principal, rate, frequency, count, first_date, self._round, start_no=start_no)

    def _terms(self):
        """The programme numbers this contract follows (frozen copy once sent for approval)."""
        self.ensure_one()
        return self.terms_id or self.programme_id

    def _termination_months(self):
        """Months late before automatic termination (programme rule); 0 = old day-based rule."""
        self.ensure_one()
        terms = self._terms()
        return terms.termination_months if terms else 0

    def _is_default_due(self, oldest_due, today):
        """True when the oldest unpaid instalment passed the termination / default limit.

        Programme contracts: more than N calendar months after the due date.
        Others: the old «N days» rule (contract, then company setting, then 60).
        """
        self.ensure_one()
        months = self._termination_months()
        if months:
            return today > oldest_due + relativedelta(months=months)
        limit = self.default_days or self.company_id.nffcd_funding_default_days or 60
        return (today - oldest_due).days >= limit

    def _tranche_plan(self):
        """(tranche, amount, date) used for the schedule; one virtual tranche when none is entered."""
        self.ensure_one()
        tranches = self.tranche_ids.sorted(lambda t: (t.date or self.date, t.id))
        if not tranches:
            return [(self.env["nffcd.funding.tranche"], self.amount, self.date or fields.Date.context_today(self))]
        return [(tranche, tranche.amount, tranche.date or self.date) for tranche in tranches]

    def _programme_lines(self):
        """Every tranche is its own loan with its own schedule (numbers from the programme)."""
        self.ensure_one()
        terms, lines, number = self._terms(), [], 1
        for tranche, amount, start in self._tranche_plan():
            _first, tranche_lines = programme_schedule(amount, start, terms, self._round, start_no=number)
            number += len(tranche_lines)
            lines += [{**values, "tranche_id": tranche.id} for values in tranche_lines]
        return lines

    @api.depends("programme_id", "terms_id", "amount", "date", "tranche_ids.amount", "tranche_ids.date", "currency_id")
    def _compute_schedule_preview(self):
        for contract in self:
            terms = contract._terms()
            if not terms or not contract.amount or not contract.currency_id:
                contract.schedule_preview = False
                continue
            try:
                contract.schedule_preview = contract._render_schedule_preview(terms)
            except UserError as error:
                contract.schedule_preview = Markup('<div class="alert alert-warning mb-0">%s</div>') % error.args[0]

    def _render_schedule_preview(self, terms):
        frequencies = dict(FREQUENCIES)
        fmt = lambda value: "{:,.2f}".format(value)
        day = lambda value: format_date(self.env, value)
        blocks = []
        total_interest = 0.0
        last_date = False
        for index, (_tranche, amount, start) in enumerate(self._tranche_plan(), start=1):
            _first, lines = programme_schedule(amount, start, terms, self._round)
            principal = [line for line in lines if line["principal"]]
            interest = [line for line in lines if line["interest"]]
            tranche_interest = sum(line["interest"] for line in lines)
            total_interest += tranche_interest
            last_date = max(last_date or lines[-1]["date"], lines[-1]["date"])
            blocks.append(Markup(
                '<div class="mb-2"><b>الدفعة %s: %s</b> <span class="text-muted">— تُصرف %s</span><ul class="mb-0">'
                '<li>الأصل: %s قسط %s × %s — أول قسط %s (بعد سماح %s شهور)</li>'
                '<li>العائد %s%%: %s قسط %s × %s — أول قسط %s</li>'
                '<li>آخر قسط %s — عائد الدفعة %s</li></ul></div>') % (
                index, fmt(amount), day(start),
                len(principal), frequencies.get(terms.principal_frequency, ""), fmt(principal[0]["principal"]),
                day(principal[0]["date"]), terms.grace_months,
                f"{terms.rate:g}", len(interest), frequencies.get(terms.interest_frequency, ""),
                fmt(interest[0]["interest"]) if interest else fmt(0), day(interest[0]["date"]) if interest else "-",
                day(lines[-1]["date"]), fmt(tranche_interest)))
        return Markup('<div class="alert alert-info mb-0 o_nffcd_schedule_preview">%s'
                      '<div><b>إجمالي العائد %s — إجمالي المستحق %s — آخر قسط %s</b></div></div>') % (
            Markup("").join(blocks), fmt(total_interest), fmt(self.amount + total_interest), day(last_date))

    def action_compute_schedule(self):
        """«إصدار الجدول» (programme) / «احتساب الأقساط» (old contracts without a programme)."""
        for contract in self:
            if contract.state != "draft":
                raise UserError(_("المشكلة: الجدول يُحتسب في المسودة فقط.\nالحل: لتغيير الأقساط بعد السريان استخدم «إعادة جدولة»."))
            if contract._terms():
                contract._sync_single_tranche()
                lines = contract._programme_lines()
                installment = lines[0]["installment"] if lines else 0.0
                extra = {"first_date": lines[0]["date"]} if lines else {}
            else:
                installment, lines = contract._schedule_values(
                    contract.amount, contract.rate, contract.frequency, contract.installment_count, contract.first_date)
                extra = {}
            contract.all_line_ids.unlink()
            contract.with_context(nffcd_funding_internal=True).write({
                **extra,
                "installment_amount": installment,
                "all_line_ids": [Command.create({**values, "version": contract.schedule_version}) for values in lines],
            })
        return True

    def _sync_single_tranche(self):
        """No input beyond the amount: one tranche = the whole amount, kept in step with it."""
        self.ensure_one()
        if not self.tranche_ids:
            self.tranche_ids = [Command.create({"date": self.date, "amount": self.amount})]
        elif len(self.tranche_ids) == 1 and self.currency_id.compare_amounts(self.tranche_ids.amount, self.amount):
            self.tranche_ids.amount = self.amount

    def _reissue_tranche_schedule(self, tranche, start):
        """Real disbursement date differs from the plan: rebuild that tranche's (unbilled) lines from it."""
        self.ensure_one()
        lines = self.line_ids.filtered(lambda line: line.tranche_id == tranche)
        if not self._terms() or not lines or lines.filtered("invoice_id") or start == tranche.date:
            return False
        _first, values = programme_schedule(tranche.amount, start, self._terms(), self._round,
                                            start_no=min(lines.mapped("number")))
        lines.unlink()
        tranche.with_context(nffcd_funding_internal=True).date = start
        self.with_context(nffcd_funding_internal=True).write({"all_line_ids": [
            Command.create({**line, "tranche_id": tranche.id, "version": self.schedule_version}) for line in values]})
        self.message_post(body=_("اتعدّل جدول الدفعة ليبدأ من تاريخ الصرف الفعلي %s.", format_date(self.env, start)))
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
        if self._terms():
            self.action_compute_schedule()  # always fresh: tranches/amount may have changed
        elif not self.line_ids:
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
            contract._freeze_programme()
            contract._check_ready()
            contract._check_programme_rules()
            policy = contract._citadel_authority_matching_policy(create=False)[0]
            if not policy:
                self.env["citadel.authority.policy"]._nffcd_funding_default_policy("funding_contract", contract.company_id)
            contract._citadel_authority_start(require_policy=True)
            contract.with_context(nffcd_funding_internal=True).state = "pending"
        return True

    def _check_programme_rules(self):
        """Programme limits and eligibility (numbers from the programme); old contracts skip it."""
        self.ensure_one()
        terms = self._terms()
        if not terms:
            return
        fmt = lambda value: formatLang(self.env, value, currency_obj=self.currency_id)
        problems = []
        if terms.min_amount and self.currency_id.compare_amounts(self.amount, terms.min_amount) < 0 or (
                terms.max_amount and self.currency_id.compare_amounts(self.amount, terms.max_amount) > 0):
            problems.append(_("• قيمة التمويل لازم تكون من %(low)s إلى %(high)s. الحل: عدّل «قيمة التمويل».",
                              low=fmt(terms.min_amount), high=fmt(terms.max_amount)))
        if terms.max_tranches and len(self.tranche_ids) > terms.max_tranches:
            problems.append(_("• عدد دفعات الصرف %(count)s والبرنامج بيسمح بـ %(max)s بس. الحل: اجمع الدفعات في تبويب «دفعات الصرف».",
                              count=len(self.tranche_ids), max=terms.max_tranches))
        partner = self.partner_id.commercial_partner_id
        if terms.one_contract_at_a_time:
            others = self.search([("id", "!=", self.id), ("partner_id", "child_of", partner.id),
                                  ("state", "in", ("pending", "active", "closed"))])
            open_one = others.filtered(lambda c: c.state != "closed")[:1]
            late_one = others.filtered(lambda c: c.state == "closed" and c.due_amount)[:1]
            if open_one:
                problems.append(_("• الجمعية عندها عقد مفتوح %(name)s. الحل: العقد الجديد بعد سداد القديم 100%% وإغلاقه.",
                                  name=open_one.name))
            elif late_one:
                problems.append(_("• على الجمعية متأخرات في العقد %(name)s. الحل: تحصيل المتأخرات الأول.",
                                  name=late_one.name))
        if terms.min_registered_years:
            since = partner.nffcd_registration_date
            if not since:
                problems.append(_("• تاريخ إشهار الجمعية فاضي. الحل: اكتب «تاريخ الإشهار» في بيانات الجمعية."))
            elif since > self.date - relativedelta(years=terms.min_registered_years):
                problems.append(_("• الجمعية مشهرة من أقل من %(years)s سنين. الحل: الجمعية مش مؤهلة للبرنامج دلوقتي.",
                                  years=terms.min_registered_years))
        for doc_type in self.env["nffcd.funding.document.type"].search([("eligibility", "=", True)]):
            doc = partner._nffcd_valid_document(doc_type)
            if not doc or doc.state == "expired":
                problems.append(_("• مستند «%(doc)s» ناقص أو منتهي. الحل: ارفعه في «مستندات الجمعية».", doc=doc_type.name))
        if problems:
            raise UserError(_("المشكلة: العقد مخالف لشروط البرنامج «%(programme)s»:\n%(lines)s",
                              programme=terms.name, lines="\n".join(problems)))

    def _freeze_programme(self):
        """Keep the programme numbers of today on this contract (later edits reach new contracts only)."""
        self.ensure_one()
        if not self.programme_id or self.terms_id:
            return
        terms = self.programme_id._freeze_copy()
        values = terms._contract_values()
        changed = {key: value for key, value in values.items() if self[key] != value}
        self.with_context(nffcd_funding_internal=True).write({**changed, "terms_id": terms.id})
        if changed and self.all_line_ids:
            self.action_compute_schedule()

    def _citadel_authority_on_final_approval(self):
        for contract in self.filtered(lambda c: c.state == "pending"):
            contract.with_context(nffcd_funding_internal=True).state = "active"
            contract._citadel_authority_complete()
            contract._nffcd_funding_accounts()
            contract.message_post(body=_("تم اعتماد العقد وأصبح ساريًا. الخطوة التالية: «صرف دفعة»."))
        return True

    def _nffcd_funding_accounts(self):
        return self.company_id._nffcd_funding_accounts()

    def _nffcd_disburse_account(self):
        """Debit account of a tranche payment: the loans account (conditional grants: the reserve)."""
        self.ensure_one()
        return self.company_id._nffcd_funding_accounts()[0]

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
            "nffcd_funding_contract_id": self.id,
            "invoice_line_ids": [Command.create({
                "name": name,
                "account_id": account.id,
                "quantity": 1,
                "price_unit": amount,
                "tax_ids": [Command.clear()],
                "analytic_distribution": self._nffcd_analytic_distribution(),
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

    def action_early_repayment(self):
        """«سداد معجل»: open (or create) the one early-repayment card of this contract."""
        self.ensure_one()
        open_one = self.early_repayment_ids.filtered(lambda r: r.state in ("draft", "pending"))[:1]
        record = open_one or self.env["nffcd.funding.early.repayment"].create({"contract_id": self.id})
        if not open_one:
            record._check_can_repay()
        return {
            "type": "ir.actions.act_window",
            "name": _("سداد معجل"),
            "res_model": "nffcd.funding.early.repayment",
            "res_id": record.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_view_early_repayments(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("السداد المعجل"),
            "res_model": "nffcd.funding.early.repayment",
            "view_mode": "list,form",
            "domain": [("contract_id", "=", self.id)],
            "context": {"create": False},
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
