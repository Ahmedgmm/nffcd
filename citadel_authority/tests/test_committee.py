from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.citadel_authority.models.committee_migration import migrate_authority_committees


@tagged("post_install", "-at_install")
class TestCitadelCommittee(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.other_company = cls.env["res.company"].create({"name": "Committee Other Co"})
        base = [cls.env.ref("base.group_user").id, cls.env.ref("citadel_authority.group_citadel_authority_user").id,
                cls.env.ref("purchase.group_purchase_user").id, cls.env.ref("stock.group_stock_user").id]

        def user(login, extra=()):
            return cls.env["res.users"].with_context(no_reset_password=True).create({
                "name": login, "login": login, "email": "%s@example.com" % login,
                "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set(base + list(extra))],
            })

        cls.clerk = user("cm.clerk")
        cls.approver = user("cm.approver", [cls.env.ref("citadel_authority.group_citadel_authority_manager").id])
        cls.users = user("cm.u1") | user("cm.u2") | user("cm.u3") | user("cm.u4")
        cls.e1, cls.e2, cls.e3, cls.e4 = cls.env["hr.employee"].create([
            {"name": "عضو %s" % "أبجد"[index - 1], "user_id": member.id, "company_id": cls.company.id, "job_title": "مهندس"}
            for index, member in enumerate(cls.users, 1)
        ])
        cls.outsider = cls.env["hr.employee"].create({"name": "Outsider", "company_id": cls.other_company.id})
        cls.vendor = cls.env["res.partner"].create({"name": "CM Vendor", "supplier_rank": 1})
        cls.product = cls.env["product.product"].create({"name": "CM Product", "is_storable": True})
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.company.id)], limit=1)
        cls.env["citadel.authority.policy"].search([("document_type", "=", "purchase_order")]).active = False

    def _committee(self, members=None, **values):
        return self.env["citadel.committee"].create({
            "name": "لجنة اختبار", "committee_type": "receipt", "company_id": self.company.id,
            "member_ids": [Command.set((members or (self.e1 | self.e2 | self.e3)).ids)], **values,
        })

    def _change(self, committee, **values):
        return self.env["citadel.committee.change"].with_user(self.clerk).create({
            "committee_id": committee.id, "reason": "نقل العضو", **values,
        })

    def test_create_activate_and_minimum(self):
        committee = self._committee(self.e1 | self.e2, chairman_id=self.e2.id)
        self.assertEqual(committee.state, "draft")
        with self.assertRaisesRegex(UserError, "الحد الأدنى"):
            committee.action_activate()
        committee.member_ids = [Command.link(self.e3.id)]
        committee.action_activate()
        self.assertEqual(committee.state, "active")
        self.assertEqual(committee._citadel_ordered_members()[0], self.e2)
        with self.assertRaisesRegex(UserError, "تغيير عضو"):
            committee.member_ids = [Command.link(self.e4.id)]

    def test_chairman_must_be_member_and_same_company(self):
        with self.assertRaisesRegex(ValidationError, "رئيس اللجنة ليس من أعضائها"):
            self._committee(chairman_id=self.e4.id)
        with self.assertRaises((ValidationError, UserError)):
            self._committee(self.e1 | self.e2 | self.outsider)
        committee = self._committee()
        with self.assertRaisesRegex(UserError, "من الجهة نفسها"):
            committee._citadel_check(company=self.other_company)

    def test_member_change_needs_reason_and_approval(self):
        committee = self._committee()
        committee.action_activate()
        with self.assertRaises(ValidationError):
            self._change(committee, change_type="replace", member_out_id=self.e1.id, member_in_id=self.e4.id, reason=" ")
        with self.assertRaisesRegex(UserError, "الحد الأدنى"):
            self._change(committee, change_type="remove", member_out_id=self.e1.id).action_submit()
        change = self._change(committee, change_type="replace", member_out_id=self.e1.id, member_in_id=self.e4.id)
        change.action_submit()
        self.assertEqual((change.state, change.status), ("pending", "pending"))
        self.assertEqual(committee.member_ids, self.e1 | self.e2 | self.e3)
        self.assertIn(self.approver, change.citadel_authority_request_id.current_step_ids.eligible_user_ids)
        change.with_user(self.approver).action_citadel_approve()
        self.assertEqual(change.state, "applied")
        self.assertEqual(committee.member_ids, self.e2 | self.e3 | self.e4)
        self.assertIn("عضو أ", change.members_before)
        self.assertNotIn("عضو أ", change.members_after)
        self.assertTrue(any("نقل العضو" in body for body in committee.message_ids.mapped("body")))

    def test_unsaved_change_and_minutes_have_plain_name(self):
        self.assertEqual(self.env["citadel.committee.change"].new({}).display_name, "طلب تغيير جديد")
        self.assertEqual(self.env["citadel.committee.decision"].new({}).display_name, "محضر جديد")
        committee = self._committee()
        committee.action_activate()
        change = self._change(committee, change_type="add", member_in_id=self.e4.id)
        self.assertNotEqual(change.display_name, "طلب تغيير جديد")
        self.assertEqual(change.display_name, change.name)

    def test_member_change_rejected_keeps_committee(self):
        committee = self._committee()
        committee.action_activate()
        change = self._change(committee, change_type="chairman", member_in_id=self.e3.id)
        change.action_submit()
        change.citadel_authority_request_id.with_user(self.approver)._citadel_reject("غير مسبب")
        self.assertEqual(change.status, "rejected")
        self.assertFalse(committee.chairman_id)
        self.assertEqual(committee.change_count, 1)

    def test_snapshot_unaffected_and_authority_step_uses_frozen_members(self):
        committee = self._committee()
        self.warehouse.citadel_receipt_manager_id = self.clerk
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "company_id": self.company.id, "picking_type_id": self.warehouse.in_type_id.id,
            "citadel_committee_id": committee.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_qty": 2.0, "price_unit": 10.0})],
        })
        order.button_confirm()
        picking = order.picking_ids
        picking.move_ids.quantity = 2.0
        picking.with_user(self.clerk).action_citadel_request_receipt_approval()
        decision = picking.citadel_committee_decision_id
        self.assertEqual(decision._citadel_members(), self.e1 | self.e2 | self.e3)
        self.assertEqual(committee.state, "active")
        # A member leaves after the decision: the receipt keeps its approvers and its minutes.
        change = self._change(committee, change_type="replace", member_out_id=self.e1.id, member_in_id=self.e4.id)
        change.action_submit()
        change.with_user(self.approver).action_citadel_approve()
        picking.invalidate_recordset()
        self.assertEqual(picking._citadel_committee_members(), self.e1 | self.e2 | self.e3)
        self.assertEqual(picking.citadel_authority_request_id.current_step_ids.eligible_user_ids, self.users[:3])
        self.assertEqual(picking.citadel_authority_request_id.state, "pending")
        rows = picking._citadel_committee_sign_rows()
        self.assertEqual([row["name"] for row in rows][0], "عضو أ")
        html = self.env["ir.actions.report"]._render_qweb_html(
            "citadel_authority.action_report_committee_decision", decision.ids)[0].decode()
        self.assertIn("عضو أ", html)
        self.assertNotIn("عضو د", html)
        for user in self.users[:3]:
            picking.with_user(user).action_citadel_approve()
        self.assertEqual(picking.state, "done")

    def test_migration_moves_old_committee_data(self):
        cr = self.env.cr
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "company_id": self.company.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_qty": 1.0, "price_unit": 5.0})],
        })
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.warehouse.in_type_id.id, "partner_id": self.vendor.id,
        })
        scan = self.env["ir.attachment"].create({"name": "old.pdf", "raw": b"%PDF old"})
        cr.execute("""
            CREATE TABLE citadel_purchase_pricing_committee (id serial PRIMARY KEY, name varchar, order_id int,
                date date, chairman_id int, purpose text);
            CREATE TABLE citadel_pricing_committee_employee_rel (committee_id int, employee_id int);
            CREATE TABLE citadel_pricing_committee_attachment_rel (committee_id int, attachment_id int);
            CREATE TABLE citadel_po_receipt_committee_employee_rel (order_id int, employee_id int);
            CREATE TABLE citadel_picking_committee_employee_rel (picking_id int, employee_id int);
        """)
        cr.execute("""INSERT INTO citadel_purchase_pricing_committee (name, order_id, date, chairman_id, purpose)
                      VALUES ('OLD-PC1', %s, '2026-11-01', %s, 'تسعير قديم') RETURNING id""", (order.id, self.e2.id))
        old_id = cr.fetchone()[0]
        for employee in self.e1 | self.e2 | self.e3:
            cr.execute("INSERT INTO citadel_pricing_committee_employee_rel VALUES (%s, %s)", (old_id, employee.id))
            cr.execute("INSERT INTO citadel_po_receipt_committee_employee_rel VALUES (%s, %s)", (order.id, employee.id))
            cr.execute("INSERT INTO citadel_picking_committee_employee_rel VALUES (%s, %s)", (picking.id, employee.id))
        cr.execute("INSERT INTO citadel_pricing_committee_attachment_rel VALUES (%s, %s)", (old_id, scan.id))
        policy = self.env["citadel.authority.policy"]._citadel_committee_default("stock_receipt", self.company)
        cr.execute("UPDATE citadel_authority_policy SET domain = %s WHERE id = %s",
                   ("[('citadel_committee_employee_ids', '!=', False)]", policy.id))

        migrate_authority_committees(self.env)

        decision = order.citadel_pricing_decision_ids
        self.assertEqual(decision.name, "OLD-PC1")
        self.assertEqual(decision._citadel_members()[0], self.e2)
        self.assertEqual(decision.signed_attachment_ids, scan)
        self.assertEqual(order.citadel_committee_id.member_ids, self.e1 | self.e2 | self.e3)
        self.assertEqual(picking.citadel_committee_id, order.citadel_committee_id)
        self.assertEqual(order.citadel_committee_id.state, "active")
        self.assertEqual(policy.domain, "[('citadel_committee_id', '!=', False)]")
        cr.execute("SELECT to_regclass('citadel_purchase_pricing_committee')")
        self.assertIsNone(cr.fetchone()[0])
        migrate_authority_committees(self.env)  # second run is a no-op
        self.assertEqual(len(order.citadel_pricing_decision_ids), 1)
