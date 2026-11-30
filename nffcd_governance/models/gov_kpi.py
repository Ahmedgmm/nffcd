"""KPIs «مؤشرات الأداء»: yearly target per department + manual monthly actuals (LLD step 7, simple default).

The technical office defines the KPI (department, unit, yearly target, direction); its owner (default = the
department manager) types each month's actual in the 12 month lines. Status (simple default):
achievement = actual vs target (sum: target prorated by the months entered; average / last: the target itself;
«أقل أفضل» inverts the ratio) → ≥ 95% «على المسار», ≥ 80% «تحت الملاحظة», else «متأخر».
A daily cron reminds the owner (activity, due on the 5th) when last month's value is missing.
"""

from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import UserError

MONTHS = [(str(m), name) for m, name in enumerate(
    ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"],
    start=1)]
UNITS = [("count", "عدد"), ("percent", "نسبة %"), ("amount", "مبلغ"), ("days", "أيام")]
DIRECTIONS = [("up", "أعلى أفضل"), ("down", "أقل أفضل")]
AGGREGATIONS = [("sum", "مجموع الشهور"), ("average", "متوسط الشهور"), ("last", "آخر شهر")]
STATUS = [("none", "لا توجد قيم"), ("green", "على المسار"), ("yellow", "تحت الملاحظة"), ("red", "متأخر")]
GREEN, YELLOW = 95.0, 80.0
OFFICE_GROUPS = ("nffcd_governance.group_gov_office", "nffcd_governance.group_gov_executive")


