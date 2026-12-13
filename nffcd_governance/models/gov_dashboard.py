"""Executive dashboard «لوحة المدير التنفيذي» + report helpers (LLD step 7).

A transient record per opening: pick the period (month / quarter / year of the company's fiscal year, default
= the current fiscal year); every number is computed live (sudo, current company) and each card button opens
the matching list. For the ED and the ED office only.

Periodic reports (P4d plan R, 2026-12-04): «طباعة التقرير» prints «تقرير الأداء الدوري»; «إعداد تقرير للمجلس»
creates a memo of type «تقرير أداء للمجلس» with that PDF attached → normal memo flow (office → ED) → on the
ED's approval an agenda line in the board of trustees' next draft meeting → resolutions + follow-up. A daily
cron prepares the draft memo for the technical office on the first day of each fiscal quarter.
"""

import calendar
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

OPEN_MEMO = ("registered", "decision", "paper", "opinion")
PERIODS = [("month", "شهري"), ("quarter", "ربع سنوي"), ("year", "سنوي")]
QUARTERS = [("1", "الربع الأول"), ("2", "الربع الثاني"), ("3", "الربع الثالث"), ("4", "الربع الرابع")]
MONTHS = [("1", "يناير"), ("2", "فبراير"), ("3", "مارس"), ("4", "أبريل"), ("5", "مايو"), ("6", "يونيو"),
          ("7", "يوليو"), ("8", "أغسطس"), ("9", "سبتمبر"), ("10", "أكتوبر"), ("11", "نوفمبر"), ("12", "ديسمبر")]


def fiscal_year_bounds(company, year):
    """(start, end) of the company's fiscal year that ends in `year`."""
    last_month = int(company.fiscalyear_last_month or 12)
    last_day = min(company.fiscalyear_last_day or 31, calendar.monthrange(year, last_month)[1])
    end = date(year, last_month, last_day)
    return end - relativedelta(years=1) + timedelta(days=1), end


def fiscal_year_of(company, day):
    """The `year` (fiscal year end year) that contains `day`."""
    return day.year if day <= fiscal_year_bounds(company, day.year)[1] else day.year + 1


class NffcdGovMemoReport(models.Model):
    _inherit = "nffcd.gov.memo"

    decision_days = fields.Integer(string="أيام حتى القرار", compute="_compute_decision_days", store=True,
                                   aggregator="avg")

    @api.depends("date", "decision_date")
    def _compute_decision_days(self):
        for memo in self:
            memo.decision_days = (memo.decision_date - memo.date).days \
                if memo.decision_date and memo.date else 0


    def _citadel_authority_on_final_approval(self):
        res = super()._citadel_authority_on_final_approval()
        self.filtered(lambda m: m.memo_type == "board_report" and m.state == "in_progress"
                      and not m.agenda_ids)._nffcd_gov_send_to_board()
        return res

    def _nffcd_gov_send_to_board(self):
        """Approved board report → agenda line in the board of trustees' next draft meeting (new one if none)."""
        Meeting = self.env["nffcd.gov.meeting"].sudo()
        for memo in self:
            board = self.env["nffcd.gov.board"]._nffcd_gov_budget_board(memo.company_id)
            if not board:
                memo.message_post(body=_("مفيش مجلس أمناء متسجل للجهة، اعرض التقرير يدويًا."))
                continue
            meeting = Meeting.search([("board_id", "=", board.id), ("state", "=", "draft"),
                                      ("date_start", ">=", fields.Datetime.now())], order="date_start", limit=1)
            if not meeting:
                meeting = Meeting.create({"board_id": board.id})
            agenda = self.env["nffcd.gov.agenda"].sudo().create({
                "meeting_id": meeting.id, "name": memo.subject, "presenter_id": memo.user_id.id,
                "memo_id": memo.id, "sequence": 90,
            })
            files = memo.attachment_ids.sudo()
            if files:
                agenda.attachment_ids = [fields.Command.set(
                    [f.copy({"res_model": "nffcd.gov.agenda", "res_id": agenda.id}).id for f in files])]
            if board.secretary_id:
                meeting.activity_schedule(
                    "mail.mail_activity_data_todo", user_id=board.secretary_id.id,
                    summary=_("تقرير أداء للمجلس"),
                    note=_("«%s» اتضاف لجدول الأعمال. ابعت الدعوة وسجل التوصيات كقرارات من البند.", memo.subject))
            memo.message_post(body=_("اتضاف لجدول أعمال «%(board)s» في «%(meeting)s».",
                                     board=board.name, meeting=meeting.name or meeting.display_name))


class NffcdGovResolutionReport(models.Model):
    _inherit = "nffcd.gov.resolution"

    meeting_date = fields.Datetime(related="meeting_id.date_start", store=True, string="تاريخ الاجتماع")


