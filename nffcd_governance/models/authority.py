"""Authority document types: executive memo «مذكرة عرض» (ED decision) and policy «سياسة / لائحة» (ED step before the board)."""

from odoo import api, fields, models

from odoo.addons.citadel_authority.models import policy as authority_policy

GOV_TYPES = [("gov_memo", "مذكرة عرض"), ("gov_policy", "سياسة / لائحة")]
authority_policy.DOCUMENT_MODELS["gov_memo"] = "nffcd.gov.memo"
authority_policy.DOCUMENT_MODELS["gov_policy"] = "nffcd.gov.policy"
ONDELETE = {code: "cascade" for code, _label in GOV_TYPES}

# (role code, role name, group xml id) — default steps, in order.
DEFAULT_STEPS = [
    ("GOV_OFFICE", "المكتب الفني", "nffcd_governance.group_gov_office"),
    ("GOV_EXECUTIVE", "المدير التنفيذي", "nffcd_governance.group_gov_executive"),
]
POLICY_STEPS = DEFAULT_STEPS[1:]


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=GOV_TYPES, ondelete=ONDELETE)

    @api.model
    def _nffcd_gov_memo_default_policy(self, company):
        """Create once per company: المكتب الفني → المدير التنفيذي (changeable in Authority)."""
        return self._nffcd_gov_default_policy(company, "gov_memo", "GOV_MEMO_%s", DEFAULT_STEPS,
                                              "مذكرة عرض - المكتب الفني ثم المدير التنفيذي")

    @api.model
    def _nffcd_gov_memo_add_manager_step(self, company):
        """G6 step 1 (config): «مدير الإدارة» (the requester's direct manager) approves before the office.
        Idempotent; changeable / removable later in Authority like any step."""
        policy = self._nffcd_gov_memo_default_policy(company)
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = Role.search([("code", "=", "GOV_DEPT_MANAGER"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = Role.create({"name": "مدير الإدارة", "code": "GOV_DEPT_MANAGER", "company_id": company.id,
                                "resolver": "manager",
                                "description": "المدير المباشر لمقدم المذكرة: يوافق قبل ما تروح للمكتب الفني."})
        role.active = True
        if role not in policy.step_ids.role_id:
            first = min(policy.step_ids.mapped("sequence") or [10])
            policy.sudo().write({"step_ids": [(0, 0, {"sequence": first - 5, "role_id": role.id,
                                                      "approval_mode": "any"})]})
        return policy

    @api.model
    def _nffcd_gov_policy_default_policy(self, company):
        """Create once per company: المدير التنفيذي (then the board vote, outside Authority)."""
        return self._nffcd_gov_default_policy(company, "gov_policy", "GOV_POLICY_%s", POLICY_STEPS,
                                              "سياسة / لائحة - المدير التنفيذي ثم المجلس")

    @api.model
    def _nffcd_gov_default_policy(self, company, document_type, reference, step_defs, name):
        """An existing active policy is never overwritten; an archived default one is reactivated."""
        company = company.sudo()
        reference = reference % company.id
        exists = self.sudo().search([("document_type", "=", document_type), ("company_id", "=", company.id)],
                                    limit=1)
        if exists:
            return exists
        archived = self.sudo().with_context(active_test=False).search([
            ("reference", "=", reference), ("company_id", "=", company.id), ("document_type", "=", document_type),
        ], limit=1)
        if archived:
            archived.active = True
            return archived
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        steps = []
        for sequence, (code, role_name, group_xmlid) in enumerate(step_defs, start=1):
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

    document_type = fields.Selection(selection_add=GOV_TYPES, ondelete=ONDELETE)

    def _citadel_advance(self):
        res = super()._citadel_advance()
        if self.document_type == "gov_memo" and self.state == "pending":
            memo = self._citadel_document()
            if memo:
                memo.sudo()._nffcd_gov_memo_advanced()
        return res

    def _citadel_reject(self, reason):
        res = super()._citadel_reject(reason)
        for request in self.filtered(lambda r: r.document_type == "gov_memo" and r.state == "rejected"):
            memo = request._citadel_document()
            if memo:
                memo.sudo()._nffcd_gov_memo_rejected(reason)
        for request in self.filtered(lambda r: r.document_type == "gov_policy" and r.state == "rejected"):
            policy = request._citadel_document()
            if policy:
                policy.sudo()._nffcd_gov_policy_rejected(reason)
        return res


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=GOV_TYPES, ondelete=ONDELETE)
