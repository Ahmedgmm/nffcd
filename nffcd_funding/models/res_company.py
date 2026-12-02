from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

LOANS_CODE = "113001"
INTEREST_CODE = "457001"
PENALTY_CODE = "457002"
# Provisions (P4a-2 step 7): clean-chart impairment expense 5307 / recovery income 438;
# the provision itself sits under the loans as a contra-asset (customer: «يخصم من ح/ قروض»).
PROVISION_CODE = "113009"
PROVISION_EXPENSE_CODE = "5307"
PROVISION_INCOME_CODE = "438"
# Association grant (P4a-2 B1): «مصروفات النشاط – منح جمعيات (1%)», next free code under 51 in the clean chart.
GRANT_CODE = "5140"
# Upper Egypt conditional grant (P4a-2 B2): «احتياطي دعم الجمعيات» (equity, next free under 3) and the 2 % share income.
RESERVE_CODE = "308"
SHARE_CODE = "457003"
# Revolving-programme return split (P4a-2 B3): capital top-up / non-repayment risk reserve (equity, next free under 3),
# operating & admin share (income), association share (liability, next free under 21); the NFFCD share reuses 457003.
SPLIT_CAPITAL_CODE = "309"
SPLIT_BAD_DEBT_CODE = "310"
SPLIT_OPERATING_CODE = "457004"
SPLIT_ASSOCIATION_CODE = "2154"
# Sector 7-digit chart (P4a-2 B5): customer accounts with no clean-chart home get the next free code
# in the matching clean group (≤70% capacity); see models/funding_chart.py.
FUNDING_ACCOUNTS_SECTOR = {
    "311": ("منح نشاط", "equity"),
    "2155": ("إيرادات مقدمة", "liability_current"),
    "2156": ("قروض مستحقة قصيرة الأجل", "liability_current"),
    "457005": ("مصروفات ترحيل محصلة", "income_other"),
    "457006": ("رسوم طلبات محصلة", "income_other"),
    "457007": ("ديون معدومة محصلة", "income_other"),
    "5141": ("م.نشاط - أنشطة تدريبية", "expense_direct_cost"),
    "5142": ("م.نشاط - حافز إنتاج وحدة الإقراض", "expense_direct_cost"),
    "5226": ("حوافز ومكافآت", "expense"),
    "5333": ("مصروفات فائدة مدينة", "expense"),
}
FUNDING_ACCOUNTS = {
    **FUNDING_ACCOUNTS_SECTOR,
    SPLIT_CAPITAL_CODE: ("تعلية رأس مال البرامج الدوارة", "equity"),
    SPLIT_BAD_DEBT_CODE: ("احتياطي مخاطر عدم السداد", "equity"),
    SPLIT_OPERATING_CODE: ("حصة مصروفات التشغيل والإدارة من العائد", "income_other"),
    SPLIT_ASSOCIATION_CODE: ("مستحق للجمعيات - نصيبها من العائد", "liability_current"),
    RESERVE_CODE: ("احتياطي دعم الجمعيات", "equity"),
    SHARE_CODE: ("إيراد نسبة المؤسسة من الجمعيات (2%)", "income_other"),
    GRANT_CODE: ("م.نشاط - منح جمعيات (1%)", "expense_direct_cost"),
    PROVISION_CODE: ("مخصص اضمحلال قروض الجمعيات", "asset_current"),
    PROVISION_EXPENSE_CODE: ("الاضمحلال في قروض التمويل مشروعات", "expense_other"),
    PROVISION_INCOME_CODE: ("رد الاضمحلال في قروض التمويل المشروعات", "income_other"),
    LOANS_CODE: ("قروض الجمعيات", "asset_current"),
    INTEREST_CODE: ("إيراد عائد تمويل الجمعيات", "income_other"),
    PENALTY_CODE: ("إيراد غرامات تأخير التمويل", "income_other"),
}

# Company setting → its default code (the sector chart shows the company's live setting for these rows).
SETTING_CODES = {
    "nffcd_funding_loans_account_id": LOANS_CODE,
    "nffcd_funding_interest_account_id": INTEREST_CODE,
    "nffcd_funding_penalty_account_id": PENALTY_CODE,
    "nffcd_funding_provision_account_id": PROVISION_CODE,
    "nffcd_funding_provision_expense_account_id": PROVISION_EXPENSE_CODE,
    "nffcd_funding_provision_income_account_id": PROVISION_INCOME_CODE,
    "nffcd_funding_grant_account_id": GRANT_CODE,
    "nffcd_funding_reserve_account_id": RESERVE_CODE,
    "nffcd_funding_share_account_id": SHARE_CODE,
}

