"""P1-2 C3/C4 — donations bylaw (Ahmed 2026-12-04: apply, % editable, licence warns only).

C3 licence (art. 21): one licence per company in Settings (no., from, to, ceiling); a donation
   outside the dates or above the ceiling shows a yellow warning (never blocks) + a chatter note.
C3 in-kind (art. 16-17): on the warehouse «تبرعات عينية» receipt each line gets a condition
   (جديد / مستعمل صالح / كهنة) + unit value (= standard move price_unit, feeds stock valuation);
   validate is blocked until filled; print «محضر تقييم تبرعات عينية» for the committee.
C4 report (art. 23, 32, 34): «تقرير تنمية الموارد» = donations vs advertising (12%) and the 5%
   incentive pool split 45/15/10/18/7/5 on donations ticked «عن طريق فريق التنمية». Report only.
"""
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

DONE_PAYMENT_STATES = ('in_process', 'paid')
INKIND_CONDITIONS = [('new', 'جديد'), ('used', 'مستعمل صالح'), ('scrap', 'مستعمل كهنة')]
INCENTIVE_SPLIT = [  # (field suffix, label, bylaw %)
    ('team', 'فريق تنمية الموارد', 45.0),
    ('director', 'المدير التنفيذي', 15.0),
    ('advisor', 'مستشار الرعاية', 10.0),
    ('managers', 'مديرو مؤسسات الرعاية', 18.0),
    ('finance', 'ماليات المؤسسة', 7.0),
    ('misc', 'نثريات', 5.0),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    nffcd_fund_licence_no = fields.Char(string='رقم ترخيص جمع المال')
    nffcd_fund_licence_start = fields.Date(string='الترخيص من')
    nffcd_fund_licence_end = fields.Date(string='الترخيص إلى')
    nffcd_fund_licence_ceiling = fields.Monetary(string='سقف الترخيص', currency_field='currency_id',
                                                 help='أقصى مبلغ مسموح بجمعه في مدة الترخيص. صفر = بدون سقف.')
    nffcd_ad_account_id = fields.Many2one('account.account', string='حساب الدعاية والإعلان')
    nffcd_ad_cap_pct = fields.Float(string='حد الدعاية من التبرعات %', default=12.0)
    nffcd_incentive_pct = fields.Float(string='نسبة حافز تنمية الموارد %', default=5.0)
    nffcd_inc_team_pct = fields.Float(string='فريق تنمية الموارد %', default=45.0)
    nffcd_inc_director_pct = fields.Float(string='المدير التنفيذي %', default=15.0)
    nffcd_inc_advisor_pct = fields.Float(string='مستشار الرعاية %', default=10.0)
    nffcd_inc_managers_pct = fields.Float(string='مديرو مؤسسات الرعاية %', default=18.0)
    nffcd_inc_finance_pct = fields.Float(string='ماليات المؤسسة %', default=7.0)
    nffcd_inc_misc_pct = fields.Float(string='نثريات %', default=5.0)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    nffcd_fund_licence_no = fields.Char(related='company_id.nffcd_fund_licence_no', readonly=False)
    nffcd_fund_licence_start = fields.Date(related='company_id.nffcd_fund_licence_start', readonly=False)
    nffcd_fund_licence_end = fields.Date(related='company_id.nffcd_fund_licence_end', readonly=False)
    nffcd_fund_licence_ceiling = fields.Monetary(related='company_id.nffcd_fund_licence_ceiling',
                                                 readonly=False, currency_field='currency_id')
    nffcd_ad_account_id = fields.Many2one(related='company_id.nffcd_ad_account_id', readonly=False)
    nffcd_ad_cap_pct = fields.Float(related='company_id.nffcd_ad_cap_pct', readonly=False)
    nffcd_incentive_pct = fields.Float(related='company_id.nffcd_incentive_pct', readonly=False)
    nffcd_inc_team_pct = fields.Float(related='company_id.nffcd_inc_team_pct', readonly=False)
    nffcd_inc_director_pct = fields.Float(related='company_id.nffcd_inc_director_pct', readonly=False)
    nffcd_inc_advisor_pct = fields.Float(related='company_id.nffcd_inc_advisor_pct', readonly=False)
    nffcd_inc_managers_pct = fields.Float(related='company_id.nffcd_inc_managers_pct', readonly=False)
    nffcd_inc_finance_pct = fields.Float(related='company_id.nffcd_inc_finance_pct', readonly=False)
    nffcd_inc_misc_pct = fields.Float(related='company_id.nffcd_inc_misc_pct', readonly=False)


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    nffcd_donation_solicited = fields.Boolean(
        string='عن طريق فريق التنمية', copy=False, tracking=True,
        help='علّمها لو التبرع جاء من اتصالات فريق تنمية الموارد. التبرعات التلقائية لا تدخل في الحافز.')
    nffcd_licence_warning = fields.Char(compute='_compute_nffcd_licence_warning')

    @api.depends('nffcd_donation_type', 'date', 'amount', 'company_id', 'state')
    def _compute_nffcd_licence_warning(self):
        for payment in self:
            payment.nffcd_licence_warning = payment._nffcd_licence_check()

    def _nffcd_licence_check(self):
        """Plain warning text or False. Only donations received; no licence set = no check."""
        self.ensure_one()
        company = self.company_id
        if self.nffcd_donation_type != 'receive' or not (company.nffcd_fund_licence_start
                                                         or company.nffcd_fund_licence_end):
            return False
        start, end, day = company.nffcd_fund_licence_start, company.nffcd_fund_licence_end, self.date
        if day and ((start and day < start) or (end and day > end)):
            return _("تنبيه: تاريخ التبرع خارج مدة ترخيص جمع المال (%(start)s إلى %(end)s). "
                     "جدّد الترخيص ثم حدّث تواريخه في الإعدادات.", start=start or '-', end=end or '-')
        ceiling = company.nffcd_fund_licence_ceiling
        if ceiling:
            domain = [('company_id', '=', company.id), ('nffcd_donation_type', '=', 'receive'),
                      ('state', 'in', DONE_PAYMENT_STATES)]
            if start:
                domain.append(('date', '>=', start))
            if end:
                domain.append(('date', '<=', end))
            if self.id:
                domain.append(('id', '!=', self.id))
            total = sum(self.search(domain).mapped('amount')) + self.amount
            if self.currency_id.compare_amounts(total, ceiling) > 0:
                return _("تنبيه: إجمالي التبرعات في مدة الترخيص (%(total)s) أكبر من سقف الترخيص (%(cap)s). "
                         "اطلب زيادة السقف من الجهة الإدارية.",
                         total=self.currency_id.format(total), cap=self.currency_id.format(ceiling))
        return False

    def action_post(self):
        warnings = {p.id: p._nffcd_licence_check() for p in self if p.state == 'draft'}
        result = super().action_post()
        for payment in self:
            if warnings.get(payment.id):
                payment.message_post(body=warnings[payment.id])
        return result


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    nffcd_inkind = fields.Boolean(compute='_compute_nffcd_inkind')

    @api.depends('picking_type_id')
    def _compute_nffcd_inkind(self):
        has_flag = 'nffcd_is_donation' in self.env['stock.picking.type']._fields
        for picking in self:
            picking.nffcd_inkind = bool(has_flag and picking.picking_type_id.nffcd_is_donation)

    def _nffcd_inkind_check(self):
        for picking in self.filtered('nffcd_inkind'):
            for move in picking.move_ids.filtered(lambda m: m.state != 'cancel'):
                if not move.nffcd_inkind_condition:
                    raise UserError(_("المشكلة: لم تُحدد «حالة الصنف» للصنف %(p)s.\n"
                                      "الحل: اختر جديد / مستعمل صالح / مستعمل كهنة من قرار لجنة التقييم.",
                                      p=move.product_id.display_name))
                if move.nffcd_inkind_condition != 'scrap' and move.price_unit <= 0:
                    raise UserError(_("المشكلة: لم تُكتب «قيمة الوحدة» للصنف %(p)s.\n"
                                      "الحل: اكتب القيمة من مستند المتبرع، أو من محضر لجنة التسعير. لو اللجنة لم تقدر تسعّره: علّم «السعر لاحقاً» ثم «تصديق»، ويُسجل السعر من «تنمية الموارد» بعد محضر اللجنة.",
                                      p=move.product_id.display_name))

    def button_validate(self):
        self._nffcd_inkind_check()
        return super().button_validate()

    def _nffcd_inkind_lines(self):
        self.ensure_one()
        labels = dict(INKIND_CONDITIONS)
        lines = []
        for move in self.move_ids.filtered(lambda m: m.state != 'cancel'):
            qty = move.quantity or move.product_uom_qty
            lines.append({'product': move.product_id.display_name, 'uom': move.uom_id.name, 'qty': qty,
                          'condition': labels.get(move.nffcd_inkind_condition, ''),
                          'unit': move.price_unit, 'total': qty * move.price_unit})
        return lines


class StockMove(models.Model):
    _inherit = 'stock.move'

    nffcd_inkind_condition = fields.Selection(INKIND_CONDITIONS, string='حالة الصنف', copy=False)

    def _get_value_from_quotation(self, quantity):
        """In-kind donation lines are valued at the committee/donor unit value (no PO)."""
        data = super()._get_value_from_quotation(quantity)
        if (not data.get('quantity') and self.nffcd_inkind_condition and self.picking_id.nffcd_inkind
                and self.price_unit > 0):
            return {'value': self.price_unit * quantity, 'quantity': quantity,
                    'description': _('قيمة تبرع عيني (لجنة التقييم / مستند المتبرع)')}
        return data


class FundraisingReport(models.TransientModel):
    _name = 'nffcd.fundraising.report'
    _description = 'تقرير تنمية الموارد'

    def _default_from(self):
        today = fields.Date.context_today(self)
        return date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)

    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(string='من', required=True, default=_default_from)
    date_to = fields.Date(string='إلى', required=True,
                          default=lambda s: s._default_from() + relativedelta(months=3, days=-1))
    donations_total = fields.Monetary(string='إجمالي التبرعات', compute='_compute_totals')
    ad_spend = fields.Monetary(string='مصروف الدعاية والإعلان', compute='_compute_totals')
    ad_limit = fields.Monetary(string='الحد المسموح للدعاية', compute='_compute_totals')
    solicited_total = fields.Monetary(string='تبرعات فريق التنمية', compute='_compute_totals')
    incentive_pool = fields.Monetary(string='مبلغ الحافز', compute='_compute_totals')

    @api.depends('company_id', 'date_from', 'date_to')
    def _compute_totals(self):
        for wizard in self:
            values = wizard._nffcd_values()
            for name in ('donations_total', 'ad_spend', 'ad_limit', 'solicited_total', 'incentive_pool'):
                wizard[name] = values[name]

    def _nffcd_values(self):
        self.ensure_one()
        company = self.company_id
        payments = self.env['account.payment'].search([
            ('company_id', '=', company.id), ('nffcd_donation_type', 'in', ('receive', 'bill')),
            ('state', 'in', DONE_PAYMENT_STATES),
            ('date', '>=', self.date_from), ('date', '<=', self.date_to)])
        money = sum(payments.mapped('amount'))
        solicited = sum(payments.filtered('nffcd_donation_solicited').mapped('amount'))
        inkind = 0.0
        if 'nffcd_is_donation' in self.env['stock.picking.type']._fields:
            moves = self.env['stock.move'].search([
                ('company_id', '=', company.id), ('state', '=', 'done'),
                ('picking_id.picking_type_id.nffcd_is_donation', '=', True),
                ('date', '>=', fields.Datetime.to_datetime(self.date_from)),
                ('date', '<', fields.Datetime.to_datetime(self.date_to + relativedelta(days=1)))])
            inkind = sum(m.quantity * m.price_unit for m in moves)
        ad_spend = 0.0
        if company.nffcd_ad_account_id:
            lines = self.env['account.move.line'].search([
                ('company_id', '=', company.id), ('account_id', '=', company.nffcd_ad_account_id.id),
                ('parent_state', '=', 'posted'),
                ('date', '>=', self.date_from), ('date', '<=', self.date_to)])
            ad_spend = sum(lines.mapped('balance'))
        total = money + inkind
        ad_limit = total * company.nffcd_ad_cap_pct / 100.0
        pool = solicited * company.nffcd_incentive_pct / 100.0
        split = [(label, company['nffcd_inc_%s_pct' % key], pool * company['nffcd_inc_%s_pct' % key] / 100.0)
                 for key, label, _pct in INCENTIVE_SPLIT]
        return {
            'money': money, 'inkind': inkind, 'donations_total': total, 'count': len(payments),
            'ad_account': company.nffcd_ad_account_id.display_name or '', 'ad_spend': ad_spend,
            'ad_limit': ad_limit, 'ad_pct': (ad_spend / total * 100.0) if total else 0.0,
            'ad_cap_pct': company.nffcd_ad_cap_pct, 'ad_over': ad_spend > ad_limit + 0.005,
            'solicited_total': solicited, 'unsolicited': money - solicited,
            'incentive_pct': company.nffcd_incentive_pct, 'incentive_pool': pool, 'split': split,
        }

    def action_print(self):
        return self.env.ref('nffcd_accounting_enhancement.action_report_fundraising').report_action(self)
