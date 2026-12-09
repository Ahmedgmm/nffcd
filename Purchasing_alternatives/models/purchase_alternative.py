from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
import math
from odoo.tools.float_utils import float_compare


class PurchaseAlternativeComparison(models.Model):
    _name = "purchase.alternative.comparison"
    _description = "مقارنة العروض"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin", "citadel.committee.mixin"]
    _citadel_committee_type = "award"
    _order = "id desc"
    _check_company_auto = True

    _citadel_guard_fields = {"citadel_committee_id", "decision_type", "decision_vendor_id"}

    name = fields.Char(string="الاسم", required=True, copy=False, default=lambda self: _("مقارنة عروض جديدة"))
    order_id = fields.Many2one(
        "purchase.order",
        string="طلب الشراء الأصلي",
        required=True,
        ondelete="cascade",
        index=True,
        check_company=True,
        copy=False,
    )
    company_id = fields.Many2one(string="الجهة", related="order_id.company_id", store=True, readonly=True)
    currency_id = fields.Many2one(string="العملة", related="order_id.currency_id", store=True, readonly=True)
    state = fields.Selection(
        [("draft", "مسودة"), ("applied", "مطبقة"), ("locked", "مقفلة")],
        string="الحالة",
        default="draft",
        required=True,
        tracking=True,
        copy=False,
    )
    vendor_ids = fields.One2many(
        "purchase.alternative.vendor",
        "comparison_id",
        string="الموردون",
        copy=False,
    )
    line_ids = fields.One2many(
        "purchase.alternative.line",
        "comparison_id",
        string="بنود العروض",
        copy=False,
    )

    citadel_committee_id = fields.Many2one(
        string="لجنة البت والمفاضلة", copy=False, tracking=True,
        default=lambda self: self._citadel_committee_default(),
        domain="[('committee_type', '=', 'award'), ('company_id', '=', company_id)]",
    )
    technical_opinion = fields.Char(string="الرأي الفني", copy=False, tracking=True)
    decision_type = fields.Selection(
        [("main", "ترسية على مورد واحد"), ("item", "ترسية بالبند")],
        string="قرار اللجنة", readonly=True, copy=False, tracking=True,
    )
    decision_vendor_id = fields.Many2one(
        "purchase.alternative.vendor", string="المورد المختار", readonly=True, copy=False,
    )
    decision_amount = fields.Monetary(
        string="قيمة القرار", currency_field="currency_id", compute="_compute_decision_amount",
    )
    is_editable = fields.Boolean(compute="_compute_is_editable")
    citadel_paper_mode = fields.Boolean(
        string="اعتماد ورقي", compute="_compute_citadel_paper_mode",
        help="الاعتماد الإلكتروني للجنة غير مفعل لهذه الجهة: يوقّع الأعضاء على المحضر ويُرفق موقعاً.",
    )
    signed_attachment_ids = fields.Many2many(
        "ir.attachment", "purchase_alternative_signed_attachment_rel", "comparison_id", "attachment_id",
        string="المحضر الموقع", copy=False,
        help="صورة محضر لجنة البت والمفاضلة بعد توقيع الأعضاء.",
    )
    award_order_ids = fields.One2many(
        "purchase.order", "alternative_source_comparison_id", string="أوامر الشراء الناتجة",
    )

    _order_unique = models.Constraint(
        "unique(order_id)", "يوجد بالفعل مقارنة عروض لطلب الشراء هذا. الحل: افتح المقارنة القائمة من زر «مقارنة العروض»."
    )

    @api.depends("decision_type", "decision_vendor_id", "line_ids.price_subtotal", "line_ids.is_awarded")
    def _compute_decision_amount(self):
        for comparison in self:
            comparison.decision_amount = comparison._citadel_decision_amount()

    @api.depends("company_id.alternative_committee_approval")
    def _compute_citadel_paper_mode(self):
        for comparison in self:
            comparison.citadel_paper_mode = comparison._citadel_paper_mode()

    def _citadel_paper_mode(self):
        """Electronic committee approval is disabled for the company: members sign the printed minutes."""
        self.ensure_one()
        return not self.sudo().company_id.alternative_committee_approval

    @api.depends("state", "order_id.state", "citadel_authority_request_id.state")
    def _compute_is_editable(self):
        for comparison in self:
            comparison.is_editable = (
                comparison.state == "draft"
                and comparison.order_id.state in ("draft", "sent")
                and comparison.sudo().citadel_authority_request_id.state not in ("pending", "approved")
            )

    @api.model
    def create_from_order(self, order, committee=None):
        order.ensure_one()
        vals = {
            "name": _("مقارنة العروض - %s") % order.name,
            "order_id": order.id,
        }
        if committee:
            vals["citadel_committee_id"] = committee.id
        comparison = self.create(vals)
        comparison.sync_from_order()
        return comparison

    # ------------------------------------------------------------------
    # Authority integration (committee approval of the decision)
    # ------------------------------------------------------------------
    def _citadel_authority_document_type(self):
        return "purchase_alternative"

    def _citadel_authority_committee_users(self):
        return self._citadel_committee_users()

    def _citadel_authority_committee_required(self):
        return bool(self.citadel_committee_id)

    def _citadel_authority_currency(self):
        return self.currency_id

    def _citadel_authority_date(self):
        order = self.order_id
        return order.date_order.date() if order.date_order else fields.Date.context_today(self)

    def _citadel_authority_requester(self):
        return self.order_id.user_id or self.create_uid

    def _citadel_decision_lines(self):
        self.ensure_one()
        if self.decision_type == "main":
            return self.decision_vendor_id.line_ids.filtered(lambda line: line._is_priced())
        if self.decision_type == "item":
            return self._citadel_item_award_lines()
        return self.env["purchase.alternative.line"]

    def _citadel_competing_lines(self):
        """Offer lines that take part in the comparison (the pricing-committee reference column does not)."""
        self.ensure_one()
        return self.line_ids.filtered(lambda line: not line.vendor_id.is_reference)

    def _citadel_order_lines(self):
        """Product lines of the purchase request (the rows of the comparison)."""
        self.ensure_one()
        return self.order_id.order_line.filtered(
            lambda line: not line.display_type
            and line.product_id
            and not getattr(line, "is_downpayment", False)
        )

    def _citadel_item_winners(self):
        """{request line: winning offer line}: the committee's pick, else the lowest priced offer.

        Quantities are never split: each request line goes, at its full quantity, to one vendor.
        Lines no vendor priced have no winner.
        """
        self.ensure_one()
        winners = {}
        candidates = self._citadel_competing_lines().filtered(
            lambda line: line.vendor_id.partner_id and line._is_priced()
        )
        for order_line in self._citadel_order_lines():
            offers = candidates.filtered(lambda line, order_line=order_line: line.purchase_order_line_id == order_line)
            if offers:
                winners[order_line] = offers.filtered("is_awarded")[:1] or offers.sorted(
                    lambda line: (line.price_unit, line.vendor_id.sequence, line.vendor_id.id)
                )[:1]
        return winners

    def _citadel_item_award_lines(self):
        self.ensure_one()
        return self.env["purchase.alternative.line"].union(self._citadel_item_winners().values())

    def _citadel_lowest_total_vendor(self):
        """Cheapest complete offer (every item priced); none when no offer is complete."""
        self.ensure_one()
        complete = self.vendor_ids.filtered(
            lambda vendor: not vendor.is_reference and vendor.partner_id and vendor.line_ids and not vendor.missing_item_count
        )
        return complete.sorted(lambda vendor: (vendor.amount_total, vendor.sequence, vendor.id))[:1]

    def _citadel_decision_amount(self):
        self.ensure_one()
        return sum(self._citadel_decision_lines().mapped("price_subtotal"))

    def _citadel_authority_amount(self):
        return self._citadel_decision_amount()

    def _citadel_authority_fingerprint_values(self):
        self.ensure_one()
        return {
            **super()._citadel_authority_fingerprint_values(),
            "order_id": self.order_id.id,
            "decision": self.decision_type,
            "decision_vendor": self.decision_vendor_id.id,
            "committee": sorted(self._citadel_committee_members().ids),
            "vendors": [
                [vendor.id, vendor.partner_id.id, vendor.is_reference, fields.Datetime.to_string(vendor.date_planned) if vendor.date_planned else False]
                for vendor in self.vendor_ids.sorted("id")
            ],
            "offers": [
                [line.vendor_id.id, line.purchase_order_line_id.id, line.requested_qty, line.price_unit]
                for line in self.line_ids.sorted("id")
            ],
            "awards": sorted(
                [order_line.id, line.vendor_id.id] for order_line, line in self._citadel_item_winners().items()
            ) if self.decision_type == "item" else [],
        }

    def _citadel_is_used(self):
        """A comparison governs the RFQ once alternative vendors were added.

        In paper mode it also governs as soon as its committee was formed: the buyer must finish it
        (decision applied + signed minutes) or delete it.
        """
        self.ensure_one()
        if self._citadel_paper_mode() and self.citadel_committee_id:
            return True
        return len(self.vendor_ids) > 1 or bool(self.award_order_ids)

    def _citadel_committee_approved(self, decision_type=None, vendor=None):
        self.ensure_one()
        request = self.sudo().citadel_authority_request_id
        if request.state == "completed":
            approved = True
        elif self._citadel_paper_mode():
            approved = bool(self.decision_type and self.signed_attachment_ids)
        else:
            approved = request.state == "approved" and request.fingerprint == self._citadel_authority_fingerprint()
        if not approved:
            return False
        if decision_type and self.decision_type != decision_type:
            return False
        if vendor and self.decision_vendor_id != vendor:
            return False
        return True

    def _citadel_check_committee(self):
        self.ensure_one()
        self._citadel_committee_check(excluded_users=self._citadel_authority_requester(), need_users=True)

    def _citadel_check_decision(self, decision_type, vendor=None):
        self.ensure_one()
        if decision_type == "main" and vendor.missing_item_count:
            raise UserError(_(
                "عرض المورد %(vendor)s ناقص %(count)s صنف بلا سعر، فلا تصح الترسية عليه وحده."
                "\n\nالحل: أدخل سعر كل الأصناف لهذا المورد، أو اضغط «ترسية بالبند» ليأخذ كل صنف مورده الأفضل.",
                vendor=vendor.partner_id.display_name, count=vendor.missing_item_count,
            ))
        if decision_type == "item":
            winners = self._citadel_item_winners()
            missing = self._citadel_order_lines().filtered(lambda order_line: order_line not in winners)
            if missing:
                raise UserError(_(
                    "لا يوجد سعر من أي مورد للصنف: %s."
                    "\n\nالحل: أدخل سعر الصنف لدى مورد واحد على الأقل (مع اختيار اسم المورد أعلى العمود)، أو احذف الصنف من طلب الشراء.",
                    "، ".join(missing.product_id.mapped("display_name")),
                ))

    def _citadel_paper_record_decision(self, decision_type, vendor=None):
        """Paper mode: record the committee decision; the signed minutes replace the electronic approval."""
        self.ensure_one()
        self._check_editable()
        self._citadel_check_committee()
        self._citadel_check_decision(decision_type, vendor)
        if not self.signed_attachment_ids:
            raise UserError(_("لم يُرفق محضر لجنة البت والمفاضلة الموقع.""\n\nالحل: اضغط «المحضر» واطبعه، ووقّعه من جميع الأعضاء، ثم اضغط «اللجنة والمحضر الموقع» وأرفق الصورة في خانة «المحضر الموقع»، ثم أعد الضغط على «ترسية» أو «ترسية بالبند»."))
        self.with_context(citadel_skip_invalidation=True).write({
            "decision_type": decision_type,
            "decision_vendor_id": vendor.id if vendor else False,
        })
        self._citadel_committee_freeze(purpose=_("البت والمفاضلة بين العروض"))

    def _citadel_submit_decision(self, decision_type, vendor=None):
        self.ensure_one()
        if self._citadel_paper_mode():
            raise UserError(_("الاعتماد الإلكتروني للجنة البت غير مفعل لهذه الجهة، فلا يُرسل القرار للاعتماد.""\n\nالحل: أرفق المحضر الموقع من «اللجنة والمحضر الموقع»، ثم اضغط «ترسية» أو «ترسية بالبند» ليُطبق القرار مباشرة."))
        self._check_editable()
        self._citadel_check_committee()
        self._citadel_check_decision(decision_type, vendor)
        self.with_context(citadel_skip_invalidation=True).write({
            "decision_type": decision_type,
            "decision_vendor_id": vendor.id if vendor else False,
        })
        if not (self.citadel_committee_decision_id and self.sudo().citadel_authority_request_id.state == "pending"):
            # Freeze the members who decide: a later member change never alters this comparison.
            self._citadel_committee_freeze(purpose=_("البت والمفاضلة بين العروض"))
        request = self._citadel_authority_start(require_policy=True)
        self.message_post(body=_(
            "أُرسل قرار اللجنة للاعتماد (%(request)s): %(decision)s",
            request=request.name,
            decision=dict(self._fields["decision_type"].selection)[decision_type]
            + (" — %s" % vendor.partner_id.display_name if vendor else ""),
        ))
        return request

    def action_submit_main_decision(self, vendor_id):
        self.ensure_one()
        vendor = self._get_vendor_for_action(vendor_id)
        self._citadel_submit_decision("main", vendor)
        return self.get_table_data()

    def action_submit_item_decision(self):
        self.ensure_one()
        self._citadel_submit_decision("item")
        return self.get_table_data()

    def action_reset_committee_decision(self):
        """Withdraw the pending/approved decision so the table can be edited again."""
        for comparison in self:
            if comparison.state != "draft":
                raise UserError(_("لا يمكن سحب القرار بعد تطبيقه على طلب الشراء.""\n\nالحل: لتغيير القرار أنشئ طلب شراء جديداً ومقارنة جديدة."))
            request = comparison.sudo().citadel_authority_request_id
            if request.state in ("pending", "approved"):
                request.with_context(citadel_actor_id=self.env.uid)._citadel_cancel(
                    "cancelled", _("سحب المشتري قرار اللجنة")
                )
            comparison.message_post(body=_("تم سحب قرار اللجنة"))
        return self.get_table_data() if len(self) == 1 else True

    def action_delete_comparison(self):
        """Drop an unfinished comparison (the committee is optional until a decision is applied)."""
        orders = self.order_id
        for comparison in self:
            if comparison.state != "draft" or comparison.award_order_ids:
                raise UserError(_("لا يمكن حذف مقارنة تم تطبيق قرارها على طلب الشراء.""\n\nالحل: لا يلزم إجراء؛ المقارنة مكتملة وتبقى للمراجعة."))
            if comparison.sudo().citadel_authority_request_id.state in ("pending", "approved"):
                raise UserError(_("لا يمكن حذف المقارنة وقرار اللجنة قيد الاعتماد أو معتمد.""\n\nالحل: اضغط «سحب القرار للتعديل» أولاً، ثم احذف المقارنة."))
            comparison.order_id.message_post(body=_("تم حذف %s", comparison.name))
        # Buyers have no generic unlink right: deletion only through this guarded action.
        self.check_access("write")
        self.sudo().citadel_authority_request_id.filtered(lambda request: request.state not in ("completed", "cancelled"))._citadel_cancel()
        self.sudo().unlink()
        if len(orders) == 1:
            return {
                "type": "ir.actions.act_window",
                "res_model": "purchase.order",
                "res_id": orders.id,
                "view_mode": "form",
                "views": [(False, "form")],
            }
        return True

    def action_print_committee_minutes(self):
        self.ensure_one()
        return self.env.ref("Purchasing_alternatives.action_report_alternative_committee").report_action(self)

    def action_update_technical_opinion(self, value):
        self.ensure_one()
        if self.state != "draft":
            raise UserError(_("تم تطبيق قرار هذه المقارنة أو إقفالها، ولا يمكن تعديلها.""\n\nالحل: لا يلزم إجراء على المقارنة. لأي تعديل جديد أنشئ طلب شراء جديداً."))
        self.technical_opinion = (value or "").strip() or False
        return self.get_table_data()

    def action_print_offers_sheet(self):
        self.ensure_one()
        return self.env.ref("Purchasing_alternatives.action_report_alternative_offers_sheet").report_action(self)

    def _citadel_sheet_vendor_pages(self, size=5):
        """Vendors in groups of ``size`` (the paper sheet holds five quotations)."""
        self.ensure_one()
        vendors = self.vendor_ids.sorted("sequence")
        return [vendors[index:index + size] for index in range(0, len(vendors), size)] or [vendors]

    @api.model
    def _citadel_pound_piaster(self, amount):
        """Split an amount into (pounds, piasters) as printed on Egyptian forms."""
        if not amount:
            return "", ""
        piasters_total = int(round(abs(amount) * 100))
        pounds, piasters = divmod(piasters_total, 100)
        return "{:,}".format(pounds), "%02d" % piasters

    def _citadel_sheet_fiscal_year(self):
        """Egyptian fiscal year (July–June) of the purchase request."""
        self.ensure_one()
        value = self.order_id.date_order or fields.Datetime.now()
        start = value.year if value.month >= 7 else value.year - 1
        return "%s/%s" % (start, start + 1)

    def _nffcd_award_rows(self):
        """[(vendor name, amount)] for «مذكرة ترسية»; empty until the committee decides."""
        self.ensure_one()
        rows = {}
        for line in self._citadel_decision_lines():
            name = line.vendor_id.partner_id.name or ""
            rows[name] = rows.get(name, 0.0) + line.price_subtotal
        return list(rows.items())

    def action_print_award_memo(self):
        self.ensure_one()
        return self.env.ref("Purchasing_alternatives.action_report_award_memo").report_action(self)

    def _citadel_sheet_opinion(self):
        """One-line committee opinion derived from the decision."""
        self.ensure_one()
        if self.decision_type == "main" and self.decision_vendor_id:
            return "الترسية على المورد %s بإجمالي %s" % (
                self.decision_vendor_id.partner_id.name,
                "{:,.2f}".format(self.decision_amount),
            )
        if self.decision_type == "item":
            names = self._citadel_decision_lines().vendor_id.sorted("sequence").partner_id.mapped("name")
            return "الترسية بالبند على الموردين %s بإجمالي %s" % (
                " و ".join(names), "{:,.2f}".format(self.decision_amount),
            )
        return ""

    def action_open_form(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
        }

    def _citadel_report_lang(self):
        return "ar_001" if self.env["res.lang"]._lang_get("ar_001") else self.env.lang

    def _citadel_report_day_and_date(self):
        from odoo.addons.citadel_authority.models.committee import arabic_day_and_date
        self.ensure_one()
        request = self.sudo().citadel_authority_request_id
        value = fields.Date.context_today(self, request.decided_on) if request.decided_on else fields.Date.context_today(self)
        return arabic_day_and_date(value)

    def _citadel_report_votes(self):
        """Map committee user id -> electronic approval datetime."""
        self.ensure_one()
        votes = self.sudo().citadel_authority_request_id.step_ids.vote_ids
        return {vote.principal_id.id: vote.acted_on for vote in votes}

    def sync_from_order(self):
        for comparison in self:
            if not comparison.is_editable:
                continue
            comparison._ensure_original_vendor()
            comparison._ensure_lines_for_current_order()

    def _ensure_original_vendor(self):
        self.ensure_one()
        if not self.order_id.partner_id:
            raise UserError(_("لم يُحدد المورد في طلب الشراء الأصلي.""\n\nالحل: افتح طلب الشراء واختر المورد، ثم افتح مقارنة العروض."))
        original_vendor = self.vendor_ids.filtered("is_original")[:1]
        vals = {
            "partner_id": self.order_id.partner_id.id,
            "date_planned": self.order_id.date_planned,
            "is_original": True,
            "sequence": 1,
        }
        if not original_vendor.payment_term_id:
            vals["payment_term_id"] = self.order_id.payment_term_id.id or self.order_id.partner_id.with_company(
                self.company_id
            ).property_supplier_payment_term_id.id or False
        if original_vendor:
            original_vendor.write(vals)
        else:
            original_vendor = self.env["purchase.alternative.vendor"].create(
                {"comparison_id": self.id, **vals}
            )
        return original_vendor

    def _ensure_lines_for_current_order(self):
        self.ensure_one()
        existing = {(line.vendor_id, line.purchase_order_line_id) for line in self.line_ids}
        self.env["purchase.alternative.line"].create([
            {
                "comparison_id": self.id,
                "vendor_id": vendor.id,
                "purchase_order_line_id": order_line.id,
                "price_unit": order_line.price_unit if vendor.is_original else 0.0,
            }
            for vendor in self.vendor_ids
            for order_line in self._citadel_order_lines()
            if (vendor, order_line) not in existing
        ])

    def action_add_vendor(self, partner_id=False):
        self.ensure_one()
        self._check_editable()
        partner = self.env["res.partner"].browse(partner_id).exists() if partner_id else self.env["res.partner"]
        vendor = self.env["purchase.alternative.vendor"].create(
            {
                "comparison_id": self.id,
                "partner_id": partner.id if partner else False,
                "sequence": (max(self.vendor_ids.mapped("sequence") or [0]) + 1),
                "date_planned": self.order_id.date_planned,
            }
        )
        self._ensure_lines_for_current_order()
        return vendor.id

    def _check_editable(self):
        self.ensure_one()
        if self.state != "draft":
            raise UserError(_("تم تطبيق قرار هذه المقارنة أو إقفالها، ولا يمكن تعديلها.""\n\nالحل: لا يلزم إجراء على المقارنة. لأي تعديل جديد أنشئ طلب شراء جديداً."))
        if self.order_id.state not in ("draft", "sent"):
            raise UserError(_("لا يمكن تعديل المقارنة لأن طلب الشراء لم يعد مسودة.""\n\nالحل: ألغِ طلب الشراء وأعده إلى مسودة إن لزم التعديل."))
        if self.sudo().citadel_authority_request_id.state in ("pending", "approved"):
            raise UserError(_(
                "لا يمكن تعديل العروض لأن قرار اللجنة قيد الاعتماد أو معتمد.""\n\nالحل: اضغط «سحب القرار» لإلغاء طلب الاعتماد، ثم عدّل العروض وأعد إرسال القرار."
            ))

    def _check_can_apply(self):
        self.ensure_one()
        if self.state != "draft":
            raise UserError(_("تم تطبيق قرار هذه المقارنة أو إقفالها، ولا يمكن تعديلها.""\n\nالحل: لا يلزم إجراء على المقارنة. لأي تعديل جديد أنشئ طلب شراء جديداً."))
        if self.order_id.state not in ("draft", "sent"):
            raise UserError(_("لا يمكن تعديل المقارنة لأن طلب الشراء لم يعد مسودة.""\n\nالحل: ألغِ طلب الشراء وأعده إلى مسودة إن لزم التعديل."))

    def get_table_data(self):
        self.ensure_one()
        self.sync_from_order()
        winners = self._citadel_item_winners()
        product_rows = []
        for order_line in self._citadel_order_lines():
            offers = self.line_ids.filtered(lambda line, order_line=order_line: line.purchase_order_line_id == order_line)
            cells = [line._table_cell_values() for line in offers.sorted(lambda line: (line.vendor_id.sequence, line.vendor_id.id))]
            prices = [cell["price_unit"] for cell in cells if not cell["is_reference"] and cell["price_unit"] > 0]
            lowest_price = min(prices) if prices else 0.0
            winner = winners.get(order_line)
            for cell in cells:
                cell["is_lowest_price"] = bool(not cell["is_reference"] and lowest_price and cell["price_unit"] == lowest_price)
                cell["is_winner"] = bool(winner) and cell["id"] == winner.id
            product_rows.append(
                {
                    "purchase_order_line_id": order_line.id,
                    "product": order_line.product_id.display_name,
                    "requested_qty": order_line.product_qty,
                    "uom": order_line.uom_id.display_name,
                    "winner": winner.vendor_id.partner_id.display_name if winner else "",
                    "cells": cells,
                }
            )
        request = self.sudo().citadel_authority_request_id
        approved = self._citadel_committee_approved()
        authority = {
            "request": request.name or "",
            "state": request.state or "",
            "approved": approved,
            "can_approve": bool(request.can_approve) if request else False,
            "next": request.next_approval_display or "",
            "approved_by": request.approved_by_display or "",
            "committee": ", ".join(self._citadel_committee_members().mapped("name")),
            "chairman": self._citadel_committee_members()[:1].name or "",
            "decision": dict(self._fields["decision_type"].selection).get(self.decision_type, ""),
            "decision_vendor_id": self.decision_vendor_id.id,
            "decision_vendor": self.decision_vendor_id.partner_id.display_name or "",
            "paper": self._citadel_paper_mode(),
            "signed": bool(self.signed_attachment_ids),
        }
        lowest_vendor = self._citadel_lowest_total_vendor()
        vendors = []
        for vendor in self.vendor_ids.sorted("sequence"):
            values = vendor._table_values()
            values["is_lowest_total"] = vendor == lowest_vendor
            vendors.append(values)
        return {
            "id": self.id,
            "name": self.name,
            "decision_type": self.decision_type or False,
            "state": self.state if self.is_editable or self.state != "draft" else "review",
            "authority": authority,
            "technical_opinion": self.technical_opinion or "",
            "item_award_total": sum(line.price_subtotal for line in winners.values()),
            "item_award_vendor_count": len({line.vendor_id for line in winners.values()}),
            "order": {
                "id": self.order_id.id,
                "name": self.order_id.name,
                "state": self.order_id.state,
                "partner": self.order_id.partner_id.display_name,
                "currency": self.currency_id.symbol or self.currency_id.name,
            },
            "vendors": vendors,
            "vendor_options": self._get_vendor_options(),
            "payment_term_options": [
                {"id": term.id, "name": term.display_name}
                for term in self.env["account.payment.term"].search(
                    ["|", ("company_id", "=", False), ("company_id", "=", self.company_id.id)]
                )
            ],
            "rows": product_rows,
        }

    def _get_vendor_options(self):
        partners = self.env["res.partner"].search(
            [
                ("supplier_rank", ">", 0),
                "|",
                ("company_id", "=", False),
                ("company_id", "=", self.company_id.id),
            ],
            order="name",
            limit=200,
        )
        if self.order_id.partner_id:
            partners |= self.order_id.partner_id
        return [{"id": partner.id, "name": partner.display_name} for partner in partners.sorted("display_name")]

    def _get_offer_line(self, line_id):
        line = self.env["purchase.alternative.line"].browse(line_id).exists()
        if not line or line.comparison_id != self:
            raise UserError(_("بند العرض غير موجود أو لا يتبع هذه المقارنة.""\n\nالحل: اضغط «تحديث» لإعادة تحميل المقارنة، ثم أعد الإدخال."))
        return line

    def action_update_cell(self, line_id, values):
        self.ensure_one()
        self._check_editable()
        line = self._get_offer_line(line_id)
        if "price_unit" in values:
            line.price_unit = float(values["price_unit"] or 0.0)
        return self.get_table_data()

    def action_award_item(self, line_id):
        """Committee pick for one item: this vendor gets the whole requested quantity."""
        self.ensure_one()
        self._check_editable()
        line = self._get_offer_line(line_id)
        if line.vendor_id.is_reference:
            raise UserError(_("عمود «لجنة تسعير (استرشادي)» للمقارنة فقط ولا يمكن الترسية عليه.""\n\nالحل: اختر صنف أحد الموردين الفعليين."))
        if not line.vendor_id.partner_id or not line._is_priced():
            raise UserError(_("لا يمكن ترسية الصنف على عمود بلا مورد أو بلا سعر.""\n\nالحل: اختر المورد أعلى العمود وأدخل سعر الصنف، ثم اضغط «اختيار» مرة أخرى."))
        siblings = self.line_ids.filtered(lambda item: item.purchase_order_line_id == line.purchase_order_line_id)
        previous = (siblings - line).filtered("is_awarded")
        previous.is_awarded = False
        previous.flush_recordset(["is_awarded"])  # the one-award-per-item index is checked row by row
        line.is_awarded = True
        return self.get_table_data()

    def action_update_vendor(self, vendor_id, values):
        self.ensure_one()
        self._check_editable()
        vendor = self.env["purchase.alternative.vendor"].browse(vendor_id).exists()
        if not vendor or vendor.comparison_id != self:
            raise UserError(_("عمود المورد غير موجود أو لا يتبع هذه المقارنة.""\n\nالحل: اضغط «تحديث» لإعادة تحميل المقارنة، ثم أعد المحاولة."))
        allowed = {}
        if values.get("partner_id") == "reference":
            if vendor.is_original:
                raise UserError(_("لا يمكن تحويل مورد طلب الشراء الأصلي إلى عمود لجنة تسعير.""\n\nالحل: أضف عموداً جديداً من «إضافة مورد» واختر فيه «لجنة تسعير (استرشادي)»."))
            vendor.write({"is_reference": True, "partner_id": False, "payment_term_id": False})
            vendor.line_ids.filtered("is_awarded").is_awarded = False
            values = {key: value for key, value in values.items() if key not in ("partner_id", "payment_term_id")}
        elif "partner_id" in values:
            partner_id = int(values["partner_id"] or 0)
            allowed["partner_id"] = partner_id or False
            allowed["is_reference"] = False
            if partner_id and not vendor.payment_term_id and "payment_term_id" not in values:
                term = self.env["res.partner"].browse(partner_id).with_company(self.company_id).property_supplier_payment_term_id
                allowed["payment_term_id"] = term.id or False
        if "date_planned" in values:
            allowed["date_planned"] = (values["date_planned"] or "").replace("T", " ") or False
        if "payment_term_id" in values:
            term = self.env["account.payment.term"].browse(int(values["payment_term_id"] or 0)).exists()
            if term and term.company_id and term.company_id != self.company_id:
                raise UserError(_("شروط الدفع المختارة تخص جهة أخرى.""\n\nالحل: اختر شرط دفع عاماً أو تابعاً لجهة طلب الشراء."))
            allowed["payment_term_id"] = term.id or False
        if allowed:
            vendor.write(allowed)
        return self.get_table_data()

    def action_apply_main_vendor(self, vendor_id):
        self.ensure_one()
        self._check_can_apply()
        vendor = self._get_vendor_for_action(vendor_id)
        if self._citadel_paper_mode():
            self._citadel_paper_record_decision("main", vendor)
        if not self._citadel_committee_approved("main", vendor):
            raise UserError(_("لم تعتمد لجنة البت والمفاضلة الترسية على %s بعد.""\n\nالحل: اضغط «ترسية» تحت المورد ليُرسل القرار للأعضاء، وانتظر اعتماد جميع الأعضاء (خانة «بانتظار»)، ثم اضغط «تطبيق القرار».", vendor.partner_id.display_name))
        self._apply_vendor_to_order(vendor)
        self._citadel_mark_applied()
        self.message_post(body=_("تم تطبيق المورد %(vendor)s على طلب الشراء %(rfq)s", vendor=vendor.partner_id.display_name, rfq=self.order_id.name))
        return self.get_table_data()

    def action_apply_item_award(self):
        """Apply the per-item award: one purchase order per winning vendor, each line at its full quantity.

        One winner for all items updates the request in place (like a single-vendor award). Several
        winners get a new order each, and the request is cancelled (it keeps the comparison history).
        """
        self.ensure_one()
        self._check_can_apply()
        if self._citadel_paper_mode():
            self._citadel_paper_record_decision("item")
        if not self._citadel_committee_approved("item"):
            raise UserError(_("لم تعتمد لجنة البت والمفاضلة الترسية بالبند بعد.""\n\nالحل: اضغط «ترسية بالبند» ليُرسل القرار للأعضاء، وبعد اعتماد جميع الأعضاء اضغط «تطبيق الترسية بالبند»."))
        self._citadel_check_decision("item")
        awards = self._citadel_item_award_lines()
        vendors = awards.vendor_id.sorted("sequence")
        if len(vendors) == 1:
            self._apply_vendor_to_order(vendors)
            orders = self.order_id
        else:
            orders = self.env["purchase.order"]
            for vendor in vendors:
                orders |= self._create_order_for_vendor(vendor, awards.filtered(lambda line, vendor=vendor: line.vendor_id == vendor))
            self.order_id.button_cancel()
            self.order_id.message_post(body=_("أُلغي الطلب بعد الترسية بالبند، وحلّت محله: %s", ", ".join(orders.mapped("name"))))
        self._citadel_mark_applied()
        self.message_post(body=_(
            "تم تطبيق الترسية بالبند. أوامر الشراء: %s",
            ", ".join("%s (%s)" % (order.name, order.partner_id.display_name) for order in orders),
        ))
        if len(orders) == 1:
            return {
                "type": "ir.actions.act_window",
                "res_model": "purchase.order",
                "res_id": orders.id,
                "view_mode": "form",
                "views": [(False, "form")],
            }
        return {
            "type": "ir.actions.act_window",
            "name": _("أوامر شراء الترسية بالبند"),
            "res_model": "purchase.order",
            "view_mode": "list,form",
            "views": [(False, "list"), (False, "form")],
            "domain": [("id", "in", orders.ids)],
        }

    def _citadel_mark_applied(self):
        self.state = "applied"
        self._citadel_authority_complete()

    def _get_vendor_for_action(self, vendor_id):
        vendor = self.env["purchase.alternative.vendor"].browse(vendor_id).exists()
        if not vendor or vendor.comparison_id != self:
            raise UserError(_("المورد غير موجود أو لا يتبع هذه المقارنة.""\n\nالحل: اضغط «تحديث» لإعادة تحميل المقارنة، ثم أعد المحاولة."))
        if vendor.is_reference:
            raise UserError(_("عمود «لجنة تسعير (استرشادي)» للمقارنة فقط ولا يمكن الترسية عليه.""\n\nالحل: اختر «ترسية» تحت أحد الموردين الفعليين."))
        if not vendor.partner_id:
            raise UserError(_("لم يُحدد المورد في هذا العمود.""\n\nالحل: اختر المورد من القائمة أعلى العمود، ثم أعد المحاولة."))
        return vendor

    def _apply_vendor_to_order(self, vendor):
        """Award the whole request to ``vendor``: its prices on the requested quantities."""
        self.order_id.write(
            {
                "partner_id": vendor.partner_id.id,
                "date_planned": vendor.date_planned or self.order_id.date_planned,
                **({"payment_term_id": vendor.payment_term_id.id} if vendor.payment_term_id else {}),
            }
        )
        for line in vendor.line_ids:
            order_line = line.purchase_order_line_id
            order_line.write(
                {
                    "price_unit": line.price_unit,
                    "date_planned": vendor.date_planned or order_line.date_planned,
                }
            )

    def _create_order_for_vendor(self, vendor, offer_lines):
        """New purchase order for ``vendor`` with the request lines it won, at their full quantity."""
        new_order = self.env["purchase.order"].with_context(default_requisition_id=False).create(
            self._prepare_award_order_vals(vendor)
        )
        for offer in offer_lines:
            old_line = offer.purchase_order_line_id
            new_line_vals = old_line.copy_data({"order_id": new_order.id})[0]
            for copied_link_field in ("invoice_lines", "move_ids", "move_dest_ids", "fuel_delivery_line_ids"):
                new_line_vals.pop(copied_link_field, None)
            if "requisition_agreement_line_id" in old_line._fields:
                # Awarded lines keep the request source, so they keep its tracking ID.
                new_line_vals["requisition_agreement_line_id"] = old_line.requisition_agreement_line_id.id
            new_line_vals.update(
                {
                    "order_id": new_order.id,
                    "product_qty": old_line.product_qty,
                    "price_unit": offer.price_unit,
                    "date_planned": vendor.date_planned or old_line.date_planned,
                }
            )
            self.env["purchase.order.line"].create(new_line_vals)
        return new_order

    def _prepare_award_order_vals(self, vendor):
        source_order = self.order_id
        vals = {
            "partner_id": vendor.partner_id.id,
            "company_id": source_order.company_id.id,
            "currency_id": source_order.currency_id.id,
            "origin": source_order.origin or source_order.name,
            "user_id": source_order.user_id.id or self.env.user.id,
            "date_order": source_order.date_order,
            "date_planned": vendor.date_planned or source_order.date_planned,
            "is_fuel_po": source_order.is_fuel_po if "is_fuel_po" in source_order._fields else False,
            "alternative_source_comparison_id": self.id,
        }
        optional_fields = [
            "requisition_agreement_id",
            "picking_type_id",
            "payment_term_id",
            "fiscal_position_id",
            "dest_address_id",
            "incoterm_id",
            "incoterm_location",
            "note",
        ]
        for field_name in optional_fields:
            if field_name in source_order._fields and source_order[field_name]:
                value = source_order[field_name]
                vals[field_name] = value.id if source_order._fields[field_name].type == "many2one" else value
        if vendor.payment_term_id:
            vals["payment_term_id"] = vendor.payment_term_id.id
        return {key: value for key, value in vals.items() if value is not False}


