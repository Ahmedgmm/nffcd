"""Contracts register «سجل العقود»: party, type, value, dates, renewal alert, versions (renew = new
version linked to the old one), optional links to a purchase order / funding contract. Status is
refreshed daily: ساري → قارب على الانتهاء (activity to the responsible) → منتهي."""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

TYPES = [
    ("supply", "توريد"),
    ("service", "خدمات"),
    ("works", "أعمال ومقاولات"),
    ("funding", "تمويل"),
    ("lease", "إيجار"),
    ("cooperation", "تعاون / بروتوكول"),
    ("employment", "عمل"),
    ("other", "أخرى"),
]
STATES = [
    ("running", "ساري"),
    ("expiring", "قارب على الانتهاء"),
    ("expired", "منتهي"),
    ("renewed", "تم تجديده"),
    ("ended", "أُنهي"),
]


class NffcdLegalContract(models.Model):
    _name = "nffcd.legal.contract"
    _description = "عقد في سجل العقود"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date_end, id desc"

    name = fields.Char(string="رقم العقد", default="جديد", readonly=True, copy=False)
    subject = fields.Char(string="موضوع العقد", required=True, tracking=True)
    partner_id = fields.Many2one("res.partner", string="الطرف الآخر", required=True, tracking=True)
    contract_type = fields.Selection(TYPES, string="نوع العقد", required=True, default="supply", tracking=True)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    amount = fields.Monetary(string="قيمة العقد", tracking=True)
    date_start = fields.Date(string="تاريخ البداية", required=True, default=fields.Date.context_today, tracking=True)
    date_end = fields.Date(string="تاريخ النهاية", tracking=True,
                           help="اتركه فاضي لو العقد مفتوح المدة.")
    alert_days = fields.Integer(string="نبّهني قبل الانتهاء بـ (يوم)", default=30)
    user_id = fields.Many2one("res.users", string="المسؤول", default=lambda self: self.env.user, tracking=True)
    purchase_order_id = fields.Many2one("purchase.order", string="أمر الشراء", check_company=True)
    funding_contract_id = fields.Many2one("nffcd.funding.contract", string="عقد التمويل", check_company=True)
    version = fields.Integer(string="الإصدار", default=1, readonly=True, copy=False)
    previous_id = fields.Many2one("nffcd.legal.contract", string="الإصدار السابق", readonly=True, copy=False)
    next_id = fields.Many2one("nffcd.legal.contract", string="الإصدار الجديد", readonly=True, copy=False)
    state = fields.Selection(STATES, string="الحالة", default="running", readonly=True, copy=False,
                             tracking=True, index=True)
    note = fields.Html(string="ملاحظات")

    @api.constrains("date_start", "date_end")
    def _check_dates(self):
        for contract in self:
            if contract.date_end and contract.date_end < contract.date_start:
                raise UserError(_("المشكلة: تاريخ النهاية قبل تاريخ البداية.\nالحل: صحّح التاريخين."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "جديد") == "جديد":
                vals["name"] = self.env["ir.sequence"].next_by_code("nffcd.legal.contract") or "جديد"
        contracts = super().create(vals_list)
        contracts._nffcd_refresh_state()
        return contracts

    def write(self, vals):
        res = super().write(vals)
        if {"date_end", "alert_days"} & set(vals) and not self.env.context.get("nffcd_contract_state"):
            self._nffcd_refresh_state()
        return res

    def _nffcd_refresh_state(self, today=None):
        today = today or fields.Date.context_today(self)
        for contract in self.filtered(lambda c: c.state in ("running", "expiring", "expired")):
            if contract.date_end and contract.date_end < today:
                state = "expired"
            elif contract.date_end and contract.date_end <= today + relativedelta(days=contract.alert_days):
                state = "expiring"
            else:
                state = "running"
            if state != contract.state:
                contract.with_context(nffcd_contract_state=True).state = state
                if state == "expiring" and contract.user_id:
                    contract.activity_schedule(
                        "mail.mail_activity_data_todo", date_deadline=contract.date_end, user_id=contract.user_id.id,
                        summary=_("العقد %s قارب على الانتهاء: جدّده أو أنهِه", contract.name))
        return True

    @api.model
    def _cron_nffcd_contracts_daily(self):
        self.sudo().search([("state", "in", ("running", "expiring", "expired"))])._nffcd_refresh_state()
        return True

    def action_renew(self):
        """New version: same party/type/value, starts the day after the old end, same duration."""
        self.ensure_one()
        if self.state not in ("running", "expiring", "expired"):
            raise UserError(_("المشكلة: العقد ده اتجدد أو اتنهى قبل كده.\nالحل: افتح الإصدار الأحدث."))
        start = (self.date_end or fields.Date.context_today(self)) + relativedelta(days=1)
        end = False
        if self.date_end:
            end = start + (self.date_end - self.date_start)
        new = self.copy({"date_start": start, "date_end": end, "version": self.version + 1, "previous_id": self.id})
        self.with_context(nffcd_contract_state=True).write({"state": "renewed", "next_id": new.id})
        self.activity_unlink(["mail.mail_activity_data_todo"])
        self.message_post(body=_("تم التجديد: الإصدار %(v)s رقم %(name)s.", v=new.version, name=new.name))
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": new.id, "view_mode": "form"}

    def action_end(self):
        self.with_context(nffcd_contract_state=True).write({"state": "ended"})
        self.activity_unlink(["mail.mail_activity_data_todo"])
        return True
