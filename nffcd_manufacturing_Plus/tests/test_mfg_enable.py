from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestMfgEnable(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار التصنيع"})
        cls.env.user.company_ids = [(4, cls.company.id)]
        WH = cls.env["stock.warehouse"]
        if not WH.search([("company_id", "=", cls.company.id)]):  # nffcd_warehouse_Plus creates one by itself
            WH.with_company(cls.company).create({"name": cls.company.name, "code": "WH", "company_id": cls.company.id})
        cls.main = WH.search([("company_id", "=", cls.company.id)], order="sequence, id", limit=1)

    def _enable(self):
        wiz = self.env["nffcd.mfg.enable.wizard"].with_company(self.company).create({})
        self.assertEqual(wiz.company_id, self.company)
        wiz.action_enable()
        return wiz

    def _snapshot(self):
        c = self.company.id
        env = self.env(context=dict(self.env.context, active_test=False))
        return {m: sorted(env[m].search([("company_id", "=", c)]).mapped(lambda r: (r.id, r.display_name)))
                for m in ("stock.warehouse", "stock.picking.type", "stock.route", "stock.rule", "stock.location")}

    def test_enable_creates_layout(self):
        self.assertFalse(self.company._nffcd_mfg_is_enabled())
        wiz = self._enable()
        self.assertIn("تم إنشاء مخزن", wiz.result)
        f = self.company._nffcd_mfg_find()
        self.assertEqual(f["raw"], self.main, "the existing warehouse becomes the raw store")
        self.assertEqual(f["raw"].name, "جهة اختبار التصنيع - مخزن الخامات")
        self.assertEqual(f["workshop"].name, "جهة اختبار التصنيع - الورشة")
        self.assertEqual(f["finished"].name, "جهة اختبار التصنيع - مخزن المنتج التام")
        self.assertEqual((f["finished"].sequence, f["raw"].sequence, f["workshop"].sequence), (1, 2, 3))
        self.assertTrue(f["workshop"].manufacture_to_resupply)
        self.assertFalse(f["raw"].manufacture_to_resupply or f["finished"].manufacture_to_resupply)
        self.assertEqual(self.env["stock.warehouse"].search([("company_id", "=", self.company.id)], limit=1),
                         f["finished"], "finished store is the default sales warehouse")
        mo_types = self.env["stock.picking.type"].search([("company_id", "=", self.company.id),
                                                          ("code", "=", "mrp_operation")])
        self.assertEqual(mo_types.warehouse_id, f["workshop"], "only the workshop manufactures")
        self.assertEqual(f["rmi"].name, "تسليم خامات للورشة")
        self.assertEqual(f["rmi"].warehouse_id, f["raw"])
        self.assertEqual(f["rmi"].sequence_id.prefix, "%s/RMI/" % f["raw"].code)
        self.assertEqual(f["fgr"].sequence_id.prefix, "%s/FGR/" % f["finished"].code)
        self.assertEqual(f["fgr"].name, "استلام منتج تام من الورشة")
        self.assertEqual(f["fgr"].default_location_dest_id, f["finished"].lot_stock_id)
        self.assertEqual(f["raw_route"].categ_ids.name, "خامات التصنيع")
        self.assertEqual(f["fg_route"].categ_ids.name, "منتجات تامة الصنع")
        self.assertEqual(sorted(f["fg_route"].rule_ids.mapped("action")), ["manufacture", "pull", "pull", "push"])
        self.assertIn("pull", f["raw_route"].rule_ids.mapped("action"))
        self.assertTrue(self.company._nffcd_mfg_is_enabled())
        if "nffcd_is_issue" in self.env["stock.picking.type"]._fields:
            issue = self.env["stock.picking.type"].search([("company_id", "=", self.company.id),
                                                           ("nffcd_is_issue", "=", True)])
            self.assertEqual(issue.warehouse_id, f["raw"], "«طلب صرف» stays on the raw store")
            self.company._nffcd_issue_ensure()
            issue = self.env["stock.picking.type"].search([("company_id", "=", self.company.id),
                                                           ("nffcd_is_issue", "=", True)])
            self.assertEqual(issue.warehouse_id, f["raw"])

    def test_second_click_changes_nothing(self):
        self._enable()
        before = self._snapshot()
        wiz = self._enable()
        self.assertIn("مفعّل بالفعل", wiz.result)
        self.assertEqual(self.company._nffcd_mfg_enable(), [])
        self.assertEqual(before, self._snapshot())
        self.assertTrue(self.env["nffcd.mfg.enable.wizard"].with_company(self.company).create({}).already)

    def test_flow_mo_pulls_raw_and_sale_manufactures(self):
        self._enable()
        f = self.company._nffcd_mfg_find()
        Categ = self.env["product.category"]
        raw_cat = Categ.search([("name", "=", "خامات التصنيع"), ("parent_id", "=", False)])
        fg_cat = Categ.search([("name", "=", "منتجات تامة الصنع"), ("parent_id", "=", False)])
        P = self.env["product.product"].with_company(self.company)
        comp = P.create({"name": "خامة اختبار", "is_storable": True, "categ_id": raw_cat.id, "company_id": self.company.id})
        prod = P.create({"name": "منتج اختبار", "is_storable": True, "categ_id": fg_cat.id, "company_id": self.company.id})
        self.env["mrp.bom"].create({"product_tmpl_id": prod.product_tmpl_id.id, "company_id": self.company.id,
                                    "product_qty": 1, "bom_line_ids": [(0, 0, {"product_id": comp.id, "product_qty": 2})]})
        Group = self.env["stock.rule"].with_company(self.company)
        Group.run([Group.Procurement(prod, 1, prod.uom_id, self.env.ref("stock.stock_location_customers"),
                                     "TEST", "TEST", self.company,
                                     {"warehouse_id": f["finished"], "route_ids": self.env["stock.route"]})])
        mo = self.env["mrp.production"].search([("product_id", "=", prod.id)])
        self.assertEqual(len(mo), 1, "a sale shortage makes one MO")
        self.assertEqual(mo.picking_type_id.warehouse_id, f["workshop"])
        fgr = self.env["stock.move"].search([("product_id", "=", prod.id), ("picking_type_id", "=", f["fgr"].id)])
        self.assertEqual(len(fgr), 1, "one workshop -> finished transfer, no duplicate")
        rmi = self.env["stock.move"].search([("product_id", "=", comp.id), ("picking_type_id", "=", f["rmi"].id)])
        self.assertEqual(rmi.product_uom_qty, 2, "missing components are pulled from the raw store")

    def test_company_28_untouched(self):
        c28 = self.env["res.company"].browse(28).exists()
        wh = self.env["stock.warehouse"].search([("company_id", "=", 28), ("code", "=", "AMRF")])
        if not (c28 and wh):
            self.skipTest("no company 28 layout in this database")
        self.assertTrue(c28._nffcd_mfg_is_enabled())
        f = c28._nffcd_mfg_find()
        self.assertEqual(f["raw"].code, "AMRF")
        self.assertEqual(f["workshop"].code, "AMFG")
        self.assertEqual(f["finished"].code, "AMFP")
        self.company, keep = c28, self.company
        before = self._snapshot()
        self.assertEqual(c28._nffcd_mfg_enable(), [])
        self.assertEqual(before, self._snapshot())
        self.company = keep

    def test_access(self):
        user = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "مستخدم عادي", "login": "mfg.enable.plain", "company_id": self.company.id,
            "company_ids": [(6, 0, [self.company.id])],
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])]})
        with self.assertRaises(AccessError):
            self.env["nffcd.mfg.enable.wizard"].with_user(user).create({})
