from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestQualityApproval(TransactionCase):
    """P3b QC: Authority «فحص جودة أمر تشغيل» blocks «ينتج» until approved; reject keeps the MO open."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار الجودة"})
        cls.env.user.company_ids = [(4, cls.company.id)]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        if not cls.env["stock.warehouse"].search([("company_id", "=", cls.company.id)]):
            cls.env["stock.warehouse"].create({"name": cls.company.name, "code": "QC", "company_id": cls.company.id})
        cls.env["citadel.authority.policy"].search([("company_id", "=", cls.company.id)]).active = False
        Product = cls.env["product.product"]
        cls.part = Product.create({"name": "لوح", "type": "consu", "company_id": cls.company.id})
        cls.table = Product.create({"name": "ترابيزة", "type": "consu", "is_storable": True,
                                    "company_id": cls.company.id})
        cls.bom = cls.env["mrp.bom"].create({
            "product_tmpl_id": cls.table.product_tmpl_id.id, "product_qty": 1, "company_id": cls.company.id,
            "bom_line_ids": [Command.create({"product_id": cls.part.id, "product_qty": 1})]})
        cls.approver = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "مسئول الجودة", "login": "nffcd.qc.approver",
            "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("base.group_user").id,
                                       cls.env.ref("citadel_authority.group_citadel_authority_user").id,
                                       cls.env.ref("mrp.group_mrp_user").id])]})

    def _mo(self):
        mo = self.env["mrp.production"].create({"product_id": self.table.id, "bom_id": self.bom.id,
                                                 "product_qty": 1, "company_id": self.company.id})
        mo.action_confirm()
        mo.qty_producing = 1
        return mo

    def test_no_policy_no_change(self):
        mo = self._mo()
        self.assertFalse(mo.citadel_authority_requires_approval)
        mo.button_mark_done()
        self.assertEqual(mo.state, "done")

    def test_qc_policy(self):
        role = self.env["citadel.authority.role"].create({
            "name": "مسئول الجودة", "code": "QC", "company_id": self.company.id,
            "user_ids": [Command.set(self.approver.ids)]})
        policy = self.env["citadel.authority.policy"].create({
            "name": "فحص جودة أوامر التشغيل", "company_id": self.company.id, "document_type": "mfg_quality",
            "step_ids": [Command.create({"sequence": 10, "role_id": role.id})]})
        self.assertEqual(policy.res_model, "mrp.production")
        mo = self._mo()
        self.assertTrue(mo.citadel_authority_requires_approval)
        mo.button_mark_done()
        self.assertNotEqual(mo.state, "done", "blocked until QC approval")
        self.assertEqual(mo.citadel_authority_state, "pending")
        mo.citadel_authority_request_id.with_user(self.approver)._citadel_reject("عيب في الدهان")
        self.assertEqual(mo.citadel_authority_state, "rejected")
        self.assertTrue(mo.citadel_authority_requires_approval, "rejected: still needs QC")
        self.assertNotEqual(mo.state, "done")
        mo.action_nffcd_request_qc()
        self.assertEqual(mo.citadel_authority_state, "pending")
        mo.citadel_authority_request_id.with_user(self.approver).action_approve()
        self.assertFalse(mo.citadel_authority_requires_approval)
        mo.button_mark_done()
        self.assertEqual(mo.state, "done")
        self.assertEqual(mo.citadel_authority_state, "completed")
