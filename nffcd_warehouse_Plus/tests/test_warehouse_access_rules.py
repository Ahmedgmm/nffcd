from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestWarehouseAccess(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.restricted = cls.env.ref("nffcd_warehouse_Plus.group_warehouse_restricted")
        stock_user = cls.env.ref("stock.group_stock_user")
        cls.wh_a = cls.env["stock.warehouse"].create({"name": "WA Raw", "code": "WAR", "company_id": cls.company.id})
        cls.wh_b = cls.env["stock.warehouse"].create({"name": "WA Work", "code": "WAW", "company_id": cls.company.id})

        def user(login, restricted=True):
            groups = [stock_user.id] + ([cls.restricted.id] if restricted else [])
            return cls.env["res.users"].with_context(no_reset_password=True).create({
                "name": login, "login": login, "email": "%s@example.com" % login,
                "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set(groups)],
            })

        cls.user_a = user("wa.user.a")
        cls.user_a.nffcd_allowed_warehouse_ids = cls.wh_a
        cls.manager_b = user("wa.manager.b")
        cls.wh_b.citadel_receipt_manager_id = cls.manager_b
        cls.free_user = user("wa.free", restricted=False)
        cls.vendor = cls.env["res.partner"].create({"name": "WA Vendor"})
        cls.product = cls.env["product.product"].create({"name": "WA Product", "is_storable": True})
        cls.receipt_a = cls._receipt(cls.wh_a)
        cls.receipt_b = cls._receipt(cls.wh_b)
        cls.env["stock.quant"]._update_available_quantity(cls.product, cls.wh_a.lot_stock_id, 5)
        cls.env["stock.quant"]._update_available_quantity(cls.product, cls.wh_b.lot_stock_id, 7)

    @classmethod
    def _receipt(cls, warehouse):
        return cls.env["stock.picking"].create({
            "picking_type_id": warehouse.in_type_id.id,
            "partner_id": cls.vendor.id,
            "location_id": cls.env.ref("stock.stock_location_suppliers").id,
            "location_dest_id": warehouse.lot_stock_id.id,
            "move_ids": [Command.create({
                "product_id": cls.product.id, "product_uom_qty": 2,
                "location_id": cls.env.ref("stock.stock_location_suppliers").id,
                "location_dest_id": warehouse.lot_stock_id.id,
            })],
        })

    def _visible(self, user, model, records):
        return self.env[model].with_user(user).search([("id", "in", records.ids)])

    def test_restricted_user_sees_only_allowed_warehouse(self):
        receipts = self.receipt_a | self.receipt_b
        self.assertEqual(self._visible(self.user_a, "stock.picking", receipts), self.receipt_a)
        self.assertEqual(
            self._visible(self.user_a, "stock.move", receipts.move_ids), self.receipt_a.move_ids)
        quants = self.env["stock.quant"].search([("product_id", "=", self.product.id)])
        self.assertEqual(
            self._visible(self.user_a, "stock.quant", quants).location_id.warehouse_id, self.wh_a)
        types = self.wh_a.in_type_id | self.wh_b.in_type_id
        self.assertEqual(self._visible(self.user_a, "stock.picking.type", types), self.wh_a.in_type_id)
        locations = self.wh_a.lot_stock_id | self.wh_b.lot_stock_id
        self.assertEqual(self._visible(self.user_a, "stock.location", locations), self.wh_a.lot_stock_id)
        # Partner/virtual locations stay visible.
        vendors = self.env.ref("stock.stock_location_suppliers")
        self.assertEqual(self._visible(self.user_a, "stock.location", vendors), vendors)
        with self.assertRaises(AccessError):
            self.receipt_b.with_user(self.user_a).read(["name"])

    def test_manager_sees_managed_warehouse_only(self):
        receipts = self.receipt_a | self.receipt_b
        self.assertEqual(self._visible(self.manager_b, "stock.picking", receipts), self.receipt_b)
        self.assertEqual(self.manager_b.nffcd_effective_warehouse_ids, self.wh_b)

    def test_manager_of_other_warehouse_cannot_validate(self):
        with self.assertRaises(AccessError):
            self.receipt_a.with_user(self.manager_b).button_validate()
        self.assertNotEqual(self.receipt_a.state, "done")

    def test_admin_and_unrestricted_users_see_all(self):
        receipts = self.receipt_a | self.receipt_b
        admin = self.env.ref("base.user_admin")
        self.assertEqual(self._visible(admin, "stock.picking", receipts), receipts)
        self.assertEqual(self._visible(self.free_user, "stock.picking", receipts), receipts)

    def test_access_follows_changes_without_restart(self):
        receipts = self.receipt_a | self.receipt_b
        self.user_a.nffcd_allowed_warehouse_ids = self.wh_a | self.wh_b
        self.assertEqual(self._visible(self.user_a, "stock.picking", receipts), receipts)
        self.user_a.group_ids = [Command.unlink(self.restricted.id)]
        self.user_a.nffcd_allowed_warehouse_ids = False
        self.assertEqual(self._visible(self.user_a, "stock.picking", receipts), receipts)
        self.wh_b.citadel_receipt_manager_id = False
        self.assertFalse(self._visible(self.manager_b, "stock.picking", receipts))

    def test_default_warehouse_must_be_allowed(self):
        if "property_warehouse_id" not in self.env["res.users"]._fields:
            self.skipTest("sale_stock not installed")
        with self.assertRaises(ValidationError):
            self.user_a.property_warehouse_id = self.wh_b
        self.user_a.property_warehouse_id = self.wh_a

    def test_restricted_user_validates_own_receipt(self):
        receipt = self.receipt_a.with_user(self.user_a)
        receipt.action_confirm()
        receipt.move_ids.quantity = 2
        receipt.button_validate()
        self.assertEqual(self.receipt_a.state, "done")
        quant = self.env["stock.quant"].with_user(self.user_a).search([
            ("product_id", "=", self.product.id), ("location_id", "=", self.wh_a.lot_stock_id.id)])
        self.assertEqual(quant.quantity, 7)
