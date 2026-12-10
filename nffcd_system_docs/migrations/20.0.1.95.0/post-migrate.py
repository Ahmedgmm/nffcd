from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Role pages moved into app sections: clear their own visibility, re-apply sections."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["nffcd.doc.article"]._nffcd_apply_section_groups()