class NffcdGovKpi(models.Model):
    _name = "nffcd.gov.kpi"
    _description = "مؤشر أداء"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "year desc, department_id, name"
    _check_company_auto = True
    _mail_post_access = "read"

    name = fields.Char(string="المؤشر", required=True, tracking=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, readonly=True,
                                 default=lambda self: self.env.company)
    department_id = fields.Many2one("hr.department", string="الإدارة", required=True, tracking=True, index=True,
                                    check_company=True)
    owner_id = fields.Many2one("res.users", string="مسؤول الإدخال", tracking=True, index=True,
                               compute="_compute_owner_id", store=True, readonly=False,
                               domain=[("share", "=", False)], help="فاضي = مدير الإدارة.")
    year = fields.Integer(string="السنة", required=True, default=lambda self: fields.Date.context_today(self).year,
                          tracking=True)
    unit = fields.Selection(UNITS, string="الوحدة", required=True, default="count")
    direction = fields.Selection(DIRECTIONS, string="الاتجاه", required=True, default="up")
    aggregation = fields.Selection(AGGREGATIONS, string="الفعلي السنوي =", required=True, default="sum")
    target = fields.Float(string="المستهدف السنوي", required=True, tracking=True)
    note = fields.Text(string="طريقة الحساب")
    value_ids = fields.One2many("nffcd.gov.kpi.value", "kpi_id", string="الفعلي الشهري")
    months_entered = fields.Integer(string="شهور متسجلة", compute="_compute_result", store=True)
    actual = fields.Float(string="الفعلي", compute="_compute_result", store=True)
    expected = fields.Float(string="المستهدف حتى الآن", compute="_compute_result", store=True)
    achievement = fields.Float(string="نسبة الإنجاز %", compute="_compute_result", store=True, aggregator="avg")
    status = fields.Selection(STATUS, string="الحالة", compute="_compute_result", store=True, index=True)
    is_office = fields.Boolean(compute="_compute_is_office")

    _unique_kpi = models.Constraint("UNIQUE(company_id, department_id, name, year)",
                                    "المؤشر ده موجود للإدارة في نفس السنة.")

    @api.depends("department_id")
    def _compute_owner_id(self):
        for kpi in self:
            if not kpi.owner_id:
                kpi.owner_id = kpi.department_id.sudo().manager_id.user_id

    @api.onchange("unit")
    def _onchange_unit(self):
        self.aggregation = "average" if self.unit == "percent" else "sum"

    @api.depends_context("uid")
    def _compute_is_office(self):
        office = any(self.env.user.has_group(g) for g in OFFICE_GROUPS)
        for kpi in self:
            kpi.is_office = office

    @api.depends("value_ids.value", "value_ids.is_set", "target", "direction", "aggregation")
    def _compute_result(self):
        for kpi in self:
            lines = kpi.value_ids.filtered("is_set").sorted(lambda v: int(v.month))
            values = lines.mapped("value")
            kpi.months_entered = len(values)
            if not values:
                kpi.actual = kpi.expected = kpi.achievement = 0.0
                kpi.status = "none"
                continue
            if kpi.aggregation == "sum":
                kpi.actual = sum(values)
                kpi.expected = kpi.target * len(values) / 12.0
            elif kpi.aggregation == "average":
                kpi.actual = sum(values) / len(values)
                kpi.expected = kpi.target
            else:
                kpi.actual = values[-1]
                kpi.expected = kpi.target
            kpi.achievement = kpi._nffcd_gov_ratio(kpi.actual, kpi.expected)
            kpi.status = "green" if kpi.achievement >= GREEN else "yellow" if kpi.achievement >= YELLOW else "red"

    def _nffcd_gov_ratio(self, actual, expected):
        if self.direction == "down":
            if not actual:
                return 100.0 if expected >= 0 else 0.0
            return round(expected / actual * 100.0, 1)
        if not expected:
            return 100.0
        return round(actual / expected * 100.0, 1)

    # ------------------------------------------------------------------ ORM
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("aggregation"):
                vals["aggregation"] = "average" if vals.get("unit") == "percent" else "sum"
        kpis = super().create(vals_list)
        for kpi in kpis.filtered(lambda k: not k.value_ids):
            kpi.value_ids = [fields.Command.create({"month": m}) for m, _label in MONTHS]
        return kpis

    def write(self, vals):
        if not self.env.su and not any(self.env.user.has_group(g) for g in OFFICE_GROUPS) \
                and set(vals) - {"value_ids", "message_follower_ids", "activity_ids"}:
            raise UserError(_("المشكلة: مسؤول الإدخال بيكتب الفعلي الشهري بس.\n"
                              "الحل: المستهدف وباقي البيانات يعدلها مكتب المدير التنفيذي."))
        return super().write(vals)

    def action_copy_next_year(self):
        """«نسخ للسنة الجاية»: same KPI, next year, empty months (existing copies are skipped)."""
        new = self.browse()
        for kpi in self:
            if self.with_context(active_test=False).search_count([
                    ("company_id", "=", kpi.company_id.id), ("department_id", "=", kpi.department_id.id),
                    ("name", "=", kpi.name), ("year", "=", kpi.year + 1)]):
                continue
            new |= kpi.copy({"name": kpi.name, "year": kpi.year + 1, "owner_id": kpi.owner_id.id})
        return {"type": "ir.actions.act_window", "name": _("مؤشرات السنة الجاية"), "res_model": self._name,
                "view_mode": "list,form", "domain": [("id", "in", new.ids)]}

    # ------------------------------------------------------------------ reminder
    @api.model
    def _cron_nffcd_gov_kpi_reminder(self, today=None):
        """Daily: last month's value missing → one activity to the owner, due on the 5th."""
        today = today or fields.Date.context_today(self)
        year, month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
        lines = self.env["nffcd.gov.kpi.value"].sudo().search([
            ("kpi_id.year", "=", year), ("kpi_id.active", "=", True), ("month", "=", str(month)),
            ("is_set", "=", False), ("kpi_id.owner_id", "!=", False)])
        reminded = self.browse()
        summary = _("إدخال فعلي %s", dict(MONTHS)[str(month)])
        for kpi in lines.kpi_id:
            if kpi.activity_ids.filtered(lambda a: a.summary == summary and a.user_id == kpi.owner_id):
                continue
            kpi.activity_schedule("mail.mail_activity_data_todo", user_id=kpi.owner_id.id,
                                  date_deadline=max(today, date(today.year, today.month, 5)),
                                  summary=summary, note=_("اكتب فعلي شهر %(m)s لمؤشر «%(k)s».",
                                                          m=dict(MONTHS)[str(month)], k=kpi.name))
            reminded |= kpi
        return reminded


class NffcdGovKpiValue(models.Model):
    _name = "nffcd.gov.kpi.value"
    _description = "الفعلي الشهري للمؤشر"
    _order = "kpi_id, sequence"

    kpi_id = fields.Many2one("nffcd.gov.kpi", string="المؤشر", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="kpi_id.company_id", store=True)
    month = fields.Selection(MONTHS, string="الشهر", required=True)
    sequence = fields.Integer(compute="_compute_sequence", store=True)
    value = fields.Float(string="الفعلي")
    is_set = fields.Boolean(string="متسجل", readonly=True)
    note = fields.Char(string="ملاحظة")
    entered_by_id = fields.Many2one("res.users", string="سجله", readonly=True)

    _unique_month = models.Constraint("UNIQUE(kpi_id, month)", "شهر واحد مرة واحدة لكل مؤشر.")

    @api.depends("month")
    def _compute_sequence(self):
        for line in self:
            line.sequence = int(line.month or 0)

    def write(self, vals):
        if "value" in vals:
            vals = dict(vals, is_set=True, entered_by_id=self.env.user.id)
        res = super().write(vals)
        if "value" in vals:
            for kpi in self.kpi_id:
                month_names = dict(MONTHS)
                for line in self.filtered(lambda l: l.kpi_id == kpi):
                    kpi.sudo().activity_ids.filtered(
                        lambda a: a.summary == _("إدخال فعلي %s", month_names[line.month])).action_done()
        return res
