"""Executive dashboard «لوحة المدير التنفيذي» + report helpers (LLD step 7).

A transient record per opening: pick the year (default = this year); every number is computed live (sudo,
current company) and each card button opens the matching list. For the ED and the ED office only.
"""

from datetime import date

from odoo import _, api, fields, models

OPEN_MEMO = ("registered", "decision")


class NffcdGovMemoReport(models.Model):
    _inherit = "nffcd.gov.memo"

    decision_days = fields.Integer(string="أيام حتى القرار", compute="_compute_decision_days", store=True,
                                   aggregator="avg")

    @api.depends("date", "decision_date")
    def _compute_decision_days(self):
        for memo in self:
            memo.decision_days = (memo.decision_date - memo.date).days \
                if memo.decision_date and memo.date else 0


class NffcdGovResolutionReport(models.Model):
    _inherit = "nffcd.gov.resolution"

    meeting_date = fields.Datetime(related="meeting_id.date_start", store=True, string="تاريخ الاجتماع")


class NffcdGovDashboard(models.TransientModel):
    _name = "nffcd.gov.dashboard"
    _description = "لوحة المدير التنفيذي"

    year = fields.Integer(string="السنة", required=True, default=lambda self: fields.Date.context_today(self).year)
    company_id = fields.Many2one("res.company", string="الجهة", readonly=True, default=lambda self: self.env.company)

    res_issued = fields.Integer(string="قرارات صادرة", compute="_compute_numbers")
    res_in_progress = fields.Integer(string="قيد التنفيذ", compute="_compute_numbers")
    res_late = fields.Integer(string="متأخرة", compute="_compute_numbers")
    res_done = fields.Integer(string="منفذة", compute="_compute_numbers")
    res_rate = fields.Integer(string="نسبة التنفيذ %", compute="_compute_numbers")
    res_on_time = fields.Integer(string="نُفذ في موعده %", compute="_compute_numbers")

    memo_waiting = fields.Integer(string="تنتظر القرار", compute="_compute_numbers")
    memo_in_progress = fields.Integer(string="قيد التنفيذ", compute="_compute_numbers")
    memo_late = fields.Integer(string="متأخرة", compute="_compute_numbers")
    memo_closed = fields.Integer(string="مغلقة", compute="_compute_numbers")

    dev_open = fields.Integer(string="بلاغات مفتوحة", compute="_compute_numbers")
    dev_correcting = fields.Integer(string="قيد التصحيح", compute="_compute_numbers")
    dev_late = fields.Integer(string="متأخر", compute="_compute_numbers")
    dev_high = fields.Integer(string="جسيم مفتوح", compute="_compute_numbers")

    kpi_green = fields.Integer(string="على المسار", compute="_compute_numbers")
    kpi_yellow = fields.Integer(string="تحت الملاحظة", compute="_compute_numbers")
    kpi_red = fields.Integer(string="متأخر", compute="_compute_numbers")
    kpi_none = fields.Integer(string="لا توجد قيم", compute="_compute_numbers")

    pol_active = fields.Integer(string="سياسات سارية", compute="_compute_numbers")
    pol_approval = fields.Integer(string="قيد الاعتماد", compute="_compute_numbers")

    currency_id = fields.Many2one(related="company_id.currency_id")
    budget_total = fields.Monetary(string="الموازنة المعتمدة", compute="_compute_numbers")
    budget_actual = fields.Monetary(string="الفعلي", compute="_compute_numbers")
    budget_rate = fields.Integer(string="نسبة الصرف %", compute="_compute_numbers")

    ed_decided = fields.Integer(string="مذكرات اتقرر فيها", compute="_compute_numbers")
    ed_avg_days = fields.Float(string="متوسط أيام القرار", compute="_compute_numbers", digits=(16, 1))
    ed_dev_decided = fields.Integer(string="قرارات تصحيحية", compute="_compute_numbers")

    def _compute_display_name(self):
        for board in self:
            board.display_name = _("لوحة المدير التنفيذي %s", board.year)

    # ------------------------------------------------------------------ domains
    def _nffcd_gov_period(self):
        self.ensure_one()
        return date(self.year, 1, 1), date(self.year, 12, 31)

    def _nffcd_gov_domains(self):
        """Card key → (model, domain); shared by the numbers and the buttons."""
        self.ensure_one()
        start, end = self._nffcd_gov_period()
        company = [("company_id", "=", self.company_id.id)]
        res = company + [("state", "=", "issued"), ("meeting_date", ">=", fields.Datetime.to_datetime(start)),
                         ("meeting_date", "<=", fields.Datetime.to_datetime(end).replace(hour=23, minute=59))]
        memo = company + [("date", ">=", start), ("date", "<=", end)]
        dev = company + [("date", ">=", start), ("date", "<=", end)]
        kpi = company + [("year", "=", self.year)]
        policy = [("company_id", "parent_of", self.company_id.id)]
        return {
            "res_issued": ("nffcd.gov.resolution", res),
            "res_in_progress": ("nffcd.gov.resolution", res + [("execution_state", "=", "in_progress")]),
            "res_late": ("nffcd.gov.resolution", res + [("execution_state", "=", "late")]),
            "res_done": ("nffcd.gov.resolution", res + [("execution_state", "=", "done")]),
            "memo_waiting": ("nffcd.gov.memo", company + [("state", "in", OPEN_MEMO)]),
            "memo_in_progress": ("nffcd.gov.memo", company + [("state", "=", "in_progress")]),
            "memo_late": ("nffcd.gov.memo", company + [("state", "=", "in_progress"), ("is_late", "=", True)]),
            "memo_closed": ("nffcd.gov.memo", memo + [("state", "=", "closed")]),
            "dev_open": ("nffcd.gov.deviation", company + [("state", "=", "reported")]),
            "dev_correcting": ("nffcd.gov.deviation", company + [("state", "=", "correcting")]),
            "dev_late": ("nffcd.gov.deviation", company + [("state", "=", "correcting"), ("is_late", "=", True)]),
            "dev_high": ("nffcd.gov.deviation", company + [("state", "in", ("reported", "correcting")),
                                                           ("severity", "=", "high")]),
            "kpi_green": ("nffcd.gov.kpi", kpi + [("status", "=", "green")]),
            "kpi_yellow": ("nffcd.gov.kpi", kpi + [("status", "=", "yellow")]),
            "kpi_red": ("nffcd.gov.kpi", kpi + [("status", "=", "red")]),
            "kpi_none": ("nffcd.gov.kpi", kpi + [("status", "=", "none")]),
            "pol_active": ("nffcd.gov.policy", policy + [("state", "=", "active")]),
            "pol_approval": ("nffcd.gov.policy", policy + [("state", "=", "approval")]),
            "ed_decided": ("nffcd.gov.memo", memo + [("decision_date", "!=", False),
                                                     ("decision", "in", ("approve", "route", "reject"))]),
            "ed_dev_decided": ("nffcd.gov.deviation", dev + [("decision_date", "!=", False)]),
        }

    @api.depends("year", "company_id")
    def _compute_numbers(self):
        for board in self:
            domains = board._nffcd_gov_domains()
            for key, (model, domain) in domains.items():
                board[key] = self.env[model].sudo().with_context(active_test=True).search_count(domain)
            executed = board.res_done + board.res_in_progress + board.res_late
            board.res_rate = round(board.res_done * 100.0 / executed) if executed else 0
            done = self.env["nffcd.gov.resolution"].sudo().search(
                domains["res_done"][1]).filtered(lambda r: r.done_date and r.date_due)
            on_time = done.filtered(lambda r: r.done_date <= r.date_due)
            board.res_on_time = round(len(on_time) * 100.0 / len(done)) if done else 0
            decided = self.env["nffcd.gov.memo"].sudo().search(domains["ed_decided"][1])
            board.ed_avg_days = round(sum(decided.mapped("decision_days")) / len(decided), 1) if decided else 0.0
            board._nffcd_gov_budget_numbers()

    def _nffcd_gov_budget_numbers(self):
        """Confirmed / revised budgets of the company that cover part of the year."""
        self.ensure_one()
        start, end = self._nffcd_gov_period()
        budgets = self.env["eh.budget.budget"].sudo().search([
            ("company_id", "=", self.company_id.id), ("state", "in", ("confirmed", "revised", "closed")),
            ("date_from", "<=", end), ("date_to", ">=", start)])
        self.budget_total = sum(budgets.mapped("total_budgeted"))
        self.budget_actual = sum(budgets.mapped("total_actual"))
        self.budget_rate = round(self.budget_actual * 100.0 / self.budget_total) if self.budget_total else 0

    # ------------------------------------------------------------------ buttons
    def action_open_card(self):
        self.ensure_one()
        key = self.env.context.get("card")
        model, domain = self._nffcd_gov_domains()[key]
        return {
            "type": "ir.actions.act_window", "name": self._fields[key].string, "res_model": model,
            "view_mode": "list,form", "views": [(False, "list"), (False, "form")], "domain": domain,
            "context": {"create": False},
        }

    def action_refresh(self):
        return True

    @api.model
    def action_open_dashboard(self):
        board = self.create({})
        return {"type": "ir.actions.act_window", "name": _("لوحة المدير التنفيذي"), "res_model": self._name,
                "view_mode": "form", "res_id": board.id, "target": "current",
                "context": {"form_view_initial_mode": "edit"}}
