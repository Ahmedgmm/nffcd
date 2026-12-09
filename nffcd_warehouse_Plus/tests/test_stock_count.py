from unittest.mock import patch

from odoo import Command, modules
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestStockCount(TransactionCase):
    """«الجرد بالاعتماد»: differences are applied only after the stock manager approves."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with patch.object(modules.module, "current_test", False):
            cls.company = cls.env["res.company"].create({"name": "CNT Co"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids, tracking_disable=True))
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.company.id)])
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.keeper = Users.create({
            "name": "qa.cnt.keeper", "login": "qa.cnt.keeper.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("stock.group_stock_user").id])],
        })
        cls.manager = Users.create({
            "name": "qa.cnt.manager", "login": "qa.cnt.manager.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("stock.group_stock_manager").id])],
        })
        cls.chair_user = Users.create({
            "name": "qa.cnt.chair", "login": "qa.cnt.chair.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("stock.group_stock_user").id])],
        })
        chair_employee = cls.env["hr.employee"].create({"name": "رئيس الجرد", "user_id": cls.chair_user.id,
                                                        "company_id": cls.company.id})
        cls.count_committee = cls.env["citadel.committee"].create({
            "name": "لجنة الجرد", "committee_type": "count", "company_id": cls.company.id,
            "chairman_id": chair_employee.id,
            "member_ids": [Command.set((chair_employee | cls.env["hr.employee"].create([
                {"name": "عضو جرد %s" % i, "company_id": cls.company.id} for i in (1, 2)])).ids)],
        })
        cls.count_committee.action_activate()
        Product = cls.env["product.product"]
        cls.chair = Product.create({"name": "CNT chair", "is_storable": True, "standard_price": 100})
        cls.table = Product.create({"name": "CNT table", "is_storable": True, "standard_price": 300})
        stock = cls.warehouse.lot_stock_id
        cls.env["stock.quant"]._update_available_quantity(cls.chair, stock, 10)
        cls.env["stock.quant"]._update_available_quantity(cls.table, stock, 4)

    def _count(self):
        count = self.env["nffcd.stock.count"].with_user(self.keeper).create({})
        self.assertEqual(count.location_id, self.warehouse.lot_stock_id, "default = the issue/main store")
        count.action_load_stock()
        self.assertEqual(count.citadel_committee_id, self.count_committee, "standing count committee by default")
        self.env["ir.attachment"].create({"name": "محضر.pdf", "raw": b"x",
                                          "res_model": count._name, "res_id": count.id})
        return count

    def test_difference_needs_approval(self):
        count = self._count()
        self.assertTrue(count.name.startswith("CNT/"))
        self.assertEqual(len(count.line_ids), 2)
        self.assertFalse(count.diff_count)
        count.line_ids.filtered(lambda l: l.product_id == self.chair).counted_qty = 8
        self.assertEqual(count.diff_count, 1)
        self.assertEqual(count.diff_value, -200)
        count.action_submit()
        self.assertEqual(count.state, "pending")
        self.assertEqual(count.citadel_authority_request_id.document_type, "stock_count")
        Quant = self.env["stock.quant"]
        stock = self.warehouse.lot_stock_id
        self.assertEqual(Quant._get_available_quantity(self.chair, stock), 10, "nothing applied before approval")
        with self.assertRaises(UserError):
            count.with_user(self.manager).action_citadel_approve()  # chair first
        count.with_user(self.chair_user).action_citadel_approve()
        self.assertEqual(count.state, "pending")
        self.assertEqual(Quant._get_available_quantity(self.chair, stock), 10, "manager still to approve")
        with self.assertRaises(UserError):
            count.with_user(self.keeper).action_citadel_approve()
        count.with_user(self.manager).action_citadel_approve()
        self.assertEqual(count.state, "done")
        self.assertEqual(Quant._get_available_quantity(self.chair, stock), 8)
        self.assertEqual(Quant._get_available_quantity(self.table, stock), 4)

    def test_no_difference_applies_directly_and_back_to_draft(self):
        count = self._count()
        count.action_submit()
        self.assertEqual(count.state, "done")
        self.assertFalse(count.citadel_authority_request_id)
        count2 = self._count()
        count2.line_ids[0].counted_qty += 1
        count2.action_submit()
        count2.with_user(self.keeper).action_back_to_draft()
        self.assertEqual(count2.state, "draft")
        count2.action_cancel()
        self.assertEqual(count2.state, "cancel")
        with self.assertRaises(UserError):
            self.env["nffcd.stock.count"].with_user(self.keeper).create({}).action_submit()

    def test_submit_needs_chair_and_signed_minutes(self):
        count = self.env["nffcd.stock.count"].with_user(self.keeper).create({"citadel_committee_id": False})
        count.action_load_stock()
        with self.assertRaisesRegex(UserError, "لجنة الجرد"):
            count.action_submit()
        count.citadel_committee_id = self.count_committee
        with self.assertRaisesRegex(UserError, "محضر لجنة الجرد"):
            count.action_submit()

    def test_menu(self):
        self.assertEqual(self.env.ref("nffcd_warehouse_Plus.menu_nffcd_stock_count").name, "الجرد بالاعتماد")
        default_menu = self.env.ref("stock.menu_action_inventory_tree")
        self.assertEqual(default_menu.group_ids, self.env.ref("base.group_no_one"))

    def test_minutes_print_and_unfit_to_scrap(self):
        count = self._count()
        chair_line = count.line_ids.filtered(lambda l: l.product_id == self.chair)
        chair_line.nffcd_condition = "unfit"
        html = self.env["ir.actions.report"]._render_qweb_html(
            "nffcd_warehouse_Plus.report_nffcd_count_minutes", count.ids)[0].decode()
        self.assertIn("محضر لجنة جرد", html)
        self.assertIn("كاتب الشطب", html)
        self.assertIn("غير صالح", html)
        with self.assertRaisesRegex(UserError, "لم يُطبّق"):
            count.action_nffcd_unfit_to_scrap()
        count.action_submit()
        self.assertEqual(count.state, "done")
        count.action_nffcd_unfit_to_scrap()
        picking = count.nffcd_scrap_picking_id
        self.assertTrue(picking.picking_type_id.nffcd_is_scrap_transfer)
        self.assertEqual(picking.move_ids.product_id, self.chair)
        self.assertEqual(picking.move_ids.product_uom_qty, 10)
        self.assertTrue(picking.location_dest_id.nffcd_is_scrap_store)
        count.action_nffcd_unfit_to_scrap()
        self.assertEqual(count.nffcd_scrap_picking_id, picking, "one transfer only")
