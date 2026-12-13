"""Executive memo «مذكرة عرض»: any department → technical office → executive director.

Flow: مسودة ─«إرسال للمكتب الفني»─▶ مسجل (MEMO/year/seq, Authority request starts)
─«عرض على المدير» (technical office approves its step)─▶ قيد القرار
─ ED: «اعتماد» / «تحويل» (final approval) ─▶ توزيع التكليفات (G5: one line pre-filled from the decision)
─ office «إصدار التكليفات» ─▶ قيد التنفيذ (activity per line owner; each owner «تم التنفيذ»)
─ office «اعتماد التكليفات وإغلاق الملف» (all lines تم / ملغي) ─▶ مغلق.
Memos without lines (board report, strategic proposal, older memos) keep the single owner and «إغلاق».
G6 (2026-12-13, ED signs on paper only): optional Authority step «مدير الإدارة» first (state «عند مدير الإدارة»);
after screening the office «طباعة حافظة العرض» (state «عند المدير ورقيًا») and records the paper decision with
«تسجيل قرار المدير» (wizard, signed scan required; decided_by = ED, recorded_by = office): قبول / قبول مع إرسال نسخ /
إبداء رأي (opinion lines → last reply → back to «بانتظار العرض», round 2) / رفض. Close / reject → archive bundle.
                «رفض» (Authority reject) ─▶ مغلق · «استيضاح» (request cancelled) ─▶ مسودة with the question.
The Authority policy (default «المكتب الفني» → «المدير التنفيذي») stays changeable in Authority:
whoever approves the last step sees the decision buttons, earlier steps see «عرض على المدير».
"""

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

STATES = [
    ("draft", "مسودة"),
    ("manager", "عند مدير الإدارة"),
    ("registered", "مسجل"),
    ("decision", "بانتظار العرض"),
    ("paper", "عند المدير ورقيًا"),
    ("opinion", "إبداء رأي"),
    ("assign", "توزيع التكليفات"),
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
    ("leave", "إجازات"),
    ("contract", "عقود"),
    ("project", "مشروعات"),
    ("board_report", "تقرير أداء للمجلس"),
]
DECISIONS = [
    ("approve", "قبول"),
    ("approve_copies", "قبول مع إرسال نسخ"),
    ("opinion", "إبداء رأي"),
    ("reject", "رفض"),
    ("route", "تحويل"),
    ("clarify", "استيضاح"),
]
# Status bar on the memo (G5): the technical office's words for the same states.
STAGES = [
    ("draft", "مسودة"),
    ("dept", "مدير الإدارة"),
    ("incoming", "وارد"),
    ("screening", "فحص"),
    ("presented", "عرض"),
    ("opinion", "إبداء رأي"),
    ("decided", "قرار"),
    ("executing", "تنفيذ"),
    ("closed", "مغلق"),
]
# Memo types that go to the board after the ED instead of being split into assignments.
NO_ASSIGNMENT_TYPES = ("board_report", "strategic")
# G6: archive «الملف الكبير» per memo type
BIG_FILES = {"purchase": "purchase", "leave": "leave", "contract": "contract", "project": "project",
             "programs": "project", "finance": "finance", "cases": "cases", "admin": "admin", "legal": "legal",
             "board_report": "board", "strategic": "board"}
