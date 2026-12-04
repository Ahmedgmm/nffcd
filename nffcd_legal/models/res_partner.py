"""Association due diligence «الفحص القانوني» and legal risk «المخاطر القانونية» on partners.

Read-only reuse of Funding data (documents, eligibility, default) + legal files, and
one «اعتماد قانوني» tick. Risk = open cases claims + open violation claims/arrears,
levelled by company thresholds (default 500k high / 100k medium).
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .legal_case import OPEN_STATES as CASE_OPEN
from .legal_violation import OPEN_STATES as VIOLATION_OPEN

RISK = [("high", "عالي"), ("medium", "متوسط"), ("low", "منخفض")]


class ResPartner(models.Model):
    _inherit = "res.partner"

    nffcd_legal_approved = fields.Boolean(string="اعتماد قانوني", readonly=True, copy=False, tracking=True)
    nffcd_legal_approved_date = fields.Date(string="تاريخ الاعتماد القانوني", readonly=True, copy=False)
    nffcd_legal_approved_by_id = fields.Many2one("res.users", string="اعتمد بواسطة", readonly=True, copy=False)
    nffcd_legal_review_note = fields.Text(string="ملاحظات الفحص القانوني", copy=False)
    nffcd_legal_case_ids = fields.One2many("nffcd.legal.case", "partner_id", string="القضايا")
    nffcd_legal_violation_ids = fields.One2many("nffcd.legal.violation", "partner_id", string="المخالفات")
    nffcd_legal_issues = fields.Char(string="ملاحظات الالتزام", compute="_compute_nffcd_legal")
    nffcd_legal_compliant = fields.Boolean(string="ملتزمة", compute="_compute_nffcd_legal",
                                           search="_search_nffcd_legal_compliant")
    nffcd_legal_open_cases = fields.Integer(string="قضايا مفتوحة", compute="_compute_nffcd_legal")
    nffcd_legal_open_violations = fields.Integer(string="مخالفات مفتوحة", compute="_compute_nffcd_legal")
    nffcd_legal_exposure = fields.Monetary(string="المبالغ المعرضة للخطر", compute="_compute_nffcd_legal",
                                           currency_field="nffcd_legal_currency_id")
    nffcd_legal_currency_id = fields.Many2one("res.currency", compute="_compute_nffcd_legal")
    nffcd_legal_risk = fields.Selection(RISK, string="الخطر القانوني", compute="_compute_nffcd_legal",
                                        search="_search_nffcd_legal_risk")

    @api.depends_context("company")
    def _compute_nffcd_legal(self):
        company = self.env.company
        Case = self.env["nffcd.legal.case"].sudo()
        Violation = self.env["nffcd.legal.violation"].sudo()
        for partner in self:
            cases = Case.search([("partner_id", "=", partner.id), ("state", "in", CASE_OPEN)])
            violations = Violation.search([("partner_id", "=", partner.id), ("state", "in", VIOLATION_OPEN)])
            exposure = sum(cases.mapped(lambda c: c.judgment_amount or c.claim_amount))
            exposure += sum(violations.mapped(lambda v: v.claim_amount or v.overdue_amount))
            issues = []
            funding = partner.sudo()
            if funding.nffcd_missing_documents:
                issues.append(_("مستندات ناقصة: %s", funding.nffcd_missing_documents))
            if funding.nffcd_funding_status == "defaulted":
                issues.append(_("متعثرة في السداد"))
            if funding.nffcd_funding_eligibility == "not_eligible":
                issues.append(_("غير مؤهلة لتمويل جديد"))
            if violations:
                issues.append(_("%s مخالفة مفتوحة", len(violations)))
            if cases:
                issues.append(_("%s قضية مفتوحة", len(cases)))
            partner.nffcd_legal_issues = " - ".join(issues) or _("لا توجد ملاحظات")
            partner.nffcd_legal_compliant = not issues
            partner.nffcd_legal_open_cases = len(cases)
            partner.nffcd_legal_open_violations = len(violations)
            partner.nffcd_legal_exposure = exposure
            partner.nffcd_legal_currency_id = company.currency_id
            if not exposure:
                partner.nffcd_legal_risk = False
            elif exposure >= company.nffcd_legal_risk_high:
                partner.nffcd_legal_risk = "high"
            elif exposure >= company.nffcd_legal_risk_medium:
                partner.nffcd_legal_risk = "medium"
            else:
                partner.nffcd_legal_risk = "low"

    @api.model
    def _nffcd_legal_associations(self):
        return self.search(["|", "|", ("nffcd_document_ids", "!=", False),
                            ("nffcd_funding_request_ids", "!=", False),
                            ("nffcd_funding_contract_ids", "!=", False)])

    def _search_nffcd_legal_compliant(self, operator, value):
        if operator not in ("=", "!=") or not isinstance(value, bool):
            raise UserError(_("بحث غير مدعوم."))
        want = value if operator == "=" else not value
        associations = self.browse(self.sudo()._nffcd_legal_associations().ids)
        return [("id", "in", associations.filtered(lambda p: p.nffcd_legal_compliant == want).ids)]

    def _search_nffcd_legal_risk(self, operator, value):
        partners = (self.env["nffcd.legal.case"].sudo().search([("state", "in", CASE_OPEN)]).partner_id
                    | self.env["nffcd.legal.violation"].sudo().search([("state", "in", VIOLATION_OPEN)]).partner_id)
        partners = self.browse(partners.ids)
        if operator == "in":
            match = partners.filtered(lambda p: p.nffcd_legal_risk in value)
        elif operator == "=":
            match = partners.filtered(lambda p: p.nffcd_legal_risk == value if value else p.nffcd_legal_risk)
        elif operator == "!=" and not value:
            match = partners.filtered("nffcd_legal_risk")
        else:
            raise UserError(_("بحث غير مدعوم."))
        return [("id", "in", match.ids)]

    def action_nffcd_legal_approve(self):
        if not self.env.user.has_group("nffcd_legal.group_legal_user"):
            raise UserError(_("المشكلة: الاعتماد القانوني للشئون القانونية فقط."))
        for partner in self:
            if not partner.nffcd_legal_compliant:
                raise UserError(_("المشكلة: الجمعية عليها ملاحظات: %s\nالحل: استكمل الملاحظات أولاً.",
                                  partner.nffcd_legal_issues))
            partner.sudo().write({
                "nffcd_legal_approved": True,
                "nffcd_legal_approved_date": fields.Date.context_today(self),
                "nffcd_legal_approved_by_id": self.env.user.id,
            })
        return True

    def action_nffcd_legal_unapprove(self):
        if not self.env.user.has_group("nffcd_legal.group_legal_user"):
            raise UserError(_("المشكلة: الاعتماد القانوني للشئون القانونية فقط."))
        self.sudo().write({"nffcd_legal_approved": False, "nffcd_legal_approved_date": False,
                           "nffcd_legal_approved_by_id": False})
        return True
