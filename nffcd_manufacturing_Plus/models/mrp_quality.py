"""P3b QC «فحص جودة أمر التشغيل» (Ahmed 2026-12-04: approval workflow only).

Approvers come from the company's Authority policy (type «فحص جودة أمر تشغيل»). No policy = no change.
While approval is missing, «ينتج» is hidden and «طلب فحص الجودة» sends the request; after the last
approval the production user presses «ينتج» as usual. Reject = the order stays open, fix and request again.
"""
from odoo import fields, models

OPEN_STATES = ("confirmed", "progress", "to_close")


class MrpProduction(models.Model):
    _name = "mrp.production"
    _inherit = ["mrp.production", "citadel.authority.mixin"]

    _citadel_guard_fields = {"product_id", "bom_id"}
    _citadel_auto_execute = False

    def _compute_citadel_authority_requires_approval(self):
        open_mos = self.filtered(lambda p: p.state in OPEN_STATES and p.company_id)
        (self - open_mos).citadel_authority_requires_approval = False
        if open_mos:
            super(MrpProduction, open_mos)._compute_citadel_authority_requires_approval()

    def action_nffcd_request_qc(self):
        """«طلب فحص الجودة»."""
        for production in self.filtered(lambda p: p.state in OPEN_STATES):
            production._citadel_authority_start(require_policy=True)
        return True

    def button_mark_done(self):
        blocked = self.browse()
        for production in self.filtered(lambda p: p.state in OPEN_STATES):
            if not production._citadel_authority_gate():
                blocked |= production
        blocked._citadel_authority_notify_blocked()
        todo = self - blocked
        if not todo:
            return True
        result = super(MrpProduction, todo.with_context(citadel_business_action=True)).button_mark_done()
        todo.filtered(lambda p: p.state == "done")._citadel_authority_complete()
        return result

    def _citadel_authority_on_final_approval(self):
        self.sudo().message_post(body=self.env._(
            "اتعتمد فحص الجودة. الخطوة الجاية: مسئول التصنيع يضغط «ينتج» عشان يقفل أمر التشغيل."))
        return False

    def _citadel_authority_document_type(self):
        return "mfg_quality"

    def _citadel_authority_amount(self):
        self.ensure_one()
        return abs(self.product_qty * self.product_id.standard_price)

    def _citadel_authority_currency(self):
        return self.company_id.currency_id

    def _citadel_authority_date(self):
        return fields.Date.context_today(self)

    def _citadel_authority_requester(self):
        return self.user_id or self.create_uid

    def _citadel_authority_manager_users(self):
        return self.sudo()._citadel_authority_requester().employee_id.parent_id.user_id

    def _citadel_authority_fingerprint_values(self):
        self.ensure_one()
        return {
            **super()._citadel_authority_fingerprint_values(),
            "product_id": self.product_id.id,
            "bom_id": self.bom_id.id,
        }
