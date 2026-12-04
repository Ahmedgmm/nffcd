"""Authority document type for the legal termination decision «قرار فسخ»."""

from odoo import api, fields, models

from odoo.addons.citadel_authority.models import policy as authority_policy

LEGAL_TYPES = [("legal_termination", "قرار فسخ / إنهاء تعاقد"), ("legal_opinion", "رأي قانوني ملزم")]
authority_policy.DOCUMENT_MODELS["legal_termination"] = "nffcd.legal.violation"
authority_policy.DOCUMENT_MODELS["legal_opinion"] = "nffcd.legal.opinion"
ONDELETE = {code: "cascade" for code, _label in LEGAL_TYPES}

# (role code, role name, group xml id) — default steps, in order.
DEFAULT_STEPS = [
    ("LEGAL_MANAGER", "مدير الشئون القانونية", "nffcd_legal.group_legal_manager"),
    ("LEGAL_EXECUTIVE", "المدير التنفيذي", "nffcd_legal.group_legal_executive"),
]


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=LEGAL_TYPES, ondelete=ONDELETE)

    @api.model
    def _nffcd_legal_default_policy(self, company, document_type="legal_termination"):
        """Create once per company: مدير الشئون القانونية → المدير التنفيذي (opinion: legal manager only).

        An existing active policy is never overwritten; an archived default one is reactivated.
        """
        company = company.sudo()
        opinion = document_type == "legal_opinion"
        reference = ("LEGAL_OPINION_%s" if opinion else "LEGAL_TERM_%s") % company.id
        exists = self.sudo().search([
            ("document_type", "=", document_type), ("company_id", "=", company.id),
        ], limit=1)
        if exists:
            return exists
        archived = self.sudo().with_context(active_test=False).search([
            ("reference", "=", reference), ("company_id", "=", company.id),
            ("document_type", "=", document_type),
        ], limit=1)
        if archived:
            archived.active = True
            return archived
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        steps = []
        for sequence, (code, name, group_xmlid) in enumerate(DEFAULT_STEPS[:1] if opinion else DEFAULT_STEPS, start=1):
            role = Role.search([("code", "=", code), ("company_id", "=", company.id)], limit=1)
            if not role:
                role = Role.create({
                    "name": name,
                    "code": code,
                    "company_id": company.id,
                    "resolver": "group",
                    "group_id": self.env.ref(group_xmlid).id,
                    "description": "مستخدمو مجموعة «%s» في الجهة." % name,
                })
            elif not role.active:
                role.active = True
            steps.append((0, 0, {"sequence": sequence * 10, "role_id": role.id, "approval_mode": "any"}))
        return self.sudo().create({
            "name": ("رأي قانوني ملزم - مدير الشئون القانونية" if opinion
                     else "قرار فسخ - مدير الشئون القانونية ثم المدير التنفيذي"),
            "reference": reference,
            "company_id": company.id,
            "document_type": document_type,
            "apply_to_child_companies": False,
            "domain": "[]",
            "sequence": 100,
            "step_ids": steps,
        })


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=LEGAL_TYPES, ondelete=ONDELETE)


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=LEGAL_TYPES, ondelete=ONDELETE)
