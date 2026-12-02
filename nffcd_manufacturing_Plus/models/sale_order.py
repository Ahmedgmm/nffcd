"""«مقايسة» from a sales order: one BoM per order line, approved through Authority, MO built from it."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Standard estimate cost items (cost summary form): created once per company, added to every new estimate.
COST_ITEMS = [
    # code, name, labour kind, percentage, base
    ("NFFCD-EST-LINT", "أجور داخلية", "internal", 0.0, False),
    ("NFFCD-EST-LEXT", "أجور خارجية", "external", 0.0, False),
    ("NFFCD-EST-SUP", "إشراف خارجي 10% من الأجور الخارجية", False, 10.0, "external_labour"),
    ("NFFCD-EST-OVH", "ضميمة 20% من الخامات", False, 20.0, "material"),
    ("NFFCD-EST-RET", "عائد 5% من الخامات", False, 5.0, "material"),
]


class ResCompany(models.Model):
    _inherit = "res.company"

    def _nffcd_estimate_cost_items(self):
        """Return the company's active estimate cost items (create missing ones; archived ones stay off)."""
        self.ensure_one()
        Product = self.env["product.product"].sudo().with_context(active_test=False)
        items = Product.browse()
        for code, name, labour, pct, base in COST_ITEMS:
            product = Product.search([("default_code", "=", code), ("company_id", "=", self.id)], limit=1)
            if not product:
                product = Product.create({
                    "name": name, "default_code": code, "type": "service", "company_id": self.id,
                    "sale_ok": False, "purchase_ok": labour == "external",
                    "nffcd_labour_kind": labour, "nffcd_is_bom_percentage_cost": bool(pct),
                    "nffcd_bom_cost_percentage": pct, "nffcd_bom_cost_base": base or "material",
                })
            if product.active:
                items |= product
        return items


