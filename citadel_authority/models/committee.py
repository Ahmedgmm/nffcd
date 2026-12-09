"""Reusable committee engine.

* ``citadel.committee``: the committee (standing or for one document) with chairman, secretary and members.
* ``citadel.committee.change``: a member change with a required reason, approved in Authority, kept as history.
* ``citadel.committee.decision``: a frozen snapshot of the members on one document at decision time.
* ``citadel.committee.mixin``: what a document needs to use a committee.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

ARABIC_WEEKDAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]

COMMITTEE_TYPES = [
    ("pricing", "لجنة التسعير"),
    ("award", "لجنة البت"),
    ("receipt", "لجنة الفحص والاستلام"),
    ("count", "لجنة الجرد"),
    ("coding", "لجنة التكويد"),
    ("eng_receipt", "لجنة استلام الأعمال الهندسية"),
    ("penalties", "لجنة الجزاءات"),
    ("sitting", "لجنة ببدل حضور"),
    ("other", "لجنة أخرى"),
]
TYPE_PREFIX = {"pricing": "PC", "award": "AW", "receipt": "RC", "count": "CC", "coding": "CD", "eng_receipt": "ER"}
ROLES = [("chairman", "رئيس اللجنة"), ("member", "عضو"), ("secretary", "أمين اللجنة")]


def arabic_day_and_date(value):
    """Return ('الأحد', '24/11/2026') for official minutes."""
    if not value:
        return "", ""
    return ARABIC_WEEKDAYS[value.weekday()], value.strftime("%d/%m/%Y")


def _problem(problem, solution):
    return "%s\n\nالحل: %s" % (problem, solution)


class CitadelCommittee(models.Model):
    _name = "citadel.committee"
    _description = "لجنة"
    _inherit = ["mail.thread"]
    _order = "committee_type, name, id"
    _check_company_auto = True

    name = fields.Char("اسم اللجنة", required=True, tracking=True)
    committee_type = fields.Selection(COMMITTEE_TYPES, "نوع اللجنة", required=True, default="other", tracking=True)
    scope = fields.Selection(
        [("standing", "لجنة دائمة"), ("document", "لمستند واحد")], "المدة", required=True, default="standing",
        help="الدائمة تُستخدم في كل المستندات من نوعها. «لمستند واحد» تُشكَّل لمستند بعينه.",
    )
    company_id = fields.Many2one("res.company", "الجهة", required=True, index=True, default=lambda self: self.env.company)
    chairman_id = fields.Many2one(
        "hr.employee", "رئيس اللجنة", tracking=True, check_company=True,
        help="يظهر أولاً في المحاضر. إن تُرك فارغاً يُعتبر أول عضو (أبجدياً) رئيساً.",
    )
    secretary_id = fields.Many2one("hr.employee", "أمين اللجنة", tracking=True, check_company=True)
    member_ids = fields.Many2many(
        "hr.employee", "citadel_committee_member_rel", "committee_id", "employee_id", "الأعضاء",
        check_company=True, help="يشمل رئيس اللجنة.",
    )
    min_members = fields.Integer("الحد الأدنى للأعضاء", default=3)
    state = fields.Selection([("draft", "قيد التشكيل"), ("active", "معتمدة")], "الحالة", default="draft",
                             required=True, readonly=True, copy=False, tracking=True)
    active = fields.Boolean(default=True)
    note = fields.Text("ملاحظات / قرار التشكيل")
    change_ids = fields.One2many("citadel.committee.change", "committee_id", "تغييرات الأعضاء", readonly=True)
    change_count = fields.Integer(compute="_compute_counts")
    decision_count = fields.Integer(compute="_compute_counts")
    member_count = fields.Integer("عدد الأعضاء", compute="_compute_counts")

    def _compute_counts(self):
        Decision = self.env["citadel.committee.decision"]
        for committee in self:
            committee.change_count = len(committee.change_ids)
            committee.decision_count = Decision.search_count([("committee_id", "=", committee.id)])
            committee.member_count = len(committee.member_ids)

    @api.depends("name", "committee_type")
    def _compute_display_name(self):
        labels = dict(COMMITTEE_TYPES)
        for committee in self:
            committee.display_name = committee.name or labels.get(committee.committee_type, "")

    @api.constrains("member_ids", "chairman_id", "secretary_id", "company_id", "min_members")
    def _check_members(self):
        for committee in self:
            if committee.chairman_id and committee.chairman_id not in committee.member_ids:
                raise ValidationError(_problem(
                    _("رئيس اللجنة ليس من أعضائها."),
                    _("اختر رئيس اللجنة من الأعضاء المحددين، أو أضفه أولاً إلى قائمة الأعضاء."),
                ))
            people = committee.member_ids | committee.secretary_id
            wrong = people.filtered(lambda employee: employee.company_id != committee.company_id)
            if wrong:
                raise ValidationError(_problem(
                    _("بعض أعضاء اللجنة لا يتبعون %(company)s: %(names)s.",
                      company=committee.company_id.display_name, names=", ".join(wrong.mapped("name"))),
                    _("اختر أعضاء من موظفي الجهة نفسها، أو صحّح جهة الموظف في ملفه."),
                ))
            if committee.state == "active" and len(committee.member_ids) < committee.min_members:
                raise ValidationError(committee._citadel_min_message())

    def _citadel_min_message(self):
        return _problem(
            _("عدد أعضاء اللجنة أقل من الحد الأدنى (%s أعضاء).", self.min_members),
            _("أضف أعضاء حتى يصل العدد إلى الحد الأدنى على الأقل، ثم احفظ."),
        )

    def write(self, vals):
        locked = {"member_ids", "chairman_id", "secretary_id", "min_members", "company_id"} & set(vals)
        if locked and not self.env.context.get("citadel_committee_change"):
            if self.filtered(lambda committee: committee.state == "active"):
                raise UserError(_problem(
                    _("اللجنة معتمدة، ولا يتغيّر أعضاؤها مباشرة."),
                    _("اضغط «تغيير عضو» في اللجنة، واكتب السبب، وأرسله للاعتماد. التغيير يُطبَّق بعد الاعتماد ويبقى في السجل."),
                ))
        return super().write(vals)

    def action_activate(self):
        for committee in self:
            committee._citadel_check()
            committee.state = "active"
            committee.message_post(body=_("اعتُمد تشكيل اللجنة: %s", ", ".join(committee._citadel_ordered_members().mapped("name"))))
        return True

    def action_new_change(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("تغيير عضو"),
            "res_model": "citadel.committee.change",
            "view_mode": "form",
            "target": "current",
            "context": {"default_committee_id": self.id},
        }

    def action_view_changes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": _("تغييرات الأعضاء"), "res_model": "citadel.committee.change",
            "view_mode": "list,form", "domain": [("committee_id", "=", self.id)],
            "context": {"default_committee_id": self.id},
        }

    def action_view_decisions(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": _("قرارات ومحاضر اللجنة"), "res_model": "citadel.committee.decision",
            "view_mode": "list,form", "domain": [("committee_id", "=", self.id)], "context": {"create": False},
        }

    # ------------------------------------------------------------------ engine API
    def _citadel_ordered_members(self):
        """Chairman first, then members by name."""
        self.ensure_one()
        chairman = self.chairman_id or self.member_ids.sorted("name")[:1]
        return chairman | (self.member_ids - chairman).sorted("name")

    def _citadel_check(self, excluded_users=None, need_users=False, company=None):
        """Validate this committee for use on a document; return the members' users."""
        self.ensure_one()
        if not self.active:
            raise UserError(_problem(_("اللجنة %s مؤرشفة.", self.display_name), _("اختر لجنة نشطة.")))
        if company and self.company_id != company:
            raise UserError(_problem(
                _("اللجنة %(committee)s تتبع %(other)s وليس %(company)s.",
                  committee=self.display_name, other=self.company_id.display_name, company=company.display_name),
                _("اختر لجنة من الجهة نفسها."),
            ))
        if len(self.member_ids) < self.min_members:
            raise UserError(self._citadel_min_message())
        if not need_users:
            return self.env["res.users"]
        members = self.member_ids.sudo()
        users = members.user_id
        if len(users) != len(members.filtered("user_id")):
            raise UserError(_problem(
                _("عضوان في اللجنة مرتبطان بالمستخدم نفسه."),
                _("الموظفون ← صحّح المستخدم المرتبط بأحد الموظفين، أو احذف أحدهما من اللجنة."),
            ))
        conflict = users & (excluded_users or self.env["res.users"])
        if conflict:
            raise UserError(_problem(
                _("لا يجوز أن يكون %s عضواً في لجنة هذا المستند (مقدّم الطلب أو مسؤول المخزن).", ", ".join(conflict.mapped("name"))),
                _("اختر لجنة أخرى، أو اطلب «تغيير عضو» في اللجنة."),
            ))
        return users.with_env(self.env)

    def _citadel_snapshot_lines(self):
        """Values for decision lines: chairman, members, then secretary."""
        self.ensure_one()
        lines = []
        for index, employee in enumerate(self._citadel_ordered_members()):
            lines.append(self._citadel_line_vals(employee, "chairman" if index == 0 else "member", index))
        if self.secretary_id and self.secretary_id not in self.member_ids:
            lines.append(self._citadel_line_vals(self.secretary_id, "secretary", len(lines)))
        return lines

    @api.model
    def _citadel_line_vals(self, employee, role, sequence):
        employee = employee.sudo()
        return {
            "sequence": sequence, "employee_id": employee.id, "role": role, "name": employee.name,
            "job": employee.job_title or employee.job_id.name or "", "user_id": employee.user_id.id,
        }

    @api.model
    def _citadel_standing(self, committee_type, company):
        """The company's active standing committee of this type (latest first)."""
        return self.search([
            ("committee_type", "=", committee_type), ("company_id", "=", company.id),
            ("scope", "=", "standing"), ("state", "=", "active"),
        ], order="id desc", limit=1)


