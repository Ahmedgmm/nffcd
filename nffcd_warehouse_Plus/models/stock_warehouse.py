from odoo import api, fields, models

from .res_users import _invalidate_access


class StockWarehouse(models.Model):
    _inherit = "stock.warehouse"

    nffcd_allowed_user_ids = fields.Many2many(
        "res.users", "nffcd_user_allowed_warehouse_rel", "warehouse_id", "user_id",
        string="المستخدمون المسموح لهم",
    )

    @api.model_create_multi
    def create(self, vals_list):
        warehouses = super().create(vals_list)
        _invalidate_access(self.env)
        return warehouses

    def write(self, vals):
        result = super().write(vals)
        if {"citadel_receipt_manager_id", "nffcd_allowed_user_ids"} & set(vals):
            _invalidate_access(self.env)
        return result
