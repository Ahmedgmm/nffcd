"""Department requests → the executive director on paper («طلبات الإدارات»).

Decision 2026-12-19 (Ahmed): every department request (e.g. Legal asks for a laptop) needs the ED's
signature on paper before the store issues it or purchasing buys it. After the line manager approves
the «طلب صرف», a technical-office memo (G6 paper cycle) is created and submitted by itself. The office
prints it, the ED signs, the office records the decision with the signed scan:
  approve  → the request is confirmed (stock reserved, shortage → RFQ), the memo closes and is archived;
  reject   → the request shows «مرفوض» and goes back to the requester;
  clarify  → the memo comes back to the requester, who answers and re-sends it.
The same request form opens from inside every app (menu «طلبات الإدارة»).
"""

from odoo import _, api, fields, models

# App root menus that get «طلبات الإدارة» (only those installed are used).
APP_ROOT_MENUS = [
    "nffcd_legal.menu_legal_root",
    "nffcd_governance.menu_gov_office_root",
    "nffcd_governance.menu_gov_root",
    "nffcd_social_care.menu_care_root",
    "nffcd_funding.menu_funding_root",
    "nffcd_hr.menu_nffcd_volunteer_root",
    "hr.menu_hr_root",
    "account.menu_finance",
    "mrp.menu_mrp_root",
    "purchase.menu_purchase_root",
    "fleet.menu_root",
    "maintenance.menu_maintenance_title",
    "project.menu_main_pm",
]


class ResCompany(models.Model):
    _inherit = "res.company"

    nffcd_issue_ed_paper = fields.Boolean(
        string="طلبات الإدارات تُعرض على المدير التنفيذي ورقيًا", default=True,
        help="بعد اعتماد المدير المباشر تتحول كل طلبات الصرف لمذكرة للمكتب الفني ويوقعها المدير التنفيذي.",
    )


class StockPicking(models.Model):
    _inherit = "stock.picking"

    nffcd_issue_memo_id = fields.Many2one("nffcd.gov.memo", string="مذكرة المدير", copy=False, readonly=True,
                                          index="btree_not_null")

    def _nffcd_issue_memo_body(self):
        self.ensure_one()
        lines = []
        for move in self.move_ids.filtered(lambda m: m.state != "cancel"):
            availability = dict(move._fields["nffcd_availability"].selection).get(move.nffcd_availability, "")
            lines.append("- %s: %s %s (%s)" % (move.product_id.display_name, move.product_uom_qty,
                                               move.uom_id.name, availability))
        return _("طلب %(n)s من %(d)s.\nالطالب: %(r)s\n\nالأصناف المطلوبة:\n%(l)s%(note)s",
                 n=self.name, d=self.nffcd_department_id.name, r=self.nffcd_requester_id.name,
                 l="\n".join(lines),
                 note=("\n\nملاحظة الطالب: %s" % self.note) if self.note and str(self.note).strip() else "")

    def _nffcd_issue_send_to_ed(self):
        """Line manager approved → a memo for the technical office, submitted in the requester's name."""
        self.ensure_one()
        picking = self.sudo()
        short = any(m.nffcd_availability in ("partial", "none") for m in picking.move_ids)
        requester = picking.nffcd_requester_id or picking.create_uid
        memo = self.env["nffcd.gov.memo"].sudo().with_company(picking.company_id).create({
            "company_id": picking.company_id.id,
            "user_id": requester.id,
            "department_id": picking.nffcd_department_id.id,
            "memo_type": "purchase" if short else "admin",
            "subject": _("طلب %(n)s: %(p)s", n=picking.name,
                         p="، ".join(picking.move_ids.product_id.mapped("name"))[:150]),
            "body": picking._nffcd_issue_memo_body(),
            "nffcd_issue_picking_id": picking.id,
        })
        picking.nffcd_issue_memo_id = memo
        memo.with_user(requester).sudo().action_submit()
        if memo.state == "manager":
            # The memo policy has a «مدير الإدارة» step: the same manager already approved the request.
            request = memo.citadel_authority_request_id
            step = request.current_step_ids[:1]
            approver = (step.eligible_user_ids & (picking.nffcd_team_user_ids | self.env.user))[:1]
            if approver:
                request.with_user(approver).sudo().action_approve()
                memo._nffcd_gov_memo_advanced()
        picking.message_post(body=_(
            "اعتمد المدير المباشر الطلب، واتحوّل للمكتب الفني بمذكرة %s للعرض على المدير التنفيذي ورقيًا.",
            memo.name), partner_ids=requester.partner_id.ids,
            message_type="comment", subtype_xmlid="mail.mt_comment")
        return memo

    def action_nffcd_issue_open_memo(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": _("مذكرة المدير"), "res_model": "nffcd.gov.memo",
            "view_mode": "form", "res_id": self.nffcd_issue_memo_id.id,
        }

    @api.model
    def _nffcd_issue_app_menus(self):
        """«طلبات الإدارة» inside each installed app (same actions as the «طلبات الصرف» app). Idempotent."""
        Menu = self.env["ir.ui.menu"].sudo().with_context(active_test=False)
        group = self.env.ref("nffcd_warehouse_Plus.group_issue_requester")
        new_action = self.env.ref("nffcd_warehouse_Plus.action_nffcd_issue_new")
        mine_action = self.env.ref("nffcd_warehouse_Plus.action_nffcd_issue_mine")
        team_action = self.env.ref("nffcd_warehouse_Plus.action_nffcd_issue_team")
        for xmlid in APP_ROOT_MENUS:
            root = self.env.ref(xmlid, raise_if_not_found=False)
            if not root:
                continue
            parent = Menu.search([("parent_id", "=", root.id), ("name", "=", "طلبات الإدارة")], limit=1)
            if not parent:
                parent = Menu.create({"name": "طلبات الإدارة", "parent_id": root.id, "sequence": 90,
                                      "group_ids": [(6, 0, group.ids)]})
            for seq, name, action in ((10, "طلب جديد", new_action), (20, "طلباتي", mine_action),
                                      (30, "طلبات فريقي", team_action)):
                ref = "ir.actions.act_window,%s" % action.id
                if not Menu.search_count([("parent_id", "=", parent.id), ("action", "=", ref)]):
                    Menu.create({"name": name, "parent_id": parent.id, "sequence": seq, "action": ref})
        return True