class CitadelCommitteeChange(models.Model):
    _name = "citadel.committee.change"
    _description = "تغيير عضو لجنة"
    _inherit = ["mail.thread", "citadel.authority.mixin"]
    _order = "id desc"
    _check_company_auto = True
    _citadel_auto_execute = True
    _citadel_guard_fields = {"change_type", "member_out_id", "member_in_id", "reason", "effective_date"}

    name = fields.Char("رقم الطلب", readonly=True, copy=False, default="/")

    @api.depends("name")
    def _compute_display_name(self):
        for record in self:
            record.display_name = record.name if record.name and record.name != "/" else _("طلب تغيير جديد")

    committee_id = fields.Many2one("citadel.committee", "اللجنة", required=True, ondelete="cascade", index=True,
                                   check_company=True, domain="[('state', '=', 'active')]")
    company_id = fields.Many2one(related="committee_id.company_id", store=True, string="الجهة")
    change_type = fields.Selection([
        ("add", "إضافة عضو"), ("remove", "خروج عضو"), ("replace", "استبدال عضو بآخر"),
        ("chairman", "تغيير رئيس اللجنة"), ("secretary", "تغيير أمين اللجنة"),
    ], "نوع التغيير", required=True, default="replace", tracking=True)
    committee_member_ids = fields.Many2many(related="committee_id.member_ids", string="الأعضاء الحاليون")
    member_out_id = fields.Many2one("hr.employee", "العضو الخارج", check_company=True, tracking=True,
                                    domain="[('id', 'in', committee_member_ids)]")
    member_in_id = fields.Many2one("hr.employee", "العضو الجديد", check_company=True, tracking=True)
    reason = fields.Text("سبب التغيير", required=True, tracking=True)
    effective_date = fields.Date("تاريخ السريان", required=True, default=fields.Date.context_today, tracking=True)
    attachment_ids = fields.Many2many("ir.attachment", "citadel_committee_change_attachment_rel", "change_id",
                                      "attachment_id", "قرار التغيير (مرفق)")
    state = fields.Selection([("draft", "مسودة"), ("pending", "قيد الاعتماد"), ("applied", "تم التطبيق")],
                             "الحالة", default="draft", readonly=True, copy=False, tracking=True)
    status = fields.Selection([
        ("draft", "مسودة"), ("pending", "قيد الاعتماد"), ("rejected", "مرفوض"), ("applied", "تم التطبيق"),
    ], "الوضع", compute="_compute_status")
    members_before = fields.Char("الأعضاء قبل التغيير", readonly=True, copy=False)
    members_after = fields.Char("الأعضاء بعد التغيير", readonly=True, copy=False)

    @api.depends("state", "citadel_authority_request_id.state")
    def _compute_status(self):
        for change in self:
            request_state = change.sudo().citadel_authority_request_id.state
            if change.state == "pending" and request_state in ("rejected", "cancelled", "invalidated"):
                change.status = "rejected"
            else:
                change.status = change.state

    @api.model_create_multi
    def create(self, vals_list):
        changes = super().create(vals_list)
        for change in changes:
            change.name = "%s/CH%s" % (change.committee_id.name, len(change.committee_id.change_ids))
        return changes

    @api.constrains("change_type", "member_out_id", "member_in_id", "reason")
    def _check_change(self):
        for change in self:
            if not (change.reason or "").strip():
                raise ValidationError(_problem(_("سبب التغيير مطلوب."), _("اكتب سبب التغيير ثم احفظ.")))
            needs_out = change.change_type in ("remove", "replace")
            needs_in = change.change_type in ("add", "replace", "chairman", "secretary")
            if (needs_out and not change.member_out_id) or (needs_in and not change.member_in_id):
                raise ValidationError(_problem(
                    _("بيانات التغيير ناقصة."),
                    _("اختر «العضو الخارج» و/أو «العضو الجديد» حسب نوع التغيير."),
                ))

    def _citadel_result(self):
        """Committee values after this change (members, chairman, secretary)."""
        self.ensure_one()
        committee = self.committee_id
        members, chairman, secretary = committee.member_ids, committee.chairman_id, committee.secretary_id
        if self.change_type in ("remove", "replace"):
            if self.member_out_id not in members:
                raise UserError(_problem(_("%s ليس عضواً في اللجنة.", self.member_out_id.name),
                                         _("اختر العضو الخارج من أعضاء اللجنة الحاليين.")))
            members -= self.member_out_id
            if chairman == self.member_out_id:
                chairman = self.member_in_id if self.change_type == "replace" else self.env["hr.employee"]
        if self.change_type in ("add", "replace", "chairman"):
            members |= self.member_in_id
        if self.change_type == "chairman":
            chairman = self.member_in_id
        if self.change_type == "secretary":
            secretary = self.member_in_id
        if len(members) < committee.min_members:
            raise UserError(committee._citadel_min_message())
        return members, chairman, secretary

    def write(self, vals):
        if set(vals) & self._citadel_guard_fields and self.filtered(lambda change: change.state == "applied"):
            raise UserError(_problem(_("التغيير طُبّق ولا يُعدّل."), _("اعمل طلب تغيير جديد.")))
        return super().write(vals)

    def action_submit(self):
        for change in self:
            if change.state == "applied":
                raise UserError(_problem(_("التغيير طُبّق بالفعل."), _("اعمل طلب تغيير جديد.")))
            change._citadel_result()
            if not change._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._citadel_committee_change_default(change.company_id)
            change.members_before = ", ".join(change.committee_id._citadel_ordered_members().mapped("name"))
            change._citadel_authority_start(require_policy=True)
            change.state = "pending"
            change.committee_id.sudo().message_post(body=_("طلب %(name)s: %(type)s. السبب: %(reason)s", name=change.name,
                                                   type=dict(change._fields["change_type"].selection)[change.change_type],
                                                   reason=change.reason))
        return True

    def action_reset_draft(self):
        for change in self.filtered(lambda item: item.state == "pending"):
            change._citadel_authority_cancel_open()
            change.state = "draft"
        return True

    def _citadel_apply(self):
        for change in self:
            members, chairman, secretary = change._citadel_result()
            committee = change.committee_id.sudo().with_context(citadel_committee_change=True)
            committee.write({"member_ids": [(6, 0, members.ids)], "chairman_id": chairman.id,
                             "secretary_id": secretary.id})
            change.sudo().write({
                "state": "applied",
                "members_after": ", ".join(committee._citadel_ordered_members().mapped("name")),
            })
            committee.message_post(body=_("طُبّق التغيير %(name)s بعد الاعتماد (يسري من %(date)s). السبب: %(reason)s",
                                          name=change.name, date=change.effective_date, reason=change.reason))
            change._citadel_authority_complete()

    def _citadel_authority_on_final_approval(self):
        self._citadel_apply()
        return True

    # Authority hooks
    def _citadel_authority_document_type(self):
        return "committee_change"

    def _citadel_authority_fingerprint_values(self):
        self.ensure_one()
        return {"model": self._name, "id": self.id, "committee": self.committee_id.id, "type": self.change_type,
                "out": self.member_out_id.id, "in": self.member_in_id.id, "reason": self.reason,
                "date": str(self.effective_date)}


