from unittest.mock import patch

from odoo import modules
from odoo.tests import TransactionCase, tagged

from ..models.waste import WASTE_ACCOUNTS


@tagged("post_install", "-at_install")
class TestWaste(TransactionCase):
    """Waste «الهالك»: std scrap posts at once to «هالك المخزون»; accounts/locations set without input."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company._nffcd_waste_ensure()

    def _account(self, company, key):
        return self.env["account.account"].sudo().with_context(lang="ar_001").search(
            [("company_ids", "in", company.id), ("name", "=", WASTE_ACCOUNTS[key])])

    def test_new_company_gets_accounts_and_locations(self):
        with patch.object(modules.module, "current_test", False):
            company = self.env["res.company"].create({"name": "WS New Co"})
        for key in WASTE_ACCOUNTS:
            self.assertEqual(len(self._account(company, key)), 1, key)
        waste = company.scrap_location_id
        self.assertTrue(waste.nffcd_is_waste)
        self.assertEqual(waste.name, "الهالك")
        self.assertEqual(waste.valuation_account_id, self._account(company, "scrap"))
        Default = self.env["ir.default"].sudo()
        adjustment = self.env["stock.location"].browse(
            Default._get("product.template", "property_stock_inventory", company_id=company.id))
        production = self.env["stock.location"].browse(
            Default._get("product.template", "property_stock_production", company_id=company.id))
        self.assertNotEqual(adjustment, waste, "adjustment and waste are two places")
        self.assertEqual(adjustment.valuation_account_id, self._account(company, "adjustment"))
        self.assertEqual(production.valuation_account_id, self._account(company, "production"))
        consumption = self.env["stock.location"].search([
            ("company_id", "=", company.id), ("usage", "=", "inventory"),
            ("location_id.name", "=", "استهلاك الإدارات")])
        self.assertTrue(consumption)
        self.assertEqual(consumption.valuation_account_id, self._account(company, "consumption"))
        # no chart yet (no stock account/journal): valuation stays as it is, nothing can fail on posting
        self.assertEqual(company.inventory_valuation, "periodic")
        # idempotent
        self.env["res.company"]._nffcd_issue_setup_all()
        for key in WASTE_ACCOUNTS:
            self.assertEqual(len(self._account(company, key)), 1, key)
        self.assertEqual(self.env["stock.location"].search_count(
            [("company_id", "=", company.id), ("nffcd_is_waste", "=", True)]), 1)

    def test_accounts_shared_in_company_tree(self):
        codes = [self._account(self.company, key).code for key in WASTE_ACCOUNTS]
        self.assertTrue(all(code and code.startswith("51") for code in codes), codes)
        self.assertEqual(len(set(codes)), 4)

    def test_existing_categories_switch_to_perpetual(self):
        company = self.company
        if not (company.account_stock_valuation_id and company.account_stock_journal_id):
            self.skipTest("company has no stock valuation account / journal")
        company.inventory_valuation = "periodic"
        old = self.env["product.category"].create({"name": "WS old category"})
        company._nffcd_waste_category_defaults()
        self.env.invalidate_all()
        self.assertEqual(company.inventory_valuation, "real_time")
        self.assertEqual(old.with_company(company).property_valuation, "real_time", "follows the company")
        pinned = self.env["product.category"].create({"name": "WS periodic category"}).with_company(company)
        pinned.property_valuation = "periodic"  # a manual choice
        company._nffcd_waste_category_defaults()
        self.env.invalidate_all()
        self.assertEqual(pinned.property_valuation, "periodic", "own value untouched by the upgrade hook")
        self.assertGreaterEqual(company._nffcd_waste_switch_perpetual(), 1)
        self.env.invalidate_all()
        self.assertEqual(pinned.property_valuation, "real_time", "one-time switch (migration 20.0.1.12.0)")
        new = self.env["product.category"].create({"name": "WS new category"}).with_company(company)
        self.assertEqual(new.property_valuation, "real_time")
        goods = self.env.ref("product.product_category_goods").with_company(company)
        self.assertEqual(new.property_stock_valuation_account_id, goods.property_stock_valuation_account_id)
        self.assertEqual(new.property_account_expense_categ_id, goods.property_account_expense_categ_id)

    def test_scrap_posts_at_once_with_reason(self):
        company = self.company
        if not company.account_stock_valuation_id:
            self.skipTest("company has no stock valuation account")
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", company.id)], limit=1)
        category = self.env["product.category"].create({"name": "WS perpetual"})
        product = self.env["product.product"].create({
            "name": "WS plank", "is_storable": True, "categ_id": category.id, "standard_price": 10.0})
        self.env["stock.quant"]._update_available_quantity(product, warehouse.lot_stock_id, 5)
        reason = self.env.ref("nffcd_warehouse_Plus.waste_reason_production")
        moves_before = self.env["account.move"].search_count([])
        scrap = self.env["stock.move"].create({
            "is_scrap": True, "product_id": product.id, "product_uom_qty": 2, "quantity": 2,
            "location_id": warehouse.lot_stock_id.id, "location_dest_id": company.scrap_location_id.id,
            "scrap_reason_tag_ids": [(6, 0, reason.ids)], "company_id": company.id,
        })
        scrap.action_scrap()
        self.assertEqual(scrap.state, "done")
        lines = self.env["account.move.line"].search([("account_id", "=", self._account(company, "scrap").id),
                                                       ("product_id", "=", product.id)])
        self.assertAlmostEqual(sum(lines.mapped("debit")), 20.0)
        report = self.env.ref("nffcd_warehouse_Plus.action_waste_report")
        from ast import literal_eval
        self.assertIn(scrap, self.env["stock.move"].search(literal_eval(report.domain)))
        # running the setup again does not post old moves again
        self.env["res.company"]._nffcd_issue_setup_all()
        self.assertEqual(self.env["account.move"].search_count([]), moves_before + 1)

    def test_picking_has_waste_button(self):
        arch = self.env["stock.picking"].get_view(self.env.ref("stock.view_picking_form").id)["arch"]
        self.assertIn('string="هالك"', arch)
