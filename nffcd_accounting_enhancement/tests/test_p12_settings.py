from odoo import Command, fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestP12Settings(TransactionCase):
    """P1-2 S1/S3: withholding 1% tax and temporary-advance reminder."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({
            'name': 'P12 Test Company', 'currency_id': cls.env.ref('base.USD').id,
            'account_fiscal_country_id': cls.env.ref('base.us').id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))

        def account(code, name, kind, reconcile=False):
            return cls.env['account.account'].create({
                'name': name, 'code': code, 'account_type': kind, 'reconcile': reconcile,
                'company_ids': [Command.set(cls.company.ids)]})

        cls.wht_account = account('2111', 'ضرائب خصم وتحصيل مستقطعه', 'liability_current')
        cls.transfer = account('1190', 'Internal Transfer', 'asset_current', True)
        cls.company.transfer_account_id = cls.transfer
        cls.safe = cls.env['account.journal'].create({
            'name': 'P12 Safe', 'code': 'P12S', 'type': 'cash', 'company_id': cls.company.id})
        cls.safe2 = cls.env['account.journal'].create({
            'name': 'P12 Safe 2', 'code': 'P12T', 'type': 'cash', 'company_id': cls.company.id})
        cls.general = cls.env['account.cash.fund'].create({'name': 'عام 2', 'journal_id': cls.safe.id})
        cls.advance = cls.env['account.cash.fund'].create({
            'name': 'سلفة مؤقتة - ندا', 'journal_id': cls.safe2.id})

    def test_withholding_tax_created_once(self):
        tax = self.company._nffcd_setup_withholding()
        self.assertTrue(tax)
        self.assertEqual(tax.amount, -1.0)
        self.assertEqual(tax.type_tax_use, 'purchase')
        tax_line = tax.invoice_repartition_line_ids.filtered(lambda l: l.repartition_type == 'tax')
        self.assertEqual(tax_line.account_id, self.wht_account)
        self.assertEqual(self.company._nffcd_setup_withholding(), tax)
        result = tax.compute_all(7917.30)
        self.assertAlmostEqual(result['total_included'], 7838.13, places=2)

    def test_vat14_exempt_defaults_and_wht_sign(self):
        """Testers 2026-12-13: generic 15% → VAT 14%, 0% exempt, default taxes, WHT negative."""
        Tax = self.env['account.tax'].with_context(active_test=False)
        Tax.search([('company_id', '=', self.company.id)]).write({'active': False})
        self.company.write({'account_sale_tax_id': False, 'account_purchase_tax_id': False})
        sale_acc = self.env['account.account'].create({
            'name': 'ضرائب محصلة', 'code': '2107', 'account_type': 'liability_current',
            'company_ids': [Command.set(self.company.ids)]})
        generic = Tax.create({'name': '15%', 'amount': 15, 'type_tax_use': 'sale',
                              'company_id': self.company.id, 'active': False,
                              'tax_group_id': self.company._nffcd_tax_group('Tax 15%').id})
        wht = self.company._nffcd_setup_withholding()
        wht.amount = 1.0  # the mistake found on remote
        self.company._nffcd_setup_vat()
        self.assertEqual(wht.amount, -1.0)
        self.assertEqual((generic.nffcd_tax_key, generic.amount, generic.active), ('vat14_sale', 14.0, True))
        self.assertEqual(generic.invoice_repartition_line_ids.filtered(
            lambda l: l.repartition_type == 'tax').account_id, sale_acc)
        self.assertEqual(self.company.account_sale_tax_id, generic)
        self.assertEqual(self.company.account_purchase_tax_id.amount, 14.0)
        keys = set(Tax.search([('company_id', '=', self.company.id)]).mapped('nffcd_tax_key'))
        self.assertTrue({'vat0_sale', 'vat0_purchase', 'vat14_purchase'} <= keys)
        self.company._nffcd_setup_vat()
        self.assertEqual(Tax.search_count([('company_id', '=', self.company.id),
                                           ('nffcd_tax_key', '=like', 'vat%')]), 4)

    def test_egypt_vat_country_and_positions(self):
        """Tax review 2026-12-20: US-country VAT was hidden; 0% must not replace 14% for Egyptians."""
        company, egypt, usa = self.company, self.env.ref('base.eg'), self.env.ref('base.us')
        company.account_fiscal_country_id = egypt
        Tax = self.env['account.tax'].with_context(active_test=False)
        Position = self.env['account.fiscal.position']
        Position.search([('company_id', '=', company.id)]).unlink()
        domestic = Position.create({'name': 'Domestic', 'company_id': company.id, 'auto_apply': True,
                                    'country_id': usa.id, 'sequence': 1})
        foreign = Position.create({'name': 'Foreign', 'company_id': company.id, 'auto_apply': True, 'sequence': 2})
        for code, kind in (('2107', 'liability_current'), ('11206', 'asset_current')):
            self.env['account.account'].create({'name': code, 'code': code, 'account_type': kind,
                                                'company_ids': [Command.set(company.ids)]})
        us_group = self.env['account.tax.group'].create({
            'name': 'Tax 15%', 'company_id': company.id, 'country_id': usa.id})
        taxes = {}
        for key, use, amount in (('vat14_sale', 'sale', 14), ('vat14_purchase', 'purchase', 14),
                                 ('vat0_sale', 'sale', 0), ('vat0_purchase', 'purchase', 0)):
            taxes[key] = Tax.create({
                'name': 'T%s' % amount, 'amount': amount, 'type_tax_use': use, 'company_id': company.id,
                'nffcd_tax_key': key, 'country_id': usa.id, 'tax_group_id': us_group.id})
        for use in ('sale', 'purchase'):
            taxes['vat0_' + use].write({'original_tax_ids': [Command.set(taxes['vat14_' + use].ids)],
                                        'fiscal_position_ids': [Command.set(foreign.ids)]})
        company.write({'account_sale_tax_id': taxes['vat14_sale'].id,
                       'account_purchase_tax_id': taxes['vat14_purchase'].id})
        for dummy in range(2):
            company._nffcd_setup_withholding()
            company._nffcd_align_egypt_taxes()
        ours = Tax.search([('company_id', '=', company.id), ('nffcd_tax_key', '!=', False)])
        self.assertEqual(ours.country_id, egypt)
        self.assertNotIn(us_group, ours.tax_group_id)
        self.assertEqual(domestic.country_id, egypt)
        self.assertEqual(len(ours), len(set(ours.mapped('nffcd_tax_key'))), 'no tax is created twice')
        by_key = {t.nffcd_tax_key: t for t in ours}
        for use, abroad in (('sale', 'export0_sale'), ('purchase', 'import_base')):
            vat = taxes['vat14_' + use]
            self.assertEqual(domestic.map_tax(vat), vat)
            self.assertEqual(foreign.map_tax(vat), by_key[abroad])
            self.assertEqual(domestic.map_tax(taxes['vat0_' + use]), taxes['vat0_' + use])
        self.assertEqual(by_key['import14'].compute_all(140)['total_excluded'], 0.0)
        self.assertFalse(any(by_key['wht1'].invoice_repartition_line_ids.mapped('use_in_tax_closing')))
        self.env['account.journal'].create({
            'name': 'P12 Bills', 'code': 'P12B', 'type': 'purchase', 'company_id': company.id})
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.env['res.partner'].create({
                'name': 'مورد', 'country_id': egypt.id}).id})
        line = self.env['account.move.line'].with_context(from_invoice_tab=True).new({
            'move_id': bill.id, 'display_type': 'product'})
        self.assertEqual(line.tax_ids._origin, taxes['vat14_purchase'])

    def test_egypt_withholding_rates_and_table_tax(self):
        """Tax review 2026-12-10: WHT 1/3/5% and table tax before VAT, created once."""
        self.company._nffcd_setup_withholding()
        Tax = self.env['account.tax']
        rates = sorted(Tax.search([('company_id', '=', self.company.id),
                                   ('nffcd_withholding', '=', True)]).mapped('amount'))
        self.assertEqual(rates, [-5.0, -3.0, -1.0])
        self.company._nffcd_setup_withholding()
        self.assertEqual(Tax.search_count([('company_id', '=', self.company.id),
                                           ('nffcd_withholding', '=', True)]), 3)
        vat_account = self.env['account.account'].create({
            'name': 'VAT', 'code': '2107', 'account_type': 'liability_current',
            'company_ids': [Command.set(self.company.ids)]})
        vat = Tax.create({'name': 'VAT 14%', 'amount': 14, 'type_tax_use': 'sale', 'sequence': 1,
                          'company_id': self.company.id,
                          'invoice_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                              Command.create({'repartition_type': 'tax', 'account_id': vat_account.id})]})
        self.company._nffcd_setup_extra_taxes()
        table = Tax.search([('company_id', '=', self.company.id), ('nffcd_tax_key', '=', 'table_sale')])
        self.assertTrue(table.include_base_amount)
        # 1000 + table 5% = 1050, VAT 14% on 1050 = 147 → 1197
        self.assertAlmostEqual((table | vat).compute_all(1000)['total_included'], 1197.0, places=2)
        self.assertTrue(Tax.search_count([('company_id', '=', self.company.id),
                                          ('nffcd_tax_key', '=', 'table_purchase')]))

    def test_fiscal_year_july_june(self):
        """Ahmed 2026-12-10: every company (and any new one) closes its year on 30/6."""
        self.env['ir.config_parameter'].sudo().set_bool(
            'nffcd_accounting_enhancement.fiscal_year_july_june', False)
        self.env['res.company']._nffcd_setup_fiscal_year_july_june()
        self.assertEqual((self.company.fiscalyear_last_day, self.company.fiscalyear_last_month), (30, '6'))
        new = self.env['res.company'].create({'name': 'P12 New Activity'})
        self.assertEqual((new.fiscalyear_last_day, new.fiscalyear_last_month), (30, '6'))
        if 'account.fiscal.year' in self.env:
            years = self.env['account.fiscal.year'].search([('company_id', '=', self.company.id)])
            self.assertIn((fields.Date.to_date('2026-07-01'), fields.Date.to_date('2027-06-30')),
                          [(y.date_from, y.date_to) for y in years])

    def test_advance_transfer_gets_settle_reminder(self):
        rule = self.env.ref('nffcd_accounting_enhancement.auto_advance_settle_30d')
        self.assertTrue(rule.active)
        transfer = self.env['account.payment'].create({
            'journal_id': self.safe.id, 'company_id': self.company.id, 'amount': 9500,
            'payment_type': 'outbound', 'partner_type': 'supplier',
            'cash_fund_id': self.general.id, 'cash_is_internal_transfer': True,
            'cash_destination_journal_id': self.safe2.id,
            'cash_destination_fund_id': self.advance.id})
        self.assertIn('سوّ السلفة', ' '.join(transfer.activity_ids.mapped('summary')))

    def test_customer_cheque_settlement_example(self):
        """Helwan packet: cheque 9,500 → bills 9,513.30, WHT 83.45, net 9,429.85, back 70.15."""
        company = self.company
        wht = company._nffcd_setup_withholding()
        payable = self.env['account.account'].create({
            'name': 'Payable', 'code': '2100', 'account_type': 'liability_payable', 'reconcile': True,
            'company_ids': [Command.set(company.ids)]})
        expense = self.env['account.account'].create({
            'name': 'Garden', 'code': '5100', 'account_type': 'expense',
            'company_ids': [Command.set(company.ids)]})
        vat = self.env['account.tax'].create({
            'name': 'VAT 14% test', 'amount': 14, 'type_tax_use': 'purchase', 'company_id': company.id})
        purchases = self.env['account.journal'].create({
            'name': 'P12 Purchases', 'code': 'P12P', 'type': 'purchase', 'company_id': company.id})
        bank = self.env['account.journal'].create({
            'name': 'P12 Bank', 'code': 'P12B', 'type': 'bank', 'company_id': company.id,
            'nffcd_signer1': 'رئيس مجلس الأمناء', 'nffcd_signer2': 'أمين الصندوق'})
        cheque = self.env['account.payment'].create({
            'journal_id': bank.id, 'company_id': company.id, 'amount': 9500,
            'payment_type': 'outbound', 'partner_type': 'supplier', 'memo': 'سلفة مستلزمات الحديقة',
            'cash_is_internal_transfer': True, 'cash_destination_journal_id': self.safe2.id,
            'cash_destination_fund_id': self.advance.id})
        cheque.action_post()

        def bill(name, price):
            partner = self.env['res.partner'].create({'name': name})
            partner.with_company(company).property_account_payable_id = payable
            move = self.env['account.move'].create({
                'move_type': 'in_invoice', 'partner_id': partner.id, 'journal_id': purchases.id,
                'invoice_date': fields.Date.today(), 'invoice_line_ids': [Command.create({
                    'name': name, 'account_id': expense.id, 'price_unit': price,
                    'tax_ids': [Command.set((vat | wht).ids)]})]})
            move.action_post()
            self.env['account.payment.register'].with_context(
                active_model='account.move', active_ids=move.ids).create({
                    'journal_id': self.safe2.id, 'cash_fund_id': self.advance.id})._create_payments()
            return move

        first = bill('الإخلاص للتوريدات', 6945)
        self.assertAlmostEqual(first.amount_total, 7847.85, places=2)
        bill('فيوبال التونسر', 1400)
        values = self.advance._nffcd_settlement_values()
        self.assertAlmostEqual(values['advance'], 9500, places=2)
        self.assertAlmostEqual(values['gross'], 9513.30, places=2)
        self.assertAlmostEqual(values['tax'], 83.45, places=2)
        self.assertAlmostEqual(values['net'], 9429.85, places=2)
        self.assertAlmostEqual(values['remainder'], 70.15, places=2)

        back = self.env['account.payment'].create({
            'journal_id': self.safe2.id, 'company_id': company.id, 'amount': 70.15,
            'payment_type': 'outbound', 'partner_type': 'supplier', 'cash_fund_id': self.advance.id,
            'cash_is_internal_transfer': True, 'cash_destination_journal_id': bank.id})
        back.action_post()
        values = self.advance._nffcd_settlement_values()
        self.assertAlmostEqual(values['returned'], 70.15, places=2)
        self.assertAlmostEqual(values['open'], 0.0, places=2)
        self.assertIn('سبعون', values['remainder_words'])

        voucher = cheque._nffcd_voucher_values()
        self.assertEqual(voucher['signer1'], 'رئيس مجلس الأمناء')
        self.assertIn('تسعة آلاف', voucher['words'])
        Report = self.env['ir.actions.report']
        html = Report._render_qweb_html('nffcd_accounting_enhancement.report_bank_voucher', cheque.ids)[0].decode()
        self.assertIn('إذن صرف بنك', html)
        self.assertIn('أمين الصندوق', html)
        html = Report._render_qweb_html(
            'nffcd_accounting_enhancement.report_advance_settlement', self.advance.ids)[0].decode()
        self.assertIn('فيوبال التونسر', html)
        paid = first._get_reconciled_payments()
        html = Report._render_qweb_html('nffcd_accounting_enhancement.report_cash_receipt', paid.ids)[0].decode()
        self.assertIn('استلمت أنا', html)
        self.assertIn('الإخلاص للتوريدات', html)
        html = Report._render_qweb_html('nffcd_accounting_enhancement.report_cash_receipt', cheque.ids)[0].decode()
        self.assertIn('ليست صرفاً نقدياً', html)
