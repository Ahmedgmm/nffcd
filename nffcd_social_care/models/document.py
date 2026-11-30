"""Licence / document of an institution, with expiry date and alert."""

from datetime import timedelta

from odoo import _, api, fields, models

DOC_STATES = [("valid", "ساري"), ("warn", "قارب على الانتهاء"), ("expired", "منتهي")]


class NffcdCareDocument(models.Model):
    _name = "nffcd.care.document"
    _description = "ترخيص / مستند مؤسسة رعاية"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "expiry_date, id"

    institution_id = fields.Many2one("nffcd.care.institution", string="المؤسسة", required=True,
                                     ondelete="cascade", index=True)
    company_id = fields.Many2one(related="institution_id.company_id", store=True)
    type_id = fields.Many2one("nffcd.care.document.type", string="نوع المستند", required=True)
    has_expiry = fields.Boolean(related="type_id.has_expiry")
    number = fields.Char(string="رقم المستند")
    issue_date = fields.Date(string="تاريخ الإصدار")
    expiry_date = fields.Date(string="تاريخ الانتهاء", tracking=True)
    attachment = fields.Binary(string="الملف", attachment=True)
    attachment_name = fields.Char(string="اسم الملف")
    state = fields.Selection(DOC_STATES, string="الحالة", default="valid", required=True, readonly=True)
    alert_sent = fields.Boolean(copy=False)

    def _expected_state(self, today):
        self.ensure_one()
        if not self.type_id.has_expiry or not self.expiry_date:
            return "valid"
        if self.expiry_date < today:
            return "expired"
        if self.expiry_date <= today + timedelta(days=self.type_id.alert_days or 0):
            return "warn"
        return "valid"

    def _refresh_state(self, alert=False, today=None):
        today = today or fields.Date.context_today(self)
        for doc in self:
            new = doc._expected_state(today)
            if new != doc.state:
                doc.state = new
            if alert and new in ("warn", "expired") and not doc.alert_sent:
                user = doc.institution_id.user_id or doc.institution_id.create_uid
                doc.activity_schedule(
                    "mail.mail_activity_data_todo", date_deadline=doc.expiry_date or today, user_id=user.id,
                    summary=_("تجديد «%(type)s» - %(inst)s", type=doc.type_id.name, inst=doc.institution_id.name),
                    note=_("المستند ينتهي يوم %s. ارفع المستند الجديد وعدّل تاريخ الانتهاء.", doc.expiry_date),
                )
                doc.alert_sent = True

    @api.model_create_multi
    def create(self, vals_list):
        docs = super().create(vals_list)
        docs._refresh_state()
        return docs

    def write(self, vals):
        if "expiry_date" in vals:
            vals = dict(vals, alert_sent=False)
        result = super().write(vals)
        if {"expiry_date", "type_id"} & set(vals):
            self._refresh_state()
        return result

    @api.depends("type_id", "institution_id")
    def _compute_display_name(self):
        for doc in self:
            doc.display_name = "%s - %s" % (doc.type_id.name or "", doc.institution_id.name or "")
