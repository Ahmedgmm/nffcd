from odoo import api, fields, models

WHT_NAME = 'خصم تحت حساب الضريبة 1%'
WHT_GROUP = 'خصم تحت حساب الضريبة'
WHT_ACCOUNT_CODE = '2111'  # ضرائب خصم وتحصيل مستقطعه (shared clean chart)


class ResCompany(models.Model):
    _inherit = 'res.company'

    @api.model
    def _nffcd_setup_withholding_all(self):
        """P1-2 S1: one 1% withholding purchase tax per company (idempotent).

        Runs on every module update so new companies get it too. Branches
        share the root company's taxes, so only root companies get one. It
        never changes a tax that already exists, so accountants can adjust it.
        """
        for company in self.sudo().search([('chart_template', '!=', False), ('parent_id', '=', False)]):
            company._nffcd_setup_withholding()

    def _nffcd_setup_withholding(self):
        self.ensure_one()
        Tax = self.env['account.tax'].sudo().with_context(active_test=False)
        tax = Tax.search([('company_id', '=', self.id), ('nffcd_withholding', '=', True)], limit=1)
        if tax:
            return tax
        account = self.env['account.account'].sudo().with_company(self).search([
            ('company_ids', 'in', self.id), ('code', '=', WHT_ACCOUNT_CODE)], limit=1)
        if not account:
            return Tax
        group = self.env['account.tax.group'].sudo().search([
            ('company_id', '=', self.id), ('name', '=', WHT_GROUP)], limit=1)
        if not group:
            group = group.create({'name': WHT_GROUP, 'company_id': self.id})
        repartition = [
            (0, 0, {'repartition_type': 'base'}),
            (0, 0, {'repartition_type': 'tax', 'account_id': account.id}),
        ]
        tax = Tax.create({
            'name': WHT_NAME,
            'description': 'خصم 1%',
            'invoice_label': 'خصم تحت حساب الضريبة 1%',
            'company_id': self.id,
            'type_tax_use': 'purchase',
            'amount_type': 'percent',
            'amount': -1.0,
            'tax_group_id': group.id,
            'nffcd_withholding': True,
            'invoice_repartition_line_ids': repartition,
            'refund_repartition_line_ids': repartition,
        })
        if not self.account_purchase_tax_id:
            self.sudo().account_purchase_tax_id = tax
        return tax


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
