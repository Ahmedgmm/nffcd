"""«مقايسة تصنيع» as an Authority document type (per-company policies in the authority matrix).

Kept here so citadel_authority does not depend on manufacturing.
"""
from odoo import api, fields, models

ESTIMATE_TYPE = [("mfg_estimate", "مقايسة تصنيع")]


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=ESTIMATE_TYPE, ondelete={"mfg_estimate": "cascade"})

    @api.depends("document_type")
    def _compute_res_model(self):
        super()._compute_res_model()
        for policy in self.filtered(lambda p: p.document_type == "mfg_estimate"):
            policy.res_model = "mrp.bom"


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=ESTIMATE_TYPE, ondelete={"mfg_estimate": "cascade"})


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=ESTIMATE_TYPE, ondelete={"mfg_estimate": "set default"})