class PurchaseAlternativeVendor(models.Model):
    _name = "purchase.alternative.vendor"
    _description = "مورد مقارنة العروض"
    _order = "sequence, id"
    _check_company_auto = True

    comparison_id = fields.Many2one(
        "purchase.alternative.comparison",
        string="المقارنة",
        required=True,
        ondelete="cascade",
        index=True,
        check_company=True,
    )
    company_id = fields.Many2one(string="الجهة", related="comparison_id.company_id", store=True, readonly=True)
    currency_id = fields.Many2one(string="العملة", related="comparison_id.currency_id", store=True, readonly=True)
    partner_id = fields.Many2one(
        "res.partner",
        string="المورد",
        domain="[('supplier_rank', '>', 0), '|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        check_company=True,
    )
    date_planned = fields.Datetime(string="ميعاد التسليم")
    payment_term_id = fields.Many2one(
        "account.payment.term", string="شروط الدفع", check_company=True,
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
    )
    is_original = fields.Boolean(string="المورد الأصلي", copy=False)
    is_reference = fields.Boolean(
        string="لجنة تسعير (استرشادي)", copy=False,
        help="عمود أسعار لجنة التسعير الداخلية للاسترشاد فقط: لا يدخل في المفاضلة أو أفضل سعر أو الترسية.",
    )
    sequence = fields.Integer(string="التسلسل", default=10)
    line_ids = fields.One2many(
        "purchase.alternative.line",
        "vendor_id",
        string="بنود العروض",
        copy=False,
    )
    amount_total = fields.Monetary(string="إجمالي العرض", compute="_compute_amount_total", currency_field="currency_id")
    missing_item_count = fields.Integer(
        string="أصناف بلا سعر", compute="_compute_amount_total",
        help="عدد الأصناف التي لم يُدخل لها سعر في عرض هذا المورد (عرض ناقص).",
    )

    @api.constrains("is_reference", "is_original", "comparison_id")
    def _check_reference(self):
        for vendor in self.filtered("is_reference"):
            if vendor.is_original:
                raise ValidationError(_("لا يمكن جعل عمود مورد طلب الشراء الأصلي عموداً للجنة التسعير.""\n\nالحل: أضف عموداً جديداً من «إضافة مورد» واختر فيه «لجنة تسعير (استرشادي)»."))
            if len(vendor.comparison_id.vendor_ids.filtered("is_reference")) > 1:
                raise ValidationError(_("يوجد أكثر من عمود «لجنة تسعير (استرشادي)» في المقارنة.""\n\nالحل: اترك عموداً واحداً فقط للجنة التسعير، وغيّر الآخر إلى مورد."))

    def _citadel_label(self):
        self.ensure_one()
        return "لجنة تسعير" if self.is_reference else (self.partner_id.name or "")

    @api.depends("line_ids.price_subtotal", "line_ids.price_unit")
    def _compute_amount_total(self):
        for vendor in self:
            vendor.amount_total = sum(vendor.line_ids.mapped("price_subtotal"))
            vendor.missing_item_count = len(vendor.line_ids.filtered(lambda line: not line._is_priced()))

    def _table_values(self):
        self.ensure_one()
        return {
            "id": self.id,
            "partner_id": self.partner_id.id,
            "partner": "لجنة تسعير" if self.is_reference else (self.partner_id.display_name or ""),
            "is_reference": self.is_reference,
            "date_planned": fields.Datetime.to_string(self.date_planned) if self.date_planned else "",
            "payment_term_id": self.payment_term_id.id,
            "payment_term": self.payment_term_id.display_name or "",
            "is_original": self.is_original,
            "amount_total": self.amount_total,
            "missing_item_count": self.missing_item_count,
        }


