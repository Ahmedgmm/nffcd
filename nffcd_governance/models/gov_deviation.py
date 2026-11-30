"""Deviations register «الانحرافات» → corrective decision (HLD monitoring cycle).

Flow: any employee (usually «المتابعة والتوجيه») «تسجيل البلاغ» → بلاغ (DEV/year/seq) at the technical office
─«عرض على المدير»─▶ بلاغ at the ED ─ ED «اعتماد القرار التصحيحي» (decision + owner + due) ─▶ قيد التصحيح
(activity to the owner; daily cron flags «متأخر») ─«إغلاق» (owner / office / ED, with the result)─▶ مغلق.
The ED may also «حفظ بدون تصحيح» (reason required) ─▶ مغلق. The ED can decide directly without the office step.
Late resolutions and memos (existing daily crons) open a «تأخير» deviation by themselves, once per document.
No Authority policy (LLD §5): the ED step is a group check.
"""

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

STATES = [
    ("draft", "مسودة"),
    ("reported", "بلاغ"),
    ("correcting", "قيد التصحيح"),
    ("closed", "مغلق"),
]
STAGES = [
    ("office", "عند المكتب الفني"),
    ("executive", "عند المدير التنفيذي"),
]
SOURCES = [
    ("follow_up", "متابعة"),
    ("visit", "زيارة"),
    ("delay", "تأخير"),
    ("other", "أخرى"),
]
SEVERITY = [
    ("low", "بسيط"),
    ("medium", "متوسط"),
    ("high", "جسيم"),
]
CLOSE_REASONS = [
    ("corrected", "تم التصحيح"),
    ("no_action", "حفظ بدون تصحيح"),
]
FOLLOW_UP_DAYS = 14
REPORT_FIELDS = {"source", "department_id", "subject", "description", "severity", "attachment_ids", "date"}


