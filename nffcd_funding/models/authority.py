"""Authority document types for funding contracts and reschedules."""

from odoo import api, fields, models

from odoo.addons.citadel_authority.models import policy as authority_policy

FUNDING_TYPES = [
    ("funding_contract", "عقد تمويل جمعية"),
    ("funding_reschedule", "إعادة جدولة تمويل"),
    ("funding_request", "قرار لجنة طلب تمويل"),
    ("funding_early", "سداد معجل لتمويل"),
    ("funding_settlement", "تسوية مديونية تمويل"),
    ("funding_writeoff", "إعدام دين تمويل"),
    ("funding_grant", "منحة جمعية ملتزمة"),
    ("funding_withdraw", "سحب أموال غير مستغلة من جمعية"),
]
authority_policy.DOCUMENT_MODELS["funding_contract"] = "nffcd.funding.contract"
authority_policy.DOCUMENT_MODELS["funding_reschedule"] = "nffcd.funding.reschedule"
authority_policy.DOCUMENT_MODELS["funding_request"] = "nffcd.funding.request"
authority_policy.DOCUMENT_MODELS["funding_early"] = "nffcd.funding.early.repayment"
authority_policy.DOCUMENT_MODELS["funding_settlement"] = "nffcd.funding.bad.debt"
authority_policy.DOCUMENT_MODELS["funding_writeoff"] = "nffcd.funding.bad.debt"
authority_policy.DOCUMENT_MODELS["funding_grant"] = "nffcd.funding.grant"
authority_policy.DOCUMENT_MODELS["funding_withdraw"] = "nffcd.funding.grant.move"
ONDELETE = {code: "cascade" for code, _label in FUNDING_TYPES}

DEFAULT_POLICIES = {
    "funding_contract": ("FUNDING_%s", "عقد تمويل جمعية - اعتماد مدير التمويل"),
    "funding_reschedule": ("FUNDING_RESCH_%s", "إعادة جدولة تمويل - اعتماد مدير التمويل"),
    "funding_request": ("FUNDING_REQ_%s", "قرار لجنة طلب تمويل - اعتماد مدير التمويل"),
    "funding_early": ("FUNDING_EARLY_%s", "سداد معجل - مدير التمويل ثم المدير التنفيذي"),
    "funding_settlement": ("FUNDING_SETTLE_%s", "تسوية مديونية - مدير التمويل ثم اللجنة العليا"),
    "funding_writeoff": ("FUNDING_WRITEOFF_%s", "إعدام دين - مدير التمويل ثم اللجنة العليا ثم مجلس الأمناء"),
    "funding_grant": ("FUNDING_GRANT_%s", "منحة جمعية - مدير التمويل ثم اللجنة العليا"),
    "funding_withdraw": ("FUNDING_WITHDRAW_%s", "سحب أموال غير مستغلة - مدير التمويل ثم اللجنة العليا"),
}

# (role code, role name, group xml id) — default steps, in order. Default = funding manager only.
MANAGER_STEP = ("FUNDING_MANAGER", "مدير التمويل", "nffcd_funding.group_funding_manager")
COMMITTEE_STEP = ("FUNDING_COMMITTEE", "اللجنة العليا لبرامج التمويل", "nffcd_funding.group_funding_committee")
BOARD_STEP = ("FUNDING_BOARD", "مجلس الأمناء", "nffcd_funding.group_funding_board")
DEFAULT_STEPS = {
    "funding_early": [MANAGER_STEP, ("FUNDING_EXECUTIVE", "المدير التنفيذي", "nffcd_funding.group_funding_executive")],
    "funding_settlement": [MANAGER_STEP, COMMITTEE_STEP],
    "funding_writeoff": [MANAGER_STEP, COMMITTEE_STEP, BOARD_STEP],
    "funding_grant": [MANAGER_STEP, COMMITTEE_STEP],
    "funding_withdraw": [MANAGER_STEP, COMMITTEE_STEP],
}


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=FUNDING_TYPES, ondelete=ONDELETE)

    @api.model
    def _nffcd_funding_default_policy(self, document_type, company):
        """Create once per company: «مدير التمويل» (early repayment: then «المدير التنفيذي»).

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
        steps = []
        for sequence, (code, role_name, group_xmlid) in enumerate(DEFAULT_STEPS.get(document_type, [MANAGER_STEP]), 1):
            role = Role.search([("code", "=", code), ("company_id", "=", company.id)], limit=1)
            if not role:
                role = Role.create({
                    "name": role_name,
                    "code": code,
                    "company_id": company.id,
                    "resolver": "group",
                    "group_id": self.env.ref(group_xmlid).id,
                    "description": "مستخدمو مجموعة «%s» في الجهة." % role_name,
                })
            elif not role.active:
                role.active = True
            steps.append((0, 0, {"sequence": sequence * 10, "role_id": role.id, "approval_mode": "any"}))
        return self.sudo().create({
            "name": name,
            "reference": reference % company.id,
            "company_id": company.id,
            "document_type": document_type,
            "apply_to_child_companies": False,
            "domain": "[]",
            "sequence": 100,
            "step_ids": steps,
        })


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=FUNDING_TYPES, ondelete=ONDELETE)


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=FUNDING_TYPES, ondelete=ONDELETE)
