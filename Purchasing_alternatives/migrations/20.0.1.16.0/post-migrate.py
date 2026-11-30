from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Approved vendors: approve every existing vendor once, so current purchasing never stops."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["res.partner"]._nffcd_vendor_approve_existing()
