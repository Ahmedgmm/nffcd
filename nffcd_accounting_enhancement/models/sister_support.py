"""Institutional support between sister companies (LLD finance §7c).

Money: payment operation «تحويل لمؤسسة شقيقة». The sender posts
Dr 112401 / Cr bank-safe; a locked draft receipt waits in the receiving company.
When the receiver confirms it at their bank or safe (Dr bank / Cr 456001), the
sender's 112401 balance is cleared to 533201 automatically.

In-kind: a sales order to a sister company is support (no prices, no invoice).
The delivery goes to the sender's location «دعم عيني صادر» (Odoo core posts
Dr 112401 / Cr stock at FIFO cost); a draft receipt is created in the receiver
from «دعم عيني وارد» valued at the sender's cost (Dr stock / Cr 456001); on
receipt the sender clears 112401 to 533201.
"""
from odoo import _, api, Command, fields, models
from odoo.exceptions import UserError

TRANSIT_CODE = '112401'
EXPENSE_CODE = '533201'
INCOME_CODE = '456001'
SUPPORT_ACCOUNTS = {
    TRANSIT_CODE: ('حساب دعم مؤسسي تحت التسوية', 'asset_current', True),
    EXPENSE_CODE: ('دعم مؤسسي ممنوح', 'expense', False),
    INCOME_CODE: ('إيراد دعم مؤسسي', 'income_other', False),
}


class ResCompany(models.Model):
    _inherit = 'res.company'

    @api.model
    def _nffcd_support_ensure_accounts(self):
        """Create the three shared support accounts once and share them with every company."""
        Account = self.env['account.account'].sudo()
        companies = self.sudo().search([])
        for root in companies.filtered(lambda c: not c.parent_id):
            Account_root = Account.with_company(root)
            for code, (name, account_type, reconcile) in SUPPORT_ACCOUNTS.items():
                account = Account_root.search([('code', '=', code), ('company_ids', 'in', root.id)], limit=1)
                if not account:
                    account = Account_root.create({
                        'code': code, 'name': name, 'account_type': account_type,
                        'reconcile': reconcile, 'company_ids': [Command.set(root.ids)],
                    })
                    account.with_context(lang='ar_001').name = name
                family = companies.filtered(lambda c: c.root_id == root)
                missing = family - account.company_ids
                if missing:
                    account.company_ids = [Command.link(c.id) for c in missing]

    def _nffcd_support_account(self, code):
        self.ensure_one()
        account = self.env['account.account'].sudo().with_company(self).search([
            ('code', '=', code), ('company_ids', 'in', self.id)], limit=1)
        if not account:
            self.env['res.company']._nffcd_support_ensure_accounts()
            account = self.env['account.account'].sudo().with_company(self).search([
                ('code', '=', code), ('company_ids', 'in', self.id)], limit=1)
        if not account:
            raise UserError(_(
                "المشكلة: الحساب %(code)s غير موجود في دليل حسابات %(company)s.\n"
                "الحل: حدّث موديول «تحسينات المحاسبة» أو أضف الحساب %(code)s للشركة.",
                code=code, company=self.display_name))
        return account

    def _nffcd_support_location(self, role):
        """Company-owned location used as the other side of support moves.

        role 'out': usage customer (goods leaving to a sister), valued on 112401.
        role 'in': usage supplier (goods arriving from a sister), valued on 456001.
        """
        self.ensure_one()
        Location = self.env['stock.location'].sudo()
        location = Location.search([('company_id', '=', self.id), ('nffcd_support_role', '=', role)], limit=1)
        if location:
            return location
        if role == 'out':
            parent, usage, name, code = self.env.ref('stock.stock_location_customers'), 'customer', 'دعم عيني صادر', TRANSIT_CODE
        else:
            parent, usage, name, code = self.env.ref('stock.stock_location_suppliers'), 'supplier', 'دعم عيني وارد', INCOME_CODE
        location = Location.create({
            'name': name, 'usage': usage, 'location_id': parent.id, 'company_id': self.id,
            'nffcd_support_role': role, 'valuation_account_id': self._nffcd_support_account(code).id,
        })
        location.with_context(lang='ar_001').name = name
        return location

    def _nffcd_support_journal(self):
        self.ensure_one()
        Journal = self.env['account.journal'].sudo()
        journals = Journal.search([*Journal._check_company_domain(self), ('type', '=', 'general')],
                                  order='sequence, id')
        # Branches may use the parent's journals; prefer the company's own.
        journal = journals.filtered(lambda j: j.company_id == self)[:1] or journals[:1]
        if not journal:
            raise UserError(_(
                "المشكلة: لا توجد يومية «عمليات متنوعة» في %s لتسوية الدعم المؤسسي.\n"
                "الحل: المحاسبة ← الإعدادات ← اليوميات: أنشئ يومية من نوع «متنوع».", self.display_name))
        return journal

    def _nffcd_support_receipt_type(self):
        self.ensure_one()
        warehouse = self.env['stock.warehouse'].sudo().search([('company_id', '=', self.id)], order='sequence, id', limit=1)
        if not warehouse or not warehouse.in_type_id:
            raise UserError(_(
                "المشكلة: لا يوجد مخزن في %s لاستلام الدعم العيني.\n"
                "الحل: المخزون ← الإعدادات ← المخازن: أنشئ مخزناً للمؤسسة المستلمة ثم أعد المحاولة.",
                self.display_name))
        return warehouse.in_type_id

    def _nffcd_support_clear(self, amount, ref, transit_lines=None, partner=None):
        """Sender side: Dr 533201 / Cr 112401 once the receiver confirms."""
        self.ensure_one()
        if self.currency_id.is_zero(amount):
            return self.env['account.move']
        transit = self._nffcd_support_account(TRANSIT_CODE)
        expense = self._nffcd_support_account(EXPENSE_CODE)
        move = self.env['account.move'].sudo().with_company(self).create({
            'move_type': 'entry', 'company_id': self.id, 'journal_id': self._nffcd_support_journal().id,
            'date': fields.Date.context_today(self), 'ref': ref,
            'line_ids': [
                Command.create({'name': ref, 'account_id': expense.id, 'debit': amount, 'credit': 0.0,
                                'partner_id': partner.id if partner else False}),
                Command.create({'name': ref, 'account_id': transit.id, 'debit': 0.0, 'credit': amount,
                                'partner_id': partner.id if partner else False}),
            ],
        })
        # System entry: the approval was given on the payment / sales order itself.
        move.with_context(citadel_business_action=True)._post(soft=False)
        if transit_lines:
            lines = (transit_lines | move.line_ids).filtered(
                lambda l: l.account_id == transit and not l.reconciled and l.parent_state == 'posted')
            if lines.filtered('debit') and lines.filtered('credit'):
                lines.reconcile()
        return move


