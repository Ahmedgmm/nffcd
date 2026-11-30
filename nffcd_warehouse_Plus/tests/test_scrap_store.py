from unittest.mock import patch

from odoo import modules
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestScrapStore(TransactionCase):
    """«مخزن الكهنة»: one internal store per company + «تحويل للكهنة», no manual setup."""

    def _company(self, name):
        with patch.object(modules.module, "current_test", False):
            return self.env["res.company"].create({"name": name})

    def _store(self, company):
        return self.env["stock.location"].search([("nffcd_is_scrap_store", "=", True), ("company_id", "=", company.id)])

    def test_every_company_has_one_scrap_store(self):
        companies = self.env["res.company"].search([])
        for company in companies.filtered(lambda c: self.env["stock.warehouse"].search_count([("company_id", "=", c.id)])):
            self.assertEqual(len(self._store(company)), 1, company.name)

    def test_new_company_store_and_transfer(self):
        company = self._company("KH New Co")
        store = self._store(company)
        self.assertEqual(len(store), 1)
        self.assertEqual(store.name, "مخزن الكهنة")
        self.assertEqual(store.usage, "internal")
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", company.id)])
        self.assertEqual(store.warehouse_id, warehouse)
        self.assertFalse(store._child_of(warehouse.lot_stock_id), "outside the stock: never reserved for issue/sale")
        ptype = self.env["stock.picking.type"].search([("nffcd_is_scrap_transfer", "=", True), ("company_id", "=", company.id)])
        self.assertEqual(ptype.name, "تحويل للكهنة")
        self.assertEqual(ptype.default_location_src_id, warehouse.lot_stock_id)
        self.assertEqual(ptype.default_location_dest_id, store)
        self.env["res.company"]._nffcd_issue_setup_all()
        self.assertEqual(len(self._store(company)), 1, "idempotent")
        self.assertEqual(self.env["stock.picking.type"].search_count(
            [("nffcd_is_scrap_transfer", "=", True), ("company_id", "=", company.id)]), 1)

    def test_move_damaged_item_to_scrap_store(self):
        company = self._company("KH Move Co")
        env = self.env(context=dict(self.env.context, allowed_company_ids=company.ids))
        warehouse = env["stock.warehouse"].search([("company_id", "=", company.id)])
        product = env["product.product"].create({"name": "KH chair", "is_storable": True, "company_id": company.id})
        env["stock.quant"]._update_available_quantity(product, warehouse.lot_stock_id, 5)
        ptype = env["stock.picking.type"].search([("nffcd_is_scrap_transfer", "=", True), ("company_id", "=", company.id)])
        picking = env["stock.picking"].create({
            "picking_type_id": ptype.id,
            "move_ids": [(0, 0, {"product_id": product.id, "product_uom_qty": 2,
                                 "location_id": warehouse.lot_stock_id.id, "location_dest_id": self._store(company).id})],
        })
        self.assertEqual(picking.location_dest_id, self._store(company))
        picking.action_confirm()
        picking.move_ids.quantity = 2
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        Quant = env["stock.quant"]
        self.assertEqual(Quant._get_available_quantity(product, self._store(company)), 2)
        self.assertEqual(Quant._get_available_quantity(product, warehouse.lot_stock_id), 3)
