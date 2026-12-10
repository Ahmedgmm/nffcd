from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import safe_eval


DOCUMENT_TYPES = [
    ("purchase_order", "أمر شراء"),
    ("sale_order", "أمر بيع"),
    ("vendor_bill", "فاتورة مورد"),
    ("customer_invoice", "فاتورة عميل"),
    ("vendor_refund", "مرتجع مورد"),
    ("customer_credit_note", "إشعار دائن / استرداد"),
    ("journal_entry", "قيد يومية"),
    ("payment", "دفعة"),
    ("stock_receipt", "استلام مخزني"),
    ("purchase_alternative", "مقارنة عروض بديلة"),
    ("committee_change", "تغيير عضو لجنة"),
]

DOCUMENT_MODELS = {
    "purchase_order": "purchase.order",
    "sale_order": "sale.order",
    "vendor_bill": "account.move",
    "customer_invoice": "account.move",
    "vendor_refund": "account.move",
    "customer_credit_note": "account.move",
    "journal_entry": "account.move",
    "payment": "account.payment",
    "stock_receipt": "stock.picking",
    "purchase_alternative": "purchase.alternative.comparison",
    "committee_change": "citadel.committee.change",
}

COMMITTEE_DOCUMENT_TYPES = {"stock_receipt", "purchase_alternative"}


