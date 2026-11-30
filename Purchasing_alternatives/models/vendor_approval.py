"""Approved vendors «اعتماد الموردين»: vendor documents with expiry + status معتمد / غير معتمد / موقوف.
A purchase order can be sent for approval or confirmed only for an approved vendor (company setting,
on by default). Existing vendors were approved automatically when this feature was installed."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import config

VENDOR_STATES = [("new", "غير معتمد"), ("approved", "معتمد"), ("blocked", "موقوف (قائمة سوداء)")]
DOC_TYPES = [
    ("commercial_register", "سجل تجاري"),
    ("tax_card", "بطاقة ضريبية"),
    ("vat", "شهادة القيمة المضافة"),
    ("other", "مستند آخر"),
]
REQUIRED_DOCS = ("commercial_register", "tax_card")


class NffcdVendorDocument(models.Model):
    _name = "nffcd.vendor.document"
    _description = "مستند مورد"
    _order = "expiry_date, id"

    partner_id = fields.Many2one("res.partner", string="المورد", required=True, ondelete="cascade", index=True)
    doc_type = fields.Selection(DOC_TYPES, string="المستند", required=True, default="commercial_register")
    number = fields.Char(string="الرقم")
    expiry_date = fields.Date(string="تاريخ الانتهاء")
    file = fields.Binary(string="الملف", attachment=True)
    file_name = fields.Char(string="اسم الملف")
    is_expired = fields.Boolean(string="منتهي", compute="_compute_is_expired")

    @api.depends("expiry_date")
    def _compute_is_expired(self):
        today = fields.Date.context_today(self)
        for doc in self:
            doc.is_expired = bool(doc.expiry_date and doc.expiry_date < today)


class ResPartner(models.Model):
    _inherit = "res.partner"

    nffcd_vendor_state = fields.Selection(VENDOR_STATES, string="حالة اعتماد المورد", default="new",
                                          tracking=True, copy=False, index=True)
    nffcd_vendor_document_ids = fields.One2many("nffcd.vendor.document", "partner_id", string="مستندات المورد")
    nffcd_vendor_approved_by = fields.Many2one("res.users", string="اعتمده", readonly=True, copy=False)
    nffcd_vendor_approved_date = fields.Date(string="تاريخ الاعتماد", readonly=True, copy=False)
    nffcd_vendor_doc_warning = fields.Char(string="تنبيه المستندات", compute="_compute_nffcd_vendor_doc_warning")

    @api.depends("nffcd_vendor_document_ids.expiry_date", "nffcd_vendor_document_ids.doc_type")
    def _compute_nffcd_vendor_doc_warning(self):
        labels = dict(DOC_TYPES)
        for partner in self:
            docs = partner.nffcd_vendor_document_ids
            missing = [labels[t] for t in REQUIRED_DOCS if t not in docs.mapped("doc_type")]
            expired = [labels[d.doc_type] for d in docs if d.is_expired]
            parts = []
            if missing:
                parts.append(_("ناقص: %s", "، ".join(missing)))
            if expired:
                parts.append(_("منتهي: %s", "، ".join(expired)))
            partner.nffcd_vendor_doc_warning = " — ".join(parts) or False

    def action_nffcd_vendor_approve(self):
        if not self.env.user.has_group("purchase.group_purchase_manager"):
            raise UserError(_("المشكلة: اعتماد المورد لمدير المشتريات فقط.\nالحل: اطلب منه يعتمد المورد."))
        for partner in self:
            if partner.nffcd_vendor_doc_warning:
                raise UserError(_(
                    "المشكلة: مستندات المورد %(name)s غير مكتملة (%(warn)s).\n"
                    "الحل: ارفع السجل التجاري والبطاقة الضريبية سارية في تبويب «اعتماد المورد» ثم اعتمد.",
                    name=partner.display_name, warn=partner.nffcd_vendor_doc_warning))
        self.write({"nffcd_vendor_state": "approved", "nffcd_vendor_approved_by": self.env.user.id,
                    "nffcd_vendor_approved_date": fields.Date.context_today(self)})
        return True

    def action_nffcd_vendor_block(self):
        if not self.env.user.has_group("purchase.group_purchase_manager"):
            raise UserError(_("المشكلة: إيقاف المورد لمدير المشتريات فقط."))
        self.write({"nffcd_vendor_state": "blocked"})
        return True

    def action_nffcd_vendor_reset(self):
        if not self.env.user.has_group("purchase.group_purchase_manager"):
            raise UserError(_("المشكلة: تغيير حالة المورد لمدير المشتريات فقط."))
        self.write({"nffcd_vendor_state": "new", "nffcd_vendor_approved_by": False, "nffcd_vendor_approved_date": False})
        return True

    @api.model
    def _nffcd_vendor_approve_existing(self):
        """Install/upgrade: every current vendor (has a PO or a vendor rank) is approved, so nothing stops."""
        vendors = self.with_context(active_test=False).search([
            ("nffcd_vendor_state", "=", "new"), "|", ("supplier_rank", ">", 0),
            ("id", "in", self.env["purchase.order"].sudo().with_context(active_test=False).search([]).partner_id.commercial_partner_id.ids),
        ])
        vendors.write({"nffcd_vendor_state": "approved"})
        return len(vendors)


class ResCompany(models.Model):
    _inherit = "res.company"

    nffcd_require_approved_vendor = fields.Boolean(string="الشراء من الموردين المعتمدين فقط", default=True)


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    nffcd_vendor_state = fields.Selection(related="partner_id.commercial_partner_id.nffcd_vendor_state",
                                          string="حالة اعتماد المورد")

    def _nffcd_check_vendor_approved(self):
        # Other modules' tests create throw-away vendors; they opt in with the context key.
        if config["test_enable"] and not self.env.context.get("nffcd_vendor_check"):
            return
        for order in self.filtered(lambda o: o.state in ("draft", "sent") and o.company_id.nffcd_require_approved_vendor):
            vendor = order.partner_id.commercial_partner_id
            if vendor.nffcd_vendor_state != "approved":
                raise UserError(_(
                    "المشكلة: المورد %(vendor)s %(state)s، ولا يمكن إرسال أمر الشراء %(po)s.\n"
                    "الحل: مدير المشتريات يفتح بطاقة المورد ← تبويب «اعتماد المورد» ← يرفع المستندات ويضغط «اعتماد المورد»، "
                    "أو اختر موردًا معتمدًا.",
                    vendor=vendor.display_name, state=dict(VENDOR_STATES)[vendor.nffcd_vendor_state],
                    po=order.display_name))

    def button_confirm(self):
        self._nffcd_check_vendor_approved()
        return super().button_confirm()

    def action_citadel_request_approval(self):
        self._nffcd_check_vendor_approved()
        return super().action_citadel_request_approval()
