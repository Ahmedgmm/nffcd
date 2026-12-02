from odoo import fields, models
from odoo.tools import float_is_zero, float_round


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    def _cal_price(self, consumed_moves):
        """Add percentage cost items (overhead, labour) as % of the consumed material value.

        Service BoM lines create no stock moves, so Odoo would value the finished goods
        without them. Overhead = sum(Cost % x line qty) x consumed component value.
        """
        res = super()._cal_price(consumed_moves)
        if not self.bom_id:
            return res
        if not self.bom_id._nffcd_has_cost_lines(self.product_id):
            return res
        finished_moves = self.move_finished_ids.filtered(
            lambda m: m.product_id == self.product_id and m.state not in ('done', 'cancel')
            and m.uom_id.compare(m.quantity, 0) > 0)
        if not finished_moves:
            return res
        quantity = sum(m.uom_id._compute_quantity(m.quantity, m.product_id.uom_id) for m in finished_moves)
        bom = self.bom_id
        factor = self.product_id.uom_id._compute_quantity(quantity, bom.uom_id, round=False) / bom.product_qty
        overhead = sum(amount for _line, amount in bom._nffcd_service_cost_lines(
            self.product_id, abs(sum(consumed_moves.mapped('value'))), factor))
        if float_is_zero(overhead, precision_digits=6):
            return res
        byproduct_share = 0
        for byproduct in self.move_byproduct_ids.filtered(
                lambda m: m.state not in ('done', 'cancel') and m.uom_id.compare(m.quantity, 0) > 0):
            byproduct_share += byproduct.cost_share
            if byproduct.product_id.cost_method in ('fifo', 'average') and not float_is_zero(byproduct.cost_share, precision_digits=2):
                qty = byproduct.uom_id._compute_quantity(byproduct.quantity, byproduct.product_id.uom_id)
                if qty:
                    byproduct.price_unit += overhead * byproduct.cost_share / 100 / qty
        if quantity and finished_moves.product_id.cost_method in ('fifo', 'average'):
            for move in finished_moves:
                move.price_unit += overhead * float_round(1 - byproduct_share / 100, precision_rounding=0.0001) / quantity
        return res

    # ------------------------------------------------------------------ estimate «مقايسة» data on the MO
    nffcd_is_estimate = fields.Boolean(related='bom_id.nffcd_is_estimate', string='من مقايسة')
    nffcd_estimate_order_id = fields.Many2one(related='bom_id.nffcd_sale_order_id', string='أمر البيع')
    nffcd_estimate_partner_id = fields.Many2one(related='bom_id.nffcd_partner_id', string='طالب العملية')
    nffcd_department_id = fields.Many2one(related='bom_id.nffcd_department_id', string='الإدارة الطالبة')
    nffcd_job_kind = fields.Selection(related='bom_id.nffcd_job_kind', string='نوع الأمر')

    def _nffcd_estimate_cost_summary(self):
        """«مقايسة تنفيذية» / «محضر حصر التكاليف»: actual cost of this MO, same rule as valuation."""
        self.ensure_one()
        production = self.with_company(self.company_id)
        bom = production.bom_id
        done = production.state == 'done'
        quantity = production.qty_produced if done else production.product_qty
        raws = production.move_raw_ids.filtered(lambda m: m.state == 'done' if done else m.state != 'cancel')
        materials = []
        for move in raws:
            qty = move.quantity if done else move.product_qty
            value = abs(move.value) if done else move.product_id.standard_price * move.product_qty
            materials.append({'product': move.product_id, 'uom': move.uom_id if done else move.product_id.uom_id,
                              'qty': qty, 'value': value})
        material = sum(m['value'] for m in materials)
        factor = production.uom_id._compute_quantity(quantity, bom.uom_id, round=False) / bom.product_qty if bom else 0.0
        summary = bom._nffcd_cost_breakdown(production.product_id, material, factor) if bom else {
            'material': material, 'internal': 0.0, 'external': 0.0, 'percentage': 0.0, 'total': material, 'rows': []}
        summary.update(materials=materials, quantity=quantity,
                       approved=bom.nffcd_approved_sale_value * factor if bom and bom.nffcd_approved_sale_value else 0.0,
                       vouchers=', '.join(production.picking_ids.mapped('name')))
        return summary

    def button_mark_done(self):
        res = super().button_mark_done()
        # one BoM per order: archive the estimate once its MO is finished (it stays in «المقايسات»)
        done_estimates = self.filtered(lambda p: p.state == 'done' and p.bom_id.nffcd_is_estimate).bom_id
        if done_estimates:
            done_estimates.with_context(nffcd_estimate_unlock=True).sudo().write({'active': False})
        return res
