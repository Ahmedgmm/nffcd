"""Field visit «زيارة ميدانية» on a funding request (mobile-friendly).

Same pattern as the social-care supervision visit (GPS button, photos, notes) but with a
simple configurable yes/no checklist instead of a survey, and a 1–5 star initial rating.
Finishing the visit moves the request to «تقييم» and pre-fills its technical score.

Periodic follow-up «زيارة متابعة» (atlas p.05) reuses the same model with ``visit_type =
followup`` and a ``contract_id``: posting a tranche payment creates it for the contract's
officer; it ends with a recommendation «دفعة جديدة» / «إيقاف». The next tranche cannot be
disbursed until the latest follow-up is done with «دفعة جديدة»; «إيقاف» stops disbursement.
On a programme contract (``followup_form``) it is the real «نموذج متابعة الجمعيات»: random
beneficiary sample (size from the programme), registration check, 5 attachments and the committee
decision «صرف الدفعة بمبلغ» / «عدم صرف» / «إرجاء» (→ continue / stop / postpone); the next tranche
cannot exceed the approved amount.

Closing review «مراجعة الإغلاق» (atlas p.05) is the same model with ``visit_type = closing``:
when the last instalment is paid and the contract closes, a review is created for the officer
(own checklist items, closing report in the notes) and ends with «مؤهلة لتمويل جديد» /
«غير مؤهلة». The result shows on the contract, the association profile and new requests, and
feeds the request's «التعامل السابق» score.
"""

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

RATINGS = [
    ("0", "لم يُقيَّم"),
    ("1", "ضعيف"),
    ("2", "مقبول"),
    ("3", "جيد"),
    ("4", "جيد جداً"),
    ("5", "ممتاز"),
]
VISIT_STATES = [("planned", "مخططة"), ("done", "تمت")]
ANSWERS = [("yes", "نعم"), ("no", "لا"), ("na", "لا ينطبق")]
VISIT_TYPES = [("request", "زيارة دراسة طلب"), ("followup", "زيارة متابعة"), ("closing", "مراجعة إغلاق")]
ITEM_KINDS = [("visit", "الزيارات"), ("closing", "مراجعة الإغلاق"), ("records", "تقييم: السجلات الإدارية"),
              ("cycle", "تقييم: الدورة المستندية المالية"), ("attach", "تقييم: المرفقات"),
              ("followup", "متابعة: المرفقات")]
EVAL_KINDS = ("records", "cycle", "attach")
DOC_STATES = [("before", "قبل الزيارة"), ("after", "بعد الزيارة"), ("missing", "غير مستوفى")]
HQ_TENURE = [("own", "تمليك"), ("allocated", "تخصيص"), ("rent", "إيجار")]
EVAL_SECTIONS = (("hq_score", "eval_hq_max"), ("structure_score", "eval_structure_max"),
                 ("records_score", "eval_records_max"), ("cycle_score", "eval_cycle_max"),
                 ("cash_score", "eval_cash_max"))


def percent_to_rating(percent):
    """0–100 % → «1»..«5» stars (the request's auto grade keeps working on stars)."""
    return str(max(1, min(5, int(percent / 20.0 + 0.5))))
ELIGIBILITY = [("eligible", "مؤهلة لتمويل جديد"), ("not_eligible", "غير مؤهلة")]
CLOSING_STATES = [("none", "لا يوجد"), ("pending", "بانتظار مراجعة الإغلاق"),
                  ("eligible", "مؤهلة لتمويل جديد"), ("not_eligible", "غير مؤهلة")]
RECOMMENDATIONS = [("continue", "دفعة جديدة"), ("stop", "إيقاف"), ("postpone", "إرجاء")]
FOLLOWUP_STATES = [("none", "لا يوجد"), ("pending", "بانتظار زيارة المتابعة"), ("ok", "تم - دفعة جديدة"),
                   ("stopped", "الصرف موقوف"), ("postponed", "الصرف مؤجل")]
# نموذج متابعة الجمعيات: قرار اللجنة → التوصية القديمة (اللي بتتحكم في الصرف)
DECISIONS = [("release", "المتابعة مرضية: صرف الدفعة"), ("withhold", "غير مرضية: عدم صرف الدفعة"),
             ("postpone", "غير مرضية: إرجاء صرف الدفعة")]
DECISION_TO_RECOMMENDATION = {"release": "continue", "withhold": "stop", "postpone": "postpone"}
REGISTERED = [("yes", "مسجل"), ("no", "غير مسجل")]
COMPLETE = [("yes", "مستوفى"), ("no", "غير مستوفى")]
SECTORS = [("agri", "زراعي"), ("craft", "حرفي"), ("trade", "تجاري"), ("service", "خدمي")]
FOLLOWUP_DAYS = 30


