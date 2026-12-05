# -*- coding: utf-8 -*-
"""«بضاعة الأمانات» (P3a-2 S3) — consignment goods of productive families sold in the exhibitions.

Ahmed 2026-12-03: normal purchasing (NOT Odoo's stock owner). A purchase order of type «أمانات»:
- payment term «أمانة – 3 شهور», received straight into an exhibition location;
- its own Authority purchase_order policy (domain on the type, المدير التنفيذي للمعارض), created per company;
- products in category «بضاعة أمانات» (25% margin, own stock valuation account «مخزون بضاعة أمانات»).
Then: sold → partial payment (≥100 ج) · before the 3-month date → purchase return + vendor credit note →
pay the rest · before the fiscal-year end everything is cleared. The statement «كشف حساب بضاعة الأمانات»
shows per family and product: received / sold / returned / on hand / billed / paid / due + due date.
"""
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

CONSIGNMENT = "consignment"
TERM_NAME = "أمانة – 3 شهور"
ACCOUNT_NAME = "مخزون بضاعة أمانات"
MARGIN = 25.0
REMIND_DAYS = 14
MIN_PAYMENT = 100.0
REMIND_SUMMARY = "بضاعة أمانات: رد غير المباع للأسرة وسداد الباقي"
FY_SUMMARY = "بضاعة أمانات: تصفية كل الأمانات قبل نهاية السنة المالية"


