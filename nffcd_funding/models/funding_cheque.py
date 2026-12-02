"""Guarantee cheques «شيكات الضمان» (P4a-2 Phase A step 5).

The association hands one post-dated cheque per due date of each disbursed tranche
(customer form: «الشيكات الضمانة (24 شيك)»). Nothing is fixed in code: the count is the
number of due dates in the tranche schedule, which comes from the contract's frozen programme.

Board states: في الخزنة → بالبنك → محصّل / مرتد. A bounced cheque opens an alert and charges
the programme late fee on that instalment at once. No journal entries: the cheques are a
guarantee; the money is still collected on the instalment invoice as before.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

CHEQUE_STATES = [
    ("vault", "في الخزنة"),
    ("bank", "بالبنك"),
    ("collected", "محصّل"),
    ("bounced", "مرتد"),
]
# allowed moves on the board (drag & drop or buttons)
CHEQUE_MOVES = {
    "vault": {"bank"},
    "bank": {"collected", "bounced", "vault"},
    "bounced": {"bank", "vault"},
    "collected": set(),
}


class NffcdFundingCheque(models.Model):
    _name = "nffcd.funding.cheque"
    _description = "شيك ضمان تمويل"
    _inherit = ["mail.thread"]
    _order = "date, contract_id, id"

    contract_id = fields.Many2one("nffcd.funding.contract", string="العقد", required=True, ondelete="cascade",
                                  index=True, readonly=True)
    company_id = fields.Many2one(related="contract_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="contract_id.currency_id")
    partner_id = fields.Many2one(related="contract_id.partner_id", store=True, string="الجمعية")
    tranche_id = fields.Many2one("nffcd.funding.tranche", string="الدفعة", readonly=True, ondelete="set null")
    line_id = fields.Many2one("nffcd.funding.line", string="القسط", readonly=True, ondelete="set null", index=True)
    date = fields.Date(string="تاريخ الشيك", required=True, readonly=True)
    amount = fields.Monetary(string="المبلغ", readonly=True)
    cheque_number = fields.Char(string="رقم الشيك", tracking=True)
    bank_name = fields.Char(string="البنك المسحوب عليه", tracking=True)
    state = fields.Selection(CHEQUE_STATES, string="الحالة", default="vault", required=True, tracking=True,
                             group_expand="_group_expand_states", index=True)
    bounce_count = fields.Integer(string="مرات الارتداد", readonly=True, copy=False)
    bounce_date = fields.Date(string="تاريخ آخر ارتداد", readonly=True, copy=False)
    is_due = fields.Boolean(string="جه ميعاده", compute="_compute_is_due", search="_search_is_due")

    @api.depends("date", "contract_id.name")
    def _compute_display_name(self):
        for cheque in self:
            cheque.display_name = _("شيك %(date)s - %(contract)s", date=format_date(self.env, cheque.date),
                                    contract=cheque.contract_id.name or "")

    @api.model
    def _group_expand_states(self, states, domain):
        return [key for key, _label in CHEQUE_STATES]

    def _compute_is_due(self):
        today = fields.Date.context_today(self)
        for cheque in self:
            cheque.is_due = cheque.state == "vault" and cheque.date <= today

    def _search_is_due(self, operator, value):
        if operator not in ("=", "!=") or not isinstance(value, bool):
            return NotImplemented
        domain = [("state", "=", "vault"), ("date", "<=", fields.Date.context_today(self))]
        return domain if (operator == "=") == value else ["!"] + ["&"] + domain

    # ------------------------------------------------------------------ moves
    def write(self, vals):
        if "state" not in vals or self.env.context.get("nffcd_cheque_internal"):
            return super().write(vals)
        new = vals["state"]
        today = fields.Date.context_today(self)
        for cheque in self:
            if cheque.state == new:
                continue
            if new not in CHEQUE_MOVES[cheque.state]:
                raise UserError(_(
                    "المشكلة: الشيك «%(old)s» مايتنقلش لـ «%(new)s».\n"
                    "الحل: الترتيب: في الخزنة ← بالبنك ← محصّل أو مرتد. الشيك المرتد يرجع للبنك أو للخزنة.",
                    old=dict(CHEQUE_STATES)[cheque.state], new=dict(CHEQUE_STATES)[new]))
            if new == "bank" and cheque.date > today:
                raise UserError(_(
                    "المشكلة: الشيك تاريخه %s ولسه ماجاش ميعاده.\nالحل: أودعه في البنك يوم ميعاده أو بعده.",
                    format_date(self.env, cheque.date)))
        bounced = self.filtered(lambda c: c.state != "bounced") if new == "bounced" else self.browse()
        result = super().write(vals)
        if bounced:
            bounced._on_bounced()
        if new != "bounced":
            self.contract_id._nffcd_refresh_cheque_alert()
        return result

    def action_open_guide(self):
        return self.env["nffcd.funding.contract"]._nffcd_open_guide("doc_funding_cheques")

    def action_to_bank(self):
        self.write({"state": "bank"})

    def action_collected(self):
        self.write({"state": "collected"})

    def action_bounced(self):
        self.write({"state": "bounced"})

    def action_to_vault(self):
        self.write({"state": "vault"})

    def _on_bounced(self):
        """Alert the officer + managers and charge the programme late fee on that instalment now."""
        today = fields.Date.context_today(self)
        for cheque in self:
            cheque.with_context(nffcd_cheque_internal=True).write({
                "bounce_count": cheque.bounce_count + 1, "bounce_date": today})
            penalty = cheque._charge_bounce_fee(today)
            cheque.message_post(body=_("الشيك ارتد. %s", _("اتعملت غرامة تأخير %s.", "{:,.2f}".format(penalty.amount))
                                       if penalty else _("مافيش غرامة (القسط مسدد أو عليه غرامة الشهر ده).")))
        self.contract_id._nffcd_refresh_cheque_alert()

    def _charge_bounce_fee(self, today):
        """One month of the contract's late fee on the unpaid instalment, unless one was charged < 30 days ago."""
        self.ensure_one()
        line = self.line_id.sudo()
        terms = self.contract_id._terms()
        if not line or line.rescheduled or not terms or not terms.bounce_late_fee:
            return self.env["nffcd.funding.penalty"]
        contract = line.contract_id
        if not line.invoice_id:
            line.with_company(contract.company_id)._create_invoice()
        residual = line.invoice_id.amount_residual
        if line.invoice_id.state != "posted" or contract.currency_id.is_zero(residual):
            return self.env["nffcd.funding.penalty"]
        done = line.penalty_ids.filtered(lambda p: p.invoice_id.state == "posted")
        date_from = max(done.mapped("date_to")) if done else line.date
        if done and (today - date_from).days < 30:
            return self.env["nffcd.funding.penalty"]
        amount = line._penalty_amount(residual, 30)
        if contract.currency_id.is_zero(amount):
            return self.env["nffcd.funding.penalty"]
        penalty = self.env["nffcd.funding.penalty"].sudo().create({
            "line_id": line.id, "date_from": date_from, "date_to": today,
            "days": max((today - date_from).days, 0), "base_amount": residual, "amount": amount,
        })
        penalty.with_company(contract.company_id)._create_invoice()
        return penalty


