"""Electronic archive «الأرشيف الإلكتروني» (technical office memo §3; statute: keep 7 years, cheque stubs 5).

The office «قسم الأرشيف» registers each paper file (ARC/year/seq): type, department, box/file no., scan.
«احفظ لحد» = archive date + keep years of the type (0 = حفظ دائم). After that date the office
«طلب إتلاف» ─▶ the executive director «اعتماد الإتلاف» (or «رفض») ─▶ اتعدم.
Letters, memos and resolutions get a one-click «أرشفة» button (copies their scans).
"""

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gov_memo import BIG_FILES as MEMO_BIG_FILES

DOC_TYPES = [
    ("letter", "خطابات وارد وصادر"),
    ("memo", "مذكرات عرض"),
    ("board", "قرارات ومحاضر المجالس"),
    ("financial", "مستندات مالية"),
    ("cheque", "كعوب الشيكات"),
    ("contract", "عقود"),
    ("hr", "ملفات العاملين"),
    ("other", "أخرى"),
]
# Default keep years per type (statute: 7 years; cheque stubs 5; board minutes kept for ever = 0).
KEEP_YEARS = {"cheque": 5, "board": 0}
DEFAULT_KEEP = 7
# G6 «الملف الكبير»: the subject file a closed memo bundle is filed under.
BIG_FILES = [
    ("purchase", "مشتريات"),
    ("leave", "إجازات"),
    ("contract", "عقود"),
    ("project", "مشروعات"),
    ("finance", "مالية"),
    ("cases", "حالات"),
    ("admin", "إدارية"),
    ("legal", "قانونية"),
    ("board", "مجلس الأمناء"),
    ("other", "أخرى"),
]
STATES = [("archived", "محفوظ"), ("to_destroy", "مطلوب إتلافه"), ("destroyed", "اتعدم")]
SOURCE_MODELS = [
    ("nffcd.gov.letter", "خطاب وارد / صادر"),
    ("nffcd.gov.memo", "مذكرة عرض"),
    ("nffcd.gov.resolution", "قرار"),
]


