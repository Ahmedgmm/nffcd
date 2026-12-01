"""Field visit «زيارة ميدانية» on a funding request (mobile-friendly).

Same pattern as the social-care supervision visit (GPS button, photos, notes) but with a
simple configurable yes/no checklist instead of a survey, and a 1–5 star initial rating.
Finishing the visit moves the request to «تقييم» and pre-fills its technical score.

Periodic follow-up «زيارة متابعة» (atlas p.05) reuses the same model with ``visit_type =
followup`` and a ``contract_id``: posting a tranche payment creates it for the contract's
officer; it ends with a recommendation «دفعة جديدة» / «إيقاف». The next tranche cannot be
disbursed until the latest follow-up is done with «دفعة جديدة»; «إيقاف» stops disbursement.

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
ITEM_KINDS = [("visit", "الزيارات"), ("closing", "مراجعة الإغلاق")]
ELIGIBILITY = [("eligible", "مؤهلة لتمويل جديد"), ("not_eligible", "غير مؤهلة")]
CLOSING_STATES = [("none", "لا يوجد"), ("pending", "بانتظار مراجعة الإغلاق"),
                  ("eligible", "مؤهلة لتمويل جديد"), ("not_eligible", "غير مؤهلة")]
RECOMMENDATIONS = [("continue", "دفعة جديدة"), ("stop", "إيقاف")]
FOLLOWUP_STATES = [("none", "لا يوجد"), ("pending", "بانتظار زيارة المتابعة"), ("ok", "تم - دفعة جديدة"),
                   ("stopped", "الصرف موقوف")]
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

    @api.model_create_multi
    def create(self, vals_list):
        visits = super().create(vals_list)
        Item = self.env["nffcd.funding.visit.item"]
        items = {kind: Item.search([("kind", "=", kind)]) for kind, _label in ITEM_KINDS}
        for visit in visits:
            if visit.name in (False, "جديد"):
                visit.name = self.env["ir.sequence"].next_by_code("nffcd.funding.visit") or "/"
            if not visit.line_ids:
                kind = "closing" if visit.visit_type == "closing" else "visit"
                visit.line_ids = [(0, 0, {"item_id": item.id}) for item in items[kind]]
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
            if visit.line_ids.filtered(lambda l: not l.answer):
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
            if visit.rating == "0":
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
    answer = fields.Selection(ANSWERS, string="الإجابة")
    note = fields.Char(string="ملاحظة")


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
                contract.followup_state = "ok" if last.recommendation == "continue" else "stopped"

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
                              "بتوصية «دفعة جديدة»."))
        if self.followup_state != "ok":
            raise UserError(_("المشكلة: لازم زيارة متابعة بعد الدفعة اللي فاتت قبل صرف دفعة جديدة.\n"
                              "الحل: اضغط «زيارة المتابعة»، كمّل البنود والتوصية «دفعة جديدة»، "
                              "واضغط «إنهاء الزيارة»."))

    def _create_followup(self, tranche):
        """After a tranche is paid: one follow-up visit for the contract's officer + an activity."""
        Visit = self.env["nffcd.funding.visit"].sudo()
        for contract in self:
            if Visit.search_count([("tranche_id", "=", tranche.id)]):
                continue
            visitor = contract.user_id or contract.create_uid
            Visit.with_company(contract.company_id).create({
                "visit_type": "followup",
                "contract_id": contract.id,
                "tranche_id": tranche.id,
                "visitor_id": visitor.id,
                "date": fields.Date.context_today(self) + relativedelta(days=FOLLOWUP_DAYS),
            })
            contract.message_post(body=_("تم صرف الدفعة. الخطوة التالية: «زيارة المتابعة» قبل أي دفعة جديدة."))

    def _on_followup_done(self, visit):
        for contract in self:
            if visit.recommendation == "stop":
                # The «مخالفة تنفيذ» alert (funding_alert.py) follows it up until a new visit says «دفعة جديدة».
                contract.message_post(body=_("توصية زيارة المتابعة: «إيقاف». الصرف موقوف لهذا العقد."))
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
            tranche.contract_id._check_followup_before_disburse(tranche)
        return super().action_disburse()


class AccountPaymentFollowup(models.Model):
    _inherit = "account.payment"

    def action_post(self):
        result = super().action_post()
        for payment in self.filtered("nffcd_funding_tranche_id"):
            tranche = payment.nffcd_funding_tranche_id
            if payment.state not in ("draft", "canceled", "rejected"):
                tranche.contract_id.sudo()._create_followup(tranche)
        return result
