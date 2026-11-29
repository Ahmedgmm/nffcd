from odoo import api, fields, models
from odoo.fields import Domain


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    nffcd_in_my_overview = fields.Boolean(
        string="في نظرة عامة المخزون", compute="_compute_nffcd_in_my_overview",
        search="_search_nffcd_in_my_overview",
    )

    def _nffcd_overview_domain(self):
        """Restricted users see only their own warehouses' cards (record rules
        still let them reach operations without a warehouse when needed)."""
        user = self.env.user
        if not user.nffcd_warehouse_restricted:
            return Domain.TRUE
        return Domain("warehouse_id", "in", user.nffcd_effective_warehouse_ids.ids)

    @api.depends_context("uid")
    def _compute_nffcd_in_my_overview(self):
        visible = self.filtered_domain(self._nffcd_overview_domain())
        for ptype in self:
            ptype.nffcd_in_my_overview = ptype in visible

    def _search_nffcd_in_my_overview(self, operator, value):
        if operator not in ("in", "not in"):
            return NotImplemented
        domain = self._nffcd_overview_domain()
        return domain if (True in value) == (operator == "in") else ~domain
