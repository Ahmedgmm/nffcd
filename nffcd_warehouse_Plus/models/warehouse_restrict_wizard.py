from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

from .res_users import RESTRICTED_GROUP, _invalidate_access


class NffcdWarehouseRestrictWizard(models.TransientModel):
    """One step: pick the warehouse(s), press «تطبيق». Groups, allowed warehouses
    and the default warehouse are set for the user automatically."""

    _name = "nffcd.warehouse.restrict.wizard"
    _description = "قصر المستخدم على مخازن"

    user_id = fields.Many2one("res.users", string="المستخدم", required=True, readonly=True)
    warehouse_ids = fields.Many2many(
        "stock.warehouse", string="المخازن", required=True,
        default=lambda self: self._default_warehouses(),
    )
    show_cost = fields.Boolean(string="إظهار التكلفة", default=lambda self: self._default_user().nffcd_show_cost)
    picking_type_ids = fields.Many2many(
        "stock.picking.type", string="العمليات اللي هتظهر له", compute="_compute_picking_type_ids",
    )

    def _default_user(self):
        return self.env["res.users"].browse(self.env.context.get("default_user_id")).exists()

    def _default_warehouses(self):
        user = self._default_user().sudo()
        return user.nffcd_allowed_warehouse_ids | user.nffcd_managed_warehouse_ids

    @api.depends("warehouse_ids")
    def _compute_picking_type_ids(self):
        for wizard in self:
            wizard.picking_type_ids = self.env["stock.picking.type"].search([
                ("warehouse_id", "in", wizard.warehouse_ids.ids),
            ])

    def action_apply(self):
        self.ensure_one()
        self.user_id._nffcd_check_stock_manager()
        if not self.warehouse_ids:
            raise UserError(_("اختار مخزن واحد على الأقل."))
        user = self.user_id.sudo()
        if self.warehouse_ids.company_id - user.company_ids:
            raise UserError(_("المستخدم مش مسموح له بشركة أحد المخازن المختارة. ضيف الشركة له الأول."))
        groups = [Command.link(self.env.ref(RESTRICTED_GROUP).id)]
        if not user.has_group("stock.group_stock_user"):
            groups.append(Command.link(self.env.ref("stock.group_stock_user").id))
        # Default warehouse first, so the "default must be allowed" check passes.
        allowed = self.warehouse_ids | user.nffcd_managed_warehouse_ids
        if "property_warehouse_id" in user._fields and user.property_warehouse_id not in allowed:
            user.write({"nffcd_allowed_warehouse_ids": [Command.set(self.warehouse_ids.ids)]})
            user.property_warehouse_id = self.warehouse_ids[:1]
        user.write({
            "group_ids": groups,
            "nffcd_allowed_warehouse_ids": [Command.set(self.warehouse_ids.ids)],
            "nffcd_show_cost": self.show_cost,
        })
        _invalidate_access(self.env)
        return {"type": "ir.actions.act_window_close"}
