from datetime import date

from odoo import api, fields, models

WHT_NAME = 'خصم تحت حساب الضريبة 1%'
WHT_GROUP = 'خصم تحت حساب الضريبة'
WHT_ACCOUNT_CODE = '2111'  # ضرائب خصم وتحصيل مستقطعه (shared clean chart)
# Egyptian withholding rates (income tax law 91/2005, executive regulation art. 59).
WHT_RATES = (
    ('wht1', 1, 'توريدات ومقاولات'),
    ('wht3', 3, 'خدمات'),
    ('wht5', 5, 'عمولات وأتعاب مهنية'),
)
VAT_SALE_ACCOUNT = '2107'  # ضرائب محصلة
VAT_PURCHASE_ACCOUNT = '11206'  # ضرائب مسددة
VAT_TAXES = (
    ('vat14_sale', 'sale', 14, 'ضريبة القيمة المضافة 14%'),
    ('vat14_purchase', 'purchase', 14, 'ضريبة القيمة المضافة 14%'),
    ('vat0_sale', 'sale', 0, 'معفى / غير خاضع 0%'),
    ('vat0_purchase', 'purchase', 0, 'معفى / غير خاضع 0%'),
)
TABLE_GROUP = 'ضريبة الجدول'
TABLE_RATE = 5
# Standard l10n_eg tax-return boxes per tax: (base tag, tax tag).
EG_TAGS = {
    'vat14_sale': ('1b', '1t'), 'vat0_sale': ('3b', False), 'export0_sale': ('4b', False),
    'vat14_purchase': ('6b', '6t'), 'vat0_purchase': ('8b', False),
    'import_base': ('9b', False), 'import14': (False, '9t'),
    'wht1': ('1B_W_D', '1T_W_D'), 'wht3': ('2B_W_D', '2T_W_D'), 'wht5': ('3B_W_D', '3T_W_D'),
}
# e-invoice (ETA) codes of the sale taxes.
EG_ETA = {'vat14_sale': 't1_v009', 'vat0_sale': 't1_v003', 'export0_sale': 't1_v001', 'table_sale': 't2_tbl01'}
FY_PARAM = 'nffcd_accounting_enhancement.fiscal_year_july_june'
FY_YEARS = (2024, 2025, 2026)


