from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSisterSupport(TransactionCase):
    """LLD finance §7c: money and in-kind support between sister companies."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Company = cls.env['res.company']
        companies = cls.env['stock.warehouse'].search([]).company_id
        if len(companies) < 2:
            other = Company.search([('id', 'not in', companies.ids)], limit=1)
            cls.env['stock.warehouse'].create({'name': 'Sister Test WH', 'code': 'SSTW', 'company_id': other.id})
            companies |= other
        cls.sender, cls.receiver = companies.sorted('id', reverse=True)[:2]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=(cls.sender | cls.receiver).ids))
        if 'citadel.authority.policy' in cls.env:
            cls.env['citadel.authority.policy'].with_context(active_test=False).search([]).write({'active': False})
        Company._nffcd_support_ensure_accounts()
        cls.transit = cls.sender._nffcd_support_account('112401')
        cls.expense = cls.sender._nffcd_support_account('533201')
        cls.income = cls.receiver._nffcd_support_account('456001')
        cls.valuation = cls.env['account.account'].create({
            'name': 'Sister test stock', 'code': '114199', 'account_type': 'asset_current',
            'company_ids': [Command.set((cls.sender | cls.receiver).root_id.ids + (cls.sender | cls.receiver).ids)]})
        cls.category = cls.env['product.category'].create({'name': 'Sister support test'})
        for company in cls.sender | cls.receiver:
            cat = cls.category.with_company(company)
            cat.property_valuation = 'real_time'
            cat.property_cost_method = 'fifo'
            cat.property_stock_valuation_account_id = cls.valuation
            if not company.account_stock_journal_id:
                company.account_stock_journal_id = company._nffcd_support_journal()
        cls.product = cls.env['product.product'].create({
            'name': 'Sister support chair', 'is_storable': True, 'type': 'consu',
            'categ_id': cls.category.id, 'company_id': False})
        cls.product.with_company(cls.sender).standard_price = 50.0
        stock = cls.env['stock.warehouse'].search([('company_id', '=', cls.sender.id)], limit=1).lot_stock_id
        cls.env['stock.quant'].with_company(cls.sender).with_context(inventory_mode=True).create({
            'product_id': cls.product.id, 'location_id': stock.id, 'inventory_quantity': 10.0,
        }).action_apply_inventory()
        cls.stock = stock

    # ------------------------------------------------------------ helpers
    def _journal(self, company, jtype='bank'):
        return self.env['account.journal'].search([('company_id', '=', company.id), ('type', '=', jtype)], limit=1)

    def _send_money(self, amount=1000.0):
        payment = self.env['account.payment'].with_company(self.sender).create({
            'company_id': self.sender.id, 'journal_id': self._journal(self.sender).id,
            'cash_operation': 'sister', 'nffcd_sister_company_id': self.receiver.id,
            'partner_id': self.receiver.partner_id.id, 'amount': amount,
        })
        payment.action_post()
        return payment

    def _balance(self, account, company):
        lines = self.env['account.move.line'].search([
            ('account_id', '=', account.id), ('company_id', '=', company.id), ('parent_state', '=', 'posted')])
        return sum(lines.mapped('balance'))

    def _validate(self, picking, qty=None):
        for move in picking.move_ids:
            move.quantity = qty if qty is not None else move.product_uom_qty
            move.picked = True
        picking.with_context(skip_backorder=True).button_validate()

    def _support_order(self, qty=4.0):
        order = self.env['sale.order'].with_company(self.sender).create({
            'company_id': self.sender.id, 'partner_id': self.receiver.partner_id.id,
            'warehouse_id': self.stock.warehouse_id.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': qty})],
        })
        return order

    # ------------------------------------------------------------ tests
    def test_accounts_are_six_digit_and_shared(self):
        self.assertEqual(self.transit.account_type, 'asset_current')
        self.assertTrue(self.transit.reconcile)
        self.assertEqual(self.expense.account_type, 'expense')
        self.assertEqual(self.income.account_type, 'income_other')
        self.assertIn(self.receiver, self.transit.company_ids)
        self.assertEqual(self.transit.with_context(lang='ar_001').name, 'حساب دعم مؤسسي تحت التسوية')

    def test_partner_is_detected_as_sister(self):
        self.assertEqual(self.receiver.partner_id.nffcd_sister_company_id, self.receiver)
        outsider = self.env['res.partner'].create({'name': 'Outside donor'})
        self.assertFalse(outsider.nffcd_sister_company_id)

    def test_money_flow(self):
        before = self._balance(self.transit, self.sender)
        payment = self._send_money(1000.0)
        self.assertEqual(payment.destination_account_id, self.transit)
        self.assertAlmostEqual(self._balance(self.transit, self.sender) - before, 1000.0)
        receipt = payment.sudo().nffcd_sister_pair_id
        self.assertEqual(receipt.company_id, self.receiver)
        self.assertEqual(receipt.state, 'draft')
        self.assertEqual(receipt.nffcd_sister_role, 'receive')
        self.assertEqual(receipt.destination_account_id, self.income)
        self.assertIn('بانتظار', payment.nffcd_sister_status)
        with self.assertRaisesRegex(UserError, 'مقفلة'):
            receipt.with_user(self.env.ref('base.user_admin')).amount = 5.0
        receipt.journal_id = self._journal(self.receiver, 'cash') or receipt.journal_id
        receipt.action_post()
        self.assertNotEqual(receipt.state, 'draft')
        self.assertTrue(any(l.account_id == self.income and l.credit == 1000.0 for l in receipt.move_id.line_ids))
        clear = payment.nffcd_sister_clear_move_id
        self.assertTrue(clear)
        self.assertEqual(clear.state, 'posted')
        self.assertTrue(any(l.account_id == self.expense and l.debit == 1000.0 for l in clear.line_ids))
        self.assertAlmostEqual(self._balance(self.transit, self.sender), before)
        self.assertTrue(all(l.reconciled for l in (payment.move_id | clear).line_ids
                            if l.account_id == self.transit))
        self.assertIn('تم الاستلام', payment.nffcd_sister_status)

    def test_money_cancel_before_and_after_receipt(self):
        payment = self._send_money(300.0)
        receipt = payment.sudo().nffcd_sister_pair_id
        with self.assertRaisesRegex(UserError, 'لا تلغيه المؤسسة المستلمة'):
            receipt.action_cancel()
        self.assertEqual(receipt.state, 'draft')
        payment.action_cancel()
        self.assertEqual(receipt.state, 'canceled')
        payment2 = self._send_money(200.0)
        payment2.sudo().nffcd_sister_pair_id.action_post()
        with self.assertRaisesRegex(UserError, 'لا يمكن إلغاؤه'):
            payment2.action_cancel()

    def test_money_requires_destination(self):
        payment = self.env['account.payment'].with_company(self.sender).create({
            'company_id': self.sender.id, 'journal_id': self._journal(self.sender).id,
            'cash_operation': 'sister', 'amount': 10.0,
        })
        with self.assertRaisesRegex(UserError, 'المؤسسة الشقيقة'):
            payment.action_post()

    def test_in_kind_flow(self):
        order = self._support_order(4.0)
        self.assertTrue(order.nffcd_sister_support)
        self.assertEqual(order.order_line.price_unit, 0.0)
        self.assertAlmostEqual(order.nffcd_support_cost, 200.0)
        order.action_confirm()
        delivery = order.picking_ids
        self.assertEqual(delivery.location_dest_id.nffcd_support_role, 'out')
        before_transit = self._balance(self.transit, self.sender)
        self._validate(delivery)
        self.assertAlmostEqual(self._balance(self.transit, self.sender) - before_transit, 200.0)
        self.assertEqual(order.order_line.qty_delivered, 4.0)
        self.assertEqual(order.invoice_status, 'no')
        receipt_move = self.env['stock.move'].search([('nffcd_support_origin_move_id', 'in', delivery.move_ids.ids)])
        receipt = receipt_move.picking_id
        self.assertEqual(receipt.company_id, self.receiver)
        self.assertEqual(receipt.state, 'assigned')
        self.assertEqual(order.nffcd_support_receipt_count, 1)
        self.assertTrue(order.nffcd_support_pending)
        before_income = self._balance(self.income, self.receiver)
        self._validate(receipt.with_company(self.receiver))
        self.assertEqual(receipt.state, 'done')
        self.assertAlmostEqual(receipt_move.value, 200.0)
        self.assertAlmostEqual(self._balance(self.income, self.receiver) - before_income, -200.0)
        self.assertTrue(receipt_move.nffcd_support_clear_move_id)
        self.assertAlmostEqual(self._balance(self.transit, self.sender), before_transit)
        self.assertAlmostEqual(self.product.with_context(allowed_company_ids=self.receiver.ids).qty_available, 4.0)
        with self.assertRaisesRegex(UserError, 'لا يُفوتر'):
            order._prepare_invoice()

    def test_in_kind_partial_receipt_keeps_difference(self):
        order = self._support_order(4.0)
        order.action_confirm()
        self._validate(order.picking_ids)
        before = self._balance(self.transit, self.sender)
        receipt = self.env['stock.move'].search([
            ('nffcd_support_origin_move_id', 'in', order.picking_ids.move_ids.ids)]).picking_id
        self._validate(receipt.with_company(self.receiver), qty=3.0)
        self.assertAlmostEqual(before - self._balance(self.transit, self.sender), 150.0)

    def test_in_kind_cancel_returns_goods(self):
        order = self._support_order(4.0)
        order.action_confirm()
        before = self._balance(self.transit, self.sender)
        self._validate(order.picking_ids)
        order.action_nffcd_cancel_support()
        receipt = self.env['stock.move'].search([
            ('nffcd_support_origin_move_id', 'in', order.picking_ids.move_ids.ids)]).picking_id
        self.assertEqual(receipt.state, 'cancel')
        self.assertAlmostEqual(self._balance(self.transit, self.sender), before)
        self.assertAlmostEqual(self.product.with_context(allowed_company_ids=self.sender.ids).qty_available, 10.0)
        self.assertFalse(order.nffcd_support_pending)

    def test_in_kind_blocks_periodic_valuation(self):
        self.category.with_company(self.receiver).property_valuation = 'periodic'
        order = self._support_order(1.0)
        with self.assertRaisesRegex(UserError, 'دائم'):
            order.action_confirm()

    def test_normal_customer_unchanged(self):
        customer = self.env['res.partner'].create({'name': 'Normal customer'})
        order = self.env['sale.order'].with_company(self.sender).create({
            'company_id': self.sender.id, 'partner_id': customer.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': 1, 'price_unit': 99})],
        })
        self.assertFalse(order.nffcd_sister_support)
        self.assertEqual(order.order_line.price_unit, 99)
