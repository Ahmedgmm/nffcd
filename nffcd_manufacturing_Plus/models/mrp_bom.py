from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

ESTIMATE_LOCKED_FIELDS = {'bom_line_ids', 'product_qty', 'uom_id', 'product_id', 'product_tmpl_id', 'type'}


class MrpBom(models.Model):
    _name = 'mrp.bom'
    _inherit = ['mrp.bom', 'citadel.authority.mixin']

    # ------------------------------------------------------------------ cost rule (S1)
    nffcd_material_cost = fields.Float(
        string='ثمن الخامات', compute='_compute_nffcd_costs', digits='Product Price',
        help='Cost of the material components (not labour, not percentage items), for the BoM quantity.')
    nffcd_labour_internal = fields.Float(string='أجور داخلية', compute='_compute_nffcd_costs', digits='Product Price')
    nffcd_labour_external = fields.Float(string='أجور خارجية', compute='_compute_nffcd_costs', digits='Product Price')
    nffcd_percentage_cost = fields.Float(
        string='Percentage Costs', compute='_compute_nffcd_costs', digits='Product Price')
    nffcd_total_cost = fields.Float(
        string='Total BoM Cost', compute='_compute_nffcd_costs', digits='Product Price',
        help='Materials + labour + percentage costs, for the BoM quantity (operations and extra cost excluded).')
    nffcd_has_percentage_lines = fields.Boolean(compute='_compute_nffcd_costs')
    nffcd_sale_value = fields.Float(
        string='قيمة البيع', compute='_compute_nffcd_costs', digits='Product Price',
        help='Total cost x (1 + profit margin of the product). This is the sale value of the estimate.')

    # ------------------------------------------------------------------ estimate «مقايسة» from a sales order
    nffcd_sale_line_id = fields.Many2one(
        'sale.order.line', string='سطر أمر البيع', copy=False, readonly=True, index='btree_not_null')
    nffcd_is_estimate = fields.Boolean(string='مقايسة', compute='_compute_nffcd_is_estimate', store=True)
    nffcd_sale_order_id = fields.Many2one(
        related='nffcd_sale_line_id.order_id', string='أمر البيع', store=True, index='btree_not_null')
    nffcd_partner_id = fields.Many2one(related='nffcd_sale_line_id.order_id.partner_id', string='طالب العملية')
    nffcd_department_id = fields.Many2one('hr.department', string='الإدارة الطالبة', copy=False,
                                          help='اختياري: الإدارة اللي طلبت الشغل (لو الطلب داخلي).')
    nffcd_job_kind = fields.Selection([('production', 'إنتاجي'), ('training', 'تدريبي')], string='نوع الأمر',
                                      default='production', copy=False)
    nffcd_specs = fields.Text(string='المواصفات', copy=False)
    nffcd_estimate_date = fields.Date(string='تاريخ المقايسة', default=fields.Date.context_today, copy=False)
    nffcd_estimate_approved = fields.Boolean(string='معتمدة', copy=False, readonly=True, tracking=True)
    nffcd_approved_sale_value = fields.Float(string='القيمة المعتمدة للبيع', copy=False, readonly=True,
                                             digits='Product Price')
    nffcd_estimate_state = fields.Selection(
        [('draft', 'مسودة'), ('pending', 'بانتظار الاعتماد'), ('approved', 'معتمدة')],
        string='حالة المقايسة', compute='_compute_nffcd_estimate_state')

    _citadel_guard_fields = ESTIMATE_LOCKED_FIELDS
    _citadel_amount_fields = {'bom_line_ids', 'product_qty'}
    _citadel_auto_execute = True

    @api.depends('company_id', 'product_qty', 'product_tmpl_id', 'bom_line_ids.product_id',
                 'bom_line_ids.product_qty', 'bom_line_ids.uom_id', 'bom_line_ids.nffcd_cost_percentage',
                 'bom_line_ids.nffcd_unit_cost')
    def _compute_nffcd_costs(self):
        for bom in self:
            b = bom._nffcd_cost_breakdown()
            margin = bom.product_tmpl_id.nffcd_effective_margin
            bom.nffcd_material_cost = b['material']
            bom.nffcd_labour_internal = b['internal']
            bom.nffcd_labour_external = b['external']
            bom.nffcd_percentage_cost = b['percentage']
            bom.nffcd_total_cost = b['total']
            bom.nffcd_has_percentage_lines = bool(b['rows'])
            bom.nffcd_sale_value = b['total'] * (1 + (margin or 0.0) / 100.0)

    @api.depends('nffcd_sale_line_id')
    def _compute_nffcd_is_estimate(self):
        for bom in self:
            bom.nffcd_is_estimate = bool(bom.nffcd_sale_line_id)

    @api.depends('nffcd_estimate_approved', 'citadel_authority_state')
    def _compute_nffcd_estimate_state(self):
        for bom in self:
            if bom.nffcd_estimate_approved:
                bom.nffcd_estimate_state = 'approved'
            elif bom.citadel_authority_state == 'pending':
                bom.nffcd_estimate_state = 'pending'
            else:
                bom.nffcd_estimate_state = 'draft'

    def _nffcd_company(self):
        return self.company_id or self.env.company

    def _nffcd_material_cost(self, product=False, boms_to_recompute=False):
        """Cost of the material components for the BoM quantity, as Odoo prices them."""
        self.ensure_one()
        company = self._nffcd_company()
        total = 0.0
        for line in self.bom_line_ids:
            if (product and line._skip_bom_line(product)) or line._nffcd_is_cost_line() or not line.product_id:
                continue
            component = line.product_id.with_company(company)
            if line.child_bom_id and boms_to_recompute and line.child_bom_id in boms_to_recompute:
                price = component._compute_bom_price(line.child_bom_id, boms_to_recompute=boms_to_recompute)
            else:
                price = component.standard_price
            total += component.uom_id._compute_price(price, line.uom_id) * line.product_qty
        return total

    def _nffcd_service_cost_lines(self, product, material_cost, factor=1.0):
        """[(line, amount)]: labour lines (unit cost x qty x factor), then percentage lines.

        Percentage lines are taken from the material cost, or from the external labour
        («إشراف خارجي 10% من الأجور الخارجية»). Shared by BoM form, valuation and reports.
        """
        self.ensure_one()
        lines = self.bom_line_ids.filtered(
            lambda l: l._nffcd_is_cost_line() and not (product and l._skip_bom_line(product)))
        rows, external = [], 0.0
        for line in lines.filtered('nffcd_labour_kind'):
            amount = line.nffcd_unit_cost * line.product_qty * factor
            if line.nffcd_labour_kind == 'external':
                external += amount
            rows.append((line, amount))
        for line in lines.filtered('nffcd_is_percentage_line'):
            base = external if line.nffcd_cost_base == 'external_labour' else material_cost
            rows.append((line, base * line.nffcd_cost_percentage * line.product_qty / 100.0))
        return rows

    # kept for the existing callers (MO overview, valuation)
    def _nffcd_percentage_cost_lines(self, product, material_cost, factor=1.0):
        return self._nffcd_service_cost_lines(product, material_cost, factor)

    def _nffcd_has_cost_lines(self, product):
        self.ensure_one()
        return bool(self.bom_line_ids.filtered(
            lambda l: l._nffcd_is_cost_line() and not (product and l._skip_bom_line(product))))

    def _nffcd_cost_breakdown(self, product=False, material=None, factor=1.0):
        """Cost summary «محضر حصر التكاليف»: materials, labour, each percentage item, total."""
        self.ensure_one()
        if material is None:
            material = self._nffcd_material_cost(product) * factor
        rows = self._nffcd_service_cost_lines(product, material, factor)
        internal = sum(a for l, a in rows if l.nffcd_labour_kind == 'internal')
        external = sum(a for l, a in rows if l.nffcd_labour_kind == 'external')
        percentage = sum(a for l, a in rows if l.nffcd_is_percentage_line)
        return {'material': material, 'internal': internal, 'external': external, 'percentage': percentage,
                'total': material + internal + external + percentage, 'rows': rows}

    def _nffcd_percentage_cost_amounts(self, product, boms_to_recompute=False):
        """Return (labour + percentage cost, cost-price contribution Odoo already counted) for the BoM quantity."""
        self.ensure_one()
        company = self._nffcd_company()
        if not self._nffcd_has_cost_lines(product):
            return 0.0, 0.0
        material = self._nffcd_material_cost(product, boms_to_recompute=boms_to_recompute)
        rows = self._nffcd_service_cost_lines(product, material)
        std_total = sum(
            l.product_id.uom_id._compute_price(l.product_id.with_company(company).standard_price, l.uom_id) * l.product_qty
            for l, _a in rows)
        return sum(a for _l, a in rows), std_total

    # ------------------------------------------------------------------ estimate: template lookup, lock
    @api.model
    def _bom_find_domain(self, products, picking_type=None, company_id=False, bom_type=False):
        # A customer's estimate is used only by its own sales order line, never as the product's BoM.
        domain = super()._bom_find_domain(products, picking_type=picking_type, company_id=company_id, bom_type=bom_type)
        return domain & Domain('nffcd_sale_line_id', '=', False)

    def _nffcd_check_unlocked(self):
        if self.env.context.get('nffcd_estimate_unlock'):
            return
        locked = self.filtered('nffcd_estimate_approved')
        if locked:
            raise UserError(self.env._(
                'المشكلة: المقايسة %s معتمدة ومقفولة.\n\n'
                'الحل: الخامات الزيادة «تعلية» تتضاف في أمر التشغيل نفسه. ولو أمر البيع لسه ما اتأكدش، '
                'اضغط «تعديل المقايسة» وبعدين ابعتها للاعتماد تاني.', ', '.join(locked.mapped('display_name'))))

    def write(self, vals):
        if set(vals) & ESTIMATE_LOCKED_FIELDS:
            self._nffcd_check_unlocked()
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda b: b.nffcd_is_estimate and (b.nffcd_estimate_approved or b.nffcd_sale_order_id.state == 'sale')):
            raise UserError(self.env._(
                'المشكلة: المقايسة معتمدة أو أمر البيع بتاعها متأكد.\nالحل: أرشفها بدل الحذف.'))
        return super().unlink()

    @api.depends('code', 'nffcd_is_estimate')
    def _compute_display_name(self):
        super()._compute_display_name()
        for bom in self.filtered(lambda b: b.nffcd_is_estimate and b.code):
            bom.display_name = self.env._('مقايسة %(code)s: %(product)s', code=bom.code,
                                          product=bom.product_id.display_name or bom.product_tmpl_id.display_name)

    # ------------------------------------------------------------------ estimate: approval (Authority)
    def action_nffcd_estimate_approve(self):
        """«اعتماد المقايسة»: approve directly, or send through the company's Authority policy."""
        self.ensure_one()
        if not self.nffcd_is_estimate or self.nffcd_estimate_approved:
            return True
        if not self.bom_line_ids.filtered(lambda l: not l._nffcd_is_cost_line()):
            raise UserError(self.env._('المشكلة: المقايسة مفيهاش خامات.\nالحل: ضيف الخامات المطلوبة في جدول المكونات، وبعدين اضغط «اعتماد المقايسة».'))
        if self._citadel_authority_gate():
            self._nffcd_estimate_set_approved()
        else:
            self._citadel_authority_notify_blocked()
        return True

    def _citadel_authority_on_final_approval(self):
        self._nffcd_estimate_set_approved()
        return True

    def _nffcd_estimate_set_approved(self):
        for bom in self:
            value = bom.nffcd_sale_value
            bom.with_context(citadel_skip_invalidation=True, nffcd_estimate_unlock=True).sudo().write({
                'nffcd_estimate_approved': True, 'nffcd_approved_sale_value': value})
            bom._citadel_authority_complete()
            line = bom.nffcd_sale_line_id
            if line and line.order_id.state in ('draft', 'sent') and bom.product_qty:
                price = bom.uom_id._compute_price(value / bom.product_qty, line.product_uom_id)
                line.sudo().price_unit = price
                line.order_id.sudo().message_post(body=self.env._(
                    'اتعتمدت المقايسة %(bom)s، وسعر السطر بقى %(price)s.', bom=bom.display_name,
                    price=line.currency_id.format(price)))
            bom.sudo().message_post(body=self.env._('اتعتمدت المقايسة بقيمة بيع %s.', bom.company_id.currency_id.format(value)))

    def action_nffcd_estimate_reset(self):
        """«تعديل المقايسة»: back to draft while the sales order is not confirmed."""
        for bom in self:
            if bom.nffcd_sale_order_id.state not in ('draft', 'sent', False):
                raise UserError(self.env._(
                    'المشكلة: أمر البيع %s متأكد، فالمقايسة مقفولة.\nالحل: الخامات الزيادة «تعلية» تتضاف في أمر التشغيل.',
                    bom.nffcd_sale_order_id.name))
            bom._citadel_authority_cancel_open()
            bom.with_context(nffcd_estimate_unlock=True).sudo().write({'nffcd_estimate_approved': False})
        return True

    def _compute_citadel_authority_requires_approval(self):
        estimates = self.filtered(lambda b: b.nffcd_is_estimate and b.company_id)
        (self - estimates).citadel_authority_requires_approval = False
        if estimates:
            super(MrpBom, estimates)._compute_citadel_authority_requires_approval()

    def _citadel_authority_document_type(self):
        return 'mfg_estimate'

    def _citadel_authority_amount(self):
        self.ensure_one()
        return abs(self.nffcd_total_cost)

    def _citadel_authority_currency(self):
        return self._nffcd_company().currency_id

    def _citadel_authority_date(self):
        return self.nffcd_estimate_date or fields.Date.context_today(self)

    def _citadel_authority_requester(self):
        return self.nffcd_sale_order_id.user_id or self.create_uid

    def _citadel_authority_manager_users(self):
        return self.sudo()._citadel_authority_requester().employee_id.parent_id.user_id

    def _citadel_authority_fingerprint_values(self):
        self.ensure_one()
        return {
            **super()._citadel_authority_fingerprint_values(),
            'product_id': self.product_id.id or self.product_tmpl_id.id,
            'product_qty': self.product_qty,
            'lines': [[l.product_id.id, l.product_qty, l.uom_id.id, l.nffcd_cost_percentage, l.nffcd_unit_cost]
                      for l in self.bom_line_ids.sorted(lambda x: (x.sequence, x.id))],
        }