class CitadelCommitteeDecision(models.Model):
    _name = "citadel.committee.decision"
    _description = "قرار / محضر لجنة"
    _inherit = ["mail.thread"]
    _order = "id desc"
    _check_company_auto = True

    name = fields.Char("رقم المحضر", readonly=True, copy=False, default="/")

    @api.depends("name")
    def _compute_display_name(self):
        for record in self:
            record.display_name = record.name if record.name and record.name != "/" else _("محضر جديد")

    committee_id = fields.Many2one("citadel.committee", "اللجنة", required=True, ondelete="restrict", index=True,
                                   check_company=True, tracking=True)
    committee_type = fields.Selection(COMMITTEE_TYPES, "نوع اللجنة", required=True)
    company_id = fields.Many2one("res.company", "الجهة", required=True, index=True)
    res_model = fields.Char("نموذج المستند", required=True, index=True)
    res_id = fields.Many2oneReference("رقم سجل المستند", model_field="res_model", required=True, index=True)
    document_name = fields.Char("المستند", readonly=True)
    date = fields.Date("تاريخ انعقاد اللجنة", required=True, default=fields.Date.context_today, tracking=True)
    purpose = fields.Text("الغرض")
    line_ids = fields.One2many("citadel.committee.decision.line", "decision_id", "الأعضاء وقت القرار", readonly=True)
    signed_attachment_ids = fields.Many2many(
        "ir.attachment", "citadel_committee_decision_attachment_rel", "decision_id", "attachment_id",
        string="المحضر الموقّع (نسخة ممسوحة)",
    )
    members_display = fields.Char("الأعضاء", compute="_compute_members_display")

    @api.depends("line_ids.name", "line_ids.role")
    def _compute_members_display(self):
        for decision in self:
            decision.members_display = ", ".join(decision.line_ids.sorted("sequence").mapped("name"))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            committee = self.env["citadel.committee"].browse(vals["committee_id"])
            vals.setdefault("committee_type", committee.committee_type)
            vals["company_id"] = committee.company_id.id
            document = self.env[vals["res_model"]].browse(vals["res_id"])
            if not self.env.context.get("citadel_committee_migration"):
                document._citadel_committee_check_new(vals["committee_type"])
                document._citadel_committee_check(committee)
            if committee.state == "draft":
                # A committee used for a decision is formed: its members now change only through a member change.
                committee.sudo().action_activate()
        # Frozen lines are written by the engine only (users never edit them).
        snapshots = [committee_lines.pop("line_ids", None) or [(0, 0, line) for line in self.env["citadel.committee"].browse(
            committee_lines["committee_id"])._citadel_snapshot_lines()] for committee_lines in vals_list]
        decisions = super().create(vals_list)
        for decision, lines in zip(decisions, snapshots):
            decision.sudo().write({"line_ids": lines})
        for decision in decisions:
            document = decision._citadel_document()
            decision.document_name = document.display_name
            if decision.name == "/":
                count = self.search_count([("res_model", "=", decision.res_model), ("res_id", "=", decision.res_id),
                                           ("committee_type", "=", decision.committee_type)])
                decision.name = "%s-%s%s" % (document.display_name, TYPE_PREFIX.get(decision.committee_type, "CM"), count)
            decision.committee_id.sudo().message_post(body=_(
                "قرار %(name)s على %(document)s: %(members)s", name=decision.name, document=decision.document_name,
                members=decision.members_display,
            ))
        return decisions

    def write(self, vals):
        if "committee_id" in vals:
            committee = self.env["citadel.committee"].browse(vals["committee_id"])
            for decision in self:
                document = decision._citadel_document()
                document._citadel_committee_check_editable(decision)
                document._citadel_committee_check(committee)
            if committee.state == "draft":
                committee.sudo().action_activate()
        result = super().write(vals)
        if "committee_id" in vals:
            for decision in self:
                decision.sudo().line_ids.unlink()
                decision.sudo().write({"line_ids": [(0, 0, line) for line in decision.committee_id._citadel_snapshot_lines()]})
        elif set(vals) - {"signed_attachment_ids", "message_main_attachment_id", "line_ids", "name", "document_name"}:
            for decision in self:
                decision._citadel_document()._citadel_committee_check_editable(decision)
        return result

    def _citadel_document(self):
        self.ensure_one()
        return self.env[self.res_model].browse(self.res_id).exists()

    def _citadel_members(self):
        """Frozen employees (chairman and members, no secretary), chairman first."""
        return self.line_ids.filtered(lambda line: line.role != "secretary").sorted("sequence").employee_id

    def _citadel_users(self):
        return self.line_ids.filtered(lambda line: line.role != "secretary").sorted("sequence").user_id

    def _citadel_sign_rows(self):
        return [{"name": line.name, "job": line.job, "role": dict(ROLES)[line.role]}
                for line in self.line_ids.sorted("sequence")]

    def _citadel_day_and_date(self):
        self.ensure_one()
        return arabic_day_and_date(self.date)

    def _citadel_report_lang(self):
        return "ar_001" if self.env["res.lang"]._lang_get("ar_001") else self.env.lang

    def action_open_document(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": self.res_model, "res_id": self.res_id, "view_mode": "form"}

    def action_print(self):
        self.ensure_one()
        report = self._citadel_document()._citadel_committee_report(self) or "citadel_authority.action_report_committee_decision"
        return self.env.ref(report).report_action(self)


class CitadelCommitteeDecisionLine(models.Model):
    _name = "citadel.committee.decision.line"
    _description = "عضو وقت القرار"
    _order = "decision_id, sequence, id"

    decision_id = fields.Many2one("citadel.committee.decision", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer()
    employee_id = fields.Many2one("hr.employee", "الموظف", ondelete="restrict")
    user_id = fields.Many2one("res.users", "المستخدم")
    role = fields.Selection(ROLES, "الصفة", required=True, default="member")
    name = fields.Char("الاسم", required=True)
    job = fields.Char("الوظيفة")


class CitadelCommitteeMixin(models.AbstractModel):
    """Documents decided by a committee: pick one, freeze it at decision time, print it."""
    _name = "citadel.committee.mixin"
    _description = "مستند تقرره لجنة"

    _citadel_committee_type = "other"

    citadel_committee_id = fields.Many2one("citadel.committee", "اللجنة", check_company=True, index=True,
                                           ondelete="restrict")
    citadel_committee_decision_id = fields.Many2one("citadel.committee.decision", "أعضاء اللجنة وقت القرار",
                                                    readonly=True, copy=False, ondelete="set null")
    citadel_committee_members = fields.Char("أعضاء اللجنة", compute="_compute_citadel_committee_members")

    @api.depends("citadel_committee_id.member_ids", "citadel_committee_id.chairman_id",
                 "citadel_committee_decision_id.line_ids")
    def _compute_citadel_committee_members(self):
        for record in self:
            record.citadel_committee_members = ", ".join(record._citadel_committee_members().mapped("name"))

    @api.model
    def _citadel_committee_default(self, company=None):
        """Standing active committee of this document's type, for defaults."""
        return self.env["citadel.committee"]._citadel_standing(self._citadel_committee_type, company or self.env.company)

    def _citadel_committee_check(self, committee=None, excluded_users=None, need_users=False):
        """Shared validation: committee chosen, same company, enough members, users when approval needs them."""
        self.ensure_one()
        committee = committee or self.citadel_committee_id
        if not committee:
            raise UserError(_problem(
                _("لم تُحدد %s لهذا المستند.", dict(COMMITTEE_TYPES)[self._citadel_committee_type]),
                _("اختر اللجنة في خانة «اللجنة» (أو أنشئها من «الصلاحيات ← اللجان») ثم أعد المحاولة."),
            ))
        return committee._citadel_check(excluded_users=excluded_users, need_users=need_users, company=self.company_id)

    def _citadel_committee_freeze(self, committee=None, **values):
        """Freeze the committee on this document now; later member changes never alter it."""
        self.ensure_one()
        committee = committee or self.citadel_committee_id
        self._citadel_committee_check(committee)
        decision = self.env["citadel.committee.decision"].sudo().create(dict(
            values, committee_id=committee.id, res_model=self._name, res_id=self.id,
        ))
        self.sudo().with_context(citadel_skip_invalidation=True).write({"citadel_committee_decision_id": decision.id})
        return decision.with_env(self.env)

    def _citadel_committee_members(self):
        """Frozen members when decided, else the committee's current members (chairman first)."""
        self.ensure_one()
        if self.citadel_committee_decision_id:
            return self.citadel_committee_decision_id._citadel_members()
        if self.citadel_committee_id:
            return self.citadel_committee_id._citadel_ordered_members()
        return self.env["hr.employee"]

    def _citadel_committee_users(self):
        self.ensure_one()
        if self.citadel_committee_decision_id:
            return self.citadel_committee_decision_id.sudo()._citadel_users().with_env(self.env)
        return self.citadel_committee_id.sudo().member_ids.user_id.with_env(self.env)

    def _citadel_committee_sign_rows(self, decision=None):
        decision = decision or self.citadel_committee_decision_id
        if decision:
            return decision._citadel_sign_rows()
        lines = self.citadel_committee_id._citadel_snapshot_lines() if self.citadel_committee_id else []
        return [{"name": line["name"], "job": line["job"], "role": dict(ROLES)[line["role"]]} for line in lines]

    def _citadel_committee_decisions(self, committee_type=None):
        domain = [("res_model", "=", self._name), ("res_id", "in", self.ids)]
        if committee_type:
            domain.append(("committee_type", "=", committee_type))
        return self.env["citadel.committee.decision"].search(domain)

    def _citadel_committee_check_new(self, committee_type):
        """Override to refuse a new decision of ``committee_type`` in the document's current state."""
        return True

    def _citadel_committee_check_editable(self, decision):
        """Override to refuse editing a decision once the document moved on."""
        return True

    def _citadel_committee_report_lines(self):
        """Document lines printed in the committee minutes (override per document)."""
        return []

    def _citadel_committee_report(self, decision):
        """Report xml id used to print ``decision`` (False = generic minutes)."""
        return False
