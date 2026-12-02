"""Upper Egypt poverty-reduction model «منحة مشروطة / عقد إسناد» (P4a-2 Phase B step 2, customer procedure p.10-12).

A programme with ``conditional_grant`` pays the association a conditional grant, not a loan:
 - every tranche (and every additional funding = contract annex) posts Dr «احتياطي دعم الجمعيات»
   (308) / Cr bank; there is no repayment schedule, no instalments, no early repayment;
 - «تحصيل نسبة المؤسسة»: ``terms.interest_share_rate`` % (default 2) of the amount granted,
   draft inbound payment Dr bank / Cr «إيراد نسبة المؤسسة من الجمعيات» (457003);
 - idle funds: the regional office records the association's loan bank balance each month; when it
   stays above ``terms.idle_limit`` (150,000) for more than ``terms.idle_months`` (3) the funding
   managers get an alert, and «سحب أموال غير مستغلة» goes to the Higher Committee (Authority
   ``funding_withdraw``); after approval a draft inbound payment Dr bank / Cr reserve is prepared.
Every number comes from the contract's frozen programme copy (``contract._terms()``).
"""

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.tools.misc import format_date
from odoo.exceptions import UserError

MOVE_TYPES = [
    ("share", "تحصيل نسبة المؤسسة من العائد"),
    ("withdraw", "سحب أموال غير مستغلة"),
]
MOVE_STATES = [
    ("draft", "مسودة"),
    ("pending", "عند اللجنة العليا"),
    ("approved", "معتمد - التحصيل عند المالية"),
    ("done", "اتحصّل"),
    ("cancel", "ملغي"),
]
OPEN_MOVE_STATES = ("draft", "pending", "approved")


