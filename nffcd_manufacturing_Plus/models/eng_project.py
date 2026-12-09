"""P3b engineering projects «المشروعات الهندسية» (HLD cycle 7) on the standard Project app.

Cycle: طلب احتياج → دراسة فنية وحصر كميات → اعتماد فني (Authority «مشروع هندسي») → تنفيذ (داخلي / مقاول)
→ استلام ابتدائي → معالجة الملاحظات → استلام نهائي → تسليم الأصل (draft fixed asset for Finance).
Decisions 2026-12-04 (Ahmed: "answer the questions yourself"): approver = company Authority policy (no policy =
no approval step); 5% retention shown on the minutes (bylaw final insurance); asset created as draft
(`om_account_asset`) at actual cost (estimate if no cost posted yet); own-staff materials use the usual issue requests.
"""
from odoo import Command, api, fields, models
from odoo.exceptions import UserError

ENG_STAGES = [
    ("request", "طلب احتياج"),
    ("study", "دراسة وحصر كميات"),
    ("approval", "اعتماد فني"),
    ("execution", "تنفيذ"),
    ("initial", "استلام ابتدائي"),
    ("final", "استلام نهائي"),
    ("delivered", "تم تسليم الأصل"),
]
BOQ_EDITABLE = ("request", "study")


class ProjectProject(models.Model):
    _name = "project.project"
    _inherit = ["project.project", "citadel.authority.mixin", "citadel.committee.mixin"]
    _citadel_committee_type = "eng_receipt"

    _citadel_guard_fields = {"nffcd_boq_line_ids"}
    _citadel_auto_execute = True

    nffcd_is_engineering = fields.Boolean("مشروع هندسي", copy=False)
    nffcd_eng_stage = fields.Selection(ENG_STAGES, string="مرحلة المشروع", default="request", copy=False, tracking=True)
    nffcd_eng_department_id = fields.Many2one("hr.department", string="الإدارة / الفرع الطالب")
    nffcd_eng_need = fields.Text("مذكرة الاحتياج", help="اكتب المطلوب في سطرين: إيه المشكلة وإيه المطلوب تنفيذه.")
    nffcd_eng_execution = fields.Selection(
        [("contractor", "مقاول"), ("internal", "داخلي (عمالة المؤسسة)")], string="طريقة التنفيذ", default="contractor")
    nffcd_eng_contractor_id = fields.Many2one("res.partner", string="المقاول")
    nffcd_boq_line_ids = fields.One2many("nffcd.eng.boq.line", "project_id", string="حصر الكميات", copy=True)
    nffcd_eng_material = fields.Monetary("خامات", compute="_compute_nffcd_eng_totals", currency_field="currency_id")
    nffcd_eng_internal = fields.Monetary("أجور داخلية", compute="_compute_nffcd_eng_totals", currency_field="currency_id")
    nffcd_eng_external = fields.Monetary("أجور خارجية", compute="_compute_nffcd_eng_totals", currency_field="currency_id")
    nffcd_eng_percentage = fields.Monetary("إشراف وضميمة وعائد", compute="_compute_nffcd_eng_totals", currency_field="currency_id")
    nffcd_eng_estimate = fields.Monetary("التكلفة التقديرية", compute="_compute_nffcd_eng_totals", currency_field="currency_id")
    nffcd_eng_actual = fields.Monetary("التكلفة الفعلية", compute="_compute_nffcd_eng_actual", currency_field="currency_id",
                                       help="كل المصروفات والفواتير المسجلة على حساب المشروع التحليلي.")
    nffcd_eng_contract_total = fields.Monetary("قيمة أوامر شراء المقاول", compute="_compute_nffcd_eng_actual",
                                               currency_field="currency_id")
    nffcd_eng_retention_percent = fields.Float("نسبة التأمين المحجوز %", default=5.0,
                                               help="تتحجز من مستحقات المقاول لحد الاستلام النهائي (لائحة المشتريات: التأمين النهائي 5%).")
    nffcd_eng_retention = fields.Monetary("التأمين المحجوز", compute="_compute_nffcd_eng_actual", currency_field="currency_id")
    citadel_committee_id = fields.Many2one(
        string="لجنة الاستلام", copy=False,
        domain="[('committee_type', '=', 'eng_receipt'), ('company_id', '=', company_id)]")
    nffcd_eng_initial_date = fields.Date("تاريخ الاستلام الابتدائي", copy=False)
    nffcd_eng_initial_notes = fields.Text("ملاحظات الاستلام الابتدائي", copy=False,
                                          help="اكتب كل ملاحظة في سطر. المقاول يعالجها قبل الاستلام النهائي.")
    nffcd_eng_notes_fixed = fields.Boolean("تمت معالجة الملاحظات", copy=False)
    nffcd_eng_final_date = fields.Date("تاريخ الاستلام النهائي", copy=False)
    nffcd_eng_asset_category_id = fields.Many2one("account.asset.category", string="نوع الأصل",
                                                  domain="[('company_id', '=', company_id)]")
    nffcd_eng_receiving_department_id = fields.Many2one("hr.department", string="الإدارة المستلمة للأصل")
    nffcd_eng_asset_id = fields.Many2one("account.asset.asset", string="الأصل", readonly=True, copy=False)
    nffcd_eng_po_count = fields.Integer(compute="_compute_nffcd_eng_actual")

    # ---------------------------------------------------------------- totals
    @api.depends("company_id", "nffcd_boq_line_ids.subtotal", "nffcd_boq_line_ids.kind")
    def _compute_nffcd_eng_totals(self):
        for project in self:
            b = project._nffcd_eng_breakdown()
            project.nffcd_eng_material = b["material"]
            project.nffcd_eng_internal = b["internal"]
            project.nffcd_eng_external = b["external"]
            project.nffcd_eng_percentage = sum(a for _n, a in b["rows"])
            project.nffcd_eng_estimate = b["total"]

    def _nffcd_eng_breakdown(self):
        """Same cost rule as «المقايسات»: supervision % of external labour, overhead and return % of materials."""
        self.ensure_one()
        lines = self.nffcd_boq_line_ids
        totals = {k: sum(lines.filtered(lambda l, k=k: l.kind == k).mapped("subtotal"))
                  for k in ("material", "internal", "external")}
        rows = []
        company = self.company_id or self.env.company
        if lines and self.nffcd_is_engineering:
            for item in company._nffcd_estimate_cost_items().filtered("nffcd_is_bom_percentage_cost"):
                base = totals["external"] if item.nffcd_bom_cost_base == "external_labour" else totals["material"]
                rows.append((item.name, base * item.nffcd_bom_cost_percentage / 100.0))
        total = sum(totals.values()) + sum(a for _n, a in rows)
        return {**totals, "rows": rows, "total": total}

    def _compute_nffcd_eng_actual(self):
        Line = self.env["account.analytic.line"].sudo()
        for project in self:
            actual = 0.0
            if project.id and project.account_id:
                column = project.account_id.plan_id._column_name()
                actual = -sum(Line.search([(column, "=", project.account_id.id)]).mapped("amount"))
            pos = project.id and self.env["purchase.order"].sudo().search(
                [("project_id", "=", project.id), ("state", "in", ("purchase", "done"))]) or self.env["purchase.order"]
            project.nffcd_eng_actual = actual
            project.nffcd_eng_contract_total = sum(pos.mapped("amount_untaxed"))
            project.nffcd_eng_retention = project.nffcd_eng_contract_total * project.nffcd_eng_retention_percent / 100.0
            project.nffcd_eng_po_count = project.id and self.env["purchase.order"].sudo().search_count(
                [("project_id", "=", project.id)]) or 0

    # ---------------------------------------------------------------- flow
    def _nffcd_eng_problem(self, problem, solution):
        raise UserError(self.env._("المشكلة: %(p)s\n\nالحل: %(s)s", p=problem, s=solution))

    def _nffcd_eng_set_stage(self, stage, **vals):
        self.with_context(citadel_skip_invalidation=True).write({"nffcd_eng_stage": stage, **vals})

    def action_nffcd_eng_start_study(self):
        """«ابدأ الدراسة الفنية»."""
        for project in self:
            if not project.nffcd_eng_need:
                project._nffcd_eng_problem("مذكرة الاحتياج فاضية.", "اكتب المطلوب في خانة «مذكرة الاحتياج» وبعدين اضغط الزرار تاني.")
            if not project.account_id:
                project._create_analytic_account()
            project._nffcd_eng_set_stage("study")
        return True

    def action_nffcd_eng_request_approval(self):
        """«اطلب الاعتماد الفني»: Authority policy «مشروع هندسي»; no policy = straight to execution."""
        for project in self:
            if not project.nffcd_boq_line_ids:
                project._nffcd_eng_problem("حصر الكميات فاضي.", "ضيف بنود الأعمال في تبويب «حصر الكميات» (البند، الكمية، السعر).")
            if not project.account_id:
                project._create_analytic_account()
            project._nffcd_eng_set_stage("approval")
            request = project._citadel_authority_start(require_policy=False)
            if not request:
                project._nffcd_eng_set_stage("execution")
                project.message_post(body=self.env._("مفيش سياسة اعتماد للمشروعات الهندسية في الجهة، فالمشروع دخل التنفيذ على طول."))
        return True

    def action_nffcd_eng_back_to_study(self):
        """«عدّل الدراسة» (after a rejection, or to change before approval)."""
        for project in self.filtered(lambda p: p.nffcd_eng_stage == "approval"):
            project._citadel_authority_cancel_open()
            project._nffcd_eng_set_stage("study")
        return True

    def _citadel_authority_on_final_approval(self):
        for project in self.filtered(lambda p: p.nffcd_eng_stage == "approval"):
            project._nffcd_eng_set_stage("execution")
            project._citadel_authority_complete()
            project.message_post(body=self.env._("اتعتمد المشروع فنيًا. الخطوة الجاية: «أمر شراء للمقاول» أو ابدأ التنفيذ الداخلي."))
        return True

    def action_nffcd_eng_contractor_po(self):
        """«أمر شراء للمقاول»: draft PO from the approved BOQ (materials + external labour), linked to the project."""
        self.ensure_one()
        if self.nffcd_eng_stage != "execution":
            self._nffcd_eng_problem("المشروع لسه ماتعتمدش فنيًا.", "اطلب الاعتماد الفني الأول.")
        if not self.nffcd_eng_contractor_id:
            self._nffcd_eng_problem("مفيش مقاول.", "اختار المقاول في خانة «المقاول» وبعدين اضغط الزرار تاني.")
        company = self.company_id or self.env.company
        default = company._nffcd_estimate_cost_items().filtered(lambda p: p.nffcd_labour_kind == "external")[:1]
        lines = []
        for line in self.nffcd_boq_line_ids.filtered(lambda l: l.kind != "internal"):
            product = line.product_id or default
            if not product:
                self._nffcd_eng_problem("مفيش صنف «أجور خارجية» في الجهة.", "اختار صنف لكل بند في حصر الكميات.")
            lines.append(Command.create({"product_id": product.id, "name": line.name, "product_qty": line.quantity,
                                         "price_unit": line.price_unit}))
        if not lines:
            self._nffcd_eng_problem("كل البنود أجور داخلية.", "أمر الشراء للمقاول محتاج بند خامات أو أجور خارجية.")
        order = self.env["purchase.order"].create({
            "partner_id": self.nffcd_eng_contractor_id.id, "company_id": company.id, "project_id": self.id,
            "origin": self.name, "order_line": lines})
        return {"type": "ir.actions.act_window", "res_model": "purchase.order", "res_id": order.id, "view_mode": "form"}

    def action_nffcd_eng_view_pos(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": self.env._("أوامر شراء المشروع"), "res_model": "purchase.order",
                "view_mode": "list,form", "domain": [("project_id", "=", self.id)],
                "context": {"default_project_id": self.id, "default_partner_id": self.nffcd_eng_contractor_id.id}}

    def action_nffcd_eng_initial(self):
        """«استلام ابتدائي»."""
        for project in self:
            if project.nffcd_eng_stage != "execution":
                project._nffcd_eng_problem("المشروع مش في مرحلة التنفيذ.", "كمّل الخطوات اللي قبلها بالترتيب.")
            if not project.citadel_committee_id:
                project._nffcd_eng_problem("لجنة الاستلام فاضية.", "اختار «لجنة الاستلام» (أو أنشئها) وبعدين اضغط الزرار تاني.")
            # Members are frozen at the initial receipt: a later member change never alters this record.
            project._citadel_committee_freeze(purpose="الاستلام الابتدائي للأعمال")
            project._nffcd_eng_set_stage("initial", nffcd_eng_initial_date=fields.Date.context_today(project))
        return True

    def action_nffcd_eng_final(self):
        """«استلام نهائي»: the notes must be fixed first."""
        for project in self:
            if project.nffcd_eng_stage != "initial":
                project._nffcd_eng_problem("لازم الاستلام الابتدائي الأول.", "اضغط «استلام ابتدائي».")
            if (project.nffcd_eng_initial_notes or "").strip() and not project.nffcd_eng_notes_fixed:
                project._nffcd_eng_problem("فيه ملاحظات من الاستلام الابتدائي لسه ماتعالجتش.",
                                           "بعد ما المقاول يصلّحها علّم «تمت معالجة الملاحظات» وبعدين اضغط الزرار تاني.")
            project._nffcd_eng_set_stage("final", nffcd_eng_final_date=fields.Date.context_today(project))
        return True

    def action_nffcd_eng_deliver_asset(self):
        """«تسليم الأصل»: draft fixed asset at actual cost (estimate if nothing posted yet); Finance confirms it."""
        for project in self:
            if project.nffcd_eng_stage != "final":
                project._nffcd_eng_problem("لازم الاستلام النهائي الأول.", "اضغط «استلام نهائي».")
            if not project.nffcd_eng_asset_category_id or not project.nffcd_eng_receiving_department_id:
                project._nffcd_eng_problem("نوع الأصل أو الإدارة المستلمة فاضي.",
                                           "اختار «نوع الأصل» و«الإدارة المستلمة للأصل» وبعدين اضغط الزرار تاني.")
            value = project.nffcd_eng_actual or project.nffcd_eng_estimate
            Asset = self.env["account.asset.asset"].sudo()
            category = project.nffcd_eng_asset_category_id
            vals = (Asset.onchange_category_id_values(category.id) or {}).get("value", {})
            vals.update({
                "name": project.name, "code": project.account_id.code or False,
                "category_id": category.id, "value": value,
                "company_id": (project.company_id or self.env.company).id,
                "partner_id": project.nffcd_eng_contractor_id.id or False,
                "date": project.nffcd_eng_final_date or fields.Date.context_today(project)})
            asset = Asset.create(vals)
            project._nffcd_eng_set_stage("delivered", nffcd_eng_asset_id=asset.id)
            project.message_post(body=self.env._(
                "اتعمل الأصل «%(a)s» مسودة بقيمة %(v)s واتسلم لـ %(d)s. الخطوة الجاية: المالية تراجعه وتأكده من «المحاسبة ← المحاسبة ← أصول».",
                a=asset.name, v=value, d=project.nffcd_eng_receiving_department_id.name))
        return True

    # ---------------------------------------------------------------- authority
    def _compute_citadel_authority_requires_approval(self):
        pending = self.filtered(lambda p: p.nffcd_is_engineering and p.nffcd_eng_stage == "approval")
        (self - pending).citadel_authority_requires_approval = False
        if pending:
            super(ProjectProject, pending)._compute_citadel_authority_requires_approval()

    def _citadel_authority_document_type(self):
        return "eng_project"

    def _citadel_authority_amount(self):
        self.ensure_one()
        return self.nffcd_eng_estimate

    def _citadel_authority_currency(self):
        return (self.company_id or self.env.company).currency_id

    def _citadel_authority_date(self):
        return fields.Date.context_today(self)

    def _citadel_authority_requester(self):
        return self.user_id or self.create_uid

    def _citadel_authority_manager_users(self):
        return self.sudo()._citadel_authority_requester().employee_id.parent_id.user_id

    def _citadel_authority_fingerprint_values(self):
        self.ensure_one()
        return {**super()._citadel_authority_fingerprint_values(),
                "boq": [(l.name, l.kind, l.quantity, l.price_unit) for l in self.nffcd_boq_line_ids]}


