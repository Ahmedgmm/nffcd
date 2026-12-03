"""Exhibition sales rules «قواعد البيع» (P3a-2 S2, marketing regulation 2015).

Standard Odoo does the work: quotation → sales order → down-payment invoice → delivery → invoice.
Two editable numbers on the payment term add the rest:

* «تذكير بعد (أيام)»: confirming an order with this term schedules a To-Do for the salesperson
  (reservation = 20% down payment, rest within 7 days).
* «مصاريف تقسيط %»: the order gets / keeps one «مصاريف تقسيط» line = % of the other lines,
  and the order needs the executive director's approval (Authority policy, document type sale_order).
"""
from datetime import timedelta

from odoo import Command, _, api, fields, models

FEE_PRODUCT = "nffcd_warehouse_Plus.product_instalment_fee"


class AccountPaymentTerm(models.Model):
    _inherit = "account.payment.term"

    nffcd_fee_percent = fields.Float(
        string="مصاريف تقسيط %", help="لو أكبر من صفر: يُضاف سطر «مصاريف تقسيط» بهذه النسبة على أمر البيع، "
                                     "ويحتاج الأمر اعتماد المدير التنفيذي.")
    nffcd_reminder_days = fields.Integer(
        string="تذكير بعد (أيام)", help="لو أكبر من صفر: عند تأكيد أمر البيع يُسجَّل تذكير للبائع بعد هذه الأيام "
                                        "لمتابعة باقي المبلغ (الحجز).")


class SaleOrder(models.Model):
    _inherit = "sale.order"

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        orders._nffcd_sync_instalment_fee()
        return orders

    def write(self, vals):
        result = super().write(vals)
        if not self.env.context.get("nffcd_fee_sync") and ({"payment_term_id", "order_line"} & set(vals)):
            self._nffcd_sync_instalment_fee()
        return result

    def _nffcd_sync_instalment_fee(self):
        """Keep one fee line = fee % × the other lines (draft quotations only)."""
        product = self.env.ref(FEE_PRODUCT, raise_if_not_found=False)
        if not product:
            return
        for order in self.filtered(lambda o: o.state in ("draft", "sent")).with_context(nffcd_fee_sync=True):
            percent = order.payment_term_id.nffcd_fee_percent
            fee_lines = order.order_line.filtered(lambda l: l.product_id == product)
            base = sum((order.order_line - fee_lines).filtered(lambda l: not l.display_type).mapped("price_subtotal"))
            price = order.currency_id.round(base * percent / 100.0)
            if not percent or not base:
                if fee_lines:
                    order.order_line = [Command.unlink(line.id) for line in fee_lines]
                continue
            if fee_lines:
                commands = [Command.update(fee_lines[0].id, {"price_unit": price, "product_uom_qty": 1})]
                commands += [Command.unlink(line.id) for line in fee_lines[1:]]
                if fee_lines[0].price_unit != price or len(fee_lines) > 1:
                    order.order_line = commands
            else:
                order.order_line = [Command.create({
                    "product_id": product.id, "product_uom_qty": 1, "price_unit": price,
                    "name": _("مصاريف تقسيط %s%%", percent), "tax_ids": [Command.clear()],
                })]

    def action_confirm(self):
        result = super().action_confirm()
        todo = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
        for order in self.filtered(lambda o: o.state == "sale" and o.payment_term_id.nffcd_reminder_days > 0):
            order.activity_schedule(
                activity_type_id=todo.id if todo else False,
                date_deadline=fields.Date.context_today(order) + timedelta(days=order.payment_term_id.nffcd_reminder_days),
                summary=_("متابعة باقي الحجز"),
                note=_("انتهت مدة الحجز (%s يوم): تأكد إن العميل دفع الباقي، وإلا ألغِ الأمر.",
                       order.payment_term_id.nffcd_reminder_days),
                user_id=(order.user_id or self.env.user).id,
            )
        return result

    # ------------------------------------------------------------------ setup
    @api.model
    def _nffcd_exh_sales_setup_all(self):
        companies = self.env["stock.warehouse"].sudo().search([("code", "=", "EXH")]).company_id
        for company in companies:
            self._nffcd_exh_instalment_policy(company)
        return True

    @api.model
    def _nffcd_exh_instalment_policy(self, company):
        """Authority policy: sales orders with an instalment term → المدير التنفيذي (once per company)."""
        Policy = self.env["citadel.authority.policy"].sudo().with_context(active_test=False)
        reference = "EXH_INSTALMENT_%s" % company.id
        policy = Policy.search([("reference", "=", reference), ("company_id", "=", company.id)], limit=1)
        if policy:
            return policy
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        role = Role.search([("code", "=", "EXH_EXECUTIVE"), ("company_id", "=", company.id)], limit=1)
        if not role:
            role = Role.create({
                "name": "المدير التنفيذي", "code": "EXH_EXECUTIVE", "company_id": company.id, "resolver": "group",
                "group_id": self.env.ref("nffcd_warehouse_Plus.group_exhibition_executive").id,
                "description": "مستخدمو مجموعة «المعارض: المدير التنفيذي» في الجهة.",
            })
        role.active = True
        return Policy.create({
            "name": "بيع بالتقسيط - اعتماد المدير التنفيذي", "reference": reference,
            "company_id": company.id, "document_type": "sale_order", "apply_to_child_companies": False,
            "domain": "[('payment_term_id.nffcd_fee_percent', '>', 0)]", "sequence": 5,
            "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "approval_mode": "any"})],
        })


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def write(self, vals):
        result = super().write(vals)
        if not self.env.context.get("nffcd_fee_sync") and (
                {"product_uom_qty", "price_unit", "discount", "product_id"} & set(vals)):
            self.order_id._nffcd_sync_instalment_fee()
        return result
