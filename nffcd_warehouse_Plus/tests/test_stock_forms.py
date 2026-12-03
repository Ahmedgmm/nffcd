from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestStockForms(TransactionCase):
    """P2a-W2: 30/6 count date, «تبرعات عينية» receipt, voucher print, custody ledger menu."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "شركة نماذج المخازن"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.company.id)], limit=1)
        cls.donation = cls.env["stock.picking.type"].search(
            [("nffcd_is_donation", "=", True), ("company_id", "=", cls.company.id)])

    def test_count_date_and_donation_type(self):
        self.assertEqual((self.company.annual_inventory_month, self.company.annual_inventory_day), ("6", 30))
        self.assertEqual(len(self.donation), 1)
        self.assertEqual(self.donation.code, "incoming")
        self.assertEqual(self.donation.with_context(lang="ar_001").name, "تبرعات عينية")
        self.company._nffcd_forms_ensure()  # idempotent
        self.assertEqual(self.env["stock.picking.type"].search_count(
            [("nffcd_is_donation", "=", True), ("company_id", "=", self.company.id)]), 1)

    def test_changed_count_date_kept(self):
        self.company.write({"annual_inventory_month": "3", "annual_inventory_day": 15})
        self.company._nffcd_forms_ensure()
        self.assertEqual(self.company.annual_inventory_month, "3")

    def test_voucher_print(self):
        product = self.env["product.product"].create({
            "name": "برواز خشب", "is_storable": True, "list_price": 10, "standard_price": 6,
            "company_id": self.company.id})
        keeper = self.env["res.users"].create({"name": "أمين عهدة تجربة", "login": "w2_keeper",
                                               "company_id": self.company.id, "company_ids": [(6, 0, self.company.ids)]})
        self.donation.warehouse_id.nffcd_allowed_user_ids = keeper
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.donation.id, "partner_id": self.company.partner_id.id,
            "move_ids": [(0, 0, {"product_id": product.id, "product_uom_qty": 3,
                                 "location_id": self.donation.default_location_src_id.id,
                                 "location_dest_id": self.donation.default_location_dest_id.id})],
        })
        self.assertEqual(picking._nffcd_voucher_title(), "إذن إضافة (تبرعات عينية)")
        self.assertEqual(picking._nffcd_voucher_keeper(), keeper.name)
        self.assertIn("مسئول الشطب", picking._nffcd_voucher_signatures())
        html = self.env["ir.actions.report"]._render_qweb_html(
            "nffcd_warehouse_Plus.report_nffcd_voucher", picking.ids)[0].decode()
        self.assertIn("إذن إضافة", html)
        self.assertIn("برواز خشب", html)
        self.assertIn("يعتمد", html)

    def test_custody_ledger_menu(self):
        menu = self.env.ref("nffcd_warehouse_Plus.menu_nffcd_custody_ledger")
        self.assertEqual(menu.action.res_model, "stock.move.line")