class SaleOrder(models.Model):
    _inherit = "sale.order"

    nffcd_show_estimate = fields.Boolean(compute="_compute_nffcd_show_estimate")
    nffcd_estimate_count = fields.Integer(compute="_compute_nffcd_show_estimate")

    @api.depends("company_id", "order_line.nffcd_can_estimate", "order_line.nffcd_estimate_bom_id")
    def _compute_nffcd_show_estimate(self):
        for order in self:
            order.nffcd_show_estimate = any(order.order_line.mapped("nffcd_can_estimate"))
            order.nffcd_estimate_count = len(order.order_line.nffcd_estimate_bom_id)

    def action_nffcd_estimate(self):
        """Header button «مقايسة»: open (or create) the estimate of the order's manufactured product."""
        self.ensure_one()
        lines = self.order_line.filtered("nffcd_can_estimate")
        if not lines:
            raise UserError(_("المشكلة: مفيش في الأمر منتج بيتصنع.\n\nالحل: ضيف المنتج المطلوب (مثلاً «وحدة مطبخ») في سطور الأمر الأول، وبعدين اضغط «مقايسة»."))
        if len(lines) == 1 or len(lines.nffcd_estimate_bom_id) == len(lines):
            if len(lines) == 1:
                return lines.action_nffcd_open_estimate()
            return self.action_nffcd_view_estimates()
        raise UserError(_("المشكلة: الأمر فيه أكثر من منتج بيتصنع.\n\nالحل: اضغط زرار «مقايسة» اللي جنب كل سطر في جدول المنتجات."))

    def action_nffcd_view_estimates(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_manufacturing_Plus.action_nffcd_estimates")
        action["domain"] = [("nffcd_sale_order_id", "=", self.id)]
        action["context"] = {"active_test": False}
        return action

    def _nffcd_check_estimates(self):
        for line in self.order_line.filtered("nffcd_estimate_bom_id"):
            bom = line.nffcd_estimate_bom_id
            if not bom.nffcd_estimate_approved:
                raise UserError(_(
                    "المشكلة: مقايسة «%s» لسه ما اتعتمدتش.\n\nالحل: افتح المقايسة واضغط «اعتماد المقايسة»، "
                    "وبعد الاعتماد أكّد أمر البيع.", line.product_id.display_name))
            qty = line.product_uom_id._compute_quantity(line.product_uom_qty, bom.uom_id, round=False)
            if bom.uom_id.compare(qty, bom.product_qty) != 0:
                raise UserError(_(
                    "المشكلة: كمية «%(product)s» في أمر البيع (%(qty)s) مختلفة عن كمية المقايسة (%(bom_qty)s).\n\n"
                    "الحل: رجّع الكمية زي المقايسة، أو اضغط «تعديل المقايسة» وعدّلها واعتمدها تاني.",
                    product=line.product_id.display_name, qty=line.product_uom_qty, bom_qty=bom.product_qty))

    def action_confirm(self):
        self.filtered(lambda o: o.state in ("draft", "sent"))._nffcd_check_estimates()
        return super().action_confirm()


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    nffcd_estimate_bom_id = fields.Many2one("mrp.bom", string="المقايسة", copy=False, readonly=True,
                                            index="btree_not_null")
    nffcd_estimate_state = fields.Selection(related="nffcd_estimate_bom_id.nffcd_estimate_state",
                                            string="حالة المقايسة")
    nffcd_can_estimate = fields.Boolean(compute="_compute_nffcd_can_estimate")

    @api.depends("product_id", "display_type", "order_id.company_id")
    def _compute_nffcd_can_estimate(self):
        enabled = {}
        for line in self:
            company = line.order_id.company_id
            if company.id not in enabled:
                enabled[company.id] = bool(company) and company.sudo()._nffcd_mfg_is_enabled()
            line.nffcd_can_estimate = bool(
                enabled[company.id] and not line.display_type and line.product_id.type == "consu")

    def action_nffcd_open_estimate(self):
        self.ensure_one()
        if not self.nffcd_estimate_bom_id:
            if not self.nffcd_can_estimate:
                raise UserError(_("المشكلة: المنتج ده مش بيتصنع في الجهة دي.\n\nالحل: «المقايسة» بتشتغل للمنتجات (مش الخدمات) في الجهات اللي التصنيع فيها متفعل."))
            if self.order_id.state not in ("draft", "sent"):
                raise UserError(_("المشكلة: أمر البيع متأكد.\n\nالحل: اعمل المقايسة قبل تأكيد الأمر."))
            self._nffcd_create_estimate()
        return {
            "type": "ir.actions.act_window", "res_model": "mrp.bom", "res_id": self.nffcd_estimate_bom_id.id,
            "view_mode": "form", "views": [(False, "form")], "target": "current",
            "context": {"active_test": False},
        }

    def _nffcd_create_estimate(self):
        """Copy the product's template BoM (if any) for this line's quantity, then add the standard cost items."""
        self.ensure_one()
        company = self.order_id.company_id
        product = self.product_id
        Bom = self.env["mrp.bom"].with_company(company).with_context(allowed_company_ids=[company.id] + self.env.companies.ids)
        qty = self.product_uom_qty or 1.0
        vals = {
            "product_tmpl_id": product.product_tmpl_id.id, "product_id": product.id, "type": "normal",
            "product_qty": qty, "uom_id": self.product_uom_id.id, "company_id": company.id,
            "code": self.env["ir.sequence"].with_company(company).next_by_code("nffcd.mfg.estimate") or self.order_id.name,
            "nffcd_sale_line_id": self.id, "nffcd_specs": self.name,
        }
        template = Bom._bom_find(product, company_id=company.id, bom_type="normal")[product]
        if template:
            bom = template.copy(vals)
            factor = self.product_uom_id._compute_quantity(qty, template.uom_id, round=False) / template.product_qty
            for line in bom.bom_line_ids.filtered(lambda l: not l.nffcd_is_percentage_line):
                line.product_qty *= factor
        else:
            bom = Bom.create(vals)
        # A template with its own percentage items keeps them (no double overhead); same for labour.
        items = company._nffcd_estimate_cost_items() - bom.bom_line_ids.product_id
        if bom.bom_line_ids.filtered("nffcd_is_percentage_line"):
            items = items.filtered(lambda p: not p.nffcd_is_bom_percentage_cost)
        if bom.bom_line_ids.filtered("nffcd_labour_kind"):
            items = items.filtered(lambda p: not p.nffcd_labour_kind)
        for item in items:
            bom.bom_line_ids = [(0, 0, {"product_id": item.id, "product_qty": 1.0, "uom_id": item.uom_id.id})]
        self.nffcd_estimate_bom_id = bom
        self._nffcd_ensure_manufacture_route(company)
        return bom

    def _nffcd_ensure_manufacture_route(self, company):
        """The product must follow the company's «منتج تام» route so confirming the order builds an MO."""
        route = company.sudo()._nffcd_mfg_find()["fg_route"]
        tmpl = self.product_id.product_tmpl_id.sudo()
        if route and route not in (tmpl.route_ids | tmpl.categ_id.total_route_ids):
            tmpl.route_ids = [(4, route.id)]

    def _prepare_procurement_values(self):
        values = super()._prepare_procurement_values()
        if self.nffcd_estimate_bom_id:
            values["bom_id"] = self.nffcd_estimate_bom_id
        return values
