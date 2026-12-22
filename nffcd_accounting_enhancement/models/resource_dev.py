"""«تنمية الموارد» app — customer design «تصميم إدارة تنمية الموارد» (December 2026, screens 01–24).

One read-only register over the existing documents (payments, in-kind receipts, service donations); nothing is
typed twice. Around it: monthly statement (institution sends → HQ returns / approves), pricing of donations
received without a price (Circular 7 §4 + §13), finance/stock matching, allocation, observations with referral
to the technical office, inspection visits, receipt books, price circulars and the 5% entitlement (art. 34).

Rights: «مسئول تنمية الموارد بالجهة» works on the active companies; «المركز الرئيسي» sees all their companies.
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import SQL

from .donation_circulars import HQ_GROUP, VALUE_PROOFS, _problem

RD_GROUP = 'nffcd_accounting_enhancement.group_resource_dev'
KINDS = [('cash', 'نقدي'), ('inkind', 'عيني'), ('service', 'خدمي'), ('construction', 'إنشاءات')]
REGISTER_STATES = [('draft', 'مسودة'), ('pending', 'معلق للتسعير'), ('done', 'معتمد'), ('cancel', 'ملغي')]
MATCH_STATES = [('ok', 'مطابق'), ('diff', 'يوجد فرق'), ('pending', 'منتظر السعر'), ('na', 'لا يحتاج مطابقة')]


def _month_start(day):
    return day.replace(day=1)


class ResourceDevMixin(models.AbstractModel):
    """State changes only through the buttons (each button checks who presses it)."""
    _name = 'nffcd.rd.mixin'
    _description = 'أساس شاشات تنمية الموارد'

    is_hq = fields.Boolean(compute='_compute_is_hq')

    @api.depends_context('uid')
    def _compute_is_hq(self):
        self.is_hq = self.env.user.has_group(HQ_GROUP)

    def _rd_guarded_fields(self):
        return {'state'}

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                for name in self._rd_guarded_fields() & set(vals):
                    vals.pop(name)
        records = super().create(vals_list)
        records._rd_own_attachments()
        return records

    def write(self, vals):
        if not self.env.su and self._rd_guarded_fields() & set(vals):
            raise UserError(_problem(_("الحالة لا تتغير يدوياً."), _("استخدم الأزرار أعلى الشاشة.")))
        res = super().write(vals)
        if 'attachment_ids' in vals:
            self._rd_own_attachments()
        return res

    def _rd_own_attachments(self):
        """Uploaded files follow the record, so the other side can open them."""
        if 'attachment_ids' not in self._fields:
            return
        for rec in self:
            rec.sudo().attachment_ids.filtered(lambda a: not a.res_id).write({'res_model': self._name, 'res_id': rec.id})

    def _rd_require_hq(self):
        if not self.env.su and not self.env.user.has_group(HQ_GROUP):
            raise UserError(_problem(_("هذه الخطوة لقسم تنمية الموارد بالمركز الرئيسي فقط."),
                                     _("تابع مع قسم تنمية الموارد بالمركز الرئيسي.")))

    def _rd_users(self, company):
        """Institution users: «تنمية الموارد» whose own company is this one."""
        users = self.env.ref(RD_GROUP).sudo().all_user_ids
        return users.filtered(lambda u: u.active and not u.share and u.company_id == company)

    def _rd_todo(self, users, summary, note, deadline=False):
        for user in users:
            self.sudo().activity_schedule('mail.mail_activity_data_todo', user_id=user.id, summary=summary,
                                          note=note, date_deadline=deadline or fields.Date.context_today(self))


# ---------------------------------------------------------------- 02–07, 11, 14: central register
class DonationRegister(models.Model):
    _name = 'nffcd.donation.register'
    _description = 'سجل التبرعات المركزي'
    _auto = False
    _order = 'date desc, id desc'

    name = fields.Char(string='رقم المستند', readonly=True)
    date = fields.Date(string='التاريخ', readonly=True)
    company_id = fields.Many2one('res.company', string='الجهة', readonly=True)
    currency_id = fields.Many2one('res.currency', readonly=True)
    donor_id = fields.Many2one('res.partner', string='ملف المتبرع', readonly=True)
    donor_name = fields.Char(string='المتبرع', readonly=True)
    kind = fields.Selection(KINDS, string='النوع', readonly=True)
    description = fields.Char(string='البيان', readonly=True)
    product_id = fields.Many2one('product.product', string='الصنف', readonly=True)
    quantity = fields.Float(string='الكمية', readonly=True, digits='Product Unit')
    amount = fields.Monetary(string='القيمة', readonly=True)
    book_amount = fields.Monetary(string='القيمة في الدفاتر', readonly=True,
                                  help='النقدي: القيد المحاسبي. العيني: قيمة المخزون.')
    difference = fields.Monetary(string='الفرق', readonly=True)
    solicited = fields.Boolean(string='عن طريق فريق التنمية', readonly=True)
    state = fields.Selection(REGISTER_STATES, string='الحالة', readonly=True)
    match_state = fields.Selection(MATCH_STATES, string='المطابقة', readonly=True)
    res_model = fields.Char(readonly=True)
    res_id = fields.Integer(readonly=True)
    move_id = fields.Many2one('stock.move', readonly=True)
    open_notes = fields.Integer(string='ملاحظات مفتوحة', readonly=True)
    allocated_to = fields.Char(string='مخصص لأبناء', readonly=True)

    @property
    def _table_sql(self):
        """Ids are stable (document id × 4 + kind), so notes and allocations can point to a register line."""
        self.env['account.payment'].flush_model()
        self.env['stock.move'].flush_model()
        self.env['stock.picking'].flush_model()
        self.env['nffcd.service.donation.line'].flush_model()
        self.env['nffcd.service.donation'].flush_model()
        self.env['nffcd.donation.note'].flush_model()
        parts = [SQL("""
            SELECT p.id * 4 + 1 AS id, COALESCE(p.name, '/') AS name, p.date, p.company_id,
                   CASE WHEN p.nffcd_donor_anonymous THEN NULL ELSE COALESCE(p.nffcd_donor_id, p.partner_id) END AS donor_id,
                   COALESCE(p.nffcd_donor_anonymous, FALSE) AS anonymous,
                   'cash' AS kind,
                   CASE WHEN p.nffcd_donation_type = 'bill' THEN 'سداد فاتورة من تبرع' ELSE 'تبرع نقدي' END AS description,
                   NULL::int AS product_id, 0.0::numeric AS quantity,
                   ABS(COALESCE(p.amount_company_currency_signed, p.amount)) AS amount,
                   CASE WHEN am.state = 'posted' THEN ABS(am.amount_total_signed) ELSE 0 END AS book_amount,
                   COALESCE(p.nffcd_donation_solicited, FALSE) AS solicited,
                   CASE WHEN p.state IN ('in_process', 'paid') THEN 'done'
                        WHEN p.state = 'draft' THEN 'draft' ELSE 'cancel' END AS state,
                   TRUE AS matchable, 'account.payment' AS res_model, p.id AS res_id, NULL::int AS move_id,
                   NULL::varchar AS allocated_to
              FROM account_payment p LEFT JOIN account_move am ON am.id = p.move_id
             WHERE p.nffcd_donation_type IS NOT NULL""")]
        if 'nffcd_is_donation' in self.env['stock.picking.type']._fields:
            parts.append(SQL("""
            SELECT m.id * 4 + 2, sp.name, m.date::date, m.company_id, sp.partner_id, FALSE,
                   CASE WHEN sp.nffcd_donation_construction THEN 'construction' ELSE 'inkind' END,
                   'تبرع عيني', m.product_id, m.quantity::numeric,
                   (m.quantity * COALESCE(m.price_unit, 0))::numeric,
                   CASE WHEN pt.is_storable THEN COALESCE(m.value, 0)::numeric
                        ELSE (m.quantity * COALESCE(m.price_unit, 0))::numeric END,
                   NOT COALESCE(sp.nffcd_donation_automatic, FALSE),
                   CASE WHEN m.state = 'cancel' THEN 'cancel' WHEN m.state != 'done' THEN 'draft'
                        WHEN m.nffcd_price_pending THEN 'pending' ELSE 'done' END,
                   COALESCE(pt.is_storable, FALSE), 'stock.picking', sp.id, m.id, sp.nffcd_allocated_to
              FROM stock_move m
              JOIN stock_picking sp ON sp.id = m.picking_id
              JOIN stock_picking_type spt ON spt.id = sp.picking_type_id AND spt.nffcd_is_donation
              JOIN product_product pp ON pp.id = m.product_id
              JOIN product_template pt ON pt.id = pp.product_tmpl_id"""))
        parts.append(SQL("""
            SELECT l.id * 4 + 3, s.name, s.date, s.company_id, s.donor_id, FALSE, 'service', l.description,
                   NULL::int, 0.0::numeric, COALESCE(l.value, 0)::numeric, COALESCE(l.value, 0)::numeric, TRUE, s.state,
                   FALSE, 'nffcd.service.donation', s.id, NULL::int, s.allocated_to
              FROM nffcd_service_donation_line l JOIN nffcd_service_donation s ON s.id = l.donation_id"""))
        return SQL("""(
            SELECT d.id, d.name, d.date, d.company_id, c.currency_id, d.donor_id,
                   CASE WHEN d.anonymous THEN 'فاعل خير' ELSE rp.name END AS donor_name,
                   d.kind, d.description, d.product_id, d.quantity, d.amount, d.book_amount, d.solicited, d.state,
                   d.res_model, d.res_id, d.move_id, d.allocated_to,
                   CASE WHEN d.state = 'done' AND d.matchable THEN d.amount - d.book_amount ELSE 0 END AS difference,
                   CASE WHEN d.state = 'pending' THEN 'pending'
                        WHEN d.state != 'done' OR NOT d.matchable THEN 'na'
                        WHEN ABS(d.amount - d.book_amount) < 0.01 THEN 'ok' ELSE 'diff' END AS match_state,
                   (SELECT COUNT(*) FROM nffcd_donation_note n
                     WHERE n.register_id = d.id AND n.state != 'closed') AS open_notes
              FROM (%s) d
              JOIN res_company c ON c.id = d.company_id
              LEFT JOIN res_partner rp ON rp.id = d.donor_id)""", SQL(" UNION ALL ").join(parts))

    def action_open_source(self):
        """Open the original document: the register itself never changes it."""
        self.ensure_one()
        record = self.env[self.res_model].browse(self.res_id)
        if not record.has_access('read'):
            raise UserError(_problem(_("المستند %s عند المالية أو المخازن وليس لك صلاحية فتحه.", self.name),
                                     _("كل بياناته ظاهرة في السجل. لو تحتاج أصل المستند اضغط «تسجيل ملاحظة».")))
        return {'type': 'ir.actions.act_window', 'res_model': self.res_model, 'res_id': self.res_id,
                'view_mode': 'form', 'name': self.name}

    def action_price(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('تسجيل سعر اللجنة'), 'target': 'new',
                'res_model': 'nffcd.donation.pricing', 'view_mode': 'form',
                'context': {'default_register_id': self.id}}

    def action_note(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('ملاحظة جديدة'), 'view_mode': 'form',
                'res_model': 'nffcd.donation.note',
                'context': {'default_register_id': self.id, 'default_company_id': self.company_id.id}}

    def action_allocate(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('تخصيص تبرع'), 'view_mode': 'form',
                'res_model': 'nffcd.donation.allocation',
                'context': {'default_register_id': self.id, 'default_company_id': self.company_id.id}}


# ---------------------------------------------------------------- 11: received now, priced later
class StockPicking(models.Model):
    _inherit = 'stock.picking'

    nffcd_pricing_later = fields.Boolean(
        string='السعر لاحقاً', copy=False, tracking=True,
        help='علّمها لو اللجنة لم تقدر على تسعير صنف الآن: الصنف يدخل المخزن فوراً ويظهر في «معلقة للتسعير» '
             'لحد ما اللجنة تسجل السعر.')

    def _nffcd_inkind_check(self):
        later = self.filtered(lambda p: p.nffcd_inkind and p.nffcd_pricing_later and p.state not in ('done', 'cancel'))
        super(StockPicking, self - later)._nffcd_inkind_check()
        for picking in later:
            for move in picking.move_ids.filtered(lambda m: m.state != 'cancel'):
                if move.nffcd_fixed_price:
                    move.price_unit = move.nffcd_fixed_price
                    move.nffcd_inkind_condition = move.nffcd_inkind_condition or 'new'
                if not move.nffcd_inkind_condition:
                    raise UserError(_problem(
                        _("لم تُحدد «حالة الصنف» للصنف %s.", move.product_id.display_name),
                        _("اختر جديد / مستعمل صالح / مستعمل كهنة. السعر فقط هو الذي يتأجل.")))
                move.nffcd_price_pending = move.nffcd_inkind_condition != 'scrap' and move.price_unit <= 0


class StockMove(models.Model):
    _inherit = 'stock.move'

    nffcd_price_pending = fields.Boolean(string='معلق للتسعير', copy=False, readonly=True, index='btree_not_null')


class DonationPricing(models.TransientModel):
    _name = 'nffcd.donation.pricing'
    _description = 'تسجيل سعر لجنة التسعير'

    register_id = fields.Many2one('nffcd.donation.register', string='التبرع', required=True, readonly=True)
    product_id = fields.Many2one(related='register_id.product_id', string='الصنف')
    quantity = fields.Float(related='register_id.quantity')
    currency_id = fields.Many2one(related='register_id.currency_id')
    price = fields.Monetary(string='سعر الوحدة', required=True)
    total = fields.Monetary(string='الإجمالي', compute='_compute_total')
    proof = fields.Selection(VALUE_PROOFS, string='مستند القيمة', required=True, default='pricing')

    @api.depends('price', 'quantity')
    def _compute_total(self):
        for wizard in self:
            wizard.total = wizard.price * wizard.quantity

    def action_confirm(self):
        self.ensure_one()
        self.register_id.check_access('read')
        move = self.register_id.sudo().move_id
        if not move or not move.nffcd_price_pending:
            raise UserError(_problem(_("هذا التبرع ليس معلقاً للتسعير."), _("حدّث القائمة؛ ربما سُجل سعره بالفعل.")))
        if self.price <= 0:
            raise UserError(_problem(_("السعر لازم يكون أكبر من صفر."), _("اكتب سعر الوحدة من محضر لجنة التسعير.")))
        month = _month_start(move.date.date())
        closed = self.env['nffcd.donation.statement'].sudo().search_count([
            ('company_id', '=', move.company_id.id), ('month', '=', month), ('state', '=', 'approved')])
        move.write({'price_unit': self.price, 'nffcd_price_pending': False})
        move._set_value()
        move.picking_id.nffcd_value_proof = self.proof
        move.picking_id.message_post(body=_(
            "سجلت لجنة التسعير سعر «%(product)s»: %(price)s للوحدة (بواسطة %(user)s).%(late)s",
            product=move.product_id.display_name, price=self.price, user=self.env.user.name,
            late=_(" الشهر معتمد بالفعل: الفرق يظهر في كشف الشهر.") if closed else ''))
        return {'type': 'ir.actions.act_window_close'}


# ---------------------------------------------------------------- 18–23: monthly statement
class DonationStatement(models.Model):
    _name = 'nffcd.donation.statement'
    _description = 'كشف تنمية الموارد الشهري'
    _inherit = ['nffcd.rd.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'month desc, company_id'

    company_id = fields.Many2one('res.company', string='الجهة', required=True, readonly=True, index=True,
                                 default=lambda s: s.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    month = fields.Date(string='الشهر', required=True, readonly=True, index=True)
    deadline = fields.Date(string='آخر موعد', compute='_compute_deadline', store=True, help='يوم 5 من الشهر التالي.')
    date_sent = fields.Date(string='تاريخ الإرسال', readonly=True, copy=False)
    days_late = fields.Integer(string='أيام التأخير', compute='_compute_days_late')
    amount_cash = fields.Monetary(string='نقدي', readonly=True)
    amount_inkind = fields.Monetary(string='عيني', readonly=True)
    amount_service = fields.Monetary(string='خدمي', readonly=True)
    amount_construction = fields.Monetary(string='إنشاءات', readonly=True)
    amount_total = fields.Monetary(string='الإجمالي', readonly=True)
    live_cash = fields.Monetary(string='نقدي', compute='_compute_live')
    live_inkind = fields.Monetary(string='عيني', compute='_compute_live')
    live_service = fields.Monetary(string='خدمي', compute='_compute_live')
    live_construction = fields.Monetary(string='إنشاءات', compute='_compute_live')
    live_total = fields.Monetary(string='الإجمالي', compute='_compute_live')
    live_difference = fields.Monetary(string='تغير بعد الإرسال', compute='_compute_checks',
                                      help='الفرق بين السجل الآن وأرقام الكشف المرسل.')
    pending_count = fields.Integer(string='معلق للتسعير', compute='_compute_checks')
    diff_count = fields.Integer(string='فروق مطابقة', compute='_compute_checks')
    note_count = fields.Integer(string='ملاحظات مفتوحة', compute='_compute_checks')
    attachment_ids = fields.Many2many('ir.attachment', string='مرفقات الكشف')
    return_reason = fields.Text(string='المطلوب استكماله', tracking=True, copy=False)
    exception_reason = fields.Text(string='سبب الاستثناء', tracking=True, copy=False,
                                   help='لاعتماد الكشف رغم وجود فروق أو أصناف بدون سعر أو ملاحظات مفتوحة.')
    approved_by_id = fields.Many2one('res.users', string='اعتمده', readonly=True, copy=False)
    state = fields.Selection([('draft', 'لم يُرسل'), ('sent', 'تحت المراجعة'), ('returned', 'مُعاد للجهة'),
                              ('approved', 'معتمد')], string='الحالة', default='draft', readonly=True,
                             tracking=True, copy=False, index=True)

    _company_month_uniq = models.Constraint('unique(company_id, month)', 'يوجد كشف لهذه الجهة في هذا الشهر.')

    def _rd_guarded_fields(self):
        return {'state', 'date_sent', 'approved_by_id', 'amount_cash', 'amount_inkind', 'amount_service',
                'amount_construction', 'amount_total', 'month', 'company_id'}

    @api.depends('company_id', 'month')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s - %s' % (rec.company_id.name or '', rec.month.strftime('%m/%Y') if rec.month else '')

    @api.depends('month')
    def _compute_deadline(self):
        for rec in self:
            rec.deadline = rec.month and rec.month + relativedelta(months=1, day=5)

    @api.depends('deadline', 'date_sent', 'state')
    def _compute_days_late(self):
        today = fields.Date.context_today(self)
        for rec in self:
            end = rec.date_sent or today
            rec.days_late = max((end - rec.deadline).days, 0) if rec.deadline else 0

    def _rd_month_end(self):
        return self.month + relativedelta(months=1, days=-1)

    def _rd_register_domain(self):
        return [('company_id', '=', self.company_id.id), ('date', '>=', self.month), ('date', '<=', self._rd_month_end())]

    def _rd_live_amounts(self):
        return self.env['nffcd.fundraising.report'].sudo()._nffcd_statement_amounts(
            self.company_id, self.month, self._rd_month_end())

    @api.depends('company_id', 'month')
    def _compute_live(self):
        """Before sending, the institution reviews the register's figures as they are now."""
        for rec in self:
            live = rec._rd_live_amounts() if rec.month else {}
            for key in ('cash', 'inkind', 'service', 'construction', 'total'):
                rec['live_%s' % key] = live.get(key, 0.0)

    def _rd_note_domain(self):
        """Open notes on this month: on the statement itself or on one of its donations."""
        lines = self.env['nffcd.donation.register'].sudo().search(self._rd_register_domain() + [('open_notes', '>', 0)])
        return [('state', '!=', 'closed'), '|', ('statement_id', '=', self.id), ('register_id', 'in', lines.ids)]

    @api.depends('company_id', 'month', 'amount_total', 'state')
    def _compute_checks(self):
        Register = self.env['nffcd.donation.register'].sudo()
        for rec in self:
            if not rec.month or not rec.id:
                rec.live_difference = rec.pending_count = rec.diff_count = rec.note_count = 0
                continue
            domain = rec._rd_register_domain() + [('solicited', '=', True)]
            rec.pending_count = Register.search_count(domain + [('state', '=', 'pending')])
            rec.diff_count = Register.search_count(domain + [('match_state', '=', 'diff')])
            rec.note_count = self.env['nffcd.donation.note'].sudo().search_count(rec._rd_note_domain())
            rec.live_difference = (rec._rd_live_amounts()['total'] - rec.amount_total) if rec.state != 'draft' else 0.0

    def _rd_snapshot(self):
        for rec in self:
            live = rec._rd_live_amounts()
            rec.sudo().write({'amount_cash': live['cash'], 'amount_inkind': live['inkind'],
                              'amount_service': live['service'], 'amount_construction': live['construction'],
                              'amount_total': live['total']})

    @api.model
    def _rd_prepare_month(self, month):
        """One statement per institution that has a resource-development user or donations in the month."""
        month = _month_start(month)
        end = month + relativedelta(months=1, days=-1)
        hq = self.env.ref(HQ_GROUP).sudo().all_user_ids
        users = self.env.ref(RD_GROUP).sudo().all_user_ids.filtered(lambda u: u.active and not u.share) - hq
        rows = self.env['nffcd.donation.register'].sudo()._read_group(
            [('date', '>=', month), ('date', '<=', end), ('solicited', '=', True), ('state', 'in', ('done', 'pending'))],
            ['company_id'])
        companies = users.company_id | self.env['res.company'].union(*[row[0] for row in rows])
        existing = self.sudo().search([('month', '=', month)]).company_id
        return self.sudo().create([{'company_id': c.id, 'month': month} for c in companies - existing])

    def action_send(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.state not in ('draft', 'returned'):
                raise UserError(_problem(_("الكشف أُرسل بالفعل."), _("انتظر مراجعة المركز الرئيسي.")))
            if rec._rd_month_end() >= today:
                raise UserError(_problem(_("شهر الكشف لم ينته بعد."), _("أرسل الكشف من أول الشهر التالي وبحد أقصى يوم 5.")))
            rec._rd_snapshot()
            rec.sudo().write({'state': 'sent', 'date_sent': rec.date_sent or today})
            rec.sudo().activity_unlink(['mail.mail_activity_data_todo'])
            hq = self.env.ref(HQ_GROUP).sudo().all_user_ids.filtered(
                lambda u, c=rec.company_id: c in u.company_ids and not u.share and u != self.env.ref('base.user_admin'))
            rec._rd_todo(hq[:1], _('مراجعة كشف تنمية الموارد'), rec.display_name)

    def action_return(self):
        self._rd_require_hq()
        for rec in self:
            if rec.state != 'sent':
                raise UserError(_problem(_("الكشف ليس تحت المراجعة."), _("الإعادة للكشوف المرسلة فقط.")))
            if not (rec.return_reason or '').strip():
                raise UserError(_problem(_("لم تكتب ما المطلوب من الجهة."), _("اكتب «المطلوب استكماله» ثم اضغط «إعادة للجهة».")))
            rec.sudo().write({'state': 'returned'})
            rec.sudo().activity_unlink(['mail.mail_activity_data_todo'])
            rec._rd_todo(rec._rd_users(rec.company_id), _('استكمال كشف تنمية الموارد'), rec.return_reason)

    def action_approve(self):
        self._rd_require_hq()
        for rec in self:
            if rec.state != 'sent':
                raise UserError(_problem(_("الكشف ليس تحت المراجعة."), _("الجهة ترسل الكشف أولاً.")))
            rec.invalidate_recordset(['pending_count', 'diff_count', 'note_count', 'live_difference'])
            issues = []
            if rec.pending_count:
                issues.append(_("%s صنف بدون سعر", rec.pending_count))
            if rec.diff_count:
                issues.append(_("%s فرق مطابقة", rec.diff_count))
            if rec.note_count:
                issues.append(_("%s ملاحظة مفتوحة", rec.note_count))
            if not rec.currency_id.is_zero(rec.live_difference):
                issues.append(_("السجل تغير بعد إرسال الكشف"))
            if issues and not (rec.exception_reason or '').strip():
                raise UserError(_problem(
                    _("لا يمكن اعتماد الكشف: %s.", '، '.join(issues)),
                    _("عالجها أو اضغط «إعادة للجهة»، أو اكتب «سبب الاستثناء» ثم اعتمد.")))
            rec.sudo().write({'state': 'approved', 'approved_by_id': self.env.uid})
            rec.sudo().activity_unlink(['mail.mail_activity_data_todo'])

    def action_reopen(self):
        self._rd_require_hq()
        for rec in self.filtered(lambda r: r.state == 'approved'):
            rec.sudo().write({'state': 'returned', 'approved_by_id': False})

    def action_remind(self):
        """«تنبيه»: a to-do for the institution users (18)."""
        self._rd_require_hq()
        for rec in self.filtered(lambda r: r.state in ('draft', 'returned')):
            users = rec._rd_users(rec.company_id)
            if not users:
                raise UserError(_problem(_("لا يوجد مسئول تنمية موارد في «%s».", rec.company_id.name),
                                         _("اطلب من مدير النظام إعطاء صلاحية «تنمية الموارد» لمستخدم من الجهة.")))
            rec._rd_todo(users, _('إرسال كشف تنمية الموارد الشهري'), _('الكشف متأخر. آخر موعد: %s', rec.deadline))
            rec.message_post(body=_('أُرسل تنبيه إلى: %s', '، '.join(users.mapped('name'))))

    def action_note(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('ملاحظة جديدة'), 'view_mode': 'form',
                'res_model': 'nffcd.donation.note',
                'context': {'default_statement_id': self.id, 'default_company_id': self.company_id.id}}

    def _rd_open_register(self, extra, name):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': name, 'res_model': 'nffcd.donation.register',
                'view_mode': 'list,form', 'domain': self._rd_register_domain() + extra}

    def action_open_donations(self):
        return self._rd_open_register([('solicited', '=', True), ('state', 'in', ('done', 'pending'))], _('تبرعات الكشف'))

    def action_open_pending(self):
        return self._rd_open_register([('solicited', '=', True), ('state', '=', 'pending')], _('معلقة للتسعير'))

    def action_open_diffs(self):
        return self._rd_open_register([('solicited', '=', True), ('match_state', '=', 'diff')], _('فروق المطابقة'))

    def action_open_notes(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('ملاحظات مفتوحة'), 'res_model': 'nffcd.donation.note',
                'view_mode': 'list,form', 'domain': self._rd_note_domain()}

    def action_print(self):
        self.ensure_one()
        wizard = self.env['nffcd.fundraising.report'].create({
            'company_id': self.company_id.id, 'company_ids': [(6, 0, self.company_id.ids)],
            'layout': 'institution', 'date_from': self.month, 'date_to': self._rd_month_end()})
        return wizard.action_print()


