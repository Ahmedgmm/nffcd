"""Supervision visit «زيارة إشراف» (done by the branch social worker) and recommendations."""

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

VISIT_STATES = [("planned", "مخططة"), ("done", "تمت"), ("approved", "معتمدة")]
RECO_STATES = [("open", "مفتوحة"), ("progress", "قيد التنفيذ"), ("done", "منفذة")]


class NffcdCareVisit(models.Model):
    _name = "nffcd.care.visit"
    _description = "زيارة إشراف"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"

    name = fields.Char(string="رقم الزيارة", default="جديد", readonly=True, copy=False)
    institution_id = fields.Many2one("nffcd.care.institution", string="المؤسسة", required=True,
                                     ondelete="cascade", index=True, tracking=True)
    company_id = fields.Many2one(related="institution_id.company_id", store=True)
    type_id = fields.Many2one(related="institution_id.type_id", store=True)
    state_id = fields.Many2one(related="institution_id.state_id", string="المحافظة", store=True)
    date = fields.Date(string="تاريخ الزيارة", required=True, default=fields.Date.context_today, tracking=True)
    visitor_id = fields.Many2one("res.users", string="أخصائي الفرع", required=True,
                                 default=lambda self: self.env.user, tracking=True)
    survey_id = fields.Many2one("survey.survey", string="نموذج التقييم", default=lambda self: self._default_survey())
    survey_title = fields.Char(string="نموذج التقييم", compute="_compute_survey_info", compute_sudo=True)
    user_input_id = fields.Many2one("survey.user_input", string="إجابات النموذج", readonly=True, copy=False)
    survey_done = fields.Boolean(string="النموذج اتملى", compute="_compute_survey_info", compute_sudo=True)
    score = fields.Float(string="التقييم %", readonly=True, copy=False, tracking=True, aggregator="avg")
    gps_location = fields.Char(string="الموقع (GPS)", copy=False)
    photo_ids = fields.Many2many("ir.attachment", "nffcd_care_visit_photo_rel", "visit_id", "attachment_id",
                                 string="الصور")
    notes = fields.Html(string="ملاحظات الزيارة")
    recommendation_ids = fields.One2many("nffcd.care.recommendation", "visit_id", string="التوصيات")
    state = fields.Selection(VISIT_STATES, string="الحالة", default="planned", required=True, tracking=True,
                             copy=False)
    approved_by_id = fields.Many2one("res.users", string="اعتمد التقرير", readonly=True, copy=False)

    @api.model
    def _default_survey(self):
        institution = self.env["nffcd.care.institution"].browse(self.env.context.get("default_institution_id"))
        return (institution.type_id.survey_id
                or self.env.ref("nffcd_social_care.survey_care_quality", raise_if_not_found=False))

    @api.depends("survey_id", "user_input_id.state")
    def _compute_survey_info(self):
        for visit in self:
            visit.survey_title = visit.survey_id.title or False
            visit.survey_done = visit.user_input_id.state == "done"

    @api.onchange("institution_id")
    def _onchange_institution_id(self):
        if self.institution_id.type_id.survey_id:
            self.survey_id = self.institution_id.type_id.survey_id
        if self.institution_id.visitor_user_id:
            self.visitor_id = self.institution_id.visitor_user_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "جديد") == "جديد":
                vals["name"] = self.env["ir.sequence"].next_by_code("nffcd.care.visit") or "جديد"
            if "survey_id" not in vals and vals.get("institution_id"):
                institution = self.env["nffcd.care.institution"].browse(vals["institution_id"])
                survey = institution.type_id.survey_id or self._default_survey()
                vals["survey_id"] = survey.id if survey else False
        visits = super().create(vals_list)
        for visit in visits:
            if visit.visitor_id and visit.visitor_id != self.env.user:
                visit.activity_schedule(
                    "mail.mail_activity_data_todo", date_deadline=visit.date, user_id=visit.visitor_id.id,
                    summary=_("زيارة إشراف: %s", visit.institution_id.name),
                    note=_("افتح الزيارة واملا «نموذج التقييم» وصوّر وسجّل الموقع، وبعدين «إنهاء الزيارة»."),
                )
        return visits

    def _check_editable(self):
        for visit in self:
            if visit.state == "approved":
                raise UserError(_("المشكلة: تقرير الزيارة اتعتمد.\nالحل: مينفعش يتعدل؛ اعمل زيارة جديدة لو محتاج."))

    def action_open_survey(self):
        """Open the evaluation form for the current user (a new answer if needed)."""
        self.ensure_one()
        self._check_editable()
        if not self.survey_id:
            raise UserError(_("المشكلة: مفيش نموذج تقييم للزيارة.\nالحل: اطلب من مدير الرعاية يحدد نموذج لنوع المؤسسة."))
        answer = self.sudo().user_input_id
        if not answer or answer.survey_id != self.survey_id or answer.partner_id != self.env.user.partner_id:
            answer = self.survey_id.sudo()._create_answer(user=self.env.user, check_attempts=False)
            self.sudo().user_input_id = answer
        url = answer.get_print_url() if answer.state == "done" else answer.get_start_url()
        return {"type": "ir.actions.act_url", "url": url, "target": "new"}

    def action_done(self):
        for visit in self:
            if visit.state != "planned":
                continue
            if visit.survey_id and not visit.survey_done:
                raise UserError(_(
                    "المشكلة: نموذج التقييم لسه متملاش.\n"
                    "الحل: دوس «نموذج التقييم» واملاه لآخره ودوس «إرسال»، وبعدين «إنهاء الزيارة»."))
            visit.write({"state": "done", "score": visit.sudo().user_input_id.scoring_percentage or 0.0})
            visit.activity_ids.action_feedback(feedback=_("تمت الزيارة."))
            institution = visit.institution_id.sudo()
            if not institution.next_visit_date or institution.next_visit_date <= visit.date + timedelta(days=7):
                institution.next_visit_date = institution._next_date(visit.date)
            reviewers = institution.user_id | institution.create_uid
            reviewer = reviewers.filtered(lambda u: u != self.env.user)[:1] or reviewers[:1]
            visit.activity_schedule(
                "mail.mail_activity_data_todo", user_id=reviewer.id,
                summary=_("مراجعة واعتماد تقرير زيارة: %s", institution.name),
            )
        return True

    def action_approve(self):
        if not self.env.user.has_group("nffcd_social_care.group_care_officer"):
            raise UserError(_("المشكلة: اعتماد التقرير لإدارة الرعاية الاجتماعية.\nالحل: اطلبه من موظف أو مدير الرعاية."))
        for visit in self.filtered(lambda v: v.state == "done"):
            visit.write({"state": "approved", "approved_by_id": self.env.user.id})
            visit.activity_ids.action_feedback(feedback=_("اتعتمد التقرير."))
        return True

    def action_reopen(self):
        for visit in self.filtered(lambda v: v.state == "done"):
            visit.state = "planned"
        return True

    def write(self, vals):
        if set(vals) - {"state", "approved_by_id", "activity_ids", "message_follower_ids"}:
            self.filtered(lambda v: v.state == "approved")._check_editable()
        return super().write(vals)


