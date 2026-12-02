"""Provisions & bad debts «المخصص والديون المعدومة» (P4a-2 step 7, customer procedure p.8–9).

Provision (automatic): a programme contract (frozen ``terms_id``) gets a provision of
``terms.provision_rate`` % (default 100 %) of its principal still due as soon as
 - a first-instance judgment date is recorded (``terms.provision_on_judgment``), or
 - its oldest unpaid instalment is ``terms.provision_months`` months late (default 24).
The daily cron keeps the provision equal to rate × principal due: increase
Dr impairment expense / Cr provision; collections release it Dr provision / Cr recovery income.

Settlement «تسوية» (Higher Committee) and write-off «إعدام الدين» (Higher Committee → board),
both through Authority. On approval the whole debt leaves the books: Dr provision (up to its
balance) + Dr impairment expense / Cr loans (unbilled principal) + Cr association (open
invoices, reconciled). A settlement keeps the agreed amount on the loans account and bills it once.
Contracts without a programme copy are never touched.
"""

from dateutil.relativedelta import relativedelta

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

PROVISION_REASONS = [("judgment", "حكم أول درجة"), ("overdue", "تأخير طويل")]
BAD_DEBT_KINDS = [("settlement", "تسوية مع الجمعية"), ("writeoff", "إعدام الدين")]
STATES = [
    ("draft", "مسودة"),
    ("pending", "عند الاعتماد"),
    ("done", "تم"),
    ("cancel", "ملغي"),
]
OPEN_CONTRACT_STATES = ("active", "terminated")


