import base64
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestResourceDev(TransactionCase):
    """«تنمية الموارد» app: register, late pricing, statement review, matching, notes, visits, books, circulars, 5%."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env['account.journal'].search([
            ('type', '=', 'bank'), ('nffcd_donation_journal', '=', False)], limit=1).company_id
        cls.other = env['res.company'].search([('id', '!=', cls.company.id)], limit=1)
        cls.env = env = env(context=dict(env.context, allowed_company_ids=cls.company.ids, tracking_disable=True))
        if 'citadel.authority.policy' in env:
            env['citadel.authority.policy'].with_context(active_test=False).search([]).write({'active': False})
        cls.bank = env['account.journal'].search([
            ('company_id', '=', cls.company.id), ('type', '=', 'bank'), ('nffcd_donation_journal', '=', False)], limit=1)
        cls.donor = env['res.partner'].create({'name': 'متبرع لوحة الموارد'})
        cls.product = env['product.product'].create({
            'name': 'بطانية اختبار', 'type': 'consu', 'is_storable': True, 'standard_price': 0})
        companies = [(6, 0, (cls.company | cls.other).ids)]

        def user(login, group, company=cls.company, allowed=None):
            return env['res.users'].with_context(no_reset_password=True).create({
                'name': login, 'login': login, 'company_id': company.id,
                'company_ids': allowed or [(6, 0, company.ids)],
                'group_ids': [(6, 0, [env.ref('base.group_user').id, env.ref(group).id])]})
        cls.rd = user('rd_inst', 'nffcd_accounting_enhancement.group_resource_dev')
        cls.rd_other = user('rd_other', 'nffcd_accounting_enhancement.group_resource_dev', cls.other)
        cls.hq = user('rd_hq', 'nffcd_accounting_enhancement.group_resource_dev_hq', allowed=companies)
        cls.finance = user('rd_fin', 'account.group_account_manager')
        # an old quarter, away from real data
        cls.month = date(2019, 1, 1)

    def as_user(self, record, user):
        return record.with_user(user).with_context(allowed_company_ids=user.company_id.ids)

    def _cash(self, amount=1000.0, day=date(2019, 1, 15), solicited=True, **vals):
        payment = self.env['account.payment'].create({
            'company_id': self.company.id, 'journal_id': self.bank.id, 'cash_operation': 'donation',
            'nffcd_donor_id': self.donor.id, 'amount': amount, 'date': day,
            'nffcd_donation_solicited': solicited, **vals})
        payment.action_post()
        return payment

    def _inkind(self, qty=10, day='2019-01-20 10:00:00', price=0.0, later=True, condition='new'):
        Type = self.env['stock.picking.type']
        if 'nffcd_is_donation' not in Type._fields:
            self.skipTest('nffcd_warehouse_Plus not installed')
        ptype = Type.search([('company_id', '=', self.company.id), ('nffcd_is_donation', '=', True)], limit=1)
        src, dest = ptype.default_location_src_id.id, ptype.default_location_dest_id.id
        picking = self.env['stock.picking'].create({
            'picking_type_id': ptype.id, 'partner_id': self.donor.id, 'location_id': src, 'location_dest_id': dest,
            'nffcd_pricing_later': later,
            'move_ids': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': qty, 'location_id': src,
                                 'location_dest_id': dest, 'price_unit': price,
                                 'nffcd_inkind_condition': condition})]})
        picking.action_confirm()
        picking.move_ids.quantity = qty
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        picking.move_ids.date = day
        return picking

    def _line(self, record, suffix):
        self.env.flush_all()
        self.env.invalidate_all()
        return self.env['nffcd.donation.register'].browse(record.id * 4 + suffix)

    def _statement(self):
        Statement = self.env['nffcd.donation.statement']
        Statement._rd_prepare_month(self.month)
        return Statement.search([('company_id', '=', self.company.id), ('month', '=', self.month)])

    def test_register_and_anonymous_donor(self):
        payment = self._cash()
        line = self._line(payment, 1)
        self.assertEqual((line.kind, line.state, line.amount, line.donor_name),
                         ('cash', 'done', 1000.0, self.donor.name))
        secret = self._line(self._cash(nffcd_donor_anonymous=True), 1)
        self.assertEqual(secret.donor_name, 'فاعل خير')
        self.assertFalse(secret.donor_id)
        # an institution user has no accounting rights, yet reads its own register — and only its own
        self.assertEqual(self.as_user(line, self.rd).amount, 1000.0)
        with self.assertRaises(UserError):
            self.as_user(line, self.rd).action_open_source()
        self.assertFalse(self.as_user(line, self.rd_other).search([('id', '=', line.id)]))
        self.assertEqual(self.as_user(line, self.hq).search([('id', '=', line.id)]), line)

    def test_price_later(self):
        """Circular 7 §4/§13: stock first, price later; an unknown price is never a silent zero."""
        with self.assertRaises(UserError):
            self._inkind(later=False)
        with self.assertRaises(UserError):
            self._inkind(condition=False)
        picking = self._inkind()
        line = self._line(picking.move_ids, 2)
        self.assertEqual((line.state, line.match_state), ('pending', 'pending'))
        rd_env = self.as_user(self.env['nffcd.donation.pricing'], self.rd)
        with self.assertRaises(UserError):
            rd_env.create({'register_id': line.id, 'price': 0}).action_confirm()
        rd_env.create({'register_id': line.id, 'price': 25}).action_confirm()
        line = self._line(picking.move_ids, 2)
        self.assertEqual((line.state, line.amount, line.book_amount, line.match_state), ('done', 250.0, 250.0, 'ok'))
        self.assertEqual(picking.nffcd_value_proof, 'pricing')
        with self.assertRaises(UserError):
            rd_env.create({'register_id': line.id, 'price': 30}).action_confirm()

    def test_pricing_other_company_blocked(self):
        line = self._line(self._inkind().move_ids, 2)
        with self.assertRaises(AccessError):
            self.as_user(self.env['nffcd.donation.pricing'], self.rd_other).create(
                {'register_id': line.id, 'price': 25}).action_confirm()

    def test_statement_cycle(self):
        self._cash()
        self._cash(400, solicited=False)      # automatic: outside the statement
        picking = self._inkind()
        statement = self._statement()
        self.assertEqual(len(statement), 1)
        self._statement()                     # twice: no duplicate
        self.assertEqual(statement.deadline, date(2019, 2, 5))
        self.assertEqual((statement.live_total, statement.amount_total), (1000.0, 0.0))   # draft shows live figures
        inst, hq = self.as_user(statement, self.rd), self.as_user(statement, self.hq)
        with self.assertRaises(UserError):
            inst.write({'state': 'approved'})
        with self.assertRaises(UserError):
            hq.action_approve()               # not sent yet
        inst.action_send()
        self.assertEqual((statement.state, statement.amount_cash, statement.amount_total), ('sent', 1000.0, 1000.0))
        self.assertGreater(statement.days_late, 0)
        with self.assertRaises(UserError):
            inst.action_approve()             # HQ only
        self.assertEqual(statement.pending_count, 1)
        with self.assertRaisesRegex(UserError, 'بدون سعر'):
            hq.action_approve()
        with self.assertRaises(UserError):
            hq.action_return()                # reason required
        hq.return_reason = 'سعّروا البطاطين'
        hq.action_return()
        line = self._line(picking.move_ids, 2)
        self.as_user(self.env['nffcd.donation.pricing'], self.rd).create(
            {'register_id': line.id, 'price': 10}).action_confirm()
        self.env.invalidate_all()
        inst.action_send()
        self.assertEqual((statement.amount_inkind, statement.amount_total), (100.0, 1100.0))
        hq.action_approve()
        self.assertEqual((statement.state, statement.approved_by_id), ('approved', self.hq))
        self._cash(50)
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(statement.live_difference, 50.0)

    def test_statement_exception_and_current_month(self):
        self._inkind()
        statement = self._statement()
        self.as_user(statement, self.rd).action_send()
        hq = self.as_user(statement, self.hq)
        hq.exception_reason = 'استثناء معتمد'
        hq.action_approve()
        self.assertEqual(statement.state, 'approved')
        current = self.env['nffcd.donation.statement'].create({
            'company_id': self.company.id, 'month': fields.Date.today().replace(day=1)}) \
            if not self.env['nffcd.donation.statement'].search_count([
                ('company_id', '=', self.company.id), ('month', '=', fields.Date.today().replace(day=1))]) else False
        if current:
            with self.assertRaises(UserError):
                current.action_send()

    def test_incomplete_months_on_print(self):
        self._cash()
        self._statement()
        wizard = self.env['nffcd.fundraising.report'].create({
            'company_id': self.company.id, 'company_ids': [(6, 0, self.company.ids)], 'layout': 'quarter',
            'date_from': self.month, 'date_to': date(2019, 12, 31)})
        self.assertTrue(any('01/2019' in text for text in wizard._rd_incomplete()))
        html = self.env['ir.actions.report']._render_qweb_html(
            'nffcd_accounting_enhancement.report_fundraising', wizard.ids)[0].decode()
        self.assertIn('شهور لم تُعتمد كشوفها بعد', html)

    def test_note_cycle_and_referral(self):
        line = self._line(self._cash(), 1)
        note = self.as_user(self.env['nffcd.donation.note'], self.hq).create({
            'register_id': line.id, 'company_id': self.company.id, 'subject': 'إيصال بدون صورة'})
        self.assertTrue(note.name.startswith('OBS/'))
        self.assertEqual(note.responsible_id, self.rd)
        self.assertEqual(self._line(self.env['account.payment'].browse(line.res_id), 1).open_notes, 1)
        inst = self.as_user(note, self.rd)
        with self.assertRaises(UserError):
            inst.action_corrected()
        with self.assertRaises(UserError):
            inst.action_escalate()
        note.action_escalate()
        self.assertEqual(note.deviation_id.sudo().state, 'reported')
        self.assertEqual(note.referral_state, 'reported')
        with self.assertRaises(UserError):
            note.action_escalate()
        inst.correction = 'أرفقت الصورة'
        inst.action_corrected()
        with self.assertRaises(UserError):
            note.action_close()               # no evidence
        inst.attachment_ids = [(0, 0, {'name': 'proof.txt', 'raw': b'x'})]
        self.assertEqual(note.attachment_ids.res_id, note.id)
        note.action_close()
        self.assertEqual(note.state, 'closed')

    def test_allocation_never_over_original(self):
        line = self._line(self._inkind(price=5, later=True).move_ids, 2)
        Allocation = self.as_user(self.env['nffcd.donation.allocation'], self.rd)
        first = Allocation.create({'register_id': line.id, 'dest_company_id': self.other.id, 'quantity': 6})
        self.assertEqual((first.company_id, first.amount, first.remaining), (self.company, 30.0, 4.0))
        with self.assertRaises(UserError):
            Allocation.create({'register_id': line.id, 'dest_company_id': self.other.id, 'quantity': 5})
        first.action_send()
        with self.assertRaises(UserError):
            first.action_receive()
        self.as_user(first, self.rd_other).action_receive()
        self.assertEqual(first.state, 'received')

    def test_visit(self):
        visit = self.as_user(self.env['nffcd.donation.visit'], self.hq).create({
            'company_id': self.company.id, 'note_ids': [(0, 0, {'subject': 'الميزان عطلان', 'company_id': self.company.id})]})
        with self.assertRaises(UserError):
            visit.action_done()
        visit.result = 'تمت المراجعة'
        visit.action_done()
        self.assertEqual((visit.state, visit.open_note_count), ('done', 1))
        with self.assertRaises(UserError):
            visit.unlink()
        with self.assertRaises(AccessError):
            self.as_user(visit, self.rd).write({'place': 'x'})

    def test_receipt_book(self):
        Book = self.as_user(self.env['nffcd.receipt.book'], self.rd)
        book = Book.create({'name': 'د-1', 'serial_from': 990001, 'serial_to': 990050})
        with self.assertRaises(UserError):
            Book.create({'name': 'د-2', 'serial_from': 990050, 'serial_to': 990100})
        with self.assertRaises(UserError):
            book.action_open()
        committee = self.env['citadel.committee'].search([('company_id', '=', self.company.id)], limit=1) \
            or self.env['citadel.committee'].create({'name': 'لجنة دفاتر', 'company_id': self.company.id})
        book.sudo().write({'committee_id': committee.id, 'checked': True})
        book.action_open()
        with self.assertRaises(UserError):
            book.write({'serial_to': 990060})
        image = base64.b64encode(b'x').decode()
        with self.assertRaises(UserError):
            book.write({'void_ids': [(0, 0, {'serial': 5, 'reason': 'خطأ', 'original': image})]})
        book.write({'void_ids': [(0, 0, {'serial': 990003, 'reason': 'خطأ', 'original': image})]})
        with self.assertRaises(UserError):
            book.action_close()
        book.last_used = 990010
        book.action_close()
        self.assertEqual((book.state, book.void_count, book.left_count), ('closed', 1, 40))
        with self.assertRaises(UserError):
            book.unlink()

    def test_circular(self):
        seeded = self.env.ref('nffcd_accounting_enhancement.circular_6_2026')
        self.assertEqual((seeded.state, len(seeded.line_ids)), ('active', 14))
        meal = self.env.ref('nffcd_accounting_enhancement.product_donation_meal_01')
        before, today = meal.nffcd_donation_price, fields.Date.today()
        Circular = self.as_user(self.env['nffcd.donation.circular'], self.hq)
        circular = Circular.create({'name': 'منشور اختبار', 'date_effective': today - relativedelta(days=1),
                                    'line_ids': [(0, 0, {'product_id': meal.id, 'price': before + 10})]})
        with self.assertRaises(UserError):
            circular.action_approve()         # no retroactive price
        circular.date_effective = today + relativedelta(days=2)
        circular.action_approve()
        self.assertEqual((circular.state, meal.nffcd_donation_price), ('waiting', before))
        circular.sudo().date_effective = today
        self.env['nffcd.donation.circular']._rd_cron_apply()
        self.assertEqual((circular.state, meal.nffcd_donation_price), ('active', before + 10))
        self.assertEqual(circular.line_ids.old_price, before)
        with self.assertRaises(UserError):
            circular.line_ids.write({'price': 1})

    def test_incentive(self):
        self._cash(1000)
        self._cash(500, solicited=False)
        incentive = self.as_user(self.env['nffcd.donation.incentive'], self.hq).create({
            'company_id': self.company.id, 'date_from': self.month})
        incentive.action_compute()
        self.assertEqual((incentive.base, incentive.amount), (1000.0, 50.0))
        self.assertAlmostEqual(sum(incentive.line_ids.mapped('amount')), 50.0)
        with self.assertRaises(UserError):
            incentive.action_send()           # quarter statements not approved
        for offset in range(3):
            month = self.month + relativedelta(months=offset)
            statement = self.env['nffcd.donation.statement'].sudo().search([
                ('company_id', '=', self.company.id), ('month', '=', month)]) or self.env[
                'nffcd.donation.statement'].sudo().create({'company_id': self.company.id, 'month': month})
            statement.sudo().write({'state': 'approved'})
        self.env.invalidate_all()
        incentive.action_send()
        with self.assertRaises(UserError):
            incentive.action_approve()        # finance only
        self.as_user(incentive, self.finance).action_approve()
        self.assertEqual((incentive.state, incentive.approved_by_id), ('approved', self.finance))

    def test_dashboard_and_reminder(self):
        self._cash()
        self._cash(400, solicited=False)
        self._statement()
        self.env.flush_all()
        board = self.as_user(self.env['nffcd.rd.dashboard'], self.rd).create({'month': self.month})
        self.assertEqual((board.cash, board.automatic, board.total), (1000.0, 400.0, 1000.0))
        self.assertIn(self.company, board.statement_ids.company_id)
        self.assertGreaterEqual(board.late, 1)
        for card in ('total', 'automatic', 'late', 'pending', 'diffs', 'notes', 'to_review'):
            action = board.with_context(card=card).action_open_card()
            self.env[action['res_model']].search_count(action['domain'])
        board.action_next()
        self.assertEqual(board.month, date(2019, 2, 1))
        with self.assertRaises(UserError):
            board.action_prepare()
        self.env['res.company']._nffcd_cron_statement_reminder()
        last = fields.Date.today().replace(day=1) - relativedelta(months=1)
        self.assertTrue(self.env['nffcd.donation.statement'].search_count([
            ('company_id', '=', self.company.id), ('month', '=', last)]))

    def test_wizard_for_resource_dev_user(self):
        self._cash()
        wizard = self.as_user(self.env['nffcd.fundraising.report'], self.rd).create({
            'date_from': self.month, 'date_to': date(2019, 3, 31), 'layout': 'institution',
            'company_id': self.company.id, 'company_ids': [(6, 0, self.company.ids)]})
        self.assertEqual(wizard._nffcd_statement()['totals']['cash'], 1000.0)
        self.assertEqual(wizard.solicited_total, 1000.0)
        with self.assertRaises(UserError):
            wizard._nffcd_statement_amounts(self.other, self.month, date(2019, 3, 31))