class MrpBomLine(models.Model):
    _inherit = 'mrp.bom.line'

    nffcd_is_percentage_line = fields.Boolean(
        related='product_id.product_tmpl_id.nffcd_is_bom_percentage_cost', string='Percentage Cost Item')
    nffcd_labour_kind = fields.Selection(related='product_id.product_tmpl_id.nffcd_labour_kind', string='نوع الأجور')
    nffcd_cost_base = fields.Selection(related='product_id.product_tmpl_id.nffcd_bom_cost_base', string='من')
    nffcd_cost_percentage = fields.Float(
        string='Cost %', digits=(16, 4), compute='_compute_nffcd_cost_percentage', store=True, readonly=False,
        help='Percentage of the material cost (or of the external labour) of this BoM. Defaults from the product.')
    nffcd_unit_cost = fields.Float(
        string='سعر الوحدة', digits='Product Price', compute='_compute_nffcd_unit_cost', store=True, readonly=False,
        help='For labour lines: the agreed amount per unit for this estimate. Defaults from the product cost.')
    nffcd_line_cost = fields.Float(
        string='Cost', compute='_compute_nffcd_line_cost', digits='Product Price',
        help='Line cost for the BoM quantity. Labour = unit price x quantity; percentage items = % x its base.')

    def _nffcd_is_cost_line(self):
        self.ensure_one()
        return bool(self.nffcd_is_percentage_line or self.nffcd_labour_kind)

    @api.depends('product_id')
    def _compute_nffcd_cost_percentage(self):
        for line in self:
            line.nffcd_cost_percentage = (
                line.product_id.nffcd_bom_cost_percentage if line.nffcd_is_percentage_line else 0.0)

    @api.depends('product_id', 'uom_id')
    def _compute_nffcd_unit_cost(self):
        for line in self:
            if line.product_id and line.uom_id:
                company = line.bom_id._nffcd_company() if line.bom_id else self.env.company
                product = line.product_id.with_company(company)
                line.nffcd_unit_cost = product.uom_id._compute_price(product.standard_price, line.uom_id)
            else:
                line.nffcd_unit_cost = 0.0

    @api.depends('product_id', 'product_qty', 'uom_id', 'nffcd_cost_percentage', 'nffcd_unit_cost',
                 'bom_id.bom_line_ids.product_qty', 'bom_id.bom_line_ids.product_id', 'bom_id.bom_line_ids.uom_id',
                 'bom_id.bom_line_ids.nffcd_unit_cost')
    def _compute_nffcd_line_cost(self):
        for line in self:
            bom = line.bom_id
            if not line.product_id or not bom:
                line.nffcd_line_cost = 0.0
            elif line._nffcd_is_cost_line():
                amounts = dict(bom._nffcd_service_cost_lines(False, bom._nffcd_material_cost()))
                line.nffcd_line_cost = amounts.get(line, 0.0)
            else:
                company = bom._nffcd_company()
                component = line.product_id.with_company(company)
                line.nffcd_line_cost = component.uom_id._compute_price(component.standard_price, line.uom_id) * line.product_qty

    def _nffcd_check_bom_unlocked(self):
        self.bom_id._nffcd_check_unlocked()

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._nffcd_check_bom_unlocked()
        return lines

    def write(self, vals):
        self._nffcd_check_bom_unlocked()
        return super().write(vals)

    def unlink(self):
        self._nffcd_check_bom_unlocked()
        return super().unlink()
