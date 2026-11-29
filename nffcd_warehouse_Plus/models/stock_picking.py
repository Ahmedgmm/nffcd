from odoo import api, fields, models


def _is_stock_manager(env, ignore_sudo=False):
    """ignore_sudo: stored computes run as superuser; judge the real user instead."""
    user = env.user
    if env.is_superuser() and not ignore_sudo:
        return True
    return user._is_superuser() or user.has_group("stock.group_stock_manager") or user.has_group("base.group_system")


class StockPicking(models.Model):
    _inherit = "stock.picking"

    nffcd_lock_locations = fields.Boolean(compute="_compute_nffcd_location_locks")
    nffcd_lock_picking_type = fields.Boolean(compute="_compute_nffcd_location_locks")
    nffcd_allowed_source_location_ids = fields.Many2many(
        "stock.location", compute="_compute_nffcd_allowed_locations")
    nffcd_allowed_dest_location_ids = fields.Many2many(
        "stock.location", compute="_compute_nffcd_allowed_locations")

    @api.depends_context("uid", "default_picking_type_id")
    def _compute_nffcd_location_locks(self):
        lock = not _is_stock_manager(self.env)
        lock_type = lock and bool(self.env.context.get("default_picking_type_id"))
        for picking in self:
            picking.nffcd_lock_locations = lock
            picking.nffcd_lock_picking_type = lock_type

    @api.depends("picking_type_id", "location_id")
    @api.depends_context("uid")
    def _compute_nffcd_allowed_locations(self):
        """Storekeepers pick only real places: the operation's own location on the
        locked side, internal/transit locations they can see on the free side."""
        Location = self.env["stock.location"]
        if _is_stock_manager(self.env):
            self.nffcd_allowed_source_location_ids = Location
            self.nffcd_allowed_dest_location_ids = Location
            return
        movable = Location.search([("usage", "in", ("internal", "transit"))])
        for picking in self:
            ptype = picking.picking_type_id
            source = dest = movable
            if ptype.code in ("internal", "outgoing") and ptype.default_location_src_id:
                source = ptype.default_location_src_id
            if ptype.code == "incoming" and ptype.default_location_dest_id:
                dest = ptype.default_location_dest_id
            if ptype.code == "internal":
                dest = movable - picking.location_id
            picking.nffcd_allowed_source_location_ids = source
            picking.nffcd_allowed_dest_location_ids = dest

    def _compute_location_dest_id(self):
        """New internal transfer on screen (no id yet): Odoo pre-fills «إلى» = «من», which a
        storekeeper cannot keep. Leave it empty so the only choice is a real one."""
        super()._compute_location_dest_id()
        if _is_stock_manager(self.env, ignore_sudo=True):
            return
        for picking in self:
            ptype = picking.picking_type_id
            if (not picking._origin and ptype.code == "internal"
                    and picking.location_dest_id == ptype.default_location_src_id):
                picking.location_dest_id = False