class NffcdGovArchive(models.Model):
    _name = "nffcd.gov.archive"
    _description = "ملف في الأرشيف"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "archive_date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="رقم الأرشيف", readonly=True, copy=False, default="/")
    title = fields.Char(string="الموضوع", required=True, tracking=True)
    doc_type = fields.Selection(DOC_TYPES, string="نوع المستند", required=True, default="letter", tracking=True)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, readonly=True,
                                 default=lambda self: self.env.company)
    department_id = fields.Many2one("hr.department", string="الإدارة", check_company=True, tracking=True)
    big_file = fields.Selection(BIG_FILES, string="الملف الكبير", tracking=True, index=True,
                                help="الملف الموضوعي اللي الملف ده بيتحفظ تحته (مشتريات، إجازات، عقود، مشروعات...).")
    box_no = fields.Char(string="رقم الصندوق / الملف", tracking=True,
                         help="مكان الورق الأصلي في غرفة الأرشيف.")
    doc_date = fields.Date(string="تاريخ المستند")
    archive_date = fields.Date(string="تاريخ الأرشفة", required=True, default=fields.Date.context_today,
                               tracking=True)
    keep_years = fields.Integer(string="مدة الحفظ (سنين)", compute="_compute_keep_years", store=True,
                                readonly=False, tracking=True,
                                help="بتتملى لوحدها من نوع المستند: 7 سنين، كعوب الشيكات 5، المحاضر 0 = حفظ دائم.")
    keep_until = fields.Date(string="احفظ لحد", compute="_compute_keep_until", store=True, index=True)
    attachment_ids = fields.Many2many("ir.attachment", "nffcd_gov_archive_attachment_rel", "archive_id",
                                      "attachment_id", string="الصورة الممسوحة")
    source_ref = fields.Reference(SOURCE_MODELS, string="المستند في النظام", readonly=True, index=True)
    note = fields.Char(string="ملاحظات")
    state = fields.Selection(STATES, string="الحالة", default="archived", required=True, tracking=True,
                             copy=False, index=True)
    destroy_note = fields.Text(string="سبب / محضر الإتلاف", tracking=True)
    destroy_date = fields.Date(string="تاريخ الإتلاف", readonly=True, copy=False)
    destroy_by_id = fields.Many2one("res.users", string="اعتمد الإتلاف", readonly=True, copy=False)
    user_id = fields.Many2one("res.users", string="أرشفه", readonly=True, default=lambda self: self.env.user)

    is_expired = fields.Boolean(string="انتهت مدة الحفظ", compute="_compute_permissions")
    can_request = fields.Boolean(compute="_compute_permissions")
    can_approve = fields.Boolean(compute="_compute_permissions")
    next_step = fields.Char(string="الخطوة الجاية", compute="_compute_permissions")

    @api.depends("doc_type")
    def _compute_keep_years(self):
        for rec in self:
            rec.keep_years = KEEP_YEARS.get(rec.doc_type, DEFAULT_KEEP)

    @api.depends("archive_date", "doc_date", "keep_years")
    def _compute_keep_until(self):
        for rec in self:
            start = rec.doc_date or rec.archive_date
            rec.keep_until = start + relativedelta(years=rec.keep_years) if start and rec.keep_years > 0 else False

    @api.depends_context("uid")
    @api.depends("state", "keep_until")
    def _compute_permissions(self):
        user = self.env.user
        office = user.has_group("nffcd_governance.group_gov_office")
        executive = user.has_group("nffcd_governance.group_gov_executive")
        today = fields.Date.context_today(self)
        for rec in self:
            rec.is_expired = bool(rec.keep_until and rec.keep_until <= today)
            rec.can_request = rec.state == "archived" and rec.is_expired and office
            rec.can_approve = rec.state == "to_destroy" and executive
            if rec.state == "archived" and not rec.keep_until:
                step = _("حفظ دائم: الملف ده مينفعش يتعدم.")
            elif rec.can_request:
                step = _("مدة الحفظ خلصت: لو مش محتاجينه اكتب السبب واضغط «طلب إتلاف».")
            elif rec.state == "archived":
                step = False
            elif rec.can_approve:
                step = _("راجع الملف وسبب الإتلاف ثم اضغط «اعتماد الإتلاف» أو «رفض الإتلاف».")
            elif rec.state == "to_destroy":
                step = _("مستني اعتماد المدير التنفيذي للإتلاف.")
            else:
                step = False
            rec.next_step = step

    @api.depends("name", "title")
    def _compute_display_name(self):
        for rec in self:
            number = rec.name if rec.name and rec.name != "/" else _("أرشيف")
            rec.display_name = "%s - %s" % (number, rec.title) if rec.title else number

    # ------------------------------------------------------------------ ORM
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        Seq = self.env["ir.sequence"].sudo()
        for rec in records:
            rec.name = Seq.next_by_code("nffcd.gov.archive", sequence_date=rec.archive_date) or "/"
        records._nffcd_gov_own_attachments()
        return records

    def write(self, vals):
        if not self.env.context.get("nffcd_gov_unlock") and self.filtered(lambda r: r.state == "destroyed") \
                and set(vals) - {"note", "message_main_attachment_id"}:
            raise UserError(_("المشكلة: الملف اتعدم وبياناته مقفولة.\nالحل: اكتب أي ملاحظة في المحادثة."))
        res = super().write(vals)
        if "attachment_ids" in vals:
            self._nffcd_gov_own_attachments()
        return res

    def unlink(self):
        raise UserError(_("المشكلة: ملفات الأرشيف مينفعش تتحذف (الأرقام لازم تفضل متسلسلة).\n"
                          "الحل: لو اتسجل غلط اكتب «ملغي» في «ملاحظات»، ولو مدته خلصت اطلب إتلافه."))

    def _nffcd_gov_own_attachments(self):
        for rec in self:
            rec.attachment_ids.filtered(lambda a: not a.res_id).sudo().write(
                {"res_model": self._name, "res_id": rec.id})

    # ------------------------------------------------------------------ steps
    def action_request_destroy(self):
        """«طلب إتلاف» (office, only after «احفظ لحد») → activity to the executive director."""
        executives = self.env.ref("nffcd_governance.group_gov_executive").sudo().all_user_ids
        for rec in self:
            if not rec.can_request:
                raise UserError(_("المشكلة: طلب الإتلاف للمكتب الفني وبعد ما مدة الحفظ تخلص (%s).\n"
                                  "الحل: استنى لحد التاريخ ده.", rec.keep_until or _("حفظ دائم")))
            if not (rec.destroy_note or "").strip():
                raise UserError(_("المشكلة: مفيش سبب للإتلاف.\nالحل: اكتب «سبب / محضر الإتلاف» الأول."))
            rec.sudo().write({"state": "to_destroy"})
            for user in executives.filtered(lambda u: rec.company_id in u.company_ids):
                rec.sudo().activity_schedule("mail.mail_activity_data_todo", user_id=user.id,
                                             summary=_("اعتماد إتلاف ملف من الأرشيف"), note=rec.destroy_note)
        return True

    def action_approve_destroy(self):
        """«اعتماد الإتلاف» (executive director)."""
        for rec in self:
            if not rec.can_approve:
                raise UserError(_("المشكلة: اعتماد الإتلاف للمدير التنفيذي بس.\nالحل: المدير التنفيذي يفتح الملف ويعتمد."))
            rec.sudo().write({"state": "destroyed", "destroy_date": fields.Date.context_today(rec),
                              "destroy_by_id": self.env.user.id})
            rec.sudo().activity_ids.action_feedback(feedback=_("اتعتمد الإتلاف"))
        return True

    def action_reject_destroy(self):
        """«رفض الإتلاف» (executive director): back to «محفوظ»."""
        for rec in self:
            if not rec.can_approve:
                raise UserError(_("المشكلة: رفض الإتلاف للمدير التنفيذي بس.\nالحل: المدير التنفيذي يفتح الملف."))
            rec.sudo().write({"state": "archived"})
            rec.sudo().activity_ids.action_feedback(feedback=_("الإتلاف اترفض: الملف يفضل محفوظ"))
        return True


