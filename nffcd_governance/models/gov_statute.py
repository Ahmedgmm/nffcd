"""Statute rules on the board (foundation bylaws, G2).

- «قرار خاص» on an agenda line (statute change / dissolution / merger) → the resolution needs
  ``special_percent`` % of ALL board members (default 75 %, art. 27 + ch. 4).
- Board term: start date + ``term_years`` (default 4, art. 20) → reminder ``term_reminder_days`` before the end.
- Annual meeting (art. 24): within ``agm_months`` after the fiscal-year end (30/6 + 4 → 31/10);
  the auditor report is due ``auditor_days`` before that date (art. 32: ≥ 1 month).
All numbers are board settings (page «خيارات») with the statute values as defaults.
"""

from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gov_board import special_needed

ANNUAL_AGENDA = [
    "الموافقة على الميزانية العمومية والحساب الختامي عن السنة المالية المنتهية",
    "تقرير المدير عن نشاط المؤسسة",
    "تقرير مراقب الحسابات وتعيين مراقب حسابات للعام التالي",
    "اعتماد مشروع الموازنة عن السنة المالية الجديدة",
]


class NffcdGovBoardStatute(models.Model):
    _inherit = "nffcd.gov.board"

    special_percent = fields.Float(string="نسبة القرار الخاص (% من كل الأعضاء)", default=75.0,
                                   help="تعديل النظام الأساسي أو حل المؤسسة أو دمجها. النظام الأساسي: 75%.")
    special_needed = fields.Integer(string="موافقة القرار الخاص", compute="_compute_special_needed")
    term_start = fields.Date(string="بداية الدورة", tracking=True,
                             help="تاريخ تشكيل المجلس. النظام بيحسب نهاية الدورة ويفكّرك قبلها.")
    term_years = fields.Integer(string="مدة الدورة (سنة)", default=4)
    term_end = fields.Date(string="نهاية الدورة", compute="_compute_term_end", store=True)
    term_reminder_days = fields.Integer(string="التذكير قبل نهاية الدورة (يوم)", default=60)
    term_reminded_for = fields.Date(copy=False)
    fy_end_month = fields.Integer(string="شهر نهاية السنة المالية", default=6)
    fy_end_day = fields.Integer(string="يوم نهاية السنة المالية", default=30)
    agm_months = fields.Integer(string="الاجتماع السنوي خلال (شهر بعد نهاية السنة)", default=4)
    agm_reminder_days = fields.Integer(string="التذكير قبل موعد الاجتماع السنوي (يوم)", default=60)
    auditor_days = fields.Integer(string="تقرير مراقب الحسابات قبل الاجتماع (يوم)", default=30)
    agm_deadline = fields.Date(string="آخر موعد للاجتماع السنوي", compute="_compute_agm_deadline")
    agm_reminded_for = fields.Date(copy=False)

    @api.depends("special_percent", "member_ids")
    def _compute_special_needed(self):
        for board in self:
            board.special_needed = special_needed(board.special_percent, len(board.member_ids))

    @api.depends("term_start", "term_years")
    def _compute_term_end(self):
        for board in self:
            board.term_end = board.term_start + relativedelta(years=board.term_years) \
                if board.term_start and board.term_years else False

    def _nffcd_gov_fy_end(self, today):
        """Last fiscal-year end on or before ``today``."""
        self.ensure_one()
        month = min(max(self.fy_end_month or 6, 1), 12)
        day = self.fy_end_day or 30
        end = date(today.year, month, 1) + relativedelta(day=day)
        return end if end <= today else date(today.year - 1, month, 1) + relativedelta(day=day)

    def _nffcd_gov_agm_deadline(self, today=None):
        self.ensure_one()
        today = today or fields.Date.context_today(self)
        fy_end = self._nffcd_gov_fy_end(today)
        return fy_end, fy_end + relativedelta(months=self.agm_months or 4, day=31)

    def _compute_agm_deadline(self):
        for board in self:
            board.agm_deadline = board._nffcd_gov_agm_deadline()[1] if board.board_type == "board" else False

    def _nffcd_gov_notify(self, summary, note, deadline):
        self.ensure_one()
        for user in (self.chairman_id | self.secretary_id):
            self.sudo().activity_schedule("mail.mail_activity_data_todo", date_deadline=deadline,
                                          user_id=user.id, summary=summary, note=note)

    @api.model
    def _cron_nffcd_gov_statute(self, today=None):
        """Daily: board-term end reminder, annual-meeting and auditor-report reminders."""
        today = today or fields.Date.context_today(self)
        boards = self.sudo().search([("board_type", "=", "board")])
        for board in boards:
            if board.term_end and board.term_reminded_for != board.term_end \
                    and today >= board.term_end - relativedelta(days=board.term_reminder_days or 0):
                board._nffcd_gov_notify(
                    _("دورة المجلس تنتهي %s", board.term_end),
                    _("دورة «%(b)s» (%(y)s سنين) بتنتهي يوم %(d)s. جهّز تشكيل المجلس الجديد وبلّغ الجهة الإدارية.",
                      b=board.name, y=board.term_years, d=board.term_end), board.term_end)
                board.term_reminded_for = board.term_end
            fy_end, deadline = board._nffcd_gov_agm_deadline(today)
            if board.agm_reminded_for == deadline or \
                    today < deadline - relativedelta(days=board.agm_reminder_days or 0) or today > deadline:
                continue
            held = self.env["nffcd.gov.meeting"].sudo().search_count([
                ("board_id", "=", board.id), ("is_annual", "=", True), ("state", "!=", "cancelled"),
                ("date_start", ">", fields.Datetime.to_datetime(fy_end))])
            if not held:
                board._nffcd_gov_notify(
                    _("الاجتماع السنوي قبل %s", deadline),
                    _("النظام الأساسي: اجتماع سنوي خلال %(m)s شهور بعد نهاية السنة المالية (%(f)s). "
                      "اعمل اجتماع وعلّم «الاجتماع السنوي».", m=board.agm_months, f=fy_end), deadline)
                auditor_due = deadline - relativedelta(days=board.auditor_days or 0)
                board._nffcd_gov_notify(
                    _("تقرير مراقب الحسابات قبل %s", auditor_due),
                    _("مراقب الحسابات يسلّم تقريره عن الحساب الختامي والميزانية قبل الاجتماع السنوي بـ %s يوم على الأقل.",
                      board.auditor_days), max(auditor_due, today))
            board.agm_reminded_for = deadline
        return boards


