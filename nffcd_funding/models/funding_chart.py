"""P4a-2 B5: the funding sector's 7-digit chart (customer form «الدليل المحاسبي لقطاع برامج التمويل»)
mapped onto the clean chart (prefixes 1–5). No raw import: every sector code points at an existing clean
account, a clean heading, or a funding account created once in the matching clean group (FUNDING_ACCOUNTS).
Rows backed by a company setting (loans, interest, provision, …) always show the company's live setting."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .res_company import FUNDING_ACCOUNTS, SETTING_CODES

LEVELS = [
    ("A", "رئيسي"),
    ("B", "مجموعة"),
    ("C", "حساب عام"),
    ("D", "حساب فرعي"),
    ("E", "حساب تفصيلي"),
]
JOURNAL = "حساب البنك / الخزينة الخاص بكل شركة (يومية البنك أو الخزينة)"
PER_ASSOCIATION = "حساب واحد للقروض، وكل جمعية تظهر بإسمها كجهة على نفس الحساب (مش حساب لكل جمعية)"
SETTING = "setting:"
# (sector code, name, level, clean code or "setting:<company field>", note)
SECTOR_CHART = [
    ("1000000", "الأصول", "A", "1", ""),
    ("1100000", "الأصول قصيرة الأجل", "B", "11", ""),
    ("1110000", "النقدية وما في حكمها", "C", "111", ""),
    ("1111001", "خزينة فرعية", "D", "111", JOURNAL),
    ("1112001", "البنك - جاري - عملة محلية", "D", "111", JOURNAL),
    ("1112002", "البنك - جاري - عملة محلية (حساب تاني)", "D", "111", JOURNAL),
    ("1113001", "بنك - ودائع - عملة محلية", "D", "111", JOURNAL),
    ("1120000", "المخزون", "C", "114", ""),
    ("1121000", "مخزن مستهلكات", "D", "1141", ""),
    ("1130000", "استثمارات قصيرة الأجل", "C", "115", ""),
    ("1131000", "بنك - شهادات - عملة محلية", "D", "1151", ""),
    ("1140000", "قروض لتمويل المشروعات قصيرة الأجل", "C", "113", ""),
    ("1141001", "جمعية ... (أصل) - قصير الأجل", "D", SETTING + "nffcd_funding_loans_account_id", PER_ASSOCIATION),
    ("1150000", "مدينون وحسابات مدينة", "C", "112", ""),
    ("1151000", "المستحق على قطاعات المؤسسة", "D", "11201", ""),
    ("1152000", "المستحق على القطاعات الداخلية", "D", "11202", ""),
    ("1153000", "المدينون والأرصدة المدينة الأخرى", "D", "11219", ""),
    ("1153100", "سلف مؤقتة", "E", "11222", ""),
    ("1153200", "إيرادات مستحقة", "E", "11204", ""),
    ("1153300", "مصروفات مقدمة", "E", "11205", ""),
    ("1200000", "الأصول طويلة الأجل", "B", "12", ""),
    ("1210000", "الأصول الثابتة", "C", "121", ""),
    ("1211000", "مباني وعقارات", "D", "12106", ""),
    ("1212000", "أثاث وتجهيزات", "D", "12104", ""),
    ("1213000", "كمبيوتر وطابعات", "D", "12103", ""),
    ("1220000", "قروض لتمويل مشروعات طويلة الأجل", "C", "122", ""),
    ("1221001", "جمعية ... (أصل) - طويل الأجل", "D", "1223",
     "الجزء طويل الأجل من القروض. النظام بيسجل القرض كله على حساب قروض الجمعيات؛ "
     "التبويب طويل/قصير الأجل يتعمل بقيد تسوية آخر السنة."),
    ("2000000", "الالتزامات والمخصصات", "A", "2", ""),
    ("2100000", "الالتزامات قصيرة الأجل", "B", "21", ""),
    ("2110000", "المستحق لقطاعات المؤسسة", "C", "2122", ""),
    ("2111000", "برنامج الحد من الفقر بالصعيد", "D", "2122", "الحساب يتابع بإسم البرنامج كجهة"),
    ("2120000", "دائنون وحسابات دائنة أخرى", "C", "21", ""),
    ("2121000", "الهيئة القومية للتأمينات الاجتماعية", "D", "2114", ""),
    ("2122000", "جاري مصلحة الضرائب - كسب عمل", "D", "2112", ""),
    ("2123000", "مصروفات مستحقة", "D", "2103", ""),
    ("2124000", "إيرادات مقدمة", "D", "2155", ""),
    ("2125000", "دائنون متنوعون", "D", "2110", ""),
    ("2126000", "قروض مستحقة قصيرة الأجل", "D", "2156", ""),
    ("2130000", "المستحق لقطاعات داخلية", "C", "2123", ""),
    ("2131000", "برنامج دعم وتمويل المشروعات متناهية الصغر", "D", "2123", "الحساب يتابع بإسم البرنامج كجهة"),
    ("2132000", "برنامج التمكين الاقتصادي للمرأة", "D", "2123", "الحساب يتابع بإسم البرنامج كجهة"),
    ("2200000", "الالتزامات طويلة الأجل", "B", "22", ""),
    ("2210000", "قروض طويلة الأجل", "C", "221", ""),
    ("2300000", "مخصصات ومجمعات", "B", "2", "المجمعات والمخصصات بتظهر مخصومة من الأصل بتاعها"),
    ("2310000", "مجمعات إهلاك الأصول الثابتة", "C", "121", "بتظهر مخصومة من الأصول الثابتة"),
    ("2311000", "مجمع إهلاك مباني وعقارات", "D", "12118", ""),
    ("2312000", "مجمع إهلاك أثاث وتجهيزات", "D", "12117", ""),
    ("2313000", "مجمع إهلاك كمبيوتر وطابعات", "D", "12111", ""),
    ("2320000", "مخصصات الديون المشكوك في تحصيلها", "C", "113", ""),
    ("2321000", "مخصص الديون المشكوك في تحصيلها تمويل متناهي الصغر", "D",
     SETTING + "nffcd_funding_provision_account_id", "بيظهر مخصوم من قروض الجمعيات (قيد المخصص التلقائي)"),
    ("3000000", "الفائض والمنح", "A", "3", ""),
    ("3100000", "الفائض / (العجز)", "B", "3", ""),
    ("3110000", "فائض / (عجز) العام", "C", "307", ""),
    ("3120000", "فائض / (عجز) مرحل", "C", "303", ""),
    ("3200000", "منح", "B", "3", ""),
    ("3210000", "منح نشاط", "C", "311", ""),
    ("3300000", "احتياطي دعم جمعيات", "B", "3", ""),
    ("3310000", "برنامج الحد من الفقر بالصعيد", "C", SETTING + "nffcd_funding_reserve_account_id",
     "المنحة المشروطة للصعيد بتتسجل عليه تلقائياً"),
    ("4000000", "الإيرادات", "A", "4", ""),
    ("4100000", "إيرادات النشاط", "B", "4", ""),
    ("4110000", "إيرادات التمويل متناهي الصغر", "C", "4", ""),
    ("4111000", "فوائد محصلة", "D", SETTING + "nffcd_funding_interest_account_id", "فواتير العائد التلقائية"),
    ("4112000", "غرامات تأخير محصلة", "D", SETTING + "nffcd_funding_penalty_account_id", "غرامات التأخير التلقائية"),
    ("4113000", "مصروفات ترحيل محصلة", "D", "457005", ""),
    ("4114000", "رسوم طلبات محصلة", "D", "457006", ""),
    ("4115000", "ديون معدومة محصلة", "D", "457007", ""),
    ("4116000", "إيرادات أخرى", "D", "440", ""),
    ("4120000", "إيرادات فوائد دائنة على الحسابات البنكية والودائع", "C", "430", ""),
    ("4121000", "فوائد دائنة .. حسابات جارية", "D", "430", ""),
    ("4122000", "فوائد دائنة .. ودائع", "D", "430", ""),
    ("5000000", "مصروفات", "A", "5", ""),
    ("5100000", "مصروفات التمويل متناهي الصغر", "B", "5", ""),
    ("5110000", "مصروفات النشاط", "C", "51", ""),
    ("5111000", "تكاليف زيارات ميدانية", "D", "5115", ""),
    ("5112000", "تكاليف أنشطة تدريبية", "D", "5141", ""),
    ("5113000", "منح تشغيلية للجمعيات", "D", SETTING + "nffcd_funding_grant_account_id", "منحة الجمعية 1%"),
    ("5114000", "حافز إنتاج وحدة الإقراض", "D", "5142", ""),
    ("5120000", "مصروفات عمومية وإدارية", "C", "52", ""),
    ("5121000", "أجور ومرتبات أساسية", "D", "5204", ""),
    ("5122000", "م.تأمينات اجتماعية - حصة الجمعية", "D", "5124", ""),
    ("5123000", "حوافز ومكافآت", "D", "5226", ""),
    ("5124000", "م.تليفون وبريد واتصالات", "D", "5208", ""),
    ("5125000", "م.أدوات مكتبية ومطبوعات", "D", "5223", ""),
    ("5126000", "م.بوفيه وضيافة", "D", "5210", ""),
    ("5127000", "م.إصلاحات وصيانة", "D", "5207", ""),
    ("5130000", "مصروفات إهلاك الأصول", "C", "5308", ""),
    ("5131000", "م.إهلاك مباني وعقارات", "D", "5312", ""),
    ("5132000", "م.إهلاك أثاث وتجهيزات", "D", "5314", ""),
    ("5133000", "م.إهلاك كمبيوتر وطابعات", "D", "5309", ""),
    ("5140000", "م.الديون المشكوك في تحصيلها والديون المعدومة", "C", "53", ""),
    ("5141000", "م.الديون المشكوك في تحصيلها", "D", SETTING + "nffcd_funding_provision_expense_account_id",
     "قيد المخصص التلقائي"),
    ("5142000", "م.الديون المعدومة", "D", SETTING + "nffcd_funding_provision_expense_account_id",
     "الجزء اللي مش مغطى بالمخصص عند الإعدام"),
    ("5150000", "مصروفات مالية", "C", "53", ""),
    ("5151000", "مصروفات فائدة مدينة", "D", "5333", ""),
    ("5152000", "مصروفات وعمولات بنكية", "D", "5301", ""),
]


class NffcdFundingChartLine(models.Model):
    _name = "nffcd.funding.chart.line"
    _description = "دليل حسابات قطاع التمويل"
    _order = "code"
    _rec_name = "code"

    code = fields.Char(string="كود القطاع", required=True, readonly=True)
    name = fields.Char(string="اسم الحساب عند القطاع", required=True, readonly=True)
    level = fields.Selection(LEVELS, string="المستوى", readonly=True)
    is_heading = fields.Boolean(compute="_compute_is_heading")
    target = fields.Char(readonly=True)
    fixed_account_id = fields.Many2one("account.account", ondelete="set null")
    account_id = fields.Many2one(
        "account.account", string="حساب النظام", compute="_compute_account_id", inverse="_inverse_account_id",
        help="الحساب اللي بيتسجل عليه في النظام. الحسابات المربوطة بإعدادات التمويل بتتغير من الإعدادات أو من هنا.")
    account_code = fields.Char(string="كود النظام", compute="_compute_account_id")
    from_settings = fields.Boolean(string="من إعدادات التمويل", compute="_compute_is_heading")
    linked = fields.Boolean(string="مربوط", compute="_compute_account_id")
    note = fields.Char(string="ملاحظة", readonly=True)
    can_edit = fields.Boolean(compute="_compute_can_edit")

    _code_unique = models.Constraint("unique(code)", "كود القطاع موجود قبل كده.")

    def _compute_can_edit(self):
        self.can_edit = self.env.user.has_group("account.group_account_manager")

    @api.depends("level", "target")
    def _compute_is_heading(self):
        for line in self:
            line.is_heading = line.level in ("A", "B", "C") and not (line.target or "").startswith(SETTING)
            line.from_settings = (line.target or "").startswith(SETTING)

    @api.depends("target", "fixed_account_id")
    @api.depends_context("company")
    def _compute_account_id(self):
        company = self.env.company
        for line in self:
            account = line.fixed_account_id
            if (line.target or "").startswith(SETTING):
                account = company.sudo()[line.target[len(SETTING):]]
            line.account_id = account
            line.account_code = account.with_company(company).sudo().code or ""
            line.linked = bool(account)

    def _inverse_account_id(self):
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError(_("المشكلة: تغيير حسابات الدليل لمدير الحسابات بس.\n"
                              "الحل: اطلب من مدير الحسابات يغيّر الحساب."))
        for line in self:
            if (line.target or "").startswith(SETTING):
                self.env.company.sudo()[line.target[len(SETTING):]] = line.account_id
            else:
                line.sudo().fixed_account_id = line.account_id

    @api.model
    def _nffcd_account_for_code(self, code, company):
        Account = self.env["account.account"].sudo().with_company(company).with_context(active_test=False)
        account = Account.search([("code", "=", code), ("company_ids", "in", company.id)], limit=1)
        if not account and code in FUNDING_ACCOUNTS:
            account = company._nffcd_funding_shared_account(code)
        return account

    @api.model
    def _nffcd_seed_chart(self):
        """Create the missing sector rows and link each to its clean-chart home (keeps manual changes).
        Runs on every install/upgrade; never imports balances or entries."""
        company = self.env.company
        existing = {line.code: line for line in self.sudo().search([])}
        for code, name, level, target, note in SECTOR_CHART:
            line = existing.get(code)
            if not line:
                line = self.sudo().create({"code": code, "name": name, "level": level, "target": target, "note": note})
            if target.startswith(SETTING):
                company._nffcd_funding_setting_account(target[len(SETTING):])
            elif not line.fixed_account_id:
                line.fixed_account_id = self._nffcd_account_for_code(target, company)
        return True

    def _nffcd_missing(self):
        """Posting rows (level D/E) without a system account in the current company."""
        return self.search([("level", "in", ("D", "E"))]).filtered(lambda l: not l.linked)