class NffcdGovArchivable(models.AbstractModel):
    """One-click «أرشفة» for letters, memos and resolutions."""
    _name = "nffcd.gov.archivable"
    _description = "مستند ممكن يتأرشف"

    archive_count = fields.Integer(string="في الأرشيف", compute="_compute_archive_count")

    def _compute_archive_count(self):
        Archive = self.env["nffcd.gov.archive"].sudo()
        for rec in self:
            rec.archive_count = Archive.search_count([("source_ref", "=", "%s,%s" % (rec._name, rec.id))]) \
                if isinstance(rec.id, int) else 0

    def _nffcd_gov_archive_vals(self):
        """Override per model: doc_type, title, department_id, doc_date, attachments to copy."""
        self.ensure_one()
        return {"doc_type": "other", "title": self.display_name}

    def action_gov_archive(self):
        """«أرشفة»: register the document in the archive once (copies its scans) and open it."""
        self.ensure_one()
        if not self.env.user.has_group("nffcd_governance.group_gov_office"):
            raise UserError(_("المشكلة: الأرشفة للمكتب الفني (قسم الأرشيف).\nالحل: ابعت المستند للمكتب الفني."))
        archive = self._nffcd_gov_archive_create()
        return {"type": "ir.actions.act_window", "res_model": archive._name, "res_id": archive.id,
                "view_mode": "form", "target": "current"}

    def _nffcd_gov_archive_create(self):
        """Create the archive record once (copies the files); returns it. Used by «أرشفة» and G6 auto-archive."""
        self.ensure_one()
        Archive = self.env["nffcd.gov.archive"].sudo()
        ref = "%s,%s" % (self._name, self.id)
        archive = Archive.search([("source_ref", "=", ref)], limit=1)
        if not archive:
            vals = self._nffcd_gov_archive_vals()
            attachments = vals.pop("attachments", self.env["ir.attachment"])
            vals.update({"source_ref": ref, "company_id": self.company_id.id})
            archive = Archive.with_company(self.company_id).create(vals)
            copies = self.env["ir.attachment"]
            for att in attachments.sudo():
                copies |= att.copy({"res_model": Archive._name, "res_id": archive.id})
            if copies:
                archive.attachment_ids = [fields.Command.link(a.id) for a in copies]
            self.message_post(body=_("اتأرشف برقم %s.", archive.name), message_type="comment",
                              subtype_xmlid="mail.mt_note")
        return archive


class NffcdGovLetter(models.Model):
    _name = "nffcd.gov.letter"
    _inherit = ["nffcd.gov.letter", "nffcd.gov.archivable"]

    def _nffcd_gov_archive_vals(self):
        self.ensure_one()
        return {"doc_type": "letter", "title": self.display_name, "doc_date": self.date,
                "department_id": (self.department_id or self.route_ids.department_id[:1]).id,
                "attachments": self.attachment_ids}


class NffcdGovMemo(models.Model):
    _name = "nffcd.gov.memo"
    _inherit = ["nffcd.gov.memo", "nffcd.gov.archivable"]

    def _nffcd_gov_archive_vals(self):
        self.ensure_one()
        # G6: named after the decision, filed under the big file of the memo type, with every file of the cycle
        decision = self._nffcd_gov_label("decision")
        lines = self.sudo().assignment_ids
        title = _("قرار %(d)s: %(s)s (%(n)s)", d=decision, s=self.subject, n=self.name) if decision \
            else self.display_name
        return {"doc_type": "memo", "title": title, "doc_date": self.date,
                "big_file": MEMO_BIG_FILES.get(self.memo_type, "other"),
                "department_id": self.department_id.id,
                "attachments": self.sudo().attachment_ids | self.sudo().decision_attachment_ids
                | lines.attachment_ids | lines.sender_attachment_ids | lines.file_ids}


class NffcdGovResolution(models.Model):
    _name = "nffcd.gov.resolution"
    _inherit = ["nffcd.gov.resolution", "nffcd.gov.archivable"]

    def _nffcd_gov_archive_vals(self):
        self.ensure_one()
        return {"doc_type": "board", "title": self.display_name,
                "doc_date": self.meeting_id.date_start.date() if self.meeting_id.date_start else False,
                "department_id": self.department_id.id}