class NffcdFundingVisitItem(models.Model):
    _name = "nffcd.funding.visit.item"
    _description = "بند زيارة جمعية"
    _order = "sequence, id"

    name = fields.Char(string="البند", required=True, translate=True)
    sequence = fields.Integer(default=10)
    kind = fields.Selection(ITEM_KINDS, string="يُستخدم في", required=True, default="visit")
    active = fields.Boolean(default=True)


class NffcdFundingVisit(models.Model):
    _name = "nffcd.funding.visit"
    _description = "زيارة ميدانية لجمعية"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="رقم الزيارة", default="جديد", readonly=True, copy=False)
    visit_type = fields.Selection(VISIT_TYPES, string="نوع الزيارة", required=True, default="request",
                                  readonly=True)
    request_id = fields.Many2one("nffcd.funding.request", string="طلب التمويل",
                                 ondelete="cascade", index=True, check_company=True)
    contract_id = fields.Many2one("nffcd.funding.contract", string="عقد التمويل", ondelete="cascade",
                                  index=True, check_company=True, readonly=True)
    tranche_id = fields.Many2one("nffcd.funding.tranche", string="بعد صرف دفعة", ondelete="set null",
                                 readonly=True, copy=False)
    use_percent = fields.Float(string="نسبة استخدام الدفعة %", copy=False, tracking=True,
                               help="الجمعية صرفت كام في المية من الدفعة اللي فاتت على المستفيدين.")
    recommendation = fields.Selection(RECOMMENDATIONS, string="التوصية", tracking=True, copy=False)
    eligibility = fields.Selection(ELIGIBILITY, string="نتيجة المراجعة", tracking=True, copy=False)
    partner_id = fields.Many2one("res.partner", compute="_compute_owner", store=True, string="الجمعية")
    company_id = fields.Many2one("res.company", compute="_compute_owner", store=True)
    visitor_id = fields.Many2one("res.users", string="القائم بالزيارة", required=True,
                                 default=lambda self: self.env.user, tracking=True)
    date = fields.Date(string="تاريخ الزيارة", required=True, default=fields.Date.context_today, tracking=True)
    gps_location = fields.Char(string="الموقع (GPS)", copy=False)
    photo_ids = fields.Many2many("ir.attachment", "nffcd_funding_visit_photo_rel", "visit_id", "attachment_id",
                                 string="الصور")
    line_ids = fields.One2many("nffcd.funding.visit.line", "visit_id", string="بنود الزيارة")
    rating = fields.Selection(RATINGS, string="التقييم المبدئي", default="0", tracking=True)
    notes = fields.Html(string="ملاحظات الزيارة")
    # ---- نموذج تقييم الجمعيات (البرامج): درجات الأقسام + المرفقات؛ الزيارات القديمة بالنجوم زي ما هي
    is_eval_form = fields.Boolean(string="نموذج التقييم", readonly=True, copy=False,
                                  help="زيارة دراسة طلب على برنامج: النموذج الرسمي بالدرجات بدل النجوم.")
    programme_id = fields.Many2one("nffcd.funding.programme", string="البرنامج", readonly=True, copy=False)
    financial_visitor_id = fields.Many2one("res.users", string="المسئول المالي", tracking=True)
    last_inspection = fields.Char(string="نتيجة آخر تفتيش مالي وإداري")
    last_inspection_date = fields.Date(string="تاريخه")
    hq_tenure = fields.Selection(HQ_TENURE, string="المقر")
    hq_date = fields.Date(string="تاريخ المستند")
    hq_lease = fields.Char(string="مدة الإيجار")
    ga_male = fields.Integer(string="الجمعية العمومية: ذكور")
    ga_female = fields.Integer(string="الجمعية العمومية: إناث")
    ga_meetings = fields.Integer(string="اجتماعات الجمعية العمومية آخر سنة")
    ga_last_date = fields.Date(string="آخر انعقاد")
    board_male = fields.Integer(string="مجلس الإدارة: ذكور")
    board_female = fields.Integer(string="مجلس الإدارة: إناث")
    board_meetings = fields.Integer(string="اجتماعات المجلس آخر سنة")
    board_committees = fields.Integer(string="عدد اللجان")
    board_last_date = fields.Date(string="آخر جلسة")
    cash_opening = fields.Monetary(string="رصيد أول العام", currency_field="currency_id")
    cash_in = fields.Monetary(string="المقبوضات", currency_field="currency_id")
    cash_out = fields.Monetary(string="المدفوعات", currency_field="currency_id")
    cash_balance = fields.Monetary(string="رصيد تاريخ الزيارة", compute="_compute_cash_balance",
                                   currency_field="currency_id")
    currency_id = fields.Many2one(related="company_id.currency_id")
    hq_score = fields.Float(string="درجة المقر", digits=(5, 1), tracking=True)
    structure_score = fields.Float(string="درجة الهيكل التنظيمي", digits=(5, 1), tracking=True)
    records_score = fields.Float(string="درجة السجلات الإدارية", digits=(5, 1), compute="_compute_auto_scores",
                                 store=True, readonly=False, help="بتتحسب لوحدها من «يوجد / لا يوجد» وتقدر تعدلها.")
    cycle_score = fields.Float(string="درجة الدورة المستندية", digits=(5, 1), compute="_compute_auto_scores",
                               store=True, readonly=False, help="بتتحسب لوحدها من «يوجد / لا يوجد» وتقدر تعدلها.")
    cash_score = fields.Float(string="درجة الحركة النقدية", digits=(5, 1), tracking=True)
    hq_max = fields.Float(compute="_compute_eval_max", digits=(5, 1))
    structure_max = fields.Float(compute="_compute_eval_max", digits=(5, 1))
    records_max = fields.Float(compute="_compute_eval_max", digits=(5, 1))
    cycle_max = fields.Float(compute="_compute_eval_max", digits=(5, 1))
    cash_max = fields.Float(compute="_compute_eval_max", digits=(5, 1))
    eval_total = fields.Float(string="مجموع الدرجات", compute="_compute_eval_total", digits=(5, 1))
    eval_max = fields.Float(string="من", compute="_compute_eval_max", digits=(5, 1))
    eval_percent = fields.Float(string="النتيجة %", compute="_compute_eval_total", digits=(5, 1))
    records_line_ids = fields.One2many("nffcd.funding.visit.line", "visit_id", string="السجلات الإدارية",
                                       domain=[("kind", "=", "records")])
    cycle_line_ids = fields.One2many("nffcd.funding.visit.line", "visit_id", string="الدورة المستندية المالية",
                                     domain=[("kind", "=", "cycle")])
    attach_line_ids = fields.One2many("nffcd.funding.visit.line", "visit_id", string="المرفقات",
                                      domain=[("kind", "=", "attach")])
    attach_missing = fields.Integer(string="مرفقات ناقصة", compute="_compute_attach_missing")
    # ---- نموذج متابعة الجمعيات (البرامج): عينة عشوائية + مرفقات + قرار اللجنة؛ المتابعات القديمة زي ما هي
    is_followup_form = fields.Boolean(string="نموذج المتابعة", readonly=True, copy=False,
                                      help="زيارة متابعة على عقد برنامج: النموذج الرسمي بالعينة العشوائية وقرار اللجنة.")
    sample_ids = fields.One2many("nffcd.funding.visit.sample", "visit_id", string="العينة العشوائية")
    sample_size = fields.Integer(string="المطلوب في العينة", compute="_compute_sample")
    sample_count = fields.Integer(string="تمت زيارتهم", compute="_compute_sample")
    sample_total = fields.Monetary(string="إجمالي مبالغ العينة", compute="_compute_sample", currency_field="currency_id")
    projects_count = fields.Integer(string="عدد المشروعات المنفذة", tracking=True)
    disbursed_total = fields.Monetary(string="إجمالي تمويلات منصرفة", currency_field="currency_id", tracking=True,
                                      help="اللي الجمعية صرفته للمستفيدين من الدفعة. «نسبة استخدام الدفعة» بتتحسب منه.")
    registered = fields.Selection(REGISTERED, string="المستفيدين على النموذج الإلكتروني", tracking=True)
    followup_line_ids = fields.One2many("nffcd.funding.visit.line", "visit_id", string="المرفقات",
                                        domain=[("kind", "=", "followup")])
    decision = fields.Selection(DECISIONS, string="توصية اللجنة", tracking=True, copy=False)
    next_tranche_id = fields.Many2one(related="contract_id.next_tranche_id", string="الدفعة التالية")
    approved_amount = fields.Monetary(string="بمبلغ", currency_field="currency_id", tracking=True, copy=False,
                                      help="المبلغ اللي اللجنة شايفة يتصرف في الدفعة التالية (بيتملا بمبلغ الدفعة).")
    reasons = fields.Text(string="الأسباب", copy=False)
    state = fields.Selection(VISIT_STATES, string="الحالة", default="planned", required=True, tracking=True,
                             copy=False)

    _owner_required = models.Constraint(
        "CHECK(request_id IS NOT NULL OR contract_id IS NOT NULL)", "الزيارة لازم تكون على طلب تمويل أو عقد.")

    @api.depends("request_id.partner_id", "request_id.company_id", "contract_id.partner_id", "contract_id.company_id")
    def _compute_owner(self):
        for visit in self:
            owner = visit.contract_id or visit.request_id
            visit.partner_id = owner.partner_id
            visit.company_id = owner.company_id

    @api.depends("cash_opening", "cash_in", "cash_out")
    def _compute_cash_balance(self):
        for visit in self:
            visit.cash_balance = visit.cash_opening + visit.cash_in - visit.cash_out

    @api.depends("programme_id")
    def _compute_eval_max(self):
        for visit in self:
            programme = visit.programme_id
            total = 0.0
            for score, max_field in EVAL_SECTIONS:
                value = programme[max_field] if programme else 0.0
                visit[score.replace("_score", "_max")] = value
                total += value
            visit.eval_max = total

    @api.depends("records_line_ids.answer", "cycle_line_ids.answer", "programme_id")
    def _compute_auto_scores(self):
        for visit in self:
            if not visit.is_eval_form:
                visit.records_score = visit.cycle_score = 0.0
                continue
            for lines, score, max_field in ((visit.records_line_ids, "records_score", "eval_records_max"),
                                            (visit.cycle_line_ids, "cycle_score", "eval_cycle_max")):
                answered = lines.filtered(lambda l: l.answer in ("yes", "no"))
                yes = len(answered.filtered(lambda l: l.answer == "yes"))
                maximum = visit.programme_id[max_field]
                visit[score] = round(maximum * yes / len(answered), 1) if answered else 0.0

    @api.depends("hq_score", "structure_score", "records_score", "cycle_score", "cash_score", "programme_id")
    def _compute_eval_total(self):
        for visit in self:
            total = sum(visit[score] for score, _max in EVAL_SECTIONS)
            maximum = sum(visit.programme_id[m] for _s, m in EVAL_SECTIONS) if visit.programme_id else 0.0
            visit.eval_total = total
            visit.eval_percent = total * 100.0 / maximum if maximum else 0.0

    @api.depends("sample_ids.amount", "programme_id")
    def _compute_sample(self):
        for visit in self:
            visit.sample_size = visit.programme_id.followup_sample_size if visit.is_followup_form else 0
            visit.sample_count = len(visit.sample_ids)
            visit.sample_total = sum(visit.sample_ids.mapped("amount"))

    def _use_percent_from_total(self):
        self.ensure_one()
        amount = self.tranche_id.amount
        return round(min(100.0, self.disbursed_total * 100.0 / amount), 2) if amount and self.disbursed_total else 0.0

    def _fill_from_lists(self):
        """Empty «إجمالي تمويلات منصرفة» / «عدد المشروعات» → take them from the tranche's execution lists."""
        for visit in self.filtered("is_followup_form"):
            lists = visit.tranche_id.beneficiary_ids if "beneficiary_ids" in visit.tranche_id._fields else []
            if not lists:
                continue
            if not visit.disbursed_total:
                visit.disbursed_total = sum(lists.mapped("amount"))
            if not visit.projects_count:
                visit.projects_count = len(lists)

    @api.onchange("disbursed_total")
    def _onchange_disbursed_total(self):
        for visit in self.filtered("is_followup_form"):
            if visit.disbursed_total:
                visit.use_percent = visit._use_percent_from_total()

    @api.onchange("decision")
    def _onchange_decision(self):
        for visit in self.filtered("is_followup_form"):
            if visit.decision == "release" and not visit.approved_amount:
                visit.approved_amount = visit.next_tranche_id.amount

    def _check_followup_form(self):
        """Real follow-up form: random sample, registration, attachments and a clear committee decision."""
        self.ensure_one()
        need = self.sample_size
        if self.projects_count:
            need = min(need, self.projects_count)
        if len(self.sample_ids) < need:
            raise UserError(_("المشكلة: العينة العشوائية فيها %(done)s مستفيد والبرنامج بيطلب %(need)s.\n"
                              "الحل: زوّد المستفيدين اللي زرتهم في «العينة العشوائية» (الاسم والعنوان والمشروع والمبلغ).",
                              done=len(self.sample_ids), need=need))
        if not self.registered:
            raise UserError(_("المشكلة: مش محدد هل المستفيدين مسجلين على النموذج الإلكتروني.\n"
                              "الحل: اختار «مسجل» أو «غير مسجل»."))
        if self.followup_line_ids.filtered(lambda l: not l.complete):
            raise UserError(_("المشكلة: فيه مرفقات من غير حالة.\n"
                              "الحل: اختار «مستوفى» أو «غير مستوفى» قدام كل مرفق."))
        if not self.decision:
            raise UserError(_("المشكلة: توصية اللجنة فاضية.\n"
                              "الحل: اختار «صرف الدفعة» أو «عدم صرف الدفعة» أو «إرجاء صرف الدفعة»."))
        if self.decision == "release":
            if self.next_tranche_id and self.approved_amount <= 0:
                raise UserError(_("المشكلة: مبلغ الدفعة اللي هتتصرف فاضي.\n"
                                  "الحل: اكتب المبلغ في «بمبلغ»."))
            if self.next_tranche_id and self.currency_id.compare_amounts(
                    self.approved_amount, self.next_tranche_id.amount) > 0:
                raise UserError(_("المشكلة: «بمبلغ» %(approved)s أكبر من الدفعة التالية %(amount)s.\n"
                                  "الحل: اكتب %(amount)s أو أقل.",
                                  approved=self.approved_amount, amount=self.next_tranche_id.amount))
        elif not (self.reasons or "").strip():
            raise UserError(_("المشكلة: المتابعة غير مرضية ومفيش أسباب.\n"
                              "الحل: اكتب أسباب عدم الصرف أو الإرجاء في «الأسباب»."))
        self._fill_from_lists()
        if self.disbursed_total and not self.use_percent:
            self.use_percent = self._use_percent_from_total()
        self.recommendation = DECISION_TO_RECOMMENDATION[self.decision]

    @api.depends("attach_line_ids.doc_state")
    def _compute_attach_missing(self):
        for visit in self:
            visit.attach_missing = len(visit.attach_line_ids.filtered(lambda l: l.doc_state in (False, "missing")))

    @api.onchange("hq_score", "structure_score", "records_score", "cycle_score", "cash_score")
    def _onchange_eval_rating(self):
        for visit in self.filtered("is_eval_form"):
            if visit.eval_total:
                visit.rating = percent_to_rating(visit.eval_percent)

    def _check_eval_form(self):
        """Real evaluation form: every row answered, every score inside its maximum."""
        self.ensure_one()
        lines = self.records_line_ids | self.cycle_line_ids
        if lines.filtered(lambda l: not l.answer):
            raise UserError(_("المشكلة: فيه بنود في «السجلات الإدارية» أو «الدورة المستندية» من غير إجابة.\n"
                              "الحل: اختار «نعم» (يوجد) أو «لا» (لا يوجد) أو «لا ينطبق» قدام كل بند."))
        if self.attach_line_ids.filtered(lambda l: not l.doc_state):
            raise UserError(_("المشكلة: فيه مرفقات من غير حالة.\n"
                              "الحل: اختار «قبل الزيارة» أو «بعد الزيارة» أو «غير مستوفى» قدام كل مرفق."))
        labels = dict((name, self._fields[name].string) for name, _m in EVAL_SECTIONS)
        for score, max_field in EVAL_SECTIONS:
            maximum = self.programme_id[max_field]
            if self[score] < 0 or self[score] > maximum:
                raise UserError(_("المشكلة: «%(label)s» = %(value)s وأقصى درجة %(max)s.\n"
                                  "الحل: اكتب درجة من 0 إلى %(max)s.",
                                  label=labels[score], value=self[score], max=maximum))
        if not self.eval_total:
            raise UserError(_("المشكلة: درجات التقييم كلها صفر.\n"
                              "الحل: اكتب درجة المقر والهيكل التنظيمي والحركة النقدية، ثم اضغط «إنهاء الزيارة»."))
        self.rating = percent_to_rating(self.eval_percent)

    @api.model_create_multi
    def create(self, vals_list):
        Request = self.env["nffcd.funding.request"]
        for vals in vals_list:
            if vals.get("visit_type", "request") == "request" and vals.get("request_id") and "is_eval_form" not in vals:
                programme = Request.browse(vals["request_id"]).programme_id
                if programme and programme.eval_form:
                    vals.update(is_eval_form=True, programme_id=programme.id)
            if vals.get("visit_type") == "followup" and vals.get("contract_id") and "is_followup_form" not in vals:
                contract = self.env["nffcd.funding.contract"].browse(vals["contract_id"])
                terms = contract._terms()
                if terms and terms.followup_form:
                    vals.update(is_followup_form=True, programme_id=terms.id)
                    vals.setdefault("approved_amount", contract.next_tranche_id.amount)
        visits = super().create(vals_list)
        Item = self.env["nffcd.funding.visit.item"]
        items = {kind: Item.search([("kind", "=", kind)]) for kind, _label in ITEM_KINDS}
        for visit in visits:
            if visit.name in (False, "جديد"):
                visit.name = self.env["ir.sequence"].next_by_code("nffcd.funding.visit") or "/"
            if not visit.line_ids:
                kinds = (EVAL_KINDS if visit.is_eval_form else ("followup",) if visit.is_followup_form
                         else ("closing" if visit.visit_type == "closing" else "visit",))
                visit.line_ids = [(0, 0, {"item_id": item.id}) for kind in kinds for item in items[kind]]
            if visit.visit_type != "request" or visit.visitor_id != self.env.user:
                summary = {"followup": _("زيارة متابعة: %s", visit.partner_id.name),
                           "closing": _("مراجعة إغلاق: %s", visit.partner_id.name)}.get(
                    visit.visit_type, _("زيارة ميدانية: %s", visit.partner_id.name))
                visit.activity_schedule("mail.mail_activity_data_todo", date_deadline=visit.date,
                                        user_id=visit.visitor_id.id, summary=summary)
        return visits

    def action_done(self):
        for visit in self:
            if visit.state != "planned":
                continue
            if visit.is_eval_form:
                visit._check_eval_form()
            elif visit.is_followup_form:
                visit._check_followup_form()
            elif visit.line_ids.filtered(lambda l: not l.answer):
                raise UserError(_("المشكلة: فيه بنود في الزيارة من غير إجابة.\n"
                                  "الحل: اختار «نعم» أو «لا» أو «لا ينطبق» قدام كل بند، ثم اضغط «إنهاء الزيارة»."))
            if visit.visit_type == "closing":
                if not visit.eligibility:
                    raise UserError(_("المشكلة: نتيجة المراجعة فاضية.\n"
                                      "الحل: اختار «مؤهلة لتمويل جديد» أو «غير مؤهلة»، ثم اضغط «إنهاء المراجعة»."))
                visit.state = "done"
                visit.activity_ids.action_feedback(feedback=_("تمت مراجعة الإغلاق."))
                visit.contract_id._on_closing_done(visit)
                continue
            if visit.rating == "0" and not visit.is_followup_form:
                raise UserError(_("المشكلة: التقييم المبدئي فاضي.\nالحل: اختار عدد النجوم في «التقييم المبدئي»."))
            if visit.visit_type == "followup" and not visit.recommendation:
                raise UserError(_("المشكلة: التوصية فاضية.\n"
                                  "الحل: اختار «دفعة جديدة» أو «إيقاف» في «التوصية»، ثم اضغط «إنهاء الزيارة»."))
            visit.state = "done"
            visit.activity_ids.action_feedback(feedback=_("تمت الزيارة."))
            if visit.visit_type == "followup":
                visit.contract_id._on_followup_done(visit)
            else:
                visit.request_id._on_visit_done(visit)
        return True

    def action_reopen(self):
        for visit in self:
            if visit.visit_type == "closing":
                if visit.contract_id._latest_closing() != visit:
                    raise UserError(_("المشكلة: فيه مراجعة إغلاق أحدث.\nالحل: عدّل آخر مراجعة."))
                visit.state = "planned"
                continue
            if visit.visit_type == "followup":
                contract = visit.contract_id
                later = contract.tranche_ids.filtered(lambda t: t.state != "planned" and t.id > visit.tranche_id.id)
                if contract.state != "active" or later or contract._latest_followup() != visit:
                    raise UserError(_("المشكلة: تم صرف دفعة بعد الزيارة دي أو فيه زيارة أحدث.\n"
                                      "الحل: لا يمكن تعديل الزيارة بعد كده."))
                visit.state = "planned"
                continue
            if visit.request_id.state not in ("visit", "scoring"):
                raise UserError(_("المشكلة: الطلب اتبعت للجنة أو اتقفل.\nالحل: لا يمكن تعديل الزيارة بعد كده."))
            visit.state = "planned"
            visit.request_id.state = "visit"
        return True


