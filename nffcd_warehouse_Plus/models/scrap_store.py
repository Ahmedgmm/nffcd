from odoo import fields, models


class StockLocation(models.Model):
    _inherit = "stock.location"

    nffcd_is_scrap_store = fields.Boolean(
        string="مخزن الكهنة", copy=False,
        help="مخزن داخلي للأصناف التالفة والمستعملة (الكهنة): لها رصيد وتُجرد وتُباع أو تُعدم من هنا، ولا تُصرف ولا تُباع كأنها جديدة.")


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    nffcd_is_scrap_transfer = fields.Boolean(string="تحويل للكهنة", copy=False)


class ResCompanyScrapStore(models.Model):
    _inherit = "res.company"

    def _nffcd_issue_ensure(self):
        res = super()._nffcd_issue_ensure()
        self._nffcd_scrap_store_ensure()
        return res

    def _nffcd_scrap_store_ensure(self):
        """Idempotent. Every company gets «مخزن الكهنة» in its issue/main warehouse (outside the stock
        location, so nothing is reserved from it) and an operation «تحويل للكهنة» from the stock to it."""
        Location = self.env["stock.location"].sudo().with_context(active_test=False)
        Type = self.env["stock.picking.type"].sudo().with_context(active_test=False)
        for company in self.sudo():
            issue_type = Type.search([("nffcd_is_issue", "=", True), ("company_id", "=", company.id)],
                                     order="sequence, id", limit=1)
            warehouse = issue_type.warehouse_id or self.env["stock.warehouse"].sudo().search(
                [("company_id", "=", company.id)], order="sequence, id", limit=1)
            if not warehouse:
                continue
            store = Location.search([("nffcd_is_scrap_store", "=", True), ("company_id", "=", company.id)], limit=1)
            if not store:
                store = Location.create({
                    "name": "مخزن الكهنة", "usage": "internal", "company_id": company.id,
                    "location_id": warehouse.view_location_id.id, "nffcd_is_scrap_store": True,
                })
            store.active = True
            ptype = Type.search([("nffcd_is_scrap_transfer", "=", True), ("company_id", "=", company.id)], limit=1)
            if not ptype:
                ptype = Type.create({
                    "name": "تحويل للكهنة", "code": "internal", "sequence_code": "KHN",
                    "warehouse_id": warehouse.id, "company_id": company.id,
                    "default_location_src_id": warehouse.lot_stock_id.id,
                    "default_location_dest_id": store.id, "nffcd_is_scrap_transfer": True,
                })
            ptype.active = True
        return True
