"""Funding reports «تقارير»: stored snapshot amounts so the pivots can group and sum them.

The amounts are refreshed by the daily funding cron and every time a report is opened (same pattern as
«أعمار المتأخرات»). Governorate = the association's «المحافظة» (partner state); social impact = the
beneficiaries count typed on the funding request.
"""
from odoo import api, fields, models

REPORT_STATES = ("active", "closed")


class NffcdFundingRequestReport(models.Model):
    _inherit = "nffcd.funding.request"

    nffcd_beneficiaries = fields.Integer(string="عدد المستفيدين", tracking=True,
                                         help="عدد الناس اللي هتستفيد من المشروع (للتقرير «الأثر الاجتماعي»).")
    nffcd_state_id = fields.Many2one(related="partner_id.state_id", store=True, string="المحافظة")


class NffcdFundingContractReport(models.Model):
    _inherit = "nffcd.funding.contract"

    nffcd_state_id = fields.Many2one(related="partner_id.state_id", store=True, string="المحافظة")
    nffcd_beneficiaries = fields.Integer(related="request_id.nffcd_beneficiaries", store=True,
                                         string="عدد المستفيدين")
    nffcd_rep_disbursed = fields.Monetary(string="المصروف", readonly=True, copy=False)
    nffcd_rep_paid = fields.Monetary(string="المحصّل", readonly=True, copy=False)
    nffcd_rep_overdue = fields.Monetary(string="المتأخرات", readonly=True, copy=False)
    nffcd_rep_outstanding = fields.Monetary(string="باقي الأصل", readonly=True, copy=False)
    nffcd_rep_collection_rate = fields.Float(string="نسبة التحصيل %", readonly=True, copy=False,
                                             aggregator="avg")

    @api.model
    def _nffcd_refresh_report(self):
        """Write the snapshot amounts (only when they changed, to keep the chatter/write cost low)."""
        contracts = self.sudo().search([("state", "in", REPORT_STATES)])
        for contract in contracts:
            collectable = contract.paid_amount + contract.due_amount
            values = {
                "nffcd_rep_disbursed": contract.disbursed_amount,
                "nffcd_rep_paid": contract.paid_amount,
                "nffcd_rep_overdue": contract.overdue_amount,
                "nffcd_rep_outstanding": contract.remaining_principal,
                "nffcd_rep_collection_rate": round(100.0 * contract.paid_amount / collectable, 1) if collectable else 0.0,
            }
            changed = {k: v for k, v in values.items() if contract[k] != v}
            if changed:
                contract.write(changed)
        lines = self.env["nffcd.funding.line"].sudo().search([("contract_id", "in", contracts.ids),
                                                              ("invoice_id", "!=", False)])
        for line in lines:
            invoice = line.invoice_id
            paid = invoice.amount_total - invoice.amount_residual if invoice.state == "posted" else 0.0
            if line.nffcd_paid_amount != paid:
                line.nffcd_paid_amount = paid
        return True

    @api.model
    def action_open_funding_report(self, xmlid):
        if not xmlid.startswith("nffcd_funding.action_funding_report_"):
            raise ValueError(xmlid)
        self._nffcd_refresh_report()
        return self.env["ir.actions.act_window"]._for_xml_id(xmlid)

    @api.model
    def _cron_nffcd_funding_daily(self):
        result = super()._cron_nffcd_funding_daily()
        self._nffcd_refresh_report()
        return result


class NffcdFundingLineReport(models.Model):
    _inherit = "nffcd.funding.line"

    nffcd_state_id = fields.Many2one(related="partner_id.state_id", store=True, string="المحافظة")
    nffcd_paid_amount = fields.Monetary(string="المحصّل", readonly=True, copy=False)


class NffcdFundingTrancheReport(models.Model):
    _inherit = "nffcd.funding.tranche"

    nffcd_state_id = fields.Many2one(related="partner_id.state_id", store=True, string="المحافظة")


class NffcdFundingVisitReport(models.Model):
    _inherit = "nffcd.funding.visit"

    nffcd_state_id = fields.Many2one(related="partner_id.state_id", store=True, string="المحافظة")
