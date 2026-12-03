"""Donations «التبرعات» (LLD finance D6, Ahmed 2026-11-30).

Same payment screen, one more choice «استلام تبرع»:
- money from a donor into a bank/safe: unrestricted → Cr 435 تبرعات (income now);
  restricted to a program → Cr 2121 إيرادات منح مؤجلة.
- a donor pays a vendor bill (in-kind / donor-paid PO): button «سداد من تبرع» on the bill
  → payment on the company's «التبرعات العينية» journal: Dr vendor / Cr 2121 (partner = donor).
- restricted money is moved to income when used: «تحويل للإيراد» → Dr 2121 / Cr 434 (partial allowed).
Approvals: the normal payment approval (Authority); nothing extra.
"""
from odoo import api, Command, fields, models, _
from odoo.exceptions import UserError

from .vouchers import amount_words_ar
from odoo.tools import format_amount

DEFERRED_CODE = '2121'      # إيرادات منح مؤجلة
UNRESTRICTED_CODE = '435'   # تبرعات
RELEASE_CODE = '434'        # تبرعات / منح
JOURNAL_CODE = 'DON'


def _program_domain(self):
    plan = self.env.ref('nffcd_accounting_enhancement.analytic_plan_programs', raise_if_not_found=False)
    return [('plan_id', '=', plan.id if plan else False)]


class ResCompany(models.Model):
    _inherit = 'res.company'

    def _nffcd_donation_account(self, code):
        self.ensure_one()
        account = self.env['account.account'].sudo().with_company(self).search([
            ('code', '=', code), ('company_ids', 'in', self.id)], limit=1)
        if not account:
            raise UserError(_(
                "المشكلة: الحساب %(code)s غير موجود في دليل حسابات %(company)s.\n"
                "الحل: المحاسبة ← دليل الحسابات: شارك الحساب %(code)s مع الشركة.",
                code=code, company=self.display_name))
        return account

    def _nffcd_donation_journal(self):
        """The company's «التبرعات العينية» journal (created on first use).

        A bank-type journal whose account is 2121, so a donor-paid bill uses the
        standard payment flow: Dr vendor / Cr 2121."""
        self.ensure_one()
        Journal = self.env['account.journal'].sudo()
        journal = Journal.search([('company_id', '=', self.id), ('nffcd_donation_journal', '=', True)], limit=1)
        if journal:
            return journal
        account = self._nffcd_donation_account(DEFERRED_CODE)
        code, n = JOURNAL_CODE, 1
        while Journal.with_context(active_test=False).search_count([('company_id', '=', self.id), ('code', '=', code)]):
            n += 1
            code = '%s%s' % (JOURNAL_CODE, n)
        journal = Journal.with_company(self).create({
            'name': 'التبرعات العينية', 'code': code, 'type': 'bank', 'company_id': self.id,
            'default_account_id': account.id, 'nffcd_donation_journal': True,
            'show_on_dashboard': False, 'sequence': 90,
        })
        journal.with_context(lang='ar_001').name = 'التبرعات العينية'
        (journal.inbound_payment_method_line_ids | journal.outbound_payment_method_line_ids).write(
            {'payment_account_id': account.id})
        return journal


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    nffcd_donation_journal = fields.Boolean(string='يومية التبرعات العينية', copy=False, readonly=True)


