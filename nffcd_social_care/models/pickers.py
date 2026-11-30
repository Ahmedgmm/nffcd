"""Let Social Care staff pick any subsidiary company / internal user on the institution form.

The central department supervises institutions whose companies are usually not
active in its company switcher; without this the dropdowns show «لا توجد سجلات».
Only the name search is widened (context flag + officer group); records stay
protected by the normal rules (display names are read with sudo by the web client).
"""

from odoo import api, models

FLAG = "nffcd_care_pick_any"


def _widen(records):
    env = records.env
    if env.context.get(FLAG) and env.user.has_group("nffcd_social_care.group_care_officer"):
        return records.sudo()
    return records


class ResCompany(models.Model):
    _inherit = "res.company"

    @api.model
    @api.readonly
    def web_name_search(self, name, specification, domain=None, operator="ilike", limit=100):
        return super(ResCompany, _widen(self)).web_name_search(
            name, specification, domain=domain, operator=operator, limit=limit)


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    @api.readonly
    def web_name_search(self, name, specification, domain=None, operator="ilike", limit=100):
        widened = _widen(self)
        if widened is not self:
            domain = list(domain or []) + [("share", "=", False)]
        return super(ResUsers, widened).web_name_search(
            name, specification, domain=domain, operator=operator, limit=limit)
