import importlib.util
import os

from odoo import Command
from odoo.exceptions import UserError
from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install")
class TestAlternativeCommittee(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        groups = [
            cls.env.ref("citadel_authority.group_citadel_authority_user").id,
            cls.env.ref("purchase.group_purchase_user").id,
            cls.env.ref("stock.group_stock_user").id,
            cls.env.ref("base.group_user").id,
        ]

        def user(login):
            return cls.env["res.users"].with_context(no_reset_password=True).create({
                "name": login, "login": login, "email": "%s@example.com" % login,
                "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set(groups)],
            })

        cls.buyer = user("alt.buyer")
        cls.members = user("alt.m1") | user("alt.m2") | user("alt.m3")
        cls.employees = cls.env["hr.employee"].create([
            {"name": member.name, "user_id": member.id, "company_id": cls.company.id} for member in cls.members
        ])
        cls.vendor_a = cls.env["res.partner"].create({"name": "Alt Vendor A", "supplier_rank": 1})
        cls.vendor_b = cls.env["res.partner"].create({"name": "Alt Vendor B", "supplier_rank": 1})
        cls.vendor_c = cls.env["res.partner"].create({"name": "Alt Vendor C", "supplier_rank": 1})
        cls.product = cls.env["product.product"].create({"name": "Alt Service", "type": "service"})
        cls.product_2 = cls.env["product.product"].create({"name": "Alt Paper", "type": "service"})
        cls.env["citadel.authority.policy"].search([("document_type", "=", "purchase_order")]).active = False
        # Electronic committee approval is opt-in; most tests cover the electronic flow.
        cls.company.alternative_committee_approval = True

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _order(self, two_items=False):
        lines = [Command.create({"product_id": self.product.id, "product_qty": 10.0, "price_unit": 20.0})]
        if two_items:
            lines.append(Command.create({"product_id": self.product_2.id, "product_qty": 5.0, "price_unit": 30.0}))
        return self.env["purchase.order"].with_user(self.buyer).create({
            "partner_id": self.vendor_a.id, "user_id": self.buyer.id, "order_line": lines,
        })

    def _new_comparison(self, order):
        action = order.with_user(self.buyer).action_open_alternative_generator()
        self.assertEqual(action["res_model"], "purchase.alternative.committee.wizard")
        wizard = self.env["purchase.alternative.committee.wizard"].with_user(self.buyer).create({
            "order_id": order.id, "committee_id": self._award_committee().id,
        })
        action = wizard.action_create()
        return self.env["purchase.alternative.comparison"].browse(action["params"]["comparison_id"]).with_user(self.buyer)

    def _award_committee(self, chairman=None):
        return self.env["citadel.committee"].create({
            "name": "لجنة البت", "committee_type": "award", "company_id": self.company.id, "scope": "document",
            "member_ids": [Command.set(self.employees.ids)], "chairman_id": chairman.id if chairman else False,
        })

    def _add_vendor(self, comparison, partner, prices):
        vendor = comparison.vendor_ids.browse(comparison.action_add_vendor(partner.id))
        for product, price in prices.items():
            comparison.action_update_cell(self._cell(vendor, product).id, {"price_unit": price})
        return vendor

    def _cell(self, vendor, product):
        return vendor.line_ids.filtered(lambda line: line.product_id == product)

    def _comparison(self, order):
        """One item, vendor A (original, 20) vs vendor B (15)."""
        comparison = self._new_comparison(order)
        return comparison, self._add_vendor(comparison, self.vendor_b, {self.product: 15.0})

    def _three_vendors(self):
        """Two items. A: 20 / 30 (original), B: 15 / 35, C: 18 / 25 → lowest: item 1 → B, item 2 → C."""
        order = self._order(two_items=True)
        comparison = self._new_comparison(order)
        vendor_b = self._add_vendor(comparison, self.vendor_b, {self.product: 15.0, self.product_2: 35.0})
        vendor_c = self._add_vendor(comparison, self.vendor_c, {self.product: 18.0, self.product_2: 25.0})
        return order, comparison, comparison.vendor_ids.filtered("is_original"), vendor_b, vendor_c

    def _approve_all(self, comparison):
        for member in self.members:
            comparison.with_user(member).action_citadel_approve()

    def _render(self, report, records):
        return self.env["ir.actions.report"]._render_qweb_html(report, records.ids)[0].decode()

    # ------------------------------------------------------------------
    # Single-vendor award (whole offer)
    # ------------------------------------------------------------------
    def test_main_decision_needs_all_members(self):
        order = self._order()
        comparison, vendor = self._comparison(order)
        with self.assertRaisesRegex(UserError, "لم تعتمد لجنة البت والمفاضلة الترسية"):
            comparison.action_apply_main_vendor(vendor.id)
        with self.assertRaisesRegex(UserError, "لجنة البت والمفاضلة لم تعتمد قرار"):
            order.with_user(self.buyer).button_confirm()

        comparison.action_submit_main_decision(vendor.id)
        request = comparison.citadel_authority_request_id
        self.assertEqual(request.state, "pending")
        self.assertEqual(request.amount, 150.0)
        self.assertEqual(request.current_step_ids.eligible_user_ids, self.members)
        self.assertEqual(comparison.citadel_committee_decision_id._citadel_members(), self.employees)
        with self.assertRaisesRegex(UserError, "قيد الاعتماد"):
            comparison.action_update_cell(comparison.line_ids[0].id, {"price_unit": 1.0})
        with self.assertRaisesRegex(UserError, "قيد الاعتماد"):
            comparison.action_award_item(self._cell(vendor, self.product).id)
        with self.assertRaises(UserError):
            comparison.with_user(self.buyer).action_citadel_approve()

        comparison.with_user(self.members[1]).action_citadel_approve()
        comparison.with_user(self.members[2]).action_citadel_approve()
        self.assertEqual(request.state, "pending")
        with self.assertRaisesRegex(UserError, "لم تعتمد لجنة البت والمفاضلة الترسية"):
            comparison.action_apply_main_vendor(vendor.id)
        comparison.with_user(self.members[0]).action_citadel_approve()
        self.assertEqual(request.state, "approved")

        other = comparison.vendor_ids.filtered("is_original")
        with self.assertRaisesRegex(UserError, "لم تعتمد لجنة البت والمفاضلة الترسية"):
            comparison.action_apply_main_vendor(other.id)
        with self.assertRaisesRegex(UserError, "لم يُطبق على طلب الشراء"):
            order.with_user(self.buyer).button_confirm()

        html = self._render("Purchasing_alternatives.action_report_alternative_committee", comparison)
        self.assertIn("محضر لجنة البت", html)
        self.assertIn("150.00", html)

        term = self.env["account.payment.term"].create({"name": "Alt 45 days"})
        vendor.payment_term_id = term
        comparison.action_apply_main_vendor(vendor.id)
        self.assertEqual(order.payment_term_id, term)
        self.assertEqual(comparison.state, "applied")
        self.assertEqual(request.state, "completed")
        self.assertEqual(order.partner_id, self.vendor_b)
        self.assertEqual((order.order_line.product_qty, order.order_line.price_unit), (10.0, 15.0))
        self.assertFalse(comparison.award_order_ids)
        order.with_user(self.buyer).button_confirm()
        self.assertEqual(order.state, "purchase")

    def test_main_award_needs_complete_offer(self):
        order, comparison, vendor_a, vendor_b, vendor_c = self._three_vendors()
        comparison.action_update_cell(self._cell(vendor_c, self.product_2).id, {"price_unit": 0})
        self.assertEqual(vendor_c.missing_item_count, 1)
        with self.assertRaisesRegex(UserError, "ناقص 1 صنف"):
            comparison.action_submit_main_decision(vendor_c.id)
        self.assertFalse(comparison.citadel_authority_request_id)
        comparison.action_submit_main_decision(vendor_b.id)
        self.assertEqual(comparison.decision_amount, 10 * 15.0 + 5 * 35.0)

    def test_rejection_and_withdraw(self):
        order = self._order()
        comparison, vendor = self._comparison(order)
        comparison.action_submit_main_decision(vendor.id)
        request = comparison.citadel_authority_request_id
        comparison.with_user(self.members[0]).citadel_authority_request_id._citadel_reject("السعر مرتفع")
        self.assertEqual(request.state, "rejected")
        self.assertFalse(comparison._citadel_committee_approved())
        comparison.action_update_cell(self._cell(vendor, self.product).id, {"price_unit": 14.0})
        comparison.action_submit_main_decision(vendor.id)
        comparison.action_reset_committee_decision()
        self.assertEqual(comparison.citadel_authority_request_id.state, "cancelled")
        self.assertTrue(comparison.is_editable)

    # ------------------------------------------------------------------
    # Totals and badges
    # ------------------------------------------------------------------
    def test_totals_badges_and_incomplete_offers(self):
        order, comparison, vendor_a, vendor_b, vendor_c = self._three_vendors()
        data = comparison.get_table_data()
        vendors = {item["id"]: item for item in data["vendors"]}
        # Every vendor is priced on the requested quantity (10 and 5), never on an offered quantity.
        self.assertEqual(vendors[vendor_a.id]["amount_total"], 10 * 20.0 + 5 * 30.0)
        self.assertEqual(vendors[vendor_b.id]["amount_total"], 10 * 15.0 + 5 * 35.0)
        self.assertEqual(vendors[vendor_c.id]["amount_total"], 10 * 18.0 + 5 * 25.0)
        self.assertEqual([item["is_lowest_total"] for item in data["vendors"]], [False, False, True])
        self.assertEqual({item["missing_item_count"] for item in data["vendors"]}, {0})
        self.assertNotIn("allocated_qty", data["rows"][0])
        self.assertNotIn("offered_qty", data["rows"][0]["cells"][0])
        self.assertEqual(data["rows"][0]["cells"][0]["requested_qty"], 10.0)
        # Lowest price badge per cell and the default winner per item.
        row_1, row_2 = data["rows"]
        self.assertEqual([cell["vendor_id"] for cell in row_1["cells"] if cell["is_lowest_price"]], [vendor_b.id])
        self.assertEqual([cell["vendor_id"] for cell in row_2["cells"] if cell["is_lowest_price"]], [vendor_c.id])
        self.assertEqual((row_1["winner"], row_2["winner"]), (self.vendor_b.display_name, self.vendor_c.display_name))
        self.assertEqual(data["item_award_total"], 10 * 15.0 + 5 * 25.0)
        self.assertEqual(data["item_award_vendor_count"], 2)

        # An incomplete offer is flagged and never gets «أقل إجمالي», even when its total is lower.
        comparison.action_update_cell(self._cell(vendor_b, self.product_2).id, {"price_unit": 0})
        data = comparison.get_table_data()
        vendors = {item["id"]: item for item in data["vendors"]}
        self.assertEqual(vendors[vendor_b.id]["missing_item_count"], 1)
        self.assertEqual(vendors[vendor_b.id]["amount_total"], 150.0)
        self.assertFalse(vendors[vendor_b.id]["is_lowest_total"])
        self.assertTrue(vendors[vendor_c.id]["is_lowest_total"])
        # A blank vendor column is entirely missing.
        blank = comparison.vendor_ids.browse(comparison.action_add_vendor())
        self.assertEqual(blank.missing_item_count, 2)
        self.assertEqual(blank.amount_total, 0.0)
        # Changing the requested quantity re-prices every offer.
        order.order_line.filtered(lambda line: line.product_id == self.product).product_qty = 20.0
        self.assertEqual(vendor_c.amount_total, 20 * 18.0 + 5 * 25.0)

    # ------------------------------------------------------------------
    # Per-item award
    # ------------------------------------------------------------------
    def test_item_award_creates_one_order_per_winner(self):
        order, comparison, vendor_a, vendor_b, vendor_c = self._three_vendors()
        with self.assertRaisesRegex(UserError, "لم تعتمد لجنة البت والمفاضلة الترسية بالبند"):
            comparison.action_apply_item_award()
        comparison.action_submit_item_decision()
        request = comparison.citadel_authority_request_id
        self.assertEqual(comparison.decision_type, "item")
        self.assertEqual(request.amount, 10 * 15.0 + 5 * 25.0)
        self.assertEqual(
            comparison._citadel_authority_fingerprint_values()["awards"],
            sorted([[line.purchase_order_line_id.id, line.vendor_id.id] for line in (
                self._cell(vendor_b, self.product) | self._cell(vendor_c, self.product_2))]),
        )
        with self.assertRaisesRegex(UserError, "اعتُمد قرار الترسية بالبند|لم تعتمد قرار"):
            order.with_user(self.buyer).button_confirm()
        self._approve_all(comparison)
        self.assertEqual(request.state, "approved")

        action = comparison.action_apply_item_award()
        self.assertEqual(comparison.state, "applied")
        self.assertEqual(request.state, "completed")
        orders = comparison.award_order_ids
        self.assertEqual(set(action["domain"][0][2]), set(orders.ids))
        self.assertEqual(orders.partner_id.sorted("name"), self.vendor_b | self.vendor_c)
        order_b = orders.filtered(lambda po: po.partner_id == self.vendor_b)
        order_c = orders.filtered(lambda po: po.partner_id == self.vendor_c)
        self.assertEqual(
            [(line.product_id, line.product_qty, line.price_unit) for line in order_b.order_line],
            [(self.product, 10.0, 15.0)],
        )
        self.assertEqual(
            [(line.product_id, line.product_qty, line.price_unit) for line in order_c.order_line],
            [(self.product_2, 5.0, 25.0)],
        )
        # The request is cancelled but keeps every line for the comparison history and prints.
        self.assertEqual(order.state, "cancel")
        self.assertEqual(len(order.order_line), 2)
        self.assertEqual(len(comparison.get_table_data()["rows"]), 2)
        for po in orders:
            self.assertEqual(po._nffcd_comparison(), comparison)
            po.with_user(self.buyer).button_confirm()
        self.assertEqual(set(orders.mapped("state")), {"purchase"})
        with self.assertRaisesRegex(UserError, "تم تطبيق"):
            comparison.action_delete_comparison()

    def test_item_award_three_vendors_manual_pick(self):
        order, comparison, vendor_a, vendor_b, vendor_c = self._three_vendors()
        # The committee prefers the original vendor A for item 1 (quality), C keeps item 2.
        data = comparison.action_award_item(self._cell(vendor_a, self.product).id)
        self.assertEqual(data["rows"][0]["winner"], self.vendor_a.display_name)
        self.assertEqual(comparison.line_ids.filtered("is_awarded"), self._cell(vendor_a, self.product))
        # Picking again moves the award: still exactly one vendor per item.
        comparison.action_award_item(self._cell(vendor_b, self.product).id)
        comparison.action_award_item(self._cell(vendor_a, self.product).id)
        self.assertEqual(comparison.line_ids.filtered("is_awarded"), self._cell(vendor_a, self.product))
        self.assertEqual(data["item_award_total"], 10 * 20.0 + 5 * 25.0)
        with mute_logger("odoo.sql_db"), self.assertRaises(Exception), self.env.cr.savepoint():
            self._cell(vendor_b, self.product).sudo().is_awarded = True
            self.env.flush_all()
        self.env.invalidate_all()

        comparison.action_submit_item_decision()
        self._approve_all(comparison)
        comparison.action_apply_item_award()
        orders = comparison.award_order_ids
        self.assertEqual(len(orders), 2)
        self.assertEqual(
            sorted((po.partner_id.name, line.product_id.name, line.product_qty, line.price_unit)
                   for po in orders for line in po.order_line),
            [("Alt Vendor A", "Alt Service", 10.0, 20.0), ("Alt Vendor C", "Alt Paper", 5.0, 25.0)],
        )
        self.assertEqual(sum(orders.mapped("amount_untaxed")), comparison.decision_amount)

    def test_item_award_guards(self):
        order, comparison, vendor_a, vendor_b, vendor_c = self._three_vendors()
        reference = comparison.vendor_ids.browse(comparison.action_add_vendor())
        comparison.action_update_vendor(reference.id, {"partner_id": "reference"})
        comparison.action_update_cell(self._cell(reference, self.product).id, {"price_unit": 1.0})
        with self.assertRaisesRegex(UserError, "استرشادي"):
            comparison.action_award_item(self._cell(reference, self.product).id)
        comparison.action_update_cell(self._cell(vendor_b, self.product_2).id, {"price_unit": 0})
        with self.assertRaisesRegex(UserError, "بلا سعر"):
            comparison.action_award_item(self._cell(vendor_b, self.product_2).id)
        # The cheaper reference price never wins an item.
        self.assertEqual(comparison.get_table_data()["rows"][0]["winner"], self.vendor_b.display_name)
        # An item nobody priced blocks the per-item award.
        for vendor in (vendor_a, vendor_c):
            comparison.action_update_cell(self._cell(vendor, self.product_2).id, {"price_unit": 0})
        with self.assertRaisesRegex(UserError, "لا يوجد سعر من أي مورد للصنف: .*Alt Paper"):
            comparison.action_submit_item_decision()
        self.assertFalse(comparison.citadel_authority_request_id)

    def test_item_award_single_winner_updates_request(self):
        order, comparison, vendor_a, vendor_b, vendor_c = self._three_vendors()
        comparison.action_award_item(self._cell(vendor_b, self.product_2).id)
        comparison.action_submit_item_decision()
        self._approve_all(comparison)
        action = comparison.action_apply_item_award()
        self.assertEqual(action["res_id"], order.id)
        self.assertFalse(comparison.award_order_ids)
        self.assertEqual(order.partner_id, self.vendor_b)
        self.assertEqual(order.order_line.mapped("price_unit"), [15.0, 35.0])
        self.assertEqual(order.order_line.mapped("product_qty"), [10.0, 5.0])
        order.with_user(self.buyer).button_confirm()
        self.assertEqual(order.state, "purchase")

    def test_fingerprint_includes_item_winners(self):
        order, comparison, vendor_a, vendor_b, vendor_c = self._three_vendors()
        comparison.action_submit_item_decision()
        self._approve_all(comparison)
        self.assertTrue(comparison._citadel_committee_approved("item"))
        # Moving an award behind the committee's back voids the approval.
        self._cell(vendor_a, self.product).sudo().is_awarded = True
        self.assertFalse(comparison._citadel_committee_approved("item"))
        with self.assertRaisesRegex(UserError, "لم تعتمد لجنة البت والمفاضلة الترسية بالبند"):
            comparison.action_apply_item_award()

    # ------------------------------------------------------------------
    # Other behaviour
    # ------------------------------------------------------------------
    def test_unused_comparison_does_not_block(self):
        order = self._order()
        self.env["purchase.alternative.comparison"].create_from_order(order)
        order.with_user(self.buyer).button_confirm()
        self.assertEqual(order.state, "purchase")

    def test_offers_sheet_fields_and_print(self):
        order = self._order()
        chairman = self.employees.sorted("name")[-1]
        wizard = self.env["purchase.alternative.committee.wizard"].with_user(self.buyer).create({
            "order_id": order.id, "committee_id": self._award_committee(chairman).id,
        })
        comparison = self.env["purchase.alternative.comparison"].browse(
            wizard.action_create()["params"]["comparison_id"]
        ).with_user(self.buyer)
        self.assertEqual(comparison._citadel_committee_members()[:1], chairman)
        self.assertEqual(comparison.get_table_data()["authority"]["chairman"], chairman.name)
        vendor = comparison.vendor_ids.browse(comparison.action_add_vendor(self.vendor_b.id))
        term = self.env["account.payment.term"].create({"name": "دفع خلال 30 يوم من التوريد"})
        data = comparison.action_update_vendor(vendor.id, {"payment_term_id": str(term.id)})
        self.assertEqual(vendor.payment_term_id, term)
        self.assertIn(term.id, [item["payment_term_id"] for item in data["vendors"]])
        self.assertIn(term.id, [item["id"] for item in data["payment_term_options"]])
        data = comparison.action_update_technical_opinion("مطابق للمواصفات")
        self.assertEqual(data["technical_opinion"], "مطابق للمواصفات")
        comparison.citadel_committee_id.action_activate()
        with self.assertRaisesRegex(UserError, "تغيير عضو"):
            comparison.citadel_committee_id.chairman_id = self.employees[0]  # formed committee: change via request
        html = self._render("Purchasing_alternatives.action_report_alternative_offers_sheet", comparison)
        for text in (order.name.lstrip("P0123456789") or "P", "دفع خلال", "مطابق للمواصفات", "رئيس اللجنة"):
            self.assertIn(text, html)
        self.assertNotIn("مدة سريان العرض", html)

    def test_pricing_committee_reference_column(self):
        order = self._order()
        comparison, vendor = self._comparison(order)
        reference = comparison.vendor_ids.browse(comparison.action_add_vendor())
        data = comparison.action_update_vendor(reference.id, {"partner_id": "reference"})
        self.assertTrue(reference.is_reference)
        self.assertFalse(reference.partner_id)
        comparison.action_update_cell(reference.line_ids.id, {"price_unit": 5.0})
        self.assertEqual(reference.amount_total, 50.0)
        data = comparison.get_table_data()
        row = data["rows"][0]
        # Cheapest price (5) is the reference: it is neither best price, nor winner, nor lowest total.
        ref_cell = next(cell for cell in row["cells"] if cell["is_reference"])
        self.assertFalse(ref_cell["is_lowest_price"] or ref_cell["is_winner"])
        best = next(cell for cell in row["cells"] if cell["is_lowest_price"])
        self.assertEqual(best["vendor_id"], vendor.id)
        self.assertEqual(row["winner"], self.vendor_b.display_name)
        self.assertEqual([item["is_lowest_total"] for item in data["vendors"]], [False, True, False])
        self.assertIn("لجنة تسعير", [item["partner"] for item in data["vendors"]])
        with self.assertRaisesRegex(UserError, "استرشادي"):
            comparison.action_submit_main_decision(reference.id)
        with self.assertRaises(Exception):
            comparison.vendor_ids.browse(comparison.action_add_vendor()).write({"is_reference": True})
        html = self._render("Purchasing_alternatives.action_report_alternative_offers_sheet", comparison)
        self.assertIn("لجنة تسعير (استرشادي)", html)
        comparison.action_submit_item_decision()
        self.assertEqual(comparison.decision_amount, 10 * 15.0)
        self._approve_all(comparison)
        comparison.action_apply_item_award()
        self.assertEqual(order.partner_id, self.vendor_b)
        self.assertEqual(comparison.state, "applied")

    # ------------------------------------------------------------------
    # Paper mode (default): members sign the printed minutes
    # ------------------------------------------------------------------
    def _paper(self):
        self.company.alternative_committee_approval = False

    def _attach_signed(self, comparison):
        attachment = self.env["ir.attachment"].create({
            "name": "signed.pdf", "raw": b"%PDF-1.4 signed", "res_model": comparison._name, "res_id": comparison.id,
        })
        comparison.signed_attachment_ids = [Command.link(attachment.id)]

    def test_paper_setting_default_off(self):
        company = self.env["res.company"].create({"name": "Alt Paper Co"})
        self.assertFalse(company.alternative_committee_approval)

    def test_paper_main_needs_signed_minutes(self):
        self._paper()
        order = self._order()
        comparison, vendor = self._comparison(order)
        self.assertTrue(comparison.citadel_paper_mode)
        self.assertTrue(comparison.get_table_data()["authority"]["paper"])
        with self.assertRaisesRegex(UserError, "غير مفعل"):
            comparison.action_submit_main_decision(vendor.id)
        with self.assertRaisesRegex(UserError, "لم يُرفق محضر لجنة البت"):
            comparison.action_apply_main_vendor(vendor.id)
        with self.assertRaisesRegex(UserError, "المحضر الموقع"):
            order.with_user(self.buyer).button_confirm()
        html = self._render("Purchasing_alternatives.action_report_alternative_committee", comparison)
        self.assertNotIn("الاعتماد الإلكتروني", html)
        self._attach_signed(comparison)
        comparison.action_apply_main_vendor(vendor.id)
        self.assertFalse(comparison.citadel_authority_request_id)
        self.assertEqual((comparison.state, comparison.decision_type), ("applied", "main"))
        self.assertEqual(order.partner_id, self.vendor_b)
        order.with_user(self.buyer).button_confirm()
        self.assertEqual(order.state, "purchase")

    def test_paper_committee_formed_must_finish_or_delete(self):
        self._paper()
        order = self._order()
        wizard = self.env["purchase.alternative.committee.wizard"].with_user(self.buyer).create({
            "order_id": order.id, "committee_id": self._award_committee().id,
        })
        wizard.action_create()
        comparison = order.alternative_comparison_ids.with_user(self.buyer)
        self.assertEqual(len(comparison.vendor_ids), 1)
        with self.assertRaisesRegex(UserError, "حذف المقارنة"):
            order.with_user(self.buyer).button_confirm()
        action = comparison.action_delete_comparison()
        self.assertEqual(action["res_id"], order.id)
        self.assertFalse(order.alternative_comparison_ids)
        order.with_user(self.buyer).button_confirm()
        self.assertEqual(order.state, "purchase")

    def test_paper_item_award(self):
        self._paper()
        order, comparison, vendor_a, vendor_b, vendor_c = self._three_vendors()
        with self.assertRaisesRegex(UserError, "غير مفعل"):
            comparison.action_submit_item_decision()
        with self.assertRaisesRegex(UserError, "لم يُرفق محضر لجنة البت"):
            comparison.action_apply_item_award()
        self.assertFalse(comparison.decision_type)
        self._attach_signed(comparison)
        comparison.action_apply_item_award()
        self.assertEqual((comparison.state, comparison.decision_type), ("applied", "item"))
        orders = comparison.award_order_ids
        self.assertEqual(orders.partner_id.sorted("name"), self.vendor_b | self.vendor_c)
        for po in orders:
            po.with_user(self.buyer).button_confirm()
        self.assertEqual(set(orders.mapped("state")), {"purchase"})
        self.assertEqual(order.state, "cancel")

    # ------------------------------------------------------------------
    # Prints
    # ------------------------------------------------------------------
    def test_prints_with_item_award(self):
        order, comparison, vendor_a, vendor_b, vendor_c = self._three_vendors()
        comparison.action_update_cell(self._cell(vendor_a, self.product_2).id, {"price_unit": 0})
        comparison.action_submit_item_decision()
        self._approve_all(comparison)
        html = self._render("Purchasing_alternatives.action_report_alternative_committee", comparison)
        self.assertIn("الترسية بالبند", html)
        self.assertIn("ناقص 1 صنف", html)
        sheet = self._render("Purchasing_alternatives.action_report_alternative_offers_sheet", comparison)
        self.assertIn("الترسية بالبند على الموردين", sheet)
        memo = self._render("Purchasing_alternatives.action_report_award_memo", comparison)
        rtl = self.env["citadel.authority.mixin"]._citadel_rtl
        self.assertIn(str(rtl("Alt Vendor B")), memo)
        self.assertIn(str(rtl("Alt Vendor C")), memo)
        self.assertEqual(comparison._nffcd_award_rows(), [("Alt Vendor B", 150.0), ("Alt Vendor C", 125.0)])
        comparison.action_apply_item_award()
        for po in comparison.award_order_ids:
            self.assertIn("أمر توريد", self._render("Purchasing_alternatives.action_report_supply_order", po))
        # Prints of an applied comparison still render from the cancelled request.
        self.assertIn("الترسية بالبند", self._render("Purchasing_alternatives.action_report_alternative_committee", comparison))

    def test_procurement_prints(self):
        """P2a-2: «عرض أسعار» per comparison vendor, «أمر توريد», «مذكرة ترسية»."""
        order = self._order()
        comparison, vendor = self._comparison(order)
        self.assertIn(self.vendor_b, order._nffcd_rfq_partners())
        html = self._render("Purchasing_alternatives.action_report_price_request", order)
        self.assertIn("ممارسة رقم", html)
        html = self._render("Purchasing_alternatives.action_report_supply_order", order)
        self.assertIn("خصم الضرائب المستحقة", html)
        html = self._render("Purchasing_alternatives.action_report_award_memo", comparison)
        self.assertIn("إدارة الحسابات", html)

    # ------------------------------------------------------------------
    # Migration 20.0.1.18.0: old quantity split data
    # ------------------------------------------------------------------
    def _run_migration(self):
        path = os.path.join(get_module_path("Purchasing_alternatives"), "migrations", "20.0.1.18.0", "post-migrate.py")
        spec = importlib.util.spec_from_file_location("purchasing_alternatives_migrate_20_0_1_18_0", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.env.flush_all()
        module.migrate(self.env.cr, "20.0.1.17.0")
        self.env.invalidate_all()

    def test_migration_of_split_data(self):
        cr = self.env.cr
        # Applied split: A took 4 and B took 6 of item 1, C took item 2 → B and C are the winners.
        applied_order, applied, a1, b1, c1 = self._three_vendors()
        # Draft split waiting for approval → decision dropped, request withdrawn.
        draft_order, draft, a2, b2, c2 = self._three_vendors()
        draft.action_submit_main_decision(b2.id)
        # Draft main decision approved → request withdrawn (the approved offer had quantities).
        main_order = self._order()
        main, main_vendor = self._comparison(main_order)
        main.action_submit_main_decision(main_vendor.id)
        self._approve_all(main)
        posted = self.env["purchase.order"].create({
            "partner_id": self.vendor_b.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_qty": 6.0, "price_unit": 15.0})],
        })
        posted.button_confirm()
        self.env.flush_all()
        cr.execute("UPDATE purchase_order SET alternative_source_comparison_id = %s WHERE id = %s", (applied.id, posted.id))

        cr.execute("ALTER TABLE purchase_alternative_line ADD COLUMN offered_qty numeric")
        cr.execute("UPDATE purchase_alternative_line SET offered_qty = 0, price_subtotal = 999")
        for line, qty in ((self._cell(a1, self.product), 4), (self._cell(b1, self.product), 6),
                          (self._cell(c1, self.product_2), 5), (self._cell(b2, self.product), 10)):
            cr.execute("UPDATE purchase_alternative_line SET offered_qty = %s WHERE id = %s", (qty, line.id))
        cr.execute("UPDATE purchase_alternative_comparison SET decision_type = 'split', state = 'applied' WHERE id = %s", (applied.id,))
        cr.execute("UPDATE purchase_alternative_comparison SET decision_type = 'split' WHERE id = %s", (draft.id,))
        self.env.invalidate_all()

        self._run_migration()

        self.assertEqual((applied.state, applied.decision_type), ("applied", "item"))
        self.assertEqual(applied.line_ids.filtered("is_awarded"), self._cell(b1, self.product) | self._cell(c1, self.product_2))
        self.assertEqual(applied.decision_amount, 10 * 15.0 + 5 * 25.0)
        self.assertFalse(draft.decision_type)
        self.assertEqual(draft.citadel_authority_request_id.state, "cancelled")
        self.assertTrue(any("ترسية بالبند" in str(message.body) for message in draft.message_ids))
        self.assertEqual(main.decision_type, "main")
        self.assertEqual(main.citadel_authority_request_id.state, "cancelled")
        self.assertTrue(main.is_editable)
        # Stored line totals follow the requested quantity again.
        self.assertEqual(self._cell(b1, self.product).price_subtotal, 150.0)
        self.assertEqual(self._cell(c2, self.product_2).price_subtotal, 125.0)
        # Confirmed purchase orders are untouched.
        self.assertEqual((posted.state, posted.order_line.product_qty, posted.amount_untaxed), ("purchase", 6.0, 90.0))
        # The old comparisons still print.
        for comparison in applied | draft | main:
            self._render("Purchasing_alternatives.action_report_alternative_committee", comparison)
            self._render("Purchasing_alternatives.action_report_alternative_offers_sheet", comparison)
        # Running it again (column gone in real upgrades) is harmless here too.
        self._run_migration()
        self.assertEqual(applied.line_ids.filtered("is_awarded"), self._cell(b1, self.product) | self._cell(c1, self.product_2))
