"""G6 «تسجيل قرار المدير»: the executive director decides on paper; the technical office records it here.

One screen for round 1 and the final round. A scan of the signed paper is required. The Authority step of the
ED is approved / rejected in the ED's name (decided_by = ED) and the office is kept as recorded_by.
"""

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gov_memo import OPINION_DAYS

CHOICES = [
    ("approve", "قبول"),
    ("approve_copies", "قبول مع إرسال نسخ"),
    ("opinion", "إبداء رأي"),
    ("reject", "رفض"),
]


class NffcdGovMemoDecisionWizard(models.TransientModel):
    _name = "nffcd.gov.memo.decision.wizard"
    _description = "تسجيل قرار المدير"

    memo_id = fields.Many2one("nffcd.gov.memo", string="المذكرة", required=True, readonly=True)
    company_id = fields.Many2one(related="memo_id.company_id")
    decision_round = fields.Integer(string="الجولة", compute="_compute_round")
    decision = fields.Selection(CHOICES, string="قرار المدير", required=True, default="approve")
    note = fields.Text(string="تأشيرة المدير", help="اللي كتبه المدير على الورق (مطلوبة في الرفض).")
    scan = fields.Binary(string="صورة القرار الموقّع", attachment=False)
    scan_name = fields.Char(string="اسم الملف")
    ed_user_id = fields.Many2one("res.users", string="المدير التنفيذي", readonly=True,
                                 compute="_compute_ed_user", store=True)
    department_id = fields.Many2one("hr.department", string="إدارة التنفيذ",
                                    domain="[('company_id', 'in', (company_id, False))]",
                                    help="فاضي = إدارة مقدم المذكرة.")
    owner_id = fields.Many2one("res.users", string="مسؤول المتابعة", domain=[("share", "=", False)],
                               help="فاضي = مدير إدارة التنفيذ.")
    date_due = fields.Date(string="موعد التنفيذ", help="فاضي = بعد 14 يوم.")
    department_ids = fields.Many2many("hr.department", string="الإدارات",
                                      domain="[('company_id', 'in', (company_id, False))]",
                                      help="قبول مع نسخ: الإدارات اللي تاخد نسخة للعلم. "
                                           "إبداء رأي: الإدارات المطلوب رأيها.")

    @api.depends("memo_id")
    def _compute_round(self):
        for wiz in self:
            wiz.decision_round = wiz.memo_id.decision_round + 1

    @api.depends("memo_id")
    def _compute_ed_user(self):
        for wiz in self:
            wiz.ed_user_id = wiz.memo_id._nffcd_gov_ed_user()

    def action_confirm(self):
        self.ensure_one()
        memo = self.memo_id
        if not memo.can_record:
            raise UserError(_("المشكلة: المذكرة مش «بانتظار العرض» ولا «عند المدير ورقيًا».\n"
                              "الحل: حدّث الصفحة وشوف حالتها."))
        if not self.scan:
            raise UserError(_("المشكلة: ناقص صورة القرار الموقّع.\nالحل: صوّر الورقة الموقّعة وارفقها."))
        if self.decision == "reject" and not (self.note or "").strip():
            raise UserError(_("المشكلة: ناقص سبب الرفض.\nالحل: اكتب تأشيرة المدير في «تأشيرة المدير»."))
        if self.decision in ("approve_copies", "opinion") and not self.department_ids:
            raise UserError(_("المشكلة: مش محدد الإدارات.\nالحل: اختار الإدارات في «الإدارات»."))
        ed = self.ed_user_id or memo._nffcd_gov_ed_user()
        if not ed:
            raise UserError(_("المشكلة: مفيش مستخدم للمدير التنفيذي في خطوة الاعتماد.\n"
                              "الحل: اعمل للمدير مستخدم (حتى لو مش هيدخل) وضيفه لمجموعة «المدير التنفيذي»."))
        office = self.env.user
        memo = memo.sudo()
        round_no = memo.decision_round + 1
        attachment = self.env["ir.attachment"].sudo().create({
            "name": self.scan_name or _("قرار المدير - %(n)s - جولة %(r)s", n=memo.name, r=round_no),
            "raw": self.scan.content, "res_model": memo._name, "res_id": memo.id,
        })
        vals = {"decision_round": round_no, "recorded_by_id": office.id, "decided_by_id": ed.id,
                "decision_note": self.note or False,
                "decision_attachment_ids": [fields.Command.link(attachment.id)]}
        if self.decision in ("approve", "approve_copies"):
            department = self.department_id
            owner = self.owner_id or department.manager_id.user_id
            vals.update({"decision": self.decision, "routed_department_id": department.id,
                         "owner_id": owner.id, "date_due": self.date_due,
                         "copy_department_ids": [fields.Command.set(self.department_ids.ids)]})
        memo.with_context(nffcd_gov_unlock=True).write(vals)
        memo.activity_unlink(["mail.mail_activity_data_todo"])
        memo.message_post(
            body=_("%(o)s سجّل قرار المدير التنفيذي %(e)s الورقي (جولة %(r)s): %(d)s. %(n)s",
                   o=office.name, e=ed.name, r=round_no, d=dict(CHOICES)[self.decision], n=self.note or ""),
            attachment_ids=attachment.ids, message_type="comment", subtype_xmlid="mail.mt_comment",
            partner_ids=memo.user_id.partner_id.ids)
        request = memo.citadel_authority_request_id.with_user(ed).sudo()
        if self.decision in ("approve", "approve_copies"):
            request.action_approve()
            if self.decision == "approve_copies":
                memo._nffcd_gov_send_copies(self.department_ids)
        elif self.decision == "reject":
            request._citadel_reject(self.note)
        else:
            memo._nffcd_gov_ask_opinion(self.department_ids, self.note)
        return {"type": "ir.actions.act_window_close"}


