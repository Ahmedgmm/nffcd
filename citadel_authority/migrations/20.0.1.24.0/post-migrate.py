from odoo import SUPERUSER_ID, api

from odoo.addons.citadel_authority.models.committee_migration import migrate_authority_committees


def migrate(cr, version):
    """Move pricing committees, PO and receipt committee members into the committee engine."""
    migrate_authority_committees(api.Environment(cr, SUPERUSER_ID, {}))
