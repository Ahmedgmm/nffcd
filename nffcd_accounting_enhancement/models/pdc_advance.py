"""«شيك سلفة» on the PDC screen (Ahmed 2026-12-22: an advance cheque is never an internal transfer).

Register: Dr advance account (delegate) / Cr cheques payable; clearance: Dr cheques payable / Cr bank.
The delegate then settles from the same screen: supplier bills (Dr supplier / Cr advance, reconciled with the
bill) and the rest paid back to the bank (Dr bank / Cr advance), until the balance is 0.
"""
from datetime import timedelta

from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError

from .vouchers import amount_words_ar

SETTLE_DAYS = 30


class ResCompany(models.Model):
    _inherit = 'res.company'

    nffcd_advance_account_id = fields.Many2one('account.account', string='حساب السلف المؤقتة')


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    @api.depends('journal_id', 'partner_id', 'partner_type', 'cash_is_internal_transfer',
                 'nffcd_sister_role', 'company_id', 'pdc_id')
    def _compute_destination_account_id(self):
        super()._compute_destination_account_id()
        for payment in self.filtered('pdc_id.nffcd_is_advance'):
            payment.destination_account_id = payment.pdc_id.nffcd_advance_account_id


class AccountPDC(models.Model):
    _inherit = 'account.pdc'

    nffcd_is_advance = fields.Boolean(string='شيك سلفة', copy=True,
                                      help='الشيك باسم مندوب الصرف: يشتري بيه، ويسوّيه بالفواتير، ويرجّع الباقي.')
    nffcd_advance_account_id = fields.Many2one(
        'account.account', string='حساب السلف', check_company=True,
        default=lambda self: self.env.company.nffcd_advance_account_id)
    nffcd_advance_line_ids = fields.One2many('nffcd.pdc.advance.line', 'pdc_id', string='تسوية السلفة', copy=False)
    nffcd_advance_balance = fields.Monetary(string='الباقي مع المندوب', compute='_compute_nffcd_advance_balance',
                                            store=True)
    nffcd_advance_settled = fields.Boolean(string='السلفة اتسوّت', compute='_compute_nffcd_advance_balance', store=True)

    @api.depends('nffcd_is_advance', 'state', 'amount', 'nffcd_advance_line_ids.amount', 'nffcd_advance_line_ids.undone')
    def _compute_nffcd_advance_balance(self):
        for pdc in self:
            cleared = pdc.nffcd_is_advance and pdc.state == 'done'
            spent = sum(pdc.nffcd_advance_line_ids.filtered(lambda l: not l.undone).mapped('amount'))
            pdc.nffcd_advance_balance = pdc.currency_id.round(pdc.amount - spent) if cleared else 0.0
            pdc.nffcd_advance_settled = bool(cleared and pdc.currency_id.is_zero(pdc.nffcd_advance_balance))

    @api.onchange('nffcd_is_advance')
    def _onchange_nffcd_is_advance(self):
        if self.nffcd_is_advance:
            self.payment_type = 'outbound'
            self.invoice_ids = [Command.clear()]
            self.nffcd_advance_account_id = self.nffcd_advance_account_id or self.company_id.nffcd_advance_account_id

    def write(self, vals):
        if {'nffcd_is_advance', 'nffcd_advance_account_id'} & vals.keys() and any(p.state != 'draft' for p in self):
            raise UserError(_('المشكلة: الشيك اتسجل وبياناته مقفولة.\nالحل: الغي الشيك وارجعه مسودة لو محتاج تغيّره.'))
        return super().write(vals)

    # ------------------------------------------------------------------ gm_pdc hooks
    def _pdc_extra_payment_vals(self):
        vals = super()._pdc_extra_payment_vals()
        return dict(vals, pdc_id=self.id) if self.nffcd_is_advance else vals

    def _pdc_move_date(self, target_state):
        if self.nffcd_is_advance and target_state == 'done' and self.collect_date:
            return self.collect_date
        return super()._pdc_move_date(target_state)

    def _pdc_done_from(self):
        # we issued the cheque: nothing to deposit, it is simply cashed at the bank
        return ('registered', 'deposited') if self.nffcd_is_advance else super()._pdc_done_from()

    def action_register(self):
        self.ensure_one()
        if self.nffcd_is_advance:
            journal = self.journal_id
            if self.payment_type != 'outbound' or self.invoice_ids:
                raise UserError(_('المشكلة: شيك السلفة لازم يكون «شيك صادر» ومن غير فواتير.\n'
                                  'الحل: اختار «شيك صادر»؛ الفواتير بتتسوّى بعد الصرف من «دفع فاتورة من السلفة».'))
            if self.currency_id != self.company_id.currency_id:
                raise UserError(_('المشكلة: السلفة لازم تكون بعملة المؤسسة.\nالحل: غيّر العملة.'))
            if not (self.ref or '').strip():
                raise UserError(_('المشكلة: ناقص رقم الشيك.\nالحل: اكتب رقم الشيك المطبوع عليه.'))
            if not self.nffcd_advance_account_id:
                raise UserError(_('المشكلة: حساب السلف المؤقتة مش متحدد للمؤسسة.\n'
                                  'الحل: مدير الحسابات يحدده مرة واحدة من الإعدادات ← المحاسبة ← «حساب السلف المؤقتة».'))
            if not (journal.pdc_registered_active and journal.pdc_done_active):
                raise UserError(_('المشكلة: البنك «%s» لسه متجهّزش للشيكات.\n'
                                  'الحل: مدير الحسابات يفتح دفتر البنك ← «إعدادات الشيكات الآجلة» ويفعّل '
                                  'مرحلة التسجيل ومرحلة الصرف ويحدد حساباتهم.', journal.name))
        return super().action_register()

    def action_done(self):
        for pdc in self.filtered('nffcd_is_advance'):
            if pdc.collect_date and pdc.date and pdc.collect_date < pdc.date:
                raise UserError(_('المشكلة: تاريخ الصرف قبل تاريخ الشيك.\nالحل: راجع «تاريخ الصرف من البنك».'))
        res = super().action_done()
        for pdc in self.filtered(lambda p: p.nffcd_is_advance and p.state == 'done'):
            pdc.activity_schedule('mail.mail_activity_data_todo', user_id=self.env.uid,
                                  date_deadline=pdc.done_date + timedelta(days=SETTLE_DAYS),
                                  summary=_('سوّ السلفة المؤقتة ورجّع الباقي للبنك'))
        return res

    # ------------------------------------------------------------------ settlement
    def _nffcd_open_settlement(self, kind, name):
        self.ensure_one()
        self._nffcd_check_settle()
        return {'type': 'ir.actions.act_window', 'name': name, 'res_model': 'nffcd.pdc.advance.wizard',
                'view_mode': 'form', 'target': 'new', 'context': {'default_pdc_id': self.id, 'default_kind': kind}}

    def _nffcd_check_settle(self):
        if not self.nffcd_is_advance or self.state != 'done':
            raise UserError(_('المشكلة: الشيك لسه متصرفش من البنك.\nالحل: دوس «تأكيد الصرف» الأول.'))
        if self.nffcd_advance_settled:
            raise UserError(_('المشكلة: السلفة اتسوّت بالكامل، مفيش باقي.\nالحل: اطبع «بيان تسوية السلفة».'))

    def action_nffcd_pay_bill(self):
        return self._nffcd_open_settlement('bill', _('دفع فاتورة من السلفة'))

    def action_nffcd_return_rest(self):
        return self._nffcd_open_settlement('return', _('رد الباقي للبنك'))

    def action_nffcd_print_voucher(self):
        self.ensure_one()
        return self.env.ref('nffcd_accounting_enhancement.action_report_bank_voucher').report_action(self.payment_id)

    def _nffcd_settle(self, kind, amount, date, bill=None, ref=False):
        """One settlement step = one posted entry + one line on the cheque."""
        self.ensure_one()
        # two people settling at once must not both pass the balance check
        self.env.cr.execute('UPDATE account_pdc SET write_date = write_date WHERE id = %s', [self.id])
        self.invalidate_recordset(['nffcd_advance_balance', 'nffcd_advance_settled'])
        self._nffcd_check_settle()
        currency = self.currency_id
        if currency.compare_amounts(amount, 0) <= 0:
            raise UserError(_('المشكلة: المبلغ لازم يكون أكبر من صفر.\nالحل: اكتب المبلغ.'))
        if currency.compare_amounts(amount, self.nffcd_advance_balance) > 0:
            raise UserError(_('المشكلة: المبلغ أكبر من الباقي مع المندوب (%s).\n'
                              'الحل: ادفع من السلفة الباقي بس، والفرق يتدفع للمورد من البنك.', self.nffcd_advance_balance))
        if date < (self.done_date or self.date):
            raise UserError(_('المشكلة: التاريخ قبل صرف الشيك (%s).\nالحل: راجع التاريخ.', self.done_date))
        if kind == 'bill':
            payable = bill.line_ids.filtered(lambda l: l.account_id.account_type == 'liability_payable' and not l.reconciled)
            if (bill.move_type != 'in_invoice' or bill.state != 'posted' or bill.company_id != self.company_id
                    or bill.currency_id != currency or not payable):
                raise UserError(_('المشكلة: الفاتورة دي مش مستحقة أو مش لنفس المؤسسة.\nالحل: اختار فاتورة مورد مؤكدة ولسه متدفعتش.'))
            if currency.compare_amounts(amount, bill.amount_residual) > 0:
                raise UserError(_('المشكلة: المبلغ أكبر من المستحق للمورد (%s).\nالحل: اكتب المستحق بس.', bill.amount_residual))
            debit_account, partner = payable[:1].account_id, bill.commercial_partner_id
            label = _('سداد %(b)s من سلفة شيك %(c)s', b=bill.ref or bill.name, c=self.ref)
        else:
            debit_account, partner = self.journal_id.default_account_id, self.partner_id
            label = _('رد باقي سلفة شيك %(c)s - قسيمة %(s)s', c=self.ref, s=ref or '-')
        move = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': self.journal_id.id, 'date': date, 'ref': label,
            'line_ids': [
                Command.create({'name': label, 'account_id': debit_account.id, 'partner_id': partner.id, 'debit': amount}),
                Command.create({'name': label, 'account_id': self.nffcd_advance_account_id.id,
                                'partner_id': self.partner_id.id, 'credit': amount})],
        })
        move.action_post()
        if move.state != 'posted':
            raise UserError(_('المشكلة: القيد محتاج اعتماد قبل التسجيل.\nالحل: كلّم مدير الحسابات.'))
        if kind == 'bill':
            (payable.filtered(lambda l: l.account_id == debit_account)
             | move.line_ids.filtered(lambda l: l.account_id == debit_account)).reconcile()
        self.sudo().move_ids = [Command.link(move.id)]
        line = self.env['nffcd.pdc.advance.line'].create({
            'pdc_id': self.id, 'kind': kind, 'date': date, 'amount': amount, 'move_id': move.id,
            'bill_id': bill.id if bill else False, 'ref': ref or (bill.ref or bill.name if bill else False)})
        if self.nffcd_advance_settled:  # the 30-day reminder is over
            self.sudo().activity_unlink(['mail.mail_activity_data_todo'])
        return line

    def _nffcd_settlement_values(self):
        """Same keys as account.cash.fund: both print «بيان تسوية السلفة»."""
        self.ensure_one()
        currency, rows = self.currency_id, []
        lines = self.nffcd_advance_line_ids.filtered(lambda l: not l.undone).sorted(lambda l: (l.date, l.id))
        seen = self.env['account.move']
        for line in lines.filtered(lambda l: l.kind == 'bill'):
            bill = line.bill_id
            tax = 0.0
            if bill not in seen:  # a bill paid in two parts shows its withheld tax once
                tax = abs(sum(bill.line_ids.filtered(lambda l: l.tax_line_id.nffcd_withholding).mapped('amount_currency')))
                seen |= bill
            rows.append({'name': bill.partner_id.name, 'ref': bill.ref or bill.name,
                         'gross': line.amount + tax, 'tax': tax, 'net': line.amount})
        net = sum(r['net'] for r in rows)
        returned = sum(lines.filtered(lambda l: l.kind == 'return').mapped('amount'))
        return {
            'title': _('شيك %(c)s - %(p)s', c=self.ref, p=self.partner_id.name), 'received': self, 'rows': rows,
            'advance': self.amount, 'gross': sum(r['gross'] for r in rows), 'tax': sum(r['tax'] for r in rows), 'net': net,
            'remainder': currency.round(self.amount - net), 'returned': returned,
            'open': currency.round(self.amount - net - returned) or 0.0,
            'advance_words': amount_words_ar(self.amount, currency),
            'remainder_words': amount_words_ar(self.amount - net, currency),
        }