class NffcdFundingVisitLine(models.Model):
    _name = "nffcd.funding.visit.line"
    _description = "بند في زيارة جمعية"
    _order = "sequence, id"

    visit_id = fields.Many2one("nffcd.funding.visit", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="visit_id.company_id", store=True)
    item_id = fields.Many2one("nffcd.funding.visit.item", string="البند", required=True)
    sequence = fields.Integer(related="item_id.sequence", store=True)
    kind = fields.Selection(related="item_id.kind", store=True)
    answer = fields.Selection(ANSWERS, string="الإجابة")
    complete = fields.Selection(COMPLETE, string="مستوفى؟")
    doc_state = fields.Selection(DOC_STATES, string="الحالة")
    note = fields.Char(string="ملاحظة")


class NffcdFundingVisitSample(models.Model):
    _name = "nffcd.funding.visit.sample"
    _description = "مستفيد في العينة العشوائية لزيارة المتابعة"
    _order = "id"

    visit_id = fields.Many2one("nffcd.funding.visit", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="visit_id.company_id", store=True)
    currency_id = fields.Many2one(related="visit_id.currency_id")
    name = fields.Char(string="اسم المستفيد", required=True)
    address = fields.Char(string="العنوان")
    sector = fields.Selection(SECTORS, string="نوع المشروع")
    amount = fields.Monetary(string="المبلغ", currency_field="currency_id")
    note = fields.Char(string="الملاحظات")


