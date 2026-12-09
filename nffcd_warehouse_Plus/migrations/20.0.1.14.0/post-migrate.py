from odoo import SUPERUSER_ID, api

from odoo.addons.citadel_authority.models.committee_migration import migrate_warehouse_committees


def migrate(cr, version):
    """Count chairs and the coding role move into count / coding committees."""
    migrate_warehouse_committees(api.Environment(cr, SUPERUSER_ID, {}))
