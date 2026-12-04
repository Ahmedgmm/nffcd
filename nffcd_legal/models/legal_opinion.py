"""Legal opinion request «طلب رأي قانوني»: request → study → memo → binding opinion (Authority).

Any employee asks; a lawyer takes it, writes the memo; the legal manager approves it
(default Authority policy) and it becomes a binding opinion. Reply deadline = request
date + company setting (default 7 days); late requests show a red badge.
"""

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import is_html_empty

STATES = [
    ("new", "طلب جديد"),
    ("study", "قيد الدراسة"),
    ("memo", "مذكرة للاعتماد"),
    ("binding", "رأي ملزم"),
    ("cancel", "ملغي"),
]


class NffcdLegalOpinion(models.Model):
    _name = "nffcd.legal.opinion"
    _description = "طلب رأي قانوني"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    _citadel_guard_fields = {"memo", "subject"}
    _citadel_auto_execute = True

    name = fields.Char(string="رقم الطلب", default="جديد", readonly=True, copy=False)
    subject = fields.Char(string="الموضوع", required=True, tracking=True)
    question = fields.Text(string="السؤال / الطلب", required=True)
    requested_by_id = fields.Many2one("res.users", string="مقدم الطلب", required=True, readonly=True,
                                      default=lambda self: self.env.user)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, default=lambda self: self.env.company)
    date = fields.Date(string="تاريخ الطلب", required=True, readonly=True, default=fields.Date.context_today)
    deadline = fields.Date(string="آخر موعد للرد", compute="_compute_deadline", store=True)
    is_late = fields.Boolean(string="متأخر", compute="_compute_is_late")
    user_id = fields.Many2one("res.users", string="المستشار القانوني", tracking=True, readonly=True)
    partner_id = fields.Many2one("res.partner", string="الطرف المعني")
    contract_id = fields.Many2one("nffcd.legal.contract", string="العقد المعني", check_company=True)
    memo = fields.Html(string="المذكرة / الرأي")
    opinion_date = fields.Date(string="تاريخ الرأي الملزم", readonly=True, copy=False)
    state = fields.Selection(STATES, string="الحالة", default="new", required=True, tracking=True, copy=False)

    @api.depends("date", "company_id.nffcd_legal_opinion_days")
    def _compute_deadline(self):
        for opinion in self:
            days = opinion.company_id.nffcd_legal_opinion_days or 7
            opinion.deadline = opinion.date and opinion.date + timedelta(days=days)

    def _compute_is_late(self):
        today = fields.Date.context_today(self)
        for opinion in self:
            opinion.is_late = bool(opinion.state in ("new", "study", "memo") and opinion.deadline
                                   and opinion.deadline < today)

    @api.model_create_multi
    def create(self, vals_list):
        opinions = super().create(vals_list)
        managers = self.env.ref("nffcd_legal.group_legal_manager").sudo().all_user_ids
        for opinion in opinions:
            opinion.name = self.env["ir.sequence"].with_company(opinion.company_id).next_by_code(
                "nffcd.legal.opinion") or "/"
            users = managers.filtered(lambda u: opinion.company_id in u.company_ids and not u.share)
            if users:
                opinion.sudo().message_subscribe(partner_ids=users.partner_id.ids)
        return opinions

    def _check_legal(self):
        if not self.env.user.has_group("nffcd_legal.group_legal_user"):
            raise UserError(_("المشكلة: هذه الخطوة للشئون القانونية فقط.\nالحل: انتظر رد المستشار القانوني."))

    def action_start(self):
        self._check_legal()
        for opinion in self:
            if opinion.state != "new":
                raise UserError(_("المشكلة: الطلب ليس جديداً."))
            opinion.write({"state": "study", "user_id": opinion.user_id.id or self.env.user.id})
        return True

    def action_submit_memo(self):
        self._check_legal()
        for opinion in self:
            if opinion.state != "study":
                raise UserError(_("المشكلة: الطلب ليس قيد الدراسة."))
            if is_html_empty(opinion.memo):
                raise UserError(_("المشكلة: المذكرة فاضية.\nالحل: اكتب «المذكرة / الرأي» ثم اضغط «إرسال للاعتماد»."))
            if not opinion._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._nffcd_legal_default_policy(opinion.company_id, "legal_opinion")
            opinion.state = "memo"
            opinion._citadel_authority_start(require_policy=True)
        return True

    def action_back_to_study(self):
        self._check_legal()
        for opinion in self:
            if opinion.state != "memo" or opinion.citadel_authority_state == "pending":
                raise UserError(_("المشكلة: المذكرة لا تزال عند المعتمد.\nالحل: انتظر قراره."))
            opinion._citadel_authority_cancel_open()
            opinion.state = "study"
        return True

    def action_cancel(self):
        for opinion in self:
            if opinion.state in ("binding", "cancel"):
                raise UserError(_("المشكلة: لا يُلغى رأي ملزم صدر بالفعل."))
            if self.env.user != opinion.requested_by_id:
                opinion._check_legal()
            opinion._citadel_authority_cancel_open()
            opinion.state = "cancel"
        return True

    # ------------------------------------------------------------------ approval
    def _citadel_authority_document_type(self):
        return "legal_opinion"

    def _citadel_authority_amount(self):
        return 0.0

    def _citadel_authority_requester(self):
        return self.user_id or self.create_uid

    def _citadel_authority_on_final_approval(self):
        today = fields.Date.context_today(self)
        for opinion in self.filtered(lambda o: o.state == "memo"):
            opinion.write({"state": "binding", "opinion_date": today})
            opinion._citadel_authority_complete()
            opinion.sudo().message_post(
                body=_("صدر الرأي القانوني الملزم في «%s». تقدر تشوفه في خانة «المذكرة / الرأي».", opinion.subject),
                partner_ids=opinion.requested_by_id.partner_id.ids)
        return True
