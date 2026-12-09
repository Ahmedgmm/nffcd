from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    alternative_comparison_ids = fields.One2many(
        "purchase.alternative.comparison",
        "order_id",
        string="مقارنات العروض",
        copy=False,
    )
    alternative_comparison_count = fields.Integer(
        string="مقارنة العروض",
        compute="_compute_alternative_comparison_count",
    )
    alternative_source_comparison_id = fields.Many2one(
        "purchase.alternative.comparison",
        string="مقارنة العروض المصدر",
        copy=False,
        readonly=True,
        index=True,
        help="RFQ created from an alternatives comparison; it needs that committee decision approved.",
    )

    def _compute_alternative_comparison_count(self):
        for order in self:
            order.alternative_comparison_count = len(order.alternative_comparison_ids)

    # ---- P2a-2 printouts: «عرض أسعار» / «أمر توريد» ----
    def _nffcd_comparison(self):
        """Latest comparison this order belongs to (as the request or as an order it awarded)."""
        self.ensure_one()
        return self.alternative_source_comparison_id or self.alternative_comparison_ids.sorted("id", reverse=True)[:1]

    def _nffcd_practice_ref(self):
        """(practice number, fiscal year) printed as «ممارسة رقم ( ) لسنة»."""
        self.ensure_one()
        comparison = self._nffcd_comparison()
        request = comparison.order_id or self
        value = request.date_order or fields.Datetime.now()
        start = value.year if value.month >= 7 else value.year - 1
        return request.name, "%s/%s" % (start, start + 1)

    def _nffcd_rfq_partners(self):
        """Vendors to address the price request to: comparison vendors, else the order vendor."""
        self.ensure_one()
        comparison = self._nffcd_comparison()
        vendors = comparison.vendor_ids.filtered(lambda vendor: not vendor.is_reference).sorted("sequence")
        partners = vendors.partner_id if comparison.order_id == self else self.env["res.partner"]
        return partners or self.partner_id

    def _nffcd_report_lines(self):
        self.ensure_one()
        return self.order_line.filtered(lambda line: not line.display_type and line.product_id)

    def _nffcd_withholding_rate(self):
        """Withholding % printed on the forms (taxes on the lines, else the company 1% tax)."""
        self.ensure_one()
        Tax = self.env["account.tax"].sudo()
        taxes = self.order_line.tax_ids.filtered(lambda tax: tax.amount_type == "percent" and tax.amount < 0)
        if not taxes and "nffcd_withholding" in Tax._fields:
            taxes = Tax.search([
                ("nffcd_withholding", "=", True), ("type_tax_use", "=", "purchase"),
                ("company_id", "parent_of", self.company_id.id),
            ], limit=1)
        rate = abs(sum(taxes.mapped("amount")))
        return ("%g" % rate) if rate else ""

    def _get_or_create_alternative_comparison(self):
        self.ensure_one()
        comparison = self.alternative_comparison_ids[:1]
        if not comparison:
            comparison = self.env["purchase.alternative.comparison"].create_from_order(self)
        else:
            comparison.sync_from_order()
        return comparison

    def _alternative_table_action(self, comparison):
        return {
            "type": "ir.actions.client",
            "tag": "purchase_alternative_table",
            "name": _("مقارنة العروض"),
            "params": {
                "comparison_id": comparison.id,
            },
        }

    def action_open_alternative_generator(self):
        self.ensure_one()
        comparison = self.alternative_comparison_ids[:1]
        if not comparison:
            if self.state not in ("draft", "sent"):
                raise UserError(_("لا يمكن إنشاء مقارنة العروض إلا لطلب شراء في حالة «طلب عرض سعر» (مسودة) أو «تم الإرسال».""\n\nالحل: أنشئ المقارنة قبل تأكيد الطلب، أو ألغِ الطلب وأعده إلى مسودة."))
            return {
                "type": "ir.actions.act_window",
                "name": _("لجنة البت والمفاضلة"),
                "res_model": "purchase.alternative.committee.wizard",
                "view_mode": "form",
                "target": "new",
                "context": {"default_order_id": self.id},
            }
        comparison.sync_from_order()
        return self._alternative_table_action(comparison)

    def _citadel_purchase_prerequisites(self):
        super()._citadel_purchase_prerequisites()
        for order in self:
            comparisons = order.alternative_comparison_ids | order.alternative_source_comparison_id
            for comparison in comparisons.sudo():
                if not comparison._citadel_is_used():
                    continue
                if comparison._citadel_paper_mode() and not comparison._citadel_committee_approved():
                    raise UserError(_(
                        "لا يمكن إرسال أو تأكيد %(order)s لأن مقارنة العروض %(comparison)s لم تكتمل.""\n\nالحل: افتح «مقارنة العروض»، وأرفق المحضر الموقع من «اللجنة والمحضر الموقع»، ثم اضغط «ترسية» أو «ترسية بالبند». إن لم تعد المقارنة مطلوبة فافتحها واضغط «حذف المقارنة».",
                        order=order.name, comparison=comparison.name,
                    ))
                if not comparison._citadel_committee_approved():
                    raise UserError(_(
                        "لا يمكن إرسال أو تأكيد %(order)s لأن لجنة البت والمفاضلة لم تعتمد قرار %(comparison)s.""\n\nالحل: افتح «مقارنة العروض» واختر القرار («ترسية» أو «ترسية بالبند») ليُرسل للأعضاء، وبعد اعتماد جميع الأعضاء طبّق القرار ثم أكّد الطلب.",
                        order=order.name, comparison=comparison.name,
                    ))
                if comparison.order_id == order and comparison.state == "draft" and comparison.decision_type == "main":
                    raise UserError(_(
                        "اعتُمد قرار الترسية في %s لكن لم يُطبق على طلب الشراء بعد.""\n\nالحل: افتح مقارنة العروض واضغط «تطبيق القرار» تحت المورد المعتمد، ثم أكّد الطلب.", comparison.name,
                    ))
                if comparison.order_id == order and comparison.state == "draft" and comparison.decision_type == "item":
                    raise UserError(_(
                        "اعتُمد قرار الترسية بالبند في %s لكن لم يُطبق بعد.""\n\nالحل: افتح مقارنة العروض واضغط «تطبيق الترسية بالبند»، ثم أكّد أوامر الشراء الناتجة.", comparison.name,
                    ))


