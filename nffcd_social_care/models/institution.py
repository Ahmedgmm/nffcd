"""Care institution «مؤسسة رعاية»: profile, capacity, licences, supervision plan, accreditation.

The record belongs to the supervising company (Social Care department). When the
institution is a subsidiary, ``linked_company_id`` points to its company; its
beneficiaries live in that company only (privacy: the central department sees
counts, never names).
"""

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

STATES = [
    ("draft", "مسودة"),
    ("pending", "قيد الاعتماد"),
    ("accredited", "معتمدة"),
    ("suspended", "موقوفة"),
]
FREQUENCIES = [
    ("monthly", "شهري"),
    ("quarterly", "ربع سنوي"),
    ("semiannual", "نصف سنوي"),
    ("annual", "سنوي"),
]
FREQUENCY_MONTHS = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12}
DOC_ALERTS = [("ok", "سارية"), ("warn", "قاربت على الانتهاء"), ("expired", "منتهية / ناقصة")]
PLAN_LEAD_DAYS = 7


class NffcdCareInstitution(models.Model):
    _name = "nffcd.care.institution"
    _description = "مؤسسة رعاية"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "name"
    _check_company_auto = True

    _citadel_guard_fields = {"name", "linked_company_id", "partner_id", "type_id", "capacity"}

    name = fields.Char(string="اسم المؤسسة", required=True, tracking=True)
    code = fields.Char(string="الكود", default="جديد", readonly=True, copy=False)
    company_id = fields.Many2one("res.company", string="الجهة المشرفة", required=True,
                                 default=lambda self: self.env.company)
    linked_company_id = fields.Many2one(
        "res.company", string="الجهة التابعة", tracking=True,
        help="لو المؤسسة جهة تابعة على النظام اختارها هنا. المستفيدين بيتسجلوا جواها بس.")
    partner_id = fields.Many2one("res.partner", string="جهة الاتصال", tracking=True,
                                 help="للمؤسسة اللي مش جهة على النظام. بتتملا لوحدها من الجهة التابعة.")
    type_id = fields.Many2one("nffcd.care.institution.type", string="النوع", required=True, tracking=True)
    service_ids = fields.Many2many("nffcd.care.service", string="الخدمات")
    state_id = fields.Many2one("res.country.state", string="المحافظة",
                               domain="[('country_id.code', '=', 'EG')]")
    address = fields.Char(string="العنوان")
    phone = fields.Char(string="التليفون")
    capacity = fields.Integer(string="الطاقة الاستيعابية", tracking=True)
    manager_user_id = fields.Many2one("res.users", string="مسؤول المؤسسة", tracking=True,
                                      help="بيستلم التوصيات ويتابع تنفيذها.")
    user_id = fields.Many2one("res.users", string="المسؤول بالإدارة", default=lambda self: self.env.user,
                              tracking=True)
    program_ids = fields.Many2many("account.analytic.account", string="البرامج",
                                   domain="[('plan_id', '=', program_plan_id)]")
    program_plan_id = fields.Many2one("account.analytic.plan", compute="_compute_program_plan_id")
    note = fields.Html(string="ملاحظات")
    state = fields.Selection(STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False)
    accreditation_date = fields.Date(string="تاريخ الاعتماد", readonly=True, copy=False, tracking=True)
    active = fields.Boolean(default=True)

    # supervision plan
    visit_frequency = fields.Selection(FREQUENCIES, string="دورية الزيارة", default="quarterly", required=True)
    visitor_user_id = fields.Many2one("res.users", string="أخصائي الفرع", tracking=True,
                                      help="اللي بيعمل الزيارات. النظام بيكلفه بالزيارة لوحده في ميعادها.")
    next_visit_date = fields.Date(string="الزيارة القادمة", tracking=True)

    document_ids = fields.One2many("nffcd.care.document", "institution_id", string="التراخيص والمستندات")
    visit_ids = fields.One2many("nffcd.care.visit", "institution_id", string="الزيارات")
    recommendation_ids = fields.One2many("nffcd.care.recommendation", "institution_id", string="التوصيات")
    beneficiary_ids = fields.One2many("nffcd.care.beneficiary", "institution_id", string="المستفيدين")

    beneficiary_count = fields.Integer(string="عدد المستفيدين", compute="_compute_beneficiaries", store=True)
    occupancy = fields.Float(string="نسبة الإشغال %", compute="_compute_beneficiaries", store=True,
                             aggregator="avg")
    last_visit_date = fields.Date(string="آخر زيارة", compute="_compute_visits", store=True)
    last_score = fields.Float(string="آخر تقييم %", compute="_compute_visits", store=True, aggregator="avg")
    visit_count = fields.Integer(string="الزيارات", compute="_compute_visits", store=True)
    open_recommendation_count = fields.Integer(string="توصيات مفتوحة", compute="_compute_recommendations",
                                               store=True)
    document_alert = fields.Selection(DOC_ALERTS, string="التراخيص", compute="_compute_document_alert",
                                      store=True)

    @api.depends_context("company")
    def _compute_program_plan_id(self):
        plan = self._program_plan()
        for record in self:
            record.program_plan_id = plan

    @api.model
    def _program_plan(self):
        plan = self.env.ref("nffcd_accounting_enhancement.analytic_plan_programs", raise_if_not_found=False)
        if not plan:
            Plan = self.env["account.analytic.plan"].sudo()
            plan = Plan.search([("name", "in", ("البرامج", "Programs"))], limit=1)
            if not plan:
                plan = Plan.create({"name": "البرامج"})
        return plan

    @api.depends("capacity", "beneficiary_ids.state")
    def _compute_beneficiaries(self):
        for record in self:
            count = len(record.sudo().beneficiary_ids.filtered(lambda b: b.state == "active"))
            record.beneficiary_count = count
            record.occupancy = round(count * 100.0 / record.capacity, 1) if record.capacity else 0.0

    @api.depends("visit_ids.state", "visit_ids.date", "visit_ids.score")
    def _compute_visits(self):
        for record in self:
            done = record.visit_ids.filtered(lambda v: v.state in ("done", "approved")).sorted("date")
            record.visit_count = len(done)
            record.last_visit_date = done[-1:].date or False
            record.last_score = done[-1:].score or 0.0

    @api.depends("recommendation_ids.state")
    def _compute_recommendations(self):
        for record in self:
            record.open_recommendation_count = len(record.recommendation_ids.filtered(lambda r: r.state != "done"))

    @api.depends("document_ids.state", "document_ids.type_id", "type_id")
    def _compute_document_alert(self):
        required = self.env["nffcd.care.document.type"].search([("required", "=", True)])
        for record in self:
            docs = record.document_ids
            missing = required - docs.filtered(lambda d: d.state != "expired").type_id
            if missing or "expired" in docs.mapped("state"):
                record.document_alert = "expired"
            elif "warn" in docs.mapped("state"):
                record.document_alert = "warn"
            else:
                record.document_alert = "ok"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("code", "جديد") == "جديد":
                vals["code"] = self.env["ir.sequence"].next_by_code("nffcd.care.institution") or "جديد"
            if vals.get("linked_company_id") and not vals.get("partner_id"):
                vals["partner_id"] = self.env["res.company"].sudo().browse(vals["linked_company_id"]).partner_id.id
        return super().create(vals_list)

    @api.onchange("linked_company_id")
    def _onchange_linked_company_id(self):
        company = self.linked_company_id.sudo()
        if company:
            self.partner_id = company.partner_id.id
            if not self.name:
                self.name = company.name

    def write(self, vals):
        if "state" in vals and not self.env.context.get("nffcd_care_internal"):
            raise UserError(_("المشكلة: الحالة بتتغير بالأزرار بس.\nالحل: استخدم «طلب اعتماد» أو «إيقاف»."))
        if set(vals) & self._citadel_guard_fields and self.filtered(lambda r: r.state == "pending"):
            raise UserError(_(
                "المشكلة: المؤسسة قيد الاعتماد ومينفعش تتعدل بياناتها الأساسية.\n"
                "الحل: استنى قرار المدير، أو اطلب منه الرفض وبعدين «رجوع للمسودة للتعديل»."))
        return super().write(vals)

    # ------------------------------------------------------------------ accreditation
    def _citadel_authority_document_type(self):
        return "care_accreditation"

    def _citadel_authority_requester(self):
        return self.env.user

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({
            "name": self.name,
            "linked_company_id": self.linked_company_id.id,
            "partner_id": self.partner_id.id,
            "type_id": self.type_id.id,
            "capacity": self.capacity,
        })
        return values

    def _check_ready(self):
        self.ensure_one()
        problems = []
        required = self.env["nffcd.care.document.type"].search([("required", "=", True)])
        valid = self.document_ids.filtered(lambda d: d.state != "expired")
        missing = required - valid.type_id
        if missing:
            problems.append(_("مستندات ناقصة أو منتهية: %s", "، ".join(missing.mapped("name"))))
        if not self.visit_ids.filtered(lambda v: v.state in ("done", "approved")):
            problems.append(_("مفيش زيارة دراسة حالة اتعملت للمؤسسة"))
        if problems:
            raise UserError(_(
                "المشكلة: المؤسسة مش جاهزة للاعتماد:\n- %(problems)s\n"
                "الحل: ارفع المستندات في تبويب «التراخيص والمستندات» واعمل زيارة من «زيارة جديدة» وأنهيها، "
                "وبعدين دوس «طلب اعتماد» تاني.", problems="\n- ".join(problems)))

    def action_submit(self):
        for record in self:
            if record.state not in ("draft",):
                continue
            record._check_ready()
            policy = record._citadel_authority_matching_policy(create=False)[0]
            if not policy:
                self.env["citadel.authority.policy"]._nffcd_care_default_policy(record.company_id)
            record._citadel_authority_start(require_policy=True)
            record.with_context(nffcd_care_internal=True).state = "pending"
        return True

    def _citadel_authority_on_final_approval(self):
        for record in self.filtered(lambda r: r.state == "pending"):
            vals = {"state": "accredited", "accreditation_date": fields.Date.context_today(record)}
            if not record.next_visit_date:
                vals["next_visit_date"] = record._next_date(fields.Date.context_today(record))
            record.with_context(nffcd_care_internal=True).write(vals)
            record._citadel_authority_complete()
            record.message_post(body=_("تم اعتماد المؤسسة. الزيارات الدورية هتتعمل لوحدها حسب «خطة الإشراف»."))
        return True

    def action_back_to_draft(self):
        for record in self:
            if record.state != "pending" or record.citadel_authority_state == "pending":
                raise UserError(_("المشكلة: الطلب لسه قيد الاعتماد.\nالحل: استنى قرار المدير، أو اطلب منه الرفض علشان تعدّل."))
            record._citadel_authority_cancel_open()
            record.with_context(nffcd_care_internal=True).state = "draft"
        return True

    def action_suspend(self):
        self._check_manager()
        self.filtered(lambda r: r.state == "accredited").with_context(nffcd_care_internal=True).state = "suspended"
        return True

    def action_resume(self):
        self._check_manager()
        self.filtered(lambda r: r.state == "suspended").with_context(nffcd_care_internal=True).state = "accredited"
        return True

    def _check_manager(self):
        if not self.env.user.has_group("nffcd_social_care.group_care_manager"):
            raise UserError(_("المشكلة: الإجراء ده لمدير الرعاية الاجتماعية بس.\nالحل: اطلبه من مدير الرعاية."))

    # ------------------------------------------------------------------ visits
    def _next_date(self, from_date):
        self.ensure_one()
        return from_date + relativedelta(months=FREQUENCY_MONTHS[self.visit_frequency])

    def action_new_visit(self):
        self.ensure_one()
        visit = self.env["nffcd.care.visit"].create({
            "institution_id": self.id,
            "visitor_id": (self.visitor_user_id or self.env.user).id,
        })
        return {
            "type": "ir.actions.act_window", "res_model": "nffcd.care.visit", "res_id": visit.id,
            "view_mode": "form", "target": "current",
        }

    def _create_planned_visits(self, today=None):
        """Create the planned visit (and its activity) once it is due within PLAN_LEAD_DAYS."""
        today = today or fields.Date.context_today(self)
        Visit = self.env["nffcd.care.visit"]
        for record in self:
            if record.state != "accredited" or not record.next_visit_date:
                continue
            if record.next_visit_date > today + relativedelta(days=PLAN_LEAD_DAYS):
                continue
            if record.visit_ids.filtered(lambda v: v.state == "planned"):
                continue
            Visit.create({
                "institution_id": record.id,
                "date": record.next_visit_date,
                "visitor_id": (record.visitor_user_id or record.user_id).id,
            })

    @api.model
    def _cron_nffcd_care_daily(self):
        documents = self.env["nffcd.care.document"].search([("state", "!=", "expired")])
        documents._refresh_state(alert=True)
        self.search([("state", "=", "accredited")])._create_planned_visits()
        return True

    # ------------------------------------------------------------------ smart buttons / report
    def action_view_visits(self):
        return self._open("nffcd.care.visit", _("الزيارات"))

    def action_view_recommendations(self):
        return self._open("nffcd.care.recommendation", _("التوصيات"))

    def action_view_beneficiaries(self):
        return self._open("nffcd.care.beneficiary", _("المستفيدين"))

    def _open(self, model, name):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": name, "res_model": model,
            "view_mode": "list,form", "domain": [("institution_id", "=", self.id)],
            "context": {"default_institution_id": self.id},
        }

    def _report_visits(self):
        return self.visit_ids.filtered(lambda v: v.state in ("done", "approved")).sorted("date", reverse=True)[:5]
