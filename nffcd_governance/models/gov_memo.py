"""Executive memo «مذكرة عرض»: any department → technical office → executive director.

Flow: مسودة ─«إرسال للمكتب الفني»─▶ مسجل (MEMO/year/seq, Authority request starts)
─«عرض على المدير» (technical office approves its step)─▶ قيد القرار
─ ED: «اعتماد» / «تحويل» (final approval) ─▶ قيد التنفيذ (activity to the follow-up owner) ─«إغلاق»─▶ مغلق
                «رفض» (Authority reject) ─▶ مغلق · «استيضاح» (request cancelled) ─▶ مسودة with the question.
The Authority policy (default «المكتب الفني» → «المدير التنفيذي») stays changeable in Authority:
whoever approves the last step sees the decision buttons, earlier steps see «عرض على المدير».
"""

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

STATES = [
    ("draft", "مسودة"),
    ("registered", "مسجل"),
    ("decision", "قيد القرار"),
    ("in_progress", "قيد التنفيذ"),
    ("closed", "مغلق"),
]
MEMO_TYPES = [
    ("cases", "حالات"),
    ("finance", "مالية"),
    ("admin", "إدارية"),
    ("legal", "قانونية"),
    ("purchase", "مشتريات"),
    ("programs", "برامج"),
    ("board_report", "تقرير أداء للمجلس"),
]
DECISIONS = [
    ("approve", "اعتماد"),
    ("reject", "رفض"),
    ("route", "تحويل"),
    ("clarify", "استيضاح"),
]
FOLLOW_UP_DAYS = 14
DRAFT_FIELDS = {"memo_type", "subject", "body", "department_id", "attachment_ids"}


