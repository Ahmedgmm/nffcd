from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestWarehousePlusUi(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.restricted = cls.env.ref("nffcd_warehouse_Plus.group_warehouse_restricted")
        cls.show_cost = cls.env.ref("nffcd_warehouse_Plus.group_show_cost")
        cls.stock_user_group = cls.env.ref("stock.group_stock_user")
        cls.wh_a = cls.env["stock.warehouse"].create({"name": "WP A", "code": "WPA", "company_id": cls.company.id})
        cls.wh_b = cls.env["stock.warehouse"].create({"name": "WP B", "code": "WPB", "company_id": cls.company.id})

        def user(login, groups):
            return cls.env["res.users"].with_context(no_reset_password=True).create({
                "name": login, "login": login, "email": "%s@example.com" % login,
                "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set(groups)],
            })

        cls.keeper = user("wp.keeper", [cls.stock_user_group.id])
        cls.manager = user("wp.manager", [cls.env.ref("stock.group_stock_manager").id])
        cls.accountant = user("wp.accountant", [cls.env.ref("account.group_account_readonly").id])
        cls.plain = user("wp.plain", [cls.env.ref("base.group_user").id])

    # --- 1. Transfer locations follow the operation -------------------------
    def test_storekeeper_locations_locked(self):
        Picking = self.env["stock.picking"].with_user(self.keeper)
        new = Picking.with_context(default_picking_type_id=self.wh_a.int_type_id.id).new({
            "picking_type_id": self.wh_a.int_type_id.id})
        self.assertTrue(new.nffcd_lock_locations)
        self.assertTrue(new.nffcd_lock_picking_type)
        self.assertEqual(new.location_id._origin, self.wh_a.lot_stock_id)
        self.assertFalse(new.location_dest_id, "«إلى» must not repeat «من»")
        self.assertEqual(new.nffcd_allowed_source_location_ids._origin, self.wh_a.lot_stock_id)
        dest = new.nffcd_allowed_dest_location_ids._origin
        self.assertIn(self.wh_b.lot_stock_id, dest)
        self.assertNotIn(self.wh_a.lot_stock_id, dest)
        self.assertFalse(dest.filtered(lambda l: l.usage not in ("internal", "transit")))

        receipt = Picking.new({"picking_type_id": self.wh_a.in_type_id.id})
        self.assertFalse(receipt.nffcd_lock_picking_type)
        self.assertEqual(receipt.nffcd_allowed_dest_location_ids._origin, self.wh_a.lot_stock_id)

    def test_manager_locations_free(self):
        new = self.env["stock.picking"].with_user(self.manager).with_context(
            default_picking_type_id=self.wh_a.int_type_id.id).new({"picking_type_id": self.wh_a.int_type_id.id})
        self.assertFalse(new.nffcd_lock_locations)
        self.assertFalse(new.nffcd_lock_picking_type)
        self.assertTrue(new.location_dest_id)

    # --- 2. Cost visibility ---------------------------------------------------
    def test_show_cost_group_defaults(self):
        self.assertFalse(self.keeper.nffcd_show_cost)
        self.assertTrue(self.manager.nffcd_show_cost)
        self.assertTrue(self.accountant.nffcd_show_cost)
        self.keeper.nffcd_show_cost = True
        self.assertIn(self.show_cost, self.keeper.all_group_ids)
        self.keeper.nffcd_show_cost = False
        self.assertNotIn(self.show_cost, self.keeper.all_group_ids)

    def _has_field(self, user, model, field, view_type="list", view=None):
        arch = self.env[model].with_user(user).get_views([(view and self.env.ref(view).id, view_type)])[
            "views"][view_type]["arch"]
        return bool(etree.fromstring(arch).xpath("//field[@name='%s']" % field))

    def test_cost_hidden_from_storekeeper(self):
        self.assertFalse(self._has_field(self.keeper, "product.template", "standard_price",
                                         "form", "product.product_template_form_view"))
        self.assertTrue(self._has_field(self.manager, "product.template", "standard_price",
                                        "form", "product.product_template_form_view"))
        self.assertFalse(self._has_field(self.keeper, "product.product", "total_value",
                                         "list", "stock.product_product_stock_tree"))
        self.assertTrue(self._has_field(self.accountant, "product.product", "total_value",
                                        "list", "stock.product_product_stock_tree"))
        valuation = self.env.ref("stock_account.stock_move_valuation_action")
        self.assertIn(self.show_cost, valuation.group_ids)

    # --- 3. One-step setup ----------------------------------------------------
    def test_wizard_restricts_in_one_step(self):
        self.plain.nffcd_show_cost = True
        wizard = self.env["nffcd.warehouse.restrict.wizard"].with_user(self.manager).with_context(
            default_user_id=self.plain.id).create({"warehouse_ids": [Command.set(self.wh_b.ids)]})
        self.assertTrue(wizard.show_cost)
        self.assertEqual(wizard.picking_type_ids.warehouse_id, self.wh_b)
        wizard.show_cost = False
        wizard.action_apply()
        self.assertTrue(self.plain.nffcd_warehouse_restricted)
        self.assertTrue(self.plain.has_group("stock.group_stock_user"))
        self.assertEqual(self.plain.nffcd_allowed_warehouse_ids, self.wh_b)
        self.assertFalse(self.plain.nffcd_show_cost)
        if "property_warehouse_id" in self.plain._fields:
            self.assertEqual(self.plain.property_warehouse_id, self.wh_b)
        receipts = self.env["stock.picking.type"].with_user(self.plain).search(
            [("id", "in", (self.wh_a.in_type_id | self.wh_b.in_type_id).ids)])
        self.assertEqual(receipts, self.wh_b.in_type_id)

        self.plain.with_user(self.manager).action_nffcd_unrestrict_warehouses()
        self.assertFalse(self.plain.nffcd_warehouse_restricted)

    def test_wizard_needs_stock_manager(self):
        wizard = self.env["nffcd.warehouse.restrict.wizard"].with_context(
            default_user_id=self.plain.id).create({"warehouse_ids": [Command.set(self.wh_b.ids)]})
        with self.assertRaises(AccessError):
            wizard.with_user(self.keeper).action_apply()
        with self.assertRaises(AccessError):
            self.plain.with_user(self.keeper).action_nffcd_unrestrict_warehouses()

    # --- 4. Inventory overview ------------------------------------------------
    def test_overview_shows_only_own_cards(self):
        orphan = self.env["stock.picking.type"].create({
            "name": "WP no warehouse", "code": "internal", "sequence_code": "WPX",
            "company_id": self.company.id, "warehouse_id": False,
            "default_location_src_id": self.wh_a.lot_stock_id.id,
            "default_location_dest_id": self.wh_a.lot_stock_id.id,
        })
        self.keeper.write({"group_ids": [Command.link(self.restricted.id)],
                           "nffcd_allowed_warehouse_ids": [Command.set(self.wh_a.ids)]})
        types = orphan | self.wh_a.in_type_id | self.wh_b.in_type_id
        PType = self.env["stock.picking.type"].with_user(self.keeper)
        cards = PType.search([("id", "in", types.ids), ("nffcd_in_my_overview", "=", True)])
        self.assertEqual(cards, self.wh_a.in_type_id)
        # The operation without a warehouse is still reachable, just not a card.
        self.assertIn(orphan, PType.search([("id", "in", types.ids)]))
        free = self.env["stock.picking.type"].with_user(self.manager).search(
            [("id", "in", types.ids), ("nffcd_in_my_overview", "=", True)])
        self.assertEqual(free, types)
        action = self.env.ref("stock.stock_picking_type_action")
        self.assertIn("nffcd_in_my_overview", action.domain)
