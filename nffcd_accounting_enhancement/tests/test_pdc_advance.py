from datetime import date

from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestPdcAdvance(AccountTestInvoicingCommon):
    """The Helwan cheque: 48,100 → bill 41,199.80 → 6,900.20 back to the bank."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bank = cls.company_data['default_journal_bank']
        acc = lambda name, code, rec: cls.env['account.account'].create(
            {'name': name, 'code': code, 'account_type': 'asset_current', 'reconcile': rec})
        cls.adv, cls.pending = acc('سلف مؤقتة', 'ADV1', False), acc('شيكات تحت الصرف', 'CHQ1', True)
        cls.env.company.nffcd_advance_account_id = cls.adv
        cls.bank.write({'pdc_registered_active': True, 'pdc_registered_account_id': cls.pending.id,
                        'pdc_payable_registered_account_id': cls.pending.id, 'pdc_done_active': True,
                        'pdc_done_account_id': cls.bank.default_account_id.id,
                        'pdc_payable_done_account_id': cls.bank.default_account_id.id})
        cls.delegate = cls.env['res.partner'].create({'name': 'مندوب الصرف'})

    def cheque(self, **kw):
        return self.env['account.pdc'].create({
            'nffcd_is_advance': True, 'payment_type': 'outbound', 'partner_id': self.delegate.id, 'amount': 48100, 'ref': '5673791',
            'journal_id': self.bank.id, 'date': '2026-10-21', 'collect_date': '2026-10-21', 'memo': 'مطبوعات', **kw})

    def bill(self, amount=41199.80):
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.partner_a.id, 'invoice_date': '2026-11-28', 'date': '2026-11-28', 'ref': 'INV-1',
            'invoice_line_ids': [Command.create({'name': 'x', 'quantity': 1, 'price_unit': amount, 'tax_ids': [Command.clear()],
                                                 'account_id': self.company_data['default_account_expense'].id})]})
        bill.action_post()
        return bill

    def bal(self, account, partner=None):
        lines = self.env['account.move.line'].search([('account_id', '=', account.id), ('parent_state', '=', 'posted')])
        return round(sum((lines.filtered(lambda l: l.partner_id == partner) if partner else lines).mapped('balance')), 2)

    def wizard(self, pdc, kind, **vals):
        action = pdc.action_nffcd_pay_bill() if kind == 'bill' else pdc.action_nffcd_return_rest()
        return self.env[action['res_model']].with_context(**action['context']).create(vals)

    def test_full_cycle(self):
        bank_before = self.bal(self.bank.default_account_id)
        pdc = self.cheque()
        self.assertEqual(pdc.nffcd_advance_account_id, self.adv)
        pdc.action_register()
        self.assertEqual((self.bal(self.adv, self.delegate), self.bal(self.pending)), (48100, -48100))
        self.assertFalse(pdc.payment_id.cash_is_internal_transfer)
        with self.assertRaises(UserError):
            pdc.action_nffcd_pay_bill()  # not cashed yet
        pdc.action_done()
        self.assertEqual((pdc.state, pdc.done_date), ('done', date(2026, 10, 21)))
        self.assertEqual(set(pdc.move_ids.mapped('date')), {date(2026, 10, 21)})
        self.assertEqual((self.bal(self.pending), self.bal(self.bank.default_account_id) - bank_before), (0, -48100))
        self.assertEqual(pdc.activity_ids.date_deadline, date(2026, 11, 20))
        bill = self.bill()
        wiz = self.wizard(pdc, 'bill', bill_id=bill.id)
        self.assertEqual((wiz.amount, wiz.date), (41199.80, date(2026, 11, 28)))
        wiz.action_confirm()
        self.assertEqual((bill.payment_state, bill.amount_residual), ('paid', 0))
        self.assertAlmostEqual(pdc.nffcd_advance_balance, 6900.20)
        wiz = self.wizard(pdc, 'return', date='2026-12-03')
        self.assertAlmostEqual(wiz.amount, 6900.20)
        with self.assertRaises(UserError):
            wiz.action_confirm()  # no deposit slip number
        wiz.ref = '2633768825496'
        wiz.action_confirm()
        self.assertTrue(pdc.nffcd_advance_settled)
        self.assertFalse(pdc.activity_ids)
        self.assertEqual((self.bal(self.adv), round(self.bal(self.bank.default_account_id) - bank_before, 2)), (0, -41199.80))
        values = pdc._nffcd_settlement_values()
        self.assertEqual((values['net'], values['returned'], values['open']), (41199.80, 6900.20, 0))
        with self.assertRaises(UserError):
            pdc.action_nffcd_return_rest()
        for report, record in (('action_report_pdc_settlement', pdc), ('action_report_pdc_receipt', pdc.nffcd_advance_line_ids[0]),
                               ('action_report_bank_voucher', pdc.payment_id)):
            html = self.env['ir.actions.report']._render_qweb_html('nffcd_accounting_enhancement.%s' % report, record.ids)[0].decode()
            self.assertIn('5673791', html, report)
        # wrong bill: undo reopens the bill and the balance
        pdc.nffcd_advance_line_ids.filtered(lambda l: l.kind == 'bill').action_undo()
        self.assertEqual((bill.payment_state in ('not_paid', 'partial'), bill.amount_residual), (True, 41199.80))
        self.assertAlmostEqual(pdc.nffcd_advance_balance, 41199.80)
        self.assertAlmostEqual(self.bal(self.adv, self.delegate), 41199.80)

    def test_guards(self):
        for vals in ({'ref': False}, {'payment_type': 'inbound'}, {'nffcd_advance_account_id': False}):
            with self.assertRaises(UserError), self.cr.savepoint():
                self.cheque(**vals).action_register()
        with self.assertRaises(UserError), self.cr.savepoint():
            self.bank.pdc_done_active = False
            self.cheque().action_register()
        pdc = self.cheque(amount=100)
        pdc.action_register()
        with self.assertRaises(UserError), self.cr.savepoint():
            pdc.nffcd_is_advance = False
        with self.assertRaises(UserError), self.cr.savepoint():
            pdc.collect_date = '2026-10-01'
            pdc.action_done()
        pdc.action_done()
        bill = self.bill(150)
        self.assertEqual(self.wizard(pdc, 'bill', bill_id=bill.id).amount, 100)
        with self.assertRaises(UserError):
            self.wizard(pdc, 'bill', bill_id=bill.id, amount=150).action_confirm()

    def test_normal_cheque_unchanged(self):
        pdc = self.cheque(nffcd_is_advance=False)
        pdc.action_register()
        self.assertEqual(self.bal(self.adv), 0)
        with self.assertRaises(UserError):
            pdc.action_done()  # still goes through «إيداع للتحصيل»