class CitadelAuthorityPolicy(models.Model):
    _name = "citadel.authority.policy"
    _description = "سياسة الصلاحيات"
    _order = "company_id, document_type, sequence, id"

    name = fields.Char(string="اسم السياسة", required=True, translate=True)
    reference = fields.Char(string="المرجع")
    active = fields.Boolean(string="نشط", default=True)
    sequence = fields.Integer(string="التسلسل", default=10, help="تُطبق أول سياسة مطابقة.")
    company_id = fields.Many2one(
        "res.company", string="الشركة", required=True, default=lambda self: self.env.company, index=True,
    )
    apply_to_child_companies = fields.Boolean(
        string="تطبيق على الأنشطة التابعة", default=True,
        help="استخدم هذه السياسة كخيار احتياطي للأنشطة التابعة التي ليس لها سياسة أكثر تحديداً.",
    )
    currency_id = fields.Many2one("res.currency", string="العملة", related="company_id.currency_id")
    document_type = fields.Selection(DOCUMENT_TYPES, string="نوع المستند", required=True, index=True)
    res_model = fields.Char(string="نموذج المستند", compute="_compute_res_model")
    domain = fields.Char(
        string="نطاق التطبيق", default="[]", required=True,
        help="نطاق اختياري يُقيّم على المستند المستهدف.",
    )
    min_amount = fields.Monetary(string="الحد الأدنى", currency_field="currency_id", default=0.0)
    max_amount = fields.Monetary(
        string="الحد الأقصى", currency_field="currency_id", help="الصفر يعني عدم وجود حد أقصى.",
    )
    allow_self_approval = fields.Boolean(string="السماح لمقدم الطلب بالاعتماد")
    allow_same_user_multiple_steps = fields.Boolean(string="السماح للشخص نفسه باعتماد عدة خطوات")
    require_rejection_reason = fields.Boolean(string="إلزام إدخال سبب الرفض", default=True)
    change_threshold_percent = fields.Float(
        string="نسبة التغيير لإعادة الاعتماد", default=0.0,
        help="يبطل الاعتماد عند تغير المبلغ بأكثر من هذه النسبة. الصفر يعني أي تغيير.",
    )
    change_threshold_amount = fields.Monetary(
        string="مبلغ التغيير المسموح", currency_field="currency_id",
        help="التغييرات التي لا تتجاوز هذا المبلغ لا تبطل الاعتماد.",
    )
    sla_hours = fields.Float(string="مهلة الاعتماد بالساعات", help="عدد الساعات المسموح بها قبل تأخر مستوى الاعتماد الحالي.")
    escalation_role_id = fields.Many2one(
        "citadel.authority.role", string="دور التصعيد", check_company=True,
        help="يمكن لأعضاء هذا الدور اتخاذ الإجراء بعد تجاوز المهلة.",
    )
    step_ids = fields.One2many(
        "citadel.authority.policy.step", "policy_id", copy=True, string="خطوات الاعتماد",
    )
    note = fields.Text(string="ملاحظات")

    _amounts_nonnegative = models.Constraint(
        "CHECK(min_amount >= 0 AND max_amount >= 0 AND change_threshold_percent >= 0 AND change_threshold_amount >= 0 AND sla_hours >= 0)",
        "لا يمكن أن تكون المبالغ أو الحدود أو ساعات المهلة في السياسة بالسالب. الحل: أدخل قيماً صفرية أو موجبة.",
    )

    @api.depends("document_type")
    def _compute_res_model(self):
        for policy in self:
            policy.res_model = DOCUMENT_MODELS.get(policy.document_type)

    @api.constrains("min_amount", "max_amount")
    def _check_amount_range(self):
        for policy in self:
            if policy.max_amount and policy.max_amount < policy.min_amount:
                raise ValidationError(_("الحد الأقصى للمبلغ أقل من الحد الأدنى.\n\nالحل: اجعل الحد الأقصى صفراً (بلا حد) أو أكبر من الحد الأدنى أو مساوياً له."))

    @api.constrains("domain", "document_type")
    def _check_domain(self):
        for policy in self:
            if policy.res_model not in self.env:
                raise ValidationError(_("التطبيق الخاص بنوع المستند %s غير مثبت.\n\nالحل: ثبّت التطبيق المطلوب أولاً، أو اختر نوع مستند آخر للسياسة.", policy.document_type))
            try:
                domain = safe_eval(policy.domain or "[]")
                self.env[policy.res_model].sudo().search_count(domain, limit=1)
            except Exception as error:
                raise ValidationError(_("شرط السياسة غير صحيح: %s\n\nالحل: صحّح خانة «الشرط» في السياسة أو اتركها فارغة.", error)) from error

    @api.constrains("step_ids", "company_id", "escalation_role_id")
    def _check_steps(self):
        for policy in self:
            approval_steps = policy.step_ids.filtered(lambda step: step.action == "approve")
            if not approval_steps:
                raise ValidationError(_("السياسة %s لا تحتوي على أي مرحلة اعتماد.\n\nالحل: أضف مرحلة اعتماد واحدة على الأقل في جدول المراحل.", policy.display_name))
            roles = policy.step_ids.role_id | policy.escalation_role_id
            if any(role.company_id != policy.company_id for role in roles):
                raise ValidationError(_("بعض أدوار السياسة تخص جهة أخرى غير جهة السياسة.\n\nالحل: اختر أدواراً من جهة السياسة نفسها، أو أنشئ الدور في هذه الجهة."))

    @api.model
    def _citadel_committee_default(self, document_type, company):
        """Return the company's committee policy for ``document_type``, creating it once.

        Committee documents must always be approved by every selected member, even
        when no administrator configured a policy yet. Administrators may edit the
        created policy (for example to add a manager level after the committee).
        """
        company = company.sudo()
        code = ("COMMITTEE_%s" % document_type).upper()
        role_model = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = role_model.search([("code", "=", code), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = role_model.create({
                "name": "لجنة المستند",
                "code": code,
                "company_id": company.id,
                "resolver": "document",
                "description": "أعضاء اللجنة المختارون على كل مستند، ويعتمدون بالتوازي.",
            })
        elif not role.active:
            role.active = True
        policy = self.sudo().with_context(active_test=False).search([
            ("reference", "=", code), ("company_id", "=", company.id), ("document_type", "=", document_type),
        ], limit=1)
        if not policy:
            label = dict(DOCUMENT_TYPES)[document_type]
            policy = self.sudo().create({
                "name": "%s - اعتماد اللجنة" % label,
                "reference": code,
                "company_id": company.id,
                "document_type": document_type,
                "apply_to_child_companies": False,
                "domain": "[('citadel_committee_id', '!=', False)]",
                "sequence": 1000,
                "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "approval_mode": "all"})],
            })
        elif not policy.active:
            policy.active = True
        return policy

    @api.model
    def _citadel_committee_change_default(self, company):
        """Default policy for committee member changes: one approval by an Authority Manager."""
        company = company.sudo()
        role_model = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = role_model.search([("code", "=", "COMMITTEE_CHANGE"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = role_model.create({
                "name": "اعتماد تغيير أعضاء اللجان", "code": "COMMITTEE_CHANGE", "company_id": company.id,
                "resolver": "group", "group_id": self.env.ref("citadel_authority.group_citadel_authority_manager").id,
                "description": "افتراضياً: مديرو الصلاحيات في الجهة. يمكن تغييره من «الصلاحيات ← الإعدادات ← الأدوار».",
            })
        role.active = True
        policy = self.sudo().with_context(active_test=False).search([
            ("reference", "=", "COMMITTEE_CHANGE"), ("company_id", "=", company.id),
            ("document_type", "=", "committee_change"),
        ], limit=1)
        if not policy:
            policy = self.sudo().create({
                "name": "تغيير عضو لجنة - اعتماد", "reference": "COMMITTEE_CHANGE", "company_id": company.id,
                "document_type": "committee_change", "apply_to_child_companies": False, "domain": "[]",
                "sequence": 100,
                "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "approval_mode": "any"})],
            })
        policy.active = True
        return policy

    def _citadel_has_committee_step(self):
        self.ensure_one()
        return any(
            step.action == "approve" and step.role_id.resolver == "document" and step.approval_mode == "all"
            for step in self.step_ids
        )

    def _citadel_domain(self):
        self.ensure_one()
        return safe_eval(self.domain or "[]")

    @api.model
    def _citadel_company_chain(self, company):
        # Subsidiary users cannot read their sector/foundation parents.
        chain = company.sudo()
        current = chain
        while current.parent_id:
            current = current.parent_id
            chain |= current
        return chain

    @api.model
    def _citadel_find(self, document_type, document, amount):
        company = document.company_id
        chain = self._citadel_company_chain(company)
        policies = self.sudo().search([
            ("active", "=", True),
            ("document_type", "=", document_type),
            ("company_id", "in", chain.ids),
        ])
        depth = {company_id: index for index, company_id in enumerate(chain.ids)}
        policies = policies.sorted(
            lambda policy: (depth.get(policy.company_id.id, 999), policy.sequence, policy.id)
        )
        amount = abs(amount or 0.0)
        for policy in policies:
            if policy.company_id != company and not policy.apply_to_child_companies:
                continue
            company_amount = document._citadel_authority_convert_amount(amount, policy.currency_id)
            if company_amount < policy.min_amount:
                continue
            if policy.max_amount and company_amount > policy.max_amount:
                continue
            if document.sudo().filtered_domain(policy._citadel_domain()):
                return policy, company_amount
        return self.browse(), 0.0


class CitadelAuthorityPolicyStep(models.Model):
    _name = "citadel.authority.policy.step"
    _description = "خطوة سياسة الصلاحيات"
    _order = "policy_id, sequence, id"

    policy_id = fields.Many2one(
        "citadel.authority.policy", required=True, ondelete="cascade", index=True,
    )
    company_id = fields.Many2one(related="policy_id.company_id")
    sequence = fields.Integer(string="التسلسل", default=10, required=True)
    role_id = fields.Many2one(
        "citadel.authority.role", string="الدور", required=True, ondelete="restrict", check_company=True,
    )
    action = fields.Selection(
        [("approve", "اعتماد"), ("inform", "للعلم")], string="الإجراء", required=True, default="approve",
    )
    approval_mode = fields.Selection(
        [("any", "أي شخص"), ("all", "الجميع"), ("quorum", "عدد محدد من الموافقات")], string="أسلوب الاعتماد",
        required=True,
        default="any",
    )
    required_approvals = fields.Integer(string="الاعتمادات المطلوبة", default=1)
    note = fields.Char(string="ملاحظة")

    _required_positive = models.Constraint(
        "CHECK(required_approvals > 0)", "Required approvals must be greater than zero.",
    )

    @api.constrains("approval_mode", "required_approvals", "action")
    def _check_quorum(self):
        for step in self:
            if step.action == "approve" and step.approval_mode != "quorum" and step.required_approvals != 1:
                raise ValidationError(_("عدد الاعتمادات المطلوب أكبر من 1 مسموح فقط لمرحلة «نصاب».\n\nالحل: غيّر طريقة الاعتماد للمرحلة إلى «نصاب»، أو اجعل عدد الاعتمادات المطلوب 1."))