class NffcdGovDashboard(models.TransientModel):
    _name = "nffcd.gov.dashboard"
    _description = "لوحة المدير التنفيذي"

    company_id = fields.Many2one("res.company", string="الجهة", readonly=True, default=lambda self: self.env.company)
    period = fields.Selection(PERIODS, string="الفترة", required=True, default="year")
    year = fields.Integer(string="السنة المالية", required=True,
                          default=lambda self: self._nffcd_gov_default("year"),
                          help="السنة اللي بتنتهي فيها السنة المالية (مثلاً 2026 = من 1/7/2025 إلى 30/6/2026).")
    quarter = fields.Selection(QUARTERS, string="الربع", default=lambda self: self._nffcd_gov_default("quarter"))
    month = fields.Selection(MONTHS, string="الشهر", default=lambda self: str(fields.Date.context_today(self).month))
    period_label = fields.Char(string="المدة", compute="_compute_period_label")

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
            board.display_name = _("لوحة المدير التنفيذي - %s", board._nffcd_gov_period_name())

    @api.model
    def _nffcd_gov_default(self, what, company=None, day=None):
        company = company or self.env.company
        day = day or fields.Date.context_today(self)
        year = fiscal_year_of(company, day)
        if what == "year":
            return year
        start = fiscal_year_bounds(company, year)[0]
        months = (day.year - start.year) * 12 + day.month - start.month
        return str(months // 3 + 1)

    # ------------------------------------------------------------------ period
    def _nffcd_gov_period(self):
        """(start, end) of the chosen month / quarter / fiscal year."""
        self.ensure_one()
        start, end = fiscal_year_bounds(self.company_id or self.env.company, self.year)
        if self.period == "quarter":
            start = start + relativedelta(months=3 * (int(self.quarter or "1") - 1))
            end = start + relativedelta(months=3) - timedelta(days=1)
        elif self.period == "month":
            month = int(self.month or "1")
            first = date(start.year if month >= start.month else end.year, month, 1)
            start, end = first, first + relativedelta(months=1) - timedelta(days=1)
        return start, end

    def _nffcd_gov_period_name(self):
        """«الربع الأول 2025/2026», «يوليو 2025» or «السنة المالية 2025/2026» (plain year when Jan–Dec)."""
        self.ensure_one()
        start, end = self._nffcd_gov_period()
        fy_start, fy_end = fiscal_year_bounds(self.company_id or self.env.company, self.year)
        fy = str(fy_end.year) if fy_start.year == fy_end.year else "%s/%s" % (fy_start.year, fy_end.year)
        if self.period == "month":
            return "%s %s" % (dict(MONTHS)[str(start.month)], start.year)
        if self.period == "quarter":
            return "%s %s" % (dict(QUARTERS)[self.quarter or "1"], fy)
        return _("السنة المالية %s", fy)

    @api.depends("period", "year", "quarter", "month", "company_id")
    def _compute_period_label(self):
        for board in self:
            start, end = board._nffcd_gov_period()
            board.period_label = _("من %(s)s إلى %(e)s", s=start.strftime("%d/%m/%Y"), e=end.strftime("%d/%m/%Y"))

    # ------------------------------------------------------------------ domains

    def _nffcd_gov_domains(self):
        """Card key → (model, domain); shared by the numbers and the buttons."""
        self.ensure_one()
        start, end = self._nffcd_gov_period()
        company = [("company_id", "=", self.company_id.id)]
        res = company + [("state", "=", "issued"), ("meeting_date", ">=", fields.Datetime.to_datetime(start)),
                         ("meeting_date", "<=", fields.Datetime.to_datetime(end).replace(hour=23, minute=59))]
        memo = company + [("date", ">=", start), ("date", "<=", end)]
        dev = company + [("date", ">=", start), ("date", "<=", end)]
        kpi = company + [("year", "=", end.year)]
        policy = [("company_id", "parent_of", self.company_id.id)]
        return {
            "res_issued": ("nffcd.gov.resolution", res),
            "res_in_progress": ("nffcd.gov.resolution", res + [("execution_state", "=", "in_progress")]),
            "res_late": ("nffcd.gov.resolution", res + [("execution_state", "=", "late")]),
            "res_done": ("nffcd.gov.resolution", res + [("execution_state", "=", "done")]),
            "memo_waiting": ("nffcd.gov.memo", company + [("state", "in", OPEN_MEMO)]),
            "memo_in_progress": ("nffcd.gov.memo", company + [("state", "in", ("assign", "in_progress"))]),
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

    @api.depends("period", "year", "quarter", "month", "company_id")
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

    # ------------------------------------------------------------------ periodic report (plan R2/R3)
    def _nffcd_gov_report_data(self):
        """Lists for «تقرير الأداء الدوري»: late items, KPIs off track, budget per department."""
        self.ensure_one()
        domains = self._nffcd_gov_domains()
        Kpi = self.env["nffcd.gov.kpi"].sudo()
        start, end = self._nffcd_gov_period()
        budgets = self.env["eh.budget.budget"].sudo().search([
            ("company_id", "=", self.company_id.id), ("state", "in", ("confirmed", "revised", "closed")),
            ("date_from", "<=", end), ("date_to", ">=", start)])
        departments = []
        for budget in budgets:
            if hasattr(budget, "nffcd_department_summary"):  # nffcd_accounting_enhancement (optional)
                departments += budget.nffcd_department_summary()
        return {
            "late_res": self.env["nffcd.gov.resolution"].sudo().search(domains["res_late"][1], order="date_due"),
            "late_memos": self.env["nffcd.gov.memo"].sudo().search(domains["memo_late"][1], order="date_due"),
            "open_devs": self.env["nffcd.gov.deviation"].sudo().search(
                [("company_id", "=", self.company_id.id), ("state", "in", ("reported", "correcting"))], order="date"),
            "kpis": Kpi.search(domains["kpi_green"][1][:-1], order="department_id, name"),
            "departments": departments,
        }

    def action_print_report(self):
        self.ensure_one()
        return self.env.ref("nffcd_governance.action_report_gov_dashboard").report_action(self)

    def _nffcd_gov_board_report_memo(self, user):
        """Draft memo «تقرير أداء للمجلس» of the chosen period with the PDF attached."""
        self.ensure_one()
        company = self.company_id
        Department = self.env["hr.department"].sudo()
        department = user.employee_ids.filtered(lambda e: e.company_id == company)[:1].department_id \
            or Department.search([("company_id", "in", (company.id, False)), ("name", "ilike", "المكتب الفني")], limit=1)
        if not department:
            raise UserError(_("المشكلة: مفيش إدارة لمقدم التقرير.\n"
                              "الحل: اربط المستخدم بموظف في إدارة، أو أنشئ إدارة «المكتب الفني»."))
        subject = _("تقرير الأداء: %s", self._nffcd_gov_period_name())
        Memo = self.env["nffcd.gov.memo"].sudo()
        memo = Memo.search([("company_id", "=", company.id), ("memo_type", "=", "board_report"),
                            ("subject", "=", subject), ("state", "!=", "closed")], limit=1)
        if memo:
            return memo
        memo = Memo.with_company(company).create({
            "company_id": company.id, "user_id": user.id, "department_id": department.id,
            "memo_type": "board_report", "subject": subject,
            "body": _("مرفق تقرير الأداء الدوري (%s) للعرض على مجلس الأمناء.", self.period_label),
        })
        pdf = self.env["ir.actions.report"].sudo()._render_qweb_pdf(
            "nffcd_governance.report_gov_dashboard", self.ids)[0]
        attachment = self.env["ir.attachment"].sudo().create({
            "name": "%s.pdf" % subject, "raw": pdf, "mimetype": "application/pdf",
            "res_model": Memo._name, "res_id": memo.id})
        memo.attachment_ids = [fields.Command.link(attachment.id)]
        return memo

    def action_board_report(self):
        self.ensure_one()
        memo = self._nffcd_gov_board_report_memo(self.env.user)
        return {"type": "ir.actions.act_window", "res_model": "nffcd.gov.memo", "view_mode": "form",
                "res_id": memo.id, "target": "current"}

    @api.model
    def _cron_nffcd_gov_quarter_report(self, today=None):
        """First day of each fiscal quarter: draft board report of the quarter that ended, for the office."""
        today = today or fields.Date.context_today(self)
        boards = self.env["nffcd.gov.board"].sudo().search([("approves_budget", "=", True)])
        for company in boards.company_id:
            ended = today - timedelta(days=1)
            year = fiscal_year_of(company, ended)
            quarter = self._nffcd_gov_default("quarter", company, ended)
            start = fiscal_year_bounds(company, year)[0] + relativedelta(months=3 * int(quarter))
            if start != today:
                continue
            office = self.env.ref("nffcd_governance.group_gov_office").sudo().all_user_ids.filtered(
                lambda u: company in u.company_ids and not u.share)[:1]
            if not office:
                continue
            board = self.sudo().with_company(company).create(
                {"company_id": company.id, "period": "quarter", "year": year, "quarter": quarter})
            try:
                memo = board._nffcd_gov_board_report_memo(office)
            except UserError:
                continue
            memo.activity_schedule(
                "mail.mail_activity_data_todo", user_id=office.id, date_deadline=today + timedelta(days=7),
                summary=_("تقرير الربع للمجلس"),
                note=_("راجع «%s» وضيف ملاحظاتك ثم اضغط «إرسال للمكتب الفني».", memo.subject))

    @api.model
    def action_open_dashboard(self):
        board = self.create({})
        return {"type": "ir.actions.act_window", "name": _("لوحة المدير التنفيذي"), "res_model": self._name,
                "view_mode": "form", "res_id": board.id, "target": "current",
                "context": {"form_view_initial_mode": "edit"}}