class PurchaseAlternativeCommitteeWizard(models.TransientModel):
    _name = "purchase.alternative.committee.wizard"
    _description = "اختيار لجنة البت والمفاضلة"

    order_id = fields.Many2one("purchase.order", required=True, readonly=True)
    company_id = fields.Many2one(related="order_id.company_id")
    committee_id = fields.Many2one(
        "citadel.committee", string="لجنة البت والمفاضلة", required=True,
        default=lambda self: self.env["citadel.committee"]._citadel_standing("award", self.env.company),
        domain="[('committee_type', '=', 'award'), ('company_id', '=', company_id)]",
    )
    committee_members = fields.Char(string="الأعضاء", compute="_compute_committee_members")

    @api.depends("committee_id.member_ids", "committee_id.chairman_id")
    def _compute_committee_members(self):
        for wizard in self:
            wizard.committee_members = ", ".join(wizard.committee_id._citadel_ordered_members().mapped("name")) if wizard.committee_id else ""

    def action_create(self):
        self.ensure_one()
        order = self.order_id
        comparison = order.alternative_comparison_ids[:1]
        if comparison:
            comparison._check_editable()
            comparison.citadel_committee_id = self.committee_id
        else:
            comparison = self.env["purchase.alternative.comparison"].create_from_order(order, committee=self.committee_id)
        comparison._citadel_committee_check(excluded_users=order.user_id or order.create_uid, need_users=True)
        return order._alternative_table_action(comparison)
