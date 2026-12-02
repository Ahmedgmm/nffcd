"""Arrears aging + «متعثر» (default) flag. Stored values refreshed daily by the funding cron and
every time the aging report is opened, so the pivot can group/sum them."""
from datetime import timedelta

from odoo import _, api, fields, models

from .funding_contract import PAID_STATES

AGING = [
    ("0_30", "1 - 30 يوم"),
    ("31_60", "31 - 60 يوم"),
    ("61_90", "61 - 90 يوم"),
    ("90_plus", "أكثر من 90 يوم"),
]


def aging_bucket(days):
    if days <= 0:
        return False
    if days <= 30:
        return "0_30"
    if days <= 60:
        return "31_60"
    if days <= 90:
        return "61_90"
    return "90_plus"


class NffcdFundingLineAging(models.Model):
    _inherit = "nffcd.funding.line"

    nffcd_late_days = fields.Integer(string="أيام التأخير", readonly=True, copy=False)
    nffcd_late_amount = fields.Monetary(string="المتأخر", readonly=True, copy=False)
    nffcd_aging = fields.Selection(AGING, string="فئة التأخير", readonly=True, copy=False, index=True)


class NffcdFundingContractAging(models.Model):
    _inherit = "nffcd.funding.contract"

    nffcd_late_days = fields.Integer(string="أقدم تأخير (يوم)", readonly=True, copy=False)
    nffcd_aging = fields.Selection(AGING, string="فئة التأخير", readonly=True, copy=False)
    nffcd_is_defaulted = fields.Boolean(string="متعثر", readonly=True, copy=False, tracking=True, index=True)

    @api.model
    def _nffcd_refresh_aging(self, today=None):
        today = today or fields.Date.context_today(self)
        Line = self.env["nffcd.funding.line"].sudo()
        old = Line.search([("nffcd_late_amount", "!=", 0)])
        late = Line.search([
            ("rescheduled", "=", False), ("invoice_id.state", "=", "posted"), ("date", "<", today),
            ("invoice_id.payment_state", "not in", list(PAID_STATES)),
        ])
        (old - late).write({"nffcd_late_days": 0, "nffcd_late_amount": 0.0, "nffcd_aging": False})
        for line in late:
            days = (today - line.date).days
            line.write({"nffcd_late_days": days, "nffcd_late_amount": line.invoice_id.amount_residual,
                        "nffcd_aging": aging_bucket(days)})
        contracts = self.sudo().search(["|", ("nffcd_late_days", "!=", 0), ("id", "in", late.contract_id.ids)])
        for contract in contracts:
            days = max(contract.all_line_ids.filtered(lambda l: l in late).mapped("nffcd_late_days") or [0])
            defaulted = bool(days) and contract.state == "active" and contract._is_default_due(
                today - timedelta(days=days), today)
            values = {"nffcd_late_days": days, "nffcd_aging": aging_bucket(days)}
            if defaulted != contract.nffcd_is_defaulted:
                values["nffcd_is_defaulted"] = defaulted
            contract.write(values)
            if defaulted and "nffcd_is_defaulted" in values:
                months = contract._termination_months()
                contract.message_post(body=_(
                    "العقد أصبح «متعثر»: أقدم قسط متأخر %(days)s يوم (الحد %(limit)s).",
                    days=days, limit=_("%s شهور", months) if months else _(
                        "%s يوم", contract.default_days or contract.company_id.nffcd_funding_default_days or 60)))
        return True

    @api.model
    def action_open_aging(self):
        self._nffcd_refresh_aging()
        return self.env["ir.actions.act_window"]._for_xml_id("nffcd_funding.action_funding_aging")
