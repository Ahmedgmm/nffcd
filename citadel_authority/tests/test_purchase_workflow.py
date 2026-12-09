
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestCitadelPurchaseWorkflow(TransactionCase):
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

        cls.buyer = user("pw.buyer")
        cls.wh_admin = user("pw.wh.admin")
        cls.members = user("pw.m1") | user("pw.m2") | user("pw.m3")
        cls.employees = cls.env["hr.employee"].create([
            {"name": member.name, "user_id": member.id, "company_id": cls.company.id, "job_title": "مهندس"}
            for member in cls.members
        ])
        cls.plain_employees = cls.env["hr.employee"].create([
            {"name": "Paper Member %s" % index, "company_id": cls.company.id} for index in range(3)
        ])
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.company.id)], limit=1)
        cls.warehouse.citadel_receipt_manager_id = cls.wh_admin
        cls.vendor = cls.env["res.partner"].create({"name": "PW Vendor", "supplier_rank": 1})
        cls.product = cls.env["product.product"].create({"name": "PW Product", "is_storable": True})
        # No PO policy: keep the purchase-order level out of these committee tests.
        cls.env["citadel.authority.policy"].search([("document_type", "=", "purchase_order")]).active = False

    def _order(self, price=50.0):
        return self.env["purchase.order"].with_user(self.buyer).create({
            "partner_id": self.vendor.id,
            "company_id": self.company.id,
            "user_id": self.buyer.id,
            "picking_type_id": self.warehouse.in_type_id.id,
            "order_line": [Command.create({
                "product_id": self.product.id, "product_qty": 4.0, "price_unit": price,
            })],
        })

    def _committee(self, employees=None, committee_type="receipt", **values):
        return self.env["citadel.committee"].create({
            "name": "PW %s" % committee_type, "committee_type": committee_type, "company_id": self.company.id,
            "member_ids": [Command.set((employees or self.employees).ids)], **values,
        })

    def _set_committee(self, order, employees=None):
        order.with_user(self.buyer).citadel_committee_id = self._committee(employees)
        return order.with_user(self.buyer).button_confirm()

    def _pricing(self, order, employees=None, **values):
        committee = self._committee(employees or self.plain_employees, "pricing", **values)
        return self.env["citadel.committee.decision"].with_user(self.buyer).create({
            "committee_id": committee.id, "res_model": order._name, "res_id": order.id,
        })

    def test_pricing_committee_requires_signed_scan_and_prices(self):
        order = self._order(price=0.0)
        action = order.with_user(self.buyer).action_view_pricing_committees()
        self.assertEqual((action["res_model"], action["view_mode"], action["target"]),
                         ("citadel.committee.decision", "form", "new"))
        with self.assertRaisesRegex(UserError, "الحد الأدنى"):
            self._pricing(order, self.plain_employees[:2])
        committee = self._pricing(order, chairman_id=self.plain_employees[1].id)
        self.assertEqual(committee.committee_id.state, "active")
        self.assertEqual(committee._citadel_members()[0], self.plain_employees[1])
        self.assertEqual(order.citadel_pricing_decision_ids, committee)
        self.assertEqual(order.with_user(self.buyer).action_view_pricing_committees()["view_mode"], "list,form")
        pdf, _type = self.env["ir.actions.report"]._render_qweb_html(
            "citadel_authority.action_report_pricing_committee", committee.ids,
        )
        self.assertIn("محضر لجنة تسعير", pdf.decode())
        with self.assertRaisesRegex(UserError, "موقعاً"):
            order.with_user(self.buyer).button_confirm()
        attachment = self.env["ir.attachment"].with_user(self.buyer).create({
            "name": "signed.pdf", "raw": b"%PDF-1.4 signed",
            "res_model": committee._name, "res_id": committee.id,
        })
        committee.signed_attachment_ids = [Command.set(attachment.ids)]
        with self.assertRaisesRegex(UserError, "أسعار لجنة التسعير"):
            order.with_user(self.buyer).button_confirm()
        order.order_line.price_unit = 75.0
        with self.assertRaisesRegex(UserError, "لم تُحدد لجنة الفحص والاستلام"):
            order.with_user(self.buyer).button_confirm()
        self._set_committee(order)
        self.assertEqual(order.state, "purchase")
        with self.assertRaisesRegex(UserError, "لا يمكن تشكيل لجنة التسعير"):
            committee.with_user(self.buyer).purpose = "late edit"
        committee.with_user(self.buyer).signed_attachment_ids = [Command.set(attachment.ids)]

    def test_receipt_committee_parallel_approval_and_manager_validation(self):
        order = self._order()
        with self.assertRaisesRegex(UserError, "لم تُحدد لجنة الفحص والاستلام"):
            order.with_user(self.buyer).button_confirm()
        with self.assertRaisesRegex(UserError, "الحد الأدنى"):
            self._set_committee(order, self.employees[:2])
        self._set_committee(order)
        self.assertEqual(order.state, "purchase")
        picking = order.picking_ids
        self.assertEqual(picking.citadel_committee_id, order.citadel_committee_id)
        # The approval does not start at PO approval: the warehouse manager initiates it.
        self.assertFalse(picking.citadel_authority_request_id)
        self.assertTrue(picking.with_user(self.wh_admin).citadel_receipt_can_request)
        self.assertFalse(picking.with_user(self.members[0]).citadel_receipt_can_request)
        with self.assertRaisesRegex(UserError, "لمسؤول المخزن"):
            picking.with_user(self.members[0]).action_citadel_request_receipt_approval()
        picking.move_ids.quantity = 0.0
        with self.assertRaisesRegex(UserError, "لم تُدخل أي كمية مستلمة"):
            picking.with_user(self.wh_admin).action_citadel_request_receipt_approval()
        with self.assertRaisesRegex(UserError, "طلب اعتماد الاستلام"):
            picking.with_user(self.wh_admin).button_validate()

        picking.move_ids.quantity = 4.0
        picking.with_user(self.wh_admin).action_citadel_request_receipt_approval()
        request = picking.citadel_authority_request_id
        self.assertEqual(request.state, "pending")
        self.assertEqual(request.requested_by_id, self.wh_admin)
        self.assertEqual(request.current_step_ids.eligible_user_ids, self.members)
        self.assertEqual(picking.citadel_committee_decision_id._citadel_members(), self.employees)
        with self.assertRaisesRegex(UserError, "يُرحّل الاستلام تلقائياً"):
            picking.with_user(self.wh_admin).button_validate()
        with self.assertRaisesRegex(UserError, "لمسؤول المخزن"):
            picking.with_user(self.members[0]).button_validate()

        for member in self.members[::-1][:2]:
            picking.with_user(member).action_citadel_approve()
        self.assertEqual(picking.state, "assigned")
        # The last approver has no stock rights at all: the posting runs with the manager's rights.
        stock_groups = self.env.ref("stock.group_stock_user") | self.env.ref("purchase.group_purchase_user")
        self.members[0].group_ids = [Command.unlink(group.id) for group in stock_groups]
        self.assertFalse(self.members[0].has_group("stock.group_stock_user"))
        request.with_user(self.members[0]).action_approve()
        self.assertEqual(picking.state, "done")
        self.assertEqual(request.state, "completed")
        self.assertEqual(picking.move_ids.write_uid, self.wh_admin)
        self.assertIn("تم ترحيل الاستلام تلقائياً", picking.message_ids[:3].mapped("body")[0] + "".join(picking.message_ids[:3].mapped("body")))
        html, _type = self.env["ir.actions.report"]._render_qweb_html(
            "citadel_authority.action_report_receipt_committee", picking.ids,
        )
        self.assertIn("محضر فحص واستلام", html.decode())

    def test_quantity_change_needs_new_committee_approval_and_backorder(self):
        order = self._order()
        self._set_committee(order)
        picking = order.picking_ids
        picking.move_ids.quantity = 4.0
        picking.with_user(self.wh_admin).action_citadel_request_receipt_approval()
        first_request = picking.citadel_authority_request_id
        for member in self.members[:2]:
            picking.with_user(member).action_citadel_approve()
        # Quantity changed while the committee is still deciding: no automatic posting.
        picking.move_ids.quantity = 3.0
        picking.invalidate_recordset()
        self.assertTrue(picking.with_user(self.wh_admin).citadel_receipt_can_request)
        picking.with_user(self.members[2]).action_citadel_approve()
        self.assertNotEqual(picking.state, "done")
        self.assertTrue(picking.activity_ids.filtered(lambda activity: activity.user_id == self.wh_admin))

        picking.with_user(self.wh_admin).action_citadel_request_receipt_approval()
        second_request = picking.citadel_authority_request_id
        self.assertNotEqual(second_request, first_request)
        for member in self.members:
            picking.with_user(member).action_citadel_approve()
        self.assertEqual(picking.state, "done")
        self.assertEqual(second_request.state, "completed")
        backorder = order.picking_ids - picking
        self.assertEqual(len(backorder), 1)
        self.assertEqual(backorder.move_ids.product_uom_qty, 1.0)
        self.assertEqual(backorder.citadel_committee_id, order.citadel_committee_id)
        self.assertFalse(backorder.citadel_committee_decision_id)
        # The backorder waits for the manager to enter quantities and request approval.
        self.assertFalse(backorder.citadel_authority_request_id)

    def test_requester_and_manager_cannot_be_members(self):
        order = self._order()
        buyer_employee = self.env["hr.employee"].create({
            "name": "Buyer Employee", "user_id": self.buyer.id, "company_id": self.company.id,
        })
        with self.assertRaisesRegex(UserError, "لا يجوز أن يكون"):
            self._set_committee(order, self.employees[:2] | buyer_employee)

    def test_manual_receipt_without_committee_is_unchanged(self):
        order = self._order()
        self._set_committee(order)  # creates the company's committee policy
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.warehouse.in_type_id.id,
            "partner_id": self.vendor.id,
            "move_ids": [Command.create({
                "product_id": self.product.id, "product_uom_qty": 1.0,
                "location_id": self.warehouse.in_type_id.default_location_src_id.id,
                "location_dest_id": self.warehouse.lot_stock_id.id,
            })],
        })
        picking.action_confirm()
        picking.move_ids.quantity = 1.0
        self.assertFalse(picking.citadel_authority_requires_approval)
        picking.button_validate()
        self.assertEqual(picking.state, "done")

    def test_purchase_request_printout(self):
        department = self.env["hr.department"].create({"name": "إدارة المخازن", "company_id": self.company.id})
        requester = self.env["hr.employee"].create({
            "name": "سامح عادل", "user_id": self.buyer.id, "company_id": self.company.id,
            "department_id": department.id,
        })
        order = self._order()
        self.assertEqual(order.citadel_request_department_id, department)
        order.write({
            "citadel_purchase_purpose": "توفير آلات حاسبة",
            "citadel_purchase_method": "practice",
        })
        self.assertNotIn("citadel_estimated_amount", order._fields)
        self.company.write({"citadel_letterhead_phone": "3364739", "citadel_letterhead_fax": "3373118"})
        html, _type = self.env["ir.actions.report"]._render_qweb_html(
            "citadel_authority.action_report_purchase_request", order.ids,
        )
        html = html.decode()
        for text in ("طلب شراء", "إدارة المخازن", requester.name, "القسم الطالب للشراء", "توفير آلات حاسبة", "( ✓ )", "ممارسة",
                     "رصيد المخزن", "لا يوجد", "لجنة إحضار عروض الأسعار", "لجنة البت والترسية",
                     "3364739", "3373118"):
            self.assertIn(text, html)

    def test_letterhead_inherit_toggle(self):
        root = self.env["res.company"].create({
            "name": "Root LH", "citadel_letterhead_phone": "111", "citadel_letterhead_address": "عنوان الجهة الأم",
        })
        unit = self.env["res.company"].create({
            "name": "Unit LH", "parent_id": root.id, "citadel_letterhead_phone": "222",
        })
        self.assertTrue(unit.citadel_letterhead_inherit)
        lh = unit._citadel_letterhead()
        self.assertEqual((lh["phone"], lh["address"], lh["unit"], lh["root"]), ("111", "عنوان الجهة الأم", "Unit LH", "Root LH"))
        self.assertEqual(unit.citadel_letterhead_source_id, root)
        self.assertIn("111", unit.citadel_letterhead_preview)
        unit.citadel_letterhead_inherit = False
        lh = unit._citadel_letterhead()
        self.assertEqual((lh["phone"], lh["address"]), ("222", "عنوان الجهة الأم"))
        self.assertFalse(unit.citadel_letterhead_source_id)
        self.assertIn("222", unit.citadel_letterhead_preview)

    # ---- P2a-2: method ceilings + procurement prints ----
    def test_method_ceiling_blocks_and_suggests(self):
        self.company.write({"citadel_ceiling_direct": 100.0, "citadel_ceiling_practice": 1000.0, "citadel_ceiling_limited": 0.0})
        order = self._order(price=50.0)  # 4 x 50 = 200
        order.citadel_purchase_method = "direct"
        with self.assertRaisesRegex(UserError, "ممارسة"):
            order._citadel_check_method_ceiling()
        order.citadel_purchase_method = "practice"
        order._citadel_check_method_ceiling()
        self.assertEqual(order._citadel_method_for_amount(5000.0), "limited_tender")

    def test_purchase_record_and_cheque_letter_render(self):
        order = self._order()
        committee = self._pricing(order, self.employees, chairman_id=self.employees[:1].id)
        report = self.env["ir.actions.report"]
        html = report._render_qweb_html("citadel_authority.action_report_purchase_record", committee.ids)[0].decode()
        self.assertIn("لعدم وجود فواتير رسمية", html)
        bill = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": self.vendor.id, "invoice_date": "2026-12-01",
            "invoice_line_ids": [Command.create({"name": "x", "quantity": 1, "price_unit": 100.0, "tax_ids": False})],
        })
        html = report._render_qweb_html("citadel_authority.action_report_cheque_letter", bill.ids)[0].decode()
        self.assertIn("مستندات الشيك", html)
        self.assertEqual(bill._nffcd_cheque_letter_row()["net"], 100.0)