class NffcdGovMemo(models.Model):
    _inherit = "nffcd.gov.memo"

    nffcd_issue_picking_id = fields.Many2one("stock.picking", string="طلب الإدارة", readonly=True, copy=False,
                                             index="btree_not_null")

    def _citadel_authority_on_final_approval(self):
        """ED signed «قبول» on paper → the request goes on to the store / purchasing; the memo closes."""
        linked = self.filtered(lambda m: m.nffcd_issue_picking_id and m.state in ("registered", "decision", "paper"))
        today = fields.Date.context_today(self)
        for memo in linked.sudo():
            picking = memo.nffcd_issue_picking_id
            memo.with_context(nffcd_gov_unlock=True).write({
                "state": "closed", "decision": memo.decision or "approve", "decision_date": today,
                "decided_by_id": (memo.decided_by_id or self.env.user).id, "closed_date": today,
                "owner_id": picking.nffcd_requester_id.id or memo.user_id.id,
                "close_note": _("وافق المدير التنفيذي، واتحوّل الطلب %s للمخزن / المشتريات للتنفيذ.", picking.name),
            })
            memo._citadel_authority_complete()
            memo.activity_unlink(["mail.mail_activity_data_todo"])
            if picking.state == "draft" and not picking.nffcd_issue_approved:
                picking._nffcd_issue_confirm()
            picking.message_post(
                body=_("وافق المدير التنفيذي على الطلب (مذكرة %(m)s). %(n)s", m=memo.name, n=memo.decision_note or ""),
                partner_ids=picking.nffcd_requester_id.partner_id.ids,
                message_type="comment", subtype_xmlid="mail.mt_comment")
            memo._nffcd_gov_auto_archive()
        others = self - linked
        if others:
            return super(NffcdGovMemo, others)._citadel_authority_on_final_approval()
        return True

    def _nffcd_gov_memo_rejected(self, reason):
        res = super()._nffcd_gov_memo_rejected(reason)
        for memo in self.sudo().filtered("nffcd_issue_picking_id"):
            memo.nffcd_issue_picking_id.message_post(
                body=_("رفض المدير التنفيذي الطلب (مذكرة %(m)s). السبب: %(r)s\nلو لسه محتاجه: عدّل الطلب واضغط «إرسال للاعتماد».",
                       m=memo.name, r=reason or ""),
                partner_ids=memo.nffcd_issue_picking_id.nffcd_requester_id.partner_id.ids,
                message_type="comment", subtype_xmlid="mail.mt_comment")
        return res