class NffcdGovMemo(models.Model):
    _name = "nffcd.gov.memo"
    _description = "مذكرة عرض"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "id desc"
    _check_company_auto = True
    _mail_post_access = "read"

    _citadel_guard_fields = {"memo_type", "subject", "body", "department_id"}
    _citadel_auto_execute = True

    name = fields.Char(string="رقم القيد", readonly=True, copy=False, default="/", tracking=True)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, readonly=True,
                                 default=lambda self: self.env.company)
    user_id = fields.Many2one("res.users", string="مقدم المذكرة", required=True, readonly=True, index=True,
                              default=lambda self: self.env.user)
    department_id = fields.Many2one("hr.department", string="الإدارة", required=True, tracking=True, index=True,
                                    default=lambda self: self._default_department(), check_company=True)
    date = fields.Date(string="التاريخ", required=True, readonly=True, default=fields.Date.context_today)
    memo_type = fields.Selection(MEMO_TYPES, string="نوع المذكرة", required=True, tracking=True)
    subject = fields.Char(string="الموضوع", required=True, tracking=True)
    body = fields.Text(string="نص المذكرة")
    attachment_ids = fields.Many2many("ir.attachment", "nffcd_gov_memo_attachment_rel", "memo_id", "attachment_id",
                                      string="المرفقات")
    screening_note = fields.Text(string="رأي المكتب الفني", tracking=True)
    decision = fields.Selection(DECISIONS, string="قرار المدير التنفيذي", readonly=True, tracking=True, copy=False)
    decision_note = fields.Text(string="ملاحظة المدير", tracking=True, copy=False)
    decision_date = fields.Date(string="تاريخ القرار", readonly=True, copy=False)
    decided_by_id = fields.Many2one("res.users", string="صاحب القرار", readonly=True, copy=False)
    routed_department_id = fields.Many2one("hr.department", string="تحويل إلى إدارة", tracking=True, copy=False,
                                           check_company=True, index=True)
    owner_id = fields.Many2one("res.users", string="مسؤول المتابعة", tracking=True, copy=False, index=True,
                               domain=[("share", "=", False)])
    date_due = fields.Date(string="موعد التنفيذ", tracking=True, copy=False)
    is_late = fields.Boolean(string="متأخرة", readonly=True, copy=False, tracking=True)
    close_note = fields.Text(string="نتيجة التنفيذ", copy=False)
    closed_date = fields.Date(string="تاريخ الإغلاق", readonly=True, copy=False)
    agenda_ids = fields.One2many("nffcd.gov.agenda", "memo_id", string="بنود الاجتماعات")
    state = fields.Selection(STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False,
                             index=True)

    can_submit = fields.Boolean(compute="_compute_permissions")
    can_screen = fields.Boolean(compute="_compute_permissions")
    can_decide = fields.Boolean(compute="_compute_permissions")
    can_close = fields.Boolean(compute="_compute_permissions")
    is_office = fields.Boolean(compute="_compute_permissions")
    next_step = fields.Char(string="الخطوة الجاية", compute="_compute_permissions")

    # ------------------------------------------------------------------ defaults / computes
    @api.model
    def _default_department(self):
        return self.env.user.sudo().employee_ids.filtered(
            lambda e: e.company_id == self.env.company)[:1].department_id or \
            self.env.user.sudo().employee_ids[:1].department_id

    @api.depends_context("uid")
    @api.depends("state", "user_id", "owner_id", "citadel_authority_request_id.state",
                 "citadel_authority_request_id.step_ids.state")
    def _compute_permissions(self):
        user = self.env.user
        office = user.has_group("nffcd_governance.group_gov_office")
        executive = user.has_group("nffcd_governance.group_gov_executive")
        for memo in self:
            request = memo.sudo().citadel_authority_request_id
            my_turn = request.state == "pending" and request.can_approve
            last_step = not request.step_ids.filtered(lambda s: s.state == "waiting")
            memo.is_office = office or executive
            memo.can_submit = memo.state == "draft" and (memo.user_id == user or office)
            memo.can_screen = memo.state in ("registered", "decision") and my_turn and not last_step
            memo.can_decide = memo.state in ("registered", "decision") and my_turn and last_step
            memo.can_close = memo.state == "in_progress" and (user == memo.owner_id or office or executive)
            if memo.state == "draft":
                step = (_("ردّ على الاستيضاح وعدّل المذكرة ثم اضغط «إرسال للمكتب الفني».")
                        if memo.decision == "clarify" else
                        _("اكتب الموضوع والنص وارفق الملفات ثم اضغط «إرسال للمكتب الفني»."))
            elif memo.can_screen:
                step = _("راجع المذكرة واكتب «رأي المكتب الفني» ثم اضغط «عرض على المدير».")
            elif memo.can_decide:
                step = _("اختار القرار: «اعتماد» أو «تحويل» لإدارة أو «رفض» أو «استيضاح».")
            elif memo.state == "registered":
                step = _("المذكرة عند المكتب الفني للمراجعة.")
            elif memo.state == "decision":
                step = _("المذكرة عند المدير التنفيذي للقرار.")
            elif memo.state == "in_progress" and user == memo.owner_id:
                step = _("نفّذ المطلوب واكتب «نتيجة التنفيذ» ثم اضغط «إغلاق».")
            elif memo.state == "in_progress" and memo.can_close:
                step = _("قيد التنفيذ عند %s. اضغط «إغلاق» بعد ما يخلص.", memo.owner_id.name or "")
            elif memo.state == "in_progress":
                step = _("قيد التنفيذ عند %s.", memo.owner_id.name or "")
            else:
                step = False
            memo.next_step = step

    @api.depends("name", "subject")
    def _compute_display_name(self):
        for memo in self:
            number = memo.name if memo.name and memo.name != "/" else _("مذكرة جديدة")
            memo.display_name = "%s - %s" % (number, memo.subject) if memo.subject else number

    # ------------------------------------------------------------------ ORM
    @api.model_create_multi
    def create(self, vals_list):
        memos = super().create(vals_list)
        memos._nffcd_gov_own_attachments()
        return memos

    def write(self, vals):
        if not self.env.context.get("nffcd_gov_unlock") and DRAFT_FIELDS & set(vals) \
                and self.filtered(lambda m: m.state != "draft"):
            raise UserError(_("المشكلة: المذكرة اتبعتت وبياناتها مقفولة.\n"
                              "الحل: لو محتاج تعديل، المكتب الفني أو المدير يضغط «استيضاح» فترجع لك."))
        res = super().write(vals)
        if "attachment_ids" in vals:
            self._nffcd_gov_own_attachments()
        return res

    def unlink(self):
        if self.filtered(lambda m: m.state != "draft" or m.name != "/"):
            raise UserError(_("المشكلة: المذكرة اتسجلت ومينفعش تتحذف.\nالحل: المدير التنفيذي يرفضها، أو تتقفل بعد التنفيذ."))
        return super().unlink()

    def _nffcd_gov_own_attachments(self):
        for memo in self:
            memo.attachment_ids.filtered(lambda a: not a.res_id).sudo().write(
                {"res_model": self._name, "res_id": memo.id})

    # ------------------------------------------------------------------ Authority
    def _citadel_authority_document_type(self):
        return "gov_memo"

    def _citadel_authority_amount(self):
        return 0.0

    def _citadel_authority_requester(self):
        return self.user_id or self.create_uid

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({
            "memo_type": self.memo_type or "",
            "subject": self.subject or "",
            "body": self.body or "",
            "department_id": self.department_id.id,
        })
        return values

    def _citadel_authority_on_final_approval(self):
        """Last approval = the ED decided «اعتماد» or «تحويل» (or approved from the Authority app)."""
        today = fields.Date.context_today(self)
        for memo in self.filtered(lambda m: m.state in ("registered", "decision")):
            approver = memo.decided_by_id or self.env.user
            vals = {"state": "in_progress", "decision": memo.decision or "approve",
                    "decision_date": today, "decided_by_id": approver.id}
            if vals["decision"] == "route":
                department = memo.routed_department_id
                vals["owner_id"] = (memo.owner_id or department.manager_id.user_id or memo.user_id).id
            else:
                vals["owner_id"] = (memo.owner_id or memo.user_id).id
            vals["date_due"] = memo.date_due or today + timedelta(days=FOLLOW_UP_DAYS)
            memo.with_context(nffcd_gov_unlock=True).write(vals)
            memo._citadel_authority_complete()
            memo.activity_schedule(
                "mail.mail_activity_data_todo", date_deadline=memo.date_due, user_id=memo.owner_id.id,
                summary=_("تنفيذ مذكرة %s", memo.name),
                note=memo.decision_note or memo.subject)
            memo.message_subscribe(partner_ids=(memo.owner_id | memo.user_id).partner_id.ids)
            memo.message_post(
                body=_("قرار المدير التنفيذي: %(d)s. مسؤول المتابعة %(o)s وموعد التنفيذ %(due)s.",
                       d=dict(DECISIONS)[memo.decision], o=memo.owner_id.name, due=memo.date_due),
                partner_ids=memo.user_id.partner_id.ids, message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    def _nffcd_gov_memo_advanced(self):
        """An intermediate Authority step was approved (the technical office screened it)."""
        self.filtered(lambda m: m.state == "registered").with_context(nffcd_gov_unlock=True).write(
            {"state": "decision"})

    def _nffcd_gov_memo_rejected(self, reason):
        today = fields.Date.context_today(self)
        for memo in self.filtered(lambda m: m.state in ("registered", "decision")):
            memo.with_context(nffcd_gov_unlock=True).write({
                "state": "closed", "decision": "reject", "decision_date": today, "closed_date": today,
                "decided_by_id": self.env.user.id,
                "decision_note": memo.decision_note or reason,
            })
            memo.message_post(body=_("المذكرة اترفضت. السبب: %s", reason or ""),
                              partner_ids=memo.user_id.partner_id.ids,
                              message_type="comment", subtype_xmlid="mail.mt_comment")

    # ------------------------------------------------------------------ steps
    def action_submit(self):
        """«إرسال للمكتب الفني»: number + Authority request (default policy created on first use)."""
        Policy = self.env["citadel.authority.policy"]
        for memo in self:
            if not memo.can_submit:
                raise UserError(_("المشكلة: الإرسال لصاحب المذكرة أو المكتب الفني وهي «مسودة».\nالحل: اطلب من صاحب المذكرة يضغط «إرسال للمكتب الفني»."))
            if not (memo.body or "").strip() and not memo.attachment_ids:
                raise UserError(_("المشكلة: المذكرة فاضية.\nالحل: اكتب «نص المذكرة» أو ارفق الملف."))
            vals = {"state": "registered", "decision": False, "decided_by_id": False}
            if memo.name == "/":
                vals["name"] = self.env["ir.sequence"].sudo().next_by_code(
                    "nffcd.gov.memo", sequence_date=memo.date) or "/"
            memo.sudo().with_context(nffcd_gov_unlock=True).write(vals)
            if not memo._citadel_authority_matching_policy(create=False)[0]:
                Policy._nffcd_gov_memo_default_policy(memo.company_id)
            memo.sudo()._citadel_authority_start(require_policy=True)
            memo.activity_unlink(["mail.mail_activity_data_todo"])
            memo.message_post(body=_("اتسجلت المذكرة برقم %s واتبعتت للمكتب الفني.", memo.name),
                              message_type="comment", subtype_xmlid="mail.mt_note")
        return True

    def action_screen(self):
        """«عرض على المدير»: the technical office approves its Authority step."""
        for memo in self:
            if not memo.can_screen:
                raise UserError(_("المشكلة: المذكرة مش منتظراك في المرحلة دي.\nالحل: افتح «تنتظر قراري» وشوف المذكرات اللي عليك."))
            memo.sudo().citadel_authority_request_id.action_approve()
            memo.sudo()._nffcd_gov_memo_advanced()
        return True

    def _nffcd_gov_check_decide(self):
        for memo in self:
            if not memo.can_decide:
                raise UserError(_("المشكلة: القرار للمدير التنفيذي (آخر خطوة في الاعتماد) فقط.\nالحل: لو انت المكتب الفني اضغط «عرض على المدير»."))

    def action_decide_approve(self):
        self._nffcd_gov_check_decide()
        for memo in self:
            memo.with_context(nffcd_gov_unlock=True).sudo().write(
                {"decision": "approve", "decided_by_id": self.env.user.id})
            memo.sudo().citadel_authority_request_id.action_approve()
        return True

    def action_decide_route(self):
        self._nffcd_gov_check_decide()
        for memo in self:
            department = memo.routed_department_id
            if not department:
                raise UserError(_("المشكلة: ناقص «تحويل إلى إدارة».\nالحل: اختار الإدارة ثم اضغط «تحويل»."))
            if not memo.owner_id and not department.manager_id.user_id:
                raise UserError(_("المشكلة: إدارة «%s» مالهاش مدير له مستخدم.\n"
                                  "الحل: اختار «مسؤول المتابعة» بنفسك ثم اضغط «تحويل».", department.name))
            memo.with_context(nffcd_gov_unlock=True).sudo().write(
                {"decision": "route", "decided_by_id": self.env.user.id})
            memo.sudo().citadel_authority_request_id.action_approve()
        return True

    def action_decide_reject(self):
        self._nffcd_gov_check_decide()
        for memo in self:
            if not (memo.decision_note or "").strip():
                raise UserError(_("المشكلة: ناقص سبب الرفض.\nالحل: اكتبه في «ملاحظة المدير» ثم اضغط «رفض»."))
            memo.sudo().citadel_authority_request_id._citadel_reject(memo.decision_note)
        return True

    def action_clarify(self):
        """«استيضاح»: back to the requester with the question; the Authority request is cancelled."""
        for memo in self:
            if not (memo.can_screen or memo.can_decide):
                raise UserError(_("المشكلة: الاستيضاح لمن عليه الدور في الاعتماد.\nالحل: اطلب من المكتب الفني أو المدير التنفيذي."))
            question = (memo.decision_note if memo.can_decide else memo.screening_note) or ""
            if not question.strip():
                field = _("ملاحظة المدير") if memo.can_decide else _("رأي المكتب الفني")
                raise UserError(_("المشكلة: ناقص السؤال.\nالحل: اكتب المطلوب توضيحه في «%s» ثم اضغط «استيضاح».",
                                  field))
            memo.sudo().citadel_authority_request_id._citadel_cancel(note=_("استيضاح: %s", question))
            memo.sudo().with_context(nffcd_gov_unlock=True).write(
                {"state": "draft", "decision": "clarify", "decided_by_id": self.env.user.id})
            memo.sudo().activity_schedule(
                "mail.mail_activity_data_todo", user_id=memo.user_id.id,
                summary=_("استيضاح على مذكرة %s", memo.name), note=question)
            memo.message_post(body=_("استيضاح من %(u)s: %(q)s", u=self.env.user.name, q=question),
                              partner_ids=memo.user_id.partner_id.ids,
                              message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    def action_close(self):
        today = fields.Date.context_today(self)
        for memo in self:
            if not memo.can_close:
                raise UserError(_("المشكلة: «إغلاق» لمسؤول المتابعة أو المكتب الفني وهي «قيد التنفيذ».\nالحل: مسؤول المتابعة يكتب «نتيجة التنفيذ» ويضغط «إغلاق»."))
            memo.sudo().with_context(nffcd_gov_unlock=True).write(
                {"state": "closed", "closed_date": today, "close_note": memo.close_note})
            memo.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            memo.message_post(body=_("اتقفلت المذكرة (%s).", self.env.user.name),
                              partner_ids=memo.user_id.partner_id.ids,
                              message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    @api.model
    def _cron_nffcd_gov_memo_late(self, today=None):
        """Daily: memos «قيد التنفيذ» past their due date are flagged «متأخرة»; owner + office are told."""
        today = today or fields.Date.context_today(self)
        late = self.sudo().search([("state", "=", "in_progress"), ("is_late", "=", False),
                                   ("date_due", "<", today)])
        office = self.env.ref("nffcd_governance.group_gov_office").sudo().all_user_ids
        for memo in late:
            memo.with_context(nffcd_gov_unlock=True).write({"is_late": True})
            users = memo.owner_id | office.filtered(lambda u: memo.company_id in u.company_ids and not u.share)
            memo.message_subscribe(partner_ids=users.partner_id.ids)
            memo.message_post(
                body=_("المذكرة %(num)s متأخرة: موعد التنفيذ كان %(due)s. نفذها واضغط «إغلاق».",
                       num=memo.name, due=memo.date_due),
                partner_ids=users.partner_id.ids, message_type="comment", subtype_xmlid="mail.mt_comment")
        return late

    def action_print(self):
        return self.env.ref("nffcd_governance.action_report_gov_memo").report_action(self)

    def _nffcd_gov_label(self, fname):
        self.ensure_one()
        return dict(self._fields[fname]._description_selection(self.env)).get(self[fname]) or ""

    def _nffcd_gov_pdf_lines(self, text, width=80):
        return self.env["nffcd.gov.meeting"]._nffcd_gov_lines(text, width)
