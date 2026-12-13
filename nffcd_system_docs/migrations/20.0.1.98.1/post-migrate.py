from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Glossary now also for warehouse users («المخازن» terms): re-apply section visibility."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["nffcd.doc.article"]._nffcd_apply_section_groups()
