from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    """Create the shared institutional-support accounts 112401 / 533201 / 456001."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['res.company']._nffcd_support_ensure_accounts()
