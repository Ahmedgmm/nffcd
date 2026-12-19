"""Department material requests «طلبات الصرف».

A request is a standard internal ``stock.picking`` of an operation type flagged
«طلب صرف»: warehouse stock → the department's consumption location. It has its
own Authority approval (document type ``stock_issue``, default = requester's line
manager, no store-manager step). Final approval confirms the transfer; standard
reorder rules then buy any shortage. Issuing posts Dr expense (with the
department's analytic account) / Cr stock through the location's standard
``valuation_account_id``.
"""

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.citadel_authority.models import policy as authority_policy

ISSUE_TYPE = [("stock_issue", "طلب صرف مواد")]
authority_policy.DOCUMENT_MODELS["stock_issue"] = "stock.picking"

ISSUE_STATES = [
    ("draft", "مسودة"),
    ("pending", "اعتماد المدير"),
    ("ed", "عند المدير التنفيذي (ورقي)"),
    ("clarify", "مطلوب استيضاح"),
    ("rejected", "مرفوض"),
    ("approved", "معتمد – جاري التجهيز"),
    ("done", "تم الصرف"),
    ("cancel", "ملغي"),
]


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=ISSUE_TYPE, ondelete={"stock_issue": "cascade"})

    @api.model
    def _nffcd_issue_default_policy(self, company):
        """The company's request policy, created once: one step = requester's line manager."""
        company = company.sudo()
        code = "ISSUE_%s" % company.id
        policy = self.sudo().with_context(active_test=False).search([
            ("reference", "=", code), ("company_id", "=", company.id), ("document_type", "=", "stock_issue"),
        ], limit=1)
        if policy:
            if not policy.active:
                policy.active = True
            return policy
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = Role.search([("code", "=", "ISSUE_MANAGER"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = Role.create({
                "name": "المدير المباشر لطالب الصرف",
                "code": "ISSUE_MANAGER",
                "company_id": company.id,
                "resolver": "manager",
                "description": "المدير المباشر (في ملف الموظف) لمن طلب المواد.",
            })
        elif not role.active:
            role.active = True
        return self.sudo().create({
            "name": "طلب صرف مواد - اعتماد المدير المباشر",
            "reference": code,
            "company_id": company.id,
            "document_type": "stock_issue",
            "apply_to_child_companies": False,
            "domain": "[]",
            "sequence": 100,
            "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "approval_mode": "any"})],
        })


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=ISSUE_TYPE, ondelete={"stock_issue": "cascade"})


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=ISSUE_TYPE, ondelete={"stock_issue": "cascade"})


class HrDepartment(models.Model):
    _inherit = "hr.department"

    nffcd_consumption_location_id = fields.Many2one(
        "stock.location", string="موقع الاستهلاك",
        domain="[('usage', '=', 'inventory'), ('company_id', 'in', (company_id, False))]",
        help="المواد المصروفة للإدارة تخرج من المخزن إلى هذا الموقع.",
    )
    nffcd_analytic_account_id = fields.Many2one(
        "account.analytic.account", string="مركز التكلفة",
        help="يُسجل عليه مصروف المواد المصروفة للإدارة.",
    )


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    nffcd_is_issue = fields.Boolean(
        string="طلب صرف للإدارات",
        help="عمليات هذا النوع تظهر في تطبيق «طلبات الصرف» وتحتاج اعتماد المدير المباشر.",
    )


class StockPicking(models.Model):
    _inherit = "stock.picking"

    nffcd_is_issue = fields.Boolean(related="picking_type_id.nffcd_is_issue", store=True, index=True)
    nffcd_requester_id = fields.Many2one(
        "res.users", string="الطالب", default=lambda self: self.env.user, copy=False, index=True,
    )
    nffcd_department_id = fields.Many2one(
        "hr.department", string="الإدارة", default=lambda self: self._nffcd_default_department(),
        domain="[('company_id', 'in', (company_id, False))]", index=True,
    )
    nffcd_issue_approved = fields.Boolean(string="معتمد للصرف", copy=False, readonly=True, index=True)
    nffcd_team_user_ids = fields.Many2many(
        "res.users", "nffcd_issue_team_user_rel", "picking_id", "user_id", string="فريق الطالب",
        compute="_compute_nffcd_team_user_ids", store=True, compute_sudo=True,
        help="المدير المباشر للطالب ومدير الإدارة: يرون الطلب في «طلبات فريقي».",
    )
    nffcd_issue_state = fields.Selection(ISSUE_STATES, string="حالة الطلب", compute="_compute_nffcd_issue_state")
    nffcd_issue_single_type = fields.Boolean(compute="_compute_nffcd_issue_single_type")
    nffcd_issue_rfq_count = fields.Integer(compute="_compute_nffcd_issue_rfq_count")

    @api.model
    def get_empty_list_help(self, help_message):
        # Inside «طلبات الصرف» show our own short Arabic hint, not Inventory's shipment/barcode text.
        if self.env.context.get("nffcd_issue_app"):
            return help_message
        return super().get_empty_list_help(help_message)

    @api.model
    def _nffcd_default_department(self):
        return self.env.user.employee_id.department_id

    @api.model
    def _nffcd_issue_types(self, company=None):
        company = company or self.env.company
        return self.env["stock.picking.type"].search(
            [("nffcd_is_issue", "=", True), ("company_id", "=", company.id)], order="sequence, id")

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        if self.env.context.get("nffcd_issue_new") and not values.get("picking_type_id"):
            issue_type = self._nffcd_issue_types()[:1]
            if not issue_type:
                # Safety net: set the company up on first use (one simple warehouse + «طلب صرف»).
                self.env.company.sudo()._nffcd_issue_ensure()
                issue_type = self._nffcd_issue_types()[:1]
            if not issue_type:
                raise UserError(_(
                    "لا يوجد مخزن مُعدّ لطلبات الصرف في %s."
                    "\n\nالحل: اطلب من مسؤول المخازن تشغيل إعداد «طلبات الصرف» للجهة.",
                    self.env.company.display_name,
                ))
            values["picking_type_id"] = issue_type.id
        return values

    @api.depends("nffcd_is_issue", "nffcd_requester_id", "nffcd_department_id")
    def _compute_nffcd_team_user_ids(self):
        for picking in self:
            if not picking.nffcd_is_issue:
                picking.nffcd_team_user_ids = False
                continue
            employee = picking.nffcd_requester_id.with_company(picking.company_id).employee_id
            managers = employee.parent_id.user_id | picking.nffcd_department_id.manager_id.user_id
            picking.nffcd_team_user_ids = managers - picking.nffcd_requester_id

    @api.depends("state", "nffcd_issue_approved", "citadel_authority_request_id.state",
                 "nffcd_issue_memo_id.state", "nffcd_issue_memo_id.decision")
    def _compute_nffcd_issue_state(self):
        for picking in self:
            request_state = picking.sudo().citadel_authority_request_id.state
            memo = picking.sudo().nffcd_issue_memo_id
            if picking.state == "cancel":
                picking.nffcd_issue_state = "cancel"
            elif picking.state == "done":
                picking.nffcd_issue_state = "done"
            elif picking.nffcd_issue_approved:
                picking.nffcd_issue_state = "approved"
            elif memo and memo.decision == "reject":
                picking.nffcd_issue_state = "rejected"
            elif memo and memo.state == "draft":
                picking.nffcd_issue_state = "clarify"
            elif memo:
                picking.nffcd_issue_state = "ed"
            elif request_state == "pending":
                picking.nffcd_issue_state = "pending"
            elif request_state == "rejected":
                picking.nffcd_issue_state = "rejected"
            else:
                picking.nffcd_issue_state = "draft"

    @api.depends("company_id")
    def _compute_nffcd_issue_single_type(self):
        for picking in self:
            picking.nffcd_issue_single_type = len(self._nffcd_issue_types(picking.company_id or self.env.company)) <= 1

    def _nffcd_issue_rfqs(self):
        """RFQs the standard reorder rules created for this request (linked through its stock reference)."""
        self.ensure_one()
        return self.sudo().move_ids.reference_ids.purchase_ids.with_env(self.env)

    def _compute_nffcd_issue_rfq_count(self):
        for picking in self:
            picking.nffcd_issue_rfq_count = len(picking._nffcd_issue_rfqs()) if picking.nffcd_is_issue else 0

    # ------------------------------------------------------------------
    # Locations
    # ------------------------------------------------------------------
    @api.depends("nffcd_department_id")
    def _compute_location_dest_id(self):
        super()._compute_location_dest_id()
        for picking in self:
            location = picking.nffcd_is_issue and picking.nffcd_department_id.nffcd_consumption_location_id
            if location:
                picking.location_dest_id = location

    # ------------------------------------------------------------------
    # Authority
    # ------------------------------------------------------------------
    def _compute_citadel_authority_requires_approval(self):
        # A request needs approval only until its line manager approved it (then the transfer is confirmed).
        issues = self.filtered("nffcd_is_issue")
        for picking in issues:
            picking.citadel_authority_requires_approval = not picking.nffcd_issue_approved
        return super(StockPicking, self - issues)._compute_citadel_authority_requires_approval()

    def _citadel_authority_document_type(self):
        if self.nffcd_is_issue:
            return "stock_issue"
        return super()._citadel_authority_document_type()

    def _citadel_authority_matching_policy(self, create=True):
        self.ensure_one()
        if not self.nffcd_is_issue:
            return super()._citadel_authority_matching_policy(create=create)
        Policy = self.env["citadel.authority.policy"]
        policy, amount = Policy._citadel_find("stock_issue", self, self._citadel_authority_amount())
        if not policy and create:
            policy = Policy._nffcd_issue_default_policy(self.company_id)
            amount = self._citadel_authority_convert_amount(abs(self._citadel_authority_amount()), policy.currency_id)
        return policy, amount

    def _citadel_authority_amount(self):
        self.ensure_one()
        if not self.nffcd_is_issue:
            return super()._citadel_authority_amount()
        return sum(
            move.product_id.sudo().standard_price * move.product_qty
            for move in self.move_ids if move.state != "cancel"
        )

    def _citadel_authority_currency(self):
        if self.nffcd_is_issue:
            return self.company_id.currency_id
        return super()._citadel_authority_currency()

    def _citadel_authority_requester(self):
        if self.nffcd_is_issue:
            return self.nffcd_requester_id or self.create_uid
        return super()._citadel_authority_requester()

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        if self.nffcd_is_issue:
            values.update({
                "department_id": self.nffcd_department_id.id,
                "location_id": self.location_id.id,
                "location_dest_id": self.location_dest_id.id,
                # Reservation changes «quantity»; only the demand is approved.
                "moves": [
                    [move.product_id.id, move.product_uom_qty, move.uom_id.id]
                    for move in self.move_ids.filtered(lambda item: item.state != "cancel").sorted("id")
                ],
            })
        return values

    def _nffcd_issue_check_ready(self):
        # Fills anything new since setup (new departments, expense account after the chart was loaded).
        self.company_id.sudo()._nffcd_issue_ensure()
        for picking in self:
            if not picking.nffcd_is_issue:
                raise UserError(_("هذا المستند ليس طلب صرف."))
            memo = picking.sudo().nffcd_issue_memo_id
            if memo and memo.decision != "reject":
                raise UserError(_(
                    "الطلب %s عند المدير التنفيذي بالفعل (مذكرة %s).\n\nالحل: تابع المذكرة من زر «مذكرة المدير» في الطلب.",
                    picking.display_name, memo.name))
            if picking.state != "draft" or picking.nffcd_issue_approved:
                raise UserError(_(
                    "الطلب %s أُرسل واعتُمد بالفعل.\n\nالحل: لا يلزم إرساله مرة أخرى.", picking.display_name))
            if not picking.nffcd_department_id:
                raise UserError(_(
                    "لم تُحدد الإدارة في الطلب %s.\n\nالحل: اختر الإدارة الطالبة ثم اضغط «إرسال للاعتماد».",
                    picking.display_name))
            location = picking.nffcd_department_id.nffcd_consumption_location_id
            if not location:
                raise UserError(_(
                    "الإدارة %s ليس لها موقع استهلاك، فلا يمكن صرف مواد لها."
                    "\n\nالحل: اطلب من مسؤول المخازن تشغيل إعداد «طلبات الصرف» للجهة (يُنشئ موقعاً لكل إدارة).",
                    picking.nffcd_department_id.display_name))
            if picking.location_dest_id != location:
                picking.location_dest_id = location
            lines = picking.move_ids.filtered(lambda move: move.state != "cancel")
            if not lines:
                raise UserError(_("الطلب %s بلا أصناف.\n\nالحل: أضف صنفاً واحداً على الأقل والكمية المطلوبة.",
                                  picking.display_name))
            zero = lines.filtered(lambda move: move.product_uom_qty <= 0)
            if zero:
                raise UserError(_(
                    "الكمية صفر للأصناف: %s.\n\nالحل: اكتب الكمية المطلوبة أو احذف السطر.",
                    ", ".join(zero.product_id.mapped("display_name"))))
            manager = picking._citadel_authority_manager_users()
            policy = picking._citadel_authority_matching_policy(create=False)[0]
            if not manager and (not policy or policy.reference == "ISSUE_%s" % picking.company_id.id):
                raise UserError(_(
                    "لا يوجد مدير مباشر مرتبط بمستخدم للطالب %s، فلا يوجد من يعتمد الطلب."
                    "\n\nالحل: الموظفون ← افتح ملف الطالب وحدد «المدير»، وتأكد أن للمدير مستخدماً في النظام.",
                    picking._citadel_authority_requester().display_name))

    def action_nffcd_issue_submit(self):
        """Requester: send the request to its own approval flow."""
        self._nffcd_issue_check_ready()
        self.env.add_to_compute(self._fields["nffcd_team_user_ids"], self)
        self.sudo().flush_recordset(["nffcd_team_user_ids"])
        for picking in self:
            if picking.sudo().nffcd_issue_memo_id:
                # Rejected by the ED before: a new round gets a new memo.
                picking.sudo().nffcd_issue_memo_id = False
            picking._citadel_authority_start(require_policy=True)
        return True

    def _citadel_authority_on_final_approval(self):
        issues = self.filtered(lambda picking: picking.nffcd_is_issue and picking.state == "draft")
        for picking in issues:
            if picking.company_id.nffcd_issue_ed_paper:
                # Every request goes on paper to the executive director (technical office cycle).
                picking._nffcd_issue_send_to_ed()
            else:
                picking._nffcd_issue_confirm()
        others = self - issues - self.filtered("nffcd_is_issue")
        if others:
            return super(StockPicking, others)._citadel_authority_on_final_approval()
        return True

    def _nffcd_issue_confirm(self):
        """Confirm an approved request. Odoo then reserves stock and runs automatic reorder rules."""
        self.ensure_one()
        picking = self.sudo().with_company(self.company_id).with_context(
            nffcd_issue_internal=True, skip_zero_demand_check=True, citadel_business_action=True)
        picking.nffcd_issue_approved = True
        # A stock reference named after the request: Odoo links the reorder-rule RFQs to it.
        if not picking.move_ids.reference_ids:
            reference = self.env["stock.reference"].sudo().create({"name": picking.name})
            picking.move_ids.reference_ids = [Command.link(reference.id)]
        picking._nffcd_issue_ensure_orderpoints()
        picking.action_confirm()
        picking.action_assign()
        picking._citadel_authority_complete()
        missing = picking.move_ids.filtered(lambda move: move.state not in ("assigned", "done", "cancel"))
        picking.message_post(body=_(
            "اعتُمد الطلب وأصبح جاهزاً للصرف من المخزن.%s",
            _(" بعض الأصناف غير متوفرة بالكامل (%s)، وتُطلب تلقائياً من المشتريات حسب قواعد إعادة التزويد، "
              "وتُصرف عند استلامها.") % ", ".join(missing.product_id.mapped("display_name")) if missing else "",
        ))

    def _nffcd_issue_ensure_orderpoints(self):
        """Storable items with a vendor get an automatic min 0 / max 0 reorder rule at the store,
        so a shortage becomes a draft RFQ when the request is confirmed (standard Odoo)."""
        Orderpoint = self.env["stock.warehouse.orderpoint"].sudo().with_context(active_test=False)
        for picking in self:
            location = picking.location_id
            warehouse = location.warehouse_id
            if not warehouse:
                continue
            for product in picking.move_ids.product_id:
                sellers = product.seller_ids.filtered(
                    lambda seller: not seller.company_id or seller.company_id == picking.company_id)
                if not product.is_storable or not sellers:
                    continue
                if Orderpoint.search_count([("product_id", "=", product.id), ("location_id", "=", location.id)]):
                    continue
                Orderpoint.create({
                    "product_id": product.id, "warehouse_id": warehouse.id, "location_id": location.id,
                    "company_id": picking.company_id.id, "product_min_qty": 0, "product_max_qty": 0,
                    "trigger": "auto",
                })

    def action_confirm(self):
        blocked = self.filtered(
            lambda picking: picking.nffcd_is_issue and not picking.nffcd_issue_approved
            and not self.env.context.get("nffcd_issue_internal")
        )
        if blocked:
            raise UserError(_(
                "طلب الصرف %s لم يُعتمد بعد.\n\nالحل: يضغط الطالب «إرسال للاعتماد»، ويُعتمد الطلب فيصبح جاهزاً تلقائياً.",
                ", ".join(blocked.mapped("display_name"))))
        return super().action_confirm()

    def button_validate(self):
        blocked = self.filtered(lambda picking: picking.nffcd_is_issue and not picking.nffcd_issue_approved)
        if blocked:
            raise UserError(_(
                "لا يُصرف الطلب %s قبل اعتماده.\n\nالحل: انتظر اعتماد المدير المباشر للطالب.",
                ", ".join(blocked.mapped("display_name"))))
        return super().button_validate()

    def _create_backorder(self, backorder_moves=None, from_manual_backorder=False):
        # The rest of an approved request stays approved, with the same requester.
        return super(StockPicking, self.with_context(nffcd_issue_backorder=True))._create_backorder(
            backorder_moves=backorder_moves, from_manual_backorder=from_manual_backorder)

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if self.env.context.get("nffcd_issue_backorder"):
            for picking, vals in zip(self, vals_list):
                if picking.nffcd_is_issue:
                    vals.setdefault("nffcd_issue_approved", picking.nffcd_issue_approved)
                    vals.setdefault("nffcd_requester_id", picking.nffcd_requester_id.id)
        return vals_list

    def action_nffcd_issue_open_rfqs(self):
        self.ensure_one()
        orders = self._nffcd_issue_rfqs()
        return {
            "type": "ir.actions.act_window",
            "name": _("طلبات الشراء"),
            "res_model": "purchase.order",
            "view_mode": "list,form",
            "domain": [("id", "in", orders.ids)],
        }


class StockMove(models.Model):
    _inherit = "stock.move"

    nffcd_free_qty = fields.Float(string="المتاح", compute="_compute_nffcd_stock_columns", digits="Product Unit")
    nffcd_incoming_qty = fields.Float(string="وارد", compute="_compute_nffcd_stock_columns", digits="Product Unit")
    nffcd_on_hand_qty = fields.Float(string="الرصيد الفعلي", compute="_compute_nffcd_stock_columns", digits="Product Unit")
    nffcd_reserved_qty = fields.Float(string="محجوز", compute="_compute_nffcd_stock_columns", digits="Product Unit")
    nffcd_availability = fields.Selection(
        [("enough", "متوفر"), ("partial", "متوفر جزئياً"), ("none", "غير متوفر – يُطلب شراؤه")],
        string="التوفر", compute="_compute_nffcd_stock_columns",
    )

    @api.depends("product_id", "product_uom_qty", "uom_id", "picking_type_id", "state")
    def _compute_nffcd_stock_columns(self):
        for move in self:
            warehouse = move.picking_type_id.warehouse_id
            if not move.product_id or not warehouse:
                move.nffcd_free_qty = move.nffcd_incoming_qty = move.nffcd_on_hand_qty = move.nffcd_reserved_qty = 0.0
                move.nffcd_availability = False
                continue
            # sudo: requesters see the numbers without any Inventory rights.
            product = move.product_id.sudo().with_context(warehouse_id=warehouse.id)
            to_move_uom = lambda qty: product.uom_id._compute_quantity(qty, move.uom_id) if move.uom_id else qty
            on_hand = to_move_uom(product.qty_available)
            free = to_move_uom(product.free_qty)
            # The request's own reservation counts as available for it.
            if move.state not in ("draft", "done", "cancel"):
                free += move.quantity
            move.nffcd_on_hand_qty = on_hand
            move.nffcd_free_qty = free
            move.nffcd_reserved_qty = max(on_hand - to_move_uom(product.free_qty), 0.0)
            move.nffcd_incoming_qty = to_move_uom(product.incoming_qty)
            need = move.product_uom_qty
            if need <= 0 or move.uom_id.compare(free, need) >= 0:
                move.nffcd_availability = "enough"
            elif free > 0:
                move.nffcd_availability = "partial"
            else:
                move.nffcd_availability = "none"

    def _get_account_move_line_vals(self):
        """Issued request: Dr the product category's expense account (fallback: the consumption
        location's account) with the department's cost centre / Cr stock."""
        vals_list = super()._get_account_move_line_vals()
        picking = self.picking_id
        location_account = self.location_dest_id.valuation_account_id
        if not (picking.nffcd_is_issue and location_account):
            return vals_list
        expense = self.product_id.with_company(self.company_id)._get_product_accounts().get("expense") or location_account
        analytic = picking.nffcd_department_id.nffcd_analytic_account_id
        for vals in vals_list:
            if vals.get("account_id") == location_account.id:
                vals["account_id"] = expense.id
                if analytic:
                    vals["analytic_distribution"] = {str(analytic.id): 100}
        return vals_list


class StockWarehouseIssueSetup(models.Model):
    _inherit = "stock.warehouse"

    def _nffcd_issue_setup(self, expense_account):
        """Idempotent setup of «طلبات الصرف» for these warehouses' companies.

        Per warehouse: an internal operation type «طلب صرف» (stock → department).
        Per department of the company: a consumption location (usage inventory,
        valued to ``expense_account``) and a cost centre in the «الإدارات» plan.
        Shortages are left to standard reorder rules (set up separately).
        """
        Location = self.env["stock.location"].sudo()
        types = self.env["stock.picking.type"]
        for warehouse in self.sudo():
            company = warehouse.company_id
            parent = Location.search([
                ("name", "=", "استهلاك الإدارات"), ("company_id", "=", company.id), ("usage", "=", "view"),
            ], limit=1) or Location.create({
                "name": "استهلاك الإدارات", "usage": "view", "company_id": company.id,
            })
            general = parent.child_ids.filtered(lambda loc: loc.name == "عام")[:1] or Location.create({
                "name": "عام", "usage": "inventory", "company_id": company.id, "location_id": parent.id,
                "valuation_account_id": expense_account.id,
            })
            if expense_account and not general.valuation_account_id:
                general.valuation_account_id = expense_account
            ptype = self.env["stock.picking.type"].sudo().with_context(active_test=False).search([
                ("warehouse_id", "=", warehouse.id), ("nffcd_is_issue", "=", True)], limit=1)
            if not ptype:
                ptype = ptype.create({
                    "name": "طلب صرف",
                    "code": "internal",
                    "sequence_code": "ISS",
                    "warehouse_id": warehouse.id,
                    "company_id": company.id,
                    "default_location_src_id": warehouse.lot_stock_id.id,
                    "default_location_dest_id": general.id,
                    "nffcd_is_issue": True,
                    "reservation_method": "at_confirm",
                })
            ptype.active = True
            prefix = "%s/ISS/" % warehouse.code
            if ptype.sequence_id and ptype.sequence_id.prefix != prefix:
                ptype.sequence_id.prefix = prefix
            types |= ptype
            self.env["hr.department"]._nffcd_issue_setup_departments(company, parent, expense_account)
        return types


class HrDepartmentIssueSetup(models.Model):
    _inherit = "hr.department"

    @api.model
    def _nffcd_issue_setup_departments(self, company, parent_location, expense_account):
        Location = self.env["stock.location"].sudo()
        Plan = self.env["account.analytic.plan"].sudo()
        Analytic = self.env["account.analytic.account"].sudo()
        plan = Plan.search([("name", "=", "الإدارات")], limit=1) or Plan.create({"name": "الإدارات"})
        departments = self.sudo().search([("company_id", "=", company.id)])
        for department in departments:
            values = {}
            if not department.nffcd_consumption_location_id:
                values["nffcd_consumption_location_id"] = Location.create({
                    "name": department.name, "usage": "inventory", "company_id": company.id,
                    "location_id": parent_location.id, "valuation_account_id": expense_account.id,
                }).id
            elif not department.nffcd_consumption_location_id.valuation_account_id:
                department.nffcd_consumption_location_id.valuation_account_id = expense_account
            if not department.nffcd_analytic_account_id:
                values["nffcd_analytic_account_id"] = (Analytic.search([
                    ("name", "=", department.name), ("plan_id", "=", plan.id), ("company_id", "=", company.id),
                ], limit=1) or Analytic.create({
                    "name": department.name, "plan_id": plan.id, "company_id": company.id,
                })).id
            if values:
                department.write(values)
        return departments

    @api.model_create_multi
    def create(self, vals_list):
        """A new department in a company that uses «طلبات الصرف» gets its location and cost centre at once."""
        departments = super().create(vals_list)
        for company in departments.company_id:
            general = self.env["stock.location"].sudo().search([
                ("name", "=", "عام"), ("usage", "=", "inventory"), ("company_id", "=", company.id),
                ("location_id.name", "=", "استهلاك الإدارات"), ("valuation_account_id", "!=", False),
            ], limit=1)
            if general:
                self._nffcd_issue_setup_departments(company, general.location_id, general.valuation_account_id)
        return departments


class StockWarehouseIssueAuto(models.Model):
    _inherit = "stock.warehouse"

    @api.model_create_multi
    def create(self, vals_list):
        """The first warehouse of a company gets «طلبات الصرف» at once (no manual setup)."""
        warehouses = super().create(vals_list)
        if not self.env.context.get("nffcd_issue_no_auto"):
            warehouses.company_id.sudo()._nffcd_issue_ensure()
        return warehouses


class ResCompanyIssueSetup(models.Model):
    _inherit = "res.company"

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        companies.sudo()._nffcd_issue_ensure()
        return companies

    @api.model
    def _nffcd_issue_setup_all(self):
        """Install/upgrade: every company gets «طلبات الصرف» (Ahmed 2026-11-29: one warehouse for all)."""
        self.sudo().search([])._nffcd_issue_ensure()

    def _nffcd_issue_ensure(self):
        """Idempotent. A company without a warehouse gets one simple warehouse named after it.
        The «طلب صرف» operation goes on the company's existing issue store, else its main warehouse
        (lowest sequence). Fallback expense = the company's default expense account."""
        Warehouse = self.env["stock.warehouse"].sudo().with_context(nffcd_issue_no_auto=True, lang="ar_001")
        Type = self.env["stock.picking.type"].sudo()
        for company in self.sudo():
            expense = company.expense_account_id
            issue_type = Type.search([("nffcd_is_issue", "=", True), ("company_id", "=", company.id)],
                                     order="sequence, id", limit=1)
            warehouse = issue_type.warehouse_id or Warehouse.search(
                [("company_id", "=", company.id)], order="sequence, id", limit=1)
            if not warehouse:
                old = Warehouse.with_context(active_test=False).search([("company_id", "=", company.id)])
                code = next(c for c in ["WH"] + ["WH%s" % n for n in range(2, 100)] if c not in old.mapped("code"))
                name = company.name if company.name not in old.mapped("name") else "%s (%s)" % (company.name, code)
                values = {"name": name, "code": code, "company_id": company.id,
                          "partner_id": company.partner_id.id}
                if "manufacture_to_resupply" in Warehouse._fields:
                    values["manufacture_to_resupply"] = False  # 1-warehouse companies do not manufacture
                warehouse = Warehouse.with_company(company).create(values)
            warehouse.with_company(company)._nffcd_issue_setup(expense)
        return True
