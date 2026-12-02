"""P4a-2 B4: separate final accounts per funding programme.

Each programme owns one analytic account (created automatically). Every journal
entry of a programme contract (disbursement, instalment / fee / penalty invoices,
grants, shares, splits, provisions and the collection payments) carries it on
ALL lines, so one report can show each programme's own balance sheet and
income & expenses. Contracts without a programme keep the old behaviour.
"""
from odoo import _, api, fields, models, tools


class NffcdFundingProgrammeAccounts(models.Model):
    _inherit = "nffcd.funding.programme"

    analytic_account_id = fields.Many2one(
        "account.analytic.account", string="الحساب التحليلي للبرنامج", tracking=True,
        help="يتعمل تلقائياً. كل قيود عقود البرنامج بتتسجل عليه علشان يطلع له حساب ختامي مستقل.")

    @api.model_create_multi
    def create(self, vals_list):
        programmes = super().create(vals_list)
        programmes.filtered(lambda p: not p.is_copy)._nffcd_ensure_analytic()
        return programmes

    def _nffcd_ensure_analytic(self):
        """Give every (non-copy) programme its own analytic account; copies follow their source."""
        Account = self.env["account.analytic.account"].sudo()
        plan = self.env.ref("nffcd_funding.analytic_plan_funding_programmes", raise_if_not_found=False)
        if not plan:
            plan = self.env["account.analytic.plan"].sudo().create({"name": "برامج التمويل"})
        for programme in self.sudo().with_context(tracking_disable=True):
            if programme.analytic_account_id:
                continue
            if programme.is_copy and programme.source_id:
                programme.source_id._nffcd_ensure_analytic()
                programme.analytic_account_id = programme.source_id.analytic_account_id
                continue
            programme.analytic_account_id = Account.create({
                "name": programme.name,
                "plan_id": plan.id,
                "company_id": programme.company_id.id or False,
            })

    def action_view_final_accounts(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_funding.action_funding_programme_statement")
        action["domain"] = [("programme_id", "=", (self.source_id or self).id)]
        return action


class NffcdFundingContractAccounts(models.Model):
    _inherit = "nffcd.funding.contract"

    def _nffcd_analytic_distribution(self):
        """Programme contracts → programme analytic; others → the contract's own (old behaviour)."""
        self.ensure_one()
        programme = self.terms_id or self.programme_id
        if programme:
            if not programme.analytic_account_id:
                programme._nffcd_ensure_analytic()
            if programme.analytic_account_id:
                return {str(programme.analytic_account_id.id): 100}
        return {str(self.analytic_account_id.id): 100} if self.analytic_account_id else False

    def _nffcd_programme_moves(self):
        """All journal entries of these contracts (used for the one-off back-fill)."""
        moves = self.env["account.move"].sudo().search([("nffcd_funding_contract_id", "in", self.ids)])
        for model_name, field in self.env["account.move"]._nffcd_funding_payment_links():
            if field in self.env["account.payment"]._fields:
                payments = self.env["account.payment"].sudo().search([(field + ".contract_id", "in", self.ids)])
                moves |= payments.move_id
        for model in self.env.registry.models:
            Model = self.env[model]
            if not model.startswith("nffcd.funding.") or Model._abstract or "contract_id" not in Model._fields:
                continue
            fields_m2x = [name for name, f in Model._fields.items()
                          if f.type in ("many2one", "many2many") and f.comodel_name == "account.move" and f.store]
            if fields_m2x:
                for rec in Model.sudo().search([("contract_id", "in", self.ids)]):
                    for name in fields_m2x:
                        moves |= rec[name]
        moves |= self.sudo().provision_move_ids
        # collection payments reconciled with those invoices
        receivable = moves.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")
        partials = receivable.matched_debit_ids | receivable.matched_credit_ids
        moves |= (partials.debit_move_id | partials.credit_move_id).move_id
        return moves.filtered(lambda m: m.state == "posted")

    def _nffcd_stamp_programme_analytic(self):
        """Back-fill: put the programme analytic on every line of the contract's entries that has none."""
        for contract in self.filtered(lambda c: c.terms_id or c.programme_id):
            distribution = contract._nffcd_analytic_distribution()
            if distribution:
                contract._nffcd_programme_moves().line_ids.filtered(
                    lambda l: not l.analytic_distribution and l.display_type not in ("line_section", "line_note")
                ).write({"analytic_distribution": distribution})


class AccountMoveFundingProgramme(models.Model):
    _inherit = "account.move"

    nffcd_funding_contract_id = fields.Many2one("nffcd.funding.contract", string="عقد التمويل",
                                                readonly=True, copy=False, index="btree_not_null")

    @api.model
    def _nffcd_funding_payment_links(self):
        return [("nffcd.funding.tranche", "nffcd_funding_tranche_id"),
                ("nffcd.funding.grant", "nffcd_funding_grant_id"),
                ("nffcd.funding.grant.move", "nffcd_funding_grant_move_id")]

    def _nffcd_funding_contract(self):
        self.ensure_one()
        if self.nffcd_funding_contract_id:
            return self.nffcd_funding_contract_id
        payment = self.origin_payment_id
        for _model, field in self._nffcd_funding_payment_links():
            if payment and field in payment._fields and payment[field]:
                return payment[field].contract_id
        return self.env["nffcd.funding.contract"]

    def _nffcd_stamp_funding_analytic(self, contract=None):
        """Fill the programme analytic on lines without one (programme contracts only)."""
        for move in self:
            target = contract or move.sudo()._nffcd_funding_contract()
            if not target or not (target.terms_id or target.programme_id):
                continue
            distribution = target._nffcd_analytic_distribution()
            if not distribution:
                continue
            move.sudo().line_ids.filtered(
                lambda l: not l.analytic_distribution and l.display_type not in ("line_section", "line_note")
            ).write({"analytic_distribution": distribution})

    def _post(self, soft=True):
        self._nffcd_stamp_funding_analytic()
        return super()._post(soft=soft)


class AccountPartialReconcileProgramme(models.Model):
    _inherit = "account.partial.reconcile"

    @api.model_create_multi
    def create(self, vals_list):
        partials = super().create(vals_list)
        for partial in partials:
            debit, credit = partial.debit_move_id.move_id, partial.credit_move_id.move_id
            for own, other in ((debit, credit), (credit, debit)):
                contract = own.sudo()._nffcd_funding_contract()
                if contract and not other.sudo()._nffcd_funding_contract():
                    other._nffcd_stamp_funding_analytic(contract)
        return partials


class NffcdFundingProgrammeStatement(models.Model):
    """One row per (posted) journal item × programme share: the programme's own final accounts."""
    _name = "nffcd.funding.programme.statement"
    _description = "الحسابات الختامية لبرامج التمويل"
    _auto = False
    _order = "date desc, id desc"
    _depends = {
        "account.move.line": ["analytic_distribution", "balance", "parent_state", "account_id", "date",
                              "partner_id", "company_id", "move_id", "company_currency_id"],
        "account.account": ["account_type"],
        "nffcd.funding.programme": ["analytic_account_id", "is_copy"],
    }

    programme_id = fields.Many2one("nffcd.funding.programme", string="البرنامج", readonly=True)
    company_id = fields.Many2one("res.company", string="الجهة", readonly=True)
    move_id = fields.Many2one("account.move", string="القيد", readonly=True)
    account_id = fields.Many2one("account.account", string="الحساب", readonly=True)
    partner_id = fields.Many2one("res.partner", string="الجمعية", readonly=True)
    date = fields.Date(string="التاريخ", readonly=True)
    statement = fields.Selection([("balance", "الميزانية"), ("pnl", "الإيرادات والمصروفات")],
                                 string="القائمة", readonly=True)
    section = fields.Selection([
        ("1_asset", "الأصول"), ("2_liability", "الالتزامات"), ("3_equity", "حقوق الملكية والاحتياطيات"),
        ("4_income", "الإيرادات"), ("5_expense", "المصروفات"),
    ], string="البند", readonly=True)
    amount = fields.Monetary(string="الرصيد", readonly=True, currency_field="currency_id",
                             help="الأصول والمصروفات: مدين − دائن. الباقي: دائن − مدين.")
    result_amount = fields.Monetary(string="الفائض / العجز", readonly=True, currency_field="currency_id",
                                    help="الإيرادات ناقص المصروفات.")
    currency_id = fields.Many2one("res.currency", string="العملة", readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                WITH lines AS (
                    SELECT aml.id AS aml_id, p.id AS programme_id, aml.company_id, aml.move_id,
                           aml.account_id, aml.partner_id, aml.date, aml.company_currency_id AS currency_id,
                           acc.account_type,
                           aml.balance * d.value::numeric / 100.0 AS balance
                      FROM account_move_line aml
                      JOIN account_account acc ON acc.id = aml.account_id
                      CROSS JOIN LATERAL jsonb_each_text(aml.analytic_distribution) d
                      JOIN nffcd_funding_programme p
                        ON COALESCE(p.is_copy, FALSE) = FALSE
                       AND p.analytic_account_id IS NOT NULL
                       AND p.analytic_account_id::text = ANY(string_to_array(d.key, ','))
                     WHERE aml.parent_state = 'posted'
                       AND aml.analytic_distribution IS NOT NULL
                       AND acc.account_type != 'off_balance'
                )
                SELECT row_number() OVER (ORDER BY aml_id, programme_id) AS id,
                       programme_id, company_id, move_id, account_id, partner_id, date, currency_id,
                       CASE WHEN account_type IN ('income', 'income_other') OR account_type LIKE 'expense%%'
                            THEN 'pnl' ELSE 'balance' END AS statement,
                       CASE WHEN account_type LIKE 'asset%%' THEN '1_asset'
                            WHEN account_type LIKE 'liability%%' THEN '2_liability'
                            WHEN account_type LIKE 'equity%%' THEN '3_equity'
                            WHEN account_type IN ('income', 'income_other') THEN '4_income'
                            ELSE '5_expense' END AS section,
                       CASE WHEN account_type LIKE 'asset%%' OR account_type LIKE 'expense%%'
                            THEN balance ELSE -balance END AS amount,
                       CASE WHEN account_type IN ('income', 'income_other') OR account_type LIKE 'expense%%'
                            THEN -balance ELSE 0 END AS result_amount
                  FROM lines
            )
        """.replace("%%", "%"))

    def action_open_guide(self):
        return self.env["nffcd.funding.contract"]._nffcd_open_guide("doc_funding_programme_accounts")
