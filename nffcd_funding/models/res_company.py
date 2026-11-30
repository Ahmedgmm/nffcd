from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

LOANS_CODE = "113001"
INTEREST_CODE = "457001"
PENALTY_CODE = "457002"
FUNDING_ACCOUNTS = {
    LOANS_CODE: ("قروض الجمعيات", "asset_current"),
    INTEREST_CODE: ("إيراد عائد تمويل الجمعيات", "income_other"),
    PENALTY_CODE: ("إيراد غرامات تأخير التمويل", "income_other"),
}

PENALTY_TYPES = [
    ("daily_rate", "نسبة سنوية × أيام التأخير"),
    ("percent_once", "نسبة من القسط مرة واحدة"),
    ("fixed_once", "مبلغ ثابت مرة واحدة"),
]


class ResCompany(models.Model):
    _inherit = "res.company"

    nffcd_funding_loans_account_id = fields.Many2one("account.account", string="حساب قروض الجمعيات")
    nffcd_funding_interest_account_id = fields.Many2one("account.account", string="حساب إيراد العائد")
    nffcd_funding_penalty_account_id = fields.Many2one("account.account", string="حساب إيراد الغرامات")
    nffcd_funding_journal_id = fields.Many2one(
        "account.journal", string="يومية فواتير الأقساط", domain="[('type', '=', 'sale')]")
    nffcd_funding_penalty_type = fields.Selection(PENALTY_TYPES, string="طريقة غرامة التأخير", default="daily_rate")
    nffcd_funding_penalty_rate = fields.Float(string="نسبة الغرامة %", default=12.0)
    nffcd_funding_penalty_amount = fields.Monetary(string="مبلغ الغرامة الثابت", currency_field="currency_id")
    nffcd_funding_grace_days = fields.Integer(string="أيام السماح", default=15)
    nffcd_funding_default_days = fields.Integer(
        string="يُعتبر العقد متعثراً بعد (يوم تأخير)", default=60,
        help="لو أقدم قسط متأخر عدّى العدد ده من الأيام، العقد يتعلّم «متعثر».")

    @api.model
    def _nffcd_funding_shared_account(self, code):
        """Find the account by code for this company, else share/create it once for every company."""
        self.ensure_one()
        Account = self.env["account.account"].sudo().with_company(self)
        account = Account.search([("code", "=", code), ("company_ids", "in", self.id)], limit=1)
        if account:
            return account
        name, account_type = FUNDING_ACCOUNTS[code]
        companies = self.sudo().search([])
        account = Account.with_context(active_test=False).search([("code", "=", code)], limit=1)
        if not account:
            account = Account.create({
                "code": code, "name": name, "account_type": account_type,
                "reconcile": False, "company_ids": [Command.set(self.ids)],
            })
            account.with_context(lang="ar_001").name = name
        missing = companies - account.company_ids
        if missing:
            account.company_ids = [Command.link(company.id) for company in missing]
        return account

    def _nffcd_funding_accounts(self):
        """Return (loans, interest income, penalty income), filling the company settings on first use."""
        self.ensure_one()
        company = self.sudo()
        values = {}
        for field, code in (("nffcd_funding_loans_account_id", LOANS_CODE),
                            ("nffcd_funding_interest_account_id", INTEREST_CODE),
                            ("nffcd_funding_penalty_account_id", PENALTY_CODE)):
            if not company[field]:
                values[field] = company._nffcd_funding_shared_account(code).id
        if values:
            company.write(values)
        return (company.nffcd_funding_loans_account_id, company.nffcd_funding_interest_account_id,
                company.nffcd_funding_penalty_account_id)

    def _nffcd_funding_journal(self):
        self.ensure_one()
        company = self.sudo()
        journal = company.nffcd_funding_journal_id or self.env["account.journal"].sudo().search([
            ("type", "=", "sale"), ("company_id", "=", company.id)], limit=1)
        if not journal:
            # A company without a sales journal gets its own one automatically.
            journal = self.env["account.journal"].sudo().create({
                "name": "فواتير أقساط التمويل", "code": "FND", "type": "sale", "company_id": company.id,
            })
        if not company.nffcd_funding_journal_id:
            company.nffcd_funding_journal_id = journal
        return journal

    def _nffcd_funding_bank_journal(self):
        self.ensure_one()
        journal = self.env["account.journal"].sudo().search([
            ("type", "=", "bank"), ("company_id", "=", self.id)], limit=1)
        if not journal:
            raise UserError(_(
                "المشكلة: لا توجد يومية بنك في %s لصرف دفعات التمويل.\n"
                "الحل: المحاسبة ← الإعدادات ← اليوميات: أنشئ يومية من نوع «بنك».", self.display_name))
        return journal


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    nffcd_funding_loans_account_id = fields.Many2one(
        related="company_id.nffcd_funding_loans_account_id", readonly=False)
    nffcd_funding_interest_account_id = fields.Many2one(
        related="company_id.nffcd_funding_interest_account_id", readonly=False)
    nffcd_funding_penalty_account_id = fields.Many2one(
        related="company_id.nffcd_funding_penalty_account_id", readonly=False)
    nffcd_funding_journal_id = fields.Many2one(related="company_id.nffcd_funding_journal_id", readonly=False)
    nffcd_funding_penalty_type = fields.Selection(related="company_id.nffcd_funding_penalty_type", readonly=False)
    nffcd_funding_penalty_rate = fields.Float(related="company_id.nffcd_funding_penalty_rate", readonly=False)
    nffcd_funding_penalty_amount = fields.Monetary(
        related="company_id.nffcd_funding_penalty_amount", readonly=False, currency_field="currency_id")
    nffcd_funding_grace_days = fields.Integer(related="company_id.nffcd_funding_grace_days", readonly=False)
    nffcd_funding_default_days = fields.Integer(related="company_id.nffcd_funding_default_days", readonly=False)


class ResPartner(models.Model):
    _inherit = "res.partner"

    nffcd_is_association = fields.Boolean(string="جمعية", index=True)