class NffcdFundingContractProvision(models.Model):
    _inherit = "nffcd.funding.contract"

    judgment_date = fields.Date(
        string="تاريخ حكم أول درجة", tracking=True, copy=False,
        help="اكتب تاريخ الحكم لما يصدر؛ المخصص بيتعمل لوحده بنسبة البرنامج.")
    provision_date = fields.Date(string="تاريخ تكوين المخصص", readonly=True, copy=False)
    provision_reason = fields.Selection(PROVISION_REASONS, string="سبب المخصص", readonly=True, copy=False)
    provision_amount = fields.Monetary(string="المخصص المكوَّن", readonly=True, copy=False)
    provision_move_ids = fields.Many2many("account.move", "nffcd_funding_provision_move_rel", "contract_id", "move_id",
                                          string="قيود المخصص", readonly=True, copy=False)
    bad_debt_ids = fields.One2many("nffcd.funding.bad.debt", "contract_id", string="التسويات والإعدام", copy=False)
    bad_debt_count = fields.Integer(compute="_compute_bad_debt")
    debt_principal = fields.Monetary(string="أصل الدين المستحق", compute="_compute_bad_debt")

    @api.depends("bad_debt_ids", "line_ids.invoice_id", "provision_amount")
    def _compute_bad_debt(self):
        for contract in self:
            contract.bad_debt_count = len(contract.bad_debt_ids)
            contract.debt_principal = contract._nffcd_debt_principal() if contract.id else 0.0

    # ------------------------------------------------------------------ debt
    def _nffcd_unbilled_lines(self):
        """Instalments not billed yet of disbursed tranches (not terminated / settled)."""
        self.ensure_one()
        return self.line_ids.filtered(
            lambda l: not l.invoice_id and not l.bad_debt_id and l.state != "terminated"
            and (not l.tranche_id or l.tranche_id.state != "planned"))

    def _nffcd_open_invoices(self):
        self.ensure_one()
        return self._invoices().filtered(lambda m: m.amount_residual > 0)

    def _nffcd_debt_principal(self):
        """Principal still owed: unbilled principal + principal part of unpaid invoices.

        Instalment invoice → min(principal, residual); penalty invoice → 0; settlement
        line → 0 (already out of the loans); any other contract invoice (termination) → residual.
        """
        self.ensure_one()
        total = sum(self._nffcd_unbilled_lines().mapped("principal"))
        by_invoice = {line.invoice_id.id: line for line in self.all_line_ids if line.invoice_id}
        penalties = self.penalty_ids.invoice_id
        for invoice in self._nffcd_open_invoices():
            line = by_invoice.get(invoice.id)
            if invoice in penalties or (line and line.bad_debt_id):
                continue
            total += min(line.principal, invoice.amount_residual) if line else invoice.amount_residual
        return self._round(total)

    def _nffcd_debt_total(self):
        self.ensure_one()
        return self._round(sum(self._nffcd_unbilled_lines().mapped("principal"))
                           + sum(self._nffcd_open_invoices().mapped("amount_residual")))

    # ------------------------------------------------------------------ provision
    def _nffcd_provision_trigger(self, today):
        """'judgment' / 'overdue' / False, from the contract's frozen programme numbers."""
        self.ensure_one()
        terms = self.terms_id
        if not terms or self.state not in OPEN_CONTRACT_STATES:
            return False
        if terms.provision_on_judgment and self.judgment_date and self.judgment_date <= today:
            return "judgment"
        if terms.provision_months:
            open_invoices = self._nffcd_open_invoices()
            if open_invoices:
                oldest = min(open_invoices.mapped(lambda m: m.invoice_date_due or m.invoice_date))
                if today >= oldest + relativedelta(months=terms.provision_months):
                    return "overdue"
        return False

    def _nffcd_provision_journal(self):
        self.ensure_one()
        journal = self.env["account.journal"].sudo().search([
            ("type", "=", "general"), ("company_id", "=", self.company_id.id)], limit=1)
        if not journal:
            raise UserError(_("المشكلة: مفيش يومية «قيود متنوعة» في %s لقيد المخصص.\n"
                              "الحل: المحاسبة ← الإعدادات ← اليوميات: أنشئ يومية من نوع «متنوعة».",
                              self.company_id.display_name))
        return journal

    def _nffcd_post_entry(self, ref, lines, date):
        """Post one journal entry; ``lines`` = [(label, account, debit, credit)]."""
        self.ensure_one()
        analytic = self._nffcd_analytic_distribution()
        move = self.env["account.move"].sudo().with_company(self.company_id).create({
            "move_type": "entry",
            "nffcd_funding_contract_id": self.id,
            "journal_id": self._nffcd_provision_journal().id,
            "company_id": self.company_id.id,
            "date": date,
            "ref": ref,
            "line_ids": [Command.create({
                "name": label, "account_id": account.id, "partner_id": self.partner_id.id,
                "debit": debit, "credit": credit,
                "analytic_distribution": analytic if account.account_type.startswith(("expense", "income")) else False,
            }) for label, account, debit, credit in lines if debit or credit],
        })
        move.with_context(citadel_business_action=True)._post(soft=False)
        return move

    def _nffcd_update_provision(self, today=None):
        """Create / adjust / release the provision so it equals rate × principal due."""
        today = today or fields.Date.context_today(self)
        for contract in self.filtered("terms_id"):
            reason = contract.provision_reason
            if not contract.provision_date:
                reason = contract._nffcd_provision_trigger(today)
                if not reason:
                    continue
            rate = contract.terms_id.provision_rate
            target = contract._round(contract._nffcd_debt_principal() * rate / 100.0) \
                if contract.state in OPEN_CONTRACT_STATES else 0.0
            diff = contract._round(target - contract.provision_amount)
            values = {}
            if not contract.provision_date:
                values.update(provision_date=today, provision_reason=reason)
            if not contract.currency_id.is_zero(diff):
                provision, expense, income = contract.company_id._nffcd_funding_provision_accounts()
                label = _("مخصص اضمحلال - %s", contract.name)
                if diff > 0:
                    lines = [(label, expense, diff, 0.0), (label, provision, 0.0, diff)]
                else:
                    lines = [(label, provision, -diff, 0.0), (_("رد اضمحلال - %s", contract.name), income, 0.0, -diff)]
                move = contract._nffcd_post_entry(label, lines, today)
                values.update(provision_amount=target, provision_move_ids=[Command.link(move.id)])
                if values.get("provision_date"):
                    why = dict(PROVISION_REASONS)[reason]
                    contract.message_post(body=_(
                        "اتكوّن مخصص اضمحلال %(amount)s (%(rate)s%% من أصل الدين) بسبب: %(why)s. القيد %(move)s.",
                        amount=contract.currency_id.format(diff), rate="{:g}".format(rate), why=why, move=move.name))
                else:
                    contract.message_post(body=_(
                        "اتعدّل المخصص إلى %(amount)s (القيد %(move)s).",
                        amount=contract.currency_id.format(target), move=move.name))
            if values:
                contract.with_context(nffcd_funding_internal=True).write(values)
        return True

    def write(self, vals):
        result = super().write(vals)
        if "judgment_date" in vals and not self.env.context.get("nffcd_funding_internal"):
            self.sudo().filtered("judgment_date")._nffcd_update_provision()
        return result

    @api.model
    def _cron_nffcd_funding_daily(self):
        result = super()._cron_nffcd_funding_daily()
        today = fields.Date.context_today(self)
        contracts = self.sudo().search([
            ("terms_id", "!=", False),
            "|", ("state", "in", OPEN_CONTRACT_STATES),
            "&", ("provision_amount", "!=", 0), ("state", "=", "closed"),
        ])
        for contract in contracts:
            contract.with_company(contract.company_id)._nffcd_update_provision(today)
        return result

    # ------------------------------------------------------------------ buttons
    def action_bad_debt(self):
        """«تسوية / إعدام الدين»: open (or create) the one open card of this contract."""
        self.ensure_one()
        open_one = self.bad_debt_ids.filtered(lambda r: r.state in ("draft", "pending"))[:1]
        record = open_one or self.env["nffcd.funding.bad.debt"].create({"contract_id": self.id})
        return {
            "type": "ir.actions.act_window",
            "name": _("تسوية / إعدام الدين"),
            "res_model": "nffcd.funding.bad.debt",
            "res_id": record.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_view_bad_debts(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("التسويات والإعدام"),
            "res_model": "nffcd.funding.bad.debt",
            "view_mode": "list,form",
            "domain": [("contract_id", "=", self.id)],
            "context": {"create": False},
        }

    def action_view_provision_moves(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("قيود المخصص"),
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", (self.provision_move_ids | self.bad_debt_ids.move_id).ids)],
            "context": {"create": False},
        }


class NffcdFundingLineBadDebt(models.Model):
    _inherit = "nffcd.funding.line"

    bad_debt_id = fields.Many2one("nffcd.funding.bad.debt", string="تسوية", readonly=True, copy=False,
                                  ondelete="set null")


class NffcdFundingBadDebt(models.Model):
    _name = "nffcd.funding.bad.debt"
    _description = "تسوية أو إعدام دين تمويل"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "date desc, id desc"

    _citadel_guard_fields = {"contract_id", "kind", "settled_amount", "date"}
    _citadel_auto_execute = True

    name = fields.Char(compute="_compute_name")
    contract_id = fields.Many2one("nffcd.funding.contract", string="العقد", required=True, ondelete="cascade",
                                  index=True)
    company_id = fields.Many2one(related="contract_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="contract_id.currency_id")
    partner_id = fields.Many2one(related="contract_id.partner_id", store=True, string="الجمعية")
    kind = fields.Selection(BAD_DEBT_KINDS, string="الإجراء", required=True, default="settlement", tracking=True,
                            help="تسوية: الجمعية هتدفع مبلغ متفق عليه والباقي يتشال (اللجنة العليا).\n"
                                 "إعدام: الدين كله يتشال بعد ما الإجراءات القضائية خلصت (اللجنة العليا ثم مجلس الأمناء).")
    date = fields.Date(string="التاريخ", required=True, default=fields.Date.context_today)
    settled_amount = fields.Monetary(string="مبلغ التسوية", tracking=True,
                                     help="المبلغ اللي الجمعية وافقت تدفعه؛ بيطلع عليها فاتورة واحدة.")
    reason = fields.Text(string="ملاحظات")
    state = fields.Selection(STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False)

    debt_total = fields.Monetary(string="إجمالي المديونية", compute="_compute_amounts")
    debt_principal = fields.Monetary(string="منها أصل", compute="_compute_amounts")
    provision_amount = fields.Monetary(string="المخصص المكوَّن", compute="_compute_amounts")
    loss_amount = fields.Monetary(string="المبلغ اللي هيتشال", compute="_compute_amounts")
    from_provision = fields.Monetary(string="يتغطى من المخصص", compute="_compute_amounts")
    expense_amount = fields.Monetary(string="خسارة إضافية (مصروف)", compute="_compute_amounts")
    applied_values = fields.Json(readonly=True, copy=False)
    move_id = fields.Many2one("account.move", string="قيد التسوية / الإعدام", readonly=True, copy=False)
    invoice_id = fields.Many2one("account.move", string="فاتورة التسوية", readonly=True, copy=False)

    _settled_positive = models.Constraint("CHECK(settled_amount >= 0)", "مبلغ التسوية مايبقاش بالسالب.")

    @api.depends("kind", "contract_id.name")
    def _compute_name(self):
        kinds = dict(BAD_DEBT_KINDS)
        for record in self:
            record.name = "%s %s" % (kinds.get(record.kind, ""), record.contract_id.name or "")

    @api.depends("contract_id", "kind", "settled_amount", "state", "applied_values")
    def _compute_amounts(self):
        for record in self:
            if record.state == "done" and record.applied_values:
                record.update(record.applied_values)  # frozen at approval
                continue
            contract = record.contract_id
            total = contract._nffcd_debt_total() if contract else 0.0
            settled = record.settled_amount if record.kind == "settlement" else 0.0
            loss = max(total - settled, 0.0)
            provision = contract.provision_amount if contract else 0.0
            covered = min(provision, loss)
            record.update({
                "debt_total": total,
                "debt_principal": contract._nffcd_debt_principal() if contract else 0.0,
                "provision_amount": provision,
                "loss_amount": loss,
                "from_provision": covered,
                "expense_amount": loss - covered,
            })

    def write(self, vals):
        if {"contract_id", "kind", "settled_amount", "date"} & set(vals) \
                and self.filtered(lambda r: r.state != "draft") and not self.env.context.get("nffcd_funding_internal"):
            raise UserError(_("المشكلة: لا يمكن التعديل بعد الإرسال للاعتماد.\n"
                              "الحل: اضغط «رجوع للمسودة» بعد قرار المعتمد، أو ألغِه وابدأ من جديد."))
        return super().write(vals)

    def action_open_guide(self):
        return self.env["nffcd.funding.contract"]._nffcd_open_guide("doc_funding_provision")

    # ------------------------------------------------------------------ approval
    def _citadel_authority_document_type(self):
        self.ensure_one()
        return "funding_writeoff" if self.kind == "writeoff" else "funding_settlement"

    def _citadel_authority_amount(self):
        return self.loss_amount

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({"contract_id": self.contract_id.id, "kind": self.kind,
                       "settled_amount": self.settled_amount, "date": fields.Date.to_string(self.date)})
        return values

    def _check_can_apply(self):
        self.ensure_one()
        contract = self.contract_id
        if not contract.terms_id or contract.state not in OPEN_CONTRACT_STATES:
            raise UserError(_("المشكلة: العقد ده مش ساري/مفسوخ أو مش على برنامج تمويل.\n"
                              "الحل: التسوية والإعدام لعقود البرامج السارية أو المفسوخة بس."))
        if not contract.provision_date:
            raise UserError(_(
                "المشكلة: الدين لسه مالوش مخصص (مفيش حكم أول درجة ولا تأخير %s شهر).\n"
                "الحل: سجّل «تاريخ حكم أول درجة» في العقد، أو استنى لحد ما المخصص يتعمل لوحده.",
                contract.terms_id.provision_months))
        if not self.debt_total:
            raise UserError(_("المشكلة: مفيش مديونية على العقد.\nالحل: مفيش حاجة تتسوى."))
        if self.kind == "settlement" and not (0 < self.settled_amount < self.debt_total):
            raise UserError(_("المشكلة: مبلغ التسوية لازم يكون أكبر من صفر وأقل من المديونية (%s).\n"
                              "الحل: اكتب المبلغ اللي الجمعية وافقت تدفعه.",
                              contract.currency_id.format(self.debt_total)))

    def action_submit(self):
        for record in self.filtered(lambda r: r.state == "draft"):
            record._check_can_apply()
            other = record.contract_id.bad_debt_ids.filtered(lambda r: r != record and r.state == "pending")
            if other:
                raise UserError(_("المشكلة: فيه طلب تسوية/إعدام تاني للعقد ده عند الاعتماد.\nالحل: استنى قراره."))
            if not record._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._nffcd_funding_default_policy(
                    record._citadel_authority_document_type(), record.company_id)
            record._citadel_authority_start(require_policy=True)
            record.with_context(nffcd_funding_internal=True).state = "pending"
        return True

    def _citadel_authority_on_final_approval(self):
        for record in self.filtered(lambda r: r.state == "pending"):
            record._apply()
            record._citadel_authority_complete()
        return True

    def action_back_to_draft(self):
        for record in self.filtered(lambda r: r.state == "pending"):
            if record.citadel_authority_state == "pending":
                raise UserError(_("المشكلة: الطلب لسه عند الاعتماد.\nالحل: استنى قرار المعتمد."))
            record._citadel_authority_cancel_open()
            record.with_context(nffcd_funding_internal=True).state = "draft"
        return True

    def action_cancel(self):
        for record in self.filtered(lambda r: r.state in ("draft", "pending")):
            record._citadel_authority_cancel_open()
            record.with_context(nffcd_funding_internal=True).state = "cancel"
        return True

    def _apply(self):
        self.ensure_one()
        self._check_can_apply()
        contract = self.contract_id
        applied = {name: self[name] for name in (
            "debt_total", "debt_principal", "provision_amount", "loss_amount", "from_provision", "expense_amount")}
        loans = contract._nffcd_funding_accounts()[0]
        provision, expense, _income = contract.company_id._nffcd_funding_provision_accounts()
        unbilled = contract._nffcd_unbilled_lines()
        invoices = contract._nffcd_open_invoices()
        label = "%s - %s" % (dict(BAD_DEBT_KINDS)[self.kind], contract.name)
        lines = [(label, provision, self.from_provision, 0.0), (label, expense, self.expense_amount, 0.0),
                 (_("أصل غير مفوتر - %s", label), loans, 0.0, contract._round(sum(unbilled.mapped("principal"))))]
        if self.kind == "settlement":
            # The agreed amount stays owed: it goes back to the loans account and is billed once below.
            lines.append((_("مبلغ التسوية - %s", contract.name), loans, self.settled_amount, 0.0))
        receivable_lines = []
        for invoice in invoices:
            open_lines = invoice.line_ids.filtered(
                lambda l: l.account_id.account_type == "asset_receivable" and not l.reconciled)
            receivable_lines.append(open_lines)
            lines.append((_("%(label)s - %(invoice)s", label=label, invoice=invoice.name),
                          open_lines[:1].account_id, 0.0, invoice.amount_residual))
        move = contract._nffcd_post_entry(label, lines, self.date)
        for open_lines in receivable_lines:
            counterpart = move.line_ids.filtered(
                lambda l: l.account_id == open_lines[:1].account_id and not l.reconciled and l.credit
                and contract.currency_id.compare_amounts(l.credit, sum(open_lines.mapped("amount_residual"))) == 0)[:1]
            (open_lines | counterpart).reconcile()
        # Undisbursed / unbilled instalments end here; vault cheques go back to the association.
        closed_lines = contract.line_ids.filtered(lambda l: not l.invoice_id)
        self.env["nffcd.funding.cheque"].sudo().search([
            ("line_id", "in", closed_lines.ids), ("state", "=", "vault")]).unlink()
        closed_lines.write({"rescheduled": True})
        contract.tranche_ids.filtered(lambda t: t.state == "planned").unlink()
        invoice = self.env["account.move"]
        if self.kind == "settlement":
            invoice_label = _("تسوية مديونية - %s", contract.name)
            invoice = self.env["account.move"].sudo().with_company(contract.company_id).create(
                contract._invoice_vals([(invoice_label, loans, self.settled_amount)], self.date, invoice_label))
            invoice.with_context(citadel_business_action=True)._post(soft=False)
            number = max(contract.all_line_ids.mapped("number") or [0]) + 1
            self.env["nffcd.funding.line"].sudo().create({
                "contract_id": contract.id, "version": contract.schedule_version, "number": number,
                "date": self.date, "opening_balance": self.settled_amount, "installment": self.settled_amount,
                "principal": self.settled_amount, "interest": 0.0, "closing_balance": 0.0,
                "invoice_id": invoice.id, "bad_debt_id": self.id,
            })
        self.with_context(nffcd_funding_internal=True).write({
            "state": "done", "move_id": move.id, "invoice_id": invoice.id, "applied_values": applied})
        contract.with_context(nffcd_funding_internal=True).provision_amount = contract._round(
            contract.provision_amount - self.from_provision)
        if self.kind == "writeoff":
            contract.with_context(nffcd_funding_internal=True).state = "closed"
        contract._nffcd_update_provision(self.date)  # release what is left of the provision
        contract.message_post(body=_(
            "اتعمدت %(kind)s: اتشال %(loss)s (من المخصص %(covered)s + مصروف %(expense)s). القيد %(move)s.%(extra)s",
            kind=dict(BAD_DEBT_KINDS)[self.kind], loss=contract.currency_id.format(self.loss_amount),
            covered=contract.currency_id.format(self.from_provision),
            expense=contract.currency_id.format(self.expense_amount), move=move.name,
            extra=_(" فاتورة التسوية %s مستنية «تسجيل سداد».", invoice.name) if invoice else ""))
        return True
