"""P1-2 D1–D7 — donations circulars 2026 (Circular 6/2026, Circular 7/2026 + addendum, 2026 report templates).

D1 meal price list: products with «سعر التبرع المعتمد» (Circular 6/2026) fill the in-kind unit value and lock it;
   only «تنمية الموارد - المركز الرئيسي» can change that price.
D2 service donations «تبرع خدمي» (from 2027/1/1): register + print «محضر تلقي وتقييم تبرعات خدمية» (no entry).
D3 receiving committee per shift: shift on the in-kind receipt picks the receipt committee of that shift
   (citadel committee engine); value proof required; receipt minutes print.
D4 donation receipts: serial number = payment number; cancel / reset only with a reason + attached photo.
D5 automatic donations (payments not «عن طريق فريق التنمية», in-kind receipts ticked «تبرع تلقائي») stay out
   of the monthly resource-development statement.
D6 day-5 reminder: scheduled action on the 1st of each month → to-do for each «تنمية الموارد» user.
D7 statement layouts on the «تقرير تنمية الموارد» wizard: by quarter / by institution / institution × month.
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .fundraising import DONE_PAYMENT_STATES
from .vouchers import amount_words_ar

SHIFTS = [('morning', 'الفترة الصباحية'), ('evening', 'الفترة المسائية والليلية')]
VALUE_PROOFS = [
    ('invoice', 'فاتورة'),
    ('statement', 'بيان معتمد (اسم وعنوان وتليفون المكان)'),
    ('hq_price', 'منشور أسعار المركز الرئيسي'),
    ('pricing', 'محضر فحص وتسعير'),
]
SERVICE_TYPES = [('entertainment', 'خدمة ترفيهية'), ('maintenance', 'أعمال صيانة'), ('construction', 'إنشاءات')]
REPORT_LAYOUTS = [
    ('summary', 'الدعاية والحافز (اللائحة)'),
    ('quarter', 'كشف بالربع السنوي'),
    ('institution', 'كشف بالمؤسسة'),
    ('month', 'كشف بالمؤسسة والشهر'),
]
HQ_GROUP = 'nffcd_accounting_enhancement.group_resource_dev_hq'


def _problem(problem, solution):
    return _("المشكلة: %(p)s\nالحل: %(s)s", p=problem, s=solution)


# ---------------------------------------------------------------- D1 meal price list
class ProductTemplate(models.Model):
    _inherit = 'product.template'

    nffcd_donation_price = fields.Float(
        string='سعر التبرع المعتمد', digits='Product Price', tracking=True,
        help='سعر ثابت من منشور المركز الرئيسي (مثل منشور 6/2026 للوجبات). يملأ قيمة الوحدة في التبرع العيني '
             'ولا يتغير. يعدله قسم تنمية الموارد بالمركز الرئيسي فقط.')

    def _nffcd_check_price_rights(self, vals):
        if 'nffcd_donation_price' in vals and not self.env.su and not self.env.user.has_group(HQ_GROUP):
            raise UserError(_problem(_("سعر التبرع المعتمد يحدده قسم تنمية الموارد بالمركز الرئيسي فقط."),
                                     _("اطلب التعديل من قسم تنمية الموارد بالمركز الرئيسي.")))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('nffcd_donation_price'):
                self._nffcd_check_price_rights(vals)
        return super().create(vals_list)

    def write(self, vals):
        if 'nffcd_donation_price' in vals and any(
                t.nffcd_donation_price != (vals['nffcd_donation_price'] or 0.0) for t in self):
            self._nffcd_check_price_rights(vals)
        return super().write(vals)


class StockMove(models.Model):
    _inherit = 'stock.move'

    nffcd_fixed_price = fields.Float(related='product_id.product_tmpl_id.nffcd_donation_price',
                                     string='سعر معتمد')

    @api.onchange('product_id')
    def _onchange_nffcd_fixed_price(self):
        for move in self:
            if move.picking_id.nffcd_inkind and move.nffcd_fixed_price:
                move.price_unit = move.nffcd_fixed_price
                move.nffcd_inkind_condition = move.nffcd_inkind_condition or 'new'


# ---------------------------------------------------------------- D3 committee per shift
class CitadelCommittee(models.Model):
    _inherit = 'citadel.committee'

    nffcd_receipt_shift = fields.Selection(
        SHIFTS, string='فترة استلام التبرعات',
        help='لجان استلام التبرعات: الصباحية (الشطب + أمين المخزن + أخصائي)، '
             'المسائية والليلية (رئيس الفترة + أخصائي + فرد أمن). يشكلها ويعتمدها مدير المجمع أو الدار.')


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    nffcd_receipt_shift = fields.Selection(SHIFTS, string='الفترة', copy=False)
    nffcd_value_proof = fields.Selection(VALUE_PROOFS, string='مستند القيمة', copy=False)
    nffcd_allocated_to = fields.Char(string='مخصص لأبناء', copy=False,
                                     help='المجمع أو الدار التي خُصص لها التبرع. فارغ = الجهة نفسها.')
    nffcd_donation_construction = fields.Boolean(
        string='تبرع إنشاءات', copy=False,
        help='علّمها لو الأصناف مواد أو أعمال إنشاءات؛ تظهر في عمود «إنشاءات» في كشف تنمية الموارد.')
    nffcd_donation_automatic = fields.Boolean(
        string='تبرع تلقائي', copy=False,
        help='علّمها للتبرعات التلقائية المتكررة (مثل أغذية بنك الطعام). لا تدخل في كشف تنمية الموارد الشهري.')

    @api.onchange('picking_type_id', 'nffcd_receipt_shift')
    def _onchange_nffcd_receipt_shift(self):
        for picking in self.filtered('nffcd_inkind'):
            if not picking.nffcd_receipt_shift:
                now = fields.Datetime.context_timestamp(picking, fields.Datetime.now())
                picking.nffcd_receipt_shift = 'morning' if now.hour < 15 else 'evening'
            committee = self.env['citadel.committee'].search([
                ('company_id', '=', picking.company_id.id), ('committee_type', '=', 'receipt'),
                ('nffcd_receipt_shift', '=', picking.nffcd_receipt_shift), ('state', '=', 'active')], limit=1)
            if committee:
                picking.citadel_committee_id = committee

    def _nffcd_inkind_check(self):
        for picking in self.filtered(lambda p: p.nffcd_inkind and p.state not in ('done', 'cancel')):
            moves = picking.move_ids.filtered(lambda m: m.state != 'cancel')
            for move in moves.filtered('nffcd_fixed_price'):   # D1: approved price always wins
                if move.price_unit != move.nffcd_fixed_price:
                    move.price_unit = move.nffcd_fixed_price
                if not move.nffcd_inkind_condition:
                    move.nffcd_inkind_condition = 'new'
            if moves and not picking.nffcd_value_proof and all(m.nffcd_fixed_price for m in moves):
                picking.nffcd_value_proof = 'hq_price'
        super()._nffcd_inkind_check()
        for picking in self.filtered(lambda p: p.nffcd_inkind and not p.nffcd_value_proof):
            raise UserError(_problem(
                _("لم يُحدد «مستند القيمة» في إذن التبرع %s.", picking.name),
                _("اختر: فاتورة، أو بيان معتمد، أو منشور أسعار المركز الرئيسي، أو محضر فحص وتسعير.")))

    def _nffcd_receipt_minutes(self):
        """Header values for «محضر تلقي وتقييم تبرعات عينية»."""
        self.ensure_one()
        members = self.citadel_committee_id and self._citadel_committee_members() or self.env['hr.employee']
        lines = self._nffcd_inkind_lines()
        total = sum(l['total'] for l in lines)
        return {
            'shift': dict(SHIFTS).get(self.nffcd_receipt_shift, ''),
            'proof': dict(VALUE_PROOFS).get(self.nffcd_value_proof, ''),
            'allocated': self.nffcd_allocated_to or self.company_id.name,
            'members': members.mapped('name'), 'lines': lines, 'total': total,
            'words': amount_words_ar(total, self.company_id.currency_id),
        }


# ---------------------------------------------------------------- D4 receipt cancel rule
class AccountPayment(models.Model):
    _inherit = 'account.payment'

    nffcd_cancel_reason = fields.Text(
        string='سبب إلغاء الإيصال', copy=False, tracking=True,
        help='مذكرة توضيحية + تشكيل لجنة الإلغاء. أرفق صورة أصل الإيصال قبل الإلغاء.')

    def _nffcd_receipt_cancel_check(self):
        for payment in self:
            if payment.nffcd_donation_type != 'receive' or payment.state == 'draft':
                continue
            attached = self.env['ir.attachment'].search_count([
                ('res_model', '=', 'account.payment'), ('res_id', '=', payment.id)])
            if not (payment.nffcd_cancel_reason or '').strip() or not attached:
                raise UserError(_problem(
                    _("لا يُلغى إيصال التبرع %s بدون سبب ومرفق.", payment.name),
                    _("اكتب «سبب إلغاء الإيصال» (المذكرة ولجنة الإلغاء) وأرفق صورة أصل الإيصال من زر المرفقات، "
                      "ثم أعد المحاولة. رقم الإيصال لا يُستخدم مرة أخرى.")))

    def action_cancel(self):
        self._nffcd_receipt_cancel_check()
        return super().action_cancel()

    def action_draft(self):
        self._nffcd_receipt_cancel_check()
        return super().action_draft()


# ---------------------------------------------------------------- D2 service donations
class ServiceDonation(models.Model):
    _name = 'nffcd.service.donation'
    _description = 'تبرع خدمي'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='رقم المحضر', default='/', copy=False, readonly=True)
    date = fields.Date(string='التاريخ', required=True, default=fields.Date.context_today, tracking=True)
    company_id = fields.Many2one('res.company', string='الجهة', required=True, default=lambda s: s.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    donor_id = fields.Many2one('res.partner', string='المتبرع', required=True, tracking=True)
    allocated_to = fields.Char(string='لأبناء مجمع / مؤسسة', help='فارغ = الجهة نفسها.')
    committee_id = fields.Many2one(
        'citadel.committee', string='لجنة التقييم', check_company=True,
        domain="[('company_id', '=', company_id), ('state', '=', 'active')]")
    committee_opinion = fields.Text(string='رأي اللجنة')
    line_ids = fields.One2many('nffcd.service.donation.line', 'donation_id', string='الخدمات', copy=True)
    amount_total = fields.Monetary(string='الإجمالي', compute='_compute_amount_total', store=True)
    state = fields.Selection([('draft', 'مسودة'), ('done', 'معتمد'), ('cancel', 'ملغي')], string='الحالة',
                             default='draft', tracking=True, copy=False)

    @api.depends('line_ids.value')
    def _compute_amount_total(self):
        for rec in self:
            rec.amount_total = sum(rec.line_ids.mapped('value'))

    def action_confirm(self):
        for rec in self:
            if not rec.line_ids:
                raise UserError(_problem(_("لا توجد خدمات في المحضر."), _("أضف سطراً لكل خدمة بنوعها ووصفها.")))
            if any(line.value <= 0 for line in rec.line_ids):
                raise UserError(_problem(_("خدمة بدون «تقييم اللجنة بمبلغ»."),
                                         _("اكتب المبلغ الذي قدرته اللجنة لكل خدمة.")))
            if rec.name == '/':
                rec.name = self.env['ir.sequence'].with_company(rec.company_id).next_by_code(
                    'nffcd.service.donation') or '/'
            rec.state = 'done'

    def action_cancel(self):
        self.state = 'cancel'

    def action_draft(self):
        self.state = 'draft'

    def action_print(self):
        return self.env.ref('nffcd_accounting_enhancement.action_report_service_donation').report_action(self)

    def _nffcd_members(self):
        self.ensure_one()
        if not self.committee_id:
            return []
        return self.committee_id._citadel_ordered_members().mapped('name')


class ServiceDonationLine(models.Model):
    _name = 'nffcd.service.donation.line'
    _description = 'خدمة متبرع بها'

    donation_id = fields.Many2one('nffcd.service.donation', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='donation_id.currency_id')
    service_type = fields.Selection(SERVICE_TYPES, string='نوع الخدمة', required=True, default='entertainment',
                                    help='ترفيهية أو صيانة أو إنشاءات. الخدمات الطبية لا تُسجل هنا.')
    description = fields.Char(string='الوصف', required=True)
    value = fields.Monetary(string='تقييم اللجنة بمبلغ')
    note = fields.Char(string='ملاحظات')


# ---------------------------------------------------------------- D6 day-5 reminder
class ResCompany(models.Model):
    _inherit = 'res.company'

    nffcd_manager_name = fields.Char(string='اسم مدير الجهة', help='يظهر في كشف تنمية الموارد بالمؤسسة.')

    @api.model
    def _nffcd_cron_statement_reminder(self):
        """1st of the month: to-do «كشف تنمية الموارد الشهري» due day 5 for each resource-development user."""
        group = self.env.ref('nffcd_accounting_enhancement.group_resource_dev', raise_if_not_found=False)
        if not group:
            return
        today = fields.Date.context_today(self)
        deadline = today.replace(day=5) if today.day <= 5 else (today + relativedelta(months=1)).replace(day=5)
        summary = _('إرسال كشف تنمية الموارد الشهري')
        todo = self.env.ref('mail.mail_activity_data_todo')
        model_id = self.env['ir.model']._get_id('res.partner')
        Activity = self.env['mail.activity'].sudo()
        for user in group.all_user_ids.filtered(lambda u: u.active and not u.share):
            partner = user.company_id.partner_id
            if Activity.search_count([('res_model', '=', 'res.partner'), ('res_id', '=', partner.id),
                                      ('user_id', '=', user.id), ('summary', '=', summary),
                                      ('date_deadline', '=', deadline)]):
                continue
            Activity.create({
                'res_model_id': model_id, 'res_id': partner.id, 'user_id': user.id,
                'activity_type_id': todo.id, 'summary': summary, 'date_deadline': deadline,
                'note': _('أرسل كشف تنمية الموارد للشهر الماضي ومرفقاته للمركز الرئيسي بحد أقصى يوم 5. '
                          'الكشف من: المحاسبة ← التبرعات ← تقرير تنمية الموارد.')})


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    nffcd_manager_name = fields.Char(related='company_id.nffcd_manager_name', readonly=False)


# ---------------------------------------------------------------- D5 + D7 statement layouts
class FundraisingReport(models.TransientModel):
    _inherit = 'nffcd.fundraising.report'

    layout = fields.Selection(REPORT_LAYOUTS, string='نوع الكشف', required=True, default='summary')
    company_ids = fields.Many2many('res.company', string='المؤسسات', default=lambda s: s.env.companies,
                                   help='اختر كل المؤسسات للكشف المجمع على مستوى المؤسسة القومية.')

    @api.onchange('layout')
    def _onchange_nffcd_layout(self):
        if self.layout == 'quarter' and self.date_from:   # the HQ quarter sheet covers a calendar year
            self.date_from = self.date_from.replace(month=1, day=1)
            self.date_to = self.date_from.replace(month=12, day=31)

    def _nffcd_periods(self, months):
        periods, start = [], self.date_from
        while start <= self.date_to:
            end = min(start + relativedelta(months=months) - timedelta(days=1), self.date_to)
            periods.append((start, end))
            start = end + timedelta(days=1)
        return periods

    def _nffcd_statement_amounts(self, company, date_from, date_to):
        """D5: only donations through resource development (automatic ones excluded)."""
        payments = self.env['account.payment'].search([
            ('company_id', '=', company.id), ('nffcd_donation_type', 'in', ('receive', 'bill')),
            ('nffcd_donation_solicited', '=', True), ('state', 'in', DONE_PAYMENT_STATES),
            ('date', '>=', date_from), ('date', '<=', date_to)])
        cash = sum(payments.mapped('amount'))
        inkind = construction = 0.0
        if 'nffcd_is_donation' in self.env['stock.picking.type']._fields:
            moves = self.env['stock.move'].search([
                ('company_id', '=', company.id), ('state', '=', 'done'),
                ('picking_id.picking_type_id.nffcd_is_donation', '=', True),
                ('picking_id.nffcd_donation_automatic', '=', False),
                ('date', '>=', fields.Datetime.to_datetime(date_from)),
                ('date', '<', fields.Datetime.to_datetime(date_to + timedelta(days=1)))])
            for move in moves:   # in-kind construction materials («إنشاءات») have their own column
                value = move.quantity * move.price_unit
                if move.picking_id.nffcd_donation_construction:
                    construction += value
                else:
                    inkind += value
        lines = self.env['nffcd.service.donation.line'].search([
            ('donation_id.company_id', '=', company.id), ('donation_id.state', '=', 'done'),
            ('donation_id.date', '>=', date_from), ('donation_id.date', '<=', date_to)])
        service = sum(lines.mapped('value'))   # Ahmed 2026-12-19: all service donations in their own «خدمي» column
        return {'inkind': inkind, 'cash': cash, 'service': service, 'construction': construction,
                'total': inkind + cash + service + construction}

    def _nffcd_statement(self):
        self.ensure_one()
        companies = self.company_ids or self.company_id
        currency = self.company_id.currency_id
        keys = ('inkind', 'cash', 'service', 'construction', 'total')
        result = {'rows': [], 'periods': [], 'totals': dict.fromkeys(keys, 0.0)}
        if self.layout == 'quarter':
            for start, end in self._nffcd_periods(3):
                row = {'label': '%s — %s' % (start, end), **dict.fromkeys(keys, 0.0)}
                for company in companies:
                    amounts = self._nffcd_statement_amounts(company, start, end)
                    for key in keys:
                        row[key] += amounts[key]
                result['rows'].append(row)
        else:
            periods = self._nffcd_periods(1) if self.layout == 'month' else []
            result['periods'] = [start.strftime('%m/%Y') for start, _end in periods]
            for company in companies:
                row = {'label': company.name, 'manager': company.nffcd_manager_name or '',
                       **self._nffcd_statement_amounts(company, self.date_from, self.date_to)}
                row['months'] = [self._nffcd_statement_amounts(company, s, e) for s, e in periods]
                result['rows'].append(row)
        for row in result['rows']:
            for key in keys:
                result['totals'][key] += row[key]
        result['month_totals'] = [
            {k: sum(r['months'][i][k] for r in result['rows']) for k in ('inkind', 'cash', 'service')}
            for i in range(len(result['periods']))]
        result['words'] = amount_words_ar(result['totals']['total'], currency)
        return result
