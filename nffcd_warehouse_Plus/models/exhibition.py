"""Exhibitions «المعارض» (P3a-2 S1): one standard Odoo Point of Sale per exhibition.

Everything is standard Odoo; this file only automates the setup and adds one approval:

* «إضافة معرض» wizard: one field (the name). It creates, once per company, the «المعارض»
  warehouse, the «مبيعات المعارض» sales journal, the shared card payment method, the
  «تحويل بين المعارض» operation type and the «المعارض» analytic plan; and per exhibition a
  stock location, a POS operation type, a «صرف من المخزن» transfer type, a cash journal +
  cash payment method, an analytic account and the Point of Sale itself.
* Transfers of an operation type flagged «يحتاج اعتماد المدير التنفيذي» (the shared
  «تحويل بين المعارض» type) go through Authority (document type ``stock_transfer``,
  default policy = المدير التنفيذي) before they can be confirmed or validated.
"""

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.citadel_authority.models import policy as authority_policy

TRANSFER_TYPE = [("stock_transfer", "تحويل بين المعارض"), ("exhibition_scrap", "إعدام بضاعة المعارض")]
authority_policy.DOCUMENT_MODELS["stock_transfer"] = "stock.picking"
authority_policy.DOCUMENT_MODELS["exhibition_scrap"] = "stock.picking"
ONDELETE = {"stock_transfer": "cascade", "exhibition_scrap": "cascade"}

