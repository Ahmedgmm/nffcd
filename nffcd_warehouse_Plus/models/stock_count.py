"""Stock count with approval «جرد بالاعتماد».

Storekeeper loads the location's stock, types the counted quantities and presses «إرسال للاعتماد».
No difference → applied at once. Differences → Authority (document type ``stock_count``, default:
one step = «مدير المخازن», i.e. Inventory Administrator group). Final approval applies the differences
with the standard inventory adjustment (stock moves + valuation entries) and notifies the chatter.
"""
from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.citadel_authority.models import policy as authority_policy

COUNT_TYPE = [("stock_count", "جرد مخزن (فروق)")]
authority_policy.DOCUMENT_MODELS["stock_count"] = "nffcd.stock.count"
ONDELETE = {"stock_count": "cascade"}


class CitadelAuthorityPolicyCount(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=COUNT_TYPE, ondelete=ONDELETE)

    @api.model
    def _nffcd_count_default_policy(self, company):
        company = company.sudo()
        reference = "COUNT_%s" % company.id
        policy = self.sudo().with_context(active_test=False).search([
            ("reference", "=", reference), ("company_id", "=", company.id), ("document_type", "=", "stock_count"),
        ], limit=1)
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        chair = Role.search([("code", "=", "COUNT_CHAIR"), ("company_id", "=", company.id)], limit=1)
        if not chair:
            chair = Role.create({
                "name": "رئيس لجنة الجرد", "code": "COUNT_CHAIR", "company_id": company.id,
                "resolver": "document",
                "description": "رئيس اللجنة المختار على كل جرد (Ahmed 2026-12-03).",
            })
        chair.active = True
        chair_step = (0, 0, {"sequence": 5, "role_id": chair.id, "approval_mode": "any"})
        if policy:
            policy.active = True
            if chair not in policy.step_ids.role_id:
                policy.step_ids = [chair_step]
            return policy
        role = Role.search([("code", "=", "STOCK_MANAGER"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = Role.create({
                "name": "مدير المخازن", "code": "STOCK_MANAGER", "company_id": company.id,
                "resolver": "group", "group_id": self.env.ref("stock.group_stock_manager").id,
                "description": "مستخدمو مجموعة «المخزون / المسؤول» في الجهة.",
            })
        role.active = True
        return self.sudo().create({
            "name": "جرد مخزن - رئيس اللجنة ثم مدير المخازن",
            "reference": reference, "company_id": company.id, "document_type": "stock_count",
            "apply_to_child_companies": False, "domain": "[]", "sequence": 100,
            "step_ids": [chair_step, (0, 0, {"sequence": 10, "role_id": role.id, "approval_mode": "any"})],
        })


class CitadelAuthorityRequestCount(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=COUNT_TYPE, ondelete=ONDELETE)


class CitadelAuthorityDelegationCount(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=COUNT_TYPE, ondelete=ONDELETE)


class NffcdStockCount(models.Model):
    _name = "nffcd.stock.count"
    _description = "جرد مخزن"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin", "citadel.committee.mixin"]
    _citadel_committee_type = "count"
    _order = "date desc, id desc"
    _check_company_auto = True

    _citadel_guard_fields = {"line_ids", "location_id"}
    _citadel_auto_execute = True

    name = fields.Char(string="رقم الجرد", default="جديد", readonly=True, copy=False)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    location_id = fields.Many2one(
        "stock.location", string="المخزن / المكان", required=True, check_company=True,
        domain="[('usage', '=', 'internal')]", default=lambda self: self._default_location())
    date = fields.Date(string="تاريخ الجرد", required=True, default=fields.Date.context_today)
    user_id = fields.Many2one("res.users", string="القائم بالجرد", default=lambda self: self.env.user)
    citadel_committee_id = fields.Many2one(
        string="لجنة الجرد", default=lambda self: self._citadel_committee_default(),
        domain="[('committee_type', '=', 'count'), ('company_id', '=', company_id)]",
        help="تُختار لجنة الجرد الدائمة تلقائياً. رئيسها أول من يعتمد الفروق، وبعده مدير المخازن. "
             "محضر اللجنة الموقّع يتحط مرفق قبل الإرسال.")
    line_ids = fields.One2many("nffcd.stock.count.line", "count_id", string="الأصناف", copy=False)
    state = fields.Selection([
        ("draft", "مسودة"), ("pending", "قيد الاعتماد"), ("done", "تم التطبيق"), ("cancel", "ملغي"),
    ], string="الحالة", default="draft", readonly=True, copy=False, tracking=True)
    diff_count = fields.Integer(string="أصناف بها فروق", compute="_compute_diff")
    diff_value = fields.Monetary(string="قيمة الفروق (+/-)", compute="_compute_diff")
    note = fields.Text(string="ملاحظات")
    nffcd_scrap_picking_id = fields.Many2one("stock.picking", string="تحويل غير الصالح للكهنة", readonly=True, copy=False)
    nffcd_unfit_count = fields.Integer(string="أصناف غير صالحة", compute="_compute_unfit")

    @api.depends("line_ids.nffcd_condition")
    def _compute_unfit(self):
        for count in self:
            count.nffcd_unfit_count = len(count.line_ids.filtered(lambda l: l.nffcd_condition == "unfit"))

    def action_nffcd_unfit_to_scrap(self):
        """One click: «غير صالح» lines → a draft «تحويل للكهنة» transfer (standard picking)."""
        self.ensure_one()
        if self.state != "done":
            raise UserError(_("المشكلة: الجرد لم يُطبّق بعد.\nالحل: اعتمد الجرد أولاً ثم حوّل غير الصالح للكهنة."))
        if self.nffcd_scrap_picking_id:
            return self._nffcd_open_picking(self.nffcd_scrap_picking_id)
        lines = self.line_ids.filtered(lambda l: l.nffcd_condition == "unfit" and l.counted_qty > 0)
        if not lines:
            raise UserError(_("المشكلة: لا توجد أصناف «غير صالح».\nالحل: اختار «حالة الصنف» = غير صالح للأصناف التالفة."))
        self.company_id._nffcd_scrap_store_ensure()
        ptype = self.env["stock.picking.type"].sudo().search(
            [("nffcd_is_scrap_transfer", "=", True), ("company_id", "=", self.company_id.id)], limit=1)
        store = ptype.default_location_dest_id
        picking = self.env["stock.picking"].with_company(self.company_id).create({
            "picking_type_id": ptype.id, "location_id": self.location_id.id, "location_dest_id": store.id,
            "origin": self.name,
            "move_ids": [Command.create({
                "product_id": l.product_id.id, "product_uom_qty": l.counted_qty, "uom_id": l.product_uom_id.id,
                "location_id": l.location_id.id, "location_dest_id": store.id,
            }) for l in lines],
        })
        self.nffcd_scrap_picking_id = picking
        return self._nffcd_open_picking(picking)

    def _nffcd_open_picking(self, picking):
        return {"type": "ir.actions.act_window", "res_model": "stock.picking", "res_id": picking.id,
                "view_mode": "form", "target": "current"}

    @api.model
    def _default_location(self):
        issue = self.env["stock.picking.type"].search(
            [("nffcd_is_issue", "=", True), ("company_id", "=", self.env.company.id)], limit=1)
        warehouse = issue.warehouse_id or self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], order="sequence, id", limit=1)
        return warehouse.lot_stock_id

    @api.depends("line_ids.diff_qty", "line_ids.diff_value")
    def _compute_diff(self):
        for count in self:
            lines = count.line_ids.filtered(lambda l: not l.product_uom_id.is_zero(l.diff_qty))
            count.diff_count = len(lines)
            count.diff_value = sum(lines.mapped("diff_value"))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "جديد") == "جديد":
                vals["name"] = self.env["ir.sequence"].next_by_code("nffcd.stock.count") or "جديد"
        return super().create(vals_list)

    def action_load_stock(self):
        """Fill the lines with the stock of the location (counted = system; edit only what differs)."""
        for count in self:
            if count.state != "draft":
                raise UserError(_("المشكلة: الجرد ليس مسودة."))
            quants = self.env["stock.quant"].search([
                ("location_id", "child_of", count.location_id.id), ("company_id", "=", count.company_id.id),
                ("product_id.is_storable", "=", True),
            ])
            existing = {(l.product_id.id, l.location_id.id, l.lot_id.id) for l in count.line_ids}
            commands = []
            for quant in quants:
                key = (quant.product_id.id, quant.location_id.id, quant.lot_id.id)
                if key in existing or (quant.quantity == 0 and not quant.reserved_quantity):
                    continue
                existing.add(key)
                commands.append(Command.create({
                    "product_id": quant.product_id.id, "location_id": quant.location_id.id,
                    "lot_id": quant.lot_id.id, "counted_qty": quant.quantity,
                }))
            count.line_ids = commands
        return True

    def action_submit(self):
        for count in self:
            if count.state != "draft":
                raise UserError(_("المشكلة: الجرد ليس مسودة."))
            if not count.line_ids:
                raise UserError(_("المشكلة: لا توجد أصناف.\nالحل: اضغط «تحميل رصيد المخزن» ثم اكتب الكميات الفعلية."))
            count._citadel_committee_check()
            if not count.citadel_committee_id._citadel_ordered_members()[:1].sudo().user_id:
                raise UserError(_("المشكلة: رئيس لجنة الجرد ليس له مستخدم على النظام.\n"
                                  "الحل: اربط رئيس اللجنة بمستخدم من ملف الموظف، أو اطلب «تغيير عضو» لتغيير الرئيس."))
            if not self.env["ir.attachment"].sudo().search_count(
                    [("res_model", "=", count._name), ("res_id", "=", count.id)]):
                raise UserError(_("المشكلة: محضر لجنة الجرد الموقّع غير مرفق.\n"
                                  "الحل: صوّر المحضر الموقّع وأرفقه من زر المرفقات (📎) في الجرد ثم أرسل."))
            count._citadel_committee_freeze(purpose=_("جرد %s", count.location_id.display_name))
            if not count.diff_count:
                count._nffcd_apply()
                continue
            if not count._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._nffcd_count_default_policy(count.company_id)
            count._citadel_authority_start(require_policy=True)
            count.state = "pending"
        return True

    def action_back_to_draft(self):
        for count in self:
            if count.state != "pending":
                raise UserError(_("المشكلة: الجرد ليس قيد الاعتماد."))
            count._citadel_authority_cancel_open()
            count.state = "draft"
        return True

    def action_cancel(self):
        for count in self:
            if count.state == "done":
                raise UserError(_("المشكلة: الجرد طُبّق بالفعل ولا يمكن إلغاؤه."))
            count._citadel_authority_cancel_open()
            count.state = "cancel"
        return True

    # ------------------------------------------------------------------ approval
    def _citadel_authority_document_type(self):
        return "stock_count"

    def _citadel_authority_committee_users(self):
        """The count committee's chairman (frozen at submit) approves first."""
        decision = self.citadel_committee_decision_id.sudo()
        return decision.line_ids.filtered(lambda line: line.role == "chairman").user_id.with_env(self.env)

    def _citadel_authority_amount(self):
        return sum(abs(v) for v in self.line_ids.mapped("diff_value"))

    def _citadel_authority_currency(self):
        return self.company_id.currency_id

    def _citadel_authority_requester(self):
        return self.user_id or self.create_uid

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({
            "location_id": self.location_id.id,
            "lines": [[l.product_id.id, l.location_id.id, l.lot_id.id, l.counted_qty] for l in self.line_ids.sorted("id")],
        })
        return values

    def _citadel_authority_on_final_approval(self):
        for count in self.filtered(lambda c: c.state == "pending"):
            count._nffcd_apply()
            count._citadel_authority_complete()
        return True

    def _nffcd_apply(self):
        """Apply the differences with the standard inventory adjustment."""
        self.ensure_one()
        Quant = self.env["stock.quant"].sudo().with_company(self.company_id).with_context(inventory_mode=True)
        quants = Quant
        for line in self.line_ids.filtered(lambda l: not l.product_uom_id.is_zero(l.diff_qty)):
            quant = Quant.search([("product_id", "=", line.product_id.id), ("location_id", "=", line.location_id.id),
                                  ("lot_id", "=", line.lot_id.id)], limit=1)
            if quant:
                quant.inventory_quantity = line.counted_qty
            else:
                quant = Quant.create({"product_id": line.product_id.id, "location_id": line.location_id.id,
                                      "lot_id": line.lot_id.id, "inventory_quantity": line.counted_qty})
            quants |= quant
        if quants:
            quants.with_context(inventory_name=_("جرد %s", self.name))._apply_inventory(self.date)
        self.state = "done"
        self.message_post(body=_("تم تطبيق الجرد: %(n)s صنف بفروق، قيمة الفروق %(v)s.",
                                 n=self.diff_count, v=self.currency_id.format(self.diff_value)))
        return True


