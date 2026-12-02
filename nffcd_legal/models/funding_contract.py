"""Funding ↔ Legal: referral button, legal file smart button, termination «مفسوخ».

Termination (final approval of the legal file): all unbilled principal is billed on one
invoice (Dr association / Cr loans account), the unbilled lines are marked «مفسوخ», and the
daily funding cron stops (it only handles active contracts). No interest is added on the
accelerated principal. Penalties already invoiced stay.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class NffcdFundingContract(models.Model):
    _inherit = "nffcd.funding.contract"

    state = fields.Selection(
        selection_add=[("active",), ("terminated", "مفسوخ")],
        ondelete={"terminated": lambda records: records.write({"state": "closed"})},
    )
    nffcd_legal_violation_ids = fields.One2many("nffcd.legal.violation", "funding_contract_id", string="الملفات القانونية")
    nffcd_legal_violation_count = fields.Integer(compute="_compute_nffcd_legal")
    nffcd_legal_open_violation_id = fields.Many2one("nffcd.legal.violation", compute="_compute_nffcd_legal")
    nffcd_legal_termination_invoice_id = fields.Many2one(
        "account.move", string="فاتورة الفسخ", readonly=True, copy=False)
    nffcd_legal_termination_date = fields.Date(string="تاريخ الفسخ", readonly=True, copy=False)

    @api.depends("nffcd_legal_violation_ids.state")
    def _compute_nffcd_legal(self):
        Violation = self.env["nffcd.legal.violation"].sudo()
        for contract in self:
            files = Violation.search([("funding_contract_id", "=", contract.id)]) if contract.id else Violation
            contract.nffcd_legal_violation_count = len(files)
            contract.nffcd_legal_open_violation_id = files.filtered(
                lambda v: v.state in ("new", "warned", "expired", "pending"))[:1]

    def _invoices(self):
        invoices = super()._invoices()
        return invoices | self.nffcd_legal_termination_invoice_id.filtered(lambda m: m.state == "posted")

    @api.depends("nffcd_legal_termination_invoice_id.amount_residual")
    def _compute_totals(self):
        super()._compute_totals()
        for contract in self.filtered(lambda c: c.state == "terminated"):
            contract.remaining_principal = 0.0

    def _nffcd_grant_breach(self):
        """Association grant (P4a-2 B1): a termination file (pending or done) is a contract breach."""
        reason = super()._nffcd_grant_breach()
        if reason:
            return reason
        files = self.env["nffcd.legal.violation"].sudo().search([
            ("funding_contract_id", "=", self.id), ("state", "in", ("pending", "terminated"))], limit=1)
        if files:
            return _("فيه ملف قانوني بطلب فسخ العقد (%s).", files.display_name)
        return False

    def action_refer_legal(self):
        self.ensure_one()
        if self.state != "active":
            raise UserError(_("المشكلة: الإحالة للقانونية للعقود السارية فقط."))
        violation = self.nffcd_legal_open_violation_id
        if not violation:
            violation = self.env["nffcd.legal.violation"].sudo().with_company(self.company_id).create({
                "funding_contract_id": self.id,
                "description": _("إحالة يدوية من التمويل بواسطة %s.", self.env.user.name),
            })
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "title": _("تمت الإحالة"),
                "message": _("ملف المخالفة %s عند الشئون القانونية.", violation.name),
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def action_view_legal_files(self):
        self.ensure_one()
        files = self.env["nffcd.legal.violation"].search([("funding_contract_id", "=", self.id)])
        action = {
            "type": "ir.actions.act_window",
            "name": _("الملف القانوني"),
            "res_model": "nffcd.legal.violation",
            "view_mode": "list,form",
            "domain": [("id", "in", files.ids)],
            "context": {"create": False},
        }
        if len(files) == 1:
            action.update({"view_mode": "form", "res_id": files.id})
        return action

    def _nffcd_legal_terminate(self, violation, automatic=False):
        today = fields.Date.context_today(self)
        for contract in self.filtered(lambda c: c.state == "active"):
            lines = contract.line_ids.filtered(lambda l: not l.invoice_id and not l.rescheduled)
            principal = contract._round(sum(lines.mapped("principal")))
            invoice = self.env["account.move"]
            if principal:
                loans = contract._nffcd_funding_accounts()[0]
                label = _("فسخ العقد %(contract)s - باقي أصل التمويل (ملف %(file)s)",
                          contract=contract.name, file=violation.name)
                invoice = self.env["account.move"].sudo().with_company(contract.company_id).create(
                    contract._invoice_vals([(label, loans, principal)], today, label))
                invoice.with_context(citadel_business_action=True)._post(soft=False)
            lines.write({"nffcd_legal_terminated": True})
            contract.with_context(nffcd_funding_internal=True).write({
                "state": "terminated",
                "nffcd_legal_termination_invoice_id": invoice.id,
                "nffcd_legal_termination_date": today,
            })
            reason = _("تلقائياً حسب شروط البرنامج (تأخير أكثر من %s شهور)", contract._termination_months()) \
                if automatic else _("بقرار الشئون القانونية")
            contract.message_post(body=_(
                "تم فسخ العقد %(reason)s (ملف %(file)s). باقي الأصل %(amount)s أصبح مستحقاً "
                "دفعة واحدة، ولن تُصدر أقساط جديدة.",
                reason=reason, file=violation.name, amount=contract.currency_id.format(principal)))
        return True


class NffcdFundingLine(models.Model):
    _inherit = "nffcd.funding.line"

    nffcd_legal_terminated = fields.Boolean(string="مفسوخ", readonly=True, copy=False)
    state = fields.Selection(selection_add=[("terminated", "مفسوخ")])

    @api.depends("nffcd_legal_terminated")
    def _compute_state(self):
        super()._compute_state()
        for line in self.filtered("nffcd_legal_terminated"):
            line.state = "terminated"