class ResPartner(models.Model):
    _inherit = 'res.partner'

    nffcd_sister_company_id = fields.Many2one(
        'res.company', string='مؤسسة شقيقة', compute='_compute_nffcd_sister_company',
        search='_search_nffcd_sister_company', compute_sudo=True)

    def _compute_nffcd_sister_company(self):
        companies = self.env['res.company'].sudo().search([])
        by_partner = {c.partner_id.id: c for c in companies}
        for partner in self:
            partner.nffcd_sister_company_id = by_partner.get(partner.commercial_partner_id.id, False)

    def _search_nffcd_sister_company(self, operator, value):
        partners = self.env['res.company'].sudo().search([]).partner_id
        if operator in ('!=', '=') and not value:
            return [('commercial_partner_id', 'not in' if operator == '=' else 'in', partners.ids)]
        return [('commercial_partner_id', 'in', partners.ids)]


class StockLocation(models.Model):
    _inherit = 'stock.location'

    nffcd_support_role = fields.Selection(
        [('out', 'دعم عيني صادر'), ('in', 'دعم عيني وارد')], string='دور الدعم المؤسسي', readonly=True, copy=False)


# ----------------------------------------------------------------------
# Money
# ----------------------------------------------------------------------
class AccountPayment(models.Model):
    _inherit = 'account.payment'

    cash_operation = fields.Selection(selection_add=[('sister', 'تحويل لمؤسسة شقيقة')])
    nffcd_sister_role = fields.Selection(
        [('send', 'دعم مؤسسي صادر'), ('receive', 'دعم مؤسسي وارد')], string='دعم مؤسسي', copy=False, index=True,
        tracking=True)
    nffcd_sister_company_id = fields.Many2one(
        'res.company', string='المؤسسة الشقيقة', copy=False, tracking=True,
        help='للصادر: المؤسسة المستلمة. للوارد: المؤسسة المرسلة.')
    nffcd_sister_pair_id = fields.Many2one('account.payment', string='الدفعة المقابلة', copy=False, readonly=True,
                                           check_company=False, index=True)
    nffcd_sister_status = fields.Char(string='حالة الدعم', compute='_compute_nffcd_sister_status')
    nffcd_sister_clear_move_id = fields.Many2one('account.move', string='قيد تسوية الدعم', copy=False, readonly=True,
                                                 check_company=False)

    @api.depends('nffcd_sister_role', 'nffcd_sister_pair_id.state', 'state')
    def _compute_nffcd_sister_status(self):
        for payment in self:
            pair = payment.sudo().nffcd_sister_pair_id
            if not payment.nffcd_sister_role:
                payment.nffcd_sister_status = False
            elif payment.nffcd_sister_role == 'send':
                if not pair:
                    payment.nffcd_sister_status = _('لم يُرسل بعد')
                elif pair.state == 'draft':
                    payment.nffcd_sister_status = _('بانتظار تأكيد الاستلام من %s', pair.company_id.name)
                elif pair.state == 'canceled':
                    payment.nffcd_sister_status = _('أُلغي')
                else:
                    payment.nffcd_sister_status = _('تم الاستلام في %s', pair.company_id.name)
            else:
                payment.nffcd_sister_status = (
                    _('وارد من %s — اختر البنك أو الخزينة ثم «تأكيد»', payment.nffcd_sister_company_id.name)
                    if payment.state == 'draft' else _('تم تأكيد الاستلام'))

    # -- operation switch ------------------------------------------------
    @api.depends('payment_type', 'cash_is_internal_transfer', 'nffcd_sister_role')
    def _compute_cash_operation(self):
        super()._compute_cash_operation()
        for payment in self.filtered(lambda p: p.nffcd_sister_role == 'send'):
            payment.cash_operation = 'sister'

    def _inverse_cash_operation(self):
        sister = self.filtered(lambda p: p.cash_operation == 'sister')
        for payment in sister:
            payment.cash_is_internal_transfer = False
            payment.payment_type = 'outbound'
            payment.partner_type = 'supplier'
            payment.nffcd_sister_role = 'send'
        others = self - sister
        others.filtered(lambda p: p.nffcd_sister_role == 'send').nffcd_sister_role = False
        super(AccountPayment, others)._inverse_cash_operation()

    @api.onchange('cash_operation')
    def _onchange_cash_operation(self):
        super()._onchange_cash_operation()
        if self.cash_operation == 'sister':
            self.partner_id = self.nffcd_sister_company_id.partner_id
        elif self.nffcd_sister_role != 'receive':
            self.nffcd_sister_company_id = False

    @api.onchange('nffcd_sister_company_id')
    def _onchange_nffcd_sister_company(self):
        if self.nffcd_sister_role == 'send':
            self.partner_id = self.nffcd_sister_company_id.partner_id

    @api.depends('journal_id', 'partner_id', 'partner_type', 'cash_is_internal_transfer',
                 'nffcd_sister_role', 'company_id')
    def _compute_destination_account_id(self):
        super()._compute_destination_account_id()
        for payment in self.filtered('nffcd_sister_role'):
            code = TRANSIT_CODE if payment.nffcd_sister_role == 'send' else INCOME_CODE
            payment.destination_account_id = payment.company_id._nffcd_support_account(code)

    @api.depends('payment_method_line_id', 'journal_id', 'nffcd_sister_role')
    def _compute_outstanding_account_id(self):
        super()._compute_outstanding_account_id()
        # Support must always post an entry: without an outstanding account on
        # the bank method, hit the bank account itself (like safes do).
        for payment in self.filtered(lambda p: p.nffcd_sister_role and not p.outstanding_account_id):
            payment.outstanding_account_id = payment.journal_id.default_account_id

    def _get_outstanding_account(self, payment_type):
        account = super()._get_outstanding_account(payment_type)
        if self.nffcd_sister_role and not account:
            return self.journal_id.default_account_id
        return account

    def _citadel_authority_fingerprint_values(self):
        values = super()._citadel_authority_fingerprint_values()
        return {**values, 'nffcd_sister_role': self.nffcd_sister_role,
                'nffcd_sister_company_id': self.nffcd_sister_company_id.id}

    # -- checks ----------------------------------------------------------
    def _nffcd_sister_validate(self):
        for payment in self:
            if payment.nffcd_sister_role == 'send':
                target = payment.nffcd_sister_company_id
                if not target or target == payment.company_id:
                    raise UserError(_(
                        "المشكلة: لم تُحدد المؤسسة الشقيقة المستلمة.\n"
                        "الحل: اختر «المؤسسة الشقيقة» (غير مؤسستك) ثم أعد الترحيل."))
                if payment.journal_id.type not in ('bank', 'cash'):
                    raise UserError(_(
                        "المشكلة: الدعم النقدي يخرج من بنك أو خزينة فقط.\n"
                        "الحل: اختر يومية بنك أو خزينة."))
                if payment.partner_id != target.partner_id:
                    payment.partner_id = target.partner_id
            elif payment.nffcd_sister_role == 'receive':
                if payment.journal_id.type not in ('bank', 'cash'):
                    raise UserError(_(
                        "المشكلة: الدعم الوارد يُستلم في بنك أو خزينة.\n"
                        "الحل: اختر البنك أو الخزينة التي استلمت المبلغ ثم اضغط «تأكيد»."))
                pair = payment.sudo().nffcd_sister_pair_id
                if not pair or pair.state in ('draft', 'canceled'):
                    raise UserError(_(
                        "المشكلة: الدفعة المرسلة من المؤسسة الشقيقة غير مرحلة أو أُلغيت.\n"
                        "الحل: راجع المؤسسة المرسلة."))

    # -- create the receiver's draft --------------------------------------
    def _nffcd_sister_create_receipt(self):
        self.ensure_one()
        target = self.nffcd_sister_company_id.sudo()
        Payment = self.env['account.payment'].sudo().with_company(target)
        Journal = self.env['account.journal'].sudo()
        journals = Journal.search([*Journal._check_company_domain(target), ('type', 'in', ('bank', 'cash'))],
                                  order='sequence, id')
        journal = journals.filtered(lambda j: j.company_id == target and j.type == 'bank')[:1] \
            or journals.filtered(lambda j: j.company_id == target)[:1] or journals[:1]
        if not journal:
            raise UserError(_(
                "المشكلة: لا يوجد بنك أو خزينة في %s لاستلام الدعم.\n"
                "الحل: أنشئ يومية بنك أو خزينة للمؤسسة المستلمة.", target.display_name))
        receipt = Payment.create({
            'payment_type': 'inbound', 'partner_type': 'customer',
            'company_id': target.id, 'journal_id': journal.id,
            'partner_id': self.company_id.partner_id.id,
            'amount': self.amount, 'currency_id': self.currency_id.id, 'date': self.date,
            'memo': _('دعم مؤسسي من %(company)s — %(ref)s', company=self.company_id.name, ref=self.name),
            'nffcd_sister_role': 'receive', 'nffcd_sister_company_id': self.company_id.id,
            'nffcd_sister_pair_id': self.id,
        })
        self.sudo().nffcd_sister_pair_id = receipt
        receipt.message_post(body=_('دعم نقدي وارد من %(company)s بمبلغ %(amount)s. اختر البنك أو الخزينة ثم «تأكيد».',
                                    company=self.company_id.name, amount=self.amount))
        return receipt

    def action_post(self):
        sister = self.filtered(lambda p: p.state == 'draft' and p.nffcd_sister_role)
        sister._nffcd_sister_validate()
        result = super().action_post()
        for payment in sister.filtered(lambda p: p.state not in ('draft', 'canceled')):
            if not payment.move_id:
                raise UserError(_(
                    "المشكلة: لم يُنشأ قيد للدفعة %s.\n"
                    "الحل: حدّد «الحساب المعلق» لطريقة الدفع في يومية البنك ثم أعد الترحيل.", payment.display_name))
            if payment.nffcd_sister_role == 'send' and not payment.nffcd_sister_pair_id:
                payment._nffcd_sister_create_receipt()
            elif payment.nffcd_sister_role == 'receive':
                payment._nffcd_sister_settle_sender()
        return result

    def _nffcd_sister_settle_sender(self):
        self.ensure_one()
        sender = self.sudo().nffcd_sister_pair_id
        if sender.nffcd_sister_clear_move_id:
            return
        company = sender.company_id
        transit = company._nffcd_support_account(TRANSIT_CODE)
        move = company._nffcd_support_clear(
            sender.amount_company_currency_signed and abs(sender.amount_company_currency_signed) or sender.amount,
            _('تسوية دعم مؤسسي %(ref)s — استلمته %(company)s', ref=sender.name, company=self.company_id.name),
            transit_lines=sender.move_id.line_ids.filtered(lambda l: l.account_id == transit),
            partner=self.company_id.partner_id)
        sender.nffcd_sister_clear_move_id = move
        sender.message_post(body=_('أكدت %(company)s استلام الدعم؛ قيد التسوية %(move)s.',
                                   company=self.company_id.name, move=move.name))

    # -- cancel (D13): sender may cancel until the receiver confirms -------
    def _nffcd_sister_guard_cancel(self):
        for payment in self.filtered('nffcd_sister_role'):
            if payment.nffcd_sister_role == 'send':
                pair = payment.sudo().nffcd_sister_pair_id
                if pair and pair.state not in ('draft', 'canceled'):
                    raise UserError(_(
                        "المشكلة: أكدت %s استلام هذا الدعم، فلا يمكن إلغاؤه.\n"
                        "الحل: تتفق المؤسستان على دعم عكسي من المستلم.", pair.company_id.name))
            elif payment.state != 'canceled' and not self.env.context.get('nffcd_sister_cascade'):
                raise UserError(_(
                    "المشكلة: الدعم الوارد لا تلغيه المؤسسة المستلمة.\n"
                    "الحل: أكّد الاستلام، أو اطلب من المؤسسة المرسلة إلغاءه."))

    def _nffcd_sister_cancel_pair(self):
        pairs = self.filtered(lambda p: p.nffcd_sister_role == 'send').sudo().nffcd_sister_pair_id.filtered(
            lambda p: p.state == 'draft')
        if pairs:
            pairs.with_context(nffcd_sister_cascade=True).action_cancel()
            for pair in pairs:
                pair.message_post(body=_('ألغت المؤسسة المرسلة هذا الدعم.'))

    def action_cancel(self):
        self._nffcd_sister_guard_cancel()
        self._nffcd_sister_cancel_pair()
        return super().action_cancel()

    def action_draft(self):
        self._nffcd_sister_guard_cancel()
        return super().action_draft()

    def action_reject(self):
        self._nffcd_sister_guard_cancel()
        self._nffcd_sister_cancel_pair()
        return super().action_reject()

    def write(self, vals):
        locked = {'amount', 'currency_id', 'partner_id', 'company_id', 'payment_type', 'partner_type',
                  'nffcd_sister_role', 'nffcd_sister_company_id', 'destination_account_id'}
        if locked & vals.keys() and not self.env.su:
            if self.filtered(lambda p: p.nffcd_sister_role == 'receive'):
                raise UserError(_(
                    "المشكلة: مبلغ وبيانات الدعم الوارد مقفلة لأنها من المؤسسة المرسلة.\n"
                    "الحل: اختر فقط البنك أو الخزينة والتاريخ ثم «تأكيد»."))
            if self.filtered(lambda p: p.nffcd_sister_role == 'send' and p.nffcd_sister_pair_id
                             and p.sudo().nffcd_sister_pair_id.state != 'canceled'):
                raise UserError(_(
                    "المشكلة: أُرسل هذا الدعم للمؤسسة الشقيقة.\n"
                    "الحل: ألغِ الدفعة وأنشئ دعماً جديداً بالبيانات الصحيحة."))
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda p: p.nffcd_sister_role == 'receive') and not self.env.su:
            raise UserError(_(
                "المشكلة: لا يُحذف دعم وارد من مؤسسة شقيقة.\n"
                "الحل: تلغيه المؤسسة المرسلة إذا لزم."))
        return super().unlink()

    def action_open_nffcd_sister_pair(self):
        self.ensure_one()
        pair = self.sudo().nffcd_sister_pair_id
        if not pair:
            return False
        if pair.company_id not in self.env.user.company_ids:
            raise UserError(_('الدفعة المقابلة في %s ولا تملك صلاحية فتحها.', pair.company_id.name))
        return {'type': 'ir.actions.act_window', 'res_model': 'account.payment', 'view_mode': 'form',
                'res_id': pair.id, 'context': {'allowed_company_ids': [pair.company_id.id]}}


