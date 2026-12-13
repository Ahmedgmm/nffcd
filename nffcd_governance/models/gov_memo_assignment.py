"""G5 «تكليفات المكتب الفني»: one ED decision → many assignments, each with its own owner and proof.

Lines live on the memo (tab «التكليفات»). The technical office fills them while the memo is «توزيع التكليفات»,
then «إصدار التكليفات» sends an activity to each owner. The owner sees and edits only their own line:
«تم التنفيذ» (needs a result or a proof file) or «بانتظار مستندات». Late lines are flagged by the memo
late cron. Odoo default checked: mail.activity (no list / status / proof after done) and project.task (extra
app + rights for every department) → this small model; activities are only the notification.
Also here: «لوحة المكتب الفني» (office dashboard, same card pattern as «لوحة المدير التنفيذي»).
"""

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

LINE_STATES = [
    ("open", "جار التنفيذ"),
    ("waiting", "بانتظار مستندات"),
    ("done", "تم"),
    ("cancel", "ملغي"),
]
FOLLOW_STATES = [
    ("open", "جار التنفيذ"),
    ("waiting", "بانتظار مستندات"),
    ("late", "متأخر"),
    ("done", "تم"),
    ("cancel", "ملغي"),
]
LINE_TYPES = [("execute", "تنفيذ"), ("opinion", "إبداء رأي")]
OWNER_FIELDS = {"result", "attachment_ids", "missing_note"}
SENDER_FIELDS = {"sender_reply", "sender_attachment_ids"}
ACTIVE_MEMO_STATES = ("in_progress", "opinion")
ASSIGN_DAYS = 14


