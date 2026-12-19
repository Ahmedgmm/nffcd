import base64

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


class StockIssueCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env.company
        cls.warehouse = env["stock.warehouse"].create({
            "name": "WI Store", "code": "WIS", "company_id": cls.company.id, "buy_to_resupply": True})
        cls.expense = env["account.account"].create({
            "name": "WI materials expense", "code": "599871", "account_type": "expense",
            "company_ids": [Command.set(cls.company.ids)],
        })
        cls.stock_valuation = env["account.account"].create({
            "name": "WI stock valuation", "code": "199871", "account_type": "asset_current",
            "company_ids": [Command.set(cls.company.ids)],
        })
        cls.category = env["product.category"].create({
            "name": "WI materials",
            "property_valuation": "real_time",
            "property_cost_method": "standard",
            "property_stock_valuation_account_id": cls.stock_valuation.id,
        })
        cls.category_expense = env["account.account"].create({
            "name": "WI category expense", "code": "599872", "account_type": "expense",
            "company_ids": [Command.set(cls.company.ids)],
        })
        cls.category.property_account_expense_categ_id = cls.category_expense
        cls.vendor = env["res.partner"].create({"name": "WI vendor", "company_id": cls.company.id})

        def product(name):
            return env["product.product"].create({
                "name": name, "is_storable": True, "categ_id": cls.category.id, "standard_price": 5.0,
                "seller_ids": [Command.create({"partner_id": cls.vendor.id, "price": 5.0})],
            })

        cls.in_stock = product("WI paper")
        cls.no_stock = product("WI ink")
        for prod in (cls.in_stock, cls.no_stock):
            env["stock.warehouse.orderpoint"].create({
                "product_id": prod.id, "location_id": cls.warehouse.lot_stock_id.id,
                "warehouse_id": cls.warehouse.id, "product_min_qty": 0, "product_max_qty": 0, "trigger": "auto",
            })
        env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": cls.in_stock.id, "location_id": cls.warehouse.lot_stock_id.id, "inventory_quantity": 10,
        }).action_apply_inventory()

        # The company is already set up automatically (upgrade): use this test store and the test
        # account as the company's default expense (= the fallback), as on a fresh company.
        env["stock.picking.type"].search([("nffcd_is_issue", "=", True), ("company_id", "=", cls.company.id)]).write(
            {"nffcd_is_issue": False, "active": False})
        cls.company.expense_account_id = cls.expense
        env["stock.location"].search([("company_id", "=", cls.company.id), ("location_id.name", "=", "استهلاك الإدارات")]).write(
            {"valuation_account_id": cls.expense.id})
        cls.department = env["hr.department"].create({"name": "WI Programs", "company_id": cls.company.id})
        cls.issue_type = cls.warehouse._nffcd_issue_setup(cls.expense)
        cls.department.invalidate_recordset()

        employee_group = env.ref("base.group_user")

        def user(login, groups):
            return env["res.users"].with_context(no_reset_password=True).create({
                "name": login, "login": login, "email": "%s@example.com" % login,
                "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set(groups)],
            })

        cls.boss = user("wi.boss", [employee_group.id])
        cls.requester = user("wi.requester", [employee_group.id])
        cls.other = user("wi.other", [employee_group.id])
        cls.keeper = user("wi.keeper", [env.ref("stock.group_stock_user").id])
        boss_employee = env["hr.employee"].create({
            "name": "WI boss", "user_id": cls.boss.id, "company_id": cls.company.id,
            "department_id": cls.department.id,
        })
        env["hr.employee"].create({
            "name": "WI requester", "user_id": cls.requester.id, "company_id": cls.company.id,
            "department_id": cls.department.id, "parent_id": boss_employee.id,
        })
        env["hr.employee"].create({
            "name": "WI other", "user_id": cls.other.id, "company_id": cls.company.id,
            "department_id": cls.department.id,
        })

    def _new_request(self, user=None, lines=None):
        Picking = self.env["stock.picking"].with_user(user or self.requester).with_context(nffcd_issue_new=1)
        lines = lines or [(self.in_stock, 4), (self.no_stock, 3)]
        picking = Picking.create({
            "picking_type_id": self.issue_type.id,
            "move_ids": [Command.create({"product_id": product.id, "product_uom_qty": qty}) for product, qty in lines],
        })
        return picking


