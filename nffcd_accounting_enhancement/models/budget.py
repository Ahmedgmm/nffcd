from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import format_amount

from odoo.addons.eh_account_budget_pro.models.budget_commitment import (
    EH_BUDGET_COMMITMENT_CAPABILITY,
    _CAPABILITY_CONTEXT_KEY,
)

OVERRUN_GROUP = 'nffcd_accounting_enhancement.group_budget_overrun_approver'


def _nffcd_refresh_availability(env, budget_lines):
    """Actuals are SQL over posted lines and not stored: flush, then drop cache."""
    if not budget_lines:
        return
    env['account.move.line'].flush_model()
    env['eh.budget.commitment'].flush_model()
    lines = env['eh.budget.line'].sudo().browse([line.id for line in budget_lines])
    lines.invalidate_recordset(['actual_amount', 'normalised_actual_amount',
                                'committed_amount', 'available_amount'])


class EhBudget(models.Model):
    _inherit = 'eh.budget.budget'

    # NFFCD rule (2026-11-29): budgets block overruns by default.
    overrun_policy = fields.Selection(default='block')

    def nffcd_department_summary(self):
        """Budget vs billed per department (analytic account) for the print.

        Actual = posted bills/entries only (Ahmed 2026-12-04: «billed amount»).
        """
        self.ensure_one()
        _nffcd_refresh_availability(self.env, self.line_ids)
        rows = {}
        for line in self.line_ids:
            key = line.analytic_account_id.id or 0
            row = rows.setdefault(key, {
                'name': line.analytic_account_id.display_name or _('بدون إدارة'),
                'budget': 0.0, 'actual': 0.0})
            row['budget'] += line.budgeted_amount
            row['actual'] += line.normalised_actual_amount
        result = []
        for row in sorted(rows.values(), key=lambda r: r['name']):
            row['remaining'] = row['budget'] - row['actual']
            row['used_pct'] = (row['actual'] / row['budget'] * 100.0) if row['budget'] else 0.0
            row['status'] = ('over' if row['remaining'] < 0
                             else 'warn' if row['used_pct'] >= 80.0 else 'ok')
            result.append(row)
        return result


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    nffcd_budget_overrun = fields.Boolean(
        string='يتجاوز الموازنة', compute='_compute_nffcd_budget_overrun')
    nffcd_budget_overrun_detail = fields.Text(
        string='تفاصيل تجاوز الموازنة', compute='_compute_nffcd_budget_overrun')
    nffcd_overrun_approved_by = fields.Many2one(
        'res.users', string='اعتمد التجاوز', readonly=True, copy=False)
    nffcd_overrun_approved_date = fields.Datetime(
        string='تاريخ اعتماد التجاوز', readonly=True, copy=False)
    nffcd_overrun_approved_amount = fields.Monetary(
        string='المبلغ المعتمد للتجاوز', readonly=True, copy=False)
    nffcd_overrun_approved = fields.Boolean(
        string='التجاوز معتمد', compute='_compute_nffcd_budget_overrun')

    def _nffcd_budget_violations(self):
        """Budget lines (policy block) this order would push below zero.

        Read-only dry run of eh_account_budget_pro's block gate: no row locks,
        no commitments written. Returns [(budget_line, available, need)].
        """
        self.ensure_one()
        if self.state not in ('draft', 'sent', 'to approve') or not self.order_line:
            return []
        Commitment = self.env['eh.budget.commitment'].with_context(**{
            _CAPABILITY_CONTEXT_KEY: EH_BUDGET_COMMITMENT_CAPABILITY,
        }).sudo()
        need_by_line = {}
        for _po_line, budget_line, _date, amount in self.sudo()._eh_resolved_budget_targets(Commitment):
            if budget_line.budget_id.overrun_policy != 'block':
                continue
            need_by_line[budget_line] = need_by_line.get(budget_line, 0.0) + amount
        violations = []
        _nffcd_refresh_availability(self.env, need_by_line)
        for budget_line, need in need_by_line.items():
            available = budget_line.available_amount
            if budget_line.currency_id.compare_amounts(available, need) < 0:
                violations.append((budget_line, available, need))
        return violations

    def _nffcd_overrun_approval_valid(self):
        self.ensure_one()
        return bool(self.nffcd_overrun_approved_by) and self.currency_id.compare_amounts(
            self.amount_untaxed, self.nffcd_overrun_approved_amount) <= 0

    def _nffcd_violation_text(self, violations):
        return "\n".join(
            _("• %(account)s: المتاح %(avail)s والمطلوب %(need)s",
              account=line.account_id.display_name,
              avail=format_amount(self.env, avail, line.currency_id),
              need=format_amount(self.env, need, line.currency_id))
            for line, avail, need in violations)

    @api.depends('order_line.price_subtotal', 'order_line.analytic_distribution',
                 'date_order', 'state', 'nffcd_overrun_approved_by', 'nffcd_overrun_approved_amount')
    def _compute_nffcd_budget_overrun(self):
        for order in self:
            violations = order._nffcd_budget_violations() if order.id else []
            order.nffcd_budget_overrun = bool(violations)
            order.nffcd_budget_overrun_detail = order._nffcd_violation_text(violations) if violations else False
            order.nffcd_overrun_approved = bool(violations) and order._nffcd_overrun_approval_valid()

    def button_confirm(self):
        """Stop over-budget orders at «إرسال للاعتماد», before any committee works on them.

        Runs above citadel_authority (dependency), so the requester sees the
        overrun at submission. The final confirm is still gated by
        _eh_check_block_policy in case the budget changed meanwhile.
        """
        self._nffcd_check_budget_at_submission()
        return super().button_confirm()

    def action_citadel_request_approval(self):
        # «طلب اعتماد» is a second way to submit: same budget stop as «تأكيد الطلب».
        self._nffcd_check_budget_at_submission()
        return super().action_citadel_request_approval()

    def _nffcd_check_budget_at_submission(self):
        for order in self.filtered(lambda o: o.state in ('draft', 'sent')):
            if order._nffcd_overrun_approval_valid():
                continue
            violations = order._nffcd_budget_violations()
            if violations:
                raise UserError(_(
                    "المشكلة: أمر الشراء %(po)s يتجاوز الموازنة المتاحة، ولن يُرسل للاعتماد.\n%(detail)s\n\n"
                    "الحل: يضغط مستخدم له صلاحية «اعتماد تجاوز الموازنة» زر «اعتماد تجاوز الموازنة» في الأمر، "
                    "أو يُخفَّض المبلغ، ثم أعد الإرسال.",
                    po=order.display_name, detail=order._nffcd_violation_text(violations)))

    def _eh_check_block_policy(self):
        self.ensure_one()
        if self._nffcd_overrun_approval_valid():
            return
        try:
            return super()._eh_check_block_policy()
        except UserError as error:
            raise UserError(_(
                "المشكلة: أمر الشراء %(po)s يتجاوز الموازنة المتاحة.\n%(detail)s\n\n"
                "الحل: يضغط مستخدم له صلاحية «اعتماد تجاوز الموازنة» زر «اعتماد تجاوز الموازنة» في الأمر، "
                "أو يُخفَّض المبلغ، ثم أعد التأكيد.",
                po=self.display_name,
                detail=self._nffcd_violation_text(self._nffcd_budget_violations()) or error.args[0],
            )) from error

    def action_nffcd_approve_budget_overrun(self):
        if not self.env.user.has_group(OVERRUN_GROUP):
            raise AccessError(_(
                "المشكلة: ليس لديك صلاحية اعتماد تجاوز الموازنة.\n"
                "الحل: اطلب من مستخدم له صلاحية «اعتماد تجاوز الموازنة» اعتماد الأمر."))
        for order in self:
            violations = order._nffcd_budget_violations()
            if not violations:
                raise UserError(_(
                    "المشكلة: الأمر %(po)s لا يتجاوز الموازنة.\nالحل: لا حاجة لاعتماد تجاوز.",
                    po=order.display_name))
            order.sudo().write({
                'nffcd_overrun_approved_by': self.env.user.id,
                'nffcd_overrun_approved_date': fields.Datetime.now(),
                'nffcd_overrun_approved_amount': order.amount_untaxed,
            })
            order.message_post(body=_(
                "اعتمد %(user)s تجاوز الموازنة بمبلغ %(amount)s:\n%(detail)s",
                user=self.env.user.display_name,
                amount=format_amount(self.env, order.amount_untaxed, order.currency_id),
                detail=order._nffcd_violation_text(violations)))
        return True

    def button_cancel(self):
        result = super().button_cancel()
        self.filtered(lambda o: o.state == 'cancel' and o.nffcd_overrun_approved_by).sudo().write({
            'nffcd_overrun_approved_by': False,
            'nffcd_overrun_approved_date': False,
            'nffcd_overrun_approved_amount': 0.0,
        })
        return result