class ResCompany(models.Model):
    _inherit = 'res.company'

    @api.model
    def _nffcd_setup_withholding_all(self):
        """P1-2 S1 + tax review 2026-12-10: Egyptian taxes per root company (idempotent).

        Runs on every module update so new companies get them too. Branches
        share the root company's taxes, so only root companies get them. It
        never changes a tax that already exists, so accountants can adjust it.
        VAT 14% / 0% come from the standard Egyptian chart (l10n_eg).
        """
        for company in self.sudo().search([('chart_template', '!=', False), ('parent_id', '=', False)]):
            company._nffcd_setup_vat()
            company._nffcd_setup_withholding()
            company._nffcd_setup_extra_taxes()
            company._nffcd_align_egypt_taxes()

    def _nffcd_setup_vat(self):
        """Testers 2026-12-13: VAT 14% and «معفى 0%» for sale and purchase, set as default taxes.

        Some databases kept the generic «15%» chart taxes (archived, 15%). The
        unused generic tax is turned into VAT 14% (or 0%); otherwise a new tax
        is created. Default taxes are set only where empty, on all companies of
        this root (branches read their own default on invoice lines).
        """
        self.ensure_one()
        Tax = self.env['account.tax'].sudo().with_context(active_test=False)
        accounts = {'sale': self._nffcd_account(VAT_SALE_ACCOUNT), 'purchase': self._nffcd_account(VAT_PURCHASE_ACCOUNT)}
        vat = {}
        for key, use, rate, name in VAT_TAXES:
            tax = Tax.search([('company_id', '=', self.id), ('nffcd_tax_key', '=', key)], limit=1)
            if not tax:
                generic = Tax.search([
                    ('company_id', '=', self.id), ('nffcd_tax_key', '=', False), ('type_tax_use', '=', use),
                    ('amount_type', '=', 'percent'), ('nffcd_withholding', '=', False),
                    ('amount', 'in', (14.0, 15.0) if rate else (0.0,))], limit=1)
                if generic and not self.env['account.move.line'].sudo().search_count(
                        [('tax_ids', 'in', generic.ids)], limit=1):
                    generic.write({'nffcd_tax_key': key, 'name': name, 'amount': float(rate),
                                   'description': '%s%%' % rate, 'invoice_label': name, 'active': True})
                    generic.with_context(lang='ar_001').write({'name': name, 'invoice_label': name})
                    if rate and accounts[use]:
                        generic.invoice_repartition_line_ids.filtered(
                            lambda l: l.repartition_type == 'tax').account_id = accounts[use]
                        generic.refund_repartition_line_ids.filtered(
                            lambda l: l.repartition_type == 'tax').account_id = accounts[use]
                    tax = generic
                elif not Tax.search_count([('company_id', '=', self.id), ('type_tax_use', '=', use),
                                           ('amount', '=', float(rate)), ('active', '=', True),
                                           ('nffcd_withholding', '=', False)]):
                    group = self._nffcd_tax_group('ضريبة القيمة المضافة %s%%' % rate)
                    tax = self._nffcd_create_tax(key, {
                        'name': name, 'description': '%s%%' % rate, 'invoice_label': name,
                        'type_tax_use': use, 'amount': float(rate), 'sequence': 10,
                        'tax_group_id': group.id,
                    }, accounts[use] if rate else False)
            vat[key] = tax
        branches = self.search([('id', 'child_of', self.id)])
        for field, key in (('account_sale_tax_id', 'vat14_sale'), ('account_purchase_tax_id', 'vat14_purchase')):
            if vat.get(key):
                branches.filtered(lambda c: not c[field]).write({field: vat[key].id})
        # A withholding tax is a deduction: it must be negative (a positive one adds to the bill).
        for tax in Tax.search([('company_id', '=', self.id), ('nffcd_withholding', '=', True), ('amount', '>', 0)]):
            if not self.env['account.move.line'].sudo().search_count(
                    [('tax_ids', 'in', tax.ids), ('parent_state', '=', 'posted')], limit=1):
                tax.amount = -tax.amount

    def _nffcd_tax_group(self, name):
        group = self.env['account.tax.group'].sudo().search([
            ('company_id', '=', self.id), ('name', '=', name)], limit=1)
        return group or group.create({'name': name, 'company_id': self.id})

    def _nffcd_account(self, code):
        return self.env['account.account'].sudo().with_company(self).search([
            ('company_ids', 'in', self.id), ('code', '=', code)], limit=1)

    def _nffcd_create_tax(self, key, vals, account=False):
        """Create the tax `key` once; an existing tax with that key is never touched."""
        Tax = self.env['account.tax'].sudo().with_context(active_test=False)
        tax = Tax.search([('company_id', '=', self.id), ('nffcd_tax_key', '=', key)], limit=1)
        if tax:
            return tax
        repartition = [
            (0, 0, {'repartition_type': 'base'}),
            (0, 0, {'repartition_type': 'tax', 'account_id': account and account.id}),
        ]
        return Tax.create(dict({'amount_type': 'percent'}, **vals, company_id=self.id, nffcd_tax_key=key,
                               invoice_repartition_line_ids=repartition,
                               refund_repartition_line_ids=repartition))

    def _nffcd_setup_withholding(self):
        self.ensure_one()
        Tax = self.env['account.tax'].sudo().with_context(active_test=False)
        account = self._nffcd_account(WHT_ACCOUNT_CODE)
        if not account:
            return Tax
        # The 1% tax made before keys existed gets its key (kept as it is).
        old = Tax.search([('company_id', '=', self.id), ('nffcd_withholding', '=', True),
                          ('nffcd_tax_key', '=', False), ('amount', '=', -1.0)], limit=1)
        if old and not Tax.search_count([('company_id', '=', self.id), ('nffcd_tax_key', '=', 'wht1')]):
            old.nffcd_tax_key = 'wht1'
        group = self._nffcd_tax_group(WHT_GROUP)
        taxes = Tax
        for key, rate, kind in WHT_RATES:
            taxes |= self._nffcd_create_tax(key, {
                'name': 'خصم تحت حساب الضريبة %s%% - %s' % (rate, kind),
                'description': 'خصم %s%%' % rate,
                'invoice_label': 'خصم تحت حساب الضريبة %s%%' % rate,
                'type_tax_use': 'purchase',
                'amount': -float(rate),
                'sequence': 20,
                'tax_group_id': group.id,
                'nffcd_withholding': True,
            }, account)
        return taxes[:1]

    def _nffcd_setup_extra_taxes(self):
        """Table tax (ضريبة الجدول, law 67/2016): added before VAT so VAT is computed on it.

        Purchase: no account, so it becomes part of the cost (not deductible).
        Sale: same payable account as sale VAT. 5% is a starting rate; other
        goods get a copy of the tax with their rate.
        """
        self.ensure_one()
        group = self._nffcd_tax_group(TABLE_GROUP)
        sale_vat = self.env['account.tax'].sudo().search([
            ('company_id', '=', self.id), ('type_tax_use', '=', 'sale'), ('amount', '=', 14.0)], limit=1)
        sale_account = sale_vat.invoice_repartition_line_ids.filtered(
            lambda l: l.repartition_type == 'tax').account_id[:1]
        for key, use, account in (('table_purchase', 'purchase', False), ('table_sale', 'sale', sale_account)):
            if use == 'sale' and not account:
                continue
            self._nffcd_create_tax(key, {
                'name': 'ضريبة الجدول %s%%' % TABLE_RATE + (' (مشتريات)' if use == 'purchase' else ' (مبيعات)'),
                'description': 'جدول %s%%' % TABLE_RATE,
                'invoice_label': 'ضريبة الجدول %s%%' % TABLE_RATE,
                'type_tax_use': use,
                'amount': float(TABLE_RATE),
                'sequence': 0,
                'include_base_amount': True,
                'tax_group_id': group.id,
            }, account)

    def _nffcd_align_egypt_taxes(self):
        """Tax review 2026-12-20: make our taxes behave like standard Egypt (l10n_eg). Idempotent.

        The VAT taxes were made from the generic US chart taxes and kept the
        country «US», so Odoo hid them on invoices/bills and refused to save.
        Their 0% was also the generic *export* tax: it replaced 14% for every
        Egyptian partner. Country, fiscal position and 0% are fixed together.
        """
        self.ensure_one()
        egypt = self.account_fiscal_country_id
        if egypt.code != 'EG':
            return
        Tax = self.env['account.tax'].sudo().with_context(active_test=False)
        Position = self.env['account.fiscal.position'].sudo().with_context(active_test=False)
        ours = [('company_id', '=', self.id), ('nffcd_tax_key', '!=', False)]

        # 1. Country + a correctly named group (the old group printed «Tax 15%»).
        for tax in Tax.search(ours + [('country_id', '!=', egypt.id)]):
            group = self._nffcd_tax_group('ضريبة القيمة المضافة %s%%' % int(tax.amount))
            tax.write({'country_id': egypt.id, 'tax_group_id': group.id})

        # 2. The generic «Domestic» position pointed to the US.
        Position.search([('company_id', '=', self.id), ('country_id.code', '=', 'US'),
                         ('auto_apply', '=', True)]).country_id = egypt
        domestic = Position.search([('company_id', '=', self.id), ('country_id', '=', egypt.id)], limit=1)
        foreign = Position.search([('company_id', '=', self.id), ('country_id', '=', False),
                                   ('country_group_id', '=', False), ('auto_apply', '=', True)], limit=1)
        by_key = {tax.nffcd_tax_key: tax for tax in Tax.search(ours)}

        # 3. «معفى 0%» is a choice for any partner, never an automatic replacement of 14%.
        for key in ('vat0_sale', 'vat0_purchase'):
            if by_key.get(key) and by_key[key].original_tax_ids:
                by_key[key].write({'original_tax_ids': [(5,)], 'fiscal_position_ids': [(5,)]})

        # 4. Export / import taxes for foreign partners.
        if foreign and domestic:
            for key, use, name, replaced in (
                    ('export0_sale', 'sale', 'تصدير 0%', 'vat14_sale'),
                    ('import_base', 'purchase', 'استيراد - قيمة البضاعة 0%', 'vat14_purchase')):
                if key not in by_key and by_key.get(replaced):
                    by_key[key] = self._nffcd_create_tax(key, {
                        'name': name, 'description': '0%', 'invoice_label': name, 'type_tax_use': use,
                        'amount': 0.0, 'sequence': 12,
                        'tax_group_id': self._nffcd_tax_group('ضريبة القيمة المضافة 0%').id,
                        'fiscal_position_ids': [(6, 0, foreign.ids)],
                        'original_tax_ids': [(6, 0, by_key[replaced].ids)]})
                    if domestic not in by_key[replaced].fiscal_position_ids:
                        by_key[replaced].fiscal_position_ids = [(4, domestic.id)]
        account = self._nffcd_account(VAT_PURCHASE_ACCOUNT)
        if 'import14' not in by_key and account:
            # Customs bill: the whole line amount is the VAT paid at customs.
            by_key['import14'] = self._nffcd_create_tax('import14', {
                'name': 'قيمة مضافة جمارك 14% (السطر كله ضريبة)', 'description': 'VAT جمارك',
                'invoice_label': 'قيمة مضافة استيراد 14%', 'type_tax_use': 'purchase',
                'amount_type': 'division', 'amount': 100.0, 'price_include_override': 'tax_included',
                'sequence': 13,
                'tax_group_id': self._nffcd_tax_group('قيمة مضافة استيراد 14%').id}, account)

        # 5. Tax-return boxes, e-invoice codes, withholding outside the VAT closing.
        Tag = self.env['account.account.tag'].sudo().with_context(lang='en_US')
        for key, tax in by_key.items():
            lines = tax.invoice_repartition_line_ids | tax.refund_repartition_line_ids
            for kind, name in zip(('base', 'tax'), EG_TAGS.get(key, (False, False))):
                tag = name and Tag.search([('name', '=', name), ('applicability', '=', 'taxes'),
                                           ('country_id', '=', egypt.id)], limit=1)
                if tag:
                    lines.filtered(lambda l: l.repartition_type == kind and not l.tag_ids).tag_ids = tag
            if 'l10n_eg_eta_code' in tax._fields and EG_ETA.get(key) and not tax.l10n_eg_eta_code:
                tax.l10n_eg_eta_code = EG_ETA[key]
            if tax.nffcd_withholding:
                lines.filtered('use_in_tax_closing').use_in_tax_closing = False

        # 6. Egyptian e-invoice rounds each line; companies were mixed.
        self.search([('id', 'child_of', self.id), ('tax_calculation_rounding_method', '!=', 'round_per_line')
                     ]).tax_calculation_rounding_method = 'round_per_line'

    @api.model
    def _nffcd_setup_fiscal_year_july_june(self):
        """Ahmed 2026-12-10: fiscal year = Egyptian government year 1/7 → 30/6. Runs once.

        Sets the year end to 30/6 on every company, removes open calendar-year
        fiscal years that have no closing entry, and adds July–June years.
        Closed years are never touched.
        """
        params = self.env['ir.config_parameter'].sudo()
        if params.get_bool(FY_PARAM):
            return
        companies = self.sudo().search([])
        companies.write({'fiscalyear_last_day': 30, 'fiscalyear_last_month': '6'})
        if 'account.fiscal.year' in self.env:
            FY = self.env['account.fiscal.year'].sudo()
            FY.search([('state', '!=', 'closed'), ('closing_move_id', '=', False)]).filtered(
                lambda fy: (fy.date_from.month, fy.date_from.day, fy.date_to.month, fy.date_to.day) == (1, 1, 12, 31)
            ).unlink()
            for company in companies:
                for year in FY_YEARS:
                    start, end = date(year, 7, 1), date(year + 1, 6, 30)
                    if not FY.search_count([('company_id', '=', company.id),
                                            ('date_from', '<=', end), ('date_to', '>=', start)]):
                        FY.create({'name': 'السنة المالية %s/%s' % (year, year + 1),
                                   'date_from': start, 'date_to': end, 'company_id': company.id})
        params.set_bool(FY_PARAM, True)

    @api.model
    def _nffcd_july_june_defaults(self):
        return {'fiscalyear_last_day': 30, 'fiscalyear_last_month': '6'}

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            for field, value in self._nffcd_july_june_defaults().items():
                vals.setdefault(field, value)
        return super().create(vals_list)

    @api.model
    def _nffcd_setup_pdc_reminders(self):
        """P1-2 S3: outgoing cheque not cashed after 3 months → renew, 6 months → cancel.

        Standard automation rules; created once, only if gm_pdc is installed.
        """
        if 'account.pdc' not in self.env:
            return
        Automation = self.env['base.automation'].sudo().with_context(active_test=False)
        model = self.env['ir.model']._get('account.pdc')
        date_field = self.env['ir.model.fields']._get('account.pdc', 'date')
        todo = self.env.ref('mail.mail_activity_data_todo')
        domain = ("[('payment_type', '=', 'outbound'), "
                  "('state', 'in', ('registered', 'deposited', 'under_collection'))]")
        for months, name, summary in (
                (3, 'تنبيه: شيك صادر لم يصرف منذ 3 شهور - تجديد', 'الشيك لم يصرف منذ 3 شهور: جدده'),
                (6, 'تنبيه: شيك صادر لم يصرف منذ 6 شهور - إلغاء', 'الشيك لم يصرف منذ 6 شهور: ألغه')):
            if Automation.search_count([('model_id', '=', model.id), ('name', '=', name)]):
                continue
            Automation.create({
                'name': name, 'model_id': model.id, 'trigger': 'on_time',
                'trg_date_id': date_field.id, 'trg_date_range': months,
                'trg_date_range_type': 'month', 'trg_date_range_mode': 'after',
                'filter_domain': domain,
                'action_server_ids': [(0, 0, {
                    'name': summary, 'model_id': model.id, 'state': 'next_activity',
                    'activity_type_id': todo.id, 'activity_summary': summary,
                    'activity_user_type': 'generic', 'activity_user_field_name': 'create_uid',
                })],
            })


class AccountTax(models.Model):
    _inherit = 'account.tax'

    nffcd_withholding = fields.Boolean(copy=False, readonly=True)
    nffcd_tax_key = fields.Char(copy=False, readonly=True, index=True)


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    def _get_computed_taxes(self):
        """Vendor bill line typed without a product: start with the default 14%, as on customer invoices."""
        taxes = super()._get_computed_taxes()
        move = self.move_id
        if (not taxes and not self.product_id and self.env.context.get('from_invoice_tab')
                and move.is_purchase_document(include_receipts=True) and not move.quick_edit_mode):
            taxes = self.company_id.account_purchase_tax_id
            if taxes and move.fiscal_position_id:
                taxes = move.fiscal_position_id.map_tax(taxes)
        return taxes
