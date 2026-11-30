"""Rescheduling «إعادة جدولة»: a new schedule version from the remaining principal.

Ahmed (2026-11-29): unpaid overdue instalments may be folded into the new
principal, the rate may change (default = same), no fee. On the last Authority
approval: unbilled lines and folded overdue lines are marked «أُعيد جدولته»
(kept as history), folded invoices are closed by a credit note to the loans
account, and new lines are written as version N+1. No other entry is made.
"""

from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.tools import format_date
from odoo.exceptions import UserError, ValidationError

from .funding_contract import FREQUENCIES

STATES = [
    ("draft", "مسودة"),
    ("pending", "قيد الاعتماد"),
    ("done", "تم التطبيق"),
    ("cancel", "ملغي"),
]


class NffcdFundingReschedule(models.Model):
    _name = "nffcd.funding.reschedule"
    _description = "إعادة جدولة تمويل"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "date desc, id desc"

    _citadel_guard_fields = {"include_overdue", "rate", "frequency", "installment_count", "first_date"}
    _citadel_auto_execute = True

    name = fields.Char(compute="_compute_name")
    contract_id = fields.Many2one("nffcd.funding.contract", string="العقد", required=True, ondelete="cascade",
                                  index=True, domain="[('state', '=', 'active')]")
    company_id = fields.Many2one(related="contract_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="contract_id.currency_id")
    partner_id = fields.Many2one(related="contract_id.partner_id", store=True, string="الجمعية")
    date = fields.Date(string="تاريخ إعادة الجدولة", required=True, default=fields.Date.context_today)
    include_overdue = fields.Boolean(string="ضم المتأخرات للأصل", default=True,
                                     help="الأقساط المتأخرة غير المسددة تُضاف لأصل الجدول الجديد.")
    rate = fields.Float(string="نسبة العائد السنوية الجديدة %", digits=(16, 4))
    frequency = fields.Selection(FREQUENCIES, string="دورية السداد", required=True, default="monthly")
    installment_count = fields.Integer(string="عدد الأقساط الجديد", required=True, default=12)
    first_date = fields.Date(string="تاريخ أول قسط جديد", required=True)
    reason = fields.Text(string="السبب")
    state = fields.Selection(STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False)
    version = fields.Integer(string="إصدار الجدول الجديد", readonly=True, copy=False)

    remaining_principal = fields.Monetary(string="باقي الأصل (أقساط لم تُفوتر)", compute="_compute_amounts")
    overdue_amount = fields.Monetary(string="متأخرات غير مسددة", compute="_compute_amounts")
    new_principal = fields.Monetary(string="أصل الجدول الجديد", compute="_compute_amounts")
    new_installment = fields.Monetary(string="القسط الجديد", compute="_compute_amounts")
    preview_html = fields.Html(string="الجدول الجديد", compute="_compute_amounts", sanitize=False)
    applied_principal = fields.Monetary(readonly=True, copy=False)
    applied_overdue = fields.Monetary(readonly=True, copy=False)
    applied_installment = fields.Monetary(readonly=True, copy=False)

    def _compute_name(self):
        for record in self:
            record.name = _("إعادة جدولة %s", record.contract_id.name or "")

    @api.onchange("contract_id")
    def _onchange_contract_id(self):
        contract = self.contract_id
        if not contract:
            return
        upcoming = contract.line_ids.filtered(lambda l: not l.invoice_id)
        self.rate = contract.rate
        self.frequency = contract.frequency
        self.installment_count = len(upcoming) or contract.installment_count
        self.first_date = upcoming[:1].date or fields.Date.context_today(self)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            contract = self.env["nffcd.funding.contract"].browse(vals.get("contract_id"))
            if contract:
                upcoming = contract.line_ids.filtered(lambda l: not l.invoice_id)
                vals.setdefault("rate", contract.rate)
                vals.setdefault("frequency", contract.frequency)
                vals.setdefault("installment_count", len(upcoming) or contract.installment_count)
                vals.setdefault("first_date", upcoming[:1].date or fields.Date.context_today(self))
        return super().create(vals_list)

    def _overdue_lines(self):
        self.ensure_one()
        return self.contract_id.line_ids.filtered(
            lambda l: l.invoice_id.state == "posted" and not l.currency_id.is_zero(l.invoice_id.amount_residual))

    def _upcoming_lines(self):
        self.ensure_one()
        return self.contract_id.line_ids.filtered(lambda l: not l.invoice_id)

    @api.depends("contract_id", "include_overdue", "rate", "frequency", "installment_count", "first_date")
    def _compute_amounts(self):
        for record in self:
            contract = record.contract_id
            if not contract:
                record.update({"remaining_principal": 0, "overdue_amount": 0, "new_principal": 0,
                               "new_installment": 0, "preview_html": False})
                continue
            if record.state == "done":
                record.update({
                    "remaining_principal": record.applied_principal - record.applied_overdue,
                    "overdue_amount": record.applied_overdue,
                    "new_principal": record.applied_principal,
                    "new_installment": record.applied_installment,
                    "preview_html": False,
                })
                continue
            record.remaining_principal = sum(record._upcoming_lines().mapped("principal"))
            record.overdue_amount = sum(record._overdue_lines().invoice_id.mapped("amount_residual"))
            record.new_principal = record.remaining_principal + (record.overdue_amount if record.include_overdue else 0)
            record.new_installment = 0
            record.preview_html = False
            try:
                installment, lines = record._new_schedule()
            except UserError:
                continue
            record.new_installment = installment
            record.preview_html = record._render_preview(lines)

    def _new_schedule(self):
        self.ensure_one()
        contract = self.contract_id
        start_no = max(contract.all_line_ids.mapped("number") or [0]) + 1
        return contract._schedule_values(self.new_principal, self.rate, self.frequency,
                                         self.installment_count, self.first_date, start_no=start_no)

    def _render_preview(self, lines):
        fmt = lambda value: "{:,.2f}".format(value)
        head = "".join("<th>%s</th>" % label for label in ("رقم", "التاريخ", "القسط", "الأصل", "العائد", "الرصيد بعده"))
        rows = "".join(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                line["number"], format_date(self.env, line["date"]), fmt(line["installment"]), fmt(line["principal"]),
                fmt(line["interest"]), fmt(line["closing_balance"]))
            for line in lines)
        return Markup('<table class="table table-sm o_nffcd_funding_preview"><thead><tr>%s</tr></thead>'
                      '<tbody>%s</tbody></table>') % (Markup(head), Markup(rows))

    @api.constrains("installment_count", "rate", "first_date", "date")
    def _check_values(self):
        for record in self:
            if record.installment_count <= 0:
                raise ValidationError(_("المشكلة: عدد الأقساط الجديد لازم يكون 1 أو أكثر."))
            if record.rate < 0:
                raise ValidationError(_("المشكلة: نسبة العائد بالسالب.\nالحل: اكتب صفر أو رقماً موجباً."))
            if record.first_date and record.date and record.first_date < record.date:
                raise ValidationError(_("المشكلة: تاريخ أول قسط جديد قبل تاريخ إعادة الجدولة.\nالحل: اختر تاريخاً بعده."))

    def write(self, vals):
        guarded = self._citadel_guard_fields | {"contract_id"}
        if guarded & set(vals) and self.filtered(lambda r: r.state != "draft") \
                and not self.env.context.get("nffcd_funding_internal"):
            raise UserError(_("المشكلة: لا يمكن تعديل إعادة الجدولة بعد إرسالها للاعتماد."))
        return super().write(vals)

    # ------------------------------------------------------------------ approval
    def _citadel_authority_document_type(self):
        return "funding_reschedule"

    def _citadel_authority_amount(self):
        return self.new_principal

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({
            "contract_id": self.contract_id.id,
            "include_overdue": self.include_overdue,
            "rate": self.rate,
            "frequency": self.frequency,
            "count": self.installment_count,
            "first_date": fields.Date.to_string(self.first_date),
        })
        return values

    def action_submit(self):
        for record in self.filtered(lambda r: r.state == "draft"):
            if record.contract_id.state != "active":
                raise UserError(_("المشكلة: العقد غير ساري.\nالحل: إعادة الجدولة للعقود السارية فقط."))
            record._new_schedule()
            if not record._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._nffcd_funding_default_policy("funding_reschedule", record.company_id)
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
                raise UserError(_("المشكلة: الطلب لا يزال قيد الاعتماد.\nالحل: انتظر قرار المعتمد."))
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
        contract = self.contract_id
        if contract.state != "active":
            raise UserError(_("المشكلة: العقد لم يعد ساريًا، فلا يمكن تطبيق إعادة الجدولة."))
        installment, new_lines = self._new_schedule()
        applied = {"applied_principal": self.new_principal, "applied_installment": installment,
                   "applied_overdue": self.overdue_amount if self.include_overdue else 0.0}
        folded = self._overdue_lines() if self.include_overdue else self.env["nffcd.funding.line"]
        loans = contract._nffcd_funding_accounts()[0]
        for line in folded:
            invoice = line.invoice_id
            residual = invoice.amount_residual
            label = _("ضم متأخرات القسط رقم %(no)s لأصل إعادة الجدولة - %(contract)s",
                      no=line.number, contract=contract.name)
            vals = contract._invoice_vals([(label, loans, residual)], self.date, label)
            vals.update({"move_type": "out_refund", "reversed_entry_id": invoice.id})
            vals.pop("invoice_date_due", None)
            refund = self.env["account.move"].sudo().with_company(contract.company_id).create(vals)
            refund.with_context(citadel_business_action=True)._post(soft=False)
            receivable = (invoice | refund).line_ids.filtered(
                lambda l: l.account_id.account_type == "asset_receivable" and not l.reconciled)
            receivable.reconcile()
        (self._upcoming_lines() | folded).write({"rescheduled": True})
        version = contract.schedule_version + 1
        contract.with_context(nffcd_funding_internal=True).write({
            "schedule_version": version,
            "rate": self.rate,
            "frequency": self.frequency,
            "installment_amount": installment,
            "all_line_ids": [Command.create({**values, "version": version}) for values in new_lines],
        })
        self.with_context(nffcd_funding_internal=True).write({"state": "done", "version": version, **applied})
        contract.message_post(body=_(
            "تمت إعادة الجدولة (الإصدار %(version)s): أصل جديد %(principal)s على %(count)s قسط بقيمة %(installment)s. "
            "الجدول القديم محفوظ في تبويب «السجل».",
            version=version, principal="{:,.2f}".format(applied["applied_principal"]),
            count=self.installment_count, installment="{:,.2f}".format(installment)))
        return True