class NffcdFundingContractPoverty(models.Model):
    _inherit = "nffcd.funding.contract"

    is_conditional_grant = fields.Boolean(string="منحة مشروطة", compute="_compute_is_conditional_grant")
    bank_balance_ids = fields.One2many("nffcd.funding.bank.balance", "contract_id", string="رصيد بنك القروض",
                                       copy=False)
    grant_move_ids = fields.One2many("nffcd.funding.grant.move", "contract_id", string="حركات المنحة", copy=False)
    grant_move_count = fields.Integer(compute="_compute_poverty_totals")
    withdrawn_amount = fields.Monetary(string="المسحوب من الجمعية", compute="_compute_poverty_totals")
    net_grant_amount = fields.Monetary(string="صافي المنحة عند الجمعية", compute="_compute_poverty_totals")
    idle_since = fields.Date(string="أموال راكدة من", compute="_compute_idle",
                             help="رصيد بنك القروض فوق الحد من التاريخ ده لحد آخر رصيد.")
    idle_alert = fields.Boolean(string="أموال راكدة", compute="_compute_idle")

    @api.depends("programme_id", "terms_id")
    def _compute_is_conditional_grant(self):
        for contract in self:
            contract.is_conditional_grant = bool((contract.terms_id or contract.programme_id).conditional_grant)

    @api.depends("grant_move_ids.state", "grant_move_ids.amount", "disbursed_amount")
    def _compute_poverty_totals(self):
        for contract in self:
            withdrawn = sum(contract.grant_move_ids.filtered(
                lambda m: m.move_type == "withdraw" and m.state == "done").mapped("amount"))
            contract.grant_move_count = len(contract.grant_move_ids)
            contract.withdrawn_amount = withdrawn
            contract.net_grant_amount = contract.disbursed_amount - withdrawn

    @api.depends("bank_balance_ids.balance", "bank_balance_ids.date", "terms_id", "programme_id", "state")
    def _compute_idle(self):
        today = fields.Date.context_today(self)
        for contract in self:
            since = contract._nffcd_idle_since(today)
            contract.idle_since = since
            contract.idle_alert = bool(since)

    def _nffcd_idle_since(self, today):
        """First date of the latest unbroken run of balances above the limit, if it lasted long enough."""
        self.ensure_one()
        terms = self._terms()
        if self.state != "active" or not terms or not terms.conditional_grant or not terms.idle_limit:
            return False
        since = False
        for record in self.bank_balance_ids.sorted("date", reverse=True):
            if self.currency_id.compare_amounts(record.balance, terms.idle_limit) <= 0:
                break
            since = record.date
        if since and since + relativedelta(months=terms.idle_months) < today:
            return since
        return False

    @api.depends("programme_id", "terms_id")
    def _compute_programme_summary(self):
        super()._compute_programme_summary()
        for contract in self:
            p = contract.terms_id or contract.programme_id
            if p.conditional_grant:
                contract.programme_summary = _(
                    "منحة مشروطة من غير أقساط — نسبة المؤسسة %(rate)s%% — سحب الأموال لو رصيد البنك فوق %(limit)s أكتر من %(months)s شهور",
                    rate=f"{p.interest_share_rate:g}", limit="{:,.0f}".format(p.idle_limit), months=p.idle_months)

    # ------------------------------------------------------------------ engine hooks
    def _nffcd_disburse_account(self):
        if self._terms() and self._terms().conditional_grant:
            return self.company_id._nffcd_funding_poverty_accounts()[0]
        return super()._nffcd_disburse_account()

    def _programme_lines(self):
        if self._terms().conditional_grant:
            return []  # conditional grant: no repayment schedule
        return super()._programme_lines()

    def _render_schedule_preview(self, terms):
        if not terms.conditional_grant:
            return super()._render_schedule_preview(terms)
        return Markup('<div class="alert alert-info mb-0 o_nffcd_schedule_preview">%s</div>') % _(
            "منحة مشروطة (عقد إسناد): المبلغ %(amount)s بيتصرف للجمعية من غير جدول سداد. "
            "المؤسسة بتحصّل %(rate)s%% من الجمعية، وبتسحب الأموال لو رصيد بنك القروض فضل فوق %(limit)s أكتر من %(months)s شهور.",
            amount="{:,.2f}".format(self.amount), rate=f"{terms.interest_share_rate:g}",
            limit="{:,.0f}".format(terms.idle_limit), months=terms.idle_months)

    # ------------------------------------------------------------------ buttons
    def _check_conditional_active(self):
        self.ensure_one()
        if self.state != "active" or not self.is_conditional_grant:
            raise UserError(_("المشكلة: الزرار ده لعقود المنحة المشروطة السارية بس.\n"
                              "الحل: افتح عقد سارٍ على برنامج «منحة مشروطة»."))

    def action_additional_funding(self):
        """«تمويل إضافي»: a new tranche on the running contract (= contract annex)."""
        self.ensure_one()
        self._check_conditional_active()
        return {
            "type": "ir.actions.act_window",
            "name": _("تمويل إضافي (ملحق عقد)"),
            "res_model": "nffcd.funding.tranche",
            "view_mode": "form",
            "views": [(self.env.ref("nffcd_funding.view_funding_tranche_additional_form").id, "form")],
            "target": "new",
            "context": {"default_contract_id": self.id},
        }

    def _open_grant_move(self, move_type):
        self.ensure_one()
        self._check_conditional_active()
        move = self.grant_move_ids.filtered(lambda m: m.move_type == move_type and m.state == "draft")[:1] \
            or self.env["nffcd.funding.grant.move"].create({"contract_id": self.id, "move_type": move_type})
        return {
            "type": "ir.actions.act_window",
            "name": dict(MOVE_TYPES)[move_type],
            "res_model": "nffcd.funding.grant.move",
            "res_id": move.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_interest_share(self):
        return self._open_grant_move("share")

    def action_withdraw_idle(self):
        return self._open_grant_move("withdraw")

    def action_view_grant_moves(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_funding.action_funding_grant_move")
        action["domain"] = [("contract_id", "=", self.id)]
        action["context"] = {"create": False}
        return action

    # ------------------------------------------------------------------ alerts
    def _nffcd_refresh_alerts(self, today=None):
        result = super()._nffcd_refresh_alerts(today)
        today = today or fields.Date.context_today(self)
        for contract in self.sudo():
            since = contract._nffcd_idle_since(today)
            open_withdraw = contract.grant_move_ids.filtered(
                lambda m: m.move_type == "withdraw" and m.state in OPEN_MOVE_STATES)
            terms = contract._terms()
            contract._nffcd_set_alert(
                "idle", bool(since) and not open_withdraw, _("أموال راكدة: %s", contract.partner_id.name),
                since and _("رصيد بنك القروض فوق %(limit)s من %(since)s (أكتر من %(months)s شهور). "
                            "افتح العقد واضغط «سحب أموال غير مستغلة».",
                            limit="{:,.0f}".format(terms.idle_limit), since=format_date(self.env, since),
                            months=terms.idle_months) or "",
                users=contract._nffcd_funding_managers())
        return result


class NffcdFundingBankBalance(models.Model):
    _name = "nffcd.funding.bank.balance"
    _description = "رصيد بنك قروض الجمعية الشهري"
    _order = "date desc, id desc"

    contract_id = fields.Many2one("nffcd.funding.contract", string="العقد", required=True, ondelete="cascade",
                                  index=True)
    company_id = fields.Many2one(related="contract_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="contract_id.currency_id")
    date = fields.Date(string="تاريخ الرصيد", required=True, default=fields.Date.context_today)
    balance = fields.Monetary(string="رصيد بنك القروض", required=True)
    note = fields.Char(string="ملاحظة")

    _balance_positive = models.Constraint("CHECK(balance >= 0)", "الرصيد لازم يكون صفر أو أكتر.")


class NffcdFundingGrantMove(models.Model):
    _name = "nffcd.funding.grant.move"
    _description = "حركة منحة مشروطة"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "date desc, id desc"

    _citadel_guard_fields = {"contract_id", "amount", "date"}
    _citadel_auto_execute = True

    name = fields.Char(compute="_compute_name")
    move_type = fields.Selection(MOVE_TYPES, string="النوع", required=True, default="share", readonly=True)
    contract_id = fields.Many2one("nffcd.funding.contract", string="العقد", required=True, ondelete="cascade",
                                  index=True, readonly=True)
    company_id = fields.Many2one(related="contract_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="contract_id.currency_id")
    partner_id = fields.Many2one(related="contract_id.partner_id", store=True, string="الجمعية")
    date = fields.Date(string="التاريخ", required=True, default=fields.Date.context_today)
    base_amount = fields.Monetary(string="المبلغ الممنوح للجمعية", compute="_compute_base", store=True,
                                  readonly=False, help="النسبة بتتحسب على المبلغ ده.")
    rate = fields.Float(string="النسبة %", compute="_compute_base", store=True)
    amount = fields.Monetary(string="المبلغ", compute="_compute_amount", store=True, readonly=False, tracking=True)
    idle_balance = fields.Monetary(string="آخر رصيد لبنك القروض", compute="_compute_base", store=True)
    note = fields.Text(string="ملاحظات")
    state = fields.Selection(MOVE_STATES, string="الحالة", default="draft", required=True, tracking=True, copy=False)
    payment_id = fields.Many2one("account.payment", string="دفعة التحصيل", readonly=True, copy=False)

    _amount_positive = models.Constraint("CHECK(amount >= 0)", "المبلغ لازم يكون صفر أو أكتر.")

    @api.depends("contract_id.name", "move_type")
    def _compute_name(self):
        labels = dict(MOVE_TYPES)
        for move in self:
            move.name = "%s - %s" % (labels.get(move.move_type, ""), move.contract_id.name or "")

    @api.depends("contract_id", "move_type")
    def _compute_base(self):
        for move in self:
            contract = move.contract_id
            terms = contract._terms() if contract else False
            latest = contract.bank_balance_ids.sorted("date", reverse=True)[:1] if contract else False
            move.base_amount = contract.net_grant_amount if contract else 0.0
            move.rate = terms.interest_share_rate if terms and move.move_type == "share" else 0.0
            move.idle_balance = latest.balance if latest else 0.0

    @api.depends("base_amount", "rate", "idle_balance", "move_type")
    def _compute_amount(self):
        for move in self:
            contract = move.contract_id
            if not contract:
                move.amount = 0.0
            elif move.move_type == "share":
                move.amount = contract.currency_id.round(move.base_amount * move.rate / 100.0)
            else:
                limit = contract._terms().idle_limit if contract._terms() else 0.0
                move.amount = max(move.idle_balance - limit, 0.0)

    def write(self, vals):
        if {"amount", "date", "base_amount"} & set(vals) and self.filtered(lambda m: m.state != "draft") \
                and not self.env.context.get("nffcd_funding_internal"):
            raise UserError(_("المشكلة: لا يمكن التعديل بعد التسجيل.\nالحل: اضغط «إلغاء» واعمل حركة جديدة."))
        return super().write(vals)

    def action_open_guide(self):
        return self.env["nffcd.funding.contract"]._nffcd_open_guide("doc_funding_poverty")

    # ------------------------------------------------------------------ approval (withdrawal only)
    def _citadel_authority_document_type(self):
        return "funding_withdraw"

    def _citadel_authority_amount(self):
        return self.amount

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        values.update({"contract_id": self.contract_id.id, "amount": self.amount,
                       "date": fields.Date.to_string(self.date)})
        return values

    def _check_can_submit(self):
        self.ensure_one()
        self.contract_id._check_conditional_active()
        if self.currency_id.compare_amounts(self.amount, 0) <= 0:
            raise UserError(_("المشكلة: المبلغ صفر.\nالحل: اكتب المبلغ في خانة «المبلغ»."))
        if self.move_type == "withdraw" and self.currency_id.compare_amounts(
                self.amount, self.contract_id.net_grant_amount) > 0:
            raise UserError(_("المشكلة: مبلغ السحب أكبر من صافي المنحة عند الجمعية (%s).\nالحل: قلّل المبلغ.",
                              self.currency_id.format(self.contract_id.net_grant_amount)))

    def action_submit(self):
        """Share → collection payment at once; withdrawal → Higher Committee first."""
        for move in self.filtered(lambda m: m.state == "draft"):
            move._check_can_submit()
            if move.move_type == "share":
                move._create_payment()
                continue
            if not move._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._nffcd_funding_default_policy("funding_withdraw", move.company_id)
            move._citadel_authority_start(require_policy=True)
            move.with_context(nffcd_funding_internal=True).state = "pending"
        return True

    def _citadel_authority_on_final_approval(self):
        for move in self.filtered(lambda m: m.state == "pending"):
            move._create_payment()
            move._citadel_authority_complete()
        return True

    def action_back_to_draft(self):
        for move in self.filtered(lambda m: m.state == "pending"):
            if move.citadel_authority_state == "pending":
                raise UserError(_("المشكلة: الطلب لسه عند اللجنة العليا.\nالحل: استنى قرار اللجنة."))
            move._citadel_authority_cancel_open()
            move.with_context(nffcd_funding_internal=True).state = "draft"
        return True

    def action_cancel(self):
        for move in self.filtered(lambda m: m.state in ("draft", "pending", "approved")):
            if move.payment_id and move.payment_id.state not in ("draft", "canceled"):
                raise UserError(_("المشكلة: المالية رحّلت دفعة التحصيل.\nالحل: لازم المالية تلغي الدفعة الأول."))
            if move.payment_id.state == "draft":
                move.payment_id.sudo().action_cancel()
            move._citadel_authority_cancel_open()
            move.with_context(nffcd_funding_internal=True).state = "cancel"
        return True

    def action_view_payment(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("دفعة التحصيل"),
            "res_model": "account.payment",
            "res_id": self.payment_id.id,
            "view_mode": "form",
            "target": "current",
        }

    def _create_payment(self):
        """Draft inbound payment Dr bank / Cr share income (share) or reserve (withdrawal); finance posts it."""
        self.ensure_one()
        contract = self.contract_id
        company = contract.company_id
        label = dict(MOVE_TYPES)[self.move_type]
        payment = self.env["account.payment"].sudo().with_company(company).create({
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": contract.partner_id.id,
            "amount": self.amount,
            "currency_id": contract.currency_id.id,
            "date": fields.Date.context_today(self),
            "journal_id": company._nffcd_funding_bank_journal().id,
            "memo": "%s - %s" % (label, contract.name),
            "nffcd_funding_grant_move_id": self.id,
        })
        payment.destination_account_id = self._nffcd_account()
        self.with_context(nffcd_funding_internal=True).write({"payment_id": payment.id, "state": "approved"})
        self.message_post(body=_("اتعملت دفعة تحصيل %s بانتظار ترحيل المالية.", contract.currency_id.format(self.amount)))

    def _nffcd_account(self):
        reserve, share = self.company_id._nffcd_funding_poverty_accounts()
        return share if self.move_type == "share" else reserve


class AccountPaymentPoverty(models.Model):
    _inherit = "account.payment"

    nffcd_funding_grant_move_id = fields.Many2one("nffcd.funding.grant.move", string="حركة منحة مشروطة",
                                                  readonly=True, copy=False, index=True)

    @api.depends("nffcd_funding_grant_move_id")
    def _compute_destination_account_id(self):
        super()._compute_destination_account_id()
        for payment in self.filtered("nffcd_funding_grant_move_id"):
            payment.destination_account_id = payment.nffcd_funding_grant_move_id._nffcd_account()

    def action_post(self):
        result = super().action_post()
        moves = self.filtered(lambda p: p.state != "draft").nffcd_funding_grant_move_id
        moves.filtered(lambda m: m.state == "approved").with_context(nffcd_funding_internal=True).write(
            {"state": "done"})
        return result
