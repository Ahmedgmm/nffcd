from odoo import fields, models
from odoo.exceptions import UserError


class HrWorkEntryType(models.Model):
    _inherit = "hr.work.entry.type"

    nffcd_is_mission = fields.Boolean("مأمورية", help="نوع وقت للمأموريات: لا يُخصم من الرصيد ويُحسب وقت عمل.")


class HrLeave(models.Model):
    _inherit = "hr.leave"

    nffcd_is_mission = fields.Boolean(related="work_entry_type_id.nffcd_is_mission")
    nffcd_mission_place = fields.Char("الجهة", help="الجهة اللي رايح لها في المأمورية.")
    nffcd_expense_ids = fields.One2many("hr.expense", "nffcd_mission_id", string="مصروفات المأمورية")
    nffcd_expense_count = fields.Integer(compute="_compute_nffcd_expense_count")

    def _compute_nffcd_expense_count(self):
        for leave in self:
            leave.nffcd_expense_count = len(leave.sudo().nffcd_expense_ids)

    def action_nffcd_mission_expense(self):
        self.ensure_one()
        if not self.nffcd_is_mission:
            raise UserError("المشكلة: الطلب ده مش مأمورية.\nالحل: المصروفات بتتسجل للمأموريات بس.")
        product = self.env.ref("nffcd_hr.product_mission_expense", raise_if_not_found=False)
        return {
            "type": "ir.actions.act_window",
            "name": "مصروفات المأمورية",
            "res_model": "hr.expense",
            "view_mode": "list,form",
            "domain": [("nffcd_mission_id", "=", self.id)],
            "context": {
                "default_nffcd_mission_id": self.id,
                "default_employee_id": self.employee_id.id,
                "default_product_id": product.id if product else False,
                "default_name": "مأمورية: %s" % (self.nffcd_mission_place or self.name or ""),
                "default_date": self.request_date_from,
            },
        }


class HrExpense(models.Model):
    _inherit = "hr.expense"

    nffcd_mission_id = fields.Many2one(
        "hr.leave", string="المأمورية", index="btree_not_null",
        domain="[('employee_id', '=', employee_id), ('nffcd_is_mission', '=', True)]")