class PdcAdvanceLine(models.Model):
    _name = 'nffcd.pdc.advance.line'
    _description = 'سطر تسوية سلفة'
    _order = 'date, id'
    _check_company_auto = True

    pdc_id = fields.Many2one('account.pdc', string='الشيك', required=True, ondelete='restrict', index=True, readonly=True)
    company_id = fields.Many2one(related='pdc_id.company_id', store=True)
    currency_id = fields.Many2one(related='pdc_id.currency_id')
    name = fields.Char(related='move_id.name', string='رقم الإيصال')
    kind = fields.Selection([('bill', 'فاتورة مورد'), ('return', 'رد للبنك')], string='النوع', required=True, readonly=True)
    date = fields.Date(string='التاريخ', required=True, readonly=True)
    bill_id = fields.Many2one('account.move', string='الفاتورة', readonly=True, check_company=True)
    partner_id = fields.Many2one(related='bill_id.partner_id', string='المورد')
    ref = fields.Char(string='رقم الفاتورة / القسيمة', readonly=True)
    amount = fields.Monetary(string='المبلغ', required=True, readonly=True)
    move_id = fields.Many2one('account.move', string='القيد', required=True, readonly=True, check_company=True)
    undone = fields.Boolean(string='اتلغى', compute='_compute_undone', store=True)

    @api.depends('move_id.state', 'move_id.reversal_move_ids.state')
    def _compute_undone(self):
        for line in self:
            line.undone = line.move_id.state != 'posted' or 'posted' in line.move_id.reversal_move_ids.mapped('state')

    def _nffcd_voucher_values(self):
        """For «إيصال صرف نقدية» signed by the supplier."""
        self.ensure_one()
        return {'receiver': self.partner_id.name or '', 'words': amount_words_ar(self.amount, self.currency_id),
                'statement': self.move_id.ref or '',
                'source': _('سلفة شيك %(c)s - %(p)s', c=self.pdc_id.ref, p=self.pdc_id.partner_id.name)}

    def action_print_receipt(self):
        return self.env.ref('nffcd_accounting_enhancement.action_report_pdc_receipt').report_action(self)

    def action_undo(self):
        """Wrong bill or amount: reverse the entry; the bill and the advance balance reopen."""
        for line in self.filtered(lambda l: not l.undone):
            line.move_id.line_ids.remove_move_reconcile()
            line.move_id._reverse_moves([{'date': line.date, 'ref': _('إلغاء: %s', line.move_id.ref)}], cancel=True)
        return True


