"""Board approval of the budget «اعتماد المجلس للموازنة».

The company's budget board (default: every «مجلس أمناء», option «يعتمد الموازنة» on the board) must
issue a resolution before a budget of that company can be confirmed:
budget «رفع للمجلس» → agenda line in the board's next draft meeting (or a new one) → the secretary adds
the resolution from that line → vote → «صادر» → the budget manager presses «تأكيد».
A rejected resolution, or a budget total changed after approval, needs «رفع للمجلس» again.
No board with the option in the company = no board step (the switch per company).
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import format_amount

BOARD_STATUS = [
    ("not_needed", "لا تحتاج اعتماد المجلس"),
    ("to_submit", "لم ترفع للمجلس"),
    ("on_agenda", "على جدول أعمال المجلس"),
    ("approved", "اعتمدها المجلس"),
    ("rejected", "رفضها المجلس"),
    ("changed", "اتغيرت بعد اعتماد المجلس"),
]


class NffcdGovBoardBudget(models.Model):
    _inherit = "nffcd.gov.board"

    approves_budget = fields.Boolean(
        string="يعتمد الموازنة", compute="_compute_approves_budget", store=True, readonly=False,
        help="الموازنات في الجهة دي مش بتتأكد غير بعد قرار صادر من المجلس ده. "
             "شيل العلامة لو الجهة مش محتاجة اعتماد المجلس.")

    @api.depends("board_type")
    def _compute_approves_budget(self):
        for board in self:
            board.approves_budget = board.board_type == "board"

    @api.model
    def _nffcd_gov_budget_board(self, company):
        return self.sudo().search([("company_id", "=", company.id), ("approves_budget", "=", True)], limit=1)


class NffcdGovAgendaBudget(models.Model):
    _inherit = "nffcd.gov.agenda"

    budget_id = fields.Many2one("eh.budget.budget", string="الموازنة", ondelete="set null", index=True,
                                readonly=True)


class NffcdGovResolutionBudget(models.Model):
    _inherit = "nffcd.gov.resolution"

    budget_id = fields.Many2one(related="agenda_id.budget_id", store=True, string="الموازنة", index=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        agenda_id = res.get("agenda_id") or self.env.context.get("default_agenda_id")
        budget = self.env["nffcd.gov.agenda"].sudo().browse(agenda_id).budget_id if agenda_id else False
        if budget and "text" in fields_list and not res.get("text"):
            res["text"] = budget._nffcd_gov_resolution_text()
        return res

    def action_close_voting(self):
        res = super().action_close_voting()
        for resolution in self.sudo().filtered("budget_id"):
            resolution.budget_id._nffcd_gov_board_decided(resolution)
        return res


class EhBudgetBoard(models.Model):
    _inherit = "eh.budget.budget"

    nffcd_gov_agenda_id = fields.Many2one("nffcd.gov.agenda", string="بند المجلس", readonly=True, copy=False)
    nffcd_gov_resolution_id = fields.Many2one("nffcd.gov.resolution", string="قرار المجلس", readonly=True,
                                              copy=False)
    nffcd_gov_approved_total = fields.Monetary(string="الإجمالي المعتمد من المجلس", readonly=True, copy=False,
                                               currency_field="currency_id")
    nffcd_gov_board_status = fields.Selection(BOARD_STATUS, string="اعتماد المجلس",
                                              compute="_compute_nffcd_gov_board_status")

    @api.depends("state", "company_id", "total_budgeted", "nffcd_gov_agenda_id", "nffcd_gov_resolution_id.state",
                 "nffcd_gov_approved_total")
    def _compute_nffcd_gov_board_status(self):
        Board = self.env["nffcd.gov.board"]
        for budget in self:
            resolution = budget.sudo().nffcd_gov_resolution_id
            if resolution.state == "issued":
                same = budget.currency_id.compare_amounts(budget.total_budgeted, budget.nffcd_gov_approved_total) == 0
                status = "approved" if same or budget.state != "draft" else "changed"
            elif resolution.state == "rejected":
                status = "rejected"
            elif budget.state != "draft" or not Board._nffcd_gov_budget_board(budget.company_id):
                status = "not_needed"
            elif budget.sudo().nffcd_gov_agenda_id:
                status = "on_agenda"
            else:
                status = "to_submit"
            budget.nffcd_gov_board_status = status

    def _nffcd_gov_resolution_text(self):
        self.ensure_one()
        return _("اعتماد الموازنة «%(name)s» للفترة من %(start)s إلى %(end)s بإجمالي %(total)s",
                 name=self.name, start=self.date_from.strftime("%d/%m/%Y"), end=self.date_to.strftime("%d/%m/%Y"),
                 total=format_amount(self.env, self.total_budgeted, self.currency_id))

    def action_nffcd_gov_submit_board(self):
        """«رفع للمجلس»: agenda line in the board's next draft meeting (new meeting if none)."""
        Meeting = self.env["nffcd.gov.meeting"].sudo()
        for budget in self:
            budget._eh_require_budget_manager()
            if budget.state != "draft":
                raise UserError(_("المشكلة: الموازنة اتأكدت قبل كده.\nالحل: مفيش حاجة مطلوبة، الموازنة شغالة."))
            if budget.nffcd_gov_board_status not in ("to_submit", "rejected", "changed"):
                raise UserError(_("المشكلة: الموازنة مرفوعة للمجلس أو مش محتاجة اعتماده.\nالحل: شوف «اعتماد المجلس» فوق: لو «على جدول أعمال المجلس» استنى القرار."))
            if not budget.line_ids:
                raise UserError(_("المشكلة: الموازنة فاضية.\nالحل: ضيف البنود ثم «رفع للمجلس»."))
            board = self.env["nffcd.gov.board"]._nffcd_gov_budget_board(budget.company_id)
            meeting = Meeting.search([("board_id", "=", board.id), ("state", "=", "draft"),
                                      ("date_start", ">=", fields.Datetime.now())], order="date_start", limit=1)
            if not meeting:
                meeting = Meeting.create({"board_id": board.id})
            agenda = self.env["nffcd.gov.agenda"].sudo().create({
                "meeting_id": meeting.id,
                "name": _("اعتماد الموازنة: %s", budget.name),
                "presenter_id": self.env.user.id,
                "budget_id": budget.id,
                "sequence": 100,
            })
            budget.sudo().write({"nffcd_gov_agenda_id": agenda.id, "nffcd_gov_resolution_id": False,
                                 "nffcd_gov_approved_total": 0.0})
            meeting.activity_schedule(
                "mail.mail_activity_data_todo", user_id=board.secretary_id.id,
                summary=_("بند موازنة جديد"),
                note=_("الموازنة «%s» اترفعت للمجلس. ابعت الدعوة وضيف القرار من البند.", budget.name))
            budget.message_post(body=_("اترفعت للمجلس «%(board)s» في «%(meeting)s».",
                                       board=board.name, meeting=meeting.name or meeting.display_name))
        return True

    def _nffcd_gov_board_decided(self, resolution):
        for budget in self:
            if resolution.state == "issued":
                budget.sudo().write({"nffcd_gov_resolution_id": resolution.id,
                                     "nffcd_gov_approved_total": budget.total_budgeted})
                note = _("المجلس اعتمد الموازنة بالقرار %s. مدير المحاسبة يضغط «تأكيد».", resolution.name)
            else:
                budget.sudo().write({"nffcd_gov_resolution_id": resolution.id})
                note = _("المجلس رفض الموازنة (القرار %s). عدّلها ثم «رفع للمجلس» تاني.", resolution.name)
            budget.sudo().message_post(body=note, message_type="comment", subtype_xmlid="mail.mt_comment",
                                       partner_ids=budget.create_uid.partner_id.ids)

    def action_open_nffcd_gov_resolution(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "nffcd.gov.resolution", "view_mode": "form",
                "res_id": self.nffcd_gov_resolution_id.id}

    def action_confirm(self):
        for budget in self.filtered(lambda b: b.state == "draft"):
            status = budget.nffcd_gov_board_status
            if status in ("not_needed", "approved"):
                continue
            problem = {
                "to_submit": _("الموازنة «%s» محتاجة اعتماد مجلس الأمناء الأول."),
                "on_agenda": _("الموازنة «%s» على جدول أعمال المجلس ولسه ما صدرش قرار."),
                "rejected": _("المجلس رفض الموازنة «%s»."),
                "changed": _("الموازنة «%s» اتغيرت بعد اعتماد المجلس."),
            }[status] % budget.name
            raise UserError(_("المشكلة: %s\nالحل: اضغط «رفع للمجلس» وبعد ما القرار يبقى «صادر» اضغط «تأكيد».",
                              problem) if status != "on_agenda" else
                            _("المشكلة: %s\nالحل: استنى قرار المجلس «صادر» ثم اضغط «تأكيد».", problem))
        return super().action_confirm()
