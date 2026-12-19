from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestFundraising(TransactionCase):
    """P1-2 C3/C4: licence warning, in-kind valuation, fundraising report."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['account.journal'].search([('type', '=', 'bank')], limit=1).company_id
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        if 'citadel.authority.policy' in cls.env:
            cls.env['citadel.authority.policy'].with_context(active_test=False).search([]).write({'active': False})
        cls.bank = cls.env['account.journal'].search([
            ('company_id', '=', cls.company.id), ('type', '=', 'bank'), ('nffcd_donation_journal', '=', False)], limit=1)
        cls.donor = cls.env['res.partner'].create({'name': 'متبرع اختبار الترخيص'})
        cls.company.write({'nffcd_fund_licence_start': date(2031, 1, 1), 'nffcd_fund_licence_end': date(2031, 12, 31),
                           'nffcd_fund_licence_ceiling': 1000.0})

    def _donation(self, amount, day, solicited=False, post=True):
        payment = self.env['account.payment'].create({
            'company_id': self.company.id, 'journal_id': self.bank.id, 'cash_operation': 'donation',
            'nffcd_donor_id': self.donor.id, 'amount': amount, 'date': day,
            'nffcd_donation_solicited': solicited})
        if post:
            payment.action_post()
        return payment

    def test_bylaw_defaults(self):
        self.assertEqual(self.company.nffcd_ad_cap_pct, 12.0)
        self.assertEqual(self.company.nffcd_incentive_pct, 5.0)
        split = [self.company['nffcd_inc_%s_pct' % k] for k in ('team', 'director', 'advisor', 'managers', 'finance', 'misc')]
        self.assertEqual(split, [45.0, 15.0, 10.0, 18.0, 7.0, 5.0])

    def test_licence_warns_but_does_not_block(self):
        ok = self._donation(600.0, date(2031, 3, 1), post=False)
        self.assertFalse(ok.nffcd_licence_warning)
        ok.action_post()
        over = self._donation(600.0, date(2031, 3, 2), post=False)
        self.assertIn('سقف الترخيص', over.nffcd_licence_warning)
        outside = self._donation(10.0, date(2032, 1, 5), post=False)
        self.assertIn('خارج مدة', outside.nffcd_licence_warning)
        outside.action_post()
        self.assertNotEqual(outside.state, 'draft')
        self.assertTrue(any('خارج مدة' in (m.body or '') for m in outside.message_ids))

    def test_report_ad_cap_and_incentive(self):
        self._donation(800.0, date(2031, 4, 2), solicited=True)
        self._donation(200.0, date(2031, 4, 3))
        ad = self.env['account.account'].search([('company_ids', 'parent_of', self.company.id),
                                                 ('account_type', '=', 'expense')], limit=1)
        self.company.nffcd_ad_account_id = ad
        move = self.env['account.move'].create({
            'move_type': 'entry', 'company_id': self.company.id, 'date': date(2031, 5, 1),
            'journal_id': self.env['account.journal'].search([('company_id', '=', self.company.id),
                                                              ('type', '=', 'general')], limit=1).id,
            'line_ids': [(0, 0, {'account_id': ad.id, 'debit': 150.0}),
                         (0, 0, {'account_id': self.bank.default_account_id.id, 'credit': 150.0})]})
        move.action_post()
        report = self.env['nffcd.fundraising.report'].create({
            'company_id': self.company.id, 'date_from': date(2031, 4, 1), 'date_to': date(2031, 6, 30)})
        values = report._nffcd_values()
        self.assertAlmostEqual(values['money'], 1000.0)
        self.assertAlmostEqual(report.ad_limit, values['donations_total'] * 0.12)
        self.assertAlmostEqual(report.ad_spend, 150.0)
        self.assertEqual(values['ad_over'], 150.0 > report.ad_limit)
        self.assertAlmostEqual(report.solicited_total, 800.0)
        self.assertAlmostEqual(report.incentive_pool, 40.0)
        self.assertAlmostEqual(values['split'][0][2], 18.0)   # 45% of 40
        html = self.env['ir.actions.report']._render_qweb_html(
            'nffcd_accounting_enhancement.report_fundraising', report.ids)[0].decode()
        self.assertIn('حافز فريق تنمية الموارد', html)

    def test_default_period_is_current_quarter(self):
        report = self.env['nffcd.fundraising.report'].create({})
        self.assertEqual(report.date_from.day, 1)
        self.assertIn(report.date_from.month, (1, 4, 7, 10))
        self.assertEqual((report.date_to.month - report.date_from.month), 2)

    def test_inkind_receipt_needs_condition_and_value(self):
        Type = self.env['stock.picking.type']
        if 'nffcd_is_donation' not in Type._fields:
            self.skipTest('nffcd_warehouse_Plus not installed')
        ptype = Type.search([('company_id', '=', self.company.id), ('nffcd_is_donation', '=', True)], limit=1)
        if not ptype:
            self.skipTest('no in-kind receipt type')
        product = self.env['product.product'].create({'name': 'بطانية تبرع', 'is_storable': True})
        picking = self.env['stock.picking'].create({
            'picking_type_id': ptype.id, 'partner_id': self.donor.id,
            'location_id': ptype.default_location_src_id.id, 'location_dest_id': ptype.default_location_dest_id.id,
            'move_ids': [(0, 0, {'product_id': product.id, 'product_uom_qty': 4,
                                 'location_id': ptype.default_location_src_id.id,
                                 'location_dest_id': ptype.default_location_dest_id.id})]})
        self.assertTrue(picking.nffcd_inkind)
        picking.action_confirm()
        picking.move_ids.quantity = 4
        with self.assertRaisesRegex(UserError, 'حالة الصنف'):
            picking.button_validate()
        picking.move_ids.nffcd_inkind_condition = 'used'
        with self.assertRaisesRegex(UserError, 'قيمة الوحدة'):
            picking.button_validate()
        picking.move_ids.price_unit = 25.0
        picking.nffcd_value_proof = 'pricing'   # D3: value proof required
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertAlmostEqual(picking.move_ids.price_unit, 25.0)
        if 'value' in picking.move_ids._fields:
            self.assertAlmostEqual(abs(picking.move_ids.value), 100.0)
        html = self.env['ir.actions.report']._render_qweb_html(
            'nffcd_accounting_enhancement.report_inkind_valuation', picking.ids)[0].decode()
        self.assertIn('مستعمل صالح', html)
        self.assertIn('محضر تلقي وتقييم تبرعات عينية', html)
