"""«مقايسة تصنيع» as an Authority document type (per-company policies in the authority matrix).

Kept here so citadel_authority does not depend on manufacturing.
"""
from odoo import api, fields, models

ESTIMATE_TYPE = [("mfg_estimate", "مقايسة تصنيع"), ("mfg_quality", "فحص جودة أمر تشغيل"), ("eng_project", "مشروع هندسي")]
MODELS = {"mfg_estimate": "mrp.bom", "mfg_quality": "mrp.production", "eng_project": "project.project"}


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=ESTIMATE_TYPE, ondelete={"mfg_estimate": "cascade", "mfg_quality": "cascade", "eng_project": "cascade"})

    @api.depends("document_type")
    def _compute_res_model(self):
        super()._compute_res_model()
        for policy in self.filtered(lambda p: p.document_type in MODELS):
            policy.res_model = MODELS[policy.document_type]


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=ESTIMATE_TYPE, ondelete={"mfg_estimate": "cascade", "mfg_quality": "cascade", "eng_project": "cascade"})


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=ESTIMATE_TYPE, ondelete={"mfg_estimate": "set default", "mfg_quality": "set default", "eng_project": "set default"})
