"""Waste «الهالك» (P3b, plan agreed with Ahmed 2026-12-04): standard Odoo 20 scrap, no new model.

Under «Perpetual (at invoicing)» a stock move posts at once when its other location has a
«Stock Valuation Account» (``stock_account`` ``_should_create_account_move``). So every company gets,
automatically (install/upgrade, new company, new warehouse):

* 4 Arabic expense accounts in group 51 (shared chart, ≤70% of the group):
  «هالك المخزون», «تكلفة الإنتاج تحت التشغيل», «مصروف مستلزمات مستهلكة», «فروق جرد»;
* a waste location «الهالك» (the company's scrap location) and the accounts on the scrap,
  production, department-consumption and inventory-adjustment locations (only where empty);
* category defaults taken from the root category (Odoo 20 «البضائع», the old «All"):
  its accounts become the company defaults, so every new category copies them, and new categories
  are «Perpetual». Existing categories keep their accounts; their valuation was switched to «Perpetual»
  once by migration 20.0.1.12.0 (Ahmed 2026-12-05; no revaluation, old moves not re-posted).
"""
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

WASTE_ACCOUNTS = {
    "scrap": "هالك المخزون",
    "production": "تكلفة الإنتاج تحت التشغيل",
    "consumption": "مصروف مستلزمات مستهلكة",
    "adjustment": "فروق جرد",
}
WASTE_GROUP = "51"          # تكاليف النشاط (clean chart, prefix 5)
WASTE_GROUP_MAX = 69        # ≤70% of the 2-digit segment
STOCK_VALUATION_CODE = "1141"
WASTE_LOCATION_NAME = "الهالك"
CONSUMPTION_PARENT = "استهلاك الإدارات"
CATEGORY_FIELDS = {
    # category property -> company default field
    "property_valuation": "inventory_valuation",
    "property_stock_valuation_account_id": "account_stock_valuation_id",
    "property_stock_journal": "account_stock_journal_id",
    "property_account_expense_categ_id": "expense_account_id",
    "property_account_income_categ_id": "income_account_id",
}


class StockLocationWaste(models.Model):
    _inherit = "stock.location"

    nffcd_is_waste = fields.Boolean(
        string="مكان الهالك", copy=False,
        help="المكان اللي بيروح له الهالك (التالف أثناء التشغيل أو التخزين). قيمته بتتقيد على حساب «هالك المخزون» فوراً.")


