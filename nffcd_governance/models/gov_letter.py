"""Correspondence register «الوارد والصادر» (technical office «قسم المتابعة», customer form registers p.3–4).

Incoming «وارد»: the office «تسجيل الوارد» (IN/year/seq) → writes the ED «التأشيرة» and the departments
─«تحويل للإدارات»─▶ محول (one line per department, activity to its manager) ─ each manager «استلام» ─▶ تم.
Outgoing «صادر»: any employee drafts it for their department → the office «تسجيل الصادر» (OUT/year/seq) ─▶ تم.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

DIRECTIONS = [("in", "وارد"), ("out", "صادر")]
STATES = [
    ("draft", "مسودة"),
    ("registered", "مسجل"),
    ("referred", "محول للإدارات"),
    ("done", "تم"),
]
LOCKED_FIELDS = {"direction", "date", "letter_ref", "party", "subject", "summary", "department_id"}


class NffcdGovLetter(models.Model):
    _name = "nffcd.gov.letter"
    _description = "مخاطبة واردة / صادرة"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True
    _mail_post_access = "read"

    name = fields.Char(string="الرقم", readonly=True, copy=False, default="/", tracking=True)
    direction = fields.Selection(DIRECTIONS, string="النوع", required=True, default="in", tracking=True)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, readonly=True,
                                 default=lambda self: self.env.company)
    date = fields.Date(string="التاريخ", required=True, default=fields.Date.context_today, index=True)
    letter_ref = fields.Char(string="رقم الخطاب", help="الرقم المكتوب على الخطاب نفسه (لو موجود).")
    party = fields.Char(string="جهة الخطاب", required=True, tracking=True,
                        help="وارد: الجهة اللي بعتت الخطاب. صادر: الجهة اللي هيروح لها الخطاب.")
    subject = fields.Char(string="ملخص الموضوع", required=True, tracking=True)
    summary = fields.Text(string="تفاصيل")
    department_id = fields.Many2one("hr.department", string="الإدارة المصدرة", check_company=True, tracking=True,
                                    help="للصادر: الإدارة اللي كتبت الخطاب.")
    annotation = fields.Text(string="التأشيرة", tracking=True,
                             help="تأشيرة المدير التنفيذي على الخطاب الوارد (المكتب الفني ينقلها).")
    route_ids = fields.One2many("nffcd.gov.letter.route", "letter_id", string="الجهات المحول لها")
    attachment_ids = fields.Many2many("ir.attachment", "nffcd_gov_letter_attachment_rel", "letter_id",
                                      "attachment_id", string="صورة الخطاب")
    memo_id = fields.Many2one("nffcd.gov.memo", string="مذكرة العرض", index=True,
                              help="لو الخطاب له مذكرة عرض للمدير التنفيذي.")
    note = fields.Char(string="ملاحظات")
    state = fields.Selection(STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False,
                             index=True)
    user_id = fields.Many2one("res.users", string="سجله", readonly=True, default=lambda self: self.env.user)

    is_office = fields.Boolean(compute="_compute_permissions")
    can_register = fields.Boolean(compute="_compute_permissions")
    can_refer = fields.Boolean(compute="_compute_permissions")
    can_receive = fields.Boolean(compute="_compute_permissions")
    next_step = fields.Char(string="الخطوة الجاية", compute="_compute_permissions")
    pending_count = fields.Integer(string="لم تستلم", compute="_compute_permissions")

    @api.depends_context("uid")
    @api.depends("state", "direction", "route_ids.received", "route_ids.user_id")
    def _compute_permissions(self):
        user = self.env.user
        office = user.has_group("nffcd_governance.group_gov_office") \
            or user.has_group("nffcd_governance.group_gov_executive")
        for letter in self:
            pending = letter.sudo().route_ids.filtered(lambda r: not r.received)
            letter.is_office = office
            letter.pending_count = len(pending)
            letter.can_register = letter.state == "draft" and office
            letter.can_refer = letter.state == "registered" and letter.direction == "in" and office
            letter.can_receive = letter.state == "referred" and bool(
                pending.filtered(lambda r: r.user_id == user) or office)
            if letter.state == "draft" and letter.direction == "in":
                step = _("اكتب الجهة وملخص الموضوع وارفق صورة الخطاب ثم اضغط «تسجيل الوارد».")
            elif letter.state == "draft" and office:
                step = _("راجع الخطاب ثم اضغط «تسجيل الصادر» علشان ياخد رقم صادر.")
            elif letter.state == "draft":
                step = _("اكتب الخطاب وارفقه؛ المكتب الفني هيسجله ويديله رقم صادر.")
            elif letter.can_refer:
                step = _("اكتب «التأشيرة» وضيف الإدارات في «الجهات المحول لها» ثم اضغط «تحويل للإدارات».")
            elif letter.state == "registered":
                step = _("عند المكتب الفني للتحويل.")
            elif letter.state == "referred" and pending.filtered(lambda r: r.user_id == user):
                step = _("اقرأ الخطاب والتأشيرة ثم اضغط «استلام».")
            elif letter.state == "referred":
                step = _("مستني استلام: %s", "، ".join(pending.department_id.mapped("name")))
            else:
                step = False
            letter.next_step = step

    @api.depends("name", "subject", "direction")
    def _compute_display_name(self):
        for letter in self:
            number = letter.name if letter.name and letter.name != "/" else dict(DIRECTIONS)[letter.direction or "in"]
            letter.display_name = "%s - %s" % (number, letter.subject) if letter.subject else number

    # ------------------------------------------------------------------ ORM
    def _nffcd_gov_my_department(self):
        employees = self.env.user.sudo().employee_ids
        employee = employees.filtered(lambda e: e.company_id == self.env.company)[:1] or employees[:1]
        return employee.department_id

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if res.get("direction") == "out" and "department_id" in fields_list and not res.get("department_id"):
            res["department_id"] = self._nffcd_gov_my_department().id
        return res

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("direction") == "out" and not vals.get("department_id"):
                vals["department_id"] = self._nffcd_gov_my_department().id
        letters = super().create(vals_list)
        letters._nffcd_gov_own_attachments()
        return letters

    def write(self, vals):
        if not self.env.context.get("nffcd_gov_unlock") and LOCKED_FIELDS & set(vals) \
                and self.filtered(lambda l: l.state != "draft"):
            raise UserError(_("المشكلة: الخطاب اتسجل وبياناته مقفولة.\n"
                              "الحل: اكتب أي تصحيح في «ملاحظات» أو في المحادثة."))
        res = super().write(vals)
        if "attachment_ids" in vals:
            self._nffcd_gov_own_attachments()
        return res

    def unlink(self):
        if self.filtered(lambda l: l.name != "/"):
            raise UserError(_("المشكلة: الخطاب اتسجل برقم ومينفعش يتحذف (الأرقام لازم تفضل متسلسلة).\n"
                              "الحل: اكتب «ملغي» في «ملاحظات»."))
        return super().unlink()

    def _nffcd_gov_own_attachments(self):
        for letter in self:
            letter.attachment_ids.filtered(lambda a: not a.res_id).sudo().write(
                {"res_model": self._name, "res_id": letter.id})

    # ------------------------------------------------------------------ steps
    def action_register(self):
        """«تسجيل الوارد» / «تسجيل الصادر»: number IN|OUT/year/seq."""
        for letter in self:
            if not letter.can_register:
                raise UserError(_("المشكلة: التسجيل للمكتب الفني والخطاب «مسودة».\n"
                                  "الحل: ابعت الخطاب للمكتب الفني يسجله."))
            if letter.direction == "out" and not letter.department_id:
                raise UserError(_("المشكلة: الخطاب الصادر من غير «الإدارة المصدرة».\nالحل: اختار الإدارة اللي كتبت الخطاب."))
            code = "nffcd.gov.letter.%s" % letter.direction
            number = self.env["ir.sequence"].sudo().next_by_code(code, sequence_date=letter.date) or "/"
            letter.sudo().with_context(nffcd_gov_unlock=True).write({
                "name": number, "state": "registered" if letter.direction == "in" else "done"})
            letter.message_post(body=_("اتسجل برقم %s.", number), message_type="comment",
                                subtype_xmlid="mail.mt_note")
        return True

    def action_refer(self):
        """«تحويل للإدارات»: activity to each department manager."""
        for letter in self:
            if not letter.can_refer:
                raise UserError(_("المشكلة: التحويل للمكتب الفني بعد تسجيل الوارد.\nالحل: سجّل الخطاب الأول."))
            if not letter.route_ids:
                raise UserError(_("المشكلة: مفيش إدارات في «الجهات المحول لها».\nالحل: ضيف إدارة واحدة على الأقل."))
            for route in letter.route_ids:
                if not route.user_id:
                    raise UserError(_("المشكلة: إدارة «%s» ملهاش مدير عنده مستخدم.\n"
                                      "الحل: اختار «المستلم» في السطر، أو حدد مدير للإدارة.", route.department_id.name))
            letter.sudo().write({"state": "referred"})
            for route in letter.route_ids:
                letter.sudo().activity_schedule("mail.mail_activity_data_todo", user_id=route.user_id.id,
                                                summary=_("خطاب وارد محول لإدارتك"),
                                                note=letter.annotation or letter.subject)
            letter.sudo().message_subscribe(partner_ids=letter.route_ids.user_id.partner_id.ids)
        return True

    def action_receive(self):
        """«استلام»: the current user's lines (the office may record any pending line)."""
        user = self.env.user
        for letter in self:
            if not letter.can_receive:
                raise UserError(_("المشكلة: الاستلام للمستلم المحدد في «الجهات المحول لها».\n"
                                  "الحل: المستلم يفتح الخطاب ويضغط «استلام»."))
            pending = letter.sudo().route_ids.filtered(lambda r: not r.received)
            mine = pending.filtered(lambda r: r.user_id == user) or pending
            mine.sudo().write({"received": True, "received_date": fields.Datetime.now(),
                               "received_by_id": user.id})
            letter.sudo().activity_ids.filtered(lambda a: a.user_id in mine.user_id).action_feedback(
                feedback=_("تم الاستلام"))
            if not letter.sudo().route_ids.filtered(lambda r: not r.received):
                letter.sudo().write({"state": "done"})
        return True


class NffcdGovLetterRoute(models.Model):
    _name = "nffcd.gov.letter.route"
    _description = "تحويل خطاب لإدارة"
    _order = "id"

    letter_id = fields.Many2one("nffcd.gov.letter", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="letter_id.company_id", store=True)
    department_id = fields.Many2one("hr.department", string="الإدارة", required=True)
    user_id = fields.Many2one("res.users", string="المستلم", domain=[("share", "=", False)],
                              compute="_compute_user_id", store=True, readonly=False,
                              help="فاضي = مدير الإدارة.")
    received = fields.Boolean(string="استلم", readonly=True)
    received_date = fields.Datetime(string="تاريخ الاستلام", readonly=True)
    received_by_id = fields.Many2one("res.users", string="سجل الاستلام", readonly=True)

    @api.depends("department_id", "received")
    def _compute_display_name(self):
        for route in self:
            route.display_name = "%s%s" % (route.department_id.name or "", " ✓" if route.received else "")

    @api.depends("department_id")
    def _compute_user_id(self):
        for route in self:
            route.user_id = route.department_id.manager_id.user_id
