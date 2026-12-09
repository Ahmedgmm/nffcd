from odoo import SUPERUSER_ID, api

from odoo.addons.citadel_authority.models.committee_migration import migrate_eng_committees


def migrate(cr, version):
    """Engineering project receipt members move into eng-receipt committees."""
    migrate_eng_committees(api.Environment(cr, SUPERUSER_ID, {}))