class ResCompanyWaste(models.Model):
    _inherit = "res.company"

    def _compute_scrap_location_id(self):
        """The flagged «الهالك» location is the company scrap location (std = lowest inventory location,
        which here is often the adjustment location)."""
        super()._compute_scrap_location_id()
        waste = self.env["stock.location"].sudo().search(
            [("nffcd_is_waste", "=", True), ("company_id", "in", self.ids)], order="id")
        by_company = {}
        for location in waste:
            by_company.setdefault(location.company_id.id, location)
        for company in self:
            if company.id in by_company:
                company.scrap_location_id = by_company[company.id]

    def _nffcd_issue_ensure(self):
        res = super()._nffcd_issue_ensure()
        self._nffcd_waste_ensure()
        return res

    # ------------------------------------------------------------------ setup
    def _nffcd_waste_ensure(self):
        """Idempotent per company: accounts, waste location, location accounts, category defaults."""
        for company in self.sudo():
            if not self.env["stock.warehouse"].sudo().search_count([("company_id", "=", company.id)]):
                continue
            accounts = {key: company._nffcd_waste_account(key) for key in WASTE_ACCOUNTS}
            company._nffcd_waste_category_defaults()
            company._nffcd_waste_locations(accounts)
        return True

    def _nffcd_waste_account(self, key):
        """Find the account by name in the company tree (link it to this company), else create it."""
        self.ensure_one()
        name = WASTE_ACCOUNTS[key]
        root = self.root_id
        tree = self.search([("id", "child_of", root.id)])
        Account = self.env["account.account"].sudo().with_company(root).with_context(lang="ar_001")
        account = Account.search([("company_ids", "in", tree.ids), ("name", "=", name)], limit=1)
        if not account:
            account = Account.with_context(lang="en_US").search(
                [("company_ids", "in", tree.ids), ("name", "=", name)], limit=1)
        if account:
            if self not in account.company_ids:
                account.company_ids = [(4, self.id)]
            return account
        used = {code for code in Account.search(
            [("company_ids", "in", tree.ids), ("code", "=like", WASTE_GROUP + "__")]).mapped("code")}
        code = next((WASTE_GROUP + "%02d" % n for n in range(1, WASTE_GROUP_MAX + 1)
                     if WASTE_GROUP + "%02d" % n not in used), False)
        if not code:
            _logger.warning("NFFCD waste: group %s is full, account «%s» not created", WASTE_GROUP, name)
            return Account
        return Account.with_context(lang="en_US").create({
            "code": code, "name": name, "account_type": "expense_direct_cost",
            "company_ids": [(6, 0, self.ids)],
        })

    def _nffcd_waste_category_defaults(self):
        """Root category («البضائع» / «All») = source of the company defaults; new categories are Perpetual.
        Existing categories keep their accounts (written on them if the default would move them)."""
        self.ensure_one()
        company = self.with_company(self)
        Category = self.env["product.category"].sudo().with_company(self)
        root = self.env.ref("product.product_category_goods", raise_if_not_found=False) \
            or Category.search([("parent_id", "=", False)], order="id", limit=1)
        root = root.sudo().with_company(self)
        wanted = {}
        for cat_field, co_field in CATEGORY_FIELDS.items():
            wanted[co_field] = root[cat_field] if root else company[co_field]
        wanted["inventory_valuation"] = "real_time"
        if not wanted["account_stock_valuation_id"]:
            wanted["account_stock_valuation_id"] = self.env["account.account"].sudo().with_company(self).search(
                [("company_ids", "in", self.id), ("code", "=", STOCK_VALUATION_CODE)], limit=1)
        if not wanted["account_stock_journal_id"]:
            wanted["account_stock_journal_id"] = self.env["account.journal"].sudo().search(
                [("company_id", "=", self.id), ("type", "=", "general")], order="sequence, id", limit=1)
        if not (wanted["account_stock_valuation_id"] and wanted["account_stock_journal_id"]):
            wanted.pop("inventory_valuation")  # no chart yet: Perpetual could not post, keep the company as is
        vals = {}
        for co_field, value in wanted.items():
            if not value:
                continue
            current = company[co_field]
            if (current.id if hasattr(current, "id") else current) != (value.id if hasattr(value, "id") else value):
                vals[co_field] = value.id if hasattr(value, "id") else value
        if not vals:
            return False
        # existing categories keep their accounts; valuation follows the company (Ahmed 2026-12-05: all Perpetual)
        pinned = [f for f in CATEGORY_FIELDS if f != "property_valuation"]
        categories = Category.search([])
        before = {cat.id: {f: cat[f] for f in pinned} for cat in categories}
        company.write(vals)
        self.env.invalidate_all()
        for cat in categories:
            changed = {f: (v.id if hasattr(v, "id") else v) for f, v in before[cat.id].items() if cat[f] != v}
            if changed:
                cat.write(changed)
        return True

    def _nffcd_waste_switch_perpetual(self):
        """One-time (migration 20.0.1.12.0, Ahmed 2026-12-05): every existing «Periodic» category becomes
        «Perpetual» in companies that can post (stock valuation account + stock journal). No revaluation;
        old done moves are not posted again. Later manual choices are left alone (not in the upgrade hook)."""
        switched = 0
        for company in self.sudo():
            company = company.with_company(company)
            if not (company.account_stock_valuation_id and company.account_stock_journal_id):
                continue
            categories = self.env["product.category"].sudo().with_company(company).search([])
            periodic = categories.filtered(lambda c: c.property_valuation != "real_time")
            if periodic:
                periodic.write({"property_valuation": "real_time"})
                switched += len(periodic)
        _logger.info("NFFCD waste: %s category/company valuations switched to Perpetual", switched)
        return switched

    def _nffcd_waste_locations(self, accounts):
        self.ensure_one()
        Location = self.env["stock.location"].sudo().with_context(active_test=False)
        Default = self.env["ir.default"].sudo()
        adjustment = Location.browse(Default._get("product.template", "property_stock_inventory", company_id=self.id) or [])
        production = Location.browse(Default._get("product.template", "property_stock_production", company_id=self.id) or [])
        if not production.exists():
            production = Location.search([("usage", "=", "production"), ("company_id", "=", self.id)], order="id", limit=1)
        waste = Location.search([("nffcd_is_waste", "=", True), ("company_id", "=", self.id)], limit=1)
        if not waste:
            waste = Location.search([
                ("usage", "=", "inventory"), ("company_id", "=", self.id), ("id", "not in", adjustment.ids),
                ("name", "in", ["Scrap", WASTE_LOCATION_NAME, "مخلفات التصنيع"]),
            ], order="id", limit=1)
            if waste:
                waste.write({"nffcd_is_waste": True, "name": WASTE_LOCATION_NAME, "active": True})
            else:
                waste = Location.create({"name": WASTE_LOCATION_NAME, "usage": "inventory",
                                         "company_id": self.id, "nffcd_is_waste": True})
        pairs = [(waste, "scrap"), (production, "production"), (adjustment, "adjustment")]
        pairs += [(loc, "consumption") for loc in Location.search([
            ("usage", "=", "inventory"), ("company_id", "=", self.id),
            ("location_id.name", "=", CONSUMPTION_PARENT)])]
        for location, key in pairs:
            if location.exists() and not location.valuation_account_id and accounts.get(key):
                location.valuation_account_id = accounts[key]
        self.invalidate_recordset(["scrap_location_id"])
        return waste


class StockWarehouseWaste(models.Model):
    _inherit = "stock.warehouse"

    def _nffcd_issue_setup(self, expense_account):
        """New department-consumption locations use «مصروف مستلزمات مستهلكة» (existing ones keep theirs)."""
        company = self.company_id[:1] or self.env.company
        consumption = company.sudo()._nffcd_waste_account("consumption") if company else False
        return super()._nffcd_issue_setup(consumption or expense_account)
