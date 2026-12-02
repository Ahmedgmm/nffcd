"""P4a-2 B4: give every programme its analytic account and back-fill existing programme entries."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Programme = env["nffcd.funding.programme"].with_context(active_test=False)
    Programme.search([("is_copy", "=", False)])._nffcd_ensure_analytic()
    Programme.search([("is_copy", "=", True)])._nffcd_ensure_analytic()
    contracts = env["nffcd.funding.contract"].with_context(active_test=False).search(
        ["|", ("programme_id", "!=", False), ("terms_id", "!=", False)])
    contracts._nffcd_stamp_programme_analytic()