EXH_WAREHOUSE_CODE = "EXH"


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=TRANSFER_TYPE, ondelete=ONDELETE)

    @api.model
    def _nffcd_transfer_default_policy(self, company):
        """Created once per company: one step = المدير التنفيذي (group «المعارض: المدير التنفيذي»)."""
        company = company.sudo()
        reference = "EXH_TRANSFER_%s" % company.id
        policy = self.sudo().with_context(active_test=False).search([
            ("reference", "=", reference), ("company_id", "=", company.id), ("document_type", "=", "stock_transfer"),
        ], limit=1)
        if policy:
            if not policy.active:
                policy.active = True
            return policy
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = Role.search([("code", "=", "EXH_EXECUTIVE"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = Role.create({
                "name": "المدير التنفيذي",
                "code": "EXH_EXECUTIVE",
                "company_id": company.id,
                "resolver": "group",
                "group_id": self.env.ref("nffcd_warehouse_Plus.group_exhibition_executive").id,
                "description": "مستخدمو مجموعة «المعارض: المدير التنفيذي» في الجهة.",
            })
        elif not role.active:
            role.active = True
        return self.sudo().create({
            "name": "تحويل بين المعارض - اعتماد المدير التنفيذي",
            "reference": reference,
            "company_id": company.id,
            "document_type": "stock_transfer",
            "apply_to_child_companies": False,
            "domain": "[]",
            "sequence": 100,
            "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "approval_mode": "any"})],
        })


    @api.model
    def _nffcd_exh_scrap_default_policy(self, company):
        """P3a-2 S4, created once per company: one step = مجلس الأمناء (group «المعارض: مجلس الأمناء»)."""
        company = company.sudo()
        reference = "EXH_SCRAP_%s" % company.id
        policy = self.sudo().with_context(active_test=False).search([
            ("reference", "=", reference), ("company_id", "=", company.id), ("document_type", "=", "exhibition_scrap"),
        ], limit=1)
        if policy:
            policy.active = True
            return policy
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = Role.search([("code", "=", "EXH_BOARD"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = Role.create({
                "name": "مجلس الأمناء", "code": "EXH_BOARD", "company_id": company.id, "resolver": "group",
                "group_id": self.env.ref("nffcd_warehouse_Plus.group_exhibition_board").id,
                "description": "مستخدمو مجموعة «المعارض: مجلس الأمناء» في الجهة (لائحة التسويق 2015).",
            })
        role.active = True
        return self.sudo().create({
            "name": "إعدام بضاعة المعارض - اعتماد مجلس الأمناء",
            "reference": reference, "company_id": company.id, "document_type": "exhibition_scrap",
            "apply_to_child_companies": False, "domain": "[]", "sequence": 100,
            "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "approval_mode": "any"})],
        })


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=TRANSFER_TYPE, ondelete=ONDELETE)


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=TRANSFER_TYPE, ondelete=ONDELETE)


class StockLocation(models.Model):
    _inherit = "stock.location"

    nffcd_is_exhibition = fields.Boolean(string="معرض", index=True, copy=False)
    nffcd_pos_config_id = fields.Many2one("pos.config", string="نقطة البيع", copy=False, readonly=True)
    nffcd_analytic_account_id = fields.Many2one(
        "account.analytic.account", string="الحساب التحليلي للمعرض", copy=False,
        help="تُحمَّل عليه مصروفات المعرض (إيجار، كهرباء، أجور...) لحساب صافي ربح المعرض.")


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    nffcd_transfer_approval = fields.Boolean(
        string="يحتاج اعتماد المدير التنفيذي",
        help="التحويلات من هذا النوع لا تُنفَّذ إلا بعد اعتماد المدير التنفيذي (الصلاحيات).")
    nffcd_is_exhibition_scrap = fields.Boolean(
        string="إعدام بضاعة المعارض", copy=False,
        help="إعدام (كهنة) من المعارض: لا يُنفَّذ إلا بعد اعتماد مجلس الأمناء.")


class StockPicking(models.Model):
    _inherit = "stock.picking"

    nffcd_transfer_approval = fields.Boolean(
        related="picking_type_id.nffcd_transfer_approval", store=True, index=True)
    nffcd_transfer_approved = fields.Boolean(string="معتمد للتحويل", copy=False, readonly=True)
    nffcd_is_exhibition_scrap = fields.Boolean(related="picking_type_id.nffcd_is_exhibition_scrap")

    def _nffcd_approver_label(self):
        return "مجلس الأمناء" if self[:1].nffcd_is_exhibition_scrap else "المدير التنفيذي"

    def _nffcd_transfer_governed(self):
        return self.filtered(lambda picking: picking.nffcd_transfer_approval and not picking.nffcd_is_issue)

    def _compute_citadel_authority_requires_approval(self):
        governed = self._nffcd_transfer_governed()
        for picking in governed:
            picking.citadel_authority_requires_approval = not picking.nffcd_transfer_approved
        return super(StockPicking, self - governed)._compute_citadel_authority_requires_approval()

    def _citadel_authority_document_type(self):
        if self._nffcd_transfer_governed():
            return "exhibition_scrap" if self[:1].nffcd_is_exhibition_scrap else "stock_transfer"
        return super()._citadel_authority_document_type()

    def _citadel_authority_matching_policy(self, create=True):
        self.ensure_one()
        if not self._nffcd_transfer_governed():
            return super()._citadel_authority_matching_policy(create=create)
        Policy = self.env["citadel.authority.policy"]
        policy, amount = Policy._citadel_find(
            self._citadel_authority_document_type(), self, self._citadel_authority_amount())
        if not policy and create:
            if self.nffcd_is_exhibition_scrap:
                policy = Policy._nffcd_exh_scrap_default_policy(self.company_id)
            else:
                policy = Policy._nffcd_transfer_default_policy(self.company_id)
            amount = self._citadel_authority_convert_amount(abs(self._citadel_authority_amount()), policy.currency_id)
        return policy, amount

    def _citadel_authority_amount(self):
        self.ensure_one()
        if not self._nffcd_transfer_governed():
            return super()._citadel_authority_amount()
        return sum(
            move.product_id.sudo().standard_price * move.product_uom_qty
            for move in self.move_ids if move.state != "cancel"
        )

    def _citadel_authority_currency(self):
        if self._nffcd_transfer_governed():
            return self.company_id.currency_id
        return super()._citadel_authority_currency()

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        if self._nffcd_transfer_governed():
            values.update({
                "location_id": self.location_id.id,
                "location_dest_id": self.location_dest_id.id,
                "moves": [
                    [move.product_id.id, move.product_uom_qty, move.uom_id.id]
                    for move in self.move_ids.filtered(lambda item: item.state != "cancel").sorted("id")
                ],
            })
        return values

    def action_nffcd_transfer_submit(self):
        """Send an exhibition transfer to the executive director."""
        for picking in self._nffcd_transfer_governed():
            if picking.state != "draft":
                raise UserError(_("التحويل %s ليس مسودة.\n\nالحل: الإرسال للاعتماد يكون للتحويلات الجديدة فقط.",
                                  picking.display_name))
            if not picking.move_ids:
                raise UserError(_("التحويل %s بلا أصناف.\n\nالحل: أضف الأصناف والكميات ثم أرسل للاعتماد.",
                                  picking.display_name))
            if picking.location_id == picking.location_dest_id:
                raise UserError(_("المعرض المرسِل هو نفسه المستلِم في %s.\n\nالحل: اختر معرضاً مستلماً مختلفاً.",
                                  picking.display_name))
            picking._citadel_authority_start(require_policy=True)
        return True

    def _citadel_authority_on_final_approval(self):
        transfers = self._nffcd_transfer_governed().filtered(lambda picking: picking.state == "draft")
        for picking in transfers:
            picking = picking.sudo().with_company(picking.company_id).with_context(
                nffcd_transfer_internal=True, citadel_business_action=True)
            picking.nffcd_transfer_approved = True
            picking.action_confirm()
            picking.action_assign()
            picking._citadel_authority_complete()
            picking.message_post(body=_("اعتمد %s التحويل؛ أصبح جاهزاً للتنفيذ من المعرض المرسِل.",
                                        picking._nffcd_approver_label()))
        others = self - self._nffcd_transfer_governed()
        if others:
            return super(StockPicking, others)._citadel_authority_on_final_approval()
        return True

    def action_confirm(self):
        blocked = self._nffcd_transfer_governed().filtered(
            lambda picking: not picking.nffcd_transfer_approved
            and not self.env.context.get("nffcd_transfer_internal"))
        if blocked:
            raise UserError(_(
                "التحويل %(names)s لم يعتمده %(who)s بعد.\n\nالحل: اضغط «إرسال للاعتماد»؛ يصبح جاهزاً تلقائياً بعد الاعتماد.",
                names=", ".join(blocked.mapped("display_name")), who=blocked._nffcd_approver_label()))
        return super().action_confirm()

    def button_validate(self):
        blocked = self._nffcd_transfer_governed().filtered(lambda picking: not picking.nffcd_transfer_approved)
        if blocked:
            raise UserError(_(
                "لا يُنفَّذ التحويل %(names)s قبل اعتماد %(who)s.\n\nالحل: اضغط «إرسال للاعتماد» وانتظر الاعتماد.",
                names=", ".join(blocked.mapped("display_name")), who=blocked._nffcd_approver_label()))
        return super().button_validate()


class NffcdExhibitionWizard(models.TransientModel):
    _name = "nffcd.exhibition.wizard"
    _description = "إضافة معرض"

    name = fields.Char(string="اسم المعرض", required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)

    def action_create(self):
        self.ensure_one()
        location = self.env["stock.location"]._nffcd_exhibition_create(self.company_id, self.name.strip())
        return {
            "type": "ir.actions.act_window", "res_model": "pos.config", "view_mode": "form",
            "res_id": location.nffcd_pos_config_id.id, "target": "current",
        }


class StockLocationExhibitionSetup(models.Model):
    _inherit = "stock.location"

    # ------------------------------------------------------------------
    # Shared, once per company
    # ------------------------------------------------------------------
    @api.model
    def _nffcd_exh_warehouse(self, company):
        Warehouse = self.env["stock.warehouse"].sudo().with_context(active_test=False)
        warehouse = Warehouse.search([("code", "=", EXH_WAREHOUSE_CODE), ("company_id", "=", company.id)], limit=1)
        if not warehouse:
            last = Warehouse.search([("company_id", "=", company.id)], order="sequence desc", limit=1)
            warehouse = Warehouse.create({
                "name": "المعارض", "code": EXH_WAREHOUSE_CODE, "company_id": company.id,
                "reception_steps": "one_step", "delivery_steps": "ship_only",
                "sequence": (last.sequence or 10) + 10,  # never the default sales warehouse
            })
        elif not warehouse.active:
            warehouse.active = True
        self._nffcd_exh_tidy_warehouse(warehouse)
        return warehouse

    @api.model
    def _nffcd_exh_tidy_warehouse(self, warehouse):
        """Hide what exhibitions never use: manufacturing, repairs, deliveries and the generic POS type.
        Receipts (consignment goods, S3) and internal transfers stay."""
        if "manufacture_to_resupply" in warehouse._fields and warehouse.manufacture_to_resupply:
            warehouse.manufacture_to_resupply = False
        unused = warehouse.pos_type_id | warehouse.out_type_id
        for field in ("manu_type_id", "repair_type_id", "pbm_type_id", "sam_type_id"):
            if field in warehouse._fields:
                unused |= warehouse[field]
        unused.filtered("active").write({"active": False})

    @api.model
    def _nffcd_exh_journal(self, company, code, name, journal_type):
        Journal = self.env["account.journal"].sudo()
        journal = Journal.search([("code", "=", code), ("company_id", "=", company.id)], limit=1)
        return journal or Journal.create({"name": name, "code": code, "type": journal_type, "company_id": company.id})

    @api.model
    def _nffcd_exh_card_method(self, company):
        Method = self.env["pos.payment.method"].sudo()
        method = Method.search([("name", "=", "بطاقة بنكية"), ("company_id", "=", company.id)], limit=1)
        if method:
            return method
        bank = self.env["account.journal"].sudo().search(
            [("type", "=", "bank"), ("company_id", "=", company.id)], order="sequence, id", limit=1)
        if not bank:
            raise UserError(_("لا يوجد دفتر بنك في %s.\n\nالحل: أنشئ دفتر بنك من المحاسبة ← الإعدادات ← الدفاتر ثم أعد إضافة المعرض.",
                              company.name))
        return Method.create({"name": "بطاقة بنكية", "type": "bank", "journal_id": bank.id, "company_id": company.id})

    @api.model
    def _nffcd_exh_between_type(self, warehouse):
        PickingType = self.env["stock.picking.type"].sudo().with_context(active_test=False)
        ptype = PickingType.search([
            ("warehouse_id", "=", warehouse.id), ("code", "=", "internal"), ("nffcd_transfer_approval", "=", True),
            ("nffcd_is_exhibition_scrap", "=", False),
        ], limit=1)
        return ptype or PickingType.create({
            "name": "تحويل بين المعارض", "code": "internal", "sequence_code": "%s/EXT/" % warehouse.code,
            "warehouse_id": warehouse.id, "company_id": warehouse.company_id.id,
            "default_location_src_id": warehouse.lot_stock_id.id,
            "default_location_dest_id": warehouse.lot_stock_id.id,
            "nffcd_transfer_approval": True,
        })

    @api.model
    def _nffcd_exh_scrap_type(self, warehouse):
        """P3a-2 S4 «إعدام بضاعة المعارض»: exhibition → company scrap location, board approval first."""
        PickingType = self.env["stock.picking.type"].sudo().with_context(active_test=False)
        ptype = PickingType.search([("warehouse_id", "=", warehouse.id), ("nffcd_is_exhibition_scrap", "=", True)], limit=1)
        if ptype:
            ptype.active = True
            return ptype
        scrap = warehouse.company_id.scrap_location_id or self.search(
            [("usage", "=", "inventory"), ("company_id", "in", [warehouse.company_id.id, False])], limit=1)
        return PickingType.create({
            "name": "إعدام بضاعة المعارض", "code": "internal", "sequence_code": "%s/SCR/" % warehouse.code,
            "warehouse_id": warehouse.id, "company_id": warehouse.company_id.id,
            "default_location_src_id": warehouse.lot_stock_id.id, "default_location_dest_id": scrap.id,
            "nffcd_transfer_approval": True, "nffcd_is_exhibition_scrap": True,
        })

    @api.model
    def _nffcd_exh_scrap_setup_all(self):
        """Upgrade hook: existing exhibition warehouses get «إعدام بضاعة المعارض»."""
        for warehouse in self.env["stock.warehouse"].sudo().search([("code", "=", EXH_WAREHOUSE_CODE)]):
            self._nffcd_exh_scrap_type(warehouse)
        return True

    @api.model
    def _nffcd_exh_source_warehouse(self, company, exh_warehouse):
        """The store goods come from: the company's default sales warehouse (first by sequence)."""
        return self.env["stock.warehouse"].sudo().search(
            [("company_id", "=", company.id), ("id", "!=", exh_warehouse.id)], order="sequence, id", limit=1)

    # ------------------------------------------------------------------
    # Per exhibition
    # ------------------------------------------------------------------
    @api.model
    def _nffcd_exhibition_create(self, company, name):
        """Create (or complete) one exhibition with its Point of Sale. Idempotent by name."""
        if not name:
            raise UserError(_("اسم المعرض فارغ.\n\nالحل: اكتب اسم المعرض."))
        company = company.sudo()
        env = self.env(context=dict(self.env.context, allowed_company_ids=[company.id]))
        self = self.with_env(env).sudo()
        warehouse = self._nffcd_exh_warehouse(company)
        if company.account_stock_valuation_id:  # «بضاعة الأمانات» (S3): term, category account, Authority policy
            self._nffcd_consignment_setup(company)
        location = self.with_context(active_test=False).search([
            ("location_id", "=", warehouse.lot_stock_id.id), ("name", "=", name), ("company_id", "=", company.id),
        ], limit=1)
        if not location:
            location = self.create({
                "name": name, "usage": "internal", "location_id": warehouse.lot_stock_id.id,
                "company_id": company.id, "nffcd_is_exhibition": True,
            })
        # 1, 2, 3...: the exhibition's position in its company (stable; locations are archived, not deleted)
        index = self.with_context(active_test=False).search(
            [("nffcd_is_exhibition", "=", True), ("company_id", "=", company.id)], order="id").ids.index(location.id) + 1

        # Analytic account (plan «المعارض»)
        if not location.nffcd_analytic_account_id:
            Plan = self.env["account.analytic.plan"].sudo()
            plan = Plan.search([("name", "=", "المعارض")], limit=1) or Plan.create({"name": "المعارض"})
            location.nffcd_analytic_account_id = self.env["account.analytic.account"].sudo().create({
                "name": name, "plan_id": plan.id, "company_id": company.id,
            })

        PickingType = self.env["stock.picking.type"].sudo().with_context(active_test=False)
        self._nffcd_exh_between_type(warehouse)
        self._nffcd_exh_scrap_type(warehouse)
        self.env["sale.order"]._nffcd_exh_instalment_policy(company)
        # «صرف من المخزن إلى المعرض»: plain internal transfer, store → this exhibition
        source = self._nffcd_exh_source_warehouse(company, warehouse)
        if source and not PickingType.search([("default_location_dest_id", "=", location.id), ("code", "=", "internal")], limit=1):
            PickingType.create({
                "name": "صرف من المخزن إلى %s" % name, "code": "internal", "sequence_code": "%s/TR%s/" % (warehouse.code, index),
                "warehouse_id": warehouse.id, "company_id": company.id,
                "default_location_src_id": source.lot_stock_id.id, "default_location_dest_id": location.id,
            })

        if location.nffcd_pos_config_id:
            return location
        customers = self.env.ref("stock.stock_location_customers")
        pos_type = PickingType.search([("default_location_src_id", "=", location.id), ("code", "=", "outgoing")], limit=1)
        if not pos_type:
            pos_type = PickingType.create({
                "name": "مبيعات %s" % name, "code": "outgoing", "sequence_code": "%s/POS%s/" % (warehouse.code, index),
                "warehouse_id": warehouse.id, "company_id": company.id,
                "default_location_src_id": location.id, "default_location_dest_id": customers.id,
            })
        sales_journal = self._nffcd_exh_journal(company, "EXS", "مبيعات المعارض", "sale")
        cash_journal = self._nffcd_exh_journal(company, "EXC%s" % index, "خزينة %s" % name, "cash")
        Method = self.env["pos.payment.method"].sudo()
        cash_method = Method.search([("journal_id", "=", cash_journal.id)], limit=1) or Method.create({
            "name": "نقدي - %s" % name, "type": "cash", "journal_id": cash_journal.id, "company_id": company.id,
        })
        card_method = self._nffcd_exh_card_method(company)
        config = self.env["pos.config"].sudo().create({
            "name": name,
            "company_id": company.id,
            "picking_type_id": pos_type.id,
            "journal_id": sales_journal.id,
            "closing_journal_id": sales_journal.id,
            "payment_method_ids": [Command.set([cash_method.id, card_method.id])],
            "cash_control": True,
        })
        location.nffcd_pos_config_id = config
        return location