class PdcAdvanceWizard(models.TransientModel):
    _name = 'nffcd.pdc.advance.wizard'
    _description = 'تسوية سلفة'

    pdc_id = fields.Many2one('account.pdc', required=True, readonly=True)
    kind = fields.Selection([('bill', 'فاتورة'), ('return', 'رد')], required=True, readonly=True)
    company_id = fields.Many2one(related='pdc_id.company_id')
    currency_id = fields.Many2one(related='pdc_id.currency_id')
    balance = fields.Monetary(related='pdc_id.nffcd_advance_balance', string='الباقي مع المندوب')
    bill_id = fields.Many2one('account.move', string='فاتورة المورد')
    amount = fields.Monetary(string='المبلغ', compute='_compute_amount', store=True, readonly=False)
    date = fields.Date(string='التاريخ', compute='_compute_date', store=True, readonly=False, precompute=True, required=True)
    ref = fields.Char(string='رقم قسيمة الإيداع')

    @api.depends('pdc_id', 'kind', 'bill_id')
    def _compute_amount(self):
        for wiz in self:
            balance = wiz.pdc_id.nffcd_advance_balance
            wiz.amount = balance if wiz.kind == 'return' else min(wiz.bill_id.amount_residual, balance)

    @api.depends('bill_id')
    def _compute_date(self):
        for wiz in self:
            wiz.date = wiz.bill_id.invoice_date or fields.Date.context_today(wiz)

    def action_confirm(self):
        self.ensure_one()
        if self.kind == 'bill' and not self.bill_id:
            raise UserError(_('المشكلة: مخترتش الفاتورة.\nالحل: اختار فاتورة المورد.'))
        if self.kind == 'return' and not (self.ref or '').strip():
            raise UserError(_('المشكلة: ناقص رقم قسيمة الإيداع.\nالحل: اكتب الرقم المطبوع على إيصال البنك.'))
        self.pdc_id._nffcd_settle(self.kind, self.amount, self.date, bill=self.bill_id, ref=self.ref)
        return {'type': 'ir.actions.act_window_close'}


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    nffcd_advance_account_id = fields.Many2one(related='company_id.nffcd_advance_account_id', readonly=False)
