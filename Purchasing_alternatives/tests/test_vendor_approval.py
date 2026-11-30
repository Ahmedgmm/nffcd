from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestVendorApproval(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, nffcd_vendor_check=True, tracking_disable=True))
        cls.company = cls.env.company
        cls.env["citadel.authority.policy"].search([("company_id", "=", cls.company.id)]).active = False
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.buyer = Users.create({
            "name": "qa.va.buyer", "login": "qa.va.buyer.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("purchase.group_purchase_user").id])],
        })
        cls.manager = Users.create({
            "name": "qa.va.manager", "login": "qa.va.manager.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("purchase.group_purchase_manager").id])],
        })
        cls.vendor = cls.env["res.partner"].create({"name": "مورد جديد للاختبار", "is_company": True})
        cls.product = cls.env["product.product"].create({"name": "VA item", "purchase_ok": True})
        cls.today = fields.Date.context_today(cls.vendor)

    def _po(self):
        return self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "company_id": self.company.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_qty": 1, "price_unit": 10})],
        })

    def test_new_vendor_blocks_po_until_approved(self):
        self.assertEqual(self.vendor.nffcd_vendor_state, "new")
        po = self._po()
        with self.assertRaises(UserError):
            po.button_confirm()
        with self.assertRaises(UserError):
            po.action_citadel_request_approval()
        # Approval needs the two key documents, valid.
        with self.assertRaises(UserError):
            self.vendor.with_user(self.manager).action_nffcd_vendor_approve()
        self.vendor.nffcd_vendor_document_ids = [
            Command.create({"doc_type": "commercial_register", "number": "123", "expiry_date": self.today + timedelta(days=200)}),
            Command.create({"doc_type": "tax_card", "number": "456", "expiry_date": self.today - timedelta(days=1)}),
        ]
        self.assertIn("منتهي", self.vendor.nffcd_vendor_doc_warning)
        with self.assertRaises(UserError):
            self.vendor.with_user(self.manager).action_nffcd_vendor_approve()
        self.vendor.nffcd_vendor_document_ids.filtered(lambda d: d.doc_type == "tax_card").expiry_date = self.today + timedelta(days=30)
        self.assertFalse(self.vendor.nffcd_vendor_doc_warning)
        with self.assertRaises(UserError):
            self.vendor.with_user(self.buyer).action_nffcd_vendor_approve()
        self.vendor.with_user(self.manager).action_nffcd_vendor_approve()
        self.assertEqual(self.vendor.nffcd_vendor_state, "approved")
        self.assertEqual(self.vendor.nffcd_vendor_approved_by, self.manager)
        po.button_confirm()
        self.assertEqual(po.state, "purchase")

    def test_blocked_vendor_and_company_switch(self):
        self.vendor.nffcd_vendor_state = "approved"
        self.vendor.with_user(self.manager).action_nffcd_vendor_block()
        po = self._po()
        with self.assertRaises(UserError):
            po.button_confirm()
        self.company.nffcd_require_approved_vendor = False
        po.button_confirm()
        self.assertEqual(po.state, "purchase")

    def test_existing_vendors_approved_once(self):
        old = self.env["res.partner"].create({"name": "مورد قديم", "supplier_rank": 1})
        self.env["res.partner"]._nffcd_vendor_approve_existing()
        self.assertEqual(old.nffcd_vendor_state, "approved")
        self.assertFalse(self.env["res.partner"].search_count([("supplier_rank", ">", 0), ("nffcd_vendor_state", "=", "new"), ("id", "=", old.id)]))
