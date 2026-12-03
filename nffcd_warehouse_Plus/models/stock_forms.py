"""P2a-W2 customer forms on standard Odoo (Ahmed 2026-12-03: minimal changes).

- Year-end count 30/6 = standard company «Annual Inventory Day/Month».
- «تبرعات عينية» = a standard receipt operation type (vendor = donor).
- «إذن صرف / إذن إضافة / كشف ارتجاع» = one print on the transfer, titled by its type.
- «أمين العهدة» = the warehouse's allowed users (existing restriction).
"""
from odoo import api, fields, models


class StockPickingTypeDonation(models.Model):
    _inherit = "stock.picking.type"

    nffcd_is_donation = fields.Boolean(string="استلام تبرعات عينية", copy=False)


class ResCompanyForms(models.Model):
    _inherit = "res.company"

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        companies.sudo()._nffcd_forms_ensure()
        return companies

    @api.model
    def _nffcd_forms_setup_all(self):
        self.sudo().search([])._nffcd_forms_ensure()

    def _nffcd_forms_ensure(self):
        """Idempotent. Keeps any count date the company already changed."""
        Policy = self.env["citadel.authority.policy"].sudo().with_context(active_test=False)
        for policy in Policy.search([("document_type", "=", "stock_count"), ("reference", "=like", "COUNT_%"),
                                     ("company_id", "in", self.ids)]):
            Policy._nffcd_count_default_policy(policy.company_id)  # adds «رئيس لجنة الجرد» step
        Type = self.env["stock.picking.type"].sudo().with_context(lang="ar_001")
        Warehouse = self.env["stock.warehouse"].sudo()
        for company in self.sudo():
            if company.annual_inventory_month == "12" and company.annual_inventory_day == 31:
                company.write({"annual_inventory_month": "6", "annual_inventory_day": 30})
            if Type.with_context(active_test=False).search_count(
                    [("nffcd_is_donation", "=", True), ("company_id", "=", company.id)]):
                continue
            issue = Type.search([("nffcd_is_issue", "=", True), ("company_id", "=", company.id)],
                                order="sequence, id", limit=1)
            warehouse = issue.warehouse_id or Warehouse.search(
                [("company_id", "=", company.id)], order="sequence, id", limit=1)
            if not warehouse or not warehouse.in_type_id:
                continue
            warehouse.in_type_id.copy({
                "name": "تبرعات عينية",
                "sequence_code": "DON",
                "nffcd_is_donation": True,
                "sequence_id": False,
            })


class StockPickingVoucher(models.Model):
    _inherit = "stock.picking"

    def _nffcd_voucher_title(self):
        self.ensure_one()
        if self.return_id:
            return "كشف ارتجاع"
        if self.picking_type_id.nffcd_is_donation:
            return "إذن إضافة (تبرعات عينية)"
        if self.picking_type_code == "incoming":
            return "إذن إضافة"
        return "إذن صرف من المخازن"

    def _nffcd_voucher_keeper(self):
        """«أمين المخزن» = first user allowed on the warehouse."""
        self.ensure_one()
        warehouse = self.picking_type_id.warehouse_id or self.location_id.warehouse_id
        return warehouse.sudo().nffcd_allowed_user_ids[:1].name or ""

    def _nffcd_voucher_signatures(self):
        self.ensure_one()
        if self.return_id:
            return ["المرسل", "أمين المخزن", "مدير المخازن", "يعتمد"]
        if self.picking_type_code == "incoming":
            return ["أمين المخزن", "مسئول الشطب", "يعتمد"]
        return ["المستلم", "أمين المخزن", "مسئول الشطب", "يعتمد"]

    def _nffcd_voucher_lines(self):
        """[(move, qty, book unit price, sale unit price)] for the print."""
        self.ensure_one()
        lines = []
        for move in self.move_ids.filtered(lambda m: m.state != "cancel"):
            qty = move.quantity if move.state == "done" else move.product_uom_qty
            book = abs(move.value) / qty if move.state == "done" and qty and move.value else \
                move.product_id.standard_price
            lines.append((move, qty, book, move.product_id.lst_price))
        return lines