# ---------------------------------------------------------------- 13: allocation / distribution
class DonationAllocation(models.Model):
    _name = 'nffcd.donation.allocation'
    _description = 'تخصيص وتوزيع تبرع'
    _inherit = ['nffcd.rd.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    register_id = fields.Many2one('nffcd.donation.register', string='التبرع الأصلي', required=True, index=True)
    source_name = fields.Char(string='رقم التبرع', compute='_compute_source', store=True)
    source_label = fields.Char(string='البيان', compute='_compute_source', store=True)
    company_id = fields.Many2one('res.company', string='من جهة', required=True, compute='_compute_company_id',
                                 store=True, readonly=False, precompute=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    by_quantity = fields.Boolean(compute='_compute_source', store=True)
    dest_company_id = fields.Many2one('res.company', string='إلى جهة', required=True, tracking=True)
    beneficiary = fields.Char(string='المستفيد', help='مثلاً: أبناء الدار، أو قسم معين.')
    date = fields.Date(string='التاريخ', required=True, default=fields.Date.context_today)
    quantity = fields.Float(string='الكمية المخصصة', digits='Product Unit', tracking=True)
    amount = fields.Monetary(string='القيمة', compute='_compute_amount', store=True, readonly=False, tracking=True)
    remaining = fields.Float(string='المتبقي من التبرع', compute='_compute_remaining')
    received_by_id = fields.Many2one('res.users', string='استلمه', readonly=True, copy=False)
    date_received = fields.Date(string='تاريخ الاستلام', readonly=True, copy=False)
    note = fields.Char(string='ملاحظات')
    state = fields.Selection([('draft', 'مسودة'), ('sent', 'مخصص - لم يُستلم'), ('received', 'تم الاستلام'),
                              ('cancel', 'ملغي')], string='الحالة', default='draft', readonly=True, tracking=True,
                             copy=False)

    def _rd_guarded_fields(self):
        return {'state', 'received_by_id', 'date_received'}

    @api.depends('register_id')
    def _compute_source(self):
        for rec in self:
            line = rec.register_id.sudo()
            rec.source_name = line.name
            rec.source_label = line.product_id.display_name or line.description
            rec.by_quantity = bool(line.product_id)

    @api.depends('register_id')
    def _compute_company_id(self):
        for rec in self:
            rec.company_id = rec.register_id.sudo().company_id or rec.company_id or self.env.company

    @api.depends('register_id', 'quantity')
    def _compute_amount(self):
        for rec in self:
            line = rec.register_id.sudo()
            if line.product_id:
                rec.amount = line.amount * rec.quantity / line.quantity if line.quantity else 0.0
            else:
                rec.amount = rec.amount or 0.0

    def _rd_remaining(self):
        """What is still free on the original donation, this line excluded."""
        self.ensure_one()
        line = self.register_id.sudo()
        others = self.sudo().search([('register_id', '=', line.id), ('state', '!=', 'cancel'),
                                     ('id', '!=', self._origin.id or 0)])
        if line.product_id:
            return line.quantity - sum(others.mapped('quantity'))
        return line.amount - sum(others.mapped('amount'))

    @api.depends('register_id', 'quantity', 'amount', 'state')
    def _compute_remaining(self):
        for rec in self:
            used = rec.quantity if rec.by_quantity else rec.amount
            rec.remaining = rec._rd_remaining() - (0 if rec.state == 'cancel' else used) if rec.register_id else 0.0

    @api.constrains('register_id', 'quantity', 'amount', 'dest_company_id', 'state')
    def _check_not_over(self):
        for rec in self.filtered(lambda r: r.state != 'cancel'):
            used = rec.quantity if rec.by_quantity else rec.amount
            if used <= 0:
                raise UserError(_problem(_("لم تكتب الكمية أو القيمة المخصصة."), _("اكتب رقماً أكبر من صفر.")))
            if used - rec._rd_remaining() > 0.005:
                raise UserError(_problem(
                    _("مجموع التخصيصات أكبر من التبرع الأصلي %s.", rec.source_name),
                    _("المتاح للتخصيص: %s. قلل الرقم.", round(rec._rd_remaining(), 2))))

    def action_send(self):
        for rec in self.filtered(lambda r: r.state == 'draft'):
            if rec.register_id.sudo().state not in ('done', 'pending'):
                raise UserError(_problem(_("التبرع الأصلي غير معتمد."), _("اعتمد التبرع أولاً ثم خصصه.")))
            rec.sudo().write({'state': 'sent'})
            rec._rd_todo(rec._rd_users(rec.dest_company_id), _('تأكيد استلام تبرع مخصص'),
                         '%s - %s' % (rec.source_name, rec.source_label))

    def action_receive(self):
        for rec in self.filtered(lambda r: r.state == 'sent'):
            if rec.dest_company_id not in self.env.user.company_ids:
                raise UserError(_problem(_("الاستلام تؤكده الجهة المستلمة."), _("اطلب من «%s» تأكيد الاستلام.", rec.dest_company_id.name)))
            rec.sudo().write({'state': 'received', 'received_by_id': self.env.uid,
                              'date_received': fields.Date.context_today(self)})
            rec.sudo().activity_unlink(['mail.mail_activity_data_todo'])

    def action_cancel(self):
        for rec in self:
            if rec.state == 'received':
                raise UserError(_problem(_("التخصيص تم استلامه."), _("سجّل ملاحظة لو يوجد خطأ في الاستلام.")))
            rec.sudo().write({'state': 'cancel'})
            rec.sudo().activity_unlink(['mail.mail_activity_data_todo'])


# ---------------------------------------------------------------- 15 + 24: observations and referrals
class DonationNote(models.Model):
    _name = 'nffcd.donation.note'
    _description = 'ملاحظة أو مخالفة تبرعات'
    _inherit = ['nffcd.rd.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='رقم الملاحظة', default='/', readonly=True, copy=False)
    company_id = fields.Many2one('res.company', string='الجهة', required=True, default=lambda s: s.env.company,
                                 tracking=True, index=True)
    date = fields.Date(string='التاريخ', required=True, default=fields.Date.context_today)
    note_type = fields.Selection([('note', 'ملاحظة'), ('violation', 'مخالفة'), ('statement', 'طلب إفادة')],
                                 string='النوع', required=True, default='note', tracking=True)
    subject = fields.Char(string='الموضوع', required=True, tracking=True)
    description = fields.Text(string='التفاصيل')
    register_id = fields.Many2one('nffcd.donation.register', string='التبرع', index=True)
    statement_id = fields.Many2one('nffcd.donation.statement', string='الكشف الشهري', index=True)
    visit_id = fields.Many2one('nffcd.donation.visit', string='الزيارة', index=True, ondelete='cascade')
    responsible_id = fields.Many2one('res.users', string='المسئول عن التصحيح', tracking=True,
                                     compute='_compute_responsible', store=True, readonly=False, precompute=True,
                                     domain="[('share', '=', False)]")
    date_due = fields.Date(string='المهلة', required=True, tracking=True,
                           default=lambda s: fields.Date.context_today(s) + timedelta(days=7))
    is_late = fields.Boolean(string='متأخرة', compute='_compute_is_late', search='_search_is_late')
    correction = fields.Text(string='ما تم تصحيحه', tracking=True, copy=False)
    attachment_ids = fields.Many2many('ir.attachment', string='دليل التصحيح', copy=False)
    deviation_id = fields.Many2one('nffcd.gov.deviation', string='بلاغ المكتب الفني', readonly=True, copy=False)
    referral_state = fields.Selection(related='deviation_id.state', string='حالة الإحالة', related_sudo=True)
    referral_decision = fields.Text(related='deviation_id.decision', string='رد المكتب الفني / الإدارة العليا',
                                    related_sudo=True)
    state = fields.Selection([('open', 'مفتوحة'), ('corrected', 'صُححت - للمراجعة'), ('closed', 'مغلقة')],
                             string='الحالة', default='open', readonly=True, tracking=True, copy=False, index=True)

    def _rd_guarded_fields(self):
        return {'state', 'deviation_id', 'name'}

    @api.depends('company_id')
    def _compute_responsible(self):
        for rec in self:
            rec.responsible_id = rec._rd_users(rec.company_id)[:1]

    @api.depends('date_due', 'state')
    def _compute_is_late(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.is_late = rec.state == 'open' and bool(rec.date_due) and rec.date_due < today

    def _search_is_late(self, operator, value):
        if operator != 'in':
            return NotImplemented
        return [('state', '=', 'open'), ('date_due', '<', fields.Date.context_today(self))]

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records:
            rec.sudo().name = self.env['ir.sequence'].sudo().next_by_code('nffcd.donation.note') or '/'
            if rec.responsible_id and rec.responsible_id != self.env.user:
                rec._rd_todo(rec.responsible_id, _('تصحيح ملاحظة تبرعات'), rec.subject, rec.date_due)
        return records

    def action_corrected(self):
        for rec in self.filtered(lambda r: r.state == 'open'):
            if not (rec.correction or '').strip():
                raise UserError(_problem(_("لم تكتب ما تم تصحيحه."), _("اكتب «ما تم تصحيحه» وأرفق الدليل.")))
            rec.sudo().write({'state': 'corrected'})
            rec.sudo().activity_unlink(['mail.mail_activity_data_todo'])

    def action_return(self):
        self._rd_require_hq()
        for rec in self.filtered(lambda r: r.state != 'open'):
            rec.sudo().write({'state': 'open'})
            rec._rd_todo(rec.responsible_id, _('تصحيح ملاحظة تبرعات'), rec.subject)

    def action_close(self):
        self._rd_require_hq()
        for rec in self:
            if rec.state == 'closed':
                continue
            if not (rec.correction or '').strip() or not rec.attachment_ids:
                raise UserError(_problem(_("لا تُغلق الملاحظة بدون دليل التصحيح."),
                                         _("اكتب «ما تم تصحيحه» وأرفق ملف أو صورة في «دليل التصحيح».")))
            rec.sudo().write({'state': 'closed'})
            rec.sudo().activity_unlink(['mail.mail_activity_data_todo'])

    def action_escalate(self):
        """«إحالة للمكتب الفني»: a report in the technical office register, numbered and followed there."""
        self._rd_require_hq()
        for rec in self:
            if rec.deviation_id:
                raise UserError(_problem(_("الملاحظة محالة بالفعل برقم %s.", rec.deviation_id.sudo().name),
                                         _("تابع الرد من «المكتب الفني ← الإحالات».")))
            Department = self.env['hr.department'].sudo()
            department = (Department.search([('company_id', '=', rec.company_id.id),
                                             ('name', 'ilike', 'تنمية الموارد')], limit=1)
                          or Department.search([('name', 'ilike', 'تنمية الموارد')], limit=1)
                          or self.env.user.sudo().employee_ids.department_id[:1]
                          or Department.search([('company_id', '=', rec.company_id.id)], limit=1))
            if not department:
                raise UserError(_problem(_("لا توجد إدارة باسم «تنمية الموارد»."),
                                         _("اطلب من الموارد البشرية إضافة إدارة «تنمية الموارد» ثم أعد المحاولة.")))
            details = [rec.description or rec.subject, _("الجهة: %s", rec.company_id.name),
                       _("رقم الملاحظة: %s", rec.name)]
            if rec.register_id:
                details.append(_("التبرع: %s", rec.register_id.sudo().name))
            deviation = self.env['nffcd.gov.deviation'].sudo().create({
                'company_id': (department.company_id or rec.company_id).id, 'department_id': department.id,
                'source': 'visit' if rec.visit_id else 'follow_up', 'subject': rec.subject,
                'severity': 'high' if rec.note_type == 'violation' else 'medium',
                'description': '\n'.join(details), 'user_id': self.env.uid})
            deviation._nffcd_gov_register()
            rec.sudo().write({'deviation_id': deviation.id})
            rec.message_post(body=_("أُحيلت للمكتب الفني برقم %s.", deviation.name))


# ---------------------------------------------------------------- 16: inspection visits
class DonationVisit(models.Model):
    _name = 'nffcd.donation.visit'
    _description = 'زيارة رقابية'
    _inherit = ['nffcd.rd.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    company_id = fields.Many2one('res.company', string='الجهة', required=True, tracking=True,
                                 default=lambda s: s.env.company)
    date = fields.Date(string='تاريخ الزيارة', required=True, default=fields.Date.context_today, tracking=True)
    user_id = fields.Many2one('res.users', string='القائم بالزيارة', required=True, default=lambda s: s.env.user,
                              domain="[('share', '=', False)]")
    place = fields.Char(string='المكان', help='مثلاً: المخزن، البوابة، الشطب.')
    check_books = fields.Boolean(string='دفاتر الإيصالات سليمة')
    check_minutes = fields.Boolean(string='محاضر الاستلام مكتملة')
    check_stock = fields.Boolean(string='الأصناف مضافة بالمخزن')
    check_scale = fields.Boolean(string='ميزان وسجل أمن على البوابة')
    result = fields.Text(string='نتيجة الزيارة')
    note_ids = fields.One2many('nffcd.donation.note', 'visit_id', string='الملاحظات')
    open_note_count = fields.Integer(string='ملاحظات مفتوحة', compute='_compute_open_note_count')
    state = fields.Selection([('planned', 'مخططة'), ('done', 'تمت')], string='الحالة', default='planned',
                             readonly=True, tracking=True, copy=False)

    @api.depends('company_id', 'date')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = _('زيارة %(company)s - %(date)s', company=rec.company_id.name or '', date=rec.date or '')

    @api.depends('note_ids.state')
    def _compute_open_note_count(self):
        for rec in self:
            rec.open_note_count = len(rec.note_ids.filtered(lambda n: n.state != 'closed'))

    def action_done(self):
        self._rd_require_hq()
        for rec in self:
            if not (rec.result or '').strip():
                raise UserError(_problem(_("لم تكتب نتيجة الزيارة."), _("اكتب ملخصاً قصيراً في «نتيجة الزيارة».")))
            if rec.date > fields.Date.context_today(self):
                raise UserError(_problem(_("تاريخ الزيارة لم يأت بعد."), _("عدّل التاريخ ليوم الزيارة الفعلي.")))
            rec.sudo().write({'state': 'done'})

    @api.ondelete(at_uninstall=False)
    def _unlink_only_planned(self):
        if self.filtered(lambda r: r.state == 'done'):
            raise UserError(_problem(_("سجل الزيارات التي تمت محفوظ ولا يُحذف."), _("أضف ملاحظة لو يوجد تصحيح.")))


# ---------------------------------------------------------------- 12: paper receipt books
class ReceiptBook(models.Model):
    _name = 'nffcd.receipt.book'
    _description = 'دفتر إيصالات تبرعات'
    _inherit = ['nffcd.rd.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'company_id, serial_from desc'

    name = fields.Char(string='رقم الدفتر', required=True, tracking=True)
    company_id = fields.Many2one('res.company', string='الجهة', required=True, default=lambda s: s.env.company)
    kind = fields.Selection([('cash', 'إيصالات نقدية'), ('inkind', 'محاضر عينية')], string='نوع الدفتر',
                            required=True, default='cash')
    serial_from = fields.Integer(string='من رقم', required=True)
    serial_to = fields.Integer(string='إلى رقم', required=True)
    last_used = fields.Integer(string='آخر رقم مستخدم', tracking=True)
    committee_id = fields.Many2one('citadel.committee', string='لجنة الفتح والغلق',
                                   domain="[('company_id', '=', company_id), ('state', '=', 'active')]")
    checked = fields.Boolean(string='روجع التسلسل والطباعة وخُتمت الإيصالات', tracking=True)
    date_open = fields.Date(string='تاريخ الفتح', readonly=True, copy=False)
    date_close = fields.Date(string='تاريخ الغلق', readonly=True, copy=False)
    void_ids = fields.One2many('nffcd.receipt.book.void', 'book_id', string='إيصالات ملغاة')
    void_count = fields.Integer(string='ملغي', compute='_compute_counts')
    left_count = fields.Integer(string='المتبقي', compute='_compute_counts')
    state = fields.Selection([('draft', 'جديد'), ('open', 'مفتوح'), ('closed', 'مغلق')], string='الحالة',
                             default='draft', readonly=True, tracking=True, copy=False)

    def _rd_guarded_fields(self):
        return {'state', 'date_open', 'date_close'}

    @api.depends('serial_from', 'serial_to', 'last_used', 'void_ids')
    def _compute_counts(self):
        for rec in self:
            rec.void_count = len(rec.void_ids)
            rec.left_count = max(rec.serial_to - max(rec.last_used, rec.serial_from - 1), 0)

    @api.constrains('serial_from', 'serial_to', 'last_used', 'company_id', 'kind')
    def _check_serials(self):
        for rec in self:
            if rec.serial_from <= 0 or rec.serial_to < rec.serial_from:
                raise UserError(_problem(_("أرقام الدفتر غير صحيحة."), _("اكتب «من رقم» أصغر من «إلى رقم».")))
            if rec.last_used and not rec.serial_from <= rec.last_used <= rec.serial_to:
                raise UserError(_problem(_("آخر رقم مستخدم خارج أرقام الدفتر."),
                                         _("اكتب رقماً من %(a)s إلى %(b)s.", a=rec.serial_from, b=rec.serial_to)))
            if self.sudo().search_count([('id', '!=', rec.id), ('company_id', '=', rec.company_id.id),
                                         ('kind', '=', rec.kind), ('serial_from', '<=', rec.serial_to),
                                         ('serial_to', '>=', rec.serial_from)]):
                raise UserError(_problem(_("أرقام هذا الدفتر مكررة في دفتر آخر للجهة."), _("راجع الأرقام المطبوعة على الدفتر.")))

    def write(self, vals):
        if {'serial_from', 'serial_to', 'company_id', 'kind'} & set(vals) and self.filtered(lambda r: r.state != 'draft'):
            raise UserError(_problem(_("أرقام الدفتر لا تتغير بعد فتحه."), _("سجّل ملاحظة لو يوجد خطأ في الدفتر.")))
        return super().write(vals)

    def action_open(self):
        for rec in self.filtered(lambda r: r.state == 'draft'):
            if not rec.committee_id or not rec.checked:
                raise UserError(_problem(_("الدفتر يُفتح بلجنة وبعد مراجعته."),
                                         _("اختر «لجنة الفتح والغلق» وعلّم «روجع التسلسل والطباعة وخُتمت الإيصالات».")))
            rec.sudo().write({'state': 'open', 'date_open': fields.Date.context_today(self)})

    def action_close(self):
        for rec in self.filtered(lambda r: r.state == 'open'):
            if not rec.last_used:
                raise UserError(_problem(_("لم تكتب آخر رقم مستخدم."), _("اكتبه من الدفتر ثم اضغط «غلق الدفتر».")))
            rec.sudo().write({'state': 'closed', 'date_close': fields.Date.context_today(self)})

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if self.filtered(lambda r: r.state != 'draft'):
            raise UserError(_problem(_("الدفتر بعد فتحه لا يُحذف."), _("اضغط «غلق الدفتر» بدلاً من الحذف.")))


class ReceiptBookVoid(models.Model):
    _name = 'nffcd.receipt.book.void'
    _description = 'إيصال ملغي'
    _order = 'serial'

    book_id = fields.Many2one('nffcd.receipt.book', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='book_id.company_id', store=True)
    serial = fields.Integer(string='رقم الإيصال', required=True)
    date = fields.Date(string='التاريخ', required=True, default=fields.Date.context_today)
    reason = fields.Char(string='سبب الإلغاء', required=True)
    original = fields.Binary(string='صورة أصل الإيصال', required=True, attachment=True)
    original_name = fields.Char()

    _serial_uniq = models.Constraint('unique(book_id, serial)', 'هذا الإيصال مسجل ملغي من قبل.')

    @api.constrains('serial', 'book_id')
    def _check_serial(self):
        for rec in self:
            if not rec.book_id.serial_from <= rec.serial <= rec.book_id.serial_to:
                raise UserError(_problem(_("رقم الإيصال %s ليس في هذا الدفتر.", rec.serial), _("راجع الرقم على أصل الإيصال.")))

    @api.ondelete(at_uninstall=False)
    def _unlink_never(self):
        if self.filtered(lambda r: r.book_id.state != 'draft'):
            raise UserError(_problem(_("الإيصال الملغي لا يُحذف من السجل."), _("سجّل ملاحظة لو يوجد خطأ.")))


# ---------------------------------------------------------------- 10: price circulars
class DonationCircular(models.Model):
    _name = 'nffcd.donation.circular'
    _description = 'منشور أسعار التبرعات'
    _inherit = ['nffcd.rd.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'date_effective desc, id desc'

    name = fields.Char(string='رقم المنشور', required=True, tracking=True)
    date = fields.Date(string='تاريخ الإصدار', required=True, default=fields.Date.context_today)
    date_effective = fields.Date(string='يسري من', required=True, default=fields.Date.context_today, tracking=True)
    note = fields.Text(string='ملخص المنشور')
    attachment_ids = fields.Many2many('ir.attachment', string='صورة المنشور')
    line_ids = fields.One2many('nffcd.donation.circular.line', 'circular_id', string='الأسعار', copy=True)
    state = fields.Selection([('draft', 'مسودة'), ('waiting', 'معتمد - ينتظر تاريخه'), ('active', 'ساري')],
                             string='الحالة', default='draft', readonly=True, tracking=True, copy=False)

    def action_approve(self):
        self._rd_require_hq()
        today = fields.Date.context_today(self)
        for rec in self.filtered(lambda r: r.state == 'draft'):
            if not rec.line_ids or any(line.price <= 0 for line in rec.line_ids):
                raise UserError(_problem(_("المنشور بدون أسعار كاملة."), _("أضف سطراً لكل صنف بسعر أكبر من صفر.")))
            if rec.date_effective < today:
                raise UserError(_problem(_("السعر الجديد لا يُطبق بأثر رجعي."), _("اجعل «يسري من» اليوم أو بعده.")))
            rec.sudo().write({'state': 'waiting'})
        self._rd_apply()

    def _rd_apply(self):
        """New price from its date on; donations already received keep their price."""
        today = fields.Date.context_today(self)
        for rec in self.sudo().filtered(lambda r: r.state == 'waiting' and r.date_effective <= today).sorted('date_effective'):
            for line in rec.line_ids:
                line.old_price = line.product_id.nffcd_donation_price
                line.product_id.product_tmpl_id.nffcd_donation_price = line.price
            rec.state = 'active'

    @api.model
    def _rd_cron_apply(self):
        self.search([('state', '=', 'waiting')])._rd_apply()

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if self.filtered(lambda r: r.state != 'draft'):
            raise UserError(_problem(_("المنشور المعتمد لا يُحذف."), _("أصدر منشوراً جديداً بالأسعار الجديدة.")))


class DonationCircularLine(models.Model):
    _name = 'nffcd.donation.circular.line'
    _description = 'سعر في منشور'

    circular_id = fields.Many2one('nffcd.donation.circular', required=True, ondelete='cascade')
    circular_state = fields.Selection(related='circular_id.state')
    product_id = fields.Many2one('product.product', string='الصنف', required=True)
    uom_id = fields.Many2one(related='product_id.uom_id', string='الوحدة')
    current_price = fields.Float(related='product_id.nffcd_donation_price', string='السعر الحالي')
    old_price = fields.Float(string='السعر قبل المنشور', readonly=True, digits='Product Price', copy=False)
    price = fields.Float(string='السعر الجديد', required=True, digits='Product Price')

    def write(self, vals):
        if {'price', 'product_id', 'circular_id'} & set(vals) and self.filtered(lambda l: l.circular_id.state != 'draft'):
            raise UserError(_problem(_("المنشور معتمد وأسعاره لا تتغير."), _("أصدر منشوراً جديداً.")))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if self.filtered(lambda l: l.circular_id.state != 'draft'):
            raise UserError(_problem(_("المنشور معتمد وأسعاره لا تتغير."), _("أصدر منشوراً جديداً.")))


# ---------------------------------------------------------------- 17: entitlement (art. 34)
class DonationIncentive(models.Model):
    _name = 'nffcd.donation.incentive'
    _description = 'مستحقات تنمية الموارد'
    _inherit = ['nffcd.rd.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'date_from desc, company_id'

    company_id = fields.Many2one('res.company', string='الجهة', required=True, default=lambda s: s.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(string='أول الربع', required=True,
                            default=lambda s: s._rd_quarter_start(fields.Date.context_today(s)) - relativedelta(months=3))
    date_to = fields.Date(string='آخر الربع', compute='_compute_date_to', store=True)
    base = fields.Monetary(string='أساس الاحتساب', readonly=True, help='التبرعات عن طريق فريق التنمية فقط (بدون التلقائي).')
    pct = fields.Float(string='النسبة %', readonly=True)
    amount = fields.Monetary(string='المستحق', readonly=True, tracking=True)
    line_ids = fields.One2many('nffcd.donation.incentive.line', 'incentive_id', string='التوزيع', readonly=True)
    missing_months = fields.Char(string='شهور بدون كشف معتمد', compute='_compute_missing')
    approved_by_id = fields.Many2one('res.users', string='اعتمدته المالية', readonly=True, copy=False)
    return_reason = fields.Text(string='ملاحظات المالية', tracking=True, copy=False)
    state = fields.Selection([('draft', 'احتساب مبدئي'), ('review', 'عند المالية'), ('approved', 'معتمد للصرف')],
                             string='الحالة', default='draft', readonly=True, tracking=True, copy=False)

    _company_quarter_uniq = models.Constraint('unique(company_id, date_from)', 'يوجد احتساب لهذه الجهة في هذا الربع.')

    def _rd_guarded_fields(self):
        return {'state', 'base', 'pct', 'amount', 'approved_by_id', 'line_ids'}

    @api.model
    def _rd_quarter_start(self, day):
        return day.replace(month=3 * ((day.month - 1) // 3) + 1, day=1)

    @api.depends('company_id', 'date_from')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s - %s' % (rec.company_id.name or '', rec.date_from or '')

    @api.depends('date_from')
    def _compute_date_to(self):
        for rec in self:
            rec.date_to = rec.date_from and rec.date_from + relativedelta(months=3, days=-1)

    @api.constrains('date_from')
    def _check_quarter(self):
        for rec in self:
            if rec.date_from != self._rd_quarter_start(rec.date_from):
                raise UserError(_problem(_("التاريخ ليس أول ربع سنة."), _("اختر 1/1 أو 1/4 أو 1/7 أو 1/10.")))

    @api.depends('company_id', 'date_from')
    def _compute_missing(self):
        for rec in self:
            months = [rec.date_from + relativedelta(months=i) for i in range(3)] if rec.date_from else []
            done = set(self.env['nffcd.donation.statement'].sudo().search([
                ('company_id', '=', rec.company_id.id), ('month', 'in', months), ('state', '=', 'approved')]).mapped('month'))
            rec.missing_months = '، '.join(m.strftime('%m/%Y') for m in months if m not in done)

    def action_compute(self):
        for rec in self.filtered(lambda r: r.state == 'draft'):
            rec.check_access('write')
            values = self.env['nffcd.fundraising.report'].sudo().new({
                'company_id': rec.company_id.id, 'date_from': rec.date_from, 'date_to': rec.date_to})._nffcd_values()
            rec.sudo().write({
                'base': values['solicited_total'], 'pct': values['incentive_pct'], 'amount': values['incentive_pool'],
                'line_ids': [(5, 0, 0)] + [(0, 0, {'name': label, 'pct': pct, 'amount': amount})
                                           for label, pct, amount in values['split']]})

    def action_send(self):
        self._rd_require_hq()
        for rec in self.filtered(lambda r: r.state == 'draft'):
            if rec.missing_months:
                raise UserError(_problem(_("شهور بدون كشف معتمد: %s.", rec.missing_months),
                                         _("اعتمد كشوف الربع كلها أولاً.")))
            rec.action_compute()
            if rec.currency_id.is_zero(rec.amount):
                raise UserError(_problem(_("المستحق صفر."), _("لا توجد تبرعات عن طريق فريق التنمية في هذا الربع.")))
            rec.sudo().write({'state': 'review'})

    def _rd_require_finance(self):
        if not self.env.su and not self.env.user.has_group('account.group_account_manager'):
            raise UserError(_problem(_("الاعتماد للمالية فقط."), _("انتظر مراجعة مدير الحسابات.")))

    def action_approve(self):
        self._rd_require_finance()
        self.filtered(lambda r: r.state == 'review').sudo().write({'state': 'approved', 'approved_by_id': self.env.uid})

    def action_return(self):
        self._rd_require_finance()
        for rec in self.filtered(lambda r: r.state == 'review'):
            if not (rec.return_reason or '').strip():
                raise UserError(_problem(_("لم تكتب سبب الإعادة."), _("اكتب «ملاحظات المالية» ثم اضغط «إعادة».")))
            rec.sudo().write({'state': 'draft'})


class DonationIncentiveLine(models.Model):
    _name = 'nffcd.donation.incentive.line'
    _description = 'توزيع مستحقات تنمية الموارد'

    incentive_id = fields.Many2one('nffcd.donation.incentive', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='incentive_id.currency_id')
    name = fields.Char(string='المستحق له', readonly=True)
    pct = fields.Float(string='النسبة %', readonly=True)
    amount = fields.Monetary(string='المبلغ', readonly=True)


# ---------------------------------------------------------------- 06: construction donations follow-up
class ServiceDonation(models.Model):
    _inherit = 'nffcd.service.donation'

    nffcd_has_construction = fields.Boolean(compute='_compute_nffcd_has_construction')
    nffcd_site = fields.Char(string='الموقع', help='مكان الأعمال المتبرع بها.')
    nffcd_execution = fields.Selection([('not_started', 'لم تبدأ'), ('running', 'جارية'), ('finished', 'نُفذت')],
                                       string='التنفيذ الفعلي', default='not_started', tracking=True)
    nffcd_technical_note = fields.Text(string='الإفادة الفنية', tracking=True)

    @api.depends('line_ids.service_type')
    def _compute_nffcd_has_construction(self):
        for rec in self:
            rec.nffcd_has_construction = 'construction' in rec.line_ids.mapped('service_type')


# ---------------------------------------------------------------- reminder + report hooks
class ResCompany(models.Model):
    _inherit = 'res.company'

    @api.model
    def _nffcd_cron_statement_reminder(self):
        """1st of the month: prepare last month's statements, then the day-5 to-dos."""
        month = _month_start(fields.Date.context_today(self)) - relativedelta(months=1)
        self.env['nffcd.donation.statement']._rd_prepare_month(month)
        return super()._nffcd_cron_statement_reminder()


class FundraisingReport(models.TransientModel):
    _inherit = 'nffcd.fundraising.report'

    def _rd_check_companies(self, companies):
        if not self.env.su and companies - self.env.user.company_ids:
            raise UserError(_problem(_("جهة خارج صلاحيتك."), _("اختر من الجهات المتاحة لك.")))

    def _nffcd_statement_amounts(self, company, date_from, date_to):
        self._rd_check_companies(company)   # resource-development users have no accounting rights: totals only
        return super(FundraisingReport, self.sudo())._nffcd_statement_amounts(company, date_from, date_to)

    def _nffcd_values(self):
        self._rd_check_companies(self.company_id)
        return super(FundraisingReport, self.sudo())._nffcd_values()

    def _rd_incomplete(self):
        """21/22: months without an approved statement are named on the print, never shown as a silent zero."""
        self.ensure_one()
        companies = self.company_ids or self.company_id
        today, month, months = fields.Date.context_today(self), _month_start(self.date_from), []
        while month <= min(self.date_to, today):
            months.append(month)
            month += relativedelta(months=1)
        open_statements = self.env['nffcd.donation.statement'].sudo().search([
            ('company_id', 'in', companies.ids), ('month', 'in', months), ('state', '!=', 'approved')])
        return ['%s (%s)' % (month.strftime('%m/%Y'), '، '.join(recs.company_id.mapped('name')))
                for month, recs in sorted(open_statements.grouped('month').items())]


# ---------------------------------------------------------------- 01: dashboard
class ResourceDevDashboard(models.TransientModel):
    _name = 'nffcd.rd.dashboard'
    _description = 'لوحة متابعة التبرعات'

    month = fields.Date(string='الشهر', required=True, default=lambda s: s._rd_default_month())
    month_label = fields.Char(compute='_compute_numbers')
    currency_id = fields.Many2one('res.currency', default=lambda s: s.env.company.currency_id)
    total = fields.Monetary(string='إجمالي التبرعات', compute='_compute_numbers')
    cash = fields.Monetary(string='نقدي', compute='_compute_numbers')
    inkind = fields.Monetary(string='عيني', compute='_compute_numbers')
    other = fields.Monetary(string='خدمي وإنشاءات', compute='_compute_numbers')
    automatic = fields.Monetary(string='تلقائي (خارج الكشف)', compute='_compute_numbers')
    to_review = fields.Integer(string='كشوف للمراجعة', compute='_compute_numbers')
    late = fields.Integer(string='كشوف متأخرة', compute='_compute_numbers')
    pending = fields.Integer(string='معلقة للتسعير', compute='_compute_numbers')
    diffs = fields.Integer(string='فروق مطابقة', compute='_compute_numbers')
    notes = fields.Integer(string='ملاحظات مفتوحة', compute='_compute_numbers')
    statement_ids = fields.Many2many('nffcd.donation.statement', string='كشوف الشهر', compute='_compute_numbers')
    note_ids = fields.Many2many('nffcd.donation.note', string='أحدث الملاحظات', compute='_compute_numbers')

    @api.model
    def _rd_default_month(self):
        """Until day 10 the work is on last month's statements."""
        today = fields.Date.context_today(self)
        return _month_start(today) - relativedelta(months=1 if today.day <= 10 else 0)

    def _compute_display_name(self):
        for board in self:
            board.display_name = _('لوحة المتابعة')

    def _rd_domains(self):
        today = fields.Date.context_today(self)
        return {
            'to_review': ('nffcd.donation.statement', [('state', '=', 'sent')]),
            'late': ('nffcd.donation.statement', [('state', 'in', ('draft', 'returned')), ('deadline', '<', today)]),
            'pending': ('nffcd.donation.register', [('state', '=', 'pending')]),
            'diffs': ('nffcd.donation.register', [('match_state', '=', 'diff')]),
            'notes': ('nffcd.donation.note', [('state', '!=', 'closed')]),
        }

    def _rd_month_domain(self):
        month = _month_start(self.month)
        return [('date', '>=', month), ('date', '<=', month + relativedelta(months=1, days=-1)), ('state', '=', 'done')]

    @api.depends('month')
    def _compute_numbers(self):
        for board in self:
            month = _month_start(board.month or self._rd_default_month())
            board.month_label = month.strftime('%m/%Y')
            sums = {}
            for kind, solicited, amount in self.env['nffcd.donation.register']._read_group(
                    board._rd_month_domain(), ['kind', 'solicited'], ['amount:sum']):
                key = kind if solicited else 'automatic'
                sums[key] = sums.get(key, 0.0) + amount
            board.cash, board.inkind = sums.get('cash', 0.0), sums.get('inkind', 0.0)
            board.other = sums.get('service', 0.0) + sums.get('construction', 0.0)
            board.automatic = sums.get('automatic', 0.0)
            board.total = board.cash + board.inkind + board.other
            for key, (model, domain) in board._rd_domains().items():
                board[key] = self.env[model].search_count(domain)
            board.statement_ids = self.env['nffcd.donation.statement'].search([('month', '=', month)])
            board.note_ids = self.env['nffcd.donation.note'].search([('state', '!=', 'closed')], limit=10)

    def action_open_card(self):
        self.ensure_one()
        key = self.env.context.get('card')
        if key in ('total', 'cash', 'inkind', 'other', 'automatic'):
            domain = self._rd_month_domain() + [('solicited', '=', key != 'automatic')]
            if key in ('cash', 'inkind'):
                domain.append(('kind', '=', key))
            elif key == 'other':
                domain.append(('kind', 'in', ('service', 'construction')))
            model = 'nffcd.donation.register'
        else:
            model, domain = self._rd_domains()[key]
        return {'type': 'ir.actions.act_window', 'name': self._fields[key].string, 'res_model': model,
                'view_mode': 'list,form', 'domain': domain, 'context': {'create': False}}

    def _rd_shift(self, months):
        self.ensure_one()
        self.month = _month_start(self.month) + relativedelta(months=months)
        return True

    def action_previous(self):
        return self._rd_shift(-1)

    def action_next(self):
        return self._rd_shift(1)

    def action_prepare(self):
        """«تجهيز كشوف الشهر»: normally done by the 1st-of-month action."""
        self.env['nffcd.donation.statement']._rd_require_hq()
        self.env['nffcd.donation.statement']._rd_prepare_month(self.month)
        return True

    @api.model
    def action_open_dashboard(self):
        board = self.create({})
        return {'type': 'ir.actions.act_window', 'name': _('لوحة المتابعة'), 'res_model': self._name,
                'view_mode': 'form', 'res_id': board.id, 'target': 'current'}
