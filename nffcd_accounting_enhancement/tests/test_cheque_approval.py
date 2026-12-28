from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestChequeApproval(AccountTestInvoicingCommon):
    """Dept-request cycle 2026-12-28: a cheque never pays a bill around the payment approval;
    a new bank posts its payments to its own account."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['citadel.authority.policy'].search([]).active = False
        cls.bank = cls.company_data['default_journal_bank']
        held = cls.env['account.account'].create({'name': 'شيكات تحت الصرف', 'code': 'CHQ2', 'account_type': 'asset_current', 'reconcile': True})
        cls.bank.write({'pdc_registered_active': True, 'pdc_registered_account_id': held.id,
                        'pdc_payable_registered_account_id': held.id, 'pdc_done_active': True,
                        'pdc_done_account_id': cls.bank.default_account_id.id,
                        'pdc_payable_done_account_id': cls.bank.default_account_id.id})
        cls.approver = cls.env['res.users'].create({
            'name': 'معتمد الدفعات', 'login': 'pay_approver_t', 'company_id': cls.env.company.id,
            'company_ids': [Command.set(cls.env.company.ids)],
            'group_ids': [Command.link(cls.env.ref('account.group_account_manager').id),
                          Command.link(cls.env.ref('citadel_authority.group_citadel_authority_user').id)]})
        role = cls.env['citadel.authority.role'].create({'name': 'معتمد', 'code': 'PAY_T', 'company_id': cls.env.company.id,
                                                         'user_ids': [Command.set(cls.approver.ids)]})
        cls.env['citadel.authority.policy'].create({'name': 'دفعات', 'company_id': cls.env.company.id, 'document_type': 'payment',
                                                    'step_ids': [Command.create({'sequence': 10, 'role_id': role.id})]})

    def test_cheque_waits_for_payment_approval(self):
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.partner_a.id, 'invoice_date': '2026-12-28',
            'invoice_line_ids': [Command.create({'name': 'x', 'quantity': 1, 'price_unit': 6260, 'tax_ids': [Command.clear()],
                                                 'account_id': self.company_data['default_account_expense'].id})]})
        bill.action_post()
        pdc = self.env['account.pdc'].create({
            'payment_type': 'outbound', 'partner_id': self.partner_a.id, 'amount': 6260, 'ref': '10004521',
            'journal_id': self.bank.id, 'date': '2026-12-28', 'due_date': '2026-12-28', 'collect_date': '2026-12-28',
            'invoice_ids': [Command.set(bill.ids)]})
        pdc.action_register()
        payment = pdc.payment_id
        self.assertEqual((pdc.state, payment.state), ('draft', 'draft'), 'The cheque must wait for the payment approval.')
        self.assertFalse(payment.move_id)
        self.assertEqual(payment.citadel_authority_request_id.state, 'pending')
        self.assertEqual(bill.payment_state, 'not_paid')
        with self.assertRaises(UserError):
            pdc.action_register()  # still pending
        with self.assertRaises(UserError):
            pdc.action_deposit()
        payment.citadel_authority_request_id.with_user(self.approver).action_approve()
        pdc.action_register()
        self.assertEqual(pdc.state, 'registered')
        self.assertEqual(pdc.payment_id, payment, 'The held payment is reused, not duplicated.')
        self.assertEqual(payment.citadel_authority_request_id.state, 'completed')
        pdc.action_deposit()
        pdc.action_done()
        self.assertEqual(pdc.state, 'done')
        self.assertIn(bill.payment_state, ('paid', 'in_payment'))

    def test_new_bank_posts_to_its_account(self):
        bank = self.env['account.journal'].create({'name': 'بنك جديد', 'type': 'bank', 'code': 'BNKT'})
        lines = (bank.inbound_payment_method_line_ids | bank.outbound_payment_method_line_ids).filtered(
            lambda l: l.payment_method_id.code == 'manual')
        self.assertTrue(lines)
        self.assertEqual(lines.payment_account_id, bank.default_account_id)
