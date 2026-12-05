"""Ahmed 2026-12-05: switch every existing «Periodic» product category to «Perpetual» (once),
so waste/production/consumption/adjustment moves post at once. No revaluation."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["res.company"].search([])._nffcd_waste_switch_perpetual()