class StockLocationConsignmentSetup(models.Model):
    _inherit = "stock.location"

    @api.model
    def _nffcd_accounting_manager_role(self, company):
        """Ahmed 2026-12-03: consignment orders are approved by the accounting manager for now
        (group «المحاسبة: المدير»); reuse any role of that group in the company."""
        group = self.env.ref("account.group_account_manager")
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = Role.search([("company_id", "=", company.id), ("resolver", "=", "group"), ("group_id", "=", group.id)], limit=1)
        # an «ACC_MANAGER» role already set up by purchasing (e.g. named users) is reused, not duplicated
        role = role or Role.search([("company_id", "=", company.id), ("code", "=", "ACC_MANAGER")], limit=1)
        if not role:
            role = Role.create({
                "name": "مدير الحسابات", "code": "ACC_MANAGER", "company_id": company.id,
                "resolver": "group", "group_id": group.id,
                "description": "مستخدمو مجموعة «المحاسبة: المدير» في الجهة.",
            })
        elif not role.active:
            role.active = True
        return role

    @api.model
    def _nffcd_exh_executive_role(self, company):
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = Role.search([("code", "=", "EXH_EXECUTIVE"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = Role.create({
                "name": "المدير التنفيذي", "code": "EXH_EXECUTIVE", "company_id": company.id,
                "resolver": "group", "group_id": self.env.ref("nffcd_warehouse_Plus.group_exhibition_executive").id,
                "description": "مستخدمو مجموعة «المعارض: المدير التنفيذي» في الجهة.",
            })
        elif not role.active:
            role.active = True
        return role

    @api.model
    def _nffcd_consignment_account(self, company):
        """«مخزون بضاعة أمانات»: next free code after the company's main stock valuation account."""
        Account = self.env["account.account"].sudo().with_company(company)
        # reuse one visible to the company (its own or a parent's)
        account = Account.search([("company_ids", "parent_of", company.id), ("name", "=", ACCOUNT_NAME)], limit=1)
        if account:
            return account
        main = company.account_stock_valuation_id
        if not main:
            raise UserError(_("لا يوجد حساب تقييم مخزون في %s.\n\nالحل: اطلب من المحاسب تحديد «حساب تقييم المخزون» "
                              "من المحاسبة ← الإعدادات، ثم أعد المحاولة.", company.name))
        # codes must be unique in the whole company tree (root + branches)
        # Clean chart (1-5): the main valuation account sits in the inventory group (114 «المخزون» → 1141);
        # the consignment stock is its sibling with a one-digit segment (1142, 1143, ...), never zero.
        tree = self.env["res.company"].sudo().search([("id", "child_of", company.root_id.id)])
        prefix = main.code[:-1]
        for digit in "123456789":
            code = prefix + digit
            if not any(Account.with_company(c).search_count([("company_ids", "in", c.id), ("code", "=", code)])
                       for c in tree):
                break
        else:
            raise UserError(_("لا يوجد رقم فاضي لحساب «%(name)s» داخل مجموعة المخزون %(group)s.\n\nالحل: اطلب من المحاسب "
                              "إنشاء الحساب يدوياً باسم «%(name)s» ثم أعد المحاولة.", name=ACCOUNT_NAME, group=prefix))
        return Account.create({
            "code": code, "name": ACCOUNT_NAME, "account_type": main.account_type,
            "company_ids": [(6, 0, company.ids)],
            "account_stock_variation_id": main.account_stock_variation_id.id,
        })

    @api.model
    def _nffcd_consignment_setup(self, company):
        """Idempotent per company: payment term, category accounts, Authority policy. Returns a dict."""
        company = company.sudo()
        Term = self.env["account.payment.term"].sudo()
        term = Term.search([("name", "=", TERM_NAME), ("company_id", "in", (company.id, False))], limit=1)
        if not term:
            term = Term.create({"name": TERM_NAME, "company_id": company.id, "line_ids": [
                (0, 0, {"value": "percent", "value_amount": 100.0, "delay_type": "days_after", "nb_days": 90})]})

        category = self.env.ref("nffcd_warehouse_Plus.product_category_consignment").sudo().with_company(company)
        account = self._nffcd_consignment_account(company)
        vals = {}
        if category.property_stock_valuation_account_id != account:
            vals["property_stock_valuation_account_id"] = account.id
        if category.property_cost_method != "fifo":
            vals["property_cost_method"] = "fifo"
        if category.property_valuation != "real_time":
            vals["property_valuation"] = "real_time"
        if "nffcd_profit_margin" in category._fields and not category.nffcd_use_margin:
            vals.update({"nffcd_use_margin": True, "nffcd_profit_margin": MARGIN})
        if vals:
            category.write(vals)

        # batches («أرقام الدفعات») let two families supply the same product (standard Inventory setting)
        lots, users = self.env.ref("stock.group_production_lot"), self.env.ref("base.group_user")
        if lots not in users.implied_ids:
            users.sudo().write({"implied_ids": [(4, lots.id)]})

        Policy = self.env["citadel.authority.policy"].sudo().with_context(active_test=False)
        reference = "EXH_CONSIGNMENT_%s" % company.id
        policy = Policy.search([("reference", "=", reference), ("company_id", "=", company.id)], limit=1)
        if not policy:
            policy = Policy.create({
                "name": "أمر شراء بضاعة أمانات - اعتماد مدير الحسابات",
                "reference": reference, "company_id": company.id, "document_type": "purchase_order",
                "apply_to_child_companies": False, "sequence": 1,
                "domain": "[('nffcd_order_kind', '=', 'consignment')]",
                "step_ids": [(0, 0, {"sequence": 10, "role_id": self._nffcd_accounting_manager_role(company).id,
                                     "approval_mode": "any"})],
            })
        elif not policy.active:
            policy.active = True
        warehouse = self._nffcd_exh_warehouse(company)
        return {"term": term, "category": category, "account": account, "policy": policy,
                "picking_type": warehouse.in_type_id, "warehouse": warehouse}


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    nffcd_order_kind = fields.Selection(
        [("normal", "عادي"), (CONSIGNMENT, "أمانات")], string="نوع الأمر", default="normal", required=True,
        tracking=True, help="«أمانات»: بضاعة أسر منتجة تُباع في المعارض وتُسدد بعد البيع أو تُرد خلال 3 شهور.")
    nffcd_exhibition_location_id = fields.Many2one(
        "stock.location", string="المعرض", domain="[('nffcd_is_exhibition', '=', True), ('company_id', '=', company_id)]",
        help="المعرض الذي تُستلم فيه بضاعة الأمانات.")
    nffcd_consignment_due_date = fields.Date(
        string="موعد السداد/الرد", compute="_compute_nffcd_consignment_due_date", store=True,
        help="3 شهور من الاستلام: تُرد البضاعة غير المباعة ويُسدد الباقي للأسرة.")

    @api.depends("nffcd_order_kind", "effective_date", "date_approve", "date_order")
    def _compute_nffcd_consignment_due_date(self):
        for order in self:
            start = order.effective_date or order.date_approve or order.date_order
            order.nffcd_consignment_due_date = (
                fields.Date.to_date(start) + relativedelta(months=3)
                if order.nffcd_order_kind == CONSIGNMENT and start else False)

    def _nffcd_consignment_defaults(self, company):
        setup = self.env["stock.location"]._nffcd_consignment_setup(company)
        exhibitions = self.env["stock.location"].sudo().search(
            [("nffcd_is_exhibition", "=", True), ("company_id", "=", company.id)], order="id")
        return {
            "payment_term_id": setup["term"].id,
            "picking_type_id": setup["picking_type"].id,
            "nffcd_exhibition_location_id": exhibitions[:1].id,
        }

    @api.onchange("nffcd_order_kind")
    def _onchange_nffcd_order_kind(self):
        if self.nffcd_order_kind == CONSIGNMENT:
            values = self._nffcd_consignment_defaults(self.company_id or self.env.company)
            if self.nffcd_exhibition_location_id:
                values.pop("nffcd_exhibition_location_id")
            self.update(values)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("nffcd_order_kind") == CONSIGNMENT:
                company = self.env["res.company"].browse(vals.get("company_id")) or self.env.company
                for key, value in self._nffcd_consignment_defaults(company).items():
                    vals.setdefault(key, value)
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("nffcd_order_kind") == CONSIGNMENT:
            for order in self:
                defaults = order._nffcd_consignment_defaults(order.company_id)
                super(PurchaseOrder, order).write({**defaults, **vals})
            return True
        return super().write(vals)

    def _get_destination_location(self):
        self.ensure_one()
        if self.nffcd_order_kind == CONSIGNMENT and self.nffcd_exhibition_location_id:
            return self.nffcd_exhibition_location_id.id
        return super()._get_destination_location()

    def _nffcd_check_consignment(self):
        category = self.env.ref("nffcd_warehouse_Plus.product_category_consignment")
        for order in self.filtered(lambda o: o.nffcd_order_kind == CONSIGNMENT):
            if not order.nffcd_exhibition_location_id:
                raise UserError(_("أمر الأمانات %s ليس له معرض.\n\nالحل: اختر «المعرض» الذي ستُستلم فيه البضاعة. "
                                  "إن لم يوجد معرض: نقطة البيع ← التهيئة ← إضافة معرض.", order.name))
            for product in order.order_line.product_id.filtered(lambda p: not p.tracking):
                others = self.env["purchase.order.line"].sudo().search([
                    ("product_id", "=", product.id), ("order_id.nffcd_order_kind", "=", CONSIGNMENT),
                    ("order_id.state", "in", ("purchase", "done")),
                    ("partner_id.commercial_partner_id", "!=", order.partner_id.commercial_partner_id.id)], limit=1)
                if others:
                    raise UserError(_(
                        "المشكلة: الصنف %(product)s بتورّده أسرة أخرى (%(other)s)، والنظام لازم يعرف كل قطعة تبع أنهي أسرة."
                        "\n\nالحل: افتح الصنف، وفي خانة «التتبع» اختار «حسب أرقام الدفعات»، ثم أكّد الطلب. "
                        "رقم الدفعة بيتكتب لوحده عند الاستلام (اسم الأسرة)، والكاشير يختاره عند البيع.",
                        product=product.display_name, other=others.partner_id.commercial_partner_id.display_name))
            wrong = order.order_line.product_id.filtered(lambda p: p.categ_id != category)
            if wrong:
                raise UserError(_("أصناف ليست من فئة «بضاعة أمانات» في %(order)s: %(names)s.\n\nالحل: افتح الصنف "
                                  "واختر الفئة «بضاعة أمانات» (هامش 25%% وحساب مخزون الأمانات)، ثم أعد المحاولة.",
                                  order=order.name, names=", ".join(wrong.mapped("display_name"))))

    def _citadel_authority_matching_policy(self, create=True):
        if self.nffcd_order_kind == CONSIGNMENT:
            self.env["stock.location"]._nffcd_consignment_setup(self.company_id)
        return super()._citadel_authority_matching_policy(create=create)

    def button_confirm(self):
        self._nffcd_check_consignment()
        return super().button_confirm()

    # ------------------------------------------------------------------
    # Reminders (daily cron)
    # ------------------------------------------------------------------
    @api.model
    def _nffcd_consignment_remind(self, today=None):
        today = today or fields.Date.context_today(self)
        Statement = self.env["nffcd.consignment.statement"]
        activity_type = self.env.ref("mail.mail_activity_data_todo")
        for company in self.env["res.company"].sudo().search([]):
            rows = Statement._nffcd_rows(company)
            fy_end = Statement._nffcd_fy_end(company, today)
            for row in rows:
                if row["on_hand_qty"] <= 0:
                    continue
                for order in row["orders"]:
                    if order.nffcd_consignment_due_date and order.nffcd_consignment_due_date - today <= timedelta(days=REMIND_DAYS):
                        order._nffcd_activity(activity_type, REMIND_SUMMARY, order.nffcd_consignment_due_date)
                    if fy_end - today <= timedelta(days=30):
                        order._nffcd_activity(activity_type, FY_SUMMARY, fy_end)
        return True

    def _nffcd_activity(self, activity_type, summary, deadline):
        self.ensure_one()
        if self.activity_ids.filtered(lambda a: a.summary == summary):
            return
        self.sudo().activity_schedule(
            activity_type_id=activity_type.id, summary=summary, date_deadline=deadline,
            user_id=(self.user_id or self.create_uid).id,
            note=_("افتح المشتريات ← التقارير ← كشف حساب بضاعة الأمانات، واضغط «مرتجع + تسوية» للصنف غير المباع."))


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def button_validate(self):
        """Consignment receipts: a tracked product gets the family's name as batch automatically."""
        for picking in self.filtered(lambda p: p.picking_type_code == "incoming"
                                     and p.purchase_id.nffcd_order_kind == CONSIGNMENT):
            family = picking.purchase_id.partner_id.commercial_partner_id
            for line in picking.move_line_ids.filtered(lambda l: l.product_id.tracking == "lot"
                                                       and not l.lot_id and not l.lot_name):
                lot = self.env["stock.lot"].search([
                    ("product_id", "=", line.product_id.id), ("name", "=", family.name),
                    ("company_id", "in", (picking.company_id.id, False))], limit=1)
                line.write({"lot_id": lot.id} if lot else {"lot_name": family.name})
        return super().button_validate()


class NffcdConsignmentStatement(models.TransientModel):
    _name = "nffcd.consignment.statement"
    _description = "كشف حساب بضاعة الأمانات"
    _order = "partner_id, product_id"

    company_id = fields.Many2one("res.company", string="الجهة", readonly=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    partner_id = fields.Many2one("res.partner", string="الأسرة", readonly=True)
    product_id = fields.Many2one("product.product", string="الصنف", readonly=True)
    purchase_line_ids = fields.Many2many("purchase.order.line", string="بنود الشراء", readonly=True)
    received_qty = fields.Float(string="المستلم", readonly=True)
    sold_qty = fields.Float(string="المباع", readonly=True)
    returned_qty = fields.Float(string="المرتجع", readonly=True)
    on_hand_qty = fields.Float(string="الباقي بالمعرض", readonly=True)
    billed_amount = fields.Monetary(string="المفوتر", readonly=True)
    paid_amount = fields.Monetary(string="المدفوع", readonly=True)
    due_amount = fields.Monetary(string="مستحق للأسرة", readonly=True, help="قيمة المباع ناقص المدفوع.")
    due_date = fields.Date(string="موعد السداد/الرد", readonly=True)
    state = fields.Selection([
        ("overdue", "متأخر"), ("soon", "اقترب الموعد"), ("pay", "يُدفع للأسرة"), ("ok", "جاري"), ("done", "مُسوّى"),
    ], string="الحالة", readonly=True)

    # ------------------------------------------------------------------
    @api.model
    def _nffcd_fy_end(self, company, today):
        last = date(today.year, int(company.fiscalyear_last_month or 12), 1)
        last = last + relativedelta(day=int(company.fiscalyear_last_day or 31))
        return last if last >= today else last + relativedelta(years=1)

    @api.model
    def _nffcd_rows(self, company, partner=None, today=None):
        """Plain dicts, one per (family, product), for the list, the PDF and the reminders."""
        today = today or fields.Date.context_today(self)
        domain = [("order_id.nffcd_order_kind", "=", CONSIGNMENT), ("order_id.state", "in", ("purchase", "done")),
                  ("company_id", "=", company.id), ("product_id", "!=", False)]
        if partner:
            domain.append(("partner_id", "=", partner.commercial_partner_id.id))
        lines = self.env["purchase.order.line"].sudo().search(domain, order="date_order, id")
        if not lines:
            return []
        Move = self.env["stock.move"].sudo()
        groups = {}
        for line in lines:
            groups.setdefault((line.partner_id.commercial_partner_id, line.product_id), self.env["purchase.order.line"])
            groups[(line.partner_id.commercial_partner_id, line.product_id)] |= line

        # sold in the exhibitions (POS/deliveries minus customer returns). A product supplied by two families is
        # tracked by batch (Ahmed 2026-12-03): batch → family from the consignment receipts. No batch → per product.
        exh = self.env["stock.location"]._nffcd_exh_warehouse(company).view_location_id
        products = lines.product_id
        lot_family = {
            ml.lot_id: ml.move_id.purchase_line_id.partner_id.commercial_partner_id
            for ml in self.env["stock.move.line"].sudo().search([
                ("lot_id", "!=", False), ("product_id", "in", products.ids), ("state", "=", "done"),
                ("move_id.purchase_line_id.order_id.nffcd_order_kind", "=", CONSIGNMENT),
                ("location_id.usage", "=", "supplier")])
        }
        sold_left, sold_lot = {}, {}
        for ml in self.env["stock.move.line"].sudo().search([
                ("state", "=", "done"), ("product_id", "in", products.ids), ("company_id", "=", company.id),
                "|", "&", ("location_id", "child_of", exh.id), ("location_dest_id.usage", "=", "customer"),
                "&", ("location_id.usage", "=", "customer"), ("location_dest_id", "child_of", exh.id)]):
            qty = ml.quantity_product_uom * (1 if ml.location_dest_id.usage == "customer" else -1)
            family = lot_family.get(ml.lot_id)
            if family:
                sold_lot[(family, ml.product_id)] = sold_lot.get((family, ml.product_id), 0.0) + qty
            else:
                sold_left[ml.product_id] = sold_left.get(ml.product_id, 0.0) + qty

        rows = []
        for (family, product), plines in groups.items():
            moves = Move.search([("purchase_line_id", "in", plines.ids), ("state", "=", "done")])
            received = sum(m.product_qty for m in moves if m.location_id.usage == "supplier")
            returned = sum(m.product_qty for m in moves if m.location_dest_id.usage == "supplier")
            by_lot = sold_lot.get((family, product), 0.0)
            rest = min(max(sold_left.get(product, 0.0), 0.0), received - returned - by_lot)
            sold_left[product] = sold_left.get(product, 0.0) - rest
            sold = by_lot + max(rest, 0.0)
            price = sum(l.price_unit * l.product_qty for l in plines) / (sum(plines.mapped("product_qty")) or 1.0)
            inv_lines = plines.invoice_lines.filtered(lambda l: l.parent_state == "posted")
            billed = sum(l.price_subtotal * (-1 if l.move_id.move_type == "in_refund" else 1) for l in inv_lines)
            orders = plines.order_id
            rows.append({
                "company": company, "partner": family, "product": product, "lines": plines, "orders": orders,
                "received_qty": received, "sold_qty": sold, "returned_qty": returned,
                "on_hand_qty": received - returned - sold, "billed_amount": billed, "sold_value": sold * price,
                "bills": inv_lines.move_id, "due_date": min(orders.mapped("nffcd_consignment_due_date") or [False]) or False,
            })

        # payments are per bill: spread each family's paid amount over its rows, sold value first
        for family in {row["partner"] for row in rows}:
            frows = [row for row in rows if row["partner"] == family]
            bills = self.env["account.move"].union(*[row["bills"] for row in frows])
            paid = sum((b.amount_total - b.amount_residual) * (-1 if b.move_type == "in_refund" else 1) for b in bills)
            for row in frows:
                part = min(paid, row["sold_value"]) if paid > 0 else 0.0
                row["paid_amount"], paid = part, paid - part
            for row in frows:  # what is left (e.g. advance payments) goes to the last row
                if paid > 0.005 and row is frows[-1]:
                    row["paid_amount"] += paid

        fy_end = self._nffcd_fy_end(company, today)
        for row in rows:
            row["due_amount"] = round(row["sold_value"] - row["paid_amount"], 2)
            limit = min(d for d in (row["due_date"], fy_end) if d)
            open_goods = row["on_hand_qty"] > 0 or row["due_amount"] > 0.005
            if not open_goods:
                row["state"] = "done"
            elif limit < today:
                row["state"] = "overdue"
            elif limit - today <= timedelta(days=REMIND_DAYS):
                row["state"] = "soon"
            elif row["due_amount"] >= MIN_PAYMENT:
                row["state"] = "pay"
            else:
                row["state"] = "ok"
        return rows

    @api.model
    def action_nffcd_open(self):
        company = self.env.company
        self.search([("create_uid", "=", self.env.uid)]).unlink()
        records = self.create([{
            "company_id": company.id, "partner_id": row["partner"].id, "product_id": row["product"].id,
            "purchase_line_ids": [(6, 0, row["lines"].ids)], "received_qty": row["received_qty"],
            "sold_qty": row["sold_qty"], "returned_qty": row["returned_qty"], "on_hand_qty": row["on_hand_qty"],
            "billed_amount": row["billed_amount"], "paid_amount": row["paid_amount"],
            "due_amount": row["due_amount"], "due_date": row["due_date"], "state": row["state"],
        } for row in self._nffcd_rows(company)])
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_warehouse_Plus.action_nffcd_consignment_statement")
        action["domain"] = [("id", "in", records.ids)]
        return action

    def action_nffcd_return_settle(self):
        """«مرتجع + تسوية»: return what is left in the exhibition to the family and draft the vendor credit note."""
        self.ensure_one()
        qty = self.on_hand_qty
        if qty <= 0:
            raise UserError(_("لا توجد بضاعة باقية من %(product)s للأسرة %(family)s.\n\nالحل: لا يلزم مرتجع؛ "
                              "سدّد المستحق من فاتورة المورد.", product=self.product_id.display_name,
                              family=self.partner_id.display_name))
        receipts = self.purchase_line_ids.move_ids.filtered(
            lambda m: m.state == "done" and m.location_id.usage == "supplier" and m.product_id == self.product_id
        ).sorted("date", reverse=True)
        pickings = self.env["stock.picking"]
        for move in receipts:
            if qty <= 0:
                break
            already = sum(r.product_qty for r in move.returned_move_ids if r.state == "done")
            take = min(qty, move.product_qty - already)
            if take <= 0:
                continue
            lot = move.move_line_ids.lot_id[:1]  # the family's batch when the product is tracked
            available = self.env["stock.quant"]._get_available_quantity(
                self.product_id, move.location_dest_id, lot_id=lot or None, strict=bool(lot))
            if available < take:
                raise UserError(_("الكمية الباقية من %(product)s في %(location)s أقل من المطلوب رده (%(qty)s).\n\n"
                                  "الحل: أعد البضاعة إلى المعرض الذي استُلمت فيه (أو صحّح الجرد)، ثم اضغط «مرتجع + تسوية» مرة أخرى.",
                                  product=self.product_id.display_name, location=move.location_dest_id.display_name, qty=take))
            picking = move.picking_id._create_return()
            for rmove in picking.move_ids:
                if rmove.origin_returned_move_id == move:
                    rmove.product_uom_qty = take
                else:
                    rmove.unlink()
            picking.action_confirm()
            if lot:
                rmove = picking.move_ids
                rmove.move_line_ids.unlink()
                self.env["stock.move.line"].create({
                    "move_id": rmove.id, "picking_id": picking.id, "product_id": self.product_id.id,
                    "lot_id": lot.id, "quantity": take, "location_id": rmove.location_id.id,
                    "location_dest_id": rmove.location_dest_id.id,
                })
                rmove.picked = True
            else:
                picking.action_assign()
                picking.move_ids.write({"quantity": take, "picked": True})
            picking.with_context(skip_backorder=True).button_validate()
            pickings |= picking
            qty -= take
        orders = self.purchase_line_ids.order_id
        orders.invalidate_recordset()
        refunds = self.env["account.move"]
        for order in orders:
            if any(line.qty_to_invoice < 0 for line in order.order_line):
                order.action_create_invoice()
                refunds |= order.invoice_ids.filtered(lambda m: m.move_type == "in_refund" and m.state == "draft")
        for refund in refunds:
            refund.message_post(body=_("إشعار دائن لمرتجع بضاعة أمانات (%s). يرحّله المدير المالي ثم يُسدد الباقي للأسرة.",
                                       ", ".join(pickings.mapped("name"))))
        if refunds:
            return {"type": "ir.actions.act_window", "res_model": "account.move", "view_mode": "form",
                    "res_id": refunds[:1].id, "name": _("إشعار دائن المورد")}
        return {"type": "ir.actions.act_window", "res_model": "stock.picking", "view_mode": "form",
                "res_id": pickings[:1].id, "name": _("مرتجع بضاعة أمانات")}

    def action_nffcd_print_family(self):
        self.ensure_one()
        return self.env.ref("nffcd_warehouse_Plus.action_report_nffcd_consignment").report_action(self.partner_id)


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _nffcd_consignment_report_rows(self):
        self.ensure_one()
        return self.env["nffcd.consignment.statement"]._nffcd_rows(self.env.company, partner=self)
