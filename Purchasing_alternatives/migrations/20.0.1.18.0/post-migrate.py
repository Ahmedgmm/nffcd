"""Quantities are never split between vendors any more (Ahmed 2026-12-10).

* Every offer is priced on the requested quantity: recompute the stored line totals.
* Old «توزيع الكميات» (split) decisions:
  - applied/locked comparisons keep their history as «ترسية بالبند»: per item the vendor that
    received the largest quantity is marked awarded (purchase orders are not touched);
  - draft comparisons lose the decision and must be decided again.
* Draft comparisons with a pending/approved committee request are withdrawn: the approved
  offer (with quantities) no longer matches the new comparison.
The old ``offered_qty`` column is dropped by Odoo when the field record is removed.
"""
from odoo import SUPERUSER_ID, api
from odoo.tools.sql import column_exists


def migrate(cr, version):
    if not column_exists(cr, "purchase_alternative_line", "offered_qty"):
        return
    cr.execute("""
        UPDATE purchase_alternative_line line
           SET price_subtotal = COALESCE(order_line.product_qty, 0) * COALESCE(line.price_unit, 0)
          FROM purchase_order_line order_line
         WHERE order_line.id = line.purchase_order_line_id
    """)
    cr.execute("""
        UPDATE purchase_alternative_line line
           SET is_awarded = TRUE
          FROM (
                SELECT DISTINCT ON (line.purchase_order_line_id) line.id
                  FROM purchase_alternative_line line
                  JOIN purchase_alternative_comparison comparison ON comparison.id = line.comparison_id
                  JOIN purchase_alternative_vendor vendor ON vendor.id = line.vendor_id
                 WHERE comparison.decision_type = 'split'
                   AND comparison.state != 'draft'
                   AND NOT COALESCE(vendor.is_reference, FALSE)
                   AND COALESCE(line.offered_qty, 0) > 0
              ORDER BY line.purchase_order_line_id, line.offered_qty DESC, vendor.sequence, vendor.id
               ) winner
         WHERE line.id = winner.id
    """)
    cr.execute("""
        UPDATE purchase_alternative_comparison
           SET decision_type = 'item'
         WHERE decision_type = 'split' AND state != 'draft'
    """)
    cr.execute("""
        UPDATE purchase_alternative_comparison
           SET decision_type = NULL, decision_vendor_id = NULL
         WHERE decision_type = 'split' AND state = 'draft'
     RETURNING id
    """)
    reset_ids = {row[0] for row in cr.fetchall()}

    env = api.Environment(cr, SUPERUSER_ID, {})
    drafts = env["purchase.alternative.comparison"].search([("state", "=", "draft")])
    open_requests = drafts.citadel_authority_request_id.filtered(lambda request: request.state in ("pending", "approved"))
    withdrawn = drafts.filtered(lambda comparison: comparison.citadel_authority_request_id in open_requests)
    open_requests._citadel_cancel("cancelled", "تحديث مقارنة العروض: الكمية لا تُقسم بين الموردين")
    for comparison in withdrawn | drafts.browse(reset_ids):
        comparison.message_post(body=(
            "تم تحديث المقارنة: كل مورد يُسعّر على الكمية المطلوبة كاملة، والقرار إما «ترسية» على مورد واحد "
            "أو «ترسية بالبند». سُحب القرار السابق؛ راجع الأسعار واختر القرار من جديد."
        ))