class AccountMove(models.Model):
    _inherit = 'account.move'

    nffcd_budget_overrun = fields.Boolean(
        string='يتجاوز الموازنة', compute='_compute_nffcd_budget_overrun')
    nffcd_budget_overrun_detail = fields.Text(
        string='تفاصيل تجاوز الموازنة', compute='_compute_nffcd_budget_overrun')
    nffcd_overrun_approved = fields.Boolean(
        string='التجاوز معتمد', compute='_compute_nffcd_budget_overrun')
    nffcd_overrun_approved_by = fields.Many2one(
        'res.users', string='اعتمد التجاوز', readonly=True, copy=False)
    nffcd_overrun_approved_date = fields.Datetime(
        string='تاريخ اعتماد التجاوز', readonly=True, copy=False)
    nffcd_overrun_approved_amount = fields.Monetary(
        string='المبلغ المعتمد للتجاوز', readonly=True, copy=False,
        currency_field='company_currency_id')

    def _nffcd_budget_violations(self):
        """Block-policy budget lines a draft vendor bill would overrun.

        Only bill lines without a PO line count: PO lines were already checked
        and reserved at PO confirm. Amounts are in company currency (balance).
        """
        self.ensure_one()
        if self.move_type != 'in_invoice' or self.state != 'draft':
            return []
        date = self.invoice_date or self.date or fields.Date.context_today(self)
        Commitment = self.env['eh.budget.commitment'].sudo()
        Analytic = self.env['account.analytic.account'].sudo()
        need_by_line = {}
        for line in self.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product' and not l.purchase_line_id and l.account_id):
            targets = []
            allocated = 0.0
            for key, pct in (line.analytic_distribution or {}).items():
                for analytic_id in str(key).split(','):
                    if analytic_id.isdigit():
                        targets.append((Analytic.browse(int(analytic_id)), pct / 100.0))
                        allocated += pct
            if allocated < 100.0:
                targets.append((None, (100.0 - allocated) / 100.0))
            for analytic, share in targets:
                budget_line = Commitment._resolve_budget_line(
                    line.account_id, date, self.company_id, analytic_account=analytic)
                if not budget_line or budget_line.budget_id.overrun_policy != 'block':
                    continue
                need_by_line[budget_line] = need_by_line.get(budget_line, 0.0) + line.balance * share
        violations = []
        _nffcd_refresh_availability(self.env, need_by_line)
        for budget_line, need in need_by_line.items():
            need = budget_line.currency_id.round(need)
            available = budget_line.available_amount
            if budget_line.currency_id.compare_amounts(available, need) < 0:
                violations.append((budget_line, available, need))
        return violations

    def _nffcd_overrun_approval_valid(self):
        self.ensure_one()
        return bool(self.nffcd_overrun_approved_by) and self.company_currency_id.compare_amounts(
            abs(self.amount_untaxed_signed), self.nffcd_overrun_approved_amount) <= 0

    _nffcd_violation_text = PurchaseOrder._nffcd_violation_text

    @api.depends('invoice_line_ids.balance', 'invoice_line_ids.analytic_distribution',
                 'invoice_line_ids.account_id', 'invoice_date', 'state', 'move_type',
                 'nffcd_overrun_approved_by', 'nffcd_overrun_approved_amount')
    def _compute_nffcd_budget_overrun(self):
        for move in self:
            violations = move._nffcd_budget_violations() if move.id and move.move_type == 'in_invoice' else []
            move.nffcd_budget_overrun = bool(violations)
            move.nffcd_budget_overrun_detail = move._nffcd_violation_text(violations) if violations else False
            move.nffcd_overrun_approved = bool(violations) and move._nffcd_overrun_approval_valid()

    def _post(self, soft=True):
        for move in self.filtered(lambda m: m.move_type == 'in_invoice' and m.state == 'draft'):
            if move._nffcd_overrun_approval_valid():
                continue
            violations = move._nffcd_budget_violations()
            if violations:
                raise UserError(_(
                    "المشكلة: الفاتورة %(bill)s تتجاوز الموازنة المتاحة.\n%(detail)s\n\n"
                    "الحل: يضغط مستخدم له صلاحية «اعتماد تجاوز الموازنة» زر «اعتماد تجاوز الموازنة» في الفاتورة، "
                    "أو يُخفَّض المبلغ، ثم أعد الترحيل.",
                    bill=move.display_name, detail=move._nffcd_violation_text(violations)))
        return super()._post(soft=soft)

    def action_nffcd_approve_budget_overrun(self):
        if not self.env.user.has_group(OVERRUN_GROUP):
            raise AccessError(_(
                "المشكلة: ليس لديك صلاحية اعتماد تجاوز الموازنة.\n"
                "الحل: اطلب من مستخدم له صلاحية «اعتماد تجاوز الموازنة» اعتماد الفاتورة."))
        for move in self:
            violations = move._nffcd_budget_violations()
            if not violations:
                raise UserError(_(
                    "المشكلة: الفاتورة %(bill)s لا تتجاوز الموازنة.\nالحل: لا حاجة لاعتماد تجاوز.",
                    bill=move.display_name))
            amount = abs(move.amount_untaxed_signed)
            move.sudo().write({
                'nffcd_overrun_approved_by': self.env.user.id,
                'nffcd_overrun_approved_date': fields.Datetime.now(),
                'nffcd_overrun_approved_amount': amount,
            })
            move.message_post(body=_(
                "اعتمد %(user)s تجاوز الموازنة بمبلغ %(amount)s:\n%(detail)s",
                user=self.env.user.display_name,
                amount=format_amount(self.env, amount, move.company_currency_id),
                detail=move._nffcd_violation_text(violations)))
        return True


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def _nffcd_hide_old_budget_menus(self):
        """One budget app for users (Ahmed 2026-12-04): om_account_budget cannot be
        uninstalled (om_account_accountant depends on it), so its menus go to debug only."""
        debug = self.env.ref('base.group_no_one')
        for xmlid in ('om_account_budget.menu_account_budget',
                      'om_account_budget.menu_account_budget_line_analysis',
                      'om_account_budget.menu_account_budget_position'):
            menu = self.env.ref(xmlid, raise_if_not_found=False)
            if menu:
                menu.sudo().group_ids = [fields.Command.set(debug.ids)]