class NffcdGovDeviation(models.Model):
    _name = "nffcd.gov.deviation"
    _description = "انحراف"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"
    _check_company_auto = True
    _mail_post_access = "read"

    name = fields.Char(string="رقم البلاغ", readonly=True, copy=False, default="/", tracking=True)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, readonly=True,
                                 default=lambda self: self.env.company)
    user_id = fields.Many2one("res.users", string="مقدم البلاغ", required=True, readonly=True, index=True,
                              default=lambda self: self.env.user)
    date = fields.Date(string="تاريخ الرصد", required=True, default=fields.Date.context_today)
    source = fields.Selection(SOURCES, string="المصدر", required=True, default="follow_up", tracking=True)
    department_id = fields.Many2one("hr.department", string="الإدارة المعنية", required=True, tracking=True,
                                    index=True, check_company=True)
    subject = fields.Char(string="الموضوع", required=True, tracking=True)
    description = fields.Text(string="وصف الانحراف")
    severity = fields.Selection(SEVERITY, string="الدرجة", required=True, default="medium", tracking=True)
    attachment_ids = fields.Many2many("ir.attachment", "nffcd_gov_deviation_attachment_rel", "deviation_id",
                                      "attachment_id", string="المرفقات")
    resolution_id = fields.Many2one("nffcd.gov.resolution", string="القرار المتأخر", readonly=True, copy=False,
                                    index=True)
    memo_id = fields.Many2one("nffcd.gov.memo", string="المذكرة المتأخرة", readonly=True, copy=False, index=True)
    stage = fields.Selection(STAGES, string="عند", readonly=True, copy=False)
    screening_note = fields.Text(string="رأي المكتب الفني", tracking=True, copy=False)
    decision = fields.Text(string="القرار التصحيحي", tracking=True, copy=False)
    owner_id = fields.Many2one("res.users", string="المسؤول عن التصحيح", tracking=True, copy=False, index=True,
                               domain=[("share", "=", False)])
    date_due = fields.Date(string="موعد التصحيح", tracking=True, copy=False)
    decided_by_id = fields.Many2one("res.users", string="صاحب القرار", readonly=True, copy=False)
    decision_date = fields.Date(string="تاريخ القرار", readonly=True, copy=False)
    is_late = fields.Boolean(string="متأخر", readonly=True, copy=False, tracking=True)
    close_reason = fields.Selection(CLOSE_REASONS, string="نتيجة البلاغ", readonly=True, copy=False, tracking=True)
    close_note = fields.Text(string="نتيجة التصحيح", copy=False)
    closed_date = fields.Date(string="تاريخ الإغلاق", readonly=True, copy=False)
    state = fields.Selection(STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False,
                             index=True)

    is_office = fields.Boolean(compute="_compute_permissions")
    can_report = fields.Boolean(compute="_compute_permissions")
    can_screen = fields.Boolean(compute="_compute_permissions")
    can_decide = fields.Boolean(compute="_compute_permissions")
    can_close = fields.Boolean(compute="_compute_permissions")
    next_step = fields.Char(string="الخطوة الجاية", compute="_compute_permissions")

    # ------------------------------------------------------------------ computes
    @api.depends_context("uid")
    @api.depends("state", "stage", "user_id", "owner_id")
    def _compute_permissions(self):
        user = self.env.user
        office = user.has_group("nffcd_governance.group_gov_office")
        executive = user.has_group("nffcd_governance.group_gov_executive")
        for dev in self:
            dev.is_office = office or executive
            dev.can_report = dev.state == "draft" and (dev.user_id == user or office)
            dev.can_screen = dev.state == "reported" and dev.stage == "office" and office
            dev.can_decide = dev.state == "reported" and executive
            dev.can_close = dev.state == "correcting" and (user == dev.owner_id or office or executive)
            if dev.state == "draft":
                step = _("اكتب الموضوع والوصف واختار الإدارة ثم اضغط «تسجيل البلاغ».")
            elif dev.can_decide:
                step = _("اكتب «القرار التصحيحي» واختار المسؤول ثم «اعتماد القرار التصحيحي»، أو «حفظ بدون تصحيح».")
            elif dev.can_screen:
                step = _("راجع البلاغ واكتب «رأي المكتب الفني» ثم اضغط «عرض على المدير».")
            elif dev.state == "reported":
                step = dict(STAGES)[dev.stage or "office"] + "."
            elif dev.state == "correcting" and user == dev.owner_id:
                step = _("صحّح الانحراف واكتب «نتيجة التصحيح» ثم اضغط «إغلاق».")
            elif dev.state == "correcting":
                step = _("قيد التصحيح عند %s.", dev.owner_id.name or "")
            else:
                step = False
            dev.next_step = step

    @api.depends("name", "subject")
    def _compute_display_name(self):
        for dev in self:
            number = dev.name if dev.name and dev.name != "/" else _("بلاغ جديد")
            dev.display_name = "%s - %s" % (number, dev.subject) if dev.subject else number

    # ------------------------------------------------------------------ ORM
    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if "department_id" in fields_list and not res.get("department_id"):
            employees = self.env.user.sudo().employee_ids
            employee = employees.filtered(lambda e: e.company_id == self.env.company)[:1] or employees[:1]
            if employee.department_id:
                res["department_id"] = employee.department_id.id
        return res

    @api.model_create_multi
    def create(self, vals_list):
        devs = super().create(vals_list)
        devs._nffcd_gov_own_attachments()
        return devs

    def write(self, vals):
        if not self.env.context.get("nffcd_gov_unlock") and REPORT_FIELDS & set(vals) \
                and self.filtered(lambda d: d.state != "draft"):
            raise UserError(_("المشكلة: البلاغ اتسجل وبياناته مقفولة.\n"
                              "الحل: المكتب الفني يكتب أي توضيح في «رأي المكتب الفني» أو في المحادثة."))
        res = super().write(vals)
        if "attachment_ids" in vals:
            self._nffcd_gov_own_attachments()
        return res

    def unlink(self):
        if self.filtered(lambda d: d.state != "draft" or d.name != "/"):
            raise UserError(_("المشكلة: البلاغ اتسجل ومينفعش يتحذف.\nالحل: المكتب الفني يقفله من «حفظ بدون تصحيح» لو مش محتاج."))
        return super().unlink()

    def _nffcd_gov_own_attachments(self):
        for dev in self:
            dev.attachment_ids.filtered(lambda a: not a.res_id).sudo().write(
                {"res_model": self._name, "res_id": dev.id})

    def _nffcd_gov_office_users(self):
        self.ensure_one()
        users = self.env.ref("nffcd_governance.group_gov_office").sudo().all_user_ids
        return users.filtered(lambda u: self.company_id in u.company_ids and not u.share)

    def _nffcd_gov_executive_users(self):
        self.ensure_one()
        users = self.env.ref("nffcd_governance.group_gov_executive").sudo().all_user_ids
        return users.filtered(lambda u: self.company_id in u.company_ids and not u.share)

    def _nffcd_gov_register(self):
        """Number + «بلاغ» at the technical office (activity to the office users)."""
        for dev in self:
            vals = {"state": "reported", "stage": "office"}
            if dev.name == "/":
                vals["name"] = self.env["ir.sequence"].sudo().next_by_code(
                    "nffcd.gov.deviation", sequence_date=dev.date) or "/"
            dev.sudo().with_context(nffcd_gov_unlock=True).write(vals)
            for user in dev._nffcd_gov_office_users()[:1]:
                dev.sudo().activity_schedule("mail.mail_activity_data_todo", user_id=user.id,
                                             summary=_("بلاغ انحراف جديد"), note=dev.subject)
            dev.sudo().message_subscribe(partner_ids=dev._nffcd_gov_office_users().partner_id.ids)
            dev.sudo().message_post(body=_("اتسجل البلاغ برقم %s واتبعت للمكتب الفني.", dev.name),
                                    message_type="comment", subtype_xmlid="mail.mt_note")

    # ------------------------------------------------------------------ steps
    def action_report(self):
        """«تسجيل البلاغ»."""
        for dev in self:
            if not dev.can_report:
                raise UserError(_("المشكلة: التسجيل لمقدم البلاغ أو المكتب الفني وهو «مسودة».\nالحل: اطلب من مقدم البلاغ يضغط «تسجيل البلاغ»."))
            if not (dev.description or "").strip() and not dev.attachment_ids:
                raise UserError(_("المشكلة: البلاغ فاضي.\nالحل: اكتب «وصف الانحراف» أو ارفق التقرير."))
        self._nffcd_gov_register()
        return True

    def action_screen(self):
        """«عرض على المدير»: the technical office passes the report to the ED."""
        for dev in self:
            if not dev.can_screen:
                raise UserError(_("المشكلة: البلاغ مش عند المكتب الفني.\nالحل: افتح البلاغ تاني (ممكن يكون اتعرض على المدير قبل كده)."))
            dev.sudo().with_context(nffcd_gov_unlock=True).write({"stage": "executive"})
            dev.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            for user in dev._nffcd_gov_executive_users()[:1]:
                dev.sudo().activity_schedule("mail.mail_activity_data_todo", user_id=user.id,
                                             summary=_("قرار تصحيحي مطلوب"), note=dev.subject)
            dev.message_post(body=_("المكتب الفني عرض البلاغ على المدير التنفيذي."),
                             message_type="comment", subtype_xmlid="mail.mt_note")
        return True

    def _nffcd_gov_check_decide(self):
        for dev in self:
            if not dev.can_decide:
                raise UserError(_("المشكلة: القرار التصحيحي للمدير التنفيذي فقط، والبلاغ «بلاغ».\nالحل: اضغط «عرض على المدير» وهو يقرر."))

    def action_decide(self):
        """«اعتماد القرار التصحيحي»: owner (chosen or the department manager) + due (chosen or +14 days)."""
        self._nffcd_gov_check_decide()
        today = fields.Date.context_today(self)
        for dev in self:
            if not (dev.decision or "").strip():
                raise UserError(_("المشكلة: ناقص «القرار التصحيحي».\nالحل: اكتب المطلوب ثم اضغط الزرار تاني."))
            owner = dev.owner_id or dev.department_id.sudo().manager_id.user_id
            if not owner:
                raise UserError(_("المشكلة: إدارة «%s» مالهاش مدير له مستخدم.\n"
                                  "الحل: اختار «المسؤول عن التصحيح» بنفسك.", dev.department_id.name))
            dev.sudo().with_context(nffcd_gov_unlock=True).write({
                "state": "correcting", "stage": False, "owner_id": owner.id,
                "date_due": dev.date_due or today + timedelta(days=FOLLOW_UP_DAYS),
                "decided_by_id": self.env.user.id, "decision_date": today,
            })
            dev.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            dev.sudo().activity_schedule(
                "mail.mail_activity_data_todo", date_deadline=dev.date_due, user_id=owner.id,
                summary=_("تصحيح انحراف %s", dev.name), note=dev.decision)
            dev.sudo().message_subscribe(partner_ids=(owner | dev.user_id).partner_id.ids)
            dev.message_post(
                body=_("قرار تصحيحي من المدير التنفيذي. المسؤول %(o)s وموعد التصحيح %(d)s.",
                       o=owner.name, d=dev.date_due),
                partner_ids=(owner | dev.user_id).partner_id.ids,
                message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    def action_dismiss(self):
        """«حفظ بدون تصحيح»: no correction needed (reason in «القرار التصحيحي»)."""
        self._nffcd_gov_check_decide()
        today = fields.Date.context_today(self)
        for dev in self:
            if not (dev.decision or "").strip():
                raise UserError(_("المشكلة: ناقص السبب.\nالحل: اكتب ليه مش محتاج تصحيح في «القرار التصحيحي»."))
            dev.sudo().with_context(nffcd_gov_unlock=True).write({
                "state": "closed", "stage": False, "close_reason": "no_action", "closed_date": today,
                "decided_by_id": self.env.user.id, "decision_date": today})
            dev.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            dev.message_post(body=_("اتحفظ بدون تصحيح: %s", dev.decision), partner_ids=dev.user_id.partner_id.ids,
                             message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    def action_close(self):
        today = fields.Date.context_today(self)
        for dev in self:
            if not dev.can_close:
                raise UserError(_("المشكلة: «إغلاق» للمسؤول عن التصحيح أو المكتب الفني وهو «قيد التصحيح».\nالحل: المسؤول عن التصحيح يكتب «نتيجة التصحيح» ويضغط «إغلاق»."))
            if not (dev.close_note or "").strip():
                raise UserError(_("المشكلة: ناقص «نتيجة التصحيح».\nالحل: اكتب اللي اتعمل ثم اضغط «إغلاق»."))
            dev.sudo().with_context(nffcd_gov_unlock=True).write(
                {"state": "closed", "close_reason": "corrected", "closed_date": today})
            dev.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            dev.message_post(body=_("اتقفل البلاغ: تم التصحيح (%s).", self.env.user.name),
                             partner_ids=(dev.user_id | dev.decided_by_id).partner_id.ids,
                             message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    # ------------------------------------------------------------------ automation
    @api.model
    def _cron_nffcd_gov_deviation_late(self, today=None):
        """Daily: «قيد التصحيح» past the due date → «متأخر»; owner + office are told once."""
        today = today or fields.Date.context_today(self)
        late = self.sudo().search([("state", "=", "correcting"), ("is_late", "=", False), ("date_due", "<", today)])
        for dev in late:
            dev.with_context(nffcd_gov_unlock=True).write({"is_late": True})
            users = dev.owner_id | dev._nffcd_gov_office_users()
            dev.message_subscribe(partner_ids=users.partner_id.ids)
            dev.message_post(
                body=_("الانحراف %(num)s متأخر: موعد التصحيح كان %(due)s. صححه واضغط «إغلاق».",
                       num=dev.name, due=dev.date_due),
                partner_ids=users.partner_id.ids, message_type="comment", subtype_xmlid="mail.mt_comment")
        return late

    @api.model
    def _nffcd_gov_open_delay(self, record, department, subject, description):
        """One «تأخير» report per late resolution / memo, registered at the technical office."""
        field = "resolution_id" if record._name == "nffcd.gov.resolution" else "memo_id"
        Dev = self.sudo().with_context(active_test=False)
        if not department or Dev.search_count([(field, "=", record.id)]):
            return Dev.browse()
        dev = Dev.with_company(record.company_id).create({
            "company_id": record.company_id.id, "user_id": self.env.ref("base.user_root").id,
            "source": "delay", "department_id": department.id, "subject": subject,
            "description": description, "severity": "medium", field: record.id,
        })
        dev._nffcd_gov_register()
        return dev


class NffcdGovResolutionDelay(models.Model):
    _inherit = "nffcd.gov.resolution"

    @api.model
    def _cron_nffcd_gov_late(self, today=None):
        late = super()._cron_nffcd_gov_late(today=today)
        Dev = self.env["nffcd.gov.deviation"]
        for resolution in late:
            Dev._nffcd_gov_open_delay(
                resolution, resolution.department_id or resolution.owner_id.sudo().employee_ids[:1].department_id,
                _("تأخير تنفيذ القرار %s", resolution.name),
                _("القرار %(num)s كان موعد تنفيذه %(due)s والمسؤول %(o)s.\n%(text)s", num=resolution.name,
                  due=resolution.date_due, o=resolution.owner_id.name, text=resolution.text))
        return late


class NffcdGovMemoDelay(models.Model):
    _inherit = "nffcd.gov.memo"

    @api.model
    def _cron_nffcd_gov_memo_late(self, today=None):
        late = super()._cron_nffcd_gov_memo_late(today=today)
        Dev = self.env["nffcd.gov.deviation"]
        for memo in late:
            department = memo.routed_department_id or memo.owner_id.sudo().employee_ids[:1].department_id \
                or memo.department_id
            Dev._nffcd_gov_open_delay(
                memo, department, _("تأخير تنفيذ المذكرة %s", memo.name),
                _("المذكرة %(num)s كان موعد تنفيذها %(due)s والمسؤول %(o)s.\n%(s)s", num=memo.name,
                  due=memo.date_due, o=memo.owner_id.name, s=memo.subject))
        return late