class NffcdFundingContractCheque(models.Model):
    _inherit = "nffcd.funding.contract"

    cheque_ids = fields.One2many("nffcd.funding.cheque", "contract_id", string="شيكات الضمان")
    cheque_count = fields.Integer(string="شيكات الضمان", compute="_compute_cheque_count")
    cheque_bounced_count = fields.Integer(string="شيكات مرتدة", compute="_compute_cheque_count")

    @api.depends("cheque_ids.state")
    def _compute_cheque_count(self):
        for contract in self:
            contract.cheque_count = len(contract.cheque_ids)
            contract.cheque_bounced_count = len(contract.cheque_ids.filtered(lambda c: c.state == "bounced"))

    def _nffcd_sync_cheques(self):
        """One cheque per due date of every disbursed tranche (programme contracts with cheques on).

        Lines replaced by a new schedule drop their cheques still «في الخزنة»; new lines get one."""
        Cheque = self.env["nffcd.funding.cheque"].sudo()
        for contract in self:
            terms = contract._terms()
            if not terms or not terms.guarantee_cheques or contract.state != "active":
                continue
            if not contract.tranche_ids.filtered(lambda t: t.state != "planned"):
                continue
            cheques = Cheque.search([("contract_id", "=", contract.id)])
            stale = cheques.filtered(lambda c: c.state == "vault" and (not c.line_id or c.line_id.rescheduled))
            stale.unlink()
            covered = (cheques - stale).line_id
            lines = contract.line_ids.filtered(
                lambda l: not l.rescheduled and l not in covered and not l.early_repayment_id
                and (not l.tranche_id or l.tranche_id.state != "planned"))
            if lines:
                Cheque.create([{
                    "contract_id": contract.id, "tranche_id": line.tranche_id.id, "line_id": line.id,
                    "date": line.date, "amount": line.installment,
                } for line in lines])
                contract.message_post(body=_(
                    "اتسجل %s شيك ضمان «في الخزنة» (شيك لكل قسط). اكتب رقم كل شيك والبنك من «شيكات الضمان».",
                    len(lines)))
        return True

    def _nffcd_refresh_cheque_alert(self):
        for contract in self.sudo():
            bounced = contract.cheque_ids.filtered(lambda c: c.state == "bounced")
            contract._nffcd_set_alert(
                "bounced", bool(bounced), _("شيك مرتد: %s", contract.partner_id.name),
                _("%(count)s شيك مرتد (%(dates)s). كلّم الجمعية للسداد، وبعدها رجّع الشيك للبنك أو للخزنة.",
                  count=len(bounced), dates="، ".join(format_date(self.env, d) for d in bounced.mapped("date"))),
                users=(contract.user_id or contract.create_uid) | contract._nffcd_funding_managers())

    def _nffcd_refresh_alerts(self, today=None):
        result = super()._nffcd_refresh_alerts(today=today)
        self.filtered(lambda c: c.state == "active")._nffcd_refresh_cheque_alert()
        return result

    def action_view_cheques(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_funding.action_funding_cheque")
        action["domain"] = [("contract_id", "=", self.id)]
        action["context"] = {"create": False}
        return action


class NffcdFundingTrancheCheque(models.Model):
    _inherit = "nffcd.funding.tranche"

    def action_disburse(self):
        result = super().action_disburse()
        self.contract_id._nffcd_sync_cheques()
        return result


class NffcdFundingRescheduleCheque(models.Model):
    _inherit = "nffcd.funding.reschedule"

    def _apply(self):
        result = super()._apply()
        self.contract_id._nffcd_sync_cheques()
        return result
