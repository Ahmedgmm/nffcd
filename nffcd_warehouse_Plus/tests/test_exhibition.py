from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestExhibition(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env.company
        if not env["account.journal"].search_count([("type", "=", "bank"), ("company_id", "=", cls.company.id)]):
            env["account.journal"].create({"name": "EX bank", "code": "EXBK", "type": "bank", "company_id": cls.company.id})
        Location = env["stock.location"]
        cls.loc_a = Location._nffcd_exhibition_create(cls.company, "EX test A")
        cls.loc_b = Location._nffcd_exhibition_create(cls.company, "EX test B")
        cls.warehouse = cls.loc_a.warehouse_id
        cls.product = env["product.product"].create({"name": "EX item", "is_storable": True, "standard_price": 10.0})
        env["stock.quant"]._update_available_quantity(cls.product, cls.loc_a, 5)
        cls.executive = env["res.users"].create({
            "name": "EX executive", "login": "ex_exec_test",
            "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([env.ref("nffcd_warehouse_Plus.group_exhibition_executive").id,
                                       env.ref("stock.group_stock_user").id])],
        })

    def test_wizard_sets_up_everything(self):
        location = self.loc_a
        self.assertTrue(location.nffcd_is_exhibition)
        self.assertEqual(self.warehouse.code, "EXH")
        config = location.nffcd_pos_config_id
        self.assertEqual(config.name, "EX test A")
        self.assertEqual(config.picking_type_id.default_location_src_id, location)
        self.assertEqual(config.journal_id.type, "sale")
        self.assertEqual(config.closing_journal_id, config.journal_id)
        self.assertRegex(config.picking_type_id.sequence_code, r"^EXH/POS\d+/$")
        self.assertEqual(sorted(config.payment_method_ids.mapped("journal_id.type")), ["bank", "cash"])
        self.assertTrue(config.cash_control)
        self.assertRegex(config.payment_method_ids.filtered(lambda m: m.journal_id.type == "cash").journal_id.code, r"^EXC\d$")
        self.assertFalse(self.warehouse.pos_type_id.active or self.warehouse.out_type_id.active)
        self.assertTrue(self.warehouse.in_type_id.active)
        self.assertEqual(location.nffcd_analytic_account_id.plan_id.name, "المعارض")
        issue_type = self.env["stock.picking.type"].search([("default_location_dest_id", "=", location.id)])
        self.assertEqual(issue_type.code, "internal")
        self.assertFalse(issue_type.nffcd_transfer_approval)
        # Shared pieces are created once; running again changes nothing.
        again = self.env["stock.location"]._nffcd_exhibition_create(self.company, "EX test A")
        self.assertEqual(again, location)
        self.assertEqual(self.env["stock.warehouse"].search_count([("code", "=", "EXH"), ("company_id", "=", self.company.id)]), 1)
        self.assertEqual(self.loc_b.nffcd_pos_config_id.journal_id, config.journal_id)
        self.assertNotEqual(self.loc_b.nffcd_pos_config_id.payment_method_ids.filtered(
            lambda m: m.journal_id.type == "cash"), config.payment_method_ids.filtered(lambda m: m.journal_id.type == "cash"))

    def _transfer(self):
        ptype = self.env["stock.picking.type"].search([
            ("warehouse_id", "=", self.warehouse.id), ("nffcd_transfer_approval", "=", True),
            ("nffcd_is_exhibition_scrap", "=", False)])
        self.assertEqual(len(ptype), 1)
        return self.env["stock.picking"].create({
            "picking_type_id": ptype.id, "location_id": self.loc_a.id, "location_dest_id": self.loc_b.id,
            "move_ids": [Command.create({
                "product_id": self.product.id, "product_uom_qty": 2,
                "location_id": self.loc_a.id, "location_dest_id": self.loc_b.id})],
        })

    def test_transfer_between_exhibitions_needs_executive(self):
        picking = self._transfer()
        self.assertTrue(picking.citadel_authority_requires_approval)
        with self.assertRaisesRegex(UserError, "المدير التنفيذي"):
            picking.action_confirm()
        with self.assertRaisesRegex(UserError, "المدير التنفيذي"):
            picking.button_validate()
        picking.action_nffcd_transfer_submit()
        self.assertEqual(picking.citadel_authority_state, "pending")
        self.assertEqual(picking.citadel_authority_request_id.policy_id.reference, "EXH_TRANSFER_%s" % self.company.id)
        picking.with_user(self.executive).action_citadel_approve()
        self.assertTrue(picking.nffcd_transfer_approved)
        self.assertEqual(picking.state, "assigned")
        picking.move_ids.quantity = 2
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(self.env["stock.quant"]._get_available_quantity(self.product, self.loc_b), 2)

    def test_same_exhibition_blocked(self):
        picking = self._transfer()
        picking.location_dest_id = self.loc_a
        with self.assertRaisesRegex(UserError, "نفسه"):
            picking.action_nffcd_transfer_submit()

    def test_exhibition_scrap_needs_board(self):
        """P3a-2 S4: scrap of exhibition goods waits for «مجلس الأمناء», then is a standard scrap move."""
        self.env["stock.location"]._nffcd_exh_scrap_setup_all()
        ptype = self.env["stock.picking.type"].search([
            ("warehouse_id", "=", self.warehouse.id), ("nffcd_is_exhibition_scrap", "=", True)])
        self.assertEqual(len(ptype), 1)
        self.assertEqual(ptype.default_location_dest_id.usage, "inventory")
        board = self.env["res.users"].create({
            "name": "EX board", "login": "ex_board_test",
            "company_id": self.company.id, "company_ids": [Command.set(self.company.ids)],
            "group_ids": [Command.set([self.env.ref("nffcd_warehouse_Plus.group_exhibition_board").id])],
        })
        picking = self.env["stock.picking"].create({
            "picking_type_id": ptype.id, "location_id": self.loc_a.id,
            "location_dest_id": ptype.default_location_dest_id.id,
            "move_ids": [Command.create({"product_id": self.product.id, "product_uom_qty": 2,
                                         "location_id": self.loc_a.id,
                                         "location_dest_id": ptype.default_location_dest_id.id})],
        })
        with self.assertRaisesRegex(UserError, "مجلس الأمناء"):
            picking.action_confirm()
        picking.action_nffcd_transfer_submit()
        request = picking.citadel_authority_request_id
        self.assertEqual(request.document_type, "exhibition_scrap")
        with self.assertRaises(UserError):
            picking.with_user(self.executive).action_citadel_approve()
        picking.with_user(board).action_citadel_approve()
        self.assertTrue(picking.nffcd_transfer_approved)
        self.assertEqual(picking.move_ids.location_dest_id.usage, "inventory")
        picking.move_ids.quantity = 2
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(self.env["stock.quant"]._get_available_quantity(self.product, self.loc_a), 3)