class PurchaseAlternativeLine(models.Model):
    _name = "purchase.alternative.line"
    _description = "بند مقارنة العروض"
    _order = "purchase_order_line_id, vendor_id"
    _check_company_auto = True

    comparison_id = fields.Many2one(
        "purchase.alternative.comparison",
        string="المقارنة",
        required=True,
        ondelete="cascade",
        index=True,
        check_company=True,
    )
    vendor_id = fields.Many2one(
        "purchase.alternative.vendor",
        string="المورد",
        required=True,
        ondelete="cascade",
        index=True,
        check_company=True,
    )
    company_id = fields.Many2one(string="الجهة", related="comparison_id.company_id", store=True, readonly=True)
    currency_id = fields.Many2one(string="العملة", related="comparison_id.currency_id", store=True, readonly=True)
    purchase_order_line_id = fields.Many2one(
        "purchase.order.line",
        string="بند طلب الشراء الأصلي",
        required=True,
        ondelete="cascade",
        index=True,
        check_company=True,
    )
    product_id = fields.Many2one(string="الصنف", related="purchase_order_line_id.product_id", store=True, readonly=True)
    requested_qty = fields.Float(string="الكمية المطلوبة", related="purchase_order_line_id.product_qty", readonly=True)
    product_uom_id = fields.Many2one(string="الوحدة", related="purchase_order_line_id.uom_id", readonly=True)
    price_unit = fields.Float(string="سعر الوحدة", digits="Product Price", default=0.0)
    price_subtotal = fields.Monetary(
        string="الإجمالي", compute="_compute_price_subtotal", currency_field="currency_id", store=True,
        help="سعر الوحدة × الكمية المطلوبة (لا تُقسم الكمية بين الموردين).",
    )
    is_awarded = fields.Boolean(
        string="مُرسى عليه", copy=False,
        help="اختيار اللجنة لهذا المورد في الترسية بالبند. إن لم يُختر مورد للصنف يُرسى على أقل سعر.",
    )

    _vendor_order_line_unique = models.Constraint(
        "unique(vendor_id, purchase_order_line_id)",
        "Each vendor can have only one offer cell per original RFQ line.",
    )
    _one_award_per_item = models.UniqueIndex(
        "(purchase_order_line_id) WHERE is_awarded",
        "لا يُرسى الصنف إلا على مورد واحد بكامل الكمية.",
    )

    @api.constrains("price_unit", "comparison_id", "vendor_id", "purchase_order_line_id")
    def _check_offer(self):
        for line in self:
            if not math.isfinite(line.price_unit) or line.price_unit < 0:
                raise ValidationError(_("السعر بالسالب.""\n\nالحل: أدخل صفراً أو رقماً موجباً."))
            if line.vendor_id.comparison_id != line.comparison_id or line.purchase_order_line_id.order_id != line.comparison_id.order_id:
                raise ValidationError(_("المورد أو بند الطلب لا يتبع هذه المقارنة.""\n\nالحل: اضغط «تحديث» لإعادة تحميل المقارنة، ثم أعد الإدخال."))

    @api.depends("purchase_order_line_id.product_qty", "price_unit")
    def _compute_price_subtotal(self):
        for line in self:
            line.price_subtotal = line.purchase_order_line_id.product_qty * line.price_unit

    def _is_priced(self):
        """A price of zero means the vendor did not quote this item."""
        self.ensure_one()
        return float_compare(self.price_unit, 0.0, precision_digits=self.env["decimal.precision"].precision_get("Product Price")) > 0

    def _table_cell_values(self):
        self.ensure_one()
        return {
            "id": self.id,
            "vendor_id": self.vendor_id.id,
            "is_reference": self.vendor_id.is_reference,
            "purchase_order_line_id": self.purchase_order_line_id.id,
            "requested_qty": self.requested_qty,
            "price_unit": self.price_unit,
            "subtotal": self.price_subtotal,
        }