class NffcdEngBoqLine(models.Model):
    _name = "nffcd.eng.boq.line"
    _description = "بند حصر كميات مشروع هندسي"
    _order = "project_id, sequence, id"

    project_id = fields.Many2one("project.project", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="project_id.company_id", store=True)
    currency_id = fields.Many2one(related="project_id.currency_id")
    sequence = fields.Integer(default=10)
    kind = fields.Selection([("material", "خامات"), ("external", "أجور خارجية (مقاول)"), ("internal", "أجور داخلية")],
                            string="النوع", required=True, default="material")
    product_id = fields.Many2one("product.product", string="الصنف",
                                 help="اختياري: لو البند صنف موجود في المخزن أو خدمة مقاولات.")
    name = fields.Char("البند", required=True)
    uom_name = fields.Char("الوحدة", default="مقطوعية")
    quantity = fields.Float("الكمية", default=1.0, digits="Product Unit")
    price_unit = fields.Float("سعر الوحدة", digits="Product Price")
    subtotal = fields.Monetary("الإجمالي", compute="_compute_subtotal", store=True)

    @api.depends("quantity", "price_unit")
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.quantity * line.price_unit

    @api.onchange("product_id")
    def _onchange_product_id(self):
        if self.product_id:
            self.name = self.product_id.display_name
            self.uom_name = self.product_id.uom_id.name
            self.price_unit = self.product_id.standard_price

    def _nffcd_check_open(self, projects):
        locked = projects.filtered(lambda p: p.nffcd_eng_stage not in BOQ_EDITABLE)
        if locked:
            raise UserError(self.env._(
                "المشكلة: حصر الكميات مقفول بعد طلب الاعتماد الفني (%s).\n\nالحل: لو لسه في الاعتماد اضغط «عدّل الدراسة»؛ "
                "لو المشروع اتعتمد، أي أعمال زيادة تتعمل بأمر شراء جديد للمقاول.", ", ".join(locked.mapped("name"))))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        self._nffcd_check_open(lines.project_id)
        return lines

    def write(self, vals):
        self._nffcd_check_open(self.project_id)
        return super().write(vals)

    def unlink(self):
        self._nffcd_check_open(self.project_id)
        return super().unlink()
