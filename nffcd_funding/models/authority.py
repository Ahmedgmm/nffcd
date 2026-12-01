"""Authority document types for funding contracts and reschedules."""

from odoo import api, fields, models

from odoo.addons.citadel_authority.models import policy as authority_policy

FUNDING_TYPES = [
    ("funding_contract", "عقد تمويل جمعية"),
    ("funding_reschedule", "إعادة جدولة تمويل"),
    ("funding_request", "قرار لجنة طلب تمويل"),
]
authority_policy.DOCUMENT_MODELS["funding_contract"] = "nffcd.funding.contract"
authority_policy.DOCUMENT_MODELS["funding_reschedule"] = "nffcd.funding.reschedule"
authority_policy.DOCUMENT_MODELS["funding_request"] = "nffcd.funding.request"
ONDELETE = {code: "cascade" for code, _label in FUNDING_TYPES}

DEFAULT_POLICIES = {
    "funding_contract": ("FUNDING_%s", "عقد تمويل جمعية - اعتماد مدير التمويل"),
    "funding_reschedule": ("FUNDING_RESCH_%s", "إعادة جدولة تمويل - اعتماد مدير التمويل"),
    "funding_request": ("FUNDING_REQ_%s", "قرار لجنة طلب تمويل - اعتماد مدير التمويل"),
}


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=FUNDING_TYPES, ondelete=ONDELETE)

    @api.model
    def _nffcd_funding_default_policy(self, document_type, company):
        """Create once per company: one step = users of the group «مدير التمويل».

        The Authority manager may later add steps (e.g. the general manager) or
        replace it; an existing active or archived policy is never overwritten.
        """
        company = company.sudo()
        reference, name = DEFAULT_POLICIES[document_type]
        exists = self.sudo().search([
            ("document_type", "=", document_type), ("company_id", "=", company.id),
        ], limit=1)
        if exists:
            return exists
        archived = self.sudo().with_context(active_test=False).search([
            ("reference", "=", reference % company.id), ("company_id", "=", company.id),
            ("document_type", "=", document_type),
        ], limit=1)
        if archived:
            archived.active = True
            return archived
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = Role.search([("code", "=", "FUNDING_MANAGER"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = Role.create({
                "name": "مدير التمويل",
                "code": "FUNDING_MANAGER",
                "company_id": company.id,
                "resolver": "group",
                "group_id": self.env.ref("nffcd_funding.group_funding_manager").id,
                "description": "مستخدمو مجموعة «مدير التمويل» في الجهة.",
            })
        elif not role.active:
            role.active = True
        return self.sudo().create({
            "name": name,
            "reference": reference % company.id,
            "company_id": company.id,
            "document_type": document_type,
            "apply_to_child_companies": False,
            "domain": "[]",
            "sequence": 100,
            "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "approval_mode": "any"})],
        })


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=FUNDING_TYPES, ondelete=ONDELETE)


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=FUNDING_TYPES, ondelete=ONDELETE)