class NffcdStockCountLine(models.Model):
    _name = "nffcd.stock.count.line"
    _description = "صنف في الجرد"
    _order = "location_id, product_id"

    count_id = fields.Many2one("nffcd.stock.count", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="count_id.company_id", store=True)
    currency_id = fields.Many2one(related="count_id.currency_id")
    product_id = fields.Many2one("product.product", string="الصنف", required=True,
                                 domain="[('is_storable', '=', True)]")
    product_uom_id = fields.Many2one(related="product_id.uom_id", string="الوحدة")
    location_id = fields.Many2one("stock.location", string="المكان", required=True)
    lot_id = fields.Many2one("stock.lot", string="رقم التشغيلة")
    system_qty = fields.Float(string="الرصيد بالنظام", compute="_compute_system_qty", digits="Product Unit")
    counted_qty = fields.Float(string="الكمية الفعلية", digits="Product Unit")
    diff_qty = fields.Float(string="الفرق", compute="_compute_diff", digits="Product Unit")
    diff_value = fields.Monetary(string="قيمة الفرق", compute="_compute_diff")
    nffcd_condition = fields.Selection([
        ("good", "صالح"), ("upgrade", "يحتاج رفع كفاءة"), ("unfit", "غير صالح"),
    ], string="حالة الصنف", default="good", required=True)

    @api.depends("product_id", "location_id", "lot_id", "count_id.state")
    def _compute_system_qty(self):
        Quant = self.env["stock.quant"].sudo()
        for line in self:
            if not (line.product_id and line.location_id):
                line.system_qty = 0.0
                continue
            line.system_qty = sum(Quant.search([
                ("product_id", "=", line.product_id.id), ("location_id", "=", line.location_id.id),
                ("lot_id", "=", line.lot_id.id)]).mapped("quantity"))

    @api.depends("system_qty", "counted_qty")
    def _compute_diff(self):
        for line in self:
            line.diff_qty = line.counted_qty - line.system_qty
            line.diff_value = line.diff_qty * line.product_id.sudo().with_company(line.company_id).standard_price

    @api.onchange("location_id", "product_id")
    def _onchange_default_location(self):
        if not self.location_id and self.count_id.location_id:
            self.location_id = self.count_id.location_id