class NffcdGovMemoDecision(models.Model):
    _inherit = "nffcd.gov.memo"

    def _nffcd_gov_ed_user(self):
        """The ED in the current Authority step (prefer the «المدير التنفيذي» group)."""
        self.ensure_one()
        request = self.sudo().citadel_authority_request_id
        eligible = request.current_step_ids.eligible_user_ids
        executives = self.env.ref("nffcd_governance.group_gov_executive").sudo().all_user_ids
        return (eligible & executives)[:1] or eligible[:1]

    def _nffcd_gov_send_copies(self, departments):
        """«قبول مع إرسال نسخ»: each department manager gets a read-only copy («للعلم»)."""
        for memo in self.sudo():
            users = departments.manager_id.user_id.filtered(lambda u: memo.company_id in u.company_ids)
            memo.message_subscribe(partner_ids=users.partner_id.ids)
            for user in users:
                memo.activity_schedule("mail.mail_activity_data_todo", user_id=user.id,
                                       summary=_("نسخة للعلم: مذكرة %s", memo.name),
                                       note=_("المدير التنفيذي قبل المذكرة وبعت لكم نسخة للعلم."))

    def _nffcd_gov_ask_opinion(self, departments, note):
        """«إبداء رأي»: one opinion line per department (memo files attached); memo waits for the replies."""
        Line = self.env["nffcd.gov.memo.assignment"].sudo()
        due = fields.Date.context_today(self) + timedelta(days=OPINION_DAYS)
        for memo in self.sudo():
            memo.with_context(nffcd_gov_unlock=True).write({"state": "opinion"})
            for dept in departments:
                if not dept.manager_id.user_id:
                    raise UserError(_("المشكلة: إدارة «%s» مالهاش مدير له مستخدم.\n"
                                      "الحل: حدد مدير الإدارة في الموظفين، أو اختار إدارة تانية.", dept.name))
                Line.create({"memo_id": memo.id, "line_type": "opinion", "department_id": dept.id,
                             "name": (note or "").strip() or _("إبداء الرأي في: %s", memo.subject),
                             "date_due": due})
