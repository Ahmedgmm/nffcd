from odoo import SUPERUSER_ID, api

from odoo.addons.citadel_authority.models.committee_migration import migrate_alternatives_committees


def migrate(cr, version):
    """Comparison members and chairman move into award («البت») committees."""
    migrate_alternatives_committees(api.Environment(cr, SUPERUSER_ID, {}))