# ----------------------------------------------------------------------
# In-kind (sales order to a sister company)
# ----------------------------------------------------------------------
class SaleOrder(models.Model):
    _inherit = 'sale.order'

    nffcd_sister_support = fields.Boolean(
        string='دعم عيني لمؤسسة شقيقة', compute='_compute_nffcd_sister_support', store=True)
    nffcd_sister_company_id = fields.Many2one(
        'res.company', string='المؤسسة المستلمة', compute='_compute_nffcd_sister_support', store=True)
    nffcd_support_receipt_count = fields.Integer(compute='_compute_nffcd_support_receipts', string='استلامات الدعم')
    nffcd_support_pending = fields.Boolean(compute='_compute_nffcd_support_receipts')
    nffcd_support_cost = fields.Monetary(compute='_compute_nffcd_support_cost', string='قيمة الدعم بالتكلفة',
                                         currency_field='currency_id')

    @api.depends('partner_id', 'company_id')
    def _compute_nffcd_sister_support(self):
        for order in self:
            sister = order.partner_id.sudo().nffcd_sister_company_id
            is_sister = bool(sister) and sister != order.company_id
            order.nffcd_sister_support = is_sister
            order.nffcd_sister_company_id = sister if is_sister else False

    def _nffcd_support_receipt_moves(self):
        return self.env['stock.move'].sudo().search([
            ('nffcd_support_origin_move_id', 'in', self.order_line.move_ids.ids)])

    def _compute_nffcd_support_receipts(self):
        for order in self:
            moves = order._nffcd_support_receipt_moves() if order.nffcd_sister_support and order.id else self.env['stock.move']
            order.nffcd_support_receipt_count = len(moves.picking_id)
            order.nffcd_support_pending = bool(moves.filtered(lambda m: m.state not in ('done', 'cancel')))

    @api.depends('order_line.product_id', 'order_line.product_uom_qty', 'nffcd_sister_support')
    def _compute_nffcd_support_cost(self):
        for order in self:
            order.nffcd_support_cost = sum(
                line.product_id.with_company(order.company_id).standard_price * line.product_uom_qty
                for line in order.order_line if line.product_id) if order.nffcd_sister_support else 0.0

    def _citadel_authority_amount(self):
        self.ensure_one()
        if self.nffcd_sister_support:
            return self.nffcd_support_cost
        return super()._citadel_authority_amount()

    def _nffcd_support_check(self):
        for order in self.filtered('nffcd_sister_support'):
            target = order.nffcd_sister_company_id.sudo()
            target._nffcd_support_receipt_type()
            for company in (order.company_id, target):
                company._nffcd_support_account(TRANSIT_CODE)
            for line in order.order_line.filtered(lambda l: l.product_id and not l.display_type):
                product = line.product_id.sudo()
                if not product.is_storable:
                    raise UserError(_(
                        "المشكلة: الصنف %s ليس صنفاً مخزنياً.\n"
                        "الحل: الدعم العيني للأصناف المخزنية فقط؛ احذف السطر.", product.display_name))
                if product.company_id and product.company_id != target:
                    raise UserError(_(
                        "المشكلة: الصنف %(product)s خاص بـ %(company)s ولا يظهر في المؤسسة المستلمة.\n"
                        "الحل: اجعل الصنف مشتركاً (اترك حقل الشركة فارغاً) ثم أعد المحاولة.",
                        product=product.display_name, company=product.company_id.name))
                for company in (order.company_id, target):
                    if product.with_company(company).valuation != 'real_time':
                        raise UserError(_(
                            "المشكلة: تقييم مخزون فئة %(categ)s في %(company)s ليس «دائم».\n"
                            "الحل: المخزون ← الإعدادات ← فئات المنتجات: افتح الفئة وهي على شركة %(company)s "
                            "واختر تقييم المخزون «دائم (عند الفوترة)».",
                            categ=product.categ_id.display_name, company=company.name))

    def action_confirm(self):
        self._nffcd_support_check()
        return super().action_confirm()

    def _prepare_invoice(self):
        if self.nffcd_sister_support:
            raise UserError(_(
                "المشكلة: الدعم العيني لمؤسسة شقيقة لا يُفوتر.\n"
                "الحل: لا حاجة لفاتورة؛ القيود تُنشأ تلقائياً عند التسليم والاستلام."))
        return super()._prepare_invoice()

    def action_view_nffcd_support_receipts(self):
        self.ensure_one()
        pickings = self._nffcd_support_receipt_moves().picking_id
        return {'type': 'ir.actions.act_window', 'name': _('استلامات الدعم'), 'res_model': 'stock.picking',
                'view_mode': 'list,form', 'domain': [('id', 'in', pickings.ids)],
                'context': {'create': False, 'allowed_company_ids': list(
                    set(self.env.companies.ids) | (set(pickings.company_id.ids) & set(self.env.user.company_ids.ids)))}}

    def action_nffcd_cancel_support(self):
        """D13: return the goods to stock while the receiver has not received them."""
        for order in self.filtered('nffcd_sister_support'):
            pending = order._nffcd_support_receipt_moves().filtered(lambda m: m.state not in ('done', 'cancel'))
            if not pending:
                raise UserError(_(
                    "المشكلة: لا توجد كميات بانتظار الاستلام في %s.\n"
                    "الحل: ما استُلم لا يُلغى؛ يمكن للمستلم إرسال دعم عكسي.", order.name))
            qty_by_origin = {}
            for move in pending:
                qty_by_origin[move.nffcd_support_origin_move_id] = qty_by_origin.get(
                    move.nffcd_support_origin_move_id, 0.0) + move.product_uom_qty
            pending.picking_id.sudo().with_context(citadel_business_action=True).action_cancel()
            for picking in self.env['stock.move'].concat(*qty_by_origin).picking_id:
                ret = picking._create_return()
                for rmove in ret.move_ids:
                    rmove.product_uom_qty = qty_by_origin.get(rmove.origin_returned_move_id, 0.0)
                ret.move_ids.filtered(lambda m: not m.product_uom_qty).unlink()
                ret.action_confirm()
                ret.action_assign()
                for rmove in ret.move_ids:
                    rmove.quantity = rmove.product_uom_qty
                    rmove.picked = True
                ret.with_context(citadel_business_action=True, skip_backorder=True,
                                 cancel_backorder=True).button_validate()
            order.message_post(body=_('أُلغي الدعم غير المستلم وأُعيدت الكميات للمخزن.'))
        return True


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _compute_price_unit(self):
        support = self.filtered(lambda l: l.order_id.nffcd_sister_support)
        super(SaleOrderLine, self - support)._compute_price_unit()
        support.price_unit = 0.0

    def _compute_tax_ids(self):
        support = self.filtered(lambda l: l.order_id.nffcd_sister_support)
        super(SaleOrderLine, self - support)._compute_tax_ids()
        support.tax_ids = False

    def _compute_qty_to_invoice(self):
        super()._compute_qty_to_invoice()
        self.filtered(lambda l: l.order_id.nffcd_sister_support).qty_to_invoice = 0.0

    def _get_location_final(self):
        if self.order_id.nffcd_sister_support:
            return self.order_id.company_id._nffcd_support_location('out')
        return super()._get_location_final()


