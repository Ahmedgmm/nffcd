"""Quarterly exhibition profit «أرباح المعارض» (P3a-2 C1, marketing regulation 2015) — report only.

Per exhibition and quarter: POS sales − cost of goods sold − expenses charged to the exhibition's
analytic account = net profit; 40% staff pool (53 keepers / 8 manager / 5 marketing / 4 services /
15 stores / 15 accounts) and 60% retained. Payroll payout is a later step.
"""
from odoo import fields, models, tools

STAFF_POOL_PERCENT = 40.0
POOL_SPLIT = [
    ("أمناء المعارض (بالتساوي)", 53.0), ("مدير المعارض", 8.0), ("التسويق", 5.0),
    ("الخدمات", 4.0), ("المخازن", 15.0), ("الحسابات", 15.0),
]


class NffcdExhibitionProfit(models.Model):
    _name = "nffcd.exhibition.profit"
    _description = "أرباح المعارض الربع سنوية"
    _auto = False
    _order = "quarter desc, location_id"

    quarter = fields.Date(string="الربع (بداية)", readonly=True)
    location_id = fields.Many2one("stock.location", string="المعرض", readonly=True)
    company_id = fields.Many2one("res.company", string="الجهة", readonly=True)
    currency_id = fields.Many2one("res.currency", readonly=True)
    sales = fields.Monetary(string="المبيعات", readonly=True)
    cost = fields.Monetary(string="تكلفة البضاعة", readonly=True, groups="nffcd_warehouse_Plus.group_show_cost")
    expenses = fields.Monetary(string="المصروفات", readonly=True)
    net_profit = fields.Monetary(string="صافي الربح", readonly=True)
    staff_pool = fields.Monetary(string="حصة العاملين 40%", readonly=True)
    retained = fields.Monetary(string="المُجنَّب 60%", readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        pct = STAFF_POOL_PERCENT / 100.0
        self.env.cr.execute(f"""
            CREATE VIEW {self._table} AS (
            WITH src AS (
                SELECT loc.id AS location_id, loc.company_id,
                       date_trunc('quarter', po.date_order)::date AS quarter,
                       pol.price_subtotal AS sales, COALESCE(pol.total_cost, 0) AS cost, 0.0 AS expenses
                  FROM pos_order_line pol
                  JOIN pos_order po ON po.id = pol.order_id
                  JOIN stock_location loc ON loc.nffcd_pos_config_id = po.config_id
                 WHERE po.state IN ('paid', 'done')
                UNION ALL
                SELECT loc.id, loc.company_id, date_trunc('quarter', aml.date)::date,
                       0.0, 0.0, aml.balance * d.value::numeric / 100.0
                  FROM account_move_line aml
                  JOIN account_account acc ON acc.id = aml.account_id
                  CROSS JOIN LATERAL jsonb_each_text(aml.analytic_distribution) d
                  JOIN stock_location loc ON loc.nffcd_is_exhibition AND loc.nffcd_analytic_account_id IS NOT NULL
                       AND d.key ~ ('(^|,)' || loc.nffcd_analytic_account_id || '(,|$)')
                 WHERE aml.parent_state = 'posted' AND acc.account_type LIKE 'expense%%'
                   AND aml.analytic_distribution IS NOT NULL
            ), agg AS (
                SELECT location_id, company_id, quarter,
                       SUM(sales) AS sales, SUM(cost) AS cost, SUM(expenses) AS expenses
                  FROM src GROUP BY location_id, company_id, quarter
            )
            SELECT row_number() OVER (ORDER BY agg.quarter, agg.location_id) AS id,
                   agg.location_id, agg.company_id, agg.quarter, c.currency_id,
                   agg.sales, agg.cost, agg.expenses,
                   agg.sales - agg.cost - agg.expenses AS net_profit,
                   GREATEST(agg.sales - agg.cost - agg.expenses, 0) * {pct} AS staff_pool,
                   (agg.sales - agg.cost - agg.expenses) - GREATEST(agg.sales - agg.cost - agg.expenses, 0) * {pct} AS retained
              FROM agg JOIN res_company c ON c.id = agg.company_id
            )""")

    def _nffcd_pool_split(self):
        """[(label, percent, amount)] of the staff pool for the print."""
        self.ensure_one()
        return [(label, percent, self.staff_pool * percent / 100.0) for label, percent in POOL_SPLIT]
