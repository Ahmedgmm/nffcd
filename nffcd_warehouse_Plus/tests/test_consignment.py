from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestConsignment(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env.company
        # bills/payments are governed elsewhere; keep only the policies this module creates
        env["citadel.authority.policy"].with_context(active_test=False).search([]).write({"active": False})
        if not env["account.journal"].search_count([("type", "=", "bank"), ("company_id", "=", cls.company.id)]):
            env["account.journal"].create({"name": "CS bank", "code": "CSBK", "type": "bank", "company_id": cls.company.id})
        cls.loc = env["stock.location"]._nffcd_exhibition_create(cls.company, "CS exhibition")
        cls.family = env["res.partner"].create({"name": "أسرة منتجة اختبار"})
        cls.category = env.ref("nffcd_warehouse_Plus.product_category_consignment")
        cls.product = env["product.product"].create({
            "name": "CS shawl", "is_storable": True, "categ_id": cls.category.id, "purchase_method": "receive"})
        cls.family.nffcd_vendor_state = "approved" if "nffcd_vendor_state" in cls.family._fields else None
        cls.executive = env["res.users"].create({  # approver = accounting manager (Ahmed 2026-12-03)
            "name": "CS accounting manager", "login": "cs_acc_test",
            "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([env.ref("account.group_account_manager").id])],
        })

    def _po(self, kind="consignment", product=None, qty=10, family=None):
        return self.env["purchase.order"].create({
            "partner_id": (family or self.family).id, "nffcd_order_kind": kind,
            "order_line": [Command.create({"product_id": (product or self.product).id, "product_qty": qty, "price_unit": 100.0, "tax_ids": [Command.clear()]})],
        })

    def _row(self):
        rows = [r for r in self.env["nffcd.consignment.statement"]._nffcd_rows(self.company) if r["partner"] == self.family]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_kind_fills_term_receipt_policy_account(self):
        po = self._po()
        self.assertEqual(po.payment_term_id.name, "أمانة – 3 شهور")
        self.assertEqual(po.picking_type_id.warehouse_id.code, "EXH")
        self.assertEqual(po.nffcd_exhibition_location_id, self.loc)
        policy = self.env["citadel.authority.policy"].search([("reference", "=", "EXH_CONSIGNMENT_%s" % self.company.id)])
        self.assertEqual(len(policy), 1)
        self.assertTrue(po.filtered_domain(policy._citadel_domain()))
        self.assertFalse(self._po(kind="normal").filtered_domain(policy._citadel_domain()))
        account = self.category.with_company(self.company).property_stock_valuation_account_id
        self.assertEqual(account.name, "مخزون بضاعة أمانات")
        main = self.company.account_stock_valuation_id
        self.assertNotEqual(account, main)
        self.assertEqual(account.code[:-1], main.code[:-1])  # sibling in the inventory group (114x)
        self.assertIn(self.env.ref("stock.group_production_lot"), self.env.ref("base.group_user").implied_ids)
        self.assertEqual(policy.step_ids.role_id.group_id, self.env.ref("account.group_account_manager"))
        if "nffcd_profit_margin" in self.category._fields:
            self.assertEqual(self.category.nffcd_profit_margin, 25.0)

    def test_existing_users_role_reused(self):
        """Remote 2026-12-05: purchasing's «ACC_MANAGER» role (named users) must be reused, not re-created."""
        company = self.env["res.company"].create({"name": "CS role company"})
        self.executive.company_ids = [Command.link(company.id)]
        Role = self.env["citadel.authority.role"].sudo()
        existing = Role.create({"name": "مدير الحسابات", "code": "ACC_MANAGER", "company_id": company.id,
                                "resolver": "users", "user_ids": [Command.set(self.executive.ids)]})
        self.assertEqual(self.env["stock.location"]._nffcd_accounting_manager_role(company), existing)

    def test_wrong_category_blocked(self):
        other = self.env["product.product"].create({"name": "CS other", "is_storable": True})
        with self.assertRaisesRegex(UserError, "بضاعة أمانات"):
            self._po(product=other).button_confirm()

    def test_full_cycle(self):
        po = self._po()
        po.button_confirm()
        self.assertEqual(po.state, "draft")
        self.assertEqual(po.citadel_authority_request_id.policy_id.reference, "EXH_CONSIGNMENT_%s" % self.company.id)
        po.with_user(self.executive).action_citadel_approve()
        self.assertEqual(po.state, "purchase")
        receipt = po.picking_ids
        self.assertEqual(receipt.location_dest_id, self.loc)
        receipt.move_ids.write({"quantity": 10, "picked": True})
        receipt.button_validate()
        self.assertEqual(receipt.state, "done")
        self.assertTrue(po.nffcd_consignment_due_date)

        po.action_create_invoice()
        bill = po.invoice_ids
        bill.invoice_date = fields.Date.today()
        bill.action_post()
        stock_line = bill.line_ids.filtered(lambda l: l.product_id == self.product)
        self.assertEqual(stock_line.account_id.name, "مخزون بضاعة أمانات")

        # sell 4 in the exhibition (same stock move as the POS order)
        pos_type = self.loc.nffcd_pos_config_id.picking_type_id
        customers = self.env.ref("stock.stock_location_customers")
        sale = self.env["stock.picking"].create({
            "picking_type_id": pos_type.id, "location_id": self.loc.id, "location_dest_id": customers.id,
            "move_ids": [Command.create({"product_id": self.product.id, "product_uom_qty": 4,
                                         "location_id": self.loc.id, "location_dest_id": customers.id})]})
        sale.action_confirm()
        sale.move_ids.write({"quantity": 4, "picked": True})
        sale.button_validate()
        row = self._row()
        self.assertEqual((row["received_qty"], row["sold_qty"], row["on_hand_qty"]), (10, 4, 6))
        self.assertAlmostEqual(row["billed_amount"], 1000.0)
        self.assertAlmostEqual(row["due_amount"], 400.0)
        self.assertEqual(row["state"], "pay")

        # partial payment of the sold value
        self.env["account.payment.register"].with_context(active_model="account.move", active_ids=bill.ids).create(
            {"amount": 400.0})._create_payments()
        row = self._row()
        self.assertAlmostEqual(row["paid_amount"], 400.0)
        self.assertAlmostEqual(row["due_amount"], 0.0)

        # 14 days before the 3-month date: reminder, then «مرتجع + تسوية»
        po._nffcd_consignment_remind(today=po.nffcd_consignment_due_date - timedelta(days=5))
        self.assertIn("بضاعة أمانات: رد غير المباع للأسرة وسداد الباقي", po.activity_ids.mapped("summary"))
        statement = self.env["nffcd.consignment.statement"].browse(
            self.env["nffcd.consignment.statement"].action_nffcd_open()["domain"][0][2])
        line = statement.filtered(lambda s: s.partner_id == self.family)
        action = line.action_nffcd_return_settle()
        refund = self.env["account.move"].browse(action["res_id"])
        self.assertEqual(refund.move_type, "in_refund")
        self.assertAlmostEqual(refund.amount_untaxed, 600.0)
        refund.invoice_date = fields.Date.today()
        refund.action_post()
        row = self._row()
        self.assertEqual((row["returned_qty"], row["on_hand_qty"]), (6, 0))
        self.assertAlmostEqual(row["billed_amount"], 400.0)
        self.assertEqual(row["state"], "done")
        self.assertTrue(self.env.ref("nffcd_warehouse_Plus.action_report_nffcd_consignment")
                        ._render_qweb_html("nffcd_warehouse_Plus.report_nffcd_consignment", self.family.ids)[0])

    def test_return_nothing_left(self):
        line = self.env["nffcd.consignment.statement"].create({
            "company_id": self.company.id, "partner_id": self.family.id, "product_id": self.product.id, "on_hand_qty": 0})
        with self.assertRaisesRegex(UserError, "الحل"):
            line.action_nffcd_return_settle()

    def _receive(self, po, qty):
        po.button_confirm()
        po.with_user(self.executive).action_citadel_approve()
        receipt = po.picking_ids
        receipt.move_ids.write({"quantity": qty, "picked": True})
        receipt.button_validate()
        return receipt

    def test_second_family_needs_batches(self):
        other = self.env["res.partner"].create({"name": "أسرة ثانية اختبار"})
        if "nffcd_vendor_state" in other._fields:
            other.nffcd_vendor_state = "approved"
        first = self._po(qty=5)
        self._receive(first, 5)
        with self.assertRaisesRegex(UserError, "المشكلة.*أسرة أخرى"):
            self._po(family=other, qty=4).button_confirm()
        self.product.tracking = "lot"
        receipt = self._receive(self._po(family=other, qty=4), 4)
        self.assertEqual(receipt.move_line_ids.lot_id.name, other.name)
        # sell 3 of the second family's batch: they count for that family, not the first one
        lot = receipt.move_line_ids.lot_id
        customers = self.env.ref("stock.stock_location_customers")
        sale = self.env["stock.picking"].create({
            "picking_type_id": self.loc.nffcd_pos_config_id.picking_type_id.id,
            "location_id": self.loc.id, "location_dest_id": customers.id,
            "move_ids": [Command.create({"product_id": self.product.id, "product_uom_qty": 3,
                                         "location_id": self.loc.id, "location_dest_id": customers.id})]})
        sale.action_confirm()
        sale.move_ids.move_line_ids.unlink()
        self.env["stock.move.line"].create({
            "move_id": sale.move_ids.id, "picking_id": sale.id, "product_id": self.product.id, "lot_id": lot.id,
            "quantity": 3, "location_id": self.loc.id, "location_dest_id": customers.id})
        sale.move_ids.picked = True
        sale.button_validate()
        rows = {r["partner"]: r for r in self.env["nffcd.consignment.statement"]._nffcd_rows(self.company)}
        self.assertEqual((rows[other]["sold_qty"], rows[other]["on_hand_qty"]), (3, 1))
        self.assertEqual((rows[self.family]["sold_qty"], rows[self.family]["on_hand_qty"]), (0, 5))
        # return the second family's batch only
        line = self.env["nffcd.consignment.statement"].browse(
            self.env["nffcd.consignment.statement"].action_nffcd_open()["domain"][0][2]).filtered(
            lambda r: r.partner_id == other)
        line.action_nffcd_return_settle()
        rows = {r["partner"]: r for r in self.env["nffcd.consignment.statement"]._nffcd_rows(self.company)}
        self.assertEqual((rows[other]["returned_qty"], rows[other]["on_hand_qty"]), (1, 0))
        self.assertEqual(rows[self.family]["on_hand_qty"], 5)
