"""Association profile «ملف الجمعية» and funding request «طلب تمويل».

Defaults until the real forms arrive: a configurable document list (seeded), the
association keeps its documents with expiry dates, and every request gets a checklist
filled automatically from that list and from the association's valid documents.
A request goes جديد → قيد الدراسة (only with all required documents) → زيارة (field visit)
→ تقييم (4 star scores → grade + recommendation) → لجنة (decision + minutes, approved through
Authority) → مقبول (creates a draft contract) / مرفوض / مؤجل.
"""

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import is_html_empty

from .funding_visit import RATINGS, percent_to_rating

DOC_STATES = [("valid", "ساري"), ("expiring", "ينتهي قريباً"), ("expired", "منتهي")]
LINE_STATES = [("ok", "موجود"), ("expiring", "ينتهي قريباً"), ("expired", "منتهي"), ("missing", "ناقص")]
REQUEST_STATES = [
    ("draft", "جديد"),
    ("review", "قيد الدراسة"),
    ("visit", "زيارة"),
    ("scoring", "تقييم"),
    ("committee", "لجنة"),
    ("approved", "مقبول"),
    ("rejected", "مرفوض"),
    ("postponed", "مؤجل"),
]
DECISIONS = [("approve", "قبول"), ("reject", "رفض"), ("postpone", "تأجيل")]
GRADES = [("a", "ممتاز"), ("b", "جيد"), ("c", "مقبول"), ("d", "ضعيف")]
# Past dealings from the association profile: no history = جيد.
HISTORY_SCORE = {"new": "3", "active": "4", "closed": "5", "defaulted": "1"}
HISTORY_CLOSING_SCORE = {"eligible": "5", "not_eligible": "1", "pending": "4"}
FUNDING_STATUS = [
    ("new", "لم تأخذ تمويل"),
    ("active", "عليها تمويل"),
    ("defaulted", "متعثرة"),
    ("closed", "سددت بالكامل"),
]
EXPIRING_DAYS = 30
UPLOAD_HINT = "ارفع الملف"


class NffcdFundingDocumentType(models.Model):
    _name = "nffcd.funding.document.type"
    _description = "نوع مستند جمعية"
    _order = "sequence, id"

    name = fields.Char(string="المستند", required=True, translate=True)
    sequence = fields.Integer(default=10)
    required = fields.Boolean(string="مطلوب لطلب التمويل", default=True)
    has_expiry = fields.Boolean(string="له تاريخ انتهاء")
    eligibility = fields.Boolean(string="شرط لعقد البرنامج",
                                 help="العقد اللي عليه برنامج تمويل مايتبعتش للاعتماد إلا لو المستند ده موجود وساري.")
    active = fields.Boolean(default=True)


class NffcdFundingDocument(models.Model):
    _name = "nffcd.funding.document"
    _description = "مستند جمعية"
    _order = "type_id, expiry_date desc, id desc"

    partner_id = fields.Many2one("res.partner", string="الجمعية", required=True, ondelete="cascade", index=True)
    type_id = fields.Many2one("nffcd.funding.document.type", string="المستند", required=True)
    file = fields.Binary(string="الملف", attachment=True)
    file_name = fields.Char(string="اسم الملف")
    issue_date = fields.Date(string="تاريخ الإصدار")
    expiry_date = fields.Date(string="تاريخ الانتهاء")
    has_expiry = fields.Boolean(related="type_id.has_expiry")
    state = fields.Selection(DOC_STATES, string="الحالة", compute="_compute_state")

    @api.depends("expiry_date")
    def _compute_state(self):
        today = fields.Date.context_today(self)
        for doc in self:
            if doc.expiry_date and doc.expiry_date < today:
                doc.state = "expired"
            elif doc.expiry_date and doc.expiry_date <= today + relativedelta(days=EXPIRING_DAYS):
                doc.state = "expiring"
            else:
                doc.state = "valid"


