from odoo import models
from odoo.tools import float_round


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _get_value_from_production(self, quantity):
        """Add labour and percentage cost items to the value of manufactured goods.

        Odoo values finished goods from the consumed component moves; service BoM lines
        have no move: labour = unit price x qty x produced factor, percentages = % x base.
        """
        res = super()._get_value_from_production(quantity)
        production = self.production_id
        if not production or not production.bom_id or self.product_id.cost_method not in ('fifo', 'average'):
            return res
        production = production.with_company(self.company_id)
        bom = production.bom_id
        if not bom._nffcd_has_cost_lines(production.product_id):
            return res
        raw_value = abs(sum(production.move_raw_ids.filtered(lambda m: m.state == 'done').mapped('value')))
        finished = production.move_finished_ids.filtered(
            lambda m: m.state == 'done' and not m.product_id.uom_id.is_zero(m._get_valued_qty()))
        main_quantity = sum(m._get_valued_qty() for m in finished.filtered(lambda m: m.product_id == production.product_id))
        if self.product_id == production.product_id:
            byproduct_share = sum(finished.filtered(lambda m: m.product_id != production.product_id).mapped('cost_share'))
            cost_share = float_round(1 - byproduct_share / 100, precision_rounding=0.0001)
            output_quantity = main_quantity
        else:
            cost_share = self.cost_share / 100
            output_quantity = self._get_valued_qty()
        if not output_quantity:
            return res
        produced = production.product_id.uom_id._compute_quantity(main_quantity, bom.uom_id, round=False)
        overhead = sum(amount for _line, amount in bom._nffcd_service_cost_lines(
            production.product_id, raw_value, produced / bom.product_qty))
        res['value'] += overhead * cost_share * quantity / output_quantity
        res['description'] = self.env._(
            '%(value)s for %(quantity)s %(unit)s from %(production)s',
            value=self.company_currency_id.format(res['value']), quantity=quantity,
            unit=self.product_id.uom_id.name, production=production.display_name)
        return res

    def _prepare_procurement_values(self):
        # MTO chain from a sales order with an estimate: the MO must use that estimate, not the product's BoM.
        values = super()._prepare_procurement_values()
        bom = self.sale_line_id.nffcd_estimate_bom_id
        if bom and self.product_id == (bom.product_id or self.product_id) and self.product_id.product_tmpl_id == bom.product_tmpl_id:
            values['bom_id'] = bom
        return values
