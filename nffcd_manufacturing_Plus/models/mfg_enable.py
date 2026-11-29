"""«تفعيل التصنيع للجهة»: one click gives a company the 3-warehouse manufacturing layout of company 28.

  raw store   = the company's existing issue/main warehouse (renamed «مخزن الخامات»): purchases + «طلب صرف»
  workshop    = «الورشة»: manufacturing orders consume and produce here
  finished    = «مخزن المنتج التام»: sequence 1 = default sales warehouse

Routes are attached to product categories (Ahmed 2026-11-29): products in «خامات التصنيع» pull from the
raw store (else an automatic RFQ); products in «منتجات تامة الصنع» are sold from the finished store,
else manufactured in the workshop. Generalizes scripts/wood_mfg/setup_three_warehouses.py.
Idempotent: an existing layout (e.g. company 28 AMRF/AMFG/AMFP) is detected and left untouched.
"""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

RAW_CATEG = "خامات التصنيع"
FG_CATEG = "منتجات تامة الصنع"
RMI_NAME = "تسليم خامات للورشة"
FGR_NAME = "استلام منتج تام من الورشة"


class ResCompanyMfgEnable(models.Model):
    _inherit = "res.company"

    # ------------------------------------------------------------------ detection
    def _nffcd_mfg_find(self):
        """Return the existing layout as a dict (missing parts are empty recordsets)."""
        self.ensure_one()
        env = self.env(su=True, context=dict(self.env.context, active_test=False))
        WH, PT, Route = env["stock.warehouse"], env["stock.picking.type"], env["stock.route"]
        whs = WH.with_context(active_test=True).search([("company_id", "=", self.id)], order="sequence, id")
        res = dict(raw=WH, workshop=WH, finished=WH, rmi=PT, fgr=PT, raw_route=Route, fg_route=Route)
        stocks = {w.lot_stock_id.id: w for w in whs}
        # RMI = internal type raw/stock -> workshop/stock, the workshop manufactures
        for pt in PT.search([("company_id", "=", self.id), ("code", "=", "internal"),
                             ("default_location_src_id", "in", list(stocks)),
                             ("default_location_dest_id", "in", list(stocks))], order="active desc, id"):
            src, dst = stocks[pt.default_location_src_id.id], stocks[pt.default_location_dest_id.id]
            if src != dst and dst.manufacture_to_resupply:
                res.update(raw=src, workshop=dst, rmi=pt)
                break
        if not res["raw"]:
            issue = PT
            if "nffcd_is_issue" in PT._fields:  # nffcd_warehouse_Plus: the issue store is the raw store
                issue = PT.search([("company_id", "=", self.id), ("active", "=", True), ("nffcd_is_issue", "=", True)],
                                  order="sequence, id", limit=1)
            res["raw"] = issue.warehouse_id or whs.filtered(lambda w: not w.manufacture_to_resupply)[:1] or whs[:1]
            others = whs - res["raw"]
            res["workshop"] = others.filtered("manufacture_to_resupply")[:1]
        wk = res["workshop"]
        if wk:
            fgr = PT.search([("company_id", "=", self.id), ("code", "=", "internal"),
                             ("default_location_src_id", "=", wk.lot_stock_id.id),
                             ("default_location_dest_id", "in", [s for s, w in stocks.items() if w not in (wk | res["raw"])])],
                            order="active desc, id", limit=1)
            if fgr:
                res.update(fgr=fgr, finished=stocks[fgr.default_location_dest_id.id])
        if not res["finished"]:
            res["finished"] = (whs - res["raw"] - wk).filtered(lambda w: not w.manufacture_to_resupply)[:1]
        if res["rmi"]:
            res["raw_route"] = Route.search([("company_id", "=", self.id), ("rule_ids.picking_type_id", "=", res["rmi"].id)],
                                            order="active desc, id", limit=1)
        if res["fgr"]:
            res["fg_route"] = Route.search([("company_id", "=", self.id), ("rule_ids.action", "=", "push"),
                                            ("rule_ids.picking_type_id", "=", res["fgr"].id)], order="active desc, id", limit=1)
        return res

    def _nffcd_mfg_is_enabled(self):
        self.ensure_one()
        f = self._nffcd_mfg_find()
        return bool(all(f[k] and f[k].active for k in ("raw", "workshop", "finished", "rmi", "fgr", "raw_route", "fg_route"))
                    and f["raw_route"].with_context(active_test=False).categ_ids
                    and f["fg_route"].with_context(active_test=False).categ_ids)

    # ------------------------------------------------------------------ setup
    def _nffcd_mfg_enable(self):
        """Idempotent. Returns the list of Arabic change lines (empty = nothing changed)."""
        self.ensure_one()
        if self._nffcd_mfg_is_enabled():
            return []
        company = self.sudo()
        env = company.env(context=dict(company.env.context, allowed_company_ids=[company.id], lang="ar_001",
                                       tracking_disable=True, mail_create_nolog=True, nffcd_issue_no_auto=True))
        company = company.with_env(env)
        WH, PT, Route = env["stock.warehouse"], env["stock.picking.type"], env["stock.route"]
        done = []
        # warehouse_Plus: make sure «طلب صرف» sits on the raw store before sequences change
        if hasattr(company, "_nffcd_issue_ensure"):
            company._nffcd_issue_ensure()
        f = company._nffcd_mfg_find()
        codes = set(WH.with_context(active_test=False).search([("company_id", "=", company.id)]).mapped("code"))

        def new_code(base):
            code = next(c for c in [base] + ["%s%s" % (base[:4], n) for n in range(2, 10)] if c not in codes)
            codes.add(code)
            return code

        def ensure_wh(key, name, sequence, manufacture):
            wh = f[key]
            vals = {"name": name, "sequence": sequence, "manufacture_to_resupply": manufacture, "active": True}
            if not wh:
                wh = WH.create(dict(vals, code=new_code({"raw": "RM", "workshop": "MFG", "finished": "FG"}[key]),
                                    company_id=company.id, partner_id=company.partner_id.id,
                                    reception_steps="one_step", delivery_steps="ship_only",
                                    manufacture_steps="mrp_one_step"))
                done.append("تم إنشاء مخزن «%s»" % name)
            else:
                changed = {k: v for k, v in vals.items() if wh[k] != v}
                if changed:
                    wh.write(changed)
                    done.append("تم تعديل مخزن «%s»" % name)
            f[key] = wh
            return wh

        # raw keeps any name/code it already has only when it is already the raw store of a full layout
        raw = ensure_wh("raw", "%s - مخزن الخامات" % company.name, 2, False)
        workshop = ensure_wh("workshop", "%s - الورشة" % company.name, 3, True)
        finished = ensure_wh("finished", "%s - مخزن المنتج التام" % company.name, 1, False)

        def ensure_type(key, name, code, wh, src, dst):
            pt = f[key]
            vals = {"name": name, "code": "internal", "sequence_code": code, "warehouse_id": wh.id,
                    "company_id": company.id, "active": True,
                    "default_location_src_id": src.id, "default_location_dest_id": dst.id}
            if not pt:
                pt = PT.create(vals)
                done.append("تم إنشاء عملية «%s»" % name)
            elif not pt.active:
                pt.active = True
                done.append("تم تفعيل عملية «%s»" % name)
            for lang in ("en_US", "ar_001"):
                if pt.with_context(lang=lang).name != name:
                    pt.with_context(lang=lang).name = name
            if pt.sequence_id and "/" not in (pt.sequence_id.prefix or ""):
                pt.sequence_id.prefix = "%s/%s/" % (wh.code, code)
            f[key] = pt
            return pt

        rmi = ensure_type("rmi", RMI_NAME, "RMI", raw, raw.lot_stock_id, workshop.lot_stock_id)
        fgr = ensure_type("fgr", FGR_NAME, "FGR", finished, workshop.lot_stock_id, finished.lot_stock_id)

        production = workshop._get_production_location()
        customers = env.ref("stock.stock_location_customers")
        raw_rules = [
            {"sequence": 10, "action": "pull", "procure_method": "mts_else_mto",
             "name": "الورشة ← الإنتاج (من المخزون، وإلا سحب من مخزن الخامات)",
             "location_src_id": workshop.lot_stock_id.id, "location_dest_id": production.id,
             "picking_type_id": workshop.manu_type_id.id, "warehouse_id": workshop.id},
            {"sequence": 20, "action": "pull", "procure_method": "mts_else_mto",
             "name": "مخزن الخامات ← الورشة (تسليم خامات، وإلا شراء)",
             "location_src_id": raw.lot_stock_id.id, "location_dest_id": workshop.lot_stock_id.id,
             "picking_type_id": rmi.id, "warehouse_id": workshop.id},
        ]
        if "buy" in env["stock.rule"]._fields["action"].get_values(env):
            # warehouse left empty on purpose: Odoo 20 keeps the workshop warehouse on the chained procurement
            raw_rules.append({"sequence": 30, "action": "buy", "procure_method": "make_to_stock",
                              "name": "شراء ← مخزن الخامات (طلب عرض سعر تلقائي)", "location_src_id": False,
                              "location_dest_id": raw.lot_stock_id.id, "picking_type_id": raw.in_type_id.id,
                              "warehouse_id": False})
        fg_rules = [
            {"sequence": 5, "action": "pull", "procure_method": "mts_else_mto",
             "name": "مخزن المنتج التام ← العميل (من المخزون، وإلا تصنيع)",
             "location_src_id": finished.lot_stock_id.id, "location_dest_id": customers.id,
             "picking_type_id": finished.out_type_id.id, "warehouse_id": finished.id},
            # make_to_order on purpose: Odoo 20 mts_else_mto does not link the MO to this transfer
            {"sequence": 8, "action": "pull", "procure_method": "make_to_order",
             "name": "الورشة ← مخزن المنتج التام (تصنيع حسب الطلب)",
             "location_src_id": workshop.lot_stock_id.id, "location_dest_id": finished.lot_stock_id.id,
             "picking_type_id": fgr.id, "warehouse_id": False},
            {"sequence": 9, "action": "manufacture", "procure_method": "make_to_order", "name": "تصنيع في الورشة",
             "location_src_id": False, "location_dest_id": workshop.lot_stock_id.id,
             "picking_type_id": workshop.manu_type_id.id, "warehouse_id": False},
            {"sequence": 10, "action": "push", "auto": "manual", "procure_method": "make_to_stock",
             "name": "الورشة ← مخزن المنتج التام (نقل المنتج التام)",
             "location_src_id": workshop.lot_stock_id.id, "location_dest_id": finished.lot_stock_id.id,
             "picking_type_id": fgr.id, "warehouse_id": workshop.id},
        ]

        def ensure_route(key, name, rules, categ_name):
            route = f[key]
            if not route:
                route = Route.create({"name": name, "company_id": company.id, "sequence": 5,
                                      "product_selectable": True, "product_categ_selectable": True,
                                      "warehouse_selectable": False})
                done.append("تم إنشاء مسار «%s»" % name)
            elif not route.active:
                route.active = True
                done.append("تم تفعيل مسار «%s»" % name)
            for lang in ("en_US", "ar_001"):
                if not route.with_context(lang=lang).name:
                    route.with_context(lang=lang).name = name
            existing = route.with_context(active_test=False).rule_ids
            for rv in rules:
                rule = existing.filtered(lambda r: r.sequence == rv["sequence"] and r.action == rv["action"])[:1]
                vals = dict(rv, active=True, company_id=company.id)
                if not rule:
                    route.write({"rule_ids": [(0, 0, vals)]})
                    continue
                changed = {k: v for k, v in vals.items()
                           if k != "name" and (rule[k].id if isinstance(rule[k], models.BaseModel) else rule[k]) != v}
                if changed:
                    rule.write(changed)
            if not route.with_context(active_test=False).categ_ids:
                categ = env["product.category"].search([("name", "=", categ_name), ("parent_id", "=", False)], limit=1)
                if not categ:
                    categ = env["product.category"].create({"name": categ_name})
                    done.append("تم إنشاء فئة «%s»" % categ_name)
                categ.route_ids = [(4, route.id)]
                done.append("تم ربط فئة «%s» بالمسار" % categ_name)
            return route

        ensure_route("raw_route", "%s: الخامات (الورشة ← مخزن الخامات ← شراء)" % company.name, raw_rules, RAW_CATEG)
        ensure_route("fg_route", "%s: المنتج التام (بيع ← تصنيع ← مخزن المنتج التام)" % company.name, fg_rules, FG_CATEG)
        env.flush_all()
        return done or ["تم استكمال الإعداد"]


class NffcdMfgEnableWizard(models.TransientModel):
    _name = "nffcd.mfg.enable.wizard"
    _description = "تفعيل التصنيع للجهة"

    company_id = fields.Many2one("res.company", string="الجهة", default=lambda self: self.env.company,
                                 required=True, readonly=True)
    already = fields.Boolean(compute="_compute_already")
    result = fields.Text(string="النتيجة", readonly=True)

    @api.depends("company_id")
    def _compute_already(self):
        for wiz in self:
            wiz.already = bool(wiz.company_id) and wiz.company_id._nffcd_mfg_is_enabled()

    def action_enable(self):
        self.ensure_one()
        if not (self.env.user.has_group("mrp.group_mrp_manager") or self.env.user.has_group("stock.group_stock_manager")):
            raise AccessError(_("التفعيل لمدير التصنيع أو مدير المخزون فقط."))
        if self.company_id not in self.env.user.company_ids:
            raise UserError(_("اختر الجهة من أعلى الشاشة أولاً."))
        lines = self.company_id._nffcd_mfg_enable()
        self.result = "\n".join(lines) if lines else "التصنيع مفعّل بالفعل لهذه الجهة، لم يتغير شيء."
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id,
                "view_mode": "form", "target": "new", "name": self._description}