class StockMove(models.Model):
    _inherit = 'stock.move'

    nffcd_support_origin_move_id = fields.Many2one(
        'stock.move', string='حركة الدعم الأصلية', index=True, check_company=False, readonly=True)
    nffcd_support_clear_move_id = fields.Many2one('account.move', string='قيد تسوية الدعم', copy=False,
                                                  readonly=True, check_company=False)

    def _get_value_from_previous_company(self, quantity):
        origin = self.sudo().nffcd_support_origin_move_id
        if not origin:
            return super()._get_value_from_previous_company(quantity)
        origin_qty = abs(origin._get_valued_qty())
        return {
            'value': abs(origin.value) * quantity / origin_qty if origin_qty else 0.0,
            'quantity': quantity,
            'description': _('قيمة الدعم من حركة %s', origin.reference),
        }

    def _action_done(self, cancel_backorder=False):
        moves = super()._action_done(cancel_backorder=cancel_backorder)
        done = moves.filtered(lambda m: m.state == 'done')
        done._nffcd_support_send()
        done._nffcd_support_received()
        return moves

    def _nffcd_support_send(self):
        """Sender delivery done → draft receipt in the sister company."""
        out = self.filtered(lambda m: m.location_dest_id.nffcd_support_role == 'out' and m.sale_line_id
                            and m.sale_line_id.order_id.nffcd_sister_support and not m.origin_returned_move_id)
        for picking, moves in out.grouped('picking_id').items():
            order = moves.sale_line_id.order_id[:1]
            target = order.nffcd_sister_company_id.sudo()
            picking_type = target._nffcd_support_receipt_type()
            source = target._nffcd_support_location('in')
            receipt = self.env['stock.picking'].sudo().with_company(target).create({
                'company_id': target.id, 'picking_type_id': picking_type.id,
                'location_id': source.id, 'location_dest_id': picking_type.default_location_dest_id.id,
                'partner_id': order.company_id.partner_id.id,
                'origin': _('دعم عيني %(order)s من %(company)s', order=order.name, company=order.company_id.name),
                'move_ids': [Command.create({
                    'product_id': move.product_id.id, 'product_uom_qty': move.quantity, 'uom_id': move.uom_id.id,
                    'company_id': target.id, 'location_id': source.id,
                    'location_dest_id': picking_type.default_location_dest_id.id,
                    'nffcd_support_origin_move_id': move.id,
                }) for move in moves],
            })
            receipt.action_confirm()
            receipt.action_assign()
            for rmove in receipt.move_ids:
                lots = rmove.nffcd_support_origin_move_id.move_line_ids.lot_id
                if rmove.product_id.tracking != 'none' and lots:
                    rmove.move_line_ids.unlink()
                    self.env['stock.move.line'].sudo().create([{
                        'move_id': rmove.id, 'picking_id': receipt.id, 'product_id': rmove.product_id.id,
                        'company_id': target.id, 'location_id': source.id,
                        'location_dest_id': rmove.location_dest_id.id, 'lot_name': ml.lot_id.name,
                        'quantity': ml.quantity, 'uom_id': ml.uom_id.id,
                    } for ml in rmove.nffcd_support_origin_move_id.move_line_ids if ml.lot_id])
            receipt.message_post(body=_('دعم عيني وارد من %(company)s (%(order)s). أدخل الكميات المستلمة ثم أكّد الاستلام.',
                                        company=order.company_id.name, order=order.name))
            order.message_post(body=_('أُنشئ استلام %(receipt)s في %(company)s.',
                                      receipt=receipt.name, company=target.name))

    def _nffcd_support_received(self):
        """Receiver receipt done → sender clears 112401 to 533201."""
        for move in self.filtered(lambda m: m.nffcd_support_origin_move_id and not m.nffcd_support_clear_move_id
                                  and m.location_id.nffcd_support_role == 'in'):
            origin = move.sudo().nffcd_support_origin_move_id
            company = origin.company_id
            transit = company._nffcd_support_account(TRANSIT_CODE)
            entry = company._nffcd_support_clear(
                abs(move.value),
                _('تسوية دعم عيني %(ref)s — %(product)s استلمته %(company)s',
                  ref=origin.reference, product=move.product_id.display_name, company=move.company_id.name),
                transit_lines=origin.account_move_id.line_ids.filtered(lambda l: l.account_id == transit),
                partner=move.company_id.partner_id)
            move.sudo().nffcd_support_clear_move_id = entry
