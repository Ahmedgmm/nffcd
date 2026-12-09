from unittest.mock import patch

from odoo import Command, modules
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestProductCoding(TransactionCase):
    """«طلب صنف جديد»: coding committee approves, product gets the category code RM-0001."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with patch.object(modules.module, "current_test", False):
            cls.company = cls.env["res.company"].create({"name": "COD Co"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids, tracking_disable=True))
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.employee = Users.create({
            "name": "qa.cod.emp", "login": "qa.cod.emp.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("base.group_user").id])],
        })
        cls.manager = Users.create({
            "name": "qa.cod.mgr", "login": "qa.cod.mgr.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("stock.group_stock_manager").id])],
        })
        mgr_employee = cls.env["hr.employee"].create({"name": "مسؤول تكويد", "user_id": cls.manager.id,
                                                      "company_id": cls.company.id})
        cls.coding_committee = cls.env["citadel.committee"].create({
            "name": "لجنة التكويد", "committee_type": "coding", "company_id": cls.company.id,
            "member_ids": [Command.set((mgr_employee | cls.env["hr.employee"].create([
                {"name": "عضو تكويد %s" % i, "company_id": cls.company.id} for i in (1, 2)])).ids)],
        })
        cls.coding_committee.action_activate()
        cls.raw = cls.env["product.category"].create({"name": "خامات اختبار", "nffcd_code_prefix": "zq"})
        cls.sub = cls.env["product.category"].create({"name": "أخشاب اختبار", "parent_id": cls.raw.id})
        cls.plain = cls.env["product.category"].create({"name": "بدون بادئة"})

    def test_auto_code_on_product(self):
        self.assertEqual(self.raw.nffcd_code_prefix, "ZQ")
        first = self.env["product.template"].create({"name": "مسمار", "categ_id": self.raw.id})
        second = self.env["product.template"].create({"name": "لوح", "categ_id": self.sub.id})
        typed = self.env["product.template"].create({"name": "يدوي", "categ_id": self.raw.id, "default_code": "X1"})
        none = self.env["product.template"].create({"name": "عادي", "categ_id": self.plain.id})
        self.assertEqual(first.default_code, "ZQ-0001")
        self.assertEqual(second.default_code, "ZQ-0002", "sub-category uses the parent prefix")
        self.assertEqual(typed.default_code, "X1")
        self.assertFalse(none.default_code)
        with self.assertRaises(UserError):
            self.env["product.category"].create({"name": "مكرر", "nffcd_code_prefix": "ZQ"})
        with self.assertRaises(UserError):
            self.env["product.category"].create({"name": "عربي", "nffcd_code_prefix": "خم"})

    def test_request_flow(self):
        Request = self.env["nffcd.product.request"].with_user(self.employee)
        request = Request.create({"name": "غراء خشب اختبار", "categ_id": self.raw.id})
        self.coding_committee.active = False
        with self.assertRaisesRegex(UserError, "لجنة تكويد"):
            request.action_submit()  # no active standing coding committee
        self.coding_committee.active = True
        request.action_submit()
        self.assertEqual(request.citadel_committee_id, self.coding_committee)
        self.assertEqual(request.citadel_committee_decision_id._citadel_members(), self.coding_committee.member_ids)
        self.assertEqual(request.nffcd_status, "pending")
        self.assertFalse(request.product_id)
        with self.assertRaises(UserError):
            request.with_user(self.employee).action_citadel_approve()
        request.with_user(self.manager).action_citadel_approve()
        self.assertEqual(request.state, "done")
        self.assertEqual(request.product_id.default_code, "ZQ-0001")
        self.assertTrue(request.product_id.is_storable)
        # same name again → blocked with a plain message
        again = Request.create({"name": "غراء خشب اختبار", "categ_id": self.raw.id})
        with self.assertRaises(UserError):
            again.action_submit()
        # category without a prefix → blocked
        noprefix = Request.create({"name": "صنف بلا بادئة", "categ_id": self.plain.id})
        with self.assertRaises(UserError):
            noprefix.action_submit()

    def test_reject(self):
        request = self.env["nffcd.product.request"].with_user(self.employee).create(
            {"name": "صنف مرفوض اختبار", "categ_id": self.raw.id})
        request.action_submit()
        request.citadel_authority_request_id.with_user(self.manager)._citadel_reject("مش محتاجينه")
        self.assertEqual(request.nffcd_status, "rejected")
        request.with_user(self.employee).action_back_to_draft()
        self.assertEqual(request.state, "draft")
        self.assertFalse(request.product_id)
