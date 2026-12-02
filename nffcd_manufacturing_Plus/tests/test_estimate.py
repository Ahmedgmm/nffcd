from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestEstimate(TransactionCase):
    """P3b-2 «المقايسات»: cost rule, sales order button, Authority approval, MO from the estimate."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار المقايسات"})
        cls.env.user.company_ids = [(4, cls.company.id)]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        WH = cls.env["stock.warehouse"]
        if not WH.search([("company_id", "=", cls.company.id)]):
            WH.create({"name": cls.company.name, "code": "WH", "company_id": cls.company.id})
        cls.company._nffcd_mfg_enable()
        cls.env["citadel.authority.policy"].search([("company_id", "=", cls.company.id)]).active = False
        Product = cls.env["product.product"]
        cls.wood = Product.create({"name": "خشب", "type": "consu", "is_storable": True, "standard_price": 100.0,
                                   "company_id": cls.company.id})
        cls.kitchen = Product.create({"name": "وحدة مطبخ", "type": "consu", "is_storable": True,
                                      "company_id": cls.company.id})
        cls.partner = cls.env["res.partner"].create({"name": "عميل المقايسة"})
        cls.items = {p.default_code: p for p in cls.company._nffcd_estimate_cost_items()}

    def _order(self, qty=2.0):
        return self.env["sale.order"].create({
            "partner_id": self.partner.id, "company_id": self.company.id,
            "order_line": [Command.create({"product_id": self.kitchen.id, "product_uom_qty": qty})],
        })

    def _fill(self, bom, wood_qty=10.0, internal=200.0, external=300.0):
        bom.bom_line_ids = [Command.create({"product_id": self.wood.id, "product_qty": wood_qty})]
        for line in bom.bom_line_ids:
            if line.product_id == self.items["NFFCD-EST-LINT"]:
                line.nffcd_unit_cost = internal
            elif line.product_id == self.items["NFFCD-EST-LEXT"]:
                line.nffcd_unit_cost = external

    def test_cost_rule(self):
        """materials 1000 + internal 200 + external 300 + supervision 10% x 300 + overhead 20% x 1000 + return 5% x 1000."""
        self.assertEqual(len(self.items), 5)
        line = self._order().order_line
        line.action_nffcd_open_estimate()
        estimate = line.nffcd_estimate_bom_id
        self._fill(estimate)
        self.assertAlmostEqual(estimate.nffcd_material_cost, 1000.0)
        self.assertAlmostEqual(estimate.nffcd_labour_internal, 200.0)
        self.assertAlmostEqual(estimate.nffcd_labour_external, 300.0)
        self.assertAlmostEqual(estimate.nffcd_percentage_cost, 30.0 + 200.0 + 50.0)
        self.assertAlmostEqual(estimate.nffcd_total_cost, 1780.0)
        sup = estimate.bom_line_ids.filtered(lambda l: l.product_id == self.items["NFFCD-EST-SUP"])
        self.assertAlmostEqual(sup.nffcd_line_cost, 30.0)
        # Compute Price from BoM uses the same rule (per unit: 1780 / 2)
        self.assertAlmostEqual(self.kitchen._compute_bom_price(estimate), 890.0)

    def test_order_estimate_approve_confirm_mo(self):
        order = self._order(2.0)
        self.assertTrue(order.nffcd_show_estimate)
        order.action_nffcd_estimate()
        line = order.order_line
        estimate = line.nffcd_estimate_bom_id
        self.assertTrue(estimate.nffcd_is_estimate)
        self.assertTrue(estimate.code.startswith("MQ/"))
        self.assertEqual(estimate.product_qty, 2.0)
        self.assertEqual(set(estimate.bom_line_ids.product_id.ids), {p.id for p in self.items.values()})
        # the estimate is never the product's BoM
        self.assertFalse(self.env["mrp.bom"]._bom_find(self.kitchen, company_id=self.company.id)[self.kitchen])
        with self.assertRaises(UserError):  # no materials yet
            estimate.action_nffcd_estimate_approve()
        self._fill(estimate)
        with self.assertRaises(UserError):  # not approved yet
            order.action_confirm()
        estimate.action_nffcd_estimate_approve()  # no policy in this company: approved at once
        self.assertEqual(estimate.nffcd_estimate_state, "approved")
        self.assertAlmostEqual(estimate.nffcd_approved_sale_value, 1780.0)
        self.assertAlmostEqual(line.price_unit, 890.0)
        with self.assertRaises(UserError):  # locked after approval
            estimate.bom_line_ids[:1].product_qty = 99
        order.action_confirm()
        mo = self.env["mrp.production"].search([("bom_id", "=", estimate.id)])
        self.assertEqual(len(mo), 1, "confirming the order builds the MO from the estimate")
        self.assertEqual(mo.product_qty, 2.0)
        self.assertEqual(mo.nffcd_estimate_order_id, order)
        summary = mo._nffcd_estimate_cost_summary()
        self.assertAlmostEqual(summary["total"], 1780.0)
        for report in ("action_report_operating_order", "action_report_estimate_executive", "action_report_delivery_receipt"):
            html = self.env["ir.actions.report"]._render_qweb_html(f"nffcd_manufacturing_Plus.{report}", mo.ids)[0]
            self.assertIn(mo.name.encode(), html)
        html = self.env["ir.actions.report"]._render_qweb_html(
            "nffcd_manufacturing_Plus.action_report_estimate_preliminary", estimate.ids)[0]
        self.assertIn("مقايسة ابتدائية".encode(), html)

    def test_template_keeps_own_percentages(self):
        old = self.env["product.product"].create({
            "name": "ضميمية قديمة", "type": "service", "company_id": self.company.id,
            "nffcd_is_bom_percentage_cost": True, "nffcd_bom_cost_percentage": 6.0})
        self.env["mrp.bom"].create({
            "product_tmpl_id": self.kitchen.product_tmpl_id.id, "product_qty": 1.0, "company_id": self.company.id,
            "bom_line_ids": [Command.create({"product_id": self.wood.id, "product_qty": 5.0}),
                             Command.create({"product_id": old.id, "product_qty": 1.0})]})
        line = self._order(2.0).order_line
        line.action_nffcd_open_estimate()
        estimate = line.nffcd_estimate_bom_id
        products = estimate.bom_line_ids.product_id
        self.assertIn(old, products)
        self.assertNotIn(self.items["NFFCD-EST-OVH"], products, "no double overhead")
        self.assertIn(self.items["NFFCD-EST-LINT"], products)
        wood = estimate.bom_line_ids.filtered(lambda l: l.product_id == self.wood)
        self.assertEqual(wood.product_qty, 10.0, "template scaled to the order quantity")

    def test_authority_policy(self):
        approver = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "معتمد المقايسات", "login": "nffcd.estimate.approver",
            "company_id": self.company.id, "company_ids": [Command.set(self.company.ids)],
            "group_ids": [Command.set([self.env.ref("base.group_user").id,
                                       self.env.ref("citadel_authority.group_citadel_authority_user").id,
                                       self.env.ref("mrp.group_mrp_user").id])],
        })
        role = self.env["citadel.authority.role"].create({
            "name": "مدير المركز", "code": "EST", "company_id": self.company.id,
            "user_ids": [Command.set(approver.ids)]})
        policy = self.env["citadel.authority.policy"].create({
            "name": "اعتماد المقايسات", "company_id": self.company.id, "document_type": "mfg_estimate",
            "step_ids": [Command.create({"sequence": 10, "role_id": role.id})]})
        self.assertEqual(policy.res_model, "mrp.bom")
        order = self._order(1.0)
        order.action_nffcd_estimate()
        estimate = order.order_line.nffcd_estimate_bom_id
        self._fill(estimate)
        estimate.action_nffcd_estimate_approve()
        self.assertEqual(estimate.nffcd_estimate_state, "pending")
        self.assertFalse(order.order_line.price_unit == 1780.0)
        estimate.citadel_authority_request_id.with_user(approver).action_approve()
        self.assertEqual(estimate.nffcd_estimate_state, "approved")
        self.assertAlmostEqual(order.order_line.price_unit, 1780.0)
        estimate.action_nffcd_estimate_reset()
        self.assertEqual(estimate.nffcd_estimate_state, "draft")
