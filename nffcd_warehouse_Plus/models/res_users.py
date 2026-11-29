from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

RESTRICTED_GROUP = "nffcd_warehouse_Plus.group_warehouse_restricted"


def _invalidate_access(env):
    """Access domains read the user's warehouses: drop the cached domains."""
    env.transaction.invalidate_access_cache()
    env.transaction.invalidate_ormcache()


class ResUsers(models.Model):
    _inherit = "res.users"

    nffcd_allowed_warehouse_ids = fields.Many2many(
        "stock.warehouse", "nffcd_user_allowed_warehouse_rel", "user_id", "warehouse_id",
        string="المخازن المسموح بها",
        help="تطبق فقط على المستخدمين في مجموعة «مقيد بمخازنه». مسؤول المخزن يرى مخزنه تلقائيا.",
    )
    nffcd_managed_warehouse_ids = fields.One2many(
        "stock.warehouse", "citadel_receipt_manager_id", string="المخازن التي يديرها",
    )
    nffcd_effective_warehouse_ids = fields.Many2many(
        "stock.warehouse", string="المخازن الفعلية",
        compute="_compute_nffcd_effective_warehouse_ids", compute_sudo=True,
    )
    nffcd_warehouse_restricted = fields.Boolean(
        string="مقيد بمخازنه", compute="_compute_nffcd_effective_warehouse_ids", compute_sudo=True,
    )

    @api.depends("nffcd_allowed_warehouse_ids", "nffcd_managed_warehouse_ids", "group_ids")
    def _compute_nffcd_effective_warehouse_ids(self):
        group = self.env.ref(RESTRICTED_GROUP, raise_if_not_found=False)
        for user in self:
            user.nffcd_effective_warehouse_ids = user.nffcd_allowed_warehouse_ids | user.nffcd_managed_warehouse_ids
            user.nffcd_warehouse_restricted = bool(group) and group.id in user._get_group_ids()

    @api.constrains("nffcd_allowed_warehouse_ids", "group_ids")
    def _check_nffcd_default_warehouse(self):
        if "property_warehouse_id" not in self._fields:
            return
        for user in self.sudo():
            default = user.property_warehouse_id
            if user.nffcd_warehouse_restricted and default and default not in user.nffcd_effective_warehouse_ids:
                raise ValidationError(_(
                    "المخزن الافتراضي «%(wh)s» للمستخدم «%(user)s» ليس من مخازنه المسموح بها.\n"
                    "الحل: أضف المخزن إلى «المخازن المسموح بها» أو غيّر المخزن الافتراضي.",
                    wh=default.display_name, user=user.display_name,
                ))

    @api.model_create_multi
    def create(self, vals_list):
        users = super().create(vals_list)
        _invalidate_access(self.env)
        return users

    def write(self, vals):
        result = super().write(vals)
        if {"nffcd_allowed_warehouse_ids", "property_warehouse_id"} & set(vals):
            _invalidate_access(self.env)
            if "property_warehouse_id" in vals:
                self._check_nffcd_default_warehouse()
        return result
