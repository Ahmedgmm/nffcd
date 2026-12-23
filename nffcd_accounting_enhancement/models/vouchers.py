"""P1-2 printouts: «إذن صرف بنك» (payment) and «بيان تسوية السلفة» (classification).

C1: the two cheque signers are set once on the bank / safe journal.
"""
from num2words import num2words

from odoo import fields, models

PAID_STATES = ('in_process', 'paid')


def amount_words_ar(amount, currency):
    """'فقط تسعة آلاف وخمسمائة جنيهاً و15 قرشاً لا غير' style text."""
    amount = currency.round(abs(amount or 0.0))
    pounds = int(amount)
    piasters = int(round((amount - pounds) * 100))
    text = 'فقط %s جنيهاً' % num2words(pounds, lang='ar') if pounds else 'فقط'
    if piasters:
        text += ' و%s قرشاً' % num2words(piasters, lang='ar')
    return text + ' لا غير'


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    nffcd_signer1 = fields.Char(string='التوقيع الأول',
        help='اسم وصفة صاحب التوقيع الأول على الشيكات (مثال: رئيس مجلس الأمناء).')
    nffcd_signer2 = fields.Char(string='التوقيع الثاني',
        help='اسم وصفة صاحب التوقيع الثاني على الشيكات (مثال: أمين الصندوق).')


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    def _nffcd_voucher_values(self):
        """Values for «إذن صرف بنك»."""
        self.ensure_one()
        currency = self.currency_id
        lines = []
        for line in self.move_id.line_ids:
            if not currency.is_zero(line.balance):
                lines.append({'account': line.account_id.name, 'code': line.account_id.code,
                              'debit': line.debit, 'credit': line.credit})
        if not lines:
            lines = [
                {'account': self.destination_account_id.name, 'code': self.destination_account_id.code, 'debit': self.amount, 'credit': 0.0},
                {'account': self.journal_id.default_account_id.name, 'code': self.journal_id.default_account_id.code, 'debit': 0.0, 'credit': self.amount},
            ]
        receiver = self.partner_id.name or self.cash_destination_fund_id.name or ''
        bank_account = self.journal_id.bank_account_id
        return {
            'receiver': receiver,
            'statement': self.memo or self.cash_destination_fund_id.name or '',
            'lines': [l for l in lines if l['debit']] + [l for l in lines if l['credit']],
            'words': amount_words_ar(self.amount, currency),
            'cheque': self.pdc_id.ref or (self['check_number'] if 'check_number' in self._fields else False) or '',
            'bank': bank_account.bank_name or self.journal_id.name,
            'bank_account': bank_account.account_number or '',
            'signer1': self.journal_id.nffcd_signer1 or '',
            'signer2': self.journal_id.nffcd_signer2 or '',
        }


class AccountCashFund(models.Model):
    _inherit = 'account.cash.fund'

    def _nffcd_settlement_values(self):
        """Values for «بيان تسوية السلفة» (customer example: 9,500 → bills 9,513.30,
        tax 83.45, net 9,429.85, remainder 70.15)."""
        self.ensure_one()
        Payment = self.env['account.payment']
        base = [('cash_fund_id', '=', self.id), ('state', 'in', PAID_STATES)]
        received = Payment.search(base + [('payment_type', '=', 'inbound')], order='date, id')
        spent = Payment.search(base + [('payment_type', '=', 'outbound'),
                                       ('cash_is_internal_transfer', '=', False)], order='date, id')
        returned = Payment.search(base + [('payment_type', '=', 'outbound'),
                                          ('cash_is_internal_transfer', '=', True)], order='date, id')
        rows, seen = [], set()
        for payment in spent:
            bills = payment.reconciled_bill_ids.filtered(lambda b: b.id not in seen)
            seen.update(bills.ids)
            for bill in bills:
                tax = -sum(bill.line_ids.filtered(
                    lambda l: l.tax_line_id.nffcd_withholding).mapped('amount_currency'))
                tax = abs(tax)
                rows.append({'name': bill.partner_id.name, 'ref': bill.ref or bill.name,
                             'gross': bill.amount_total + tax, 'tax': tax, 'net': bill.amount_total})
            if not bills:
                rows.append({'name': payment.partner_id.name or payment.memo or '', 'ref': payment.name,
                             'gross': payment.amount, 'tax': 0.0, 'net': payment.amount})
        advance = sum(received.mapped('amount'))
        net = sum(r['net'] for r in rows)
        currency = self.currency_id
        return {
            'received': received, 'rows': rows, 'advance': advance,
            'gross': sum(r['gross'] for r in rows), 'tax': sum(r['tax'] for r in rows), 'net': net,
            'remainder': currency.round(advance - net),
            'returned': sum(returned.mapped('amount')),
            'open': currency.round(advance - net - sum(returned.mapped('amount'))),
            'advance_words': amount_words_ar(advance, currency),
            'remainder_words': amount_words_ar(advance - net, currency),
        }
