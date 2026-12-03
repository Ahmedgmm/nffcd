from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDonation(TransactionCase):
    """LLD finance D6: donations on the payment form, donor-paid bills, release to income."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['account.journal'].search([('type', '=', 'bank')], limit=1).company_id
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        if 'citadel.authority.policy' in cls.env:
            cls.env['citadel.authority.policy'].with_context(active_test=False).search([]).write({'active': False})
        cls.bank = cls.env['account.journal'].search([
            ('company_id', '=', cls.company.id), ('type', '=', 'bank'), ('nffcd_donation_journal', '=', False)], limit=1)
        cls.deferred = cls.company._nffcd_donation_account('2121')
        cls.unrestricted = cls.company._nffcd_donation_account('435')
        cls.release = cls.company._nffcd_donation_account('434')
        cls.donor = cls.env['res.partner'].create({'name': 'متبرع اختبار'})
        cls.vendor = cls.env['res.partner'].create({'name': 'مورد اختبار التبرع'})
        plan = cls.env.ref('nffcd_accounting_enhancement.analytic_plan_programs')
        cls.program = cls.env['account.analytic.account'].create({'name': 'برنامج اختبار', 'plan_id': plan.id,
                                                                  'company_id': cls.company.id})

    def _receive(self, amount=1000.0, restricted=False, program=True):
        payment = self.env['account.payment'].create({
            'company_id': self.company.id, 'journal_id': self.bank.id, 'cash_operation': 'donation',
            'nffcd_donor_id': self.donor.id, 'partner_id': self.donor.id, 'amount': amount,
            'nffcd_donation_restricted': restricted, 'nffcd_program_id': self.program.id if program else False,
        })
        payment.action_post()
        return payment

    def _line(self, payment, account):
        return payment.move_id.line_ids.filtered(lambda l: l.account_id == account)

    def test_unrestricted_goes_to_income(self):
        payment = self._receive()
        self.assertEqual(payment.nffcd_donation_type, 'receive')
        self.assertEqual(payment.cash_operation, 'donation')
        self.assertEqual(payment.payment_type, 'inbound')
        line = self._line(payment, self.unrestricted)
        self.assertAlmostEqual(line.credit, 1000.0)
        self.assertEqual(line.analytic_distribution, {str(self.program.id): 100})
        self.assertFalse(payment.nffcd_donation_deferred)

    def test_restricted_deferred_then_released(self):
        payment = self._receive(restricted=True)
        self.assertAlmostEqual(self._line(payment, self.deferred).credit, 1000.0)
        self.assertAlmostEqual(payment.nffcd_donation_remaining, 1000.0)
        wizard = self.env['nffcd.donation.release'].with_context(default_payment_id=payment.id).create({})
        self.assertAlmostEqual(wizard.amount, 1000.0)
        wizard.amount = 400.0
        wizard.action_confirm()
        move = payment.nffcd_donation_release_ids
        self.assertEqual(move.state, 'posted')
        self.assertAlmostEqual(move.line_ids.filtered(lambda l: l.account_id == self.deferred).debit, 400.0)
        income = move.line_ids.filtered(lambda l: l.account_id == self.release)
        self.assertAlmostEqual(income.credit, 400.0)
        self.assertEqual(income.partner_id, self.donor)
        self.assertEqual(income.analytic_distribution, {str(self.program.id): 100})
        self.assertAlmostEqual(payment.nffcd_donation_remaining, 600.0)
        with self.assertRaises(UserError):
            payment._nffcd_donation_release(700.0)

    def test_restricted_needs_program_and_donor(self):
        with self.assertRaises(UserError):
            self._receive(restricted=True, program=False)
        payment = self.env['account.payment'].create({
            'company_id': self.company.id, 'journal_id': self.bank.id, 'cash_operation': 'donation', 'amount': 10.0})
        with self.assertRaises(UserError):
            payment.action_post()

    def test_unrestricted_cannot_release(self):
        with self.assertRaises(UserError):
            self._receive().action_nffcd_donation_release()

    def _bill(self, amount=500.0):
        expense = self.env['account.account'].search([
            ('account_type', '=', 'expense'), ('company_ids', 'in', self.company.id)], limit=1)
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'company_id': self.company.id, 'partner_id': self.vendor.id,
            'invoice_date': '2026-12-01',
            'invoice_line_ids': [Command.create({'name': 'أصناف', 'quantity': 1, 'price_unit': amount,
                                                 'account_id': expense.id, 'tax_ids': [Command.clear()]})],
        })
        bill.action_post()
        return bill

    def test_donor_pays_bill(self):
        bill = self._bill()
        self.assertTrue(bill.nffcd_donation_can_pay)
        wizard = self.env['nffcd.donation.bill'].with_context(default_bill_id=bill.id).create({
            'donor_id': self.donor.id, 'program_id': self.program.id})
        self.assertAlmostEqual(wizard.amount, 500.0)
        payment = self.env['account.payment'].browse(wizard.action_confirm()['res_id'])
        self.assertTrue(payment.journal_id.nffcd_donation_journal)
        self.assertEqual(payment.journal_id.default_account_id, self.deferred)
        payment.action_post()
        self.assertEqual(bill.payment_state in ('paid', 'in_payment'), True)
        line = self._line(payment, self.deferred)
        self.assertAlmostEqual(line.credit, 500.0)
        self.assertEqual(line.partner_id, self.donor)
        self.assertTrue(payment.nffcd_donation_deferred)
        payment._nffcd_donation_release(500.0)
        self.assertAlmostEqual(payment.nffcd_donation_remaining, 0.0)
        # one journal per company, reused
        self.assertEqual(self.company._nffcd_donation_journal(), payment.journal_id)

    def test_donation_journal_only_for_bills(self):
        journal = self.company._nffcd_donation_journal()
        payment = self.env['account.payment'].create({
            'company_id': self.company.id, 'journal_id': journal.id, 'payment_type': 'outbound',
            'partner_type': 'supplier', 'partner_id': self.vendor.id, 'amount': 10.0})
        with self.assertRaises(UserError):
            payment.action_post()

    # -- P1-2 C2 / P3 ------------------------------------------------------
    def test_sharia_class_anonymous_and_receipt(self):
        payment = self.env['account.payment'].create({
            'company_id': self.company.id, 'journal_id': self.bank.id, 'cash_operation': 'donation',
            'nffcd_donor_id': self.donor.id, 'amount': 2500.0,
            'nffcd_sharia_class': 'zakat', 'nffcd_donor_anonymous': True})
        payment.action_post()
        self.assertEqual(payment.nffcd_sharia_class, 'zakat')
        self.assertEqual(payment.partner_id, self.donor)
        values = payment._nffcd_donation_receipt_values()
        self.assertEqual(values['donor'], 'فاعل خير')
        self.assertEqual(values['sharia'], 'زكاة')
        html = self.env['ir.actions.report']._render_qweb_html(
            'nffcd_accounting_enhancement.report_donation_receipt', payment.ids)[0].decode()
        self.assertIn('إيصال تبرع', html)
        self.assertIn('فاعل خير', html)
        self.assertNotIn(self.donor.name, html)

    def test_default_sharia_class_is_sadaqa(self):
        self.assertEqual(self._receive().nffcd_sharia_class, 'sadaqa')

    def test_cash_donation_cap_blocks_cash_only(self):
        safe = self.env['account.journal'].create({
            'name': 'خزينة اختبار التبرع', 'code': 'DSF', 'type': 'cash', 'company_id': self.company.id})
        self.company.nffcd_cash_donation_cap = 1000.0
        vals = {'company_id': self.company.id, 'cash_operation': 'donation',
                'nffcd_donor_id': self.donor.id, 'amount': 1500.0}
        cash = self.env['account.payment'].create(dict(vals, journal_id=safe.id))
        with self.assertRaisesRegex(UserError, 'الحد القانوني'):
            cash.action_post()
        bank = self.env['account.payment'].create(dict(vals, journal_id=self.bank.id))
        bank.action_post()
        self.assertNotEqual(bank.state, 'draft')
        small = self.env['account.payment'].create(dict(vals, journal_id=safe.id, amount=900.0))
        small.action_post()
        self.assertNotEqual(small.state, 'draft')