class NffcdGovMemoAssignment(models.Model):
    _name = "nffcd.gov.memo.assignment"
    _description = "تكليف من مذكرة عرض"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "memo_id desc, sequence, id"
    _check_company_auto = True
    _mail_post_access = "read"

    memo_id = fields.Many2one("nffcd.gov.memo", string="المذكرة", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="memo_id.company_id", store=True, index=True)
    memo_subject = fields.Char(related="memo_id.subject", string="الموضوع")
    memo_state = fields.Selection(related="memo_id.state", string="حالة المذكرة")
    sequence = fields.Integer(default=10)
    name = fields.Char(string="الإجراء", required=True, tracking=True)
    line_type = fields.Selection(LINE_TYPES, string="النوع", required=True, default="execute", tracking=True)
    file_ids = fields.Many2many("ir.attachment", "nffcd_gov_memo_assignment_file_rel", "line_id", "attachment_id",
                                string="ملفات الموضوع",
                                help="ملفات المذكرة اللي بتروح للجهة دي (بتتملى لوحدها، والمكتب الفني يشيل اللي مش محتاجينه).")
    missing_note = fields.Text(string="المستندات المطلوبة", copy=False)
    sender_reply = fields.Text(string="رد مقدم المذكرة", copy=False)
    sender_attachment_ids = fields.Many2many("ir.attachment", "nffcd_gov_memo_assignment_sender_rel", "line_id",
                                             "attachment_id", string="مستندات مقدم المذكرة", copy=False)
    can_send_docs = fields.Boolean(compute="_compute_can_act")
    department_id = fields.Many2one("hr.department", string="الجهة", tracking=True, index=True, check_company=True)
    user_id = fields.Many2one("res.users", string="المسؤول", tracking=True, index=True,
                              domain=[("share", "=", False)])
    date_due = fields.Date(string="الموعد", tracking=True,
                           default=lambda self: fields.Date.context_today(self) + timedelta(days=ASSIGN_DAYS))
    state = fields.Selection(LINE_STATES, string="الحالة", default="open", required=True, tracking=True, copy=False)
    is_late = fields.Boolean(string="متأخر", readonly=True, copy=False, tracking=True)
    follow_status = fields.Selection(FOLLOW_STATES, string="المتابعة", compute="_compute_follow_status", store=True)
    result = fields.Text(string="نتيجة التنفيذ", copy=False)
    attachment_ids = fields.Many2many("ir.attachment", "nffcd_gov_memo_assignment_attachment_rel", "line_id",
                                      "attachment_id", string="مرفقات الإثبات", copy=False)
    done_date = fields.Date(string="تاريخ التنفيذ", readonly=True, copy=False)
    # G6: own numbers like the customer's design (REF = referral sent, REP = department reply)
    ref_name = fields.Char(string="رقم الإحالة", readonly=True, copy=False, index=True)
    reply_name = fields.Char(string="رقم الرد", readonly=True, copy=False, index=True)
    depends_on_id = fields.Many2one("nffcd.gov.memo.assignment", string="يعتمد على", ondelete="set null",
                                    domain="[('memo_id', '=', memo_id), ('id', '!=', id)]",
                                    help="التكليف ده ميتقفلش قبل ما التكليف التاني يخلص.")
    can_act = fields.Boolean(compute="_compute_can_act")

    @api.depends("state", "is_late")
    def _compute_follow_status(self):
        for line in self:
            line.follow_status = "late" if line.is_late and line.state in ("open", "waiting") else line.state

    @api.depends_context("uid")
    @api.depends("state", "user_id", "memo_id.state")
    def _compute_can_act(self):
        office = self.env.user.has_group("nffcd_governance.group_gov_office")
        for line in self:
            line.can_act = line.memo_id.state in ACTIVE_MEMO_STATES and line.state in ("open", "waiting") \
                and (line.user_id == self.env.user or office)
            line.can_send_docs = line.memo_id.state in ACTIVE_MEMO_STATES and line.state == "waiting" \
                and (line.memo_id.user_id == self.env.user or office)

    @api.onchange("department_id")
    def _onchange_department_id(self):
        if self.department_id.manager_id.user_id:
            self.user_id = self.department_id.manager_id.user_id

    # ------------------------------------------------------------------ ORM
    @api.model_create_multi
    def create(self, vals_list):
        Dept = self.env["hr.department"].sudo()
        Memo = self.env["nffcd.gov.memo"].sudo()
        for vals in vals_list:
            if vals.get("department_id") and not vals.get("user_id"):
                vals["user_id"] = Dept.browse(vals["department_id"]).manager_id.user_id.id or False
            if "file_ids" not in vals and vals.get("memo_id"):  # G6: memo files go with every referral
                vals["file_ids"] = [fields.Command.set(Memo.browse(vals["memo_id"]).attachment_ids.ids)]
        lines = super().create(vals_list)
        lines._nffcd_gov_own_attachments()
        # a line added after «إصدار التكليفات» (or during an opinion round) goes straight to its owner
        lines.filtered(lambda l: l.memo_id.state in ACTIVE_MEMO_STATES and l.user_id)._nffcd_gov_notify_owner()
        return lines

    def write(self, vals):
        sender_only = set(vals) <= SENDER_FIELDS and all(l.memo_id.user_id == self.env.user for l in self)
        if not self.env.su and set(vals) - OWNER_FIELDS and not sender_only \
                and not self.env.user.has_group("nffcd_governance.group_gov_office") \
                and not self.env.user.has_group("base.group_system"):
            raise UserError(_("المشكلة: بيانات التكليف بيحددها المكتب الفني.\n"
                              "الحل: اكتب «نتيجة التنفيذ» أو ارفق الإثبات واضغط «تم التنفيذ»."))
        if set(vals) - OWNER_FIELDS - SENDER_FIELDS - {"sequence"} and not self.env.context.get("nffcd_gov_unlock") \
                and self.filtered(lambda l: l.memo_id.state not in ("assign",) + ACTIVE_MEMO_STATES):
            raise UserError(_("المشكلة: الملف مقفول ومينفعش تعديل التكليفات.\n"
                              "الحل: التكليفات بتتعدل في «توزيع التكليفات» أو «قيد التنفيذ» بس."))
        res = super().write(vals)
        if "attachment_ids" in vals:
            self._nffcd_gov_own_attachments()
        if "user_id" in vals:
            self.filtered(lambda l: l.memo_id.state in ACTIVE_MEMO_STATES and l.state in ("open", "waiting")
                          and l.user_id)._nffcd_gov_notify_owner()
        return res

    def unlink(self):
        if self.filtered(lambda l: l.memo_id.state != "assign"):
            raise UserError(_("المشكلة: التكليف اتصدر ومينفعش يتحذف.\nالحل: اضغط «إلغاء» عليه بدل الحذف."))
        return super().unlink()

    def _nffcd_gov_own_attachments(self):
        for line in self:
            line.attachment_ids.filtered(lambda a: not a.res_id).sudo().write(
                {"res_model": self._name, "res_id": line.id})

    @api.depends("name", "memo_id.name")
    def _compute_display_name(self):
        for line in self:
            line.display_name = "%s - %s" % (line.memo_id.name, line.name) if line.memo_id.name else line.name

    # ------------------------------------------------------------------ notifications
    def _nffcd_gov_number(self, code):
        return self.env["ir.sequence"].sudo().with_company(self.company_id).next_by_code(code)

    def _nffcd_gov_notify_owner(self):
        for line in self.sudo():
            if not line.ref_name:
                line.ref_name = line._nffcd_gov_number("nffcd.gov.memo.ref")
            line.activity_unlink(["mail.mail_activity_data_todo"])
            opinion = line.line_type == "opinion"
            line.activity_schedule(
                "mail.mail_activity_data_todo", date_deadline=line.date_due, user_id=line.user_id.id,
                summary=_("إبداء رأي في مذكرة %s", line.memo_id.name) if opinion
                else _("تكليف من مذكرة %s", line.memo_id.name),
                note=_("%(a)s. اكتب رأيك في «نتيجة التنفيذ» واضغط «إرسال الرد».", a=line.name) if opinion
                else _("%(a)s. لما تخلص اضغط «تم التنفيذ» واكتب النتيجة أو ارفق الإثبات.", a=line.name))
            line.message_subscribe(partner_ids=line.user_id.partner_id.ids)
            line.message_post(body=_("تكليف جديد عليك: %(a)s. الموعد %(d)s.", a=line.name, d=line.date_due),
                              partner_ids=line.user_id.partner_id.ids,
                              message_type="comment", subtype_xmlid="mail.mt_comment")

    # ------------------------------------------------------------------ buttons
    def _nffcd_gov_check_act(self):
        for line in self:
            if not line.can_act:
                raise UserError(_("المشكلة: التكليف ده مش عليك أو مش «جار التنفيذ».\n"
                                  "الحل: افتح «متابعة التكليفات ← عليّ» وشوف التكليفات اللي عليك."))

    def action_open_line(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": _("تكليف"), "res_model": self._name, "res_id": self.id,
                "view_mode": "form", "views": [(False, "form")], "target": "new",
                "context": {"nffcd_gov_dialog": True}}

    def action_done(self):
        """«تم التنفيذ»: needs a result or a proof file; tells the office; last line → office closes the file."""
        self._nffcd_gov_check_act()
        today = fields.Date.context_today(self)
        for line in self:
            if not (line.result or "").strip() and not line.attachment_ids:
                raise UserError(_("المشكلة: ناقص إثبات التنفيذ.\n"
                                  "الحل: اكتب «نتيجة التنفيذ» أو ارفق ملف في «مرفقات الإثبات» ثم اضغط «تم التنفيذ»."))
            if line.depends_on_id and line.depends_on_id.state not in ("done", "cancel"):
                raise UserError(_("المشكلة: التكليف ده مستني «%s» يخلص الأول.\n"
                                  "الحل: استنى لما مسؤوله يضغط «تم التنفيذ».", line.depends_on_id.name))
            line.sudo().write({"state": "done", "done_date": today,
                               "reply_name": line.reply_name or line._nffcd_gov_number("nffcd.gov.memo.reply")})
            line.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            line.memo_id.sudo().message_post(
                body=_("رد %(n)s على الإحالة %(ref)s «%(a)s» (%(u)s): %(r)s", n=line.reply_name,
                       ref=line.ref_name or "-", a=line.name, u=self.env.user.name,
                       r=line.result or _("مرفق إثبات")),
                message_type="comment", subtype_xmlid="mail.mt_comment")
        self.memo_id._nffcd_gov_assignments_finished()
        self.memo_id._nffcd_gov_opinion_finished()
        if self.env.context.get("nffcd_gov_dialog"):
            return {"type": "ir.actions.act_window_close"}
        return True

    def action_wait(self):
        """«بانتظار مستندات»: the owner writes what is missing; the memo sender gets a to-do (G6 step 6)."""
        self._nffcd_gov_check_act()
        for line in self.filtered(lambda l: l.state == "open"):
            missing = (line.missing_note or line.result or "").strip()
            if not missing:
                raise UserError(_("المشكلة: مش مكتوب إيه المستندات الناقصة.\n"
                                  "الحل: اكتبها في «المستندات المطلوبة» ثم اضغط «بانتظار مستندات»."))
            line.sudo().write({"state": "waiting", "missing_note": missing})
            sender = line.memo_id.user_id
            if sender:
                line.sudo().activity_schedule(
                    "mail.mail_activity_data_todo", user_id=sender.id,
                    summary=_("مطلوب مستندات لمذكرة %s", line.memo_id.name),
                    note=_("%(d)s محتاجة: %(m)s. افتح الطلب، ارفق المستندات واضغط «إرسال المستندات».",
                           d=line.department_id.name or line.user_id.name, m=missing))
            line.memo_id.sudo().message_post(
                body=_("التكليف «%(a)s» بانتظار مستندات (%(u)s): %(m)s", a=line.name, u=self.env.user.name,
                       m=missing),
                partner_ids=sender.partner_id.ids, message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    def action_send_docs(self):
        """«إرسال المستندات» (memo sender or office): the reply goes back to the department, line → جار التنفيذ."""
        for line in self:
            if not line.can_send_docs:
                raise UserError(_("المشكلة: إرسال المستندات لمقدم المذكرة والطلب «بانتظار مستندات».\n"
                                  "الحل: افتح النشاط اللي وصلك على الطلب."))
            if not (line.sender_reply or "").strip() and not line.sender_attachment_ids:
                raise UserError(_("المشكلة: مفيش مستندات ولا رد.\n"
                                  "الحل: ارفق المستندات في «مستندات مقدم المذكرة» أو اكتب الرد، ثم اضغط «إرسال المستندات»."))
            line.sender_attachment_ids.filtered(lambda a: not a.res_id).sudo().write(
                {"res_model": self._name, "res_id": line.id})
            line.sudo().write({"state": "open"})
            line.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            line._nffcd_gov_notify_owner()
            line.memo_id.sudo().message_post(
                body=_("مقدم المذكرة بعت المستندات لـ «%(a)s»: %(r)s", a=line.name,
                       r=line.sender_reply or _("مرفقات")),
                message_type="comment", subtype_xmlid="mail.mt_comment")
        if self.env.context.get("nffcd_gov_dialog"):
            return {"type": "ir.actions.act_window_close"}
        return True

    def action_resume(self):
        self._nffcd_gov_check_act()
        self.filtered(lambda l: l.state == "waiting").sudo().write({"state": "open"})
        return True

    def action_cancel(self):
        if not self.env.user.has_group("nffcd_governance.group_gov_office"):
            raise UserError(_("المشكلة: إلغاء التكليف للمكتب الفني فقط.\nالحل: اطلب من المكتب الفني يلغيه."))
        for line in self.filtered(lambda l: l.state in ("open", "waiting")):
            line.sudo().with_context(nffcd_gov_unlock=True).write({"state": "cancel"})
            line.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            line.memo_id.sudo().message_post(body=_("اتلغى التكليف «%s».", line.name),
                                             message_type="comment", subtype_xmlid="mail.mt_note")
        self.memo_id._nffcd_gov_assignments_finished()
        self.memo_id._nffcd_gov_opinion_finished()
        return True

    def action_open_memo(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "nffcd.gov.memo", "res_id": self.memo_id.id,
                "view_mode": "form", "views": [(False, "form")]}

    @api.model
    def _nffcd_gov_flag_late(self, today):
        """Open / waiting lines of memos «قيد التنفيذ» past their date → «متأخر» once; owner + office told."""
        late = self.sudo().search([("state", "in", ("open", "waiting")), ("is_late", "=", False),
                                   ("date_due", "<", today), ("memo_id.state", "in", ACTIVE_MEMO_STATES)])
        for line in late:
            line.write({"is_late": True})
            line.message_post(
                body=_("التكليف متأخر: الموعد كان %(d)s. نفذه واضغط «تم التنفيذ».", d=line.date_due),
                partner_ids=line.user_id.partner_id.ids, message_type="comment", subtype_xmlid="mail.mt_comment")
        return late


class NffcdGovMemoAssignmentHooks(models.Model):
    _inherit = "nffcd.gov.memo"

    def _nffcd_gov_assignments_finished(self):
        """All lines تم / ملغي → activity for the office user who issued them: review and close the file."""
        for memo in self.sudo().filtered(lambda m: m.state == "in_progress" and m.assignments_done):
            user = memo.issued_by_id or memo._nffcd_gov_office_users()[:1]
            if user and not memo.activity_ids.filtered(lambda a: a.user_id == user
                                                       and a.summary == _("إغلاق ملف %s", memo.name)):
                memo.activity_schedule("mail.mail_activity_data_todo", user_id=user.id,
                                       summary=_("إغلاق ملف %s", memo.name),
                                       note=_("كل التكليفات خلصت. راجع النتائج واضغط «اعتماد التكليفات وإغلاق الملف»."))


class NffcdGovOfficeDashboard(models.TransientModel):
    _name = "nffcd.gov.office.dashboard"
    _description = "لوحة المكتب الفني"

    company_id = fields.Many2one("res.company", string="الجهة", readonly=True, default=lambda self: self.env.company)
    new_in = fields.Integer(string="وارد جديد", compute="_compute_numbers")
    preparing = fields.Integer(string="تحت التجهيز", compute="_compute_numbers")
    waiting = fields.Integer(string="بانتظار القرار", compute="_compute_numbers")
    late_lines = fields.Integer(string="تكليفات متأخرة", compute="_compute_numbers")
    action_memo_ids = fields.Many2many("nffcd.gov.memo", string="موضوعات تحتاج إجراء", compute="_compute_numbers")
    decided_memo_ids = fields.Many2many("nffcd.gov.memo", string="آخر القرارات", compute="_compute_numbers")
    paper = fields.Integer(string="عند المدير ورقيًا", compute="_compute_numbers")
    department_ids = fields.Many2many("hr.department", string="متابعة الإدارات", compute="_compute_numbers")

    def _compute_display_name(self):
        for board in self:
            board.display_name = _("لوحة المكتب الفني")

    def _nffcd_gov_domains(self):
        company = [("company_id", "=", self.company_id.id)]
        return {
            "new_in": ("nffcd.gov.memo", company + [("state", "=", "registered"), ("screening_note", "=", False)]),
            "preparing": ("nffcd.gov.memo", company + ["|", "&", ("state", "=", "registered"),
                                                       ("screening_note", "!=", False), ("state", "=", "assign")]),
            "waiting": ("nffcd.gov.memo", company + [("state", "=", "decision")]),
            "paper": ("nffcd.gov.memo", company + [("state", "in", ("paper", "opinion"))]),
            "late_lines": ("nffcd.gov.memo.assignment", company + [("follow_status", "=", "late"),
                                                                  ("memo_id.state", "in", ACTIVE_MEMO_STATES)]),
        }

    @api.depends("company_id")
    def _compute_numbers(self):
        Memo = self.env["nffcd.gov.memo"].sudo()
        for board in self:
            for key, (model, domain) in board._nffcd_gov_domains().items():
                board[key] = self.env[model].sudo().search_count(domain)
            company = [("company_id", "=", board.company_id.id)]
            todo = Memo.search(company + [("state", "in", ("registered", "assign", "in_progress"))], order="id")
            board.action_memo_ids = todo.filtered(lambda m: m.state != "in_progress" or m.assignments_done)
            board.decided_memo_ids = Memo.search(company + [("decision_date", "!=", False),
                                                            ("decision", "in", ("approve", "approve_copies", "route",
                                                                                "reject"))],
                                                 order="decision_date desc, id desc", limit=10)
            open_lines = self.env["nffcd.gov.memo.assignment"].sudo().search(
                company + [("state", "in", ("open", "waiting")), ("memo_id.state", "in", ACTIVE_MEMO_STATES)])
            board.department_ids = open_lines.department_id

    def action_open_card(self):
        self.ensure_one()
        key = self.env.context.get("card")
        model, domain = self._nffcd_gov_domains()[key]
        return {"type": "ir.actions.act_window", "name": self._fields[key].string, "res_model": model,
                "view_mode": "list,form", "views": [(False, "list"), (False, "form")], "domain": domain,
                "context": {"create": False}}

    def action_refresh(self):
        return True

    @api.model
    def action_open_dashboard(self):
        board = self.create({})
        return {"type": "ir.actions.act_window", "name": _("لوحة المكتب الفني"), "res_model": self._name,
                "view_mode": "form", "res_id": board.id, "target": "current"}


class HrDepartment(models.Model):
    """G6 step 7: one card per department on «لوحة المكتب الفني» (open referrals, oldest days open, late)."""
    _inherit = "hr.department"

    gov_open_lines = fields.Integer(string="إحالات مفتوحة", compute="_compute_gov_follow")
    gov_open_days = fields.Integer(string="أقدم إحالة (يوم)", compute="_compute_gov_follow")
    gov_late_lines = fields.Integer(string="متأخر", compute="_compute_gov_follow")

    def _nffcd_gov_open_lines_domain(self):
        return [("department_id", "in", self.ids), ("state", "in", ("open", "waiting")),
                ("memo_id.state", "in", ACTIVE_MEMO_STATES)]

    def _compute_gov_follow(self):
        Line = self.env["nffcd.gov.memo.assignment"].sudo()
        today = fields.Date.context_today(self)
        lines = Line.search(self._nffcd_gov_open_lines_domain()) if self.ids else Line
        for dept in self:
            mine = lines.filtered(lambda l: l.department_id == dept)
            dept.gov_open_lines = len(mine)
            dept.gov_late_lines = len(mine.filtered("is_late"))
            dept.gov_open_days = max([(today - l.create_date.date()).days for l in mine], default=0)

    def action_gov_open_lines(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": _("إحالات %s", self.name),
                "res_model": "nffcd.gov.memo.assignment", "view_mode": "list,form",
                "views": [(False, "list"), (False, "form")], "domain": self._nffcd_gov_open_lines_domain(),
                "context": {"create": False}}
