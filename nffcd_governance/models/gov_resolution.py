"""Board resolution «قرار» and its votes «صوت».

Flow: مقترح (added from an agenda line while the meeting is «منعقد») ─«فتح التصويت»─▶ تصويت
(one vote line per present member) ─«إغلاق التصويت»─▶ صادر / مرفوض by the board's rule.
An issued resolution goes to its owner as an activity with the due date; a daily cron marks it
«متأخر»; «تم التنفيذ» closes it. Approving the meeting minutes locks the resolution (not its follow-up).
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gov_board import special_needed

STATES = [
    ("proposed", "مقترح"),
    ("voting", "تصويت"),
    ("issued", "صادر"),
    ("rejected", "مرفوض"),
]
EXECUTION = [
    ("in_progress", "قيد التنفيذ"),
    ("done", "منفذ"),
    ("late", "متأخر"),
]
VOTES = [
    ("yes", "موافق"),
    ("no", "رافض"),
    ("abstain", "ممتنع"),
]
VOTERS = ("present", "proxy")
# Follow-up fields stay editable after the minutes are approved.
FOLLOW_UP_FIELDS = {"execution_state", "done_date", "done_by_id", "activity_ids", "message_follower_ids",
                    "message_ids", "message_main_attachment_id"}


def vote_result(rule, yes, no, abstain, members, abstain_as_against=False, chairman_casting=True,
                chairman_vote=False):
    """Return (issued: bool, casting_used: bool) for the board voting rule.

    against = «رافض» (+ «ممتنع» when the board counts it as against); abstentions are otherwise not counted.
    simple: موافق > against (tie → the chairman's vote decides when the option is on)
    two_thirds: موافق ≥ ثلثي (موافق + against) · absolute: موافق > نصف كل الأعضاء
    unanimous: no «رافض» (nor «ممتنع» when counted as against) and at least one «موافق».
    """
    against = no + (abstain if abstain_as_against else 0)
    if not yes:
        return False, False
    if rule == "two_thirds":
        return yes * 3 >= (yes + against) * 2, False
    if rule == "absolute":
        return yes * 2 > members, False
    if rule == "unanimous":
        return against == 0, False
    if yes == against:
        if chairman_casting and chairman_vote in ("yes", "no"):
            return chairman_vote == "yes", True
        return False, False
    return yes > against, False


class NffcdGovResolution(models.Model):
    _name = "nffcd.gov.resolution"
    _description = "قرار مجلس / لجنة"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"
    _check_company_auto = True
    _mail_post_access = "read"

    name = fields.Char(string="رقم القرار", readonly=True, copy=False, default="/")
    meeting_id = fields.Many2one("nffcd.gov.meeting", string="الاجتماع", required=True, ondelete="restrict",
                                 index=True, check_company=True)
    agenda_id = fields.Many2one("nffcd.gov.agenda", string="البند", ondelete="set null",
                                domain="[('meeting_id', '=', meeting_id)]")
    board_id = fields.Many2one(related="meeting_id.board_id", store=True, string="المجلس / اللجنة", index=True)
    company_id = fields.Many2one(related="meeting_id.company_id", store=True, string="الجهة")
    text = fields.Text(string="نص القرار", required=True, tracking=True)
    owner_id = fields.Many2one("res.users", string="المسؤول عن التنفيذ", tracking=True,
                               domain=[("share", "=", False)])
    department_id = fields.Many2one("hr.department", string="الإدارة المسؤولة", tracking=True,
                                    compute="_compute_department_id", store=True, readonly=False)
    date_due = fields.Date(string="موعد التنفيذ", tracking=True)
    state = fields.Selection(STATES, string="الحالة", default="proposed", required=True, tracking=True, copy=False)
    execution_state = fields.Selection(EXECUTION, string="التنفيذ", tracking=True, copy=False)
    done_date = fields.Date(string="تاريخ التنفيذ", readonly=True, copy=False)
    done_by_id = fields.Many2one("res.users", string="سجل التنفيذ", readonly=True, copy=False)
    vote_ids = fields.One2many("nffcd.gov.vote", "resolution_id", string="الأصوات", copy=False)
    yes_count = fields.Integer(string="موافق", compute="_compute_counts", store=True)
    no_count = fields.Integer(string="رافض", compute="_compute_counts", store=True)
    abstain_count = fields.Integer(string="ممتنع", compute="_compute_counts", store=True)
    pending_count = fields.Integer(string="لم يصوت", compute="_compute_counts", store=True)
    result_note = fields.Char(string="النتيجة", readonly=True, copy=False)
    meeting_state = fields.Selection(related="meeting_id.state", string="حالة الاجتماع")
    my_vote = fields.Selection(VOTES, string="صوتك", compute="_compute_my_vote")
    can_vote = fields.Boolean(compute="_compute_my_vote")
    can_manage = fields.Boolean(compute="_compute_my_vote")
    can_mark_done = fields.Boolean(compute="_compute_my_vote")
    next_step = fields.Char(string="الخطوة الجاية", compute="_compute_next_step")

    # ------------------------------------------------------------------ computes
    @api.depends("owner_id")
    def _compute_department_id(self):
        for resolution in self:
            employee = resolution.owner_id.sudo().employee_ids[:1]
            if employee.department_id:
                resolution.department_id = employee.department_id

    @api.depends("vote_ids.vote")
    def _compute_counts(self):
        for resolution in self:
            votes = resolution.vote_ids
            resolution.yes_count = len(votes.filtered(lambda v: v.vote == "yes"))
            resolution.no_count = len(votes.filtered(lambda v: v.vote == "no"))
            resolution.abstain_count = len(votes.filtered(lambda v: v.vote == "abstain"))
            resolution.pending_count = len(votes.filtered(lambda v: not v.vote))

    @api.depends_context("uid")
    @api.depends("vote_ids.vote", "vote_ids.user_id", "state", "board_id", "owner_id", "execution_state")
    def _compute_my_vote(self):
        user = self.env.user
        manager = user.has_group("nffcd_governance.group_gov_manager")
        for resolution in self:
            rec = resolution.sudo()  # owners outside the board cannot read the board or the votes
            mine = rec.vote_ids.filtered(lambda v: v.user_id == user)[:1]
            resolution.my_vote = mine.vote
            resolution.can_vote = bool(mine) and rec.state == "voting"
            resolution.can_manage = manager or user in (rec.board_id.secretary_id, rec.board_id.chairman_id)
            resolution.can_mark_done = rec.state == "issued" \
                and rec.execution_state in ("in_progress", "late") \
                and (manager or user in (rec.owner_id, rec.board_id.secretary_id))

    @api.depends_context("uid")
    @api.depends("state", "execution_state", "pending_count")
    def _compute_next_step(self):
        for resolution in self:
            if resolution.state == "voting" and not resolution.can_manage:
                resolution.next_step = (_("اختار صوتك من الأزرار تحت.") if resolution.can_vote else
                                        _("التصويت مفتوح. النتيجة بتظهر بعد «إغلاق التصويت»."))
            elif resolution.state == "proposed":
                resolution.next_step = _("حدد المسؤول عن التنفيذ وموعد التنفيذ ثم اضغط «فتح التصويت».")
            elif resolution.state == "voting":
                resolution.next_step = (
                    _("باقي %s عضو لم يصوت. بعد التصويت اضغط «إغلاق التصويت».", resolution.pending_count)
                    if resolution.pending_count else _("الكل صوّت: اضغط «إغلاق التصويت»."))
            elif resolution.state == "issued" and resolution.execution_state in ("in_progress", "late"):
                resolution.next_step = _("المسؤول ينفذ القرار ثم يضغط «تم التنفيذ».")
            else:
                resolution.next_step = False

    @api.depends("name", "text")
    def _compute_display_name(self):
        for resolution in self:
            text = (resolution.text or "").strip().splitlines()[0] if resolution.text else ""
            if len(text) > 50:
                text = text[:50] + "…"
            number = resolution.name if resolution.name and resolution.name != "/" else _("قرار جديد")
            resolution.display_name = "%s - %s" % (number, text) if text else number

    # ------------------------------------------------------------------ ORM
    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        agenda = self.env["nffcd.gov.agenda"].browse(res.get("agenda_id")) if res.get("agenda_id") else False
        if agenda and not res.get("meeting_id"):
            res["meeting_id"] = agenda.meeting_id.id
        return res

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("meeting_id") and vals.get("agenda_id"):
                vals["meeting_id"] = self.env["nffcd.gov.agenda"].browse(vals["agenda_id"]).meeting_id.id
        resolutions = super().create(vals_list)
        for resolution in resolutions:
            if resolution.meeting_id.state != "held":
                raise UserError(_("المشكلة: القرار يتضاف والاجتماع «منعقد» بس.\n"
                                  "الحل: اضغط «بدء الاجتماع» الأول، ثم «إضافة قرار» من البند."))
            if resolution.name == "/":
                resolution.name = self.env["ir.sequence"].sudo().next_by_code(
                    "nffcd.gov.resolution", sequence_date=resolution.meeting_id.date_start) or "/"
        return resolutions

    def write(self, vals):
        if not self.env.context.get("nffcd_gov_unlock"):
            if set(vals) - FOLLOW_UP_FIELDS and self.filtered(lambda r: r.meeting_id.state == "approved"):
                raise UserError(_("المشكلة: محضر الاجتماع معتمد والقرار مقفول.\n"
                                  "الحل: لا يمكن تعديل القرار بعد اعتماد المحضر."))
            if {"text", "meeting_id", "agenda_id"} & set(vals) and self.filtered(lambda r: r.state != "proposed"):
                raise UserError(_("المشكلة: نص القرار لا يتغير بعد فتح التصويت.\nالحل: لو النص غلط، صوتوا «رافض» وضيف قرار جديد من البند."))
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda r: r.state != "proposed" or r.meeting_id.state == "approved"):
            raise UserError(_("المشكلة: لا يُحذف قرار بعد فتح التصويت.\nالحل: كمّل التصويت واضغط «إغلاق التصويت»."))
        return super().unlink()

    # ------------------------------------------------------------------ steps
    def _nffcd_gov_check_manage(self):
        for resolution in self:
            if not resolution.can_manage:
                raise UserError(_("المشكلة: الخطوة دي لأمين السر أو رئيس «%s» فقط.\nالحل: اطلب منهم يكملوها.", resolution.board_id.name))

    def action_open_voting(self):
        self._nffcd_gov_check_manage()
        for resolution in self:
            meeting = resolution.meeting_id
            if resolution.state != "proposed":
                raise UserError(_("المشكلة: التصويت اتفتح قبل كده.\nالحل: افتح القرار تاني وكمّل التصويت."))
            if meeting.state != "held":
                raise UserError(_("المشكلة: التصويت بيتفتح والاجتماع «منعقد» بس.\nالحل: اضغط «بدء الاجتماع» الأول."))
            if not meeting.quorum_ok:
                raise UserError(_("المشكلة: النصاب لم يكتمل (حاضر %(p)s من %(n)s مطلوب).\n"
                                  "الحل: عدّل الحضور، ومينفعش تصويت من غير نصاب.",
                                  p=meeting.present_count, n=meeting.quorum_needed))
            if not resolution.owner_id or not resolution.date_due:
                raise UserError(_("المشكلة: ناقص «المسؤول عن التنفيذ» أو «موعد التنفيذ».\n"
                                  "الحل: املاهم ثم «فتح التصويت»."))
            voters = meeting.attendance_ids.filtered(lambda a: a.status in VOTERS).user_id
            resolution.sudo().with_context(nffcd_gov_unlock=True).write({
                "state": "voting",
                "vote_ids": [fields.Command.create({"user_id": user.id}) for user in voters],
            })
            for user in voters:
                resolution.sudo().activity_schedule(
                    "mail.mail_activity_data_todo", user_id=user.id, summary=_("صوّت على القرار"),
                    note=_("افتح القرار واضغط موافق أو رافض أو ممتنع."))
            resolution.message_post(body=_("اتفتح التصويت لـ %s عضو حاضر.", len(voters)),
                                    message_type="comment", subtype_xmlid="mail.mt_note")
        return True

    def _nffcd_gov_cast(self, vote):
        self.ensure_one()
        if self.state != "voting":
            raise UserError(_("المشكلة: التصويت مش مفتوح.\nالحل: أمين السر يضغط «فتح التصويت» الأول."))
        mine = self.vote_ids.filtered(lambda v: v.user_id == self.env.user)
        if not mine:
            raise UserError(_("المشكلة: انت مش من الحاضرين في التصويت ده.\nالحل: أمين السر يسجل الصوت."))
        mine.sudo().with_context(nffcd_gov_voting=True).write({"vote": vote})
        return True

    def action_vote_yes(self):
        return self._nffcd_gov_cast("yes")

    def action_vote_no(self):
        return self._nffcd_gov_cast("no")

    def action_vote_abstain(self):
        return self._nffcd_gov_cast("abstain")

    def action_close_voting(self):
        self._nffcd_gov_check_manage()
        for resolution in self:
            if resolution.state != "voting":
                raise UserError(_("المشكلة: التصويت مش مفتوح.\nالحل: أمين السر يضغط «فتح التصويت» الأول."))
            board = resolution.board_id
            pending = resolution.vote_ids.filtered(lambda v: not v.vote)
            if pending:  # silent members are recorded as «ممتنع»
                pending.sudo().with_context(nffcd_gov_voting=True).write({"vote": "abstain"})
            chairman_vote = resolution.vote_ids.filtered(lambda v: v.user_id == board.chairman_id)[:1].vote
            members = len(resolution.meeting_id.attendance_ids) or len(board.member_ids)
            if resolution.is_special:  # statute: special decisions need a % of ALL board members
                need = special_needed(board.special_percent, len(board.member_ids))
                issued, casting = bool(need) and resolution.yes_count >= need, False
            else:
                issued, casting = vote_result(
                    board.majority_rule, resolution.yes_count, resolution.no_count, resolution.abstain_count,
                    members, board.abstain_as_against, board.chairman_casting, chairman_vote)
            note = _("موافق %(y)s - رافض %(n)s - ممتنع %(a)s",
                     y=resolution.yes_count, n=resolution.no_count, a=resolution.abstain_count)
            if resolution.is_special:
                note += _(" - قرار خاص: المطلوب %(n)s من %(m)s عضو", n=need, m=len(board.member_ids))
            if casting:
                note += _(" - صوت الرئيس مرجح")
            vals = {"state": "issued" if issued else "rejected", "result_note": note}
            if issued:
                vals["execution_state"] = "in_progress"
            resolution.sudo().with_context(nffcd_gov_unlock=True).write(vals)
            resolution.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            if issued:
                resolution.sudo().activity_schedule(
                    "mail.mail_activity_data_todo", date_deadline=resolution.date_due,
                    user_id=resolution.owner_id.id, summary=_("تنفيذ قرار %s", resolution.name),
                    note=resolution.text)
                resolution.sudo().message_subscribe(partner_ids=resolution.owner_id.partner_id.ids)
            resolution.message_post(
                body=_("اتقفل التصويت: %(result)s (%(note)s).",
                       result=dict(STATES)[vals["state"]], note=note),
                message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    def action_mark_done(self):
        for resolution in self:
            if not resolution.can_mark_done:
                raise UserError(_("المشكلة: «تم التنفيذ» للمسؤول عن التنفيذ أو أمين السر، وبعد صدور القرار.\nالحل: اطلب من المسؤول عن التنفيذ يضغطها."))
            resolution.sudo().write({"execution_state": "done", "done_date": fields.Date.context_today(resolution),
                                     "done_by_id": self.env.user.id})
            resolution.sudo().activity_unlink(["mail.mail_activity_data_todo"])
            resolution.message_post(body=_("تم تنفيذ القرار (سجله %s).", self.env.user.name),
                                    message_type="comment", subtype_xmlid="mail.mt_comment")
        return True

    @api.model
    def _cron_nffcd_gov_late(self, today=None):
        """Daily: issued resolutions past their due date become «متأخر» and the owner + secretary are told."""
        today = today or fields.Date.context_today(self)
        late = self.sudo().search([("state", "=", "issued"), ("execution_state", "=", "in_progress"),
                                   ("date_due", "<", today)])
        for resolution in late:
            resolution.write({"execution_state": "late"})
            partners = (resolution.owner_id | resolution.board_id.secretary_id).partner_id
            resolution.message_subscribe(partner_ids=partners.ids)
            resolution.message_post(
                body=_("القرار %(num)s متأخر: موعد التنفيذ كان %(due)s. نفذه واضغط «تم التنفيذ».",
                       num=resolution.name, due=resolution.date_due),
                partner_ids=partners.ids, message_type="comment", subtype_xmlid="mail.mt_comment")
        return late

    def _nffcd_gov_pdf_votes(self):
        self.ensure_one()
        return self.result_note or _("موافق %(y)s - رافض %(n)s - ممتنع %(a)s",
                                     y=self.yes_count, n=self.no_count, a=self.abstain_count)


class NffcdGovVote(models.Model):
    _name = "nffcd.gov.vote"
    _description = "صوت عضو"
    _order = "resolution_id, id"

    resolution_id = fields.Many2one("nffcd.gov.resolution", string="القرار", required=True, ondelete="cascade",
                                    index=True)
    company_id = fields.Many2one(related="resolution_id.company_id", store=True)
    user_id = fields.Many2one("res.users", string="العضو", required=True, readonly=True)
    vote = fields.Selection(VOTES, string="الصوت")
    vote_date = fields.Datetime(string="وقت التصويت", readonly=True)
    recorded_by_id = fields.Many2one("res.users", string="سجله نيابة عنه", readonly=True,
                                     help="لو أمين السر سجل الصوت بدل العضو.")

    _unique_member = models.Constraint("UNIQUE(resolution_id, user_id)", "صوت واحد لكل عضو في القرار.")

    def write(self, vals):
        if "vote" in vals and not self.env.context.get("nffcd_gov_unlock"):
            if self.filtered(lambda v: v.resolution_id.state != "voting"):
                raise UserError(_("المشكلة: التصويت اتقفل.\nالحل: الأصوات لا تتغير بعد «إغلاق التصويت»."))
            if not self.env.context.get("nffcd_gov_voting"):
                # Secretary recording in the room (the access row already limits it to his boards).
                for vote in self:
                    if not vote.resolution_id.can_manage:
                        raise UserError(_("المشكلة: كل عضو يصوت بنفسه من أزرار القرار.\nالحل: افتح القرار واضغط موافق أو رافض أو ممتنع."))
            vals = dict(vals, vote_date=fields.Datetime.now())
        res = super().write(vals)
        if "vote" in vals:
            for vote in self:
                recorder = self.env.user if vote.user_id != self.env.user else self.env["res.users"]
                if vote.recorded_by_id != recorder:
                    super(NffcdGovVote, vote).write({"recorded_by_id": recorder.id})
                vote._nffcd_gov_clear_activity()
        return res

    def _nffcd_gov_clear_activity(self):
        self.ensure_one()
        self.env["mail.activity"].sudo().search([
            ("res_model", "=", "nffcd.gov.resolution"), ("res_id", "=", self.resolution_id.id),
            ("user_id", "=", self.user_id.id)]).unlink()
