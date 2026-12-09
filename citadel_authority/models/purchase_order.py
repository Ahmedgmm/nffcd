from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class PurchaseOrder(models.Model):
    _name = "purchase.order"
    _inherit = ["purchase.order", "citadel.authority.mixin", "citadel.committee.mixin"]
    _citadel_committee_type = "receipt"

    _citadel_guard_fields = {
        "company_id", "partner_id", "currency_id", "date_order", "order_line",
        "payment_term_id", "fiscal_position_id", "user_id",
        "citadel_committee_id", "picking_type_id",
    }

    citadel_request_department_id = fields.Many2one(
        "hr.department", string="القسم الطالب للشراء", tracking=True, check_company=True,
        default=lambda self: self.env.user.employee_ids.filtered(
            lambda employee: employee.company_id == self.env.company
        )[:1].department_id,
        help="يُملأ تلقائياً من قسم المستخدم. يُطبع في خانة «القسم الطالب للشراء».",
    )
    citadel_purchase_purpose = fields.Char(string="الغرض من الشراء", tracking=True)
    citadel_purchase_method = fields.Selection(
        [
            ("public_tender", "مناقصة عامة"),
            ("limited_tender", "مناقصة محدودة"),
            ("practice", "ممارسة"),
            ("direct", "الأمر المباشر"),
        ],
        string="طريقة الشراء", tracking=True,
    )
    citadel_committee_id = fields.Many2one(
        string="لجنة الفحص والاستلام", copy=False, tracking=True,
        default=lambda self: self._citadel_committee_default(),
        domain="[('committee_type', '=', 'receipt'), ('company_id', '=', company_id)]",
        help="تُختار تلقائياً لجنة الفحص والاستلام الدائمة للجهة؛ غيّرها إن لزم.",
    )
    citadel_pricing_decision_ids = fields.One2many(
        "citadel.committee.decision", "res_id", string="محاضر لجنة التسعير", copy=False,
        domain=[("res_model", "=", "purchase.order"), ("committee_type", "=", "pricing")],
    )
    citadel_pricing_decision_count = fields.Integer(compute="_compute_citadel_pricing_decision_count")
    citadel_receipt_manager_id = fields.Many2one(
        "res.users", string="مسؤول المخزن", compute="_compute_citadel_receipt_manager",
    )
    citadel_needs_receipt_committee = fields.Boolean(compute="_compute_citadel_needs_receipt_committee")

    @api.depends("citadel_pricing_decision_ids")
    def _compute_citadel_pricing_decision_count(self):
        for order in self:
            order.citadel_pricing_decision_count = len(order.citadel_pricing_decision_ids)

    @api.depends("picking_type_id.warehouse_id.citadel_receipt_manager_id")
    def _compute_citadel_receipt_manager(self):
        for order in self:
            order.citadel_receipt_manager_id = order.sudo().picking_type_id.warehouse_id.citadel_receipt_manager_id

    @api.depends("order_line.product_id.type", "picking_type_id.warehouse_id.citadel_receipt_manager_id")
    def _compute_citadel_needs_receipt_committee(self):
        """Warehouses opt in by naming a receipt manager; goods received there need a committee."""
        for order in self:
            order.citadel_needs_receipt_committee = bool(order.citadel_receipt_manager_id) and any(
                product.type == "consu" for product in order.order_line.product_id
            )

    # ------------------------------------------------------------------
    # Purchase workflow prerequisites
    # ------------------------------------------------------------------
    METHOD_CEILING_FIELDS = {
        "direct": "citadel_ceiling_direct",
        "practice": "citadel_ceiling_practice",
        "limited_tender": "citadel_ceiling_limited",
    }

    def _citadel_method_for_amount(self, amount):
        """Cheapest purchase method whose bylaw ceiling covers the amount."""
        self.ensure_one()
        for method in ("direct", "practice", "limited_tender"):
            ceiling = self.company_id[self.METHOD_CEILING_FIELDS[method]]
            if not ceiling or amount <= ceiling:
                return method
        return "public_tender"

    def _citadel_check_method_ceiling(self):
        """P2a-2 S1: block an order above the bylaw ceiling of its purchase method."""
        labels = dict(self._fields["citadel_purchase_method"].selection)
        for order in self:
            field = self.METHOD_CEILING_FIELDS.get(order.citadel_purchase_method)
            ceiling = field and order.company_id[field]
            if not ceiling:
                continue
            amount = order.currency_id._convert(
                order.amount_total, order.company_id.currency_id, order.company_id,
                order.date_order or fields.Date.context_today(order))
            if order.company_id.currency_id.compare_amounts(amount, ceiling) > 0:
                raise UserError(_(
                    "المشكلة: قيمة %(order)s (%(amount)s) أكبر من الحد المسموح لطريقة «%(method)s» (%(ceiling)s) حسب لائحة المشتريات."
                    "\n\nالحل: غيّر «طريقة الشراء» إلى «%(suggest)s» (لا يجوز تجزئة الشراء للنزول تحت الحد).",
                    order=order.name, amount="{:,.2f}".format(amount), ceiling="{:,.2f}".format(ceiling),
                    method=labels[order.citadel_purchase_method],
                    suggest=labels[order._citadel_method_for_amount(amount)],
                ))

    def _citadel_purchase_prerequisites(self):
        """Raise when the order is not ready to be submitted or confirmed."""
        self._citadel_check_method_ceiling()
        for order in self:
            committee = order.citadel_pricing_decision_ids.sorted("id", reverse=True)[:1]
            if not committee:
                continue
            if not committee.signed_attachment_ids:
                raise UserError(_(
                    "لم يُرفق محضر لجنة التسعير %(committee)s موقعاً على طلب الشراء %(order)s."
                    "\n\nالحل: اضغط «لجنة التسعير»، اطبع المحضر ووقّعه من الأعضاء، ثم أرفق الصورة الموقعة في خانة المحضر الموقع.",
                    committee=committee.name, order=order.name,
                ))
            unpriced = order.order_line.filtered(
                lambda line: not line.display_type and line.product_id and line.price_unit <= 0
            )
            if unpriced:
                raise UserError(_(
                    "لم تُدخل أسعار لجنة التسعير في طلب الشراء %(order)s للأصناف: %(products)s."
                    "\n\nالحل: اكتب سعر الوحدة لكل صنف في بنود الطلب (السعر الذي قدّرته اللجنة)، ثم أعد المحاولة.",
                    order=order.name, products=", ".join(unpriced.product_id.mapped("display_name")),
                ))

    def _citadel_receipt_excluded_users(self):
        self.ensure_one()
        return self._citadel_authority_requester() | self.citadel_receipt_manager_id

    def _citadel_check_receipt_committee(self):
        for order in self.filtered("citadel_needs_receipt_committee"):
            if not order.citadel_committee_id:
                raise UserError(_(
                    "لم تُحدد لجنة الفحص والاستلام لطلب الشراء %s."
                    "\n\nالحل: اختر اللجنة في خانة «لجنة الفحص والاستلام» في الطلب. إن لم توجد لجنة دائمة فأنشئها من «الصلاحيات ← اللجان».",
                    order.name,
                ))
            if not order.citadel_receipt_manager_id:
                raise UserError(_(
                    "لم يُحدد مسؤول المخزن (اعتماد الاستلام) للمخزن %s."
                    "\n\nالحل: المخزون ← الإعدادات ← المخازن: افتح المخزن وحدد «مسؤول المخزن (اعتماد الاستلام)»، ثم أعد المحاولة.",
                    order.picking_type_id.warehouse_id.display_name or "-",
                ))
            order._citadel_committee_check(excluded_users=order._citadel_receipt_excluded_users(), need_users=True)

    def _citadel_prepare_submission(self):
        """Raise when the order is not ready to be submitted or confirmed."""
        candidates = self.filtered(lambda order: order.state in ("draft", "sent"))
        candidates._citadel_purchase_prerequisites()
        candidates._citadel_check_receipt_committee()

    def action_open_pricing_committee(self):
        self.ensure_one()
        self._citadel_committee_check_new("pricing")
        decision = self.citadel_pricing_decision_ids.sorted("id", reverse=True)[:1]
        return {
            "type": "ir.actions.act_window",
            "name": _("لجنة تسعير"),
            "res_model": "citadel.committee.decision",
            "view_mode": "form",
            "views": [(self.env.ref("citadel_authority.view_citadel_committee_decision_pricing_form").id, "form")],
            "res_id": decision.id or False,
            "target": "new",
            "context": self._citadel_pricing_context(),
        }

    def _citadel_pricing_context(self):
        return {
            "default_res_model": self._name, "default_res_id": self.id, "default_committee_type": "pricing",
            "default_company_id": self.company_id.id,
            "default_committee_id": self.env["citadel.committee"]._citadel_standing("pricing", self.company_id).id,
            "default_purpose": "تقدير القيمة السوقية العادلة للأصناف الواردة بطلب الشراء",
        }

    def action_view_pricing_committees(self):
        self.ensure_one()
        if not self.citadel_pricing_decision_ids:
            return self.action_open_pricing_committee()
        return {
            "type": "ir.actions.act_window",
            "name": _("لجان التسعير"),
            "res_model": "citadel.committee.decision",
            "view_mode": "list,form",
            "views": [(False, "list"), (self.env.ref("citadel_authority.view_citadel_committee_decision_pricing_form").id, "form")],
            "domain": [("res_model", "=", self._name), ("res_id", "=", self.id), ("committee_type", "=", "pricing")],
            "context": self._citadel_pricing_context(),
        }

    # Committee engine hooks: pricing minutes only while the order is a draft.
    def _citadel_committee_check_new(self, committee_type):
        if committee_type == "pricing" and self.state not in ("draft", "sent"):
            raise UserError(_("لا يمكن تشكيل لجنة التسعير أو تعديلها إلا لطلب شراء في حالة «طلب عرض سعر» (مسودة) أو «تم الإرسال».\n\nالحل: شكّل اللجنة قبل تأكيد الطلب. إن كان الطلب مؤكداً فألغِه ثم أعده إلى مسودة وشكّل اللجنة."))

    def _citadel_committee_check_editable(self, decision):
        self._citadel_committee_check_new(decision.committee_type)

    def _citadel_committee_report_lines(self):
        self.ensure_one()
        return self.order_line.filtered(lambda line: not line.display_type and line.product_id)

    def _citadel_committee_report(self, decision):
        return "citadel_authority.action_report_pricing_committee" if decision.committee_type == "pricing" else False

    def action_citadel_request_approval(self):
        self._citadel_prepare_submission()
        return super().action_citadel_request_approval()

    def _citadel_assign_receipt_committee(self):
        for order in self.filtered("citadel_committee_id"):
            pickings = order.sudo().picking_ids.filtered(
                lambda picking: picking.picking_type_code == "incoming"
                and picking.state not in ("done", "cancel")
                and not picking.citadel_committee_id
            )
            # The warehouse manager starts the committee approval after entering the received quantities.
            pickings.with_context(citadel_skip_invalidation=True).write({"citadel_committee_id": order.citadel_committee_id.id})

    def button_approve(self, force=False):
        result = super().button_approve(force=force)
        self.filtered(lambda order: order.state == "purchase")._citadel_assign_receipt_committee()
        return result

    def _citadel_report_lang(self):
        return "ar_001" if self.env["res.lang"]._lang_get("ar_001") else self.env.lang

    # ------------------------------------------------------------------
    # Purchase request (طلب شراء) printout
    # ------------------------------------------------------------------
    def _citadel_request_lines(self):
        self.ensure_one()
        return self.order_line.filtered(lambda line: not line.display_type and line.product_id)

    def _citadel_stock_balance(self, line):
        """Text for the 'رصيد المخزن' column: on-hand quantity in the receiving warehouse."""
        product = line.product_id
        if product.type != "consu" or not getattr(product, "is_storable", True):
            return "-"
        warehouse = self.sudo().picking_type_id.warehouse_id
        quantity = product.sudo().with_context(warehouse_id=warehouse.id).qty_available if warehouse else 0.0
        if line.uom_id and product.uom_id and line.uom_id != product.uom_id:
            quantity = product.uom_id._compute_quantity(quantity, line.uom_id)
        return "لا يوجد" if not quantity else "%g" % round(quantity, 2)

    def _citadel_line_notes(self, line):
        name = (line.name or "").strip()
        product_name = line.product_id.display_name or ""
        return "" if not name or name == product_name or name in product_name else name

    def _nffcd_amount_words(self, amount):
        self.ensure_one()
        try:
            text = self.currency_id.with_context(lang="ar_001").amount_to_text(amount)
            subunit = self.currency_id.currency_subunit_label
            return text.replace(subunit, "قرش") if subunit else text
        except Exception:  # noqa: BLE001 - num2words may be missing
            return ""

    def _citadel_estimated_value(self):
        self.ensure_one()
        return self.amount_total

    def _citadel_request_date(self):
        self.ensure_one()
        value = self.create_date or self.date_order
        return fields.Date.context_today(self, value).strftime("%d/%m/%Y") if value else ""

    def _citadel_report_info(self):
        """Purchase-request header shared by the request and committee minutes."""
        self.ensure_one()
        requester = self._citadel_authority_requester()
        employee = requester.sudo().employee_ids.filtered(lambda item: item.company_id == self.company_id)[:1]
        department = self.citadel_request_department_id or employee.department_id
        return {
            "department": department.name or "",
            "requester": employee.name or requester.name or "",
            "purpose": self.citadel_purchase_purpose or "",
            "method": dict(self._fields["citadel_purchase_method"].selection).get(self.citadel_purchase_method, ""),
            "estimated": self._citadel_estimated_value(),
            "date": self._citadel_request_date(),
        }

    def _citadel_report_committees(self):
        """Members for the 'تشكيل اللجان' section: pricing committee and alternatives committee."""
        self.ensure_one()
        pricing = self.citadel_pricing_decision_ids.sorted("id", reverse=True)[:1]
        evaluation_members = self.env["hr.employee"]
        if "alternative_comparison_ids" in self._fields:
            comparison = (self.alternative_comparison_ids | self.alternative_source_comparison_id)[:1].sudo()
            evaluation_members = comparison._citadel_committee_members() if comparison else evaluation_members
        return pricing._citadel_members(), evaluation_members

    def action_citadel_print_purchase_request(self):
        return self.env.ref("citadel_authority.action_report_purchase_request").report_action(self)
    _citadel_amount_fields = {"order_line", "currency_id"}

    def _citadel_authority_document_type(self):
        return "purchase_order"

    def _citadel_authority_amount(self):
        self.ensure_one()
        return abs(self.amount_total)

    def _citadel_authority_currency(self):
        return self.currency_id

    def _citadel_authority_date(self):
        return self.date_order.date() if self.date_order else fields.Date.context_today(self)

    def _citadel_authority_requester(self):
        return self.user_id or self.create_uid

    def _citadel_authority_manager_users(self):
        return self.sudo().user_id.employee_id.parent_id.user_id

    def _citadel_authority_fingerprint_values(self):
        self.ensure_one()
        return {
            **super()._citadel_authority_fingerprint_values(),
            "partner_id": self.partner_id.id,
            "currency_id": self.currency_id.id,
            "date_order": fields.Datetime.to_string(self.date_order) if self.date_order else False,
            "receipt_committee": sorted(self.citadel_committee_id.member_ids.ids),
            "picking_type_id": self.picking_type_id.id,
            "lines": [
                [line.product_id.id, line.product_qty, line.uom_id.id, line.price_unit, sorted(line.tax_ids.ids)]
                for line in self.order_line.sorted(lambda item: (item.sequence, item.id))
            ],
        }

    def button_confirm(self):
        if not self.env.context.get("citadel_business_action"):
            self._citadel_prepare_submission()
        candidates = self.filtered(lambda order: order.state in ("draft", "sent"))
        allowed = candidates.filtered(lambda order: order._citadel_authority_gate())
        (candidates - allowed)._citadel_authority_notify_blocked()
        untouched = self - candidates
        actionable = (allowed | untouched).with_context(citadel_business_action=True)
        result = super(PurchaseOrder, actionable).button_confirm() if actionable else True
        allowed.filtered(lambda order: order.state in ("purchase", "done", "to approve"))._citadel_authority_complete()
        return result

    _citadel_auto_execute = True

    def _citadel_authority_on_final_approval(self):
        """Confirm the order automatically after its last approval, as the requester."""
        for order in self.sudo():
            if order.state not in ("draft", "sent"):
                continue
            requester = order._citadel_authority_requester()
            as_requester = self.browse(order.id).with_user(requester).with_company(order.company_id)
            reason = False
            try:
                with self.env.cr.savepoint():
                    as_requester.button_confirm()
                    if order.state not in ("purchase", "done", "to approve"):
                        raise UserError(_("يحتاج الطلب إلى خطوة إضافية قبل التأكيد."))
            except (UserError, ValidationError, AccessError) as error:
                reason = error.args[0] if error.args else str(error)
            if reason:
                note = _(
                    "اكتملت جميع اعتمادات %(order)s لكن تعذّر تأكيده تلقائياً: %(reason)s"
                    "\n\nالحل: يفتح مقدّم الطلب %(requester)s الطلب ويعالج السبب أعلاه، ثم يضغط «تأكيد الطلب».",
                    order=order.name, reason=reason, requester=requester.display_name,
                )
                order.message_post(body=note)
                order.activity_schedule(
                    "mail.mail_activity_data_todo", user_id=requester.id,
                    summary=_("أكمل تأكيد طلب الشراء %s", order.name), note=note,
                )
                continue
            order.message_post(body=_(
                "تم تأكيد طلب الشراء تلقائياً بعد اكتمال جميع الاعتمادات، باسم مقدّم الطلب %s.",
                requester.display_name,
            ))
        return True

    def button_cancel(self):
        result = super().button_cancel()
        self.filtered(lambda order: order.state == "cancel")._citadel_authority_cancel_open()
        return result


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    def _citadel_invalidate_orders(self, orders):
        if self.env.context.get("citadel_business_action"):
            return
        for order in orders:
            request = order.sudo().citadel_authority_request_id
            if request.state in ("pending", "approved"):
                request.with_context(citadel_actor_id=self.env.uid)._citadel_cancel(
                    "invalidated", "Purchase order lines changed."
                )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._citadel_invalidate_orders(lines.order_id)
        return lines

    def write(self, vals):
        orders = self.order_id
        result = super().write(vals)
        self._citadel_invalidate_orders(orders | self.order_id)
        return result

    def unlink(self):
        orders = self.order_id
        result = super().unlink()
        self._citadel_invalidate_orders(orders)
        return result

