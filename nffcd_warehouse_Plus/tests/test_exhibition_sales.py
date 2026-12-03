from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestExhibitionSales(TransactionCase):
    """P3a-2 S2: reservation reminder, instalment fee line and executive approval."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env.company
        if not env["account.journal"].search_count([("type", "=", "bank"), ("company_id", "=", cls.company.id)]):
            env["account.journal"].create({"name": "EXS bank", "code": "EXSB", "type": "bank", "company_id": cls.company.id})
        env["stock.location"]._nffcd_exhibition_create(cls.company, "EXS test")
        cls.reservation = env.ref("nffcd_warehouse_Plus.payment_term_exh_reservation")
        cls.instalment = env.ref("nffcd_warehouse_Plus.payment_term_exh_instalment")
        cls.fee = env.ref("nffcd_warehouse_Plus.product_instalment_fee")
        cls.executive = env["res.users"].create({
            "name": "EXS executive", "login": "exs_exec_test",
            "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([env.ref("nffcd_warehouse_Plus.group_exhibition_executive").id,
                                       env.ref("sales_team.group_sale_salesman").id])],
        })
        cls.partner = env["res.partner"].create({"name": "EXS customer"})
        cls.product = env["product.product"].create({"name": "EXS sofa", "list_price": 1000.0, "taxes_id": [Command.clear()]})

    def _order(self, term):
        return self.env["sale.order"].create({
            "partner_id": self.partner.id, "payment_term_id": term.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": 2, "price_unit": 1000.0})],
        })

    def test_terms_sum_to_100(self):
        self.assertEqual(round(sum(self.instalment.line_ids.mapped("value_amount")), 2), 100.0)
        self.assertEqual(len(self.instalment.line_ids), 19)
        self.assertEqual(self.reservation.line_ids.mapped("value_amount"), [20.0, 80.0])

    def test_reservation_reminder(self):
        order = self._order(self.reservation)
        self.assertFalse(order.order_line.filtered(lambda l: l.product_id == self.fee))
        order.action_confirm()
        self.assertEqual(order.state, "sale")
        activity = order.activity_ids.filtered(lambda a: a.summary == "متابعة باقي الحجز")
        self.assertEqual(len(activity), 1)
        self.assertEqual((activity.date_deadline - order.date_order.date()).days, 7)

    def test_instalment_fee_and_approval(self):
        order = self._order(self.instalment)
        fee_line = order.order_line.filtered(lambda l: l.product_id == self.fee)
        self.assertEqual(fee_line.price_unit, 140.0)
        order.order_line.filtered(lambda l: l.product_id == self.product).product_uom_qty = 3
        self.assertEqual(order.order_line.filtered(lambda l: l.product_id == self.fee).price_unit, 210.0)
        order.action_confirm()
        self.assertEqual(order.state, "draft", "waits for the executive director")
        self.assertEqual(order.citadel_authority_request_id.policy_id.reference, "EXH_INSTALMENT_%s" % self.company.id)
        order.with_user(self.executive).action_citadel_approve()
        order.action_confirm()  # standard Authority: press «تأكيد» again after approval
        self.assertEqual(order.state, "sale")
        draft = self._order(self.instalment)
        draft.payment_term_id = self.reservation
        order = draft
        self.assertFalse(order.order_line.filtered(lambda l: l.product_id == self.fee))
