"""Revolving-programme return split «توزيع العائد» (P4a-2 Phase B step 3).

On a programme with ``return_split`` (Upper Egypt / Giza revolving loans) every interest
instalment invoice, and every late-fee invoice when ``split_penalties`` is on, is split once it
is fully paid: one posted entry moves the collected amount out of its income account into
capital top-up / non-repayment risk reserve / operating & admin / association share / NFFCD
share, by the programme percentages (customer 3/2/6/1/2 of 14, regulation «نظام التمويل بالدوران»).
Every percentage comes from ``contract.terms_id or contract.programme_id``.
Contracts without a programme, or on a conditional grant, are never split.
"""

from odoo import Command, _, api, fields, models

SPLIT_PAID_STATES = ("paid", "in_payment")
SPLIT_SOURCES = [("interest", "عائد قسط"), ("penalty", "غرامة تأخير")]
BUCKETS = (
    ("capital", "split_capital", "تعلية رأس المال"),
    ("bad_debt", "split_bad_debt", "احتياطي مخاطر عدم السداد"),
    ("operating", "split_operating", "مصروفات التشغيل والإدارة"),
    ("association", "split_association", "نصيب الجمعية"),
    ("nffcd", "split_nffcd", "نصيب المؤسسة"),
)


class NffcdFundingReturnSplit(models.Model):
    _name = "nffcd.funding.return.split"
    _description = "توزيع عائد البرامج الدوارة"
    _order = "date desc, id desc"

    contract_id = fields.Many2one("nffcd.funding.contract", string="العقد", required=True, readonly=True,
                                  ondelete="cascade", index=True)
    company_id = fields.Many2one(related="contract_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="contract_id.currency_id")
    partner_id = fields.Many2one(related="contract_id.partner_id", store=True, string="الجمعية")
    programme_id = fields.Many2one(related="contract_id.programme_id", store=True, string="البرنامج")
    date = fields.Date(string="تاريخ التحصيل", readonly=True)
    source = fields.Selection(SPLIT_SOURCES, string="المصدر", readonly=True)
    line_id = fields.Many2one("nffcd.funding.line", string="القسط", readonly=True, ondelete="set null", index=True)
    penalty_id = fields.Many2one("nffcd.funding.penalty", string="الغرامة", readonly=True, ondelete="set null",
                                 index=True)
    invoice_id = fields.Many2one("account.move", string="الفاتورة", readonly=True)
    base_amount = fields.Monetary(string="المبلغ المحصل", readonly=True)
    capital_amount = fields.Monetary(string="تعلية رأس المال", readonly=True)
    bad_debt_amount = fields.Monetary(string="احتياطي مخاطر عدم السداد", readonly=True)
    operating_amount = fields.Monetary(string="مصروفات التشغيل والإدارة", readonly=True)
    association_amount = fields.Monetary(string="نصيب الجمعية", readonly=True)
    nffcd_amount = fields.Monetary(string="نصيب المؤسسة", readonly=True)
    move_id = fields.Many2one("account.move", string="القيد", readonly=True)

    @api.depends("contract_id.name", "source", "date")
    def _compute_display_name(self):
        labels = dict(SPLIT_SOURCES)
        for split in self:
            split.display_name = _("توزيع %(src)s - %(contract)s", src=labels.get(split.source, ""),
                                   contract=split.contract_id.name or "")

    def action_open_guide(self):
        return self.env["nffcd.funding.contract"]._nffcd_open_guide("doc_funding_return_split")


class NffcdFundingContractReturnSplit(models.Model):
    _inherit = "nffcd.funding.contract"

    return_split_ids = fields.One2many("nffcd.funding.return.split", "contract_id", string="توزيع العائد")
    return_split_total = fields.Monetary(string="العائد الموزّع", compute="_compute_return_split_total")

    @api.depends("return_split_ids.base_amount")
    def _compute_return_split_total(self):
        for contract in self:
            contract.return_split_total = sum(contract.return_split_ids.mapped("base_amount"))

    def _nffcd_split_terms(self):
        """The programme record when this contract splits its return, else empty."""
        self.ensure_one()
        terms = self.terms_id or self.programme_id
        if not terms or not terms.return_split or terms.conditional_grant or terms.split_total <= 0:
            return self.env["nffcd.funding.programme"]
        return terms

    @api.model
    def _nffcd_paid_date(self, invoice):
        partials = invoice.line_ids.matched_credit_ids
        return max(partials.mapped("max_date")) if partials else fields.Date.context_today(self)

    def _nffcd_split_amounts(self, terms, base):
        """{bucket: amount} by the programme percentages; rounding difference goes to the largest share."""
        amounts = {key: self._round(base * terms[field] / terms.split_total) for key, field, _l in BUCKETS}
        diff = self._round(base - sum(amounts.values()))
        if diff:
            biggest = max(BUCKETS, key=lambda b: terms[b[1]])[0]
            amounts[biggest] = self._round(amounts[biggest] + diff)
        return amounts

    def _nffcd_create_split(self, terms, source, base, income_account, invoice, line=False, penalty=False):
        self.ensure_one()
        amounts = self._nffcd_split_amounts(terms, base)
        accounts = dict(zip([b[0] for b in BUCKETS], self.company_id._nffcd_funding_split_accounts()))
        date = self._nffcd_paid_date(invoice)
        ref = _("توزيع العائد - %(inv)s - %(contract)s", inv=invoice.name, contract=self.name)
        lines = [(_("تحويل للتوزيع: %s", invoice.name), income_account, base, 0.0)]
        lines += [(label, accounts[key], 0.0, amounts[key]) for key, _f, label in BUCKETS]
        move = self._nffcd_post_entry(ref, lines, date)
        return self.env["nffcd.funding.return.split"].sudo().create({
            "contract_id": self.id, "date": date, "source": source, "base_amount": base,
            "line_id": line and line.id, "penalty_id": penalty and penalty.id, "invoice_id": invoice.id,
            "move_id": move.id, **{f"{key}_amount": amounts[key] for key, _f, _l in BUCKETS},
        })

    def _nffcd_split_returns(self):
        """Split every fully paid interest / late-fee invoice of these contracts not split yet."""
        Split = self.env["nffcd.funding.return.split"].sudo()
        created = Split
        for contract in self.sudo():
            terms = contract._nffcd_split_terms()
            if not terms:
                continue
            contract = contract.with_company(contract.company_id)
            done = Split.search([("contract_id", "=", contract.id)])
            _loans, interest_account, penalty_account = contract._nffcd_funding_accounts()
            for line in contract.all_line_ids.filtered(
                    lambda l: l.invoice_id.state == "posted" and l.invoice_id.payment_state in SPLIT_PAID_STATES
                    and l.interest > 0 and l not in done.line_id):
                created |= contract._nffcd_create_split(terms, "interest", line.interest, interest_account,
                                                        line.invoice_id, line=line)
            if not terms.split_penalties:
                continue
            penalties = self.env["nffcd.funding.penalty"].sudo().search([
                ("contract_id", "=", contract.id), ("invoice_id.state", "=", "posted"),
                ("invoice_id.payment_state", "in", list(SPLIT_PAID_STATES)), ("amount", ">", 0)])
            for penalty in penalties - done.penalty_id:
                created |= contract._nffcd_create_split(terms, "penalty", penalty.amount, penalty_account,
                                                        penalty.invoice_id, penalty=penalty)
        return created

    def _cron_nffcd_funding_daily(self):
        result = super()._cron_nffcd_funding_daily()
        programmes = self.env["nffcd.funding.programme"].sudo().with_context(active_test=False).search(
            [("return_split", "=", True)])
        if programmes:
            self.sudo().search(["|", ("terms_id", "in", programmes.ids), ("programme_id", "in", programmes.ids)
                                ])._nffcd_split_returns()
        return result

    def action_view_return_splits(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("توزيع العائد"),
            "res_model": "nffcd.funding.return.split",
            "view_mode": "list,form",
            "domain": [("contract_id", "=", self.id)],
            "context": {"create": False},
        }


class AccountPartialReconcileReturnSplit(models.Model):
    _inherit = "account.partial.reconcile"

    @api.model_create_multi
    def create(self, vals_list):
        partials = super().create(vals_list)
        moves = (partials.debit_move_id | partials.credit_move_id).move_id.filtered(
            lambda m: m.move_type == "out_invoice")
        if moves:
            lines = self.env["nffcd.funding.line"].sudo().search([("invoice_id", "in", moves.ids)])
            penalties = self.env["nffcd.funding.penalty"].sudo().search([("invoice_id", "in", moves.ids)])
            (lines.contract_id | penalties.contract_id)._nffcd_split_returns()
        return partials
