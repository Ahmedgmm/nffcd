"""Policy / regulation register «السياسات واللوائح» with versions.

Flow: مسودة ─«رفع للاعتماد»─▶ قيد الاعتماد (Authority `gov_policy`, default step «المدير التنفيذي»)
─ ED «موافقة وعرض على المجلس» (final Authority approval) ─▶ agenda line (`policy_id`) in the board of
trustees' next draft meeting (or a new one) + activity to the secretary ─▶ the secretary adds the resolution
from that line (text pre-filled) ─ vote ─▶ «صادر»: the policy becomes «سارية» and the version it replaces
becomes «ملغاة» (archived) · «مرفوض» / ED «رفض»: back to «مسودة» with the reason.
«إصدار جديد» on a «سارية» policy copies it as the next version (same code) for editing.
Readers (every internal user) see only «سارية» policies; editors are the ED office and the ED.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

STATES = [
    ("draft", "مسودة"),
    ("approval", "قيد الاعتماد"),
    ("active", "سارية"),
    ("cancelled", "ملغاة"),
]
POLICY_TYPES = [
    ("policy", "سياسة"),
    ("regulation", "لائحة"),
    ("strategy", "خطة استراتيجية"),
]
APPROVAL_STAGES = [
    ("executive", "عند المدير التنفيذي"),
    ("board", "على جدول أعمال المجلس"),
]
DRAFT_FIELDS = {"code", "name", "policy_type", "summary", "file", "file_name", "previous_id", "version"}


class NffcdGovPolicy(models.Model):
    _name = "nffcd.gov.policy"
    _description = "سياسة / لائحة"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "code, version desc, id desc"
    _check_company_auto = True
    _mail_post_access = "read"

    _citadel_guard_fields = {"code", "name", "policy_type", "summary", "file", "version"}
    _citadel_auto_execute = True

    active = fields.Boolean(default=True)
    code = fields.Char(string="الكود", required=True, tracking=True, index=True)
    name = fields.Char(string="الاسم", required=True, tracking=True)
    policy_type = fields.Selection(POLICY_TYPES, string="النوع", required=True, default="policy", tracking=True)
    version = fields.Integer(string="الإصدار", required=True, default=1, readonly=True, tracking=True)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, readonly=True,
                                 default=lambda self: self.env.company)
    summary = fields.Text(string="ملخص / أهم البنود")
    file = fields.Binary(string="الملف", attachment=True, copy=False)
    file_name = fields.Char(string="اسم الملف", copy=False)
    date_effective = fields.Date(string="تاريخ السريان", tracking=True, copy=False,
                                 help="فاضي = يوم صدور قرار المجلس.")
    previous_id = fields.Many2one("nffcd.gov.policy", string="الإصدار السابق", readonly=True, copy=False,
                                  index=True, context={"active_test": False})
    next_version_ids = fields.One2many("nffcd.gov.policy", "previous_id", string="الإصدارات التالية",
                                       context={"active_test": False})
    replaced_by_id = fields.Many2one("nffcd.gov.policy", string="حل محلها", readonly=True, copy=False,
                                     context={"active_test": False})
    resolution_id = fields.Many2one("nffcd.gov.resolution", string="قرار الاعتماد", readonly=True, copy=False)
    agenda_id = fields.Many2one("nffcd.gov.agenda", string="بند المجلس", readonly=True, copy=False)
    authority_policy_ids = fields.Many2many(
        "citadel.authority.policy", "nffcd_gov_policy_authority_rel", "gov_policy_id", "authority_policy_id",
        string="سياسات الصلاحيات المرتبطة", help="للعلم فقط: سياسات الاعتماد في تطبيق الصلاحيات اللي بتطبق اللائحة دي.")
    approval_stage = fields.Selection(APPROVAL_STAGES, string="مرحلة الاعتماد", readonly=True, copy=False)
    reject_note = fields.Text(string="سبب الرفض", tracking=True, copy=False)
    cancel_note = fields.Text(string="سبب الإلغاء", copy=False)
    state = fields.Selection(STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False,
                             index=True)

    is_editor = fields.Boolean(compute="_compute_permissions")
    can_submit = fields.Boolean(compute="_compute_permissions")
    can_decide = fields.Boolean(compute="_compute_permissions")
    can_new_version = fields.Boolean(compute="_compute_permissions")
    can_cancel = fields.Boolean(compute="_compute_permissions")
    next_step = fields.Char(string="الخطوة الجاية", compute="_compute_permissions")

    _unique_version = models.Constraint("UNIQUE(company_id, code, version)", "الإصدار ده موجود قبل كده لنفس الكود.")

    # ------------------------------------------------------------------ computes
    @api.depends_context("uid")
    @api.depends("state", "approval_stage", "next_version_ids.state", "citadel_authority_request_id.state",
                 "citadel_authority_request_id.step_ids.state")
    def _compute_permissions(self):
        user = self.env.user
        editor = user.has_group("nffcd_governance.group_gov_office") or \
            user.has_group("nffcd_governance.group_gov_executive")
        executive = user.has_group("nffcd_governance.group_gov_executive")
        for policy in self:
            request = policy.sudo().citadel_authority_request_id
            my_turn = request.state == "pending" and request.can_approve
            open_version = policy.sudo().next_version_ids.filtered(lambda p: p.state in ("draft", "approval"))
            policy.is_editor = editor
            policy.can_submit = policy.state == "draft" and editor
            policy.can_decide = policy.state == "approval" and policy.approval_stage == "executive" and my_turn
            policy.can_new_version = policy.state == "active" and editor and not open_version
            policy.can_cancel = policy.state == "active" and executive
            if policy.state == "draft" and editor:
                step = (_("عدّل حسب سبب الرفض ثم اضغط «رفع للاعتماد».") if policy.reject_note else
                        _("اكتب الاسم وارفق ملف السياسة ثم اضغط «رفع للاعتماد»."))
            elif policy.can_decide:
                step = _("راجع السياسة: «موافقة وعرض على المجلس» أو اكتب السبب واضغط «رفض».")
            elif policy.state == "approval" and policy.approval_stage == "executive":
                step = _("السياسة عند المدير التنفيذي.")
            elif policy.state == "approval":
                step = _("على جدول أعمال المجلس: أمين السر يضيف القرار من البند، وبعد ما يبقى «صادر» تبقى سارية.")
            else:
                step = False
            policy.next_step = step

    @api.depends("code", "name", "version")
    def _compute_display_name(self):
        for policy in self:
            name = "[%s] %s" % (policy.code, policy.name) if policy.code else (policy.name or _("سياسة جديدة"))
            policy.display_name = "%s - إصدار %s" % (name, policy.version) if policy.version > 1 else name

    # ------------------------------------------------------------------ ORM
    def write(self, vals):
        if not self.env.context.get("nffcd_gov_unlock") and DRAFT_FIELDS & set(vals) \
                and self.filtered(lambda p: p.state != "draft"):
            raise UserError(_("المشكلة: السياسة اترفعت للاعتماد وبياناتها مقفولة.\n"
                              "الحل: لو محتاج تعديل على سياسة سارية اضغط «إصدار جديد»."))
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda p: p.state != "draft" or p.citadel_authority_request_id or p.resolution_id):
            raise UserError(_("المشكلة: السياسة اترفعت للاعتماد قبل كده ومينفعش تتحذف.\nالحل: المدير التنفيذي يلغيها بـ «إلغاء السياسة» وهي سارية."))
        return super().unlink()

    # ------------------------------------------------------------------ board
    @api.model
    def _nffcd_gov_policy_board(self, company):
        """The board of trustees of the company, else of its nearest parent company."""
        Board = self.env["nffcd.gov.board"].sudo()
        while company:
            board = Board.search([("company_id", "=", company.id), ("board_type", "=", "board")], limit=1)
            if board:
                return board
            company = company.parent_id
        return Board

    def _nffcd_gov_resolution_text(self):
        self.ensure_one()
        label = dict(POLICY_TYPES)[self.policy_type]
        text = _("اعتماد %(type)s «%(name)s» (كود %(code)s) الإصدار %(v)s",
                 type=label, name=self.name, code=self.code, v=self.version)
        if self.previous_id:
            text += _(" بدلا من الإصدار %s", self.previous_id.version)
        return text

    # ------------------------------------------------------------------ Authority
    def _citadel_authority_document_type(self):
        return "gov_policy"

    def _citadel_authority_amount(self):
        return 0.0

    def _citadel_authority_requester(self):
        return self.create_uid

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({"code": self.code or "", "name": self.name or "", "policy_type": self.policy_type or "",
                       "summary": self.summary or "", "version": self.version})
        return values

    def _citadel_authority_on_final_approval(self):
        """The ED approved: put the policy on the board's agenda (next draft meeting, else a new one)."""
        Meeting = self.env["nffcd.gov.meeting"].sudo()
        for policy in self.filtered(lambda p: p.state == "approval" and p.approval_stage == "executive"):
            board = self._nffcd_gov_policy_board(policy.company_id)
            meeting = Meeting.search([("board_id", "=", board.id), ("state", "=", "draft"),
                                      ("date_start", ">=", fields.Datetime.now())], order="date_start", limit=1)
            if not meeting:
                meeting = Meeting.create({"board_id": board.id})
            agenda = self.env["nffcd.gov.agenda"].sudo().create({
                "meeting_id": meeting.id,
                "name": _("اعتماد %(type)s: %(name)s", type=dict(POLICY_TYPES)[policy.policy_type],
                          name=policy.display_name),
                "presenter_id": policy.create_uid.id,
                "policy_id": policy.id,
                "sequence": 90,
            })
            policy.sudo().with_context(nffcd_gov_unlock=True).write(
                {"approval_stage": "board", "agenda_id": agenda.id})
            policy._citadel_authority_complete()
            meeting.activity_schedule(
                "mail.mail_activity_data_todo", user_id=board.secretary_id.id,
                summary=_("بند سياسة جديد"),
                note=_("المدير التنفيذي وافق على «%s». ابعت الدعوة وضيف القرار من البند.", policy.display_name))
            policy.sudo().message_post(
                body=_("المدير التنفيذي وافق، واترفعت للمجلس «%(board)s» في «%(meeting)s».",
                       board=board.name, meeting=meeting.display_name),
                partner_ids=policy.create_uid.partner_id.ids, message_type="comment",
                subtype_xmlid="mail.mt_comment")
        return True

    def _nffcd_gov_policy_rejected(self, reason, by_board=False):
        for policy in self.filtered(lambda p: p.state == "approval"):
            policy.sudo().with_context(nffcd_gov_unlock=True).write(
                {"state": "draft", "approval_stage": False, "agenda_id": False, "reject_note": reason})
            who = _("المجلس") if by_board else _("المدير التنفيذي")
            policy.sudo().activity_schedule(
                "mail.mail_activity_data_todo", user_id=policy.create_uid.id,
                summary=_("السياسة اترفضت"), note=reason)
            policy.sudo().message_post(body=_("%(who)s رفض السياسة. السبب: %(r)s", who=who, r=reason or ""),
                                       partner_ids=policy.create_uid.partner_id.ids,
                                       message_type="comment", subtype_xmlid="mail.mt_comment")

    def _nffcd_gov_board_decided(self, resolution):
        today = fields.Date.context_today(self)
        for policy in self.sudo().filtered(lambda p: p.state == "approval"):
            if resolution.state != "issued":
                policy.write({"resolution_id": resolution.id})
                policy._nffcd_gov_policy_rejected(
                    _("القرار %(num)s مرفوض (%(note)s)", num=resolution.name, note=resolution.result_note or ""),
                    by_board=True)
                continue
            policy.with_context(nffcd_gov_unlock=True).write({
                "state": "active", "approval_stage": False, "resolution_id": resolution.id, "reject_note": False,
                "date_effective": policy.date_effective or today})
            old = policy.previous_id.filtered(lambda p: p.state == "active")
            if old:
                old.with_context(nffcd_gov_unlock=True).write(
                    {"state": "cancelled", "replaced_by_id": policy.id, "active": False,
                     "cancel_note": _("حل محلها الإصدار %s", policy.version)})
                old.message_post(body=_("اتلغت وحل محلها الإصدار %(v)s بالقرار %(num)s.",
                                        v=policy.version, num=resolution.name))
            policy.message_post(
                body=_("المجلس اعتمد السياسة بالقرار %(num)s وبقت سارية من %(d)s.",
                       num=resolution.name, d=policy.date_effective),
                partner_ids=policy.create_uid.partner_id.ids, message_type="comment",
                subtype_xmlid="mail.mt_comment")

    # ------------------------------------------------------------------ steps
    def action_submit(self):
        """«رفع للاعتماد»: Authority request (default policy «المدير التنفيذي» created on first use)."""
        AuthPolicy = self.env["citadel.authority.policy"]
        for policy in self:
            if not policy.can_submit:
                raise UserError(_("المشكلة: الرفع لمكتب المدير التنفيذي أو المدير وهي «مسودة».\nالحل: اطلب من مكتب المدير التنفيذي يضغط «رفع للاعتماد»."))
            if not policy.file and not (policy.summary or "").strip():
                raise UserError(_("المشكلة: السياسة فاضية.\nالحل: ارفق «الملف» أو اكتب «ملخص / أهم البنود»."))
            if not self._nffcd_gov_policy_board(policy.company_id):
                raise UserError(_("المشكلة: مفيش «مجلس أمناء» للجهة دي أو الجهة الأم.\n"
                                  "الحل: مدير الحوكمة يعمل المجلس من «الإعدادات ← المجالس واللجان»."))
            policy.sudo().with_context(nffcd_gov_unlock=True).write(
                {"state": "approval", "approval_stage": "executive", "resolution_id": False})
            if not policy._citadel_authority_matching_policy(create=False)[0]:
                AuthPolicy._nffcd_gov_policy_default_policy(policy.company_id)
            policy.sudo()._citadel_authority_start(require_policy=True)
            policy.activity_unlink(["mail.mail_activity_data_todo"])
            policy.message_post(body=_("اترفعت للمدير التنفيذي."), message_type="comment",
                                subtype_xmlid="mail.mt_note")
        return True

    def action_approve(self):
        """«موافقة وعرض على المجلس»: the ED approves the last Authority step."""
        for policy in self:
            if not policy.can_decide:
                raise UserError(_("المشكلة: الموافقة للمدير التنفيذي (آخر خطوة في الاعتماد) فقط.\nالحل: استنى قرار المدير التنفيذي."))
            policy.sudo().with_context(nffcd_gov_unlock=True).write({"reject_note": False})
            policy.sudo().citadel_authority_request_id.action_approve()
        return True

    def action_reject(self):
        for policy in self:
            if not policy.can_decide:
                raise UserError(_("المشكلة: الرفض للمدير التنفيذي (آخر خطوة في الاعتماد) فقط.\nالحل: استنى قرار المدير التنفيذي."))
            if not (policy.reject_note or "").strip():
                raise UserError(_("المشكلة: ناقص سبب الرفض.\nالحل: اكتبه في «سبب الرفض» ثم اضغط «رفض»."))
            policy.sudo().citadel_authority_request_id._citadel_reject(policy.reject_note)
        return True

    def action_new_version(self):
        """«إصدار جديد»: a draft copy with the next version number, linked to this one."""
        self.ensure_one()
        if not self.can_new_version:
            raise UserError(_("المشكلة: «إصدار جديد» لمكتب المدير التنفيذي على سياسة سارية مالهاش إصدار مفتوح.\nالحل: كمّل الإصدار المفتوح من «كل الإصدارات»."))
        last = self.sudo().with_context(active_test=False).search(
            [("company_id", "=", self.company_id.id), ("code", "=", self.code)], order="version desc", limit=1)
        new = self.copy({"name": self.name, "previous_id": self.id, "version": last.version + 1, "file": self.file,
                         "file_name": self.file_name})
        new.message_post(body=_("إصدار جديد من الإصدار %s. عدّل ثم «رفع للاعتماد».", self.version),
                         message_type="comment", subtype_xmlid="mail.mt_note")
        return {"type": "ir.actions.act_window", "res_model": self._name, "view_mode": "form", "res_id": new.id}

    def action_cancel(self):
        for policy in self:
            if not policy.can_cancel:
                raise UserError(_("المشكلة: إلغاء سياسة سارية للمدير التنفيذي فقط.\nالحل: اطلب من المدير التنفيذي."))
            if not (policy.cancel_note or "").strip():
                raise UserError(_("المشكلة: ناقص سبب الإلغاء.\nالحل: اكتبه في «سبب الإلغاء» ثم اضغط «إلغاء السياسة»."))
            policy.with_context(nffcd_gov_unlock=True).write({"state": "cancelled"})
            policy.message_post(body=_("اتلغت (%(u)s): %(r)s", u=self.env.user.name, r=policy.cancel_note),
                                message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    def action_open_resolution(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "nffcd.gov.resolution", "view_mode": "form",
                "res_id": self.resolution_id.id}

    def action_open_versions(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": _("إصدارات %s", self.code),
            "res_model": self._name, "view_mode": "list,form",
            "domain": [("company_id", "=", self.company_id.id), ("code", "=", self.code)],
            "context": {"active_test": False, "create": False},
        }

    def action_print(self):
        return self.env.ref("nffcd_governance.action_report_gov_policy").report_action(self)

    def _nffcd_gov_label(self, fname):
        self.ensure_one()
        return dict(self._fields[fname]._description_selection(self.env)).get(self[fname]) or ""

    def _nffcd_gov_pdf_lines(self, text, width=80):
        return self.env["nffcd.gov.meeting"]._nffcd_gov_lines(text, width)

    def _nffcd_gov_pdf_plain(self, text, width=60):
        """Like _nffcd_gov_pdf_lines, without «» and () (they also clip Arabic lines in the local wkhtmltopdf)."""
        for mark in "«»()":
            text = (text or "").replace(mark, " ")
        return self._nffcd_gov_pdf_lines(" ".join(text.split()), width)


class NffcdGovAgendaPolicy(models.Model):
    _inherit = "nffcd.gov.agenda"

    policy_id = fields.Many2one("nffcd.gov.policy", string="السياسة / اللائحة", ondelete="set null", index=True,
                                readonly=True)


class NffcdGovResolutionPolicy(models.Model):
    _inherit = "nffcd.gov.resolution"

    policy_id = fields.Many2one(related="agenda_id.policy_id", store=True, string="السياسة / اللائحة", index=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        agenda_id = res.get("agenda_id") or self.env.context.get("default_agenda_id")
        policy = self.env["nffcd.gov.agenda"].sudo().browse(agenda_id).policy_id if agenda_id else False
        if policy and "text" in fields_list and not res.get("text"):
            res["text"] = policy._nffcd_gov_resolution_text()
        return res

    def action_close_voting(self):
        res = super().action_close_voting()
        for resolution in self.sudo().filtered("policy_id"):
            resolution.policy_id._nffcd_gov_board_decided(resolution)
        return res