PENALTY_TYPES = [
    ("daily_rate", "نسبة سنوية × أيام التأخير"),
    ("monthly_rate", "نسبة شهرية × مدة التأخير"),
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
    nffcd_funding_provision_account_id = fields.Many2one("account.account", string="حساب مخصص اضمحلال القروض")
    nffcd_funding_provision_expense_account_id = fields.Many2one("account.account", string="حساب مصروف الاضمحلال")
    nffcd_funding_provision_income_account_id = fields.Many2one("account.account", string="حساب رد الاضمحلال")
    nffcd_funding_grant_account_id = fields.Many2one("account.account", string="حساب منح الجمعيات")
    nffcd_funding_reserve_account_id = fields.Many2one("account.account", string="حساب احتياطي دعم الجمعيات")
    nffcd_funding_share_account_id = fields.Many2one("account.account", string="حساب إيراد نسبة المؤسسة")
    nffcd_funding_split_capital_account_id = fields.Many2one("account.account", string="حساب تعلية رأس المال")
    nffcd_funding_split_bad_debt_account_id = fields.Many2one("account.account", string="حساب احتياطي مخاطر عدم السداد")
    nffcd_funding_split_operating_account_id = fields.Many2one("account.account", string="حساب حصة مصروفات التشغيل")
    nffcd_funding_split_association_account_id = fields.Many2one("account.account", string="حساب نصيب الجمعيات من العائد")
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

    def _nffcd_funding_setting_account(self, field):
        """Company funding account setting `field`, filled with its default code on first use."""
        self.ensure_one()
        company = self.sudo()
        if not company[field]:
            company[field] = company._nffcd_funding_shared_account(SETTING_CODES[field])
        return company[field]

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

    def _nffcd_funding_provision_accounts(self):
        """Return (provision, impairment expense, recovery income), filled on first use."""
        self.ensure_one()
        company = self.sudo()
        values = {}
        for field, code in (("nffcd_funding_provision_account_id", PROVISION_CODE),
                            ("nffcd_funding_provision_expense_account_id", PROVISION_EXPENSE_CODE),
                            ("nffcd_funding_provision_income_account_id", PROVISION_INCOME_CODE)):
            if not company[field]:
                values[field] = company._nffcd_funding_shared_account(code).id
        if values:
            company.write(values)
        return (company.nffcd_funding_provision_account_id, company.nffcd_funding_provision_expense_account_id,
                company.nffcd_funding_provision_income_account_id)

    def _nffcd_funding_grant_account(self):
        """Grant expense account, filled on first use (code 5140, shared/created once)."""
        self.ensure_one()
        company = self.sudo()
        if not company.nffcd_funding_grant_account_id:
            company.nffcd_funding_grant_account_id = company._nffcd_funding_shared_account(GRANT_CODE)
        return company.nffcd_funding_grant_account_id

    def _nffcd_funding_poverty_accounts(self):
        """Return (association-support reserve, share income), filled on first use."""
        self.ensure_one()
        company = self.sudo()
        values = {}
        for field, code in (("nffcd_funding_reserve_account_id", RESERVE_CODE),
                            ("nffcd_funding_share_account_id", SHARE_CODE)):
            if not company[field]:
                values[field] = company._nffcd_funding_shared_account(code).id
        if values:
            company.write(values)
        return company.nffcd_funding_reserve_account_id, company.nffcd_funding_share_account_id

    def _nffcd_funding_split_accounts(self):
        """Return (capital, bad-debt reserve, operating, association, NFFCD share), filled on first use."""
        self.ensure_one()
        company = self.sudo()
        values = {}
        for field, code in (("nffcd_funding_split_capital_account_id", SPLIT_CAPITAL_CODE),
                            ("nffcd_funding_split_bad_debt_account_id", SPLIT_BAD_DEBT_CODE),
                            ("nffcd_funding_split_operating_account_id", SPLIT_OPERATING_CODE),
                            ("nffcd_funding_split_association_account_id", SPLIT_ASSOCIATION_CODE),
                            ("nffcd_funding_share_account_id", SHARE_CODE)):
            if not company[field]:
                values[field] = company._nffcd_funding_shared_account(code).id
        if values:
            company.write(values)
        return (company.nffcd_funding_split_capital_account_id, company.nffcd_funding_split_bad_debt_account_id,
                company.nffcd_funding_split_operating_account_id, company.nffcd_funding_split_association_account_id,
                company.nffcd_funding_share_account_id)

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
    nffcd_funding_provision_account_id = fields.Many2one(
        related="company_id.nffcd_funding_provision_account_id", readonly=False)
    nffcd_funding_provision_expense_account_id = fields.Many2one(
        related="company_id.nffcd_funding_provision_expense_account_id", readonly=False)
    nffcd_funding_provision_income_account_id = fields.Many2one(
        related="company_id.nffcd_funding_provision_income_account_id", readonly=False)
    nffcd_funding_grant_account_id = fields.Many2one(
        related="company_id.nffcd_funding_grant_account_id", readonly=False)
    nffcd_funding_reserve_account_id = fields.Many2one(
        related="company_id.nffcd_funding_reserve_account_id", readonly=False)
    nffcd_funding_share_account_id = fields.Many2one(
        related="company_id.nffcd_funding_share_account_id", readonly=False)
    nffcd_funding_split_capital_account_id = fields.Many2one(
        related="company_id.nffcd_funding_split_capital_account_id", readonly=False)
    nffcd_funding_split_bad_debt_account_id = fields.Many2one(
        related="company_id.nffcd_funding_split_bad_debt_account_id", readonly=False)
    nffcd_funding_split_operating_account_id = fields.Many2one(
        related="company_id.nffcd_funding_split_operating_account_id", readonly=False)
    nffcd_funding_split_association_account_id = fields.Many2one(
        related="company_id.nffcd_funding_split_association_account_id", readonly=False)
    nffcd_funding_penalty_type = fields.Selection(related="company_id.nffcd_funding_penalty_type", readonly=False)
    nffcd_funding_penalty_rate = fields.Float(related="company_id.nffcd_funding_penalty_rate", readonly=False)
    nffcd_funding_penalty_amount = fields.Monetary(
        related="company_id.nffcd_funding_penalty_amount", readonly=False, currency_field="currency_id")
    nffcd_funding_grace_days = fields.Integer(related="company_id.nffcd_funding_grace_days", readonly=False)
    nffcd_funding_default_days = fields.Integer(related="company_id.nffcd_funding_default_days", readonly=False)


class ResPartner(models.Model):
    _inherit = "res.partner"

    nffcd_is_association = fields.Boolean(string="جمعية", index=True)