class NffcdGovMeetingStatute(models.Model):
    _inherit = "nffcd.gov.meeting"

    is_annual = fields.Boolean(string="الاجتماع السنوي", tracking=True,
                               help="اجتماع الميزانية والحساب الختامي وتقرير مراقب الحسابات. "
                                    "البنود الأربعة بتتضاف لوحدها.")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("is_annual") and not vals.get("agenda_ids"):
                vals["agenda_ids"] = [fields.Command.create({"name": name, "sequence": i})
                                      for i, name in enumerate(ANNUAL_AGENDA, 1)]
        return super().create(vals_list)

    @api.onchange("is_annual")
    def _onchange_is_annual(self):
        if self.is_annual and not self.agenda_ids:
            self.agenda_ids = [fields.Command.create({"name": name, "sequence": i})
                               for i, name in enumerate(ANNUAL_AGENDA, 1)]


class NffcdGovAgendaStatute(models.Model):
    _inherit = "nffcd.gov.agenda"

    special_decision = fields.Boolean(
        string="قرار خاص", help="تعديل النظام الأساسي أو حل المؤسسة أو دمجها: "
                                "لازم يكون في جدول الأعمال قبل الدعوة، ويحتاج موافقة 75% من كل الأعضاء.")

    def _nffcd_gov_check_special(self, meetings):
        late = meetings.filtered(lambda m: m.state not in ("draft",))
        if late and not self.env.context.get("nffcd_gov_unlock"):
            raise UserError(_("المشكلة: «قرار خاص» (تعديل النظام/حل/دمج) لازم يكون في جدول الأعمال قبل إرسال الدعوة.\n"
                              "الحل: اعمل اجتماع جديد وضيف البند ده قبل «إرسال الدعوة»."))

    @api.model_create_multi
    def create(self, vals_list):
        special = [v.get("meeting_id") for v in vals_list if v.get("special_decision")]
        if special:
            self._nffcd_gov_check_special(self.env["nffcd.gov.meeting"].browse(special))
        return super().create(vals_list)

    def write(self, vals):
        if "special_decision" in vals:
            self._nffcd_gov_check_special(self.meeting_id)
        return super().write(vals)


class NffcdGovResolutionStatute(models.Model):
    _inherit = "nffcd.gov.resolution"

    is_special = fields.Boolean(string="قرار خاص", compute="_compute_is_special", store=True, readonly=False,
                                help="يحتاج موافقة نسبة «القرار الخاص» من كل أعضاء المجلس (75%).")

    @api.depends("agenda_id.special_decision")
    def _compute_is_special(self):
        for resolution in self:
            resolution.is_special = resolution.agenda_id.special_decision or resolution.is_special

    def action_open_voting(self):
        for resolution in self.filtered("is_special"):
            board = resolution.board_id
            need = special_needed(board.special_percent, len(board.member_ids))
            voters = resolution.meeting_id.attendance_ids.filtered(lambda a: a.status in ("present", "proxy"))
            if len(voters) < need:
                raise UserError(_("المشكلة: القرار ده «قرار خاص» ومحتاج موافقة %(n)s عضو (%(p)s%% من %(m)s)، "
                                  "والحاضرين %(v)s بس.\nالحل: أجّل البند لاجتماع يحضره %(n)s عضو على الأقل.",
                                  n=need, p=int(board.special_percent), m=len(board.member_ids), v=len(voters)))
        return super().action_open_voting()