@tagged("post_install", "-at_install")
class TestStockIssue(StockIssueCommon):
    """Direct flow (company switch off): line manager approval confirms the request."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.nffcd_issue_ed_paper = False

    # --- setup ---------------------------------------------------------------
    def test_setup_creates_type_location_cost_centre(self):
        self.assertTrue(self.issue_type.nffcd_is_issue)
        self.assertEqual(self.issue_type.default_location_src_id, self.warehouse.lot_stock_id)
        location = self.department.nffcd_consumption_location_id
        self.assertEqual(location.usage, "inventory")
        self.assertEqual(location.valuation_account_id, self.expense)
        self.assertTrue(self.department.nffcd_analytic_account_id)
        self.assertEqual(self.warehouse._nffcd_issue_setup(self.expense), self.issue_type, "setup is idempotent")
        new_department = self.env["hr.department"].create({"name": "WI New", "company_id": self.company.id})
        self.assertTrue(new_department.nffcd_consumption_location_id, "new department is set up automatically")
        self.assertTrue(new_department.nffcd_analytic_account_id)

    def test_defaults_requester_department_destination(self):
        picking = self._new_request()
        self.assertEqual(picking.nffcd_requester_id, self.requester)
        self.assertEqual(picking.nffcd_department_id, self.department)
        self.assertEqual(picking.location_dest_id, self.department.nffcd_consumption_location_id)
        self.assertEqual(picking.nffcd_issue_state, "draft")
        new = self.env["stock.picking"].with_user(self.requester).with_context(nffcd_issue_new=1).new({})
        self.assertEqual(new.picking_type_id._origin, self.issue_type, "default operation = the company's request type")

    def test_stock_columns(self):
        picking = self._new_request(lines=[(self.in_stock, 4), (self.no_stock, 3)])
        paper, ink = picking.move_ids.sorted("id")
        self.assertEqual(paper.nffcd_free_qty, 10)
        self.assertEqual(paper.nffcd_availability, "enough")
        self.assertEqual(ink.nffcd_availability, "none")
        partial = self._new_request(lines=[(self.in_stock, 15)])
        self.assertEqual(partial.move_ids.nffcd_availability, "partial")

    # --- approval -------------------------------------------------------------
    def test_full_flow_approval_rfq_issue_accounting(self):
        picking = self._new_request()
        with self.assertRaises(UserError):
            picking.with_user(self.keeper).action_confirm()
        picking.with_user(self.requester).action_nffcd_issue_submit()
        self.assertEqual(picking.nffcd_issue_state, "pending")
        request = picking.citadel_authority_request_id
        self.assertEqual(request.document_type, "stock_issue")
        self.assertEqual(request.policy_id.reference, "ISSUE_%s" % self.company.id)
        self.assertEqual(request.sudo().step_ids.eligible_user_ids, self.boss, "only the line manager approves")
        with self.assertRaises(UserError):
            picking.with_user(self.keeper).button_validate()

        # The approver sees it in «تنتظر اعتمادي» and approves.
        boss_view = self.env["stock.picking"].with_user(self.boss).search([("id", "=", picking.id)])
        self.assertEqual(boss_view, picking)
        picking.with_user(self.boss).action_citadel_approve()
        self.assertTrue(picking.nffcd_issue_approved)
        self.assertEqual(picking.nffcd_issue_state, "approved")
        paper = picking.move_ids.filtered(lambda move: move.product_id == self.in_stock)
        self.assertEqual(paper.quantity, 4, "available stock is reserved at approval")

        # Shortage → standard automatic reorder rule → draft RFQ for exactly the missing qty.
        rfq_lines = self.env["purchase.order.line"].search([
            ("product_id", "=", self.no_stock.id), ("order_id.state", "=", "draft")])
        self.assertEqual(sum(rfq_lines.mapped("product_qty")), 3)
        self.assertFalse(self.env["purchase.order.line"].search([("product_id", "=", self.in_stock.id)]))
        self.assertEqual(picking.nffcd_issue_rfq_count, 1, "the RFQ is linked to the request")
        self.assertEqual(picking._nffcd_issue_rfqs(), rfq_lines.order_id)

        # Store keeper issues what is available; the rest stays in an approved backorder.
        picking.with_user(self.keeper).with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, "done")
        backorder = picking.backorder_ids
        self.assertEqual(backorder.move_ids.product_id, self.no_stock)
        self.assertTrue(backorder.nffcd_issue_approved)
        self.assertEqual(backorder.nffcd_requester_id, self.requester)
        self.assertEqual(backorder.nffcd_issue_state, "approved")

        # Consumption: Dr the category's expense account (department cost centre) / Cr stock.
        entry = paper.account_move_id
        self.assertTrue(entry, "issue posts a journal entry")
        expense_line = self.env["account.move.line"].search([("move_id", "=", entry.id), ("account_id", "=", self.category_expense.id)])
        self.assertEqual(expense_line.debit, 20.0)
        self.assertEqual(expense_line.analytic_distribution,
                         {str(self.department.nffcd_analytic_account_id.id): 100.0})
        self.assertEqual(request.state, "completed")

    def test_auto_reorder_rule_for_item_with_vendor(self):
        glue = self.env["product.product"].create({
            "name": "WI glue", "is_storable": True, "categ_id": self.category.id, "standard_price": 2.0,
            "seller_ids": [Command.create({"partner_id": self.vendor.id, "price": 2.0})],
        })
        picking = self._new_request(lines=[(glue, 2)])
        picking.with_user(self.requester).action_nffcd_issue_submit()
        picking.with_user(self.boss).action_citadel_approve()
        point = self.env["stock.warehouse.orderpoint"].search([
            ("product_id", "=", glue.id), ("location_id", "=", self.warehouse.lot_stock_id.id)])
        self.assertEqual((point.trigger, point.product_min_qty, point.product_max_qty), ("auto", 0, 0))
        rfq_lines = self.env["purchase.order.line"].search([("product_id", "=", glue.id), ("order_id.state", "=", "draft")])
        self.assertEqual(sum(rfq_lines.mapped("product_qty")), 2, "shortage bought with no manual rule")

    def test_every_employee_is_a_requester(self):
        self.assertIn(self.env.ref("nffcd_warehouse_Plus.group_issue_requester"), self.requester.all_group_ids)
        self.assertIn(self.env.ref("nffcd_warehouse_Plus.group_issue_requester"), self.keeper.all_group_ids)

    def test_store_sees_request_only_after_approval(self):
        picking = self._new_request()
        keeper_pickings = self.env["stock.picking"].with_user(self.keeper)
        self.assertFalse(keeper_pickings.search([("id", "=", picking.id)]), "draft request is not in the store's screens")
        picking.with_user(self.requester).action_nffcd_issue_submit()
        self.assertFalse(keeper_pickings.search([("id", "=", picking.id)]), "pending request is not in the store's screens")
        picking.with_user(self.boss).action_citadel_approve()
        self.assertEqual(keeper_pickings.search([("id", "=", picking.id)]), picking)
        self.assertEqual(picking.picking_type_id, self.issue_type, "store keeper finds it under the «طلب صرف» operation")
        self.assertFalse(picking.citadel_authority_requires_approval, "no approval button left on the store's screen")

    def test_team_requests(self):
        picking = self._new_request()
        self.assertEqual(picking.nffcd_team_user_ids, self.boss)
        team = self.env.ref("nffcd_warehouse_Plus.action_nffcd_issue_team")
        from odoo.tools.safe_eval import safe_eval
        domain = safe_eval(team.domain, {"uid": self.boss.id})
        self.assertEqual(self.env["stock.picking"].with_user(self.boss).search(domain), picking, "manager sees the team's draft")
        self.assertFalse(self.env["stock.picking"].with_user(self.other).search([("id", "=", picking.id)]))

    def test_reject_then_resubmit(self):
        picking = self._new_request()
        picking.with_user(self.requester).action_nffcd_issue_submit()
        self.env["citadel.authority.reject.wizard"].with_user(self.boss).create({
            "request_id": picking.citadel_authority_request_id.id, "reason": "الكمية كبيرة",
        }).action_reject()
        self.assertEqual(picking.nffcd_issue_state, "rejected")
        self.assertEqual(picking.state, "draft")
        picking.move_ids[:1].with_user(self.requester).product_uom_qty = 2
        picking.with_user(self.requester).action_nffcd_issue_submit()
        self.assertEqual(picking.nffcd_issue_state, "pending")

    def test_no_line_manager_blocks_submit(self):
        picking = self._new_request(user=self.other)
        with self.assertRaisesRegex(UserError, "مدير مباشر"):
            picking.with_user(self.other).action_nffcd_issue_submit()

    def test_empty_or_zero_lines_block_submit(self):
        picking = self._new_request(lines=[(self.in_stock, 0)])
        with self.assertRaisesRegex(UserError, "الكمية صفر"):
            picking.with_user(self.requester).action_nffcd_issue_submit()

    # --- access ---------------------------------------------------------------
    def test_requester_sees_only_own_requests(self):
        mine = self._new_request()
        theirs = self._new_request(user=self.other)
        Picking = self.env["stock.picking"].with_user(self.requester)
        self.assertEqual(Picking.search([("nffcd_is_issue", "=", True)]), mine)
        with self.assertRaises(AccessError):
            theirs.with_user(self.requester).read(["name"])
        receipt = self.env["stock.picking"].create({"picking_type_id": self.warehouse.in_type_id.id})
        with self.assertRaises(AccessError):
            receipt.with_user(self.requester).read(["name"])

    def test_views_load_for_requester(self):
        Picking = self.env["stock.picking"].with_user(self.requester)
        views = Picking.get_views([
            (self.env.ref("nffcd_warehouse_Plus.view_nffcd_issue_form").id, "form"),
            (self.env.ref("nffcd_warehouse_Plus.view_nffcd_issue_list").id, "list"),
        ])
        self.assertIn("nffcd_issue_state", views["views"]["form"]["arch"])
        menu = self.env.ref("nffcd_warehouse_Plus.menu_nffcd_issue_root")
        visible = self.env["ir.ui.menu"].with_user(self.requester)._visible_menu_ids()
        self.assertIn(menu.id, visible)
        self.assertNotIn(self.env.ref("stock.menu_stock_root").id, visible, "requesters do not see Inventory")
        app_items = self.env["ir.ui.menu"].search([("parent_id", "=", menu.id)]).filtered(lambda m: m.id in visible)
        self.assertEqual(app_items.mapped("name"), ["طلب جديد", "طلباتي", "طلبات فريقي", "طلب صنف جديد"], "the app has only these 4 items")


@tagged("post_install", "-at_install")
class TestStockIssuePaper(StockIssueCommon):
    """2026-12-19: every department request goes on paper to the executive director (G6 memo)."""

    SCAN = base64.b64encode(b"%PDF-1.4 signed").decode()

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.nffcd_issue_ed_paper = True
        groups = cls.env.ref("base.group_user")
        cls.office = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "wi.office", "login": "wi.office", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([groups.id, cls.env.ref("nffcd_governance.group_gov_office").id])]})
        cls.ed = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "wi.ed", "login": "wi.ed", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([groups.id, cls.env.ref("nffcd_governance.group_gov_executive").id])]})

    def _to_ed(self):
        picking = self._new_request()
        picking.with_user(self.requester).action_nffcd_issue_submit()
        picking.with_user(self.boss).action_citadel_approve()
        return picking

    def _record(self, memo, decision, **vals):
        memo.with_user(self.office).action_screen()
        values = {"memo_id": memo.id, "decision": decision, "scan": self.SCAN, "scan_name": "قرار.pdf"}
        values.update(vals)
        self.env["nffcd.gov.memo.decision.wizard"].with_user(self.office).create(values).action_confirm()

    def test_manager_approval_sends_memo_not_stock(self):
        picking = self._to_ed()
        memo = picking.nffcd_issue_memo_id
        self.assertTrue(memo, "manager approval creates the ED memo")
        self.assertEqual(memo.nffcd_issue_picking_id, picking)
        self.assertEqual(memo.user_id, self.requester)
        self.assertEqual(memo.department_id, self.department)
        self.assertEqual(memo.memo_type, "purchase", "a short item makes it a purchase memo")
        self.assertIn("WI ink", memo.body)
        self.assertNotEqual(memo.state, "draft")
        self.assertEqual(picking.nffcd_issue_state, "ed")
        self.assertFalse(picking.nffcd_issue_approved)
        self.assertEqual(picking.state, "draft", "nothing reserved or bought before the ED signs")
        self.assertFalse(self.env["purchase.order.line"].search([("product_id", "=", self.no_stock.id)]))
        with self.assertRaises(UserError):
            picking.with_user(self.requester).action_nffcd_issue_submit()

    def test_ed_approve_on_paper_confirms_request(self):
        picking = self._to_ed()
        memo = picking.nffcd_issue_memo_id
        self._record(memo, "approve", note="موافق")
        self.assertTrue(picking.nffcd_issue_approved)
        self.assertEqual(picking.nffcd_issue_state, "approved")
        self.assertEqual(memo.state, "closed")
        self.assertEqual(memo.decided_by_id, self.ed)
        self.assertTrue(memo.decision_attachment_ids, "signed scan kept")
        rfq_lines = self.env["purchase.order.line"].search([("product_id", "=", self.no_stock.id)])
        self.assertEqual(sum(rfq_lines.mapped("product_qty")), 3, "shortage bought after the ED signs")
        self.assertEqual(picking.nffcd_issue_rfq_count, 1)

    def test_ed_reject_then_resubmit(self):
        picking = self._to_ed()
        memo = picking.nffcd_issue_memo_id
        self._record(memo, "reject", note="مش ضروري دلوقتي")
        self.assertEqual(picking.nffcd_issue_state, "rejected")
        self.assertEqual(picking.state, "draft")
        picking.with_user(self.requester).action_nffcd_issue_submit()
        self.assertEqual(picking.nffcd_issue_state, "pending")
        self.assertFalse(picking.nffcd_issue_memo_id)
        picking.with_user(self.boss).action_citadel_approve()
        self.assertTrue(picking.nffcd_issue_memo_id)
        self.assertNotEqual(picking.nffcd_issue_memo_id, memo, "new round = new memo")

    def test_menus_inside_apps(self):
        self.env["stock.picking"]._nffcd_issue_app_menus()
        root = self.env.ref("nffcd_governance.menu_gov_office_root")
        menu = self.env["ir.ui.menu"].search([("parent_id", "=", root.id), ("name", "=", "طلبات الإدارة")])
        self.assertEqual(len(menu), 1)
        self.assertEqual(len(menu.child_id), 3)
        self.env["stock.picking"]._nffcd_issue_app_menus()
        self.assertEqual(len(menu.child_id), 3, "idempotent")