class NffcdFundingContractFollowup(models.Model):
    _inherit = "nffcd.funding.contract"

    followup_visit_ids = fields.One2many("nffcd.funding.visit", "contract_id", string="زيارات المتابعة",
                                         domain=[("visit_type", "=", "followup")])
    closing_visit_ids = fields.One2many("nffcd.funding.visit", "contract_id", string="مراجعات الإغلاق",
                                        domain=[("visit_type", "=", "closing")])
    closing_state = fields.Selection(CLOSING_STATES, string="مراجعة الإغلاق", compute="_compute_closing_state",
                                     store=True)
    followup_count = fields.Integer(compute="_compute_followup_count")
    followup_state = fields.Selection(FOLLOWUP_STATES, string="المتابعة", compute="_compute_followup_state",
                                      store=True)

    def _latest_followup(self):
        self.ensure_one()
        return self.followup_visit_ids.sorted("id", reverse=True)[:1]

    @api.depends("followup_visit_ids.state", "followup_visit_ids.recommendation")
    def _compute_followup_state(self):
        for contract in self:
            last = contract._latest_followup()
            if not last:
                contract.followup_state = "none"
            elif last.state != "done":
                contract.followup_state = "pending"
            else:
                contract.followup_state = {"continue": "ok", "postpone": "postponed"}.get(last.recommendation, "stopped")

    def _latest_closing(self):
        self.ensure_one()
        return self.closing_visit_ids.sorted("id", reverse=True)[:1]

    @api.depends("closing_visit_ids.state", "closing_visit_ids.eligibility")
    def _compute_closing_state(self):
        for contract in self:
            last = contract._latest_closing()
            if not last:
                contract.closing_state = "none"
            elif last.state != "done":
                contract.closing_state = "pending"
            else:
                contract.closing_state = last.eligibility

    def _check_closed(self):
        active = self.filtered(lambda c: c.state == "active")
        result = super()._check_closed()
        active.filtered(lambda c: c.state == "closed")._create_closing_review()
        return result

    def _create_closing_review(self):
        """Contract closed (last instalment paid) → one closing review for the officer + an activity."""
        Visit = self.env["nffcd.funding.visit"].sudo()
        for contract in self:
            if contract.closing_visit_ids:
                continue
            Visit.with_company(contract.company_id).create({
                "visit_type": "closing",
                "contract_id": contract.id,
                "visitor_id": (contract.user_id or contract.create_uid).id,
            })
            contract.message_post(body=_("الجمعية سددت بالكامل. الخطوة التالية: «مراجعة الإغلاق» "
                                         "وتحديد هل هي مؤهلة لتمويل جديد."))

    def _on_closing_done(self, visit):
        for contract in self:
            label = dict(ELIGIBILITY).get(visit.eligibility)
            contract.message_post(body=_("تمت مراجعة الإغلاق: «%s».", label))

    def action_closing_review(self):
        """Open the closing review (create it for contracts closed before this feature)."""
        self.ensure_one()
        if self.state != "closed":
            raise UserError(_("المشكلة: مراجعة الإغلاق بعد سداد كل الأقساط فقط."))
        if not self.closing_visit_ids:
            self._create_closing_review()
        return {"type": "ir.actions.act_window", "res_model": "nffcd.funding.visit",
                "res_id": self._latest_closing().id, "view_mode": "form"}

    def _compute_followup_count(self):
        for contract in self:
            contract.followup_count = len(contract.followup_visit_ids)

    def _check_followup_before_disburse(self, tranche):
        """Block the next tranche until the latest follow-up visit is done with «دفعة جديدة»."""
        self.ensure_one()
        if not self.tranche_ids.filtered(lambda t: t.state == "paid" and t != tranche):
            return
        if self.followup_state == "stopped":
            raise UserError(_("المشكلة: الصرف موقوف لأن توصية آخر زيارة متابعة «إيقاف».\n"
                              "الحل: بعد حل المشكلة مع الجمعية اضغط «زيارة المتابعة» واعمل زيارة جديدة "
                              "بتوصية «دفعة جديدة» (أو «صرف الدفعة»)."))
        if self.followup_state == "postponed":
            raise UserError(_("المشكلة: اللجنة قررت «إرجاء صرف الدفعة» في آخر زيارة متابعة.\n"
                              "الحل: لما الجمعية تعالج الأسباب اضغط «زيارة المتابعة» واعمل زيارة جديدة "
                              "بتوصية «صرف الدفعة»."))
        if self.followup_state != "ok":
            raise UserError(_("المشكلة: لازم زيارة متابعة بعد الدفعة اللي فاتت قبل صرف دفعة جديدة.\n"
                              "الحل: اضغط «زيارة المتابعة»، كمّل البنود والتوصية «دفعة جديدة»، "
                              "واضغط «إنهاء الزيارة»."))
        last = self._latest_followup()
        terms = self._terms()
        used = last.use_percent
        if terms and terms.min_use_percent and used < terms.min_use_percent:
            raise UserError(_("المشكلة: الجمعية استخدمت %(used)s%% بس من الدفعة اللي فاتت، "
                              "والبرنامج بيطلب %(need)s%% قبل الدفعة التالية.\n"
                              "الحل: بعد ما الجمعية تكمّل الصرف اعمل زيارة متابعة جديدة واكتب «نسبة استخدام الدفعة».",
                              used=round(used, 2), need=round(terms.min_use_percent, 2)))

    def _create_followup(self, tranche):
        """After a tranche is paid: one follow-up visit for the contract's officer + an activity."""
        Visit = self.env["nffcd.funding.visit"].sudo()
        for contract in self:
            if Visit.search_count([("tranche_id", "=", tranche.id)]):
                continue
            visitor = contract.user_id or contract.create_uid
            terms = contract._terms()
            days = terms.followup_days if terms else FOLLOWUP_DAYS
            Visit.with_company(contract.company_id).create({
                "visit_type": "followup",
                "contract_id": contract.id,
                "tranche_id": tranche.id,
                "visitor_id": visitor.id,
                "date": fields.Date.context_today(self) + relativedelta(days=days),
            })
            contract.message_post(body=_("تم صرف الدفعة. الخطوة التالية: «زيارة المتابعة» قبل أي دفعة جديدة."))

    def _on_followup_done(self, visit):
        for contract in self:
            if visit.recommendation == "stop":
                # The «مخالفة تنفيذ» alert (funding_alert.py) follows it up until a new visit says «دفعة جديدة».
                contract.message_post(body=_("توصية زيارة المتابعة: «إيقاف». الصرف موقوف لهذا العقد."))
            elif visit.recommendation == "postpone":
                contract.message_post(body=_("توصية زيارة المتابعة: «إرجاء صرف الدفعة». الأسباب: %s", visit.reasons or ""))
            elif visit.is_followup_form and visit.approved_amount:
                contract.message_post(body=_("توصية زيارة المتابعة: صرف الدفعة بمبلغ %s. يمكن «صرف دفعة» الآن.",
                                             visit.approved_amount))
            else:
                contract.message_post(body=_("توصية زيارة المتابعة: «دفعة جديدة». يمكن «صرف دفعة» الآن."))

    def action_followup_visit(self):
        """Open the planned follow-up visit, or start a new one (e.g. after «إيقاف»)."""
        self.ensure_one()
        visit = self.followup_visit_ids.filtered(lambda v: v.state == "planned")[:1]
        if not visit:
            if self.state != "active":
                raise UserError(_("المشكلة: زيارات المتابعة للعقود السارية فقط."))
            visit = self.env["nffcd.funding.visit"].create({
                "visit_type": "followup", "contract_id": self.id,
                "tranche_id": self.tranche_ids.filtered(lambda t: t.state == "paid")[-1:].id,
                "visitor_id": (self.user_id or self.env.user).id,
            })
        return {"type": "ir.actions.act_window", "res_model": "nffcd.funding.visit",
                "res_id": visit.id, "view_mode": "form"}

    def action_view_followups(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_funding.action_funding_visit")
        action.update({"domain": [("contract_id", "=", self.id), ("visit_type", "=", "followup")],
                       "context": {"create": False}})
        return action


class NffcdFundingTrancheFollowup(models.Model):
    _inherit = "nffcd.funding.tranche"

    def action_disburse(self):
        for tranche in self.filtered(lambda t: t.state == "planned"):
            contract = tranche.contract_id
            contract._check_followup_before_disburse(tranche)
            tranche._apply_approved_amount()
        return super().action_disburse()

    def _apply_approved_amount(self):
        """Committee approved less than the planned tranche → disburse only the approved amount."""
        self.ensure_one()
        contract = self.contract_id
        if not self.contract_id.tranche_ids.filtered(lambda t: t.state == "paid" and t != self):
            return
        last = contract._latest_followup()
        if not (last.is_followup_form and last.recommendation == "continue" and last.approved_amount):
            return
        if contract.currency_id.compare_amounts(self.amount, last.approved_amount) <= 0:
            return
        difference = self.amount - last.approved_amount
        self.with_context(nffcd_funding_internal=True).amount = last.approved_amount
        contract.message_post(body=_("الدفعة اتصرفت بالمبلغ اللي اللجنة وافقت عليه %(approved)s "
                                     "(أقل من المخطط بـ %(diff)s).",
                                     approved="{:,.2f}".format(last.approved_amount), diff="{:,.2f}".format(difference)))


class AccountPaymentFollowup(models.Model):
    _inherit = "account.payment"

    def action_post(self):
        result = super().action_post()
        for payment in self.filtered("nffcd_funding_tranche_id"):
            tranche = payment.nffcd_funding_tranche_id
            if payment.state not in ("draft", "canceled", "rejected"):
                tranche.contract_id.sudo()._create_followup(tranche)
        return result