class AccountMove(models.Model):
    _inherit = 'account.move'

    nffcd_donation_payment_id = fields.Many2one(
        'account.payment', string='التبرع', copy=False, readonly=True, index='btree_not_null', check_company=True,
        help='قيد «تحويل للإيراد» لهذا التبرع.')
    nffcd_donation_can_pay = fields.Boolean(compute='_compute_nffcd_donation_can_pay')

    @api.depends('move_type', 'state', 'payment_state')
    def _compute_nffcd_donation_can_pay(self):
        for move in self:
            move.nffcd_donation_can_pay = (move.move_type == 'in_invoice' and move.state == 'posted'
                                           and move.payment_state in ('not_paid', 'partial'))

    def action_nffcd_donation_pay_bill(self):
        self.ensure_one()
        if not self.nffcd_donation_can_pay:
            raise UserError(_(
                "المشكلة: «سداد من تبرع» لفواتير الموردين المرحلة غير المسددة فقط.\n"
                "الحل: رحّل الفاتورة أولاً."))
        return {
            'type': 'ir.actions.act_window', 'res_model': 'nffcd.donation.bill', 'view_mode': 'form',
            'target': 'new', 'name': _('سداد من تبرع'),
            'context': {'default_bill_id': self.id},
        }


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    cash_operation = fields.Selection(selection_add=[('donation', 'استلام تبرع')])
    nffcd_donation_type = fields.Selection(
        [('receive', 'تبرع نقدي'), ('bill', 'سداد فاتورة من تبرع')], string='نوع التبرع',
        copy=False, index=True, tracking=True)
    nffcd_donor_id = fields.Many2one('res.partner', string='المتبرع', copy=False, tracking=True,
                                     check_company=True, index='btree_not_null')
    nffcd_donation_restricted = fields.Boolean(
        string='مقيد ببرنامج', copy=False, tracking=True,
        help='مقيد: يُسجل في «إيرادات منح مؤجلة» ويتحول للإيراد عند الصرف. غير مقيد: إيراد مباشرة.')
    nffcd_program_id = fields.Many2one(
        'account.analytic.account', string='البرنامج', copy=False, tracking=True, check_company=True,
        domain=_program_domain)
    # P1-2 C2 (donations bylaw art. 6, 13, 14)
    nffcd_sharia_class = fields.Selection(
        [('sadaqa', 'صدقات'), ('zakat', 'زكاة'), ('waqf', 'وقف'), ('wasiya', 'وصية'),
         ('hiba', 'هبة'), ('kafala', 'كفالة')], string='التصنيف الشرعي', default='sadaqa',
        copy=False, tracking=True,
        help='يُصرف كل تبرع في أوجه استحقاقه الشرعي. الوقف والوصية والهبة والكفالة تراجعها الشئون القانونية.')
    nffcd_donor_anonymous = fields.Boolean(
        string='لا يرغب في ذكر اسمه', copy=False, tracking=True,
        help='يُسجل المتبرع في السجل، لكن الإيصال والتقارير المطبوعة تكتب «فاعل خير».')
    nffcd_donation_release_ids = fields.One2many('account.move', 'nffcd_donation_payment_id',
                                                 string='قيود التحويل للإيراد')
    nffcd_donation_released = fields.Monetary(string='حُوِّل للإيراد', compute='_compute_nffcd_donation_released')
    nffcd_donation_remaining = fields.Monetary(string='المتبقي للتحويل', compute='_compute_nffcd_donation_released')
    nffcd_donation_deferred = fields.Boolean(compute='_compute_nffcd_donation_released')

    @api.depends('nffcd_donation_type', 'nffcd_donation_restricted', 'amount', 'state',
                 'nffcd_donation_release_ids.state', 'nffcd_donation_release_ids.amount_total')
    def _compute_nffcd_donation_released(self):
        for payment in self:
            deferred = payment.nffcd_donation_type == 'bill' or (
                payment.nffcd_donation_type == 'receive' and payment.nffcd_donation_restricted)
            released = sum(payment.nffcd_donation_release_ids.filtered(
                lambda m: m.state != 'cancel').mapped('amount_total')) if deferred else 0.0
            payment.nffcd_donation_deferred = deferred
            payment.nffcd_donation_released = released
            payment.nffcd_donation_remaining = (payment.amount - released) if deferred else 0.0

    # -- operation switch ------------------------------------------------
    @api.depends('payment_type', 'cash_is_internal_transfer', 'nffcd_sister_role', 'nffcd_donation_type')
    def _compute_cash_operation(self):
        super()._compute_cash_operation()
        for payment in self.filtered(lambda p: p.nffcd_donation_type == 'receive'):
            payment.cash_operation = 'donation'

    def _inverse_cash_operation(self):
        donation = self.filtered(lambda p: p.cash_operation == 'donation')
        for payment in donation:
            payment.cash_is_internal_transfer = False
            payment.nffcd_sister_role = False
            payment.payment_type = 'inbound'
            payment.partner_type = 'customer'
            payment.nffcd_donation_type = 'receive'
        others = self - donation
        others.filtered(lambda p: p.nffcd_donation_type == 'receive').nffcd_donation_type = False
        super(AccountPayment, others)._inverse_cash_operation()

    @api.onchange('nffcd_donor_id')
    def _onchange_nffcd_donor(self):
        if self.nffcd_donation_type == 'receive':
            self.partner_id = self.nffcd_donor_id

    @api.onchange('cash_operation')
    def _onchange_cash_operation(self):
        super()._onchange_cash_operation()
        if self.cash_operation == 'donation':
            self.partner_id = self.nffcd_donor_id
        elif self.nffcd_donation_type != 'bill':
            self.nffcd_donor_id = False
            self.nffcd_donation_restricted = False

    @api.depends('journal_id', 'partner_id', 'partner_type', 'cash_is_internal_transfer',
                 'nffcd_sister_role', 'company_id', 'nffcd_donation_type', 'nffcd_donation_restricted')
    def _compute_destination_account_id(self):
        super()._compute_destination_account_id()
        for payment in self.filtered(lambda p: p.nffcd_donation_type == 'receive' and p.company_id):
            code = DEFERRED_CODE if payment.nffcd_donation_restricted else UNRESTRICTED_CODE
            payment.destination_account_id = payment.company_id._nffcd_donation_account(code)

    @api.depends('payment_method_line_id', 'journal_id', 'nffcd_sister_role', 'nffcd_donation_type')
    def _compute_outstanding_account_id(self):
        super()._compute_outstanding_account_id()
        for payment in self:
            if payment.journal_id.nffcd_donation_journal or (
                    payment.nffcd_donation_type and not payment.outstanding_account_id):
                payment.outstanding_account_id = payment.journal_id.default_account_id

    def _get_outstanding_account(self, payment_type):
        if self.journal_id.nffcd_donation_journal:
            return self.journal_id.default_account_id
        return super()._get_outstanding_account(payment_type)

    def _prepare_move_line_default_vals(self, write_off_line_vals=None, force_balance=None):
        vals = super()._prepare_move_line_default_vals(write_off_line_vals, force_balance)
        if not self.nffcd_donation_type:
            return vals
        program = {str(self.nffcd_program_id.id): 100} if self.nffcd_program_id else False
        for line in vals:
            if self.nffcd_donation_type == 'receive' and line.get('account_id') == self.destination_account_id.id:
                if program:
                    line['analytic_distribution'] = program
            elif self.nffcd_donation_type == 'bill' and line.get('account_id') == self.outstanding_account_id.id:
                # 2121 is owed to the donor, not the vendor.
                line['partner_id'] = self.nffcd_donor_id.commercial_partner_id.id
                if program:
                    line['analytic_distribution'] = program
        return vals

    def _get_trigger_fields_to_synchronize(self):
        return super()._get_trigger_fields_to_synchronize() + (
            'nffcd_donation_type', 'nffcd_donor_id', 'nffcd_donation_restricted', 'nffcd_program_id')

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        return {**values, 'nffcd_donation_type': self.nffcd_donation_type,
                'nffcd_donor_id': self.nffcd_donor_id.id,
                'nffcd_donation_restricted': self.nffcd_donation_restricted,
                'nffcd_program_id': self.nffcd_program_id.id}

    # -- checks ----------------------------------------------------------
    def _nffcd_donation_validate(self):
        for payment in self:
            if payment.journal_id.nffcd_donation_journal and payment.nffcd_donation_type != 'bill':
                raise UserError(_(
                    "المشكلة: يومية «التبرعات العينية» لسداد فاتورة مورد من تبرع فقط.\n"
                    "الحل: افتح فاتورة المورد واضغط «سداد من تبرع»، أو اختر بنكاً أو خزينة."))
            if payment.nffcd_donation_type == 'receive':
                if not payment.nffcd_donor_id:
                    raise UserError(_("المشكلة: لم يُحدد المتبرع.\nالحل: اختر «المتبرع» ثم أعد التأكيد."))
                if payment.journal_id.type not in ('bank', 'cash') or payment.journal_id.nffcd_donation_journal:
                    raise UserError(_(
                        "المشكلة: التبرع النقدي يُستلم في بنك أو خزينة.\n"
                        "الحل: اختر البنك أو الخزينة التي استلمت المبلغ."))
                if payment.nffcd_donation_restricted and not payment.nffcd_program_id:
                    raise UserError(_(
                        "المشكلة: التبرع المقيد بدون برنامج.\n"
                        "الحل: اختر «البرنامج» أو ألغِ علامة «مقيد ببرنامج»."))
                cap = payment.company_id.nffcd_cash_donation_cap
                if cap and payment.journal_id.type == 'cash' and payment.currency_id.compare_amounts(
                        payment.amount, cap) > 0:
                    raise UserError(_(
                        "المشكلة: التبرع النقدي أكبر من الحد القانوني لاستلام النقدية (%(cap)s).\n"
                        "الحل: استلم المبلغ بشيك أو تحويل بنكي أو دفع إلكتروني، واختر البنك بدل الخزينة.",
                        cap=payment.currency_id.format(cap)))
                if payment.partner_id != payment.nffcd_donor_id:
                    payment.partner_id = payment.nffcd_donor_id
            elif payment.nffcd_donation_type == 'bill':
                if not payment.nffcd_donor_id:
                    raise UserError(_("المشكلة: لم يُحدد المتبرع.\nالحل: اختر «المتبرع» ثم أعد التأكيد."))
                if not payment.journal_id.nffcd_donation_journal or payment.payment_type != 'outbound':
                    raise UserError(_(
                        "المشكلة: سداد الفاتورة من تبرع يكون من يومية «التبرعات العينية» فقط.\n"
                        "الحل: أنشئ السداد من زر «سداد من تبرع» على فاتورة المورد."))

    def action_post(self):
        donations = self.filtered(lambda p: p.state == 'draft' and (
            p.nffcd_donation_type or p.journal_id.nffcd_donation_journal))
        donations._nffcd_donation_validate()
        result = super().action_post()
        for payment in donations.filtered(lambda p: p.nffcd_donation_type == 'bill' and p.move_id
                                          and p.move_id.state == 'posted'):
            payment._nffcd_donation_reconcile_bills()
        return result

    def _nffcd_donation_reconcile_bills(self):
        self.ensure_one()
        account = self.destination_account_id
        lines = self.move_id.line_ids.filtered(lambda l: l.account_id == account and not l.reconciled)
        bill_lines = self.invoice_ids.filtered(lambda m: m.state == 'posted').line_ids.filtered(
            lambda l: l.account_id == account and not l.reconciled)
        if lines and bill_lines:
            (lines | bill_lines).reconcile()

    # -- release to income -----------------------------------------------
    def action_nffcd_donation_release(self):
        self.ensure_one()
        if not self.nffcd_donation_deferred or self.state in ('draft', 'canceled') \
                or self.currency_id.compare_amounts(self.nffcd_donation_remaining, 0) <= 0:
            raise UserError(_(
                "المشكلة: لا يوجد مبلغ مؤجل متبقٍ لهذا التبرع.\n"
                "الحل: التحويل للإيراد للتبرعات المقيدة أو العينية المرحلة فقط."))
        return {
            'type': 'ir.actions.act_window', 'res_model': 'nffcd.donation.release', 'view_mode': 'form',
            'target': 'new', 'name': _('تحويل للإيراد'),
            'context': {'default_payment_id': self.id},
        }

    def action_nffcd_donation_open_releases(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'account.move', 'name': _('قيود التحويل للإيراد'),
            'view_mode': 'list,form', 'domain': [('nffcd_donation_payment_id', '=', self.id)],
        }

    def _nffcd_donation_release(self, amount, date=None):
        """Dr 2121 / Cr 434 for part of a deferred donation. Returns the move."""
        self.ensure_one()
        currency = self.company_currency_id
        if currency.compare_amounts(amount, 0) <= 0:
            raise UserError(_("المشكلة: المبلغ يجب أن يكون أكبر من صفر.\nالحل: اكتب المبلغ المصروف من التبرع."))
        if currency.compare_amounts(amount, self.nffcd_donation_remaining) > 0:
            raise UserError(_(
                "المشكلة: المبلغ أكبر من المتبقي للتحويل (%(left)s).\n"
                "الحل: اكتب مبلغاً لا يزيد عن المتبقي.", left=self.nffcd_donation_remaining))
        company = self.company_id
        donor = self.nffcd_donor_id.commercial_partner_id or self.partner_id.commercial_partner_id
        program = {str(self.nffcd_program_id.id): 100} if self.nffcd_program_id else False
        label = _('تحويل تبرع للإيراد — %s', self.name)
        move = self.env['account.move'].with_company(company).create({
            'move_type': 'entry', 'company_id': company.id, 'date': date or fields.Date.context_today(self),
            'journal_id': company._nffcd_support_journal().id, 'ref': label, 'partner_id': donor.id,
            'nffcd_donation_payment_id': self.id,
            'line_ids': [
                Command.create({'name': label, 'account_id': company._nffcd_donation_account(DEFERRED_CODE).id,
                                'partner_id': donor.id, 'debit': amount, 'credit': 0.0}),
                Command.create({'name': label, 'account_id': company._nffcd_donation_account(RELEASE_CODE).id,
                                'partner_id': donor.id, 'debit': 0.0, 'credit': amount,
                                'analytic_distribution': program}),
            ],
        })
        move.action_post()
        self.message_post(body=_('تحويل %(amount)s للإيراد: %(move)s',
                                amount=format_amount(self.env, amount, currency), move=move.display_name))
        return move