FOLLOW_UP_DAYS = 14
OPINION_DAYS = 7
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
    stage = fields.Selection(STAGES, string="المرحلة", compute="_compute_stage")
    assignment_ids = fields.One2many("nffcd.gov.memo.assignment", "memo_id", string="التكليفات", copy=False)
    assignment_count = fields.Integer(string="عدد التكليفات", compute="_compute_assignment_info")
    assignment_progress = fields.Char(string="التنفيذ", compute="_compute_assignment_info")
    assignments_done = fields.Boolean(compute="_compute_assignment_info")
    issued_by_id = fields.Many2one("res.users", string="أصدر التكليفات", readonly=True, copy=False)
    # G6: paper decisions recorded by the technical office
    decision_round = fields.Integer(string="جولة العرض", readonly=True, copy=False, default=0)
    recorded_by_id = fields.Many2one("res.users", string="سجّل القرار", readonly=True, copy=False)
    decision_attachment_ids = fields.Many2many("ir.attachment", "nffcd_gov_memo_decision_attachment_rel", "memo_id",
                                               "attachment_id", string="القرار الموقّع (صورة)", readonly=True,
                                               copy=False)
    copy_department_ids = fields.Many2many("hr.department", "nffcd_gov_memo_copy_department_rel", "memo_id",
                                           "department_id", string="نسخ إلى", readonly=True, copy=False)
    presented_date = fields.Date(string="تاريخ العرض الورقي", readonly=True, copy=False)
    can_record = fields.Boolean(compute="_compute_permissions")

    can_submit = fields.Boolean(compute="_compute_permissions")
    can_screen = fields.Boolean(compute="_compute_permissions")
    can_decide = fields.Boolean(compute="_compute_permissions")
    can_close = fields.Boolean(compute="_compute_permissions")
    can_issue = fields.Boolean(compute="_compute_permissions")
    is_office = fields.Boolean(compute="_compute_permissions")
    next_step = fields.Char(string="الخطوة الجاية", compute="_compute_permissions")

    # ------------------------------------------------------------------ defaults / computes
    @api.model
    def _default_department(self):
        return self.env.user.sudo().employee_ids.filtered(
            lambda e: e.company_id == self.env.company)[:1].department_id or \
            self.env.user.sudo().employee_ids[:1].department_id

    @api.depends("state", "screening_note")
    def _compute_stage(self):
        stages = {"draft": "draft", "manager": "dept", "decision": "presented", "paper": "presented",
                  "opinion": "opinion", "assign": "decided", "in_progress": "executing", "closed": "closed"}
        for memo in self:
            if memo.state == "registered":
                memo.stage = "screening" if memo.screening_note else "incoming"
            else:
                memo.stage = stages.get(memo.state, "draft")

    @api.depends("assignment_ids.state")
    def _compute_assignment_info(self):
        for memo in self:
            lines = memo.sudo().assignment_ids
            done = lines.filtered(lambda l: l.state == "done")
            active = lines.filtered(lambda l: l.state != "cancel")
            memo.assignment_count = len(lines)
            memo.assignment_progress = _("%(d)s من %(n)s تم", d=len(done), n=len(active)) if lines else False
            memo.assignments_done = bool(lines) and all(l.state in ("done", "cancel") for l in lines)

    @api.depends_context("uid")
    @api.depends("state", "user_id", "owner_id", "assignment_ids.state", "assignment_ids.user_id", "citadel_authority_request_id.state",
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
            memo.can_screen = memo.state in ("manager", "registered", "decision") and my_turn and not last_step
            memo.can_decide = memo.state in ("registered", "decision", "paper") and my_turn and last_step
            # G6: the ED decides on paper; the office records it (round 1 and the final round)
            memo.can_record = office and memo.state in ("decision", "paper") and request.state == "pending" \
                and last_step
            lines = memo.sudo().assignment_ids
            memo.can_issue = memo.state == "assign" and office
            if lines:  # G5: only the technical office closes the file, after every line is تم / ملغي
                memo.can_close = memo.state == "in_progress" and office and memo.assignments_done
            else:
                memo.can_close = memo.state == "in_progress" and (user == memo.owner_id or office or executive)
            my_lines = lines.filtered(lambda l: l.user_id == user and l.state in ("open", "waiting"))
            if memo.state == "draft":
                step = (_("ردّ على الاستيضاح وعدّل المذكرة ثم اضغط «إرسال للمكتب الفني».")
                        if memo.decision == "clarify" else
                        _("اكتب الموضوع والنص وارفق الملفات ثم اضغط «إرسال للمكتب الفني»."))
            elif memo.can_screen and memo.state == "manager":
                step = _("راجع مذكرة إدارتك واضغط «موافقة مدير الإدارة» عشان تروح للمكتب الفني.")
            elif memo.state == "manager":
                step = _("المذكرة عند مدير الإدارة للموافقة.")
            elif memo.can_screen:
                step = _("راجع المذكرة واكتب «رأي المكتب الفني» ثم اضغط «عرض على المدير».")
            elif memo.can_record and memo.state == "decision":
                step = _("اطبع «حافظة العرض» وقدّمها للمدير ورقيًا، وبعد التوقيع اضغط «تسجيل قرار المدير».")
            elif memo.can_record:
                step = _("المذكرة عند المدير ورقيًا. لما ترجع موقّعة اضغط «تسجيل قرار المدير» وارفق صورة القرار.")
            elif memo.state == "opinion":
                step = _("المدير طلب رأي الإدارات (%s). لما آخر رد يوصل المذكرة ترجع للعرض تلقائيًا.",
                         memo.assignment_progress or "")
            elif memo.state == "paper":
                step = _("المذكرة عند المدير التنفيذي ورقيًا.")
            elif memo.can_decide:
                step = _("المدير بيقرر على الورق؛ المكتب الفني بيسجل القرار.")
            elif memo.state == "registered":
                step = _("المذكرة عند المكتب الفني للمراجعة.")
            elif memo.state == "decision":
                step = _("المذكرة عند المدير التنفيذي للقرار.")
            elif memo.state == "assign" and office:
                step = _("وزّع التكليفات: راجع السطر الجاهز، ضيف إجراء لكل جهة، ثم اضغط «إصدار التكليفات».")
            elif memo.state == "assign":
                step = _("المدير التنفيذي قرر. المكتب الفني بيوزع التكليفات.")
            elif memo.state == "in_progress" and lines and memo.can_close:
                step = _("كل التكليفات خلصت. راجع النتائج ثم اضغط «اعتماد التكليفات وإغلاق الملف».")
            elif memo.state == "in_progress" and my_lines:
                step = _("عليك تكليف: في «الإحالات والتكليفات» اضغط «تم التنفيذ» واكتب النتيجة أو ارفق الإثبات.")
            elif memo.state == "in_progress" and lines:
                step = _("التكليفات قيد التنفيذ (%s).", memo.assignment_progress)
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
        for memo in self.filtered(lambda m: m.state in ("registered", "decision", "paper")):
            approver = memo.decided_by_id or self.env.user
            vals = {"state": "in_progress", "decision": memo.decision or "approve",
                    "decision_date": today, "decided_by_id": approver.id}
            if vals["decision"] == "route":
                department = memo.routed_department_id
                vals["owner_id"] = (memo.owner_id or department.manager_id.user_id or memo.user_id).id
            else:
                vals["owner_id"] = (memo.owner_id or memo.user_id).id
            vals["date_due"] = memo.date_due or today + timedelta(days=FOLLOW_UP_DAYS)
            if memo.memo_type not in NO_ASSIGNMENT_TYPES:
                vals["state"] = "assign"
            memo.with_context(nffcd_gov_unlock=True).write(vals)
            memo._citadel_authority_complete()
            if memo.state == "assign":
                memo._nffcd_gov_prefill_assignment()
                continue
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

    def _nffcd_gov_prefill_assignment(self):
        """G5: the ED decision becomes the first assignment line; the office gets «توزيع التكليفات»."""
        self.ensure_one()
        department = self.routed_department_id or self.owner_id.sudo().employee_ids.filtered(
            lambda e: e.company_id == self.company_id)[:1].department_id or self.department_id
        self.env["nffcd.gov.memo.assignment"].sudo().create({
            "memo_id": self.id, "name": (self.decision_note or "").strip() or _("تنفيذ: %s", self.subject),
            "department_id": department.id, "user_id": self.owner_id.id, "date_due": self.date_due,
        })
        office = self._nffcd_gov_office_users()
        for user in office:
            self.activity_schedule("mail.mail_activity_data_todo", user_id=user.id,
                                   summary=_("توزيع تكليفات مذكرة %s", self.name),
                                   note=_("المدير التنفيذي قرر. وزّع التكليفات واضغط «إصدار التكليفات»."))
        self.message_post(
            body=_("قرار المدير التنفيذي: %(d)s. المكتب الفني بيوزع التكليفات.",
                   d=dict(DECISIONS)[self.decision]),
            partner_ids=self.user_id.partner_id.ids, message_type="comment", subtype_xmlid="mail.mt_comment")

    def _nffcd_gov_office_users(self):
        self.ensure_one()
        return self.env.ref("nffcd_governance.group_gov_office").sudo().all_user_ids.filtered(
            lambda u: self.company_id in u.company_ids and not u.share)

    def action_issue_assignments(self):
        """«إصدار التكليفات»: every line goes to its owner (activity + message); memo → قيد التنفيذ."""
        for memo in self:
            if not memo.can_issue:
                raise UserError(_("المشكلة: إصدار التكليفات للمكتب الفني والمذكرة في «توزيع التكليفات».\n"
                                  "الحل: اطلب من المكتب الفني يضغط «إصدار التكليفات»."))
            lines = memo.assignment_ids.filtered(lambda l: l.state in ("open", "waiting"))
            if not lines:
                raise UserError(_("المشكلة: مفيش تكليفات.\nالحل: ضيف سطر في «الإحالات والتكليفات» (الإجراء والجهة والمسؤول)."))
            for line in lines:
                missing = [label for field, label in (("name", _("الإجراء")), ("department_id", _("الجهة")),
                                                      ("user_id", _("المسؤول")), ("date_due", _("الموعد")))
                           if not line[field]]
                if missing:
                    raise UserError(_("المشكلة: تكليف «%(l)s» ناقصه: %(m)s.\nالحل: كمّل البيانات في جدول «الإحالات والتكليفات».",
                                      l=line.name or "-", m="، ".join(missing)))
            memo.sudo().with_context(nffcd_gov_unlock=True).write({
                "state": "in_progress", "issued_by_id": self.env.user.id,
                "owner_id": lines[:1].user_id.id, "date_due": max(lines.mapped("date_due")),
            })
            memo.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            lines.sudo()._nffcd_gov_notify_owner()
            memo.sudo().message_subscribe(partner_ids=lines.user_id.partner_id.ids)
            memo.message_post(
                body=_("اتصدرت %(n)s تكليفات: %(l)s.", n=len(lines),
                       l="، ".join("%s (%s)" % (l.name, l.user_id.name) for l in lines)),
                partner_ids=(lines.user_id | memo.user_id).partner_id.ids,
                message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    def _nffcd_gov_memo_advanced(self):
        """An intermediate Authority step was approved (the technical office screened it)."""
        for memo in self.filtered(lambda m: m.state in ("manager", "registered")):
            request = memo.sudo().citadel_authority_request_id
            waiting = request.step_ids.filtered(lambda s: s.state == "waiting")
            memo.with_context(nffcd_gov_unlock=True).write({"state": "registered" if waiting else "decision"})
            if not waiting:
                memo._nffcd_gov_todo_office(_("اطبع حافظة العرض لمذكرة %s", memo.name),
                                            _("اضغط «طباعة حافظة العرض» وقدّمها للمدير التنفيذي ورقيًا."))

    def _nffcd_gov_memo_rejected(self, reason):
        today = fields.Date.context_today(self)
        for memo in self.filtered(lambda m: m.state in ("manager", "registered", "decision", "paper", "opinion")):
            memo.with_context(nffcd_gov_unlock=True).write({
                "state": "closed", "decision": "reject", "decision_date": today, "closed_date": today,
                "decided_by_id": self.env.user.id,
                "decision_note": memo.decision_note or reason,
            })
            memo.message_post(body=_("المذكرة اترفضت. السبب: %s", reason or ""),
                              partner_ids=memo.user_id.partner_id.ids,
                              message_type="comment", subtype_xmlid="mail.mt_comment")
            memo.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            memo._nffcd_gov_auto_archive()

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
            memo.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            request = memo.sudo().citadel_authority_request_id
            if len(request.step_ids.filtered(lambda s: s.state == "waiting")) >= 2:
                # G6: a step «مدير الإدارة» comes before the office (Authority policy has 3+ steps)
                memo.sudo().with_context(nffcd_gov_unlock=True).write({"state": "manager"})
                memo.message_post(body=_("اتسجلت المذكرة برقم %s ومستنية موافقة مدير الإدارة.", memo.name),
                                  message_type="comment", subtype_xmlid="mail.mt_note")
                continue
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

    # ------------------------------------------------------------------ G6 paper cycle
    def _nffcd_gov_todo_office(self, summary, note):
        for memo in self.sudo():
            for user in memo._nffcd_gov_office_users():
                memo.activity_schedule("mail.mail_activity_data_todo", user_id=user.id, summary=summary, note=note)

    def _nffcd_gov_check_office(self):
        if not self.env.user.has_group("nffcd_governance.group_gov_office"):
            raise UserError(_("المشكلة: الخطوة دي للمكتب الفني بس.\nالحل: ابعت المذكرة للمكتب الفني."))

    def action_print_folder(self):
        """«طباعة حافظة العرض»: one PDF (cover list + memos) for the ED's paper round; memos → «عند المدير ورقيًا»."""
        self._nffcd_gov_check_office()
        bad = self.filtered(lambda m: m.state not in ("decision", "paper"))
        if bad:
            raise UserError(_("المشكلة: «%s» مش جاهزة للعرض.\n"
                              "الحل: اختار المذكرات اللي حالتها «بانتظار العرض» بس.", bad[0].display_name))
        today = fields.Date.context_today(self)
        for memo in self.filtered(lambda m: m.state == "decision"):
            memo.sudo().with_context(nffcd_gov_unlock=True).write({"state": "paper", "presented_date": today})
            memo.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            memo.message_post(body=_("اتطبعت في حافظة العرض واتقدمت للمدير التنفيذي ورقيًا."),
                              message_type="comment", subtype_xmlid="mail.mt_note")
        return self.env.ref("nffcd_governance.action_report_gov_memo_folder").report_action(self)

    def action_record_decision(self):
        """«تسجيل قرار المدير»: the office's one screen for every paper decision."""
        self.ensure_one()
        if not self.can_record:
            raise UserError(_("المشكلة: تسجيل القرار للمكتب الفني والمذكرة «بانتظار العرض» أو «عند المدير ورقيًا».\n"
                              "الحل: افتح «حافظات العرض» واختار المذكرة اللي رجعت موقّعة."))
        return {"type": "ir.actions.act_window", "name": _("تسجيل قرار المدير"),
                "res_model": "nffcd.gov.memo.decision.wizard", "view_mode": "form", "target": "new",
                "context": {"default_memo_id": self.id}}

    def _nffcd_gov_opinion_finished(self):
        """G6 step 5: the last opinion reply → memo back to «بانتظار العرض» (next round) with the replies."""
        for memo in self.sudo().filtered(lambda m: m.state == "opinion"):
            lines = memo.assignment_ids.filtered(lambda l: l.line_type == "opinion")
            if lines and all(l.state in ("done", "cancel") for l in lines):
                memo.with_context(nffcd_gov_unlock=True).write({"state": "decision"})
                memo.message_post(
                    body=_("وصلت كل الآراء: %s. المذكرة رجعت «بانتظار العرض» للجولة الجاية.",
                           "، ".join("%s %s: %s" % (l.reply_name or "", l.department_id.name or l.user_id.name, l.result or _("مرفق"))
                                     for l in lines if l.state == "done")),
                    message_type="comment", subtype_xmlid="mail.mt_comment")
                memo._nffcd_gov_todo_office(_("اعرض مذكرة %s تاني (الآراء وصلت)", memo.name),
                                            _("اضغط «طباعة حافظة العرض» وقدّم المذكرة مع الردود للمدير."))

    def _nffcd_gov_auto_archive(self):
        """G6 step 8: a closed / rejected memo goes to the archive by itself, all files in one record."""
        for memo in self.sudo():
            memo._nffcd_gov_archive_create()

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
            memo.sudo().activity_unlink(["mail.mail_activity_data_todo"])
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
            if memo.assignment_ids and not memo.can_close:
                open_lines = memo.assignment_ids.filtered(lambda l: l.state in ("open", "waiting"))
                if open_lines:
                    raise UserError(_("المشكلة: لسه في %(n)s تكليف مفتوح (%(l)s).\n"
                                      "الحل: كل مسؤول يضغط «تم التنفيذ»، أو المكتب الفني يلغي التكليف اللي مش محتاجينه.",
                                      n=len(open_lines), l="، ".join(open_lines.mapped("name"))))
                raise UserError(_("المشكلة: اعتماد التكليفات وإغلاق الملف للمكتب الفني فقط.\n"
                                  "الحل: اطلب من المكتب الفني يراجع النتائج ويقفل الملف."))
            if not memo.can_close:
                raise UserError(_("المشكلة: «إغلاق» لمسؤول المتابعة أو المكتب الفني وهي «قيد التنفيذ».\nالحل: مسؤول المتابعة يكتب «نتيجة التنفيذ» ويضغط «إغلاق»."))
            if memo.assignment_ids and not (memo.close_note or "").strip():
                done = _("تم")
                memo.sudo().with_context(nffcd_gov_unlock=True).write({"close_note": "\n".join(
                    "%s: %s" % (line.name, line.result or done)
                    for line in memo.sudo().assignment_ids if line.state == "done")})
            memo.sudo().with_context(nffcd_gov_unlock=True).write(
                {"state": "closed", "closed_date": today, "close_note": memo.close_note})
            memo.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            memo.message_post(body=_("اتقفلت المذكرة (%s).", self.env.user.name),
                              partner_ids=memo.user_id.partner_id.ids,
                              message_type="comment", subtype_xmlid="mail.mt_comment")
            memo._nffcd_gov_auto_archive()
        return True

    @api.model
    def _cron_nffcd_gov_memo_late(self, today=None):
        """Daily: memos «قيد التنفيذ» past their due date are flagged «متأخرة»; owner + office are told."""
        today = today or fields.Date.context_today(self)
        # G5: lines first; a memo with lines is late as soon as one of its lines is late.
        self.env["nffcd.gov.memo.assignment"]._nffcd_gov_flag_late(today)
        late = self.sudo().search([("state", "=", "in_progress"), ("is_late", "=", False), "|",
                                   "&", ("assignment_ids", "=", False), ("date_due", "<", today),
                                   ("assignment_ids.is_late", "=", True)])
        office = self.env.ref("nffcd_governance.group_gov_office").sudo().all_user_ids
        for memo in late:
            memo.with_context(nffcd_gov_unlock=True).write({"is_late": True})
            late_lines = memo.assignment_ids.filtered("is_late")
            users = (late_lines.user_id or memo.owner_id) | office.filtered(
                lambda u: memo.company_id in u.company_ids and not u.share)
            memo.message_subscribe(partner_ids=users.partner_id.ids)
            body = _("المذكرة %(num)s متأخرة: تكليفات عدّى موعدها: %(l)s.", num=memo.name,
                     l="، ".join("%s (%s)" % (l.name, l.user_id.name) for l in late_lines)) if late_lines else \
                _("المذكرة %(num)s متأخرة: موعد التنفيذ كان %(due)s. نفذها واضغط «إغلاق».",
                  num=memo.name, due=memo.date_due)
            memo.message_post(
                body=body,
                partner_ids=users.partner_id.ids, message_type="comment", subtype_xmlid="mail.mt_comment")
        return late

    def action_print(self):
        return self.env.ref("nffcd_governance.action_report_gov_memo").report_action(self)

    def _nffcd_gov_label(self, fname):
        self.ensure_one()
        return dict(self._fields[fname]._description_selection(self.env)).get(self[fname]) or ""

    def _nffcd_gov_pdf_lines(self, text, width=80):
        return self.env["nffcd.gov.meeting"]._nffcd_gov_lines(text, width)
