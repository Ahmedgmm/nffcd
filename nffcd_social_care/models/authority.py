"""Authority document type for the accreditation of a care institution."""

from odoo import api, fields, models

from odoo.addons.citadel_authority.models import policy as authority_policy

CARE_TYPES = [("care_accreditation", "اعتماد مؤسسة رعاية")]
authority_policy.DOCUMENT_MODELS["care_accreditation"] = "nffcd.care.institution"
ONDELETE = {code: "cascade" for code, _label in CARE_TYPES}


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=CARE_TYPES, ondelete=ONDELETE)

    @api.model
    def _nffcd_care_default_policy(self, company):
        """Create once per company: one step = users of «مدير الرعاية الاجتماعية».

        Never overwrites an existing policy; an archived default one is reactivated.
        """
        company = company.sudo()
        exists = self.sudo().search([
            ("document_type", "=", "care_accreditation"), ("company_id", "=", company.id),
        ], limit=1)
        if exists:
            return exists
        reference = "CARE_ACCR_%s" % company.id
        archived = self.sudo().with_context(active_test=False).search([
            ("reference", "=", reference), ("company_id", "=", company.id),
            ("document_type", "=", "care_accreditation"),
        ], limit=1)
        if archived:
            archived.active = True
            return archived
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = Role.search([("code", "=", "SOCIAL_CARE_MANAGER"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = Role.create({
                "name": "مدير الرعاية الاجتماعية",
                "code": "SOCIAL_CARE_MANAGER",
                "company_id": company.id,
                "resolver": "group",
                "group_id": self.env.ref("nffcd_social_care.group_care_manager").id,
                "description": "مستخدمو مجموعة «مدير الرعاية الاجتماعية» في الجهة.",
            })
        elif not role.active:
            role.active = True
        return self.sudo().create({
            "name": "اعتماد مؤسسة رعاية - مدير الرعاية الاجتماعية",
            "reference": reference,
            "company_id": company.id,
            "document_type": "care_accreditation",
            "apply_to_child_companies": False,
            "domain": "[]",
            "sequence": 100,
            "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "approval_mode": "any"})],
        })


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=CARE_TYPES, ondelete=ONDELETE)


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=CARE_TYPES, ondelete=ONDELETE)
