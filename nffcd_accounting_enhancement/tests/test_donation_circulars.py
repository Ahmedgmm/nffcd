from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDonationCirculars(TransactionCase):
    """P1-2 D1–D7: meal prices, service donations, receipt committee, cancel rule, statement."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['account.journal'].search([('type', '=', 'bank')], limit=1).company_id
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        if 'citadel.authority.policy' in cls.env:
            cls.env['citadel.authority.policy'].with_context(active_test=False).search([]).write({'active': False})
        cls.bank = cls.env['account.journal'].search([
            ('company_id', '=', cls.company.id), ('type', '=', 'bank'), ('nffcd_donation_journal', '=', False)], limit=1)
        cls.donor = cls.env['res.partner'].create({'name': 'متبرع منشورات 2026'})
        cls.meal = cls.env.ref('nffcd_accounting_enhancement.product_donation_meal_01')

    def _donation(self, amount, day, solicited=True):
        payment = self.env['account.payment'].create({
            'company_id': self.company.id, 'journal_id': self.bank.id, 'cash_operation': 'donation',
            'nffcd_donor_id': self.donor.id, 'amount': amount, 'date': day,
            'nffcd_donation_solicited': solicited})
        payment.action_post()
        return payment

    def _inkind(self, product, qty, automatic=False):
        Type = self.env['stock.picking.type']
        if 'nffcd_is_donation' not in Type._fields:
            self.skipTest('nffcd_warehouse_Plus not installed')
        ptype = Type.search([('company_id', '=', self.company.id), ('nffcd_is_donation', '=', True)], limit=1)
        if not ptype:
            self.skipTest('no in-kind receipt type')
        src, dest = ptype.default_location_src_id.id, ptype.default_location_dest_id.id
        picking = self.env['stock.picking'].create({
            'picking_type_id': ptype.id, 'partner_id': self.donor.id, 'location_id': src, 'location_dest_id': dest,
            'nffcd_donation_automatic': automatic,
            'move_ids': [(0, 0, {'product_id': product.id, 'product_uom_qty': qty,
                                 'location_id': src, 'location_dest_id': dest})]})
        picking.action_confirm()
        picking.move_ids.quantity = qty
        return picking

    def test_d1_meal_prices_seeded_and_hq_only(self):
        meals = self.env['product.template'].search([('categ_id', '=', self.meal.categ_id.id)])
        self.assertEqual(len(meals), 14)   # 12 meals, koshary + rice pudding in two sizes
        self.assertEqual(self.meal.nffcd_donation_price, 150.0)
        user = self.env['res.users'].create({
            'name': 'مستخدم دار', 'login': 'nffcd_d1_user', 'company_id': self.company.id,
            'company_ids': [(6, 0, self.company.ids)],
            'group_ids': [(6, 0, [self.env.ref('stock.group_stock_manager').id])]})
        with self.assertRaises(UserError):
            self.meal.product_tmpl_id.with_user(user).write({'nffcd_donation_price': 99.0})
        self.meal.product_tmpl_id.write({'nffcd_donation_price': 160.0})   # admin is HQ resource development
        self.assertEqual(self.meal.nffcd_donation_price, 160.0)

    def test_d1_d3_inkind_meal_uses_fixed_price(self):
        picking = self._inkind(self.meal, 10)
        picking.move_ids.price_unit = 1.0          # typed wrong: the approved price wins
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertAlmostEqual(picking.move_ids.price_unit, 150.0)
        self.assertEqual(picking.move_ids.nffcd_inkind_condition, 'new')
        self.assertEqual(picking.nffcd_value_proof, 'hq_price')
        html = self.env['ir.actions.report']._render_qweb_html(
            'nffcd_accounting_enhancement.report_inkind_valuation', picking.ids)[0].decode()
        self.assertIn('محضر تلقي وتقييم تبرعات عينية', html)
        self.assertIn('منشور أسعار المركز الرئيسي', html)

    def test_d3_value_proof_required(self):
        product = self.env['product.product'].create({'name': 'كراتين عصير', 'is_storable': True})
        picking = self._inkind(product, 2)
        picking.move_ids.write({'nffcd_inkind_condition': 'new', 'price_unit': 40.0})
        with self.assertRaises(UserError):
            picking.button_validate()
        picking.nffcd_value_proof = 'invoice'
        picking.button_validate()
        self.assertEqual(picking.state, 'done')

    def test_d3_shift_picks_committee(self):
        picking = self._inkind(self.meal, 1)
        employee = self.env['hr.employee'].create({'name': 'أمين مخزن', 'company_id': self.company.id})
        committee = self.env['citadel.committee'].create({
            'name': 'لجنة الاستلام المسائية', 'committee_type': 'receipt', 'company_id': self.company.id,
            'nffcd_receipt_shift': 'evening', 'member_ids': [(6, 0, employee.ids)], 'min_members': 1})
        committee.state = 'active'
        picking.nffcd_receipt_shift = 'evening'
        picking._onchange_nffcd_receipt_shift()
        self.assertEqual(picking.citadel_committee_id, committee)

    def test_d4_cancel_needs_reason_and_attachment(self):
        payment = self._donation(300.0, date(2031, 2, 1))
        with self.assertRaises(UserError):
            payment.action_draft()
        payment.nffcd_cancel_reason = 'خطأ في اسم المتبرع — لجنة الإلغاء'
        with self.assertRaises(UserError):
            payment.action_draft()
        self.env['ir.attachment'].create({'name': 'receipt.jpg', 'res_model': 'account.payment',
                                          'res_id': payment.id, 'raw': b'img'})
        payment.action_draft()
        self.assertEqual(payment.state, 'draft')

    def test_d2_service_donation(self):
        service = self.env['nffcd.service.donation'].create({
            'donor_id': self.donor.id, 'date': date(2031, 1, 10),
            'line_ids': [(0, 0, {'service_type': 'maintenance', 'description': 'دهان عنبر', 'value': 0.0})]})
        with self.assertRaises(UserError):
            service.action_confirm()
        service.line_ids.value = 2000.0
        service.write({'line_ids': [(0, 0, {'service_type': 'construction', 'description': 'سور', 'value': 5000.0})]})
        service.action_confirm()
        self.assertEqual(service.state, 'done')
        self.assertTrue(service.name.startswith('SRV/'))
        self.assertAlmostEqual(service.amount_total, 7000.0)
        html = self.env['ir.actions.report']._render_qweb_html(
            'nffcd_accounting_enhancement.report_service_donation', service.ids)[0].decode()
        self.assertIn('محضر تلقي وتقييم تبرعات خدمية', html)

    def test_d5_d7_statement_excludes_automatic(self):
        self._donation(1000.0, date(2031, 1, 5), solicited=True)
        self._donation(400.0, date(2031, 2, 5), solicited=False)   # automatic: out
        self.env['nffcd.service.donation'].create({
            'donor_id': self.donor.id, 'date': date(2031, 2, 10),
            'line_ids': [(0, 0, {'service_type': 'construction', 'description': 'مظلة', 'value': 3000.0}),
                         (0, 0, {'service_type': 'entertainment', 'description': 'حفلة', 'value': 500.0})],
        }).action_confirm()
        report = self.env['nffcd.fundraising.report'].create({
            'layout': 'institution', 'company_ids': [(6, 0, self.company.ids)],
            'date_from': date(2031, 1, 1), 'date_to': date(2031, 3, 31)})
        st = report._nffcd_statement()
        self.assertAlmostEqual(st['totals']['cash'], 1000.0)
        self.assertAlmostEqual(st['totals']['service'], 3500.0)    # all service donations: own «خدمي» column
        self.assertAlmostEqual(st['totals']['construction'], 0.0)
        self.assertAlmostEqual(st['totals']['inkind'], 0.0)
        self.assertAlmostEqual(st['totals']['total'], 4500.0)
        self.assertIn('لا غير', st['words'])
        report.layout = 'month'
        st = report._nffcd_statement()
        self.assertEqual(len(st['periods']), 3)
        self.assertAlmostEqual(st['month_totals'][0]['cash'], 1000.0)
        self.assertAlmostEqual(st['month_totals'][1]['service'], 3500.0)
        report.write({'layout': 'quarter', 'date_to': date(2031, 12, 31)})
        st = report._nffcd_statement()
        self.assertEqual(len(st['rows']), 4)
        self.assertAlmostEqual(st['rows'][0]['total'], 4500.0)
        for layout in ('quarter', 'institution', 'month'):
            report.layout = layout
            html = self.env['ir.actions.report']._render_qweb_html(
                'nffcd_accounting_enhancement.report_fundraising', report.ids)[0].decode()
            self.assertIn('رئيس قسم تنمية الموارد', html)
            self.assertIn('خدمي', html)

    def test_d5_automatic_inkind_out(self):
        picking = self._inkind(self.meal, 4, automatic=True)
        picking.button_validate()
        report = self.env['nffcd.fundraising.report'].create({
            'layout': 'institution', 'company_ids': [(6, 0, self.company.ids)],
            'date_from': date(2000, 1, 1), 'date_to': date(2100, 12, 31)})
        before = report._nffcd_statement()['totals']['inkind']
        picking2 = self._inkind(self.meal, 2)
        picking2.button_validate()
        self.assertAlmostEqual(report._nffcd_statement()['totals']['inkind'] - before, 300.0)
        before_c = report._nffcd_statement()['totals']['construction']
        picking3 = self._inkind(self.meal, 1)
        picking3.nffcd_donation_construction = True
        picking3.button_validate()
        st = report._nffcd_statement()
        self.assertAlmostEqual(st['totals']['construction'] - before_c, 150.0)   # in-kind construction
        self.assertAlmostEqual(st['totals']['inkind'] - before, 300.0)

    def test_d6_monthly_reminder(self):
        user = self.env['res.users'].create({
            'name': 'تنمية موارد دار', 'login': 'nffcd_d6_user', 'company_id': self.company.id,
            'company_ids': [(6, 0, self.company.ids)],
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('nffcd_accounting_enhancement.group_resource_dev').id])]})
        Company = self.env['res.company']
        Company._nffcd_cron_statement_reminder()
        Company._nffcd_cron_statement_reminder()   # no duplicates
        acts = self.env['mail.activity'].search([('user_id', '=', user.id),
                                                 ('summary', '=', 'إرسال كشف تنمية الموارد الشهري')])
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts.date_deadline.day, 5)
