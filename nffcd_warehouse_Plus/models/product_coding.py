"""Item coding «تكويد الأصناف» (P2a, Ahmed 2026-12-04: Latin codes RM-0001 + Authority approval).

Each product category has a «بادئة الكود» (e.g. RM). A product created without an internal
reference gets the next code of its category (RM-0001, RM-0002 …); sub-categories inherit the
parent's prefix. Any employee asks for a missing item with «طلب صنف جديد» (name, category, unit);
the company's standing coding committee («الصلاحيات ← اللجان», type «لجنة التكويد») approves it in Authority
(document type ``product_coding``, one step: any committee member), and the product is created automatically.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.citadel_authority.models import policy as authority_policy

CODING_TYPE = [("product_coding", "تكويد صنف جديد")]
authority_policy.DOCUMENT_MODELS["product_coding"] = "nffcd.product.request"
ONDELETE = {"product_coding": "cascade"}


class ProductCategory(models.Model):
    _inherit = "product.category"

    nffcd_code_prefix = fields.Char(
        string="بادئة الكود",
        help="حروف لاتينية قصيرة، مثل RM للخامات أو FG للمنتج التام. كل صنف جديد في الفئة ياخد كود "
             "تلقائي مثل RM-0001. الفئة الفرعية بدون بادئة تاخد بادئة الفئة الأم.")
    nffcd_code_sequence_id = fields.Many2one("ir.sequence", string="مسلسل الكود", readonly=True, copy=False)

    @api.constrains("nffcd_code_prefix")
    def _check_nffcd_code_prefix(self):
        for category in self.filtered("nffcd_code_prefix"):
            prefix = category.nffcd_code_prefix
            if not (prefix.isascii() and prefix.replace("_", "").isalnum() and len(prefix) <= 6):
                raise UserError(_(
                    "المشكلة: بادئة الكود «%s» غير صالحة.\n"
                    "الحل: اكتب من 1 إلى 6 حروف/أرقام لاتينية فقط، مثل RM أو FG.", prefix))
            clash = self.search([("nffcd_code_prefix", "=ilike", prefix), ("id", "!=", category.id)], limit=1)
            if clash:
                raise UserError(_(
                    "المشكلة: البادئة %(p)s مستخدمة في الفئة «%(c)s».\nالحل: اختار بادئة مختلفة.",
                    p=prefix, c=clash.display_name))

    def write(self, vals):
        if "nffcd_code_prefix" in vals and vals["nffcd_code_prefix"]:
            vals["nffcd_code_prefix"] = vals["nffcd_code_prefix"].strip().upper()
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("nffcd_code_prefix"):
                vals["nffcd_code_prefix"] = vals["nffcd_code_prefix"].strip().upper()
        return super().create(vals_list)

    def _nffcd_code_category(self):
        """The category (self or nearest parent) that holds the prefix."""
        category = self
        while category and not category.nffcd_code_prefix:
            category = category.parent_id
        return category

    def _nffcd_next_code(self):
        """Next free code of this category, or False when no prefix is set up the tree."""
        self.ensure_one()
        category = self.sudo()._nffcd_code_category()
        if not category:
            return False
        prefix = "%s-" % category.nffcd_code_prefix
        sequence = category.nffcd_code_sequence_id
        if not sequence or sequence.prefix != prefix:
            sequence = self.env["ir.sequence"].sudo().create({
                "name": _("كود الأصناف %s", category.nffcd_code_prefix),
                "code": "nffcd.product.code.%s" % category.id,
                "prefix": prefix, "padding": 4, "company_id": False,
            })
            category.nffcd_code_sequence_id = sequence
        Template = self.env["product.template"].sudo().with_context(active_test=False)
        code = sequence.next_by_id()
        while Template.search_count([("default_code", "=", code)], limit=1):  # skip codes typed by hand
            code = sequence.next_by_id()
        return code


class ProductTemplate(models.Model):
    _inherit = "product.template"

    @api.model_create_multi
    def create(self, vals_list):
        Category = self.env["product.category"]
        for vals in vals_list:
            if vals.get("default_code") or not vals.get("categ_id") or self.env.context.get("nffcd_no_auto_code"):
                continue
            code = Category.browse(vals["categ_id"])._nffcd_next_code()
            if code:
                vals["default_code"] = code
        return super().create(vals_list)


class CitadelAuthorityPolicyCoding(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=CODING_TYPE, ondelete=ONDELETE)

    @api.model
    def _nffcd_coding_default_policy(self, company):
        company = company.sudo()
        reference = "CODING_%s" % company.id
        policy = self.sudo().with_context(active_test=False).search([
            ("reference", "=", reference), ("company_id", "=", company.id), ("document_type", "=", "product_coding"),
        ], limit=1)
        if policy:
            policy.active = True
            return policy
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = Role.search([("code", "=", "CODING_COMMITTEE"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = Role.create({
                "name": "لجنة التكويد", "code": "CODING_COMMITTEE", "company_id": company.id,
                "resolver": "document",
                "description": "أعضاء لجنة التكويد الدائمة للجهة (الصلاحيات ← اللجان)؛ يكفي اعتماد عضو واحد.",
            })
        role.active = True
        return self.sudo().create({
            "name": "تكويد صنف جديد - لجنة التكويد",
            "reference": reference, "company_id": company.id, "document_type": "product_coding",
            "apply_to_child_companies": False, "domain": "[]", "sequence": 100,
            "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "approval_mode": "any"})],
        })


class CitadelAuthorityRequestCoding(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=CODING_TYPE, ondelete=ONDELETE)


class CitadelAuthorityDelegationCoding(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=CODING_TYPE, ondelete=ONDELETE)


class NffcdProductRequest(models.Model):
    _name = "nffcd.product.request"
    _description = "طلب صنف جديد"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin", "citadel.committee.mixin"]
    _citadel_committee_type = "coding"
    _order = "id desc"
    _check_company_auto = True

    _citadel_guard_fields = {"name", "categ_id", "uom_id"}

    citadel_committee_id = fields.Many2one(string="لجنة التكويد", readonly=True)
    _citadel_auto_execute = True

    name = fields.Char(string="اسم الصنف", required=True, tracking=True)
    categ_id = fields.Many2one("product.category", string="الفئة", required=True, tracking=True,
                               help="الكود بيتحدد تلقائي حسب الفئة (مثل RM-0001).")
    uom_id = fields.Many2one("uom.uom", string="وحدة القياس", required=True,
                             default=lambda self: self.env.ref("uom.product_uom_unit"))
    note = fields.Text(string="الوصف / سبب الطلب")
    company_id = fields.Many2one("res.company", string="الجهة", required=True, default=lambda self: self.env.company)
    user_id = fields.Many2one("res.users", string="مقدّم الطلب", default=lambda self: self.env.user, readonly=True)
    state = fields.Selection([
        ("draft", "مسودة"), ("pending", "عند لجنة التكويد"), ("done", "تم التكويد"), ("cancel", "ملغي"),
    ], string="الحالة", default="draft", readonly=True, copy=False, tracking=True)
    nffcd_status = fields.Selection([
        ("draft", "مسودة"), ("pending", "عند لجنة التكويد"), ("rejected", "مرفوض"),
        ("done", "تم التكويد"), ("cancel", "ملغي"),
    ], string="المرحلة", compute="_compute_nffcd_status")
    product_id = fields.Many2one("product.template", string="الصنف", readonly=True, copy=False)
    default_code = fields.Char(related="product_id.default_code", string="الكود")

    @api.depends("state", "citadel_authority_request_id.state")
    def _compute_nffcd_status(self):
        for record in self:
            rejected = record.state == "pending" and record.sudo().citadel_authority_request_id.state == "rejected"
            record.nffcd_status = "rejected" if rejected else record.state

    def action_submit(self):
        Template = self.env["product.template"].sudo().with_context(active_test=False)
        for record in self:
            if record.state != "draft":
                raise UserError(_("المشكلة: الطلب ليس مسودة."))
            same = Template.search([("name", "=ilike", record.name.strip())], limit=1)
            if same:
                raise UserError(_(
                    "المشكلة: الصنف «%(n)s» موجود بالفعل (الكود %(c)s).\nالحل: استخدم الصنف الموجود بدل طلب صنف جديد.",
                    n=same.name, c=same.default_code or "-"))
            if not record.categ_id._nffcd_code_category():
                raise UserError(_(
                    "المشكلة: الفئة «%s» ليس لها بادئة كود.\n"
                    "الحل: مسؤول المخازن يفتح المخزون ← الإعدادات ← الفئات ويكتب «بادئة الكود» (مثل RM).",
                    record.categ_id.display_name))
            committee = record._citadel_committee_default(record.company_id)
            if not committee:
                raise UserError(_(
                    "المشكلة: لا توجد «لجنة تكويد» دائمة معتمدة للجهة.\n"
                    "الحل: مدير الصلاحيات ينشئها من الصلاحيات ← اللجان (النوع «لجنة التكويد»، المدة «لجنة دائمة») ويضغط «اعتماد التشكيل»."))
            record.sudo().citadel_committee_id = committee
            record._citadel_committee_freeze(purpose=_("تكويد صنف جديد: %s", record.name))
            if not record._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._nffcd_coding_default_policy(record.company_id)
            record.state = "pending"
            record._citadel_authority_start(require_policy=True)
        return True

    def action_back_to_draft(self):
        for record in self.filtered(lambda r: r.state == "pending"):
            record._citadel_authority_cancel_open()
            record.state = "draft"
        return True

    def action_cancel(self):
        for record in self:
            if record.state == "done":
                raise UserError(_("المشكلة: الصنف اتكوّد بالفعل.\nالحل: لو مش محتاجه، أرشف الصنف نفسه."))
            record._citadel_authority_cancel_open()
            record.state = "cancel"
        return True

    def action_open_product(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "product.template", "res_id": self.product_id.id,
                "view_mode": "form", "target": "current"}

    # ------------------------------------------------------------------ approval
    def _citadel_authority_committee_users(self):
        return self._citadel_committee_users()

    def _citadel_authority_document_type(self):
        return "product_coding"

    def _citadel_authority_amount(self):
        return 0.0

    def _citadel_authority_currency(self):
        return self.company_id.currency_id

    def _citadel_authority_requester(self):
        return self.user_id or self.create_uid

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({"name": self.name, "categ_id": self.categ_id.id, "uom_id": self.uom_id.id})
        return values

    def _citadel_authority_on_final_approval(self):
        for record in self.filtered(lambda r: r.state == "pending"):
            record._nffcd_create_product()
            record._citadel_authority_complete()
        return True

    def _nffcd_create_product(self):
        self.ensure_one()
        product = self.env["product.template"].sudo().with_company(self.company_id).create({
            "name": self.name.strip(), "categ_id": self.categ_id.id, "uom_id": self.uom_id.id,
            "type": "consu", "is_storable": True, "description": self.note or False,
            "company_id": False,
        })
        self.sudo().write({"product_id": product.id, "state": "done"})
        self.message_post(body=_("تم تكويد الصنف: %(n)s – الكود %(c)s.", n=product.name, c=product.default_code))
        return product