class DonationRelease(models.TransientModel):
    _name = 'nffcd.donation.release'
    _description = 'تحويل تبرع للإيراد'

    payment_id = fields.Many2one('account.payment', string='التبرع', required=True, readonly=True)
    currency_id = fields.Many2one(related='payment_id.company_currency_id')
    remaining = fields.Monetary(related='payment_id.nffcd_donation_remaining', string='المتبقي للتحويل')
    amount = fields.Monetary(string='المبلغ المصروف', required=True)
    date = fields.Date(string='التاريخ', required=True, default=fields.Date.context_today)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if res.get('payment_id') and 'amount' in fields_list:
            res['amount'] = self.env['account.payment'].browse(res['payment_id']).nffcd_donation_remaining
        return res

    def action_confirm(self):
        self.ensure_one()
        self.payment_id._nffcd_donation_release(self.amount, self.date)
        return {'type': 'ir.actions.act_window_close'}


class DonationBill(models.TransientModel):
    _name = 'nffcd.donation.bill'
    _description = 'سداد فاتورة من تبرع'

    bill_id = fields.Many2one('account.move', string='الفاتورة', required=True, readonly=True)
    company_id = fields.Many2one(related='bill_id.company_id')
    currency_id = fields.Many2one(related='bill_id.currency_id')
    donor_id = fields.Many2one('res.partner', string='المتبرع', required=True, check_company=True)
    program_id = fields.Many2one('account.analytic.account', string='البرنامج', check_company=True,
                                 domain=_program_domain)
    amount = fields.Monetary(string='المبلغ', required=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if res.get('bill_id') and 'amount' in fields_list:
            res['amount'] = self.env['account.move'].browse(res['bill_id']).amount_residual
        return res

    def action_confirm(self):
        self.ensure_one()
        bill = self.bill_id
        if not bill.nffcd_donation_can_pay:
            raise UserError(_("المشكلة: الفاتورة مسددة أو غير مرحلة.\nالحل: راجع حالة الفاتورة."))
        if bill.currency_id.compare_amounts(self.amount, 0) <= 0 \
                or bill.currency_id.compare_amounts(self.amount, bill.amount_residual) > 0:
            raise UserError(_(
                "المشكلة: المبلغ يجب أن يكون أكبر من صفر ولا يزيد عن المتبقي على الفاتورة (%s).\n"
                "الحل: صحّح المبلغ.", bill.amount_residual))
        journal = bill.company_id._nffcd_donation_journal()
        method = journal.outbound_payment_method_line_ids[:1]
        payment = self.env['account.payment'].with_company(bill.company_id).create({
            'payment_type': 'outbound', 'partner_type': 'supplier',
            'partner_id': bill.commercial_partner_id.id, 'company_id': bill.company_id.id,
            'journal_id': journal.id, 'payment_method_line_id': method.id,
            'amount': self.amount, 'currency_id': bill.currency_id.id,
            'memo': _('سداد %(bill)s من تبرع %(donor)s', bill=bill.name, donor=self.donor_id.name),
            'invoice_ids': [Command.set(bill.ids)],
            'nffcd_donation_type': 'bill', 'nffcd_donor_id': self.donor_id.id,
            'nffcd_program_id': self.program_id.id,
        })
        return {'type': 'ir.actions.act_window', 'res_model': 'account.payment', 'view_mode': 'form',
                'res_id': payment.id}


class ResCompanyDonationCap(models.Model):
    _inherit = 'res.company'

    nffcd_cash_donation_cap = fields.Monetary(
        string='الحد الأقصى للتبرع النقدي', currency_field='currency_id',
        help='أكبر تبرع يُستلم نقداً في الخزينة. صفر = بدون حد.')


class ResConfigSettingsDonationCap(models.TransientModel):
    _inherit = 'res.config.settings'

    nffcd_cash_donation_cap = fields.Monetary(
        related='company_id.nffcd_cash_donation_cap', readonly=False, currency_field='currency_id')


class AccountPaymentDonationReceipt(models.Model):
    _inherit = 'account.payment'

    def _nffcd_donation_receipt_values(self):
        self.ensure_one()
        return {
            'donor': 'فاعل خير' if self.nffcd_donor_anonymous else (self.nffcd_donor_id.name or ''),
            'words': amount_words_ar(self.amount, self.currency_id),
            'method': 'نقداً' if self.journal_id.type == 'cash' else 'بنك / شيك / تحويل',
            'journal': self.journal_id.name,
            'sharia': dict(self._fields['nffcd_sharia_class']._description_selection(self.env)).get(
                self.nffcd_sharia_class, ''),
            'program': self.nffcd_program_id.name if self.nffcd_donation_restricted else 'تبرع عام',
        }
