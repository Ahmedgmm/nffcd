from unittest.mock import patch

from odoo import Command, modules
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestIssueAutoSetup(TransactionCase):
    """«طلبات الصرف» works in every company with zero manual setup (Ahmed 2026-11-29)."""

    def _company(self, name):
        # Production behaviour: Odoo creates no warehouse for a new company outside tests.
        with patch.object(modules.module, "current_test", False):
            return self.env["res.company"].create({"name": name})

    def _types(self, company):
        return self.env["stock.picking.type"].search([("nffcd_is_issue", "=", True), ("company_id", "=", company.id)])

    def test_new_company_gets_warehouse_and_issue_type(self):
        company = self._company("AI New Co")
        warehouses = self.env["stock.warehouse"].search([("company_id", "=", company.id)])
        self.assertEqual(len(warehouses), 1, "one simple warehouse")
        self.assertEqual(warehouses.name, company.name)
        issue_type = self._types(company)
        self.assertEqual(len(issue_type), 1)
        self.assertEqual(issue_type.default_location_src_id, warehouses.lot_stock_id)

    def test_setup_all_is_idempotent_and_keeps_existing_store(self):
        company = self._company("AI Mfg Co")
        store = self._types(company).warehouse_id
        workshop = self.env["stock.warehouse"].create({"name": "AI Workshop", "code": "AIW", "company_id": company.id})
        finished = self.env["stock.warehouse"].create(
            {"name": "AI Finished", "code": "AIF", "company_id": company.id, "sequence": 0})
        self.env["res.company"]._nffcd_issue_setup_all()
        self.env["res.company"]._nffcd_issue_setup_all()
        issue_type = self._types(company)
        self.assertEqual(len(issue_type), 1, "only the store issues, no type on workshop/finished goods")
        self.assertEqual(issue_type.warehouse_id, store)
        self.assertNotIn(issue_type.warehouse_id, workshop | finished)
        self.assertEqual(len(self.env["stock.warehouse"].search([("company_id", "=", company.id)])), 3)

    def test_existing_warehouse_without_issue_type(self):
        company = self._company("AI Old Co")
        self._types(company).unlink()
        self.assertFalse(self._types(company))
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", company.id)])
        company._nffcd_issue_ensure()
        self.assertEqual(self._types(company).warehouse_id, warehouse, "uses the existing warehouse, adds none")
        self.assertEqual(len(self.env["stock.warehouse"].search([("company_id", "=", company.id)])), 1)

    def test_new_request_form_opens_in_any_company(self):
        company = self._company("AI Form Co")
        self._types(company).unlink()
        self.env["stock.warehouse"].search([("company_id", "=", company.id)]).action_archive()
        user = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "ai.user", "login": "ai.user", "company_id": company.id,
            "company_ids": [Command.set(company.ids)], "group_ids": [Command.set([self.env.ref("base.group_user").id])],
        })
        Picking = self.env["stock.picking"].with_user(user).with_company(company).with_context(nffcd_issue_new=1)
        values = Picking.default_get(["picking_type_id"])
        issue_type = self._types(company)
        self.assertEqual(values["picking_type_id"], issue_type.id, "first use sets the company up silently")

    def test_department_in_new_company_gets_location(self):
        company = self._company("AI Dept Co")
        department = self.env["hr.department"].create({"name": "AI Dept", "company_id": company.id})
        company._nffcd_issue_ensure()
        self.assertTrue(department.nffcd_consumption_location_id)
        self.assertTrue(department.nffcd_analytic_account_id)
        # waste plan (2026-12-04): new consumption locations use «مصروف مستلزمات مستهلكة»
        self.assertEqual(department.nffcd_consumption_location_id.valuation_account_id,
                         company._nffcd_waste_account("consumption"))
