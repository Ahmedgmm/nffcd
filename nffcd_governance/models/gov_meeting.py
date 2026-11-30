"""Board meeting «اجتماع»: agenda → invitation (calendar) → held (attendance, quorum) → minutes → approved (locked).

One clear button per step; the banner «الخطوة الجاية» tells the secretary what to do next.
"""

import re
import textwrap
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

from .gov_board import quorum_needed

STATES = [
    ("draft", "مسودة"),
    ("invited", "تم إرسال الدعوة"),
    ("held", "منعقد"),
    ("minutes", "المحضر قيد الاعتماد"),
    ("approved", "معتمد"),
    ("cancelled", "ملغي"),
]
ATTENDANCE = [
    ("present", "حاضر"),
    ("proxy", "بالإنابة"),
    ("excused", "معتذر"),
    ("absent", "غائب"),
]
COUNTED = ("present", "proxy")
# Fields frozen once the minutes are approved.
LOCKED_FIELDS = {"board_id", "date_start", "duration", "location", "minutes", "minutes_file",
                 "minutes_filename", "agenda_ids", "attendance_ids"}


class NffcdGovMeeting(models.Model):
    _name = "nffcd.gov.meeting"
    _description = "اجتماع مجلس / لجنة"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date_start desc, id desc"
    _check_company_auto = True
    _mail_post_access = "read"  # members can comment on their meetings

    name = fields.Char(string="الاجتماع", compute="_compute_name", store=True)
    board_id = fields.Many2one("nffcd.gov.board", string="المجلس / اللجنة", required=True, tracking=True,
                               check_company=True, index=True, default=lambda self: self._default_board())
    company_id = fields.Many2one(related="board_id.company_id", store=True, string="الجهة")
    number = fields.Integer(string="رقم الاجتماع", readonly=True, copy=False)
    year = fields.Integer(string="السنة", compute="_compute_year", store=True)
    date_start = fields.Datetime(string="الموعد", required=True, tracking=True,
                                 default=lambda self: fields.Datetime.now().replace(minute=0, second=0) + timedelta(days=7))
    duration = fields.Float(string="المدة (ساعة)", default=2.0)
    location = fields.Char(string="المكان", tracking=True)
    calendar_event_id = fields.Many2one("calendar.event", string="موعد التقويم", readonly=True, copy=False)
    chairman_id = fields.Many2one(related="board_id.chairman_id", string="الرئيس")
    secretary_id = fields.Many2one(related="board_id.secretary_id", string="أمين السر")
    agenda_ids = fields.One2many("nffcd.gov.agenda", "meeting_id", string="جدول الأعمال", copy=True)
    attendance_ids = fields.One2many("nffcd.gov.attendance", "meeting_id", string="الحضور", copy=False)
    resolution_ids = fields.One2many("nffcd.gov.resolution", "meeting_id", string="القرارات", copy=False)
    resolution_count = fields.Integer(string="عدد القرارات", compute="_compute_resolution_count")
    present_count = fields.Integer(string="الحاضرون", compute="_compute_quorum")
    quorum_needed = fields.Integer(string="المطلوب للنصاب", compute="_compute_quorum")
    quorum_ok = fields.Boolean(string="النصاب مكتمل", compute="_compute_quorum")
    minutes = fields.Html(string="المحضر", sanitize=True)
    minutes_file = fields.Binary(string="المحضر الموقع", attachment=True, copy=False)
    minutes_filename = fields.Char(copy=False)
    approved_by_id = fields.Many2one("res.users", string="اعتمد المحضر", readonly=True, copy=False)
    approved_date = fields.Date(string="تاريخ اعتماد المحضر", readonly=True, copy=False)
    state = fields.Selection(STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False)
    next_step = fields.Char(string="الخطوة الجاية", compute="_compute_next_step")
    is_chairman = fields.Boolean(compute="_compute_is_chairman")

    @api.model
    def _default_board(self):
        """The secretary's own board (first by order) so most secretaries never pick it."""
        return self.env["nffcd.gov.board"].search([("secretary_id", "=", self.env.uid)], limit=1)

    # ------------------------------------------------------------------ computes
    @api.depends("board_id.name", "number", "year", "date_start")
    def _compute_name(self):
        for meeting in self:
            if meeting.number:
                meeting.name = _("%(board)s - اجتماع رقم %(num)s لسنة %(year)s",
                                 board=meeting.board_id.name, num=meeting.number, year=meeting.year)
            elif meeting.board_id:
                meeting.name = _("%s - اجتماع جديد", meeting.board_id.name)
            else:
                meeting.name = _("اجتماع جديد")

    @api.depends("date_start")
    def _compute_year(self):
        for meeting in self:
            meeting.year = meeting.date_start.year if meeting.date_start else 0

    @api.depends("attendance_ids.status", "board_id.member_ids", "board_id.quorum_rule")
    def _compute_quorum(self):
        for meeting in self:
            members = len(meeting.attendance_ids) or len(meeting.board_id.member_ids)
            meeting.present_count = len(meeting.attendance_ids.filtered(lambda a: a.status in COUNTED))
            meeting.quorum_needed = quorum_needed(meeting.board_id.quorum_rule, members)
            meeting.quorum_ok = bool(meeting.quorum_needed) and meeting.present_count >= meeting.quorum_needed

    @api.depends("resolution_ids")
    def _compute_resolution_count(self):
        for meeting in self:
            meeting.resolution_count = len(meeting.resolution_ids)

    @api.depends("state", "agenda_ids", "minutes", "minutes_file", "quorum_ok", "resolution_ids.state")
    def _compute_next_step(self):
        for meeting in self:
            if meeting.state == "draft":
                meeting.next_step = (_("أضف بنود جدول الأعمال والمرفقات ثم اضغط «إرسال الدعوة».")
                                     if not meeting.agenda_ids else _("اضغط «إرسال الدعوة» للأعضاء."))
            elif meeting.state == "invited":
                meeting.next_step = _("يوم الاجتماع: اضغط «بدء الاجتماع» وسجّل الحضور.")
            elif meeting.state == "held":
                open_votes = meeting.resolution_ids.filtered(lambda r: r.state in ("proposed", "voting"))
                meeting.next_step = (_("كمّل تصويت القرارات المفتوحة ثم «إغلاق التصويت» لكل قرار.")
                                     if meeting.quorum_ok and open_votes else
                                     _("لكل بند فيه قرار اضغط «إضافة قرار». اكتب المحضر ثم اضغط «إنهاء الاجتماع».")
                                     if meeting.quorum_ok else
                                     _("النصاب لم يكتمل: عدّل الحضور، أو «إلغاء» الاجتماع."))
            elif meeting.state == "minutes":
                meeting.next_step = _("الرئيس يراجع المحضر ويضغط «اعتماد المحضر». ارفع نسخة موقعة لو موجودة.")
            else:
                meeting.next_step = False

    @api.depends_context("uid")
    @api.depends("board_id.chairman_id")
    def _compute_is_chairman(self):
        for meeting in self:
            meeting.is_chairman = meeting.board_id.chairman_id == self.env.user

    # ------------------------------------------------------------------ ORM
    @api.model_create_multi
    def create(self, vals_list):
        meetings = super().create(vals_list)
        for meeting in meetings:
            meeting._nffcd_gov_fill_attendance()
        return meetings

    def write(self, vals):
        if LOCKED_FIELDS & set(vals) and self.filtered(lambda m: m.state == "approved") \
                and not self.env.context.get("nffcd_gov_unlock"):
            raise UserError(_("المشكلة: المحضر معتمد والاجتماع مقفول.\nالحل: لا يمكن التعديل بعد الاعتماد."))
        res = super().write(vals)
        if {"date_start", "duration", "location"} & set(vals):
            self.filtered("calendar_event_id")._nffcd_gov_sync_event()
        if "board_id" in vals:
            for meeting in self.filtered(lambda m: m.state == "draft"):
                meeting.attendance_ids.unlink()
                meeting._nffcd_gov_fill_attendance()
        return res

    def unlink(self):
        if self.filtered(lambda m: m.state not in ("draft", "cancelled")):
            raise UserError(_("المشكلة: لا يُحذف اجتماع بعد إرسال الدعوة.\nالحل: استخدم «إلغاء»."))
        if any(meeting._nffcd_gov_pending_board_lines() for meeting in self):
            raise UserError(_("المشكلة: الاجتماع فيه بند موازنة أو سياسة مستني قرار المجلس.\n"
                              "الحل: استخدم «إلغاء» بدل الحذف، والبند بيتنقل للاجتماع الجاي لوحده."))
        self.calendar_event_id.sudo().unlink()
        return super().unlink()

    def _nffcd_gov_fill_attendance(self):
        for meeting in self:
            missing = meeting.board_id.member_ids - meeting.attendance_ids.user_id
            if missing:
                self.env["nffcd.gov.attendance"].create(
                    [{"meeting_id": meeting.id, "user_id": user.id} for user in missing])

    def _nffcd_gov_sync_attendance(self):
        """Before the invitation: the attendance list follows the board's current members."""
        for meeting in self:
            meeting.attendance_ids.filtered(lambda a: a.user_id not in meeting.board_id.member_ids).unlink()
            meeting._nffcd_gov_fill_attendance()

    def _nffcd_gov_pending_board_lines(self):
        """Budget / policy lines of this meeting still waiting for a board decision."""
        self.ensure_one()
        lines = self.env["nffcd.gov.agenda"]
        for line in self.sudo().agenda_ids:
            if line.resolution_ids.filtered(lambda r: r.state in ("issued", "rejected")):
                continue
            if line.budget_id and line.budget_id.state == "draft" and line.budget_id.nffcd_gov_agenda_id == line:
                lines |= line
            elif line.policy_id and line.policy_id.state == "approval" and line.policy_id.agenda_id == line:
                lines |= line
        return lines

    def _nffcd_gov_carry_over(self):
        """A meeting ended or cancelled without deciding a budget / policy line: the line moves by itself
        to the board's next draft meeting (a new one if none) so the budget / policy is never stuck."""
        Meeting = self.env["nffcd.gov.meeting"].sudo()
        for meeting in self:
            lines = meeting._nffcd_gov_pending_board_lines()
            if not lines:
                continue
            target = Meeting.search([("board_id", "=", meeting.board_id.id), ("state", "=", "draft"),
                                     ("id", "!=", meeting.id), ("date_start", ">=", fields.Datetime.now())],
                                    order="date_start", limit=1) or Meeting.create({"board_id": meeting.board_id.id})
            for line in lines:
                new = line.with_context(nffcd_gov_unlock=True).copy(
                    {"name": line.name, "meeting_id": target.id, "status": "pending", "discussion": False})
                line.with_context(nffcd_gov_unlock=True).write({"status": "postponed"})
                document = line.budget_id or line.policy_id
                if line.budget_id:
                    line.budget_id.sudo().write({"nffcd_gov_agenda_id": new.id})
                if line.policy_id:
                    line.policy_id.sudo().with_context(nffcd_gov_unlock=True).write({"agenda_id": new.id})
                document.sudo().message_post(
                    body=_("ما اتقررش في «%(m)s» واتنقل لوحده لـ «%(t)s».", m=meeting.name, t=target.name),
                    message_type="comment", subtype_xmlid="mail.mt_note")
            target.activity_schedule(
                "mail.mail_activity_data_todo", user_id=meeting.board_id.secretary_id.id,
                summary=_("بنود مؤجلة"),
                note=_("%(n)s بند اتنقل من «%(m)s» لأنه ما اتقررش. ابعت الدعوة وضيف القرار من البند.",
                       n=len(lines), m=meeting.name))
            meeting.message_post(
                body=_("%(n)s بند (موازنة / سياسة) ما اتقررش واتنقل لوحده لـ «%(t)s».",
                       n=len(lines), t=target.name),
                message_type="comment", subtype_xmlid="mail.mt_note")

    def _nffcd_gov_event_vals(self):
        self.ensure_one()
        agenda = "".join("<li>%s</li>" % item.name for item in self.agenda_ids)
        return {
            "name": self.name,
            "start": self.date_start,
            "stop": self.date_start + timedelta(hours=self.duration or 1),
            "location": self.location or False,
            "user_id": self.board_id.secretary_id.id,
            "partner_ids": [fields.Command.set(self.attendance_ids.user_id.partner_id.ids)],
            "description": "<p>%s</p><ol>%s</ol>" % (_("جدول الأعمال:"), agenda),
        }

    def _nffcd_gov_sync_event(self):
        for meeting in self:
            meeting.calendar_event_id.sudo().write(meeting._nffcd_gov_event_vals())

    def _nffcd_gov_check_secretary(self):
        user = self.env.user
        for meeting in self:
            if not (user == meeting.board_id.secretary_id or user.has_group("nffcd_governance.group_gov_manager")):
                raise UserError(_("المشكلة: الخطوة دي لأمين سر «%s» فقط.\nالحل: اطلب منه يكملها.",
                                  meeting.board_id.name))

    # ------------------------------------------------------------------ steps
    def action_invite(self):
        self._nffcd_gov_check_secretary()
        for meeting in self:
            if meeting.state != "draft":
                raise UserError(_("المشكلة: الدعوة اتبعتت قبل كده.\nالحل: يوم الاجتماع اضغط «بدء الاجتماع»."))
            meeting._nffcd_gov_sync_attendance()
            if not meeting.agenda_ids:
                raise UserError(_("المشكلة: جدول الأعمال فاضي.\nالحل: أضف بند واحد على الأقل ثم «إرسال الدعوة»."))
            if not meeting.attendance_ids:
                raise UserError(_("المشكلة: المجلس مفيهوش أعضاء.\nالحل: أضف الأعضاء في شاشة المجلس."))
            if not meeting.number:
                previous = self.search([("board_id", "=", meeting.board_id.id), ("year", "=", meeting.year),
                                        ("number", ">", 0)], order="number desc", limit=1)
                meeting.number = (previous.number or 0) + 1
            meeting.state = "invited"
            event = self.env["calendar.event"].sudo().with_context(
                no_mail_to_attendees=False).create(meeting._nffcd_gov_event_vals())
            meeting.calendar_event_id = event
            meeting.message_subscribe(partner_ids=meeting.attendance_ids.user_id.partner_id.ids)
            meeting.message_post(
                body=_("تم إرسال الدعوة لـ %(n)s عضو. الموعد %(date)s. ملفات البنود موجودة في جدول الأعمال.",
                       n=len(meeting.attendance_ids), date=fields.Datetime.to_string(meeting.date_start)),
                message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    def action_start(self):
        self._nffcd_gov_check_secretary()
        for meeting in self:
            if meeting.state != "invited":
                raise UserError(_("المشكلة: الدعوة لسه ما اتبعتتش.\nالحل: اضغط «إرسال الدعوة» الأول."))
            meeting._nffcd_gov_fill_attendance()
            meeting.state = "held"
        return True

    def action_end(self):
        self._nffcd_gov_check_secretary()
        for meeting in self:
            if meeting.state != "held":
                raise UserError(_("المشكلة: الاجتماع مش منعقد.\nالحل: اضغط «بدء الاجتماع» الأول."))
            if not meeting.quorum_ok:
                raise UserError(_("المشكلة: النصاب لم يكتمل (حاضر %(p)s من %(n)s مطلوب).\n"
                                  "الحل: عدّل الحضور، أو «إلغاء» الاجتماع.",
                                  p=meeting.present_count, n=meeting.quorum_needed))
            open_votes = meeting.resolution_ids.filtered(lambda r: r.state in ("proposed", "voting"))
            if open_votes:
                raise UserError(_("المشكلة: فيه %s قرار لسه مقترح أو التصويت عليه مفتوح.\n"
                                  "الحل: «إغلاق التصويت» لكل قرار، أو احذف القرار المقترح.", len(open_votes)))
            if not meeting.minutes and not meeting.minutes_file:
                raise UserError(_("المشكلة: المحضر فاضي.\nالحل: اكتب «المحضر» أو ارفع المحضر الموقع."))
            meeting._nffcd_gov_carry_over()
            meeting.state = "minutes"
            if meeting.board_id.chairman_id:
                meeting.activity_schedule(
                    "mail.mail_activity_data_todo", user_id=meeting.board_id.chairman_id.id,
                    summary=_("اعتماد محضر الاجتماع"),
                    note=_("راجع المحضر واضغط «اعتماد المحضر»."))
        return True

    def action_approve_minutes(self):
        user = self.env.user
        for meeting in self:
            if meeting.state != "minutes":
                raise UserError(_("المشكلة: المحضر مش قيد الاعتماد.\nالحل: أمين السر يضغط «إنهاء الاجتماع» الأول."))
            if user != meeting.board_id.chairman_id and not user.has_group("nffcd_governance.group_gov_manager"):
                raise UserError(_("المشكلة: اعتماد المحضر لرئيس «%s» فقط.\nالحل: الرئيس يفتح الاجتماع من النشاط ويضغط «اعتماد المحضر».", meeting.board_id.name))
            # The chairman is a member (read-only): the check above is the permission.
            meeting.sudo().write({"state": "approved", "approved_by_id": user.id,
                                  "approved_date": fields.Date.context_today(meeting)})
            meeting.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            meeting.message_post(body=_("اعتمد %s المحضر. الاجتماع مقفول للتعديل.", user.name),
                                 message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    def action_back_to_held(self):
        self._nffcd_gov_check_secretary()
        for meeting in self:
            if meeting.state != "minutes":
                raise UserError(_("المشكلة: المحضر مش قيد الاعتماد.\nالحل: أمين السر يضغط «إنهاء الاجتماع» الأول."))
            meeting.state = "held"
            meeting.activity_unlink(["mail.mail_activity_data_todo"])
        return True

    def action_cancel(self):
        self._nffcd_gov_check_secretary()
        for meeting in self:
            if meeting.state not in ("draft", "invited", "held"):
                raise UserError(_("المشكلة: لا يُلغى اجتماع بعد كتابة محضره.\nالحل: لو المحضر محتاج تعديل اضغط «تعديل المحضر»."))
            if meeting.resolution_ids.filtered(lambda r: r.state != "proposed"):
                raise UserError(_("المشكلة: الاجتماع فيه قرارات اتصوت عليها.\nالحل: لا يُلغى، كمّل المحضر."))
            if meeting.calendar_event_id:
                meeting.calendar_event_id.sudo().action_archive()
            meeting._nffcd_gov_carry_over()
            meeting.state = "cancelled"
        return True

    def action_reset_draft(self):
        self._nffcd_gov_check_secretary()
        for meeting in self:
            if meeting.state != "cancelled":
                raise UserError(_("المشكلة: الاجتماع مش ملغي.\nالحل: «رجوع لمسودة» للاجتماع الملغي بس."))
            meeting.calendar_event_id.sudo().unlink()
            meeting.state = "draft"
        return True

    def _nffcd_gov_report_date(self):
        """Local date/time text for PDFs: «الإثنين 07/12/2026 الساعة 14:00»."""
        self.ensure_one()
        local = fields.Datetime.context_timestamp(self.with_context(tz=self.env.user.tz or "Africa/Cairo"),
                                                  self.date_start)
        days = ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
        return "%s %s الساعة %s" % (days[local.weekday()], local.strftime("%d/%m/%Y"), local.strftime("%H:%M"))

    @api.model
    def _nffcd_gov_lines(self, text, width=90):
        """Plain text → printable lines for the Arabic PDFs.

        The local wkhtmltopdf (unpatched Qt) cannot wrap Arabic and clips the first word of a line
        that contains «.» «،» «:» «؛», so the text is cut into clauses at that punctuation (the mark
        itself is dropped) and long clauses are wrapped by width. The screen keeps the original text.
        """
        lines = []
        for line in (text or "").splitlines():
            for clause in re.split(r"[.،,:؛;]+(?:\s|$)", line):
                clause = clause.strip(" .،,:؛;")
                if clause:
                    lines.extend(textwrap.wrap(clause, width=width))
        return lines

    def _nffcd_gov_minutes_lines(self):
        self.ensure_one()
        lines = self._nffcd_gov_lines(html2plaintext(self.minutes or ""))
        if not lines and self.minutes_file:
            lines = [_("المحضر الموقع مرفق بالاجتماع")]
        return lines

    def action_open_resolutions(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_governance.action_gov_resolution")
        action.update({"domain": [("meeting_id", "=", self.id)], "context": {"create": False}})
        return action

    def action_print_agenda(self):
        return self.env.ref("nffcd_governance.action_report_gov_agenda").report_action(self)

    def action_print_minutes(self):
        return self.env.ref("nffcd_governance.action_report_gov_minutes").report_action(self)


class NffcdGovAgenda(models.Model):
    _name = "nffcd.gov.agenda"
    _description = "بند جدول الأعمال"
    _order = "meeting_id, sequence, id"

    meeting_id = fields.Many2one("nffcd.gov.meeting", string="الاجتماع", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="meeting_id.company_id", store=True)
    sequence = fields.Integer(string="م", default=10)
    name = fields.Char(string="البند", required=True)
    presenter_id = fields.Many2one("res.users", string="العارض", domain=[("share", "=", False)])
    duration = fields.Integer(string="الوقت (دقيقة)", default=15)
    attachment_ids = fields.Many2many("ir.attachment", "nffcd_gov_agenda_attachment_rel", "agenda_id",
                                      "attachment_id", string="الملفات")
    discussion = fields.Text(string="ملخص المناقشة")
    status = fields.Selection([("pending", "لم يناقش"), ("discussed", "نوقش"), ("postponed", "مؤجل")],
                              string="حالة البند", default="pending", required=True)
    resolution_ids = fields.One2many("nffcd.gov.resolution", "agenda_id", string="القرارات")
    memo_id = fields.Many2one("nffcd.gov.memo", string="مذكرة عرض", ondelete="set null", index=True,
                              domain="[('state', 'in', ('in_progress', 'closed')), ('company_id', '=', company_id)]",
                              help="مذكرة عرض معتمدة اتحولت للمجلس (اختياري).")

    def _check_meeting_open(self, meetings):
        if meetings.filtered(lambda m: m.state == "approved") and not self.env.context.get("nffcd_gov_unlock"):
            raise UserError(_("المشكلة: المحضر معتمد والاجتماع مقفول.\nالحل: لا يمكن تعديل البنود بعد الاعتماد."))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_meeting_open(self.env["nffcd.gov.meeting"].browse([v.get("meeting_id") for v in vals_list]))
        items = super().create(vals_list)
        items._nffcd_gov_own_attachments()
        return items

    def write(self, vals):
        self._check_meeting_open(self.meeting_id)
        res = super().write(vals)
        if "attachment_ids" in vals:
            self._nffcd_gov_own_attachments()
        return res

    def unlink(self):
        self._check_meeting_open(self.meeting_id)
        for meeting in self.meeting_id:
            if meeting._nffcd_gov_pending_board_lines() & self:
                raise UserError(_("المشكلة: البند ده موازنة أو سياسة مستنية قرار المجلس.\n"
                                  "الحل: سيبه. لو ما اتقررش في الاجتماع بيتنقل للاجتماع الجاي لوحده."))
        return super().unlink()

    def action_add_resolution(self):
        """«إضافة قرار» on an agenda line: opens a new resolution for this item (meeting must be held)."""
        self.ensure_one()
        meeting = self.meeting_id
        if meeting.state != "held":
            raise UserError(_("المشكلة: القرار يتضاف والاجتماع «منعقد» بس.\nالحل: اضغط «بدء الاجتماع» الأول."))
        meeting._nffcd_gov_check_secretary()
        return {
            "type": "ir.actions.act_window",
            "name": _("قرار جديد"),
            "res_model": "nffcd.gov.resolution",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": {"default_meeting_id": meeting.id, "default_agenda_id": self.id},
        }

    def _nffcd_gov_own_attachments(self):
        """Attach the files to the meeting so every member who sees the meeting can open them."""
        for item in self:
            item.attachment_ids.filtered(lambda a: not a.res_id).sudo().write(
                {"res_model": "nffcd.gov.meeting", "res_id": item.meeting_id.id})


class NffcdGovAttendance(models.Model):
    _name = "nffcd.gov.attendance"
    _description = "حضور اجتماع"
    _order = "meeting_id, id"

    meeting_id = fields.Many2one("nffcd.gov.meeting", string="الاجتماع", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="meeting_id.company_id", store=True)
    user_id = fields.Many2one("res.users", string="العضو", required=True)
    status = fields.Selection(ATTENDANCE, string="الحضور", default="present", required=True)
    proxy_id = fields.Many2one("res.users", string="ينوب عنه", domain=[("share", "=", False)])
    note = fields.Char(string="ملاحظة")

    _unique_member = models.Constraint("UNIQUE(meeting_id, user_id)", "العضو مسجل مرة واحدة في الاجتماع.")

    def write(self, vals):
        if self.meeting_id.filtered(lambda m: m.state == "approved") and not self.env.context.get("nffcd_gov_unlock"):
            raise UserError(_("المشكلة: المحضر معتمد والاجتماع مقفول.\nالحل: لا يمكن تعديل الحضور بعد الاعتماد."))
        return super().write(vals)
