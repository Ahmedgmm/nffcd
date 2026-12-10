from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Show each guide section only to users who can open its app."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["nffcd.doc.article"]._nffcd_apply_section_groups()