class NffcdCareRecommendation(models.Model):
    _name = "nffcd.care.recommendation"
    _description = "توصية"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "due_date, id"

    name = fields.Text(string="التوصية", required=True)
    visit_id = fields.Many2one("nffcd.care.visit", string="الزيارة", ondelete="cascade", index=True)
    institution_id = fields.Many2one("nffcd.care.institution", string="المؤسسة", required=True,
                                     ondelete="cascade", index=True,
                                     compute="_compute_institution_id", store=True, readonly=False,
                                     precompute=True)
    company_id = fields.Many2one(related="institution_id.company_id", store=True)
    owner_id = fields.Many2one("res.users", string="المسؤول عن التنفيذ", tracking=True)
    due_date = fields.Date(string="آخر ميعاد", tracking=True)
    state = fields.Selection(RECO_STATES, string="الحالة", default="open", required=True, tracking=True)
    is_late = fields.Boolean(string="متأخرة", compute="_compute_is_late")
    done_note = fields.Text(string="اللي اتعمل")

    @api.depends("visit_id")
    def _compute_institution_id(self):
        for reco in self:
            if reco.visit_id:
                reco.institution_id = reco.visit_id.institution_id

    @api.depends("due_date", "state")
    def _compute_is_late(self):
        today = fields.Date.context_today(self)
        for reco in self:
            reco.is_late = reco.state != "done" and bool(reco.due_date) and reco.due_date < today

    @api.model_create_multi
    def create(self, vals_list):
        recos = super().create(vals_list)
        for reco in recos:
            if not reco.owner_id:
                reco.owner_id = reco.institution_id.manager_user_id
            if reco.owner_id:
                reco.activity_schedule(
                    "mail.mail_activity_data_todo", date_deadline=reco.due_date or fields.Date.context_today(reco),
                    user_id=reco.owner_id.id, summary=_("توصية للتنفيذ: %s", reco.institution_id.name),
                    note=reco.name,
                )
        return recos

    def action_progress(self):
        self.filtered(lambda r: r.state == "open").state = "progress"
        return True

    def action_mark_done(self):
        for reco in self.filtered(lambda r: r.state != "done"):
            reco.state = "done"
            reco.activity_ids.action_feedback(feedback=_("تم التنفيذ."))
        return True