class ResPartner(models.Model):
    _inherit = "res.partner"

    nffcd_registration_no = fields.Char(string="رقم الإشهار")
    nffcd_registration_date = fields.Date(string="تاريخ الإشهار")
    nffcd_activity = fields.Char(string="مجال النشاط")
    nffcd_document_ids = fields.One2many("nffcd.funding.document", "partner_id", string="مستندات الجمعية")
    nffcd_funding_request_ids = fields.One2many("nffcd.funding.request", "partner_id", string="طلبات التمويل")
    nffcd_funding_contract_ids = fields.One2many("nffcd.funding.contract", "partner_id", string="عقود التمويل")
    nffcd_funding_request_count = fields.Integer(compute="_compute_nffcd_funding")
    nffcd_funding_contract_count = fields.Integer(compute="_compute_nffcd_funding")
    nffcd_funding_outstanding = fields.Monetary(string="باقي أصل التمويل", compute="_compute_nffcd_funding",
                                                currency_field="currency_id")
    nffcd_funding_overdue = fields.Monetary(string="متأخرات", compute="_compute_nffcd_funding",
                                            currency_field="currency_id")
    nffcd_funding_status = fields.Selection(FUNDING_STATUS, string="حالة التمويل", compute="_compute_nffcd_funding")
    nffcd_missing_documents = fields.Char(string="مستندات ناقصة أو منتهية", compute="_compute_nffcd_funding")
    nffcd_funding_eligibility = fields.Selection(
        [("pending", "بانتظار مراجعة الإغلاق"), ("eligible", "مؤهلة لتمويل جديد"), ("not_eligible", "غير مؤهلة")],
        string="الأهلية لتمويل جديد", compute="_compute_nffcd_funding",
        help="نتيجة «مراجعة الإغلاق» لآخر عقد اتقفل.")

    def _nffcd_valid_document(self, doc_type):
        """Latest non-expired document of this type, else the latest one (may be expired)."""
        self.ensure_one()
        docs = self.nffcd_document_ids.filtered(lambda d: d.type_id == doc_type)
        return docs.filtered(lambda d: d.state != "expired")[:1] or docs[:1]

    @api.depends("nffcd_funding_request_ids", "nffcd_funding_contract_ids.state",
                 "nffcd_funding_contract_ids.closing_state",
                 "nffcd_document_ids.expiry_date", "nffcd_document_ids.type_id")
    def _compute_nffcd_funding(self):
        required = self.env["nffcd.funding.document.type"].search([("required", "=", True)])
        for partner in self:
            contracts = partner.nffcd_funding_contract_ids
            active = contracts.filtered(lambda c: c.state == "active")
            partner.nffcd_funding_request_count = len(partner.nffcd_funding_request_ids)
            partner.nffcd_funding_contract_count = len(contracts)
            partner.nffcd_funding_outstanding = sum(active.mapped("remaining_principal"))
            partner.nffcd_funding_overdue = sum(active.mapped("overdue_amount"))
            last_closed = contracts.filtered(lambda c: c.state == "closed").sorted("id", reverse=True)[:1]
            closing = last_closed.closing_state
            partner.nffcd_funding_eligibility = ("pending" if closing == "none" else closing) if last_closed else False
            if active.filtered("nffcd_is_defaulted"):
                partner.nffcd_funding_status = "defaulted"
            elif active:
                partner.nffcd_funding_status = "active"
            elif contracts.filtered(lambda c: c.state == "closed"):
                partner.nffcd_funding_status = "closed"
            else:
                partner.nffcd_funding_status = "new"
            missing = []
            if partner.nffcd_is_association:
                for doc_type in required:
                    doc = partner._nffcd_valid_document(doc_type)
                    if not doc or doc.state == "expired":
                        missing.append(doc_type.name)
            partner.nffcd_missing_documents = "، ".join(missing)

    def action_nffcd_view_funding_requests(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_funding.action_funding_request")
        action["domain"] = [("partner_id", "=", self.id)]
        action["context"] = {"default_partner_id": self.id}
        return action

    def action_nffcd_view_funding_contracts(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_funding.action_funding_contract")
        action["domain"] = [("partner_id", "=", self.id)]
        action["context"] = {"default_partner_id": self.id}
        return action

    def action_nffcd_new_funding_request(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "nffcd.funding.request",
            "view_mode": "form",
            "context": {"default_partner_id": self.id},
        }


class NffcdFundingRequest(models.Model):
    _name = "nffcd.funding.request"
    _description = "طلب تمويل جمعية"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True
    _citadel_guard_fields = {"partner_id", "amount", "committee_decision", "reject_reason"}
    _citadel_amount_fields = {"amount"}

    name = fields.Char(string="رقم الطلب", default="جديد", readonly=True, copy=False)
    partner_id = fields.Many2one(
        "res.partner", string="الجمعية", required=True, tracking=True,
        domain="[('is_company', '=', True)]")
    company_id = fields.Many2one("res.company", string="الجهة", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    user_id = fields.Many2one("res.users", string="المسؤول", default=lambda self: self.env.user, tracking=True)
    date = fields.Date(string="تاريخ الطلب", required=True, default=fields.Date.context_today, tracking=True)
    amount = fields.Monetary(string="المبلغ المطلوب", required=True, tracking=True)
    purpose = fields.Char(string="الغرض / المشروع", required=True, tracking=True)
    programme_id = fields.Many2one(
        "nffcd.funding.programme", string="برنامج التمويل", tracking=True,
        domain="[('is_copy', '=', False), '|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        help="البرنامج بيحدد نموذج زيارة التقييم، وبيتنقل للعقد لما الطلب يتقبل.")
    review_end_date = fields.Date(string="آخر يوم لدراسة الملف", related="programme_id.review_end_date")
    after_call = fields.Boolean(string="بعد انتهاء الإعلان", compute="_compute_after_call")
    note = fields.Html(string="ملاحظات")
    state = fields.Selection(REQUEST_STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False)
    reject_reason = fields.Text(string="سبب الرفض / التأجيل", copy=False, tracking=True)
    document_line_ids = fields.One2many("nffcd.funding.request.document", "request_id", string="المستندات المطلوبة")
    missing_count = fields.Integer(string="مستندات ناقصة", compute="_compute_missing")
    contract_id = fields.Many2one("nffcd.funding.contract", string="عقد التمويل", readonly=True, copy=False)
    partner_funding_status = fields.Selection(related="partner_id.nffcd_funding_status")
    partner_eligibility = fields.Selection(related="partner_id.nffcd_funding_eligibility")
    partner_outstanding = fields.Monetary(related="partner_id.nffcd_funding_outstanding",
                                          string="باقي تمويل سابق على الجمعية")
    # Field visit
    visit_ids = fields.One2many("nffcd.funding.visit", "request_id", string="الزيارات")
    visit_count = fields.Integer(compute="_compute_visit_count")
    # Scoring (stars 1–5)
    admin_score = fields.Selection(RATINGS, string="إداري", default="0", tracking=True)
    financial_score = fields.Selection(RATINGS, string="مالي", default="0", tracking=True)
    technical_score = fields.Selection(RATINGS, string="فني", default="0", tracking=True)
    history_score = fields.Selection(RATINGS, string="التعامل السابق", compute="_compute_history_score",
                                     store=True, readonly=False, tracking=True)
    total_score = fields.Float(string="الدرجة %", compute="_compute_grade", store=True)
    grade = fields.Selection(GRADES, string="التقدير", compute="_compute_grade", store=True)
    recommendation = fields.Selection(DECISIONS, string="التوصية", compute="_compute_grade", store=True)
    # Committee
    committee_decision = fields.Selection(DECISIONS, string="قرار اللجنة", tracking=True, copy=False)
    committee_date = fields.Date(string="تاريخ اللجنة", copy=False)
    committee_minutes = fields.Html(string="محضر اللجنة", copy=False)
    postpone_date = fields.Date(string="مؤجل حتى", copy=False, tracking=True)

    _amount_positive = models.Constraint("CHECK(amount > 0)", "المبلغ المطلوب لازم يكون أكبر من صفر.")

    @api.depends("document_line_ids.state", "document_line_ids.required")
    def _compute_missing(self):
        for request in self:
            request.missing_count = len(request.document_line_ids.filtered(
                lambda l: l.required and l.state in ("missing", "expired")))

    def _compute_visit_count(self):
        for request in self:
            request.visit_count = len(request.visit_ids)

    @api.depends("partner_id")
    def _compute_history_score(self):
        for request in self:
            partner = request.partner_id
            status = partner.nffcd_funding_status or "new"
            score = HISTORY_SCORE.get(status, "3")
            if status == "active" and partner.nffcd_funding_overdue:
                score = "2"
            elif status == "closed":
                # Closing review result: eligible = 5, not eligible = 1, not reviewed yet = 4.
                score = HISTORY_CLOSING_SCORE.get(partner.nffcd_funding_eligibility, "4")
            request.history_score = score

    @api.depends("admin_score", "financial_score", "technical_score", "history_score")
    def _compute_grade(self):
        for request in self:
            scores = [int(s or 0) for s in (request.admin_score, request.financial_score,
                                            request.technical_score, request.history_score)]
            if not all(scores):
                request.total_score, request.grade, request.recommendation = 0.0, False, False
                continue
            total = sum(scores) * 100.0 / (5 * len(scores))
            request.total_score = total
            request.grade = "a" if total >= 80 else "b" if total >= 65 else "c" if total >= 50 else "d"
            request.recommendation = "approve" if total >= 65 else "postpone" if total >= 50 else "reject"

    # ------------------------------------------------------------------ ORM
    @api.model_create_multi
    def create(self, vals_list):
        requests = super().create(vals_list)
        for request in requests:
            if request.name in (False, "جديد"):
                request.name = self.env["ir.sequence"].with_company(request.company_id).next_by_code(
                    "nffcd.funding.request") or "/"
            request.partner_id.sudo().nffcd_is_association = True
        requests._fill_checklist()
        return requests

    def write(self, vals):
        if "partner_id" in vals and self.filtered(lambda r: r.state != "draft"):
            raise UserError(_("المشكلة: لا يمكن تغيير الجمعية بعد إرسال الطلب.\nالحل: رجّع الطلب «جديد» أولاً."))
        result = super().write(vals)
        if "partner_id" in vals:
            self.partner_id.sudo().write({"nffcd_is_association": True})
            self._fill_checklist()
        return result

    def unlink(self):
        if self.filtered(lambda r: r.state != "draft"):
            raise UserError(_("المشكلة: لا يمكن حذف طلب بعد إرساله.\nالحل: استخدم «رفض» بدلاً من الحذف."))
        return super().unlink()

    def _fill_checklist(self):
        """Add a line per active document type and link the association's existing documents."""
        types = self.env["nffcd.funding.document.type"].search([])
        Line = self.env["nffcd.funding.request.document"]
        for request in self.filtered(lambda r: r.state == "draft"):
            have = request.document_line_ids.type_id
            Line.create([{"request_id": request.id, "type_id": t.id, "required": t.required}
                         for t in types - have])
            for line in request.document_line_ids:
                doc = request.partner_id._nffcd_valid_document(line.type_id)
                if doc != line.document_id:
                    line.document_id = doc

    # ------------------------------------------------------------------ actions
    def action_refresh_documents(self):
        self._fill_checklist()
        return True

    def action_submit(self):
        for request in self:
            if request.state != "draft":
                continue
            request._fill_checklist()
            bad = request.document_line_ids.filtered(lambda l: l.required and l.state in ("missing", "expired"))
            if bad:
                raise UserError(_(
                    "المشكلة: مستندات مطلوبة ناقصة أو منتهية: %(docs)s.\n"
                    "الحل: ارفع الملف في سطر كل مستند (ومعاه تاريخ الانتهاء لو له تاريخ)، ثم اضغط «إرسال للدراسة».",
                    docs="، ".join(bad.type_id.mapped("name"))))
            request.state = "review"
        return True

    def action_plan_visit(self):
        """قيد الدراسة → زيارة: create the field visit and open it."""
        self.ensure_one()
        if self.state != "review":
            raise UserError(_("المشكلة: الطلب لازم يكون «قيد الدراسة».\nالحل: اضغط «إرسال للدراسة» أولاً."))
        visit = self.visit_ids.filtered(lambda v: v.state == "planned")[:1] or self.env["nffcd.funding.visit"].create(
            {"request_id": self.id})
        self.state = "visit"
        return self._open_visit(visit)

    def _open_visit(self, visit):
        return {"type": "ir.actions.act_window", "res_model": "nffcd.funding.visit",
                "res_id": visit.id, "view_mode": "form"}

    def action_view_visits(self):
        self.ensure_one()
        if len(self.visit_ids) == 1:
            return self._open_visit(self.visit_ids)
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_funding.action_funding_visit")
        action["domain"] = [("request_id", "=", self.id)]
        action["context"] = {"default_request_id": self.id}
        return action

    def _on_visit_done(self, visit):
        """Visit finished → تقييم; the visit rating pre-fills the technical score."""
        for request in self.filtered(lambda r: r.state == "visit"):
            values = {"state": "scoring"}
            if request.technical_score in (False, "0"):
                values["technical_score"] = visit.rating
            if visit.is_eval_form:
                # Real form: الإداري = المقر + الهيكل + السجلات، المالي = الدورة المستندية + النقدية.
                for field, parts in (("admin_score", ("hq", "structure", "records")),
                                     ("financial_score", ("cycle", "cash"))):
                    maximum = sum(visit[f"{p}_max"] for p in parts)
                    if request[field] in (False, "0") and maximum:
                        got = sum(visit[f"{p}_score"] for p in parts)
                        values[field] = percent_to_rating(got * 100.0 / maximum)
            request.write(values)

    @api.depends("date", "programme_id.call_end_date")
    def _compute_after_call(self):
        for request in self:
            end = request.programme_id.call_end_date
            request.after_call = bool(end and request.date and request.date > end)

    def action_send_committee(self):
        """تقييم → لجنة: all four scores needed; the decision starts as the recommendation."""
        for request in self:
            if request.state != "scoring":
                continue
            if not request.grade:
                raise UserError(_("المشكلة: التقييم ناقص.\n"
                                  "الحل: اختار النجوم في الإداري والمالي والفني والتعامل السابق، ثم اضغط «إرسال للجنة»."))
            request.write({
                "state": "committee",
                "committee_decision": request.committee_decision or request.recommendation,
                "committee_date": request.committee_date or fields.Date.context_today(request),
            })
        return True

    # ------------------------------------------------------------------ committee via Authority
    def _citadel_authority_document_type(self):
        return "funding_request"

    def _citadel_authority_amount(self):
        return self.amount

    def _citadel_authority_date(self):
        return self.committee_date or self.date

    def _citadel_authority_requester(self):
        return self.user_id or self.create_uid

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({
            "partner_id": self.partner_id.id,
            "decision": self.committee_decision,
            "reason": self.reject_reason or "",
        })
        return values

    def action_submit_decision(self):
        """لجنة: send the committee decision + minutes for approval (default: «مدير التمويل»)."""
        for request in self:
            if request.state != "committee":
                continue
            if request.citadel_authority_state == "pending":
                raise UserError(_("المشكلة: القرار مبعوت للاعتماد بالفعل.\nالحل: استنى قرار مدير التمويل."))
            if not request.committee_decision:
                raise UserError(_("المشكلة: قرار اللجنة فاضي.\nالحل: اختار «قبول» أو «رفض» أو «تأجيل»."))
            if is_html_empty(request.committee_minutes):
                raise UserError(_("المشكلة: محضر اللجنة فاضي.\nالحل: اكتب ملخص المحضر في «محضر اللجنة»."))
            if request.committee_decision != "approve" and not (request.reject_reason or "").strip():
                raise UserError(_("المشكلة: سبب الرفض أو التأجيل فاضي.\nالحل: اكتب السبب في «سبب الرفض / التأجيل»."))
            policy = request._citadel_authority_matching_policy(create=False)[0]
            if not policy:
                self.env["citadel.authority.policy"]._nffcd_funding_default_policy("funding_request", request.company_id)
            request._citadel_authority_start(require_policy=True)
        return True

    def _citadel_authority_on_final_approval(self):
        Contract = self.env["nffcd.funding.contract"]
        for request in self.filtered(lambda r: r.state == "committee"):
            decision = request.committee_decision
            if decision == "approve":
                contract = Contract.create({
                    "partner_id": request.partner_id.id,
                    "company_id": request.company_id.id,
                    "amount": request.amount,
                    "request_id": request.id,
                    # The officer stays «المسؤول» (and Authority requester), not the approving manager.
                    **({"user_id": request.user_id.id} if request.user_id else {}),
                    **({"programme_id": request.programme_id.id} if request.programme_id else {}),
                })
                request.write({"state": "approved", "contract_id": contract.id})
                request.message_post(body=_("اعتُمد قرار اللجنة بالقبول، واتعملت مسودة العقد %(name)s.",
                                            name=contract.name))
            else:
                request.state = "rejected" if decision == "reject" else "postponed"
                request.message_post(body=_("اعتُمد قرار اللجنة: %(decision)s.",
                                            decision=dict(DECISIONS)[decision]))
            request._citadel_authority_complete()
        return True

    def action_back_to_draft(self):
        for request in self:
            if request.state in ("review", "rejected", "postponed"):
                request._citadel_authority_cancel_open()
                request.state = "draft"
        return True

    def action_view_contract(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "nffcd.funding.contract",
            "res_id": self.contract_id.id,
            "view_mode": "form",
        }


class NffcdFundingRequestDocument(models.Model):
    _name = "nffcd.funding.request.document"
    _description = "مستند في طلب تمويل"
    _order = "sequence, id"

    request_id = fields.Many2one("nffcd.funding.request", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="request_id.company_id", store=True)
    type_id = fields.Many2one("nffcd.funding.document.type", string="المستند", required=True)
    sequence = fields.Integer(related="type_id.sequence", store=True)
    required = fields.Boolean(string="مطلوب")
    has_expiry = fields.Boolean(related="type_id.has_expiry")
    document_id = fields.Many2one("nffcd.funding.document", string="مستند الجمعية", readonly=True)
    file = fields.Binary(string="الملف", compute="_compute_file", inverse="_inverse_file")
    file_name = fields.Char(string="اسم الملف", compute="_compute_file", inverse="_inverse_file")
    expiry_date = fields.Date(string="تاريخ الانتهاء", compute="_compute_file", inverse="_inverse_file")
    state = fields.Selection(LINE_STATES, string="الحالة", compute="_compute_state")

    @api.depends("document_id.file", "document_id.expiry_date")
    def _compute_file(self):
        for line in self:
            line.file = line.document_id.file
            # Placeholder: Odoo's list binary widget prints "false" for an empty cell with a filename field.
            line.file_name = line.document_id.file_name or (UPLOAD_HINT if not line.document_id.file else False)
            line.expiry_date = line.document_id.expiry_date

    def _inverse_file(self):
        """Uploading here saves the document on the association profile too."""
        Doc = self.env["nffcd.funding.document"]
        for line in self:
            if not line.file and not line.document_id:
                continue
            name = line.file_name if line.file_name != UPLOAD_HINT else False
            values = {"file": line.file, "file_name": name, "expiry_date": line.expiry_date}
            doc = line.document_id
            # A new file replaces an expired document by a new one, keeping the old for history.
            if doc and (doc.state != "expired" or not line.file or line.file == doc.file):
                doc.write(values)
            else:
                line.document_id = Doc.create(dict(values, partner_id=line.request_id.partner_id.id,
                                                   type_id=line.type_id.id))

    @api.depends("document_id.file", "document_id.state")
    def _compute_state(self):
        for line in self:
            doc = line.document_id
            if not doc or not doc.file:
                line.state = "missing"
            elif doc.state == "expired":
                line.state = "expired"
            elif doc.state == "expiring":
                line.state = "expiring"
            else:
                line.state = "ok"


class NffcdFundingContractRequest(models.Model):
    _inherit = "nffcd.funding.contract"

    request_id = fields.Many2one("nffcd.funding.request", string="طلب التمويل", readonly=True, copy=False)
