from odoo import api, fields, models


class NffcdDocArticle(models.Model):
    _name = "nffcd.doc.article"
    _description = "مقالة دليل النظام"
    _parent_store = True
    _parent_name = "parent_id"
    _order = "sort_key, id"
    _rec_name = "name"

    name = fields.Char(string="العنوان", required=True)
    icon = fields.Char(string="أيقونة", help="رمز قصير يظهر قبل العنوان، مثل 📦")
    summary = fields.Char(string="ملخص")
    has_try = fields.Boolean(
        string="فيها جرّبني", compute="_compute_has_try", store=True,
        help="المقالة فيها زرار «▶ جرّبني»: جولة على الشاشة نفسها من غير ما تكتب أو تحفظ حاجة.")
    body = fields.Html(string="المحتوى", sanitize_style=True)
    sequence = fields.Integer(string="الترتيب", default=10)
    active = fields.Boolean(string="نشط", default=True)
    parent_id = fields.Many2one(
        "nffcd.doc.article", string="القسم الأعلى", index=True, ondelete="cascade")
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many("nffcd.doc.article", "parent_id", string="المقالات الفرعية")
    child_count = fields.Integer(string="عدد الفرعي", compute="_compute_child_count")
    complete_name = fields.Char(
        string="المسار", compute="_compute_complete_name", store=True, recursive=True)
    section_id = fields.Many2one(
        "nffcd.doc.article", string="القسم", compute="_compute_tree", store=True,
        recursive=True, index=True)
    sort_key = fields.Char(compute="_compute_tree", store=True, recursive=True, index=True)
    depth = fields.Integer(compute="_compute_tree", store=True, recursive=True)
    company_ids = fields.Many2many(
        "res.company", string="الشركات",
        help="اتركها فارغة ليظهر الدليل لكل الشركات.")
    group_ids = fields.Many2many(
        "res.groups", "nffcd_doc_article_group_rel", "article_id", "group_id",
        string="يظهر لـ",
        help="المجموعات اللي تشوف القسم ده. فاضية = يظهر للكل. المقالات الفرعية بتاخد نفس الإعداد.")
    visible_group_ids = fields.Many2many(
        "res.groups", "nffcd_doc_article_visible_group_rel", "article_id", "group_id",
        compute="_compute_visible_group_ids", store=True, recursive=True)
    is_editor = fields.Boolean(compute="_compute_is_editor")
    is_editing = fields.Boolean(
        compute="_compute_is_editing",
        help="المقالة بتفتح للقراءة (اللينكات بتشتغل)؛ المحرر يدوس «تعديل المقالة» عشان يعدّل.")

    # Guide section -> the app root menus it explains. A user sees the section
    # only if they can see one of these apps (same groups as the menus).
    SECTION_MENUS = {
        "doc_purchase": ["purchase.menu_purchase_root",
                         "citadel_authority.menu_citadel_authority_root"],
        "doc_warehouse": ["stock.menu_stock_root", "nffcd_warehouse_Plus.menu_nffcd_issue_root"],
        "doc_mrp": ["mrp.menu_mrp_root"],
        "doc_accounting": ["account.menu_finance"],
        "doc_rd": ["nffcd_accounting_enhancement.menu_rd_root"],
        "doc_acc_glossary": ["account.menu_finance", "stock.menu_stock_root",
                             "nffcd_accounting_enhancement.menu_rd_root"],
        "doc_budget": ["account.menu_finance"],
        "doc_admin": ["base.menu_administration"],
        "doc_funding": ["nffcd_funding.menu_funding_root"],
        "doc_care": ["nffcd_social_care.menu_care_root"],
        "doc_legal": ["nffcd_legal.menu_legal_root"],
        "doc_gov": ["nffcd_governance.menu_gov_root"],
        "doc_office": ["nffcd_governance.menu_gov_office_root"],
        "doc_qw_admin_hr": ["hr.menu_hr_root"],
        "doc_exhibitions": ["point_of_sale.menu_point_root"],
        # «شغلك اليومي» pages (ex role pages) now sit inside their app section
        # and inherit its visibility; «الاعتمادات والتفويض» (ex manager page)
        # is second inside «المشتريات والاعتمادات». No role pages anywhere.
        "doc_role_accountant": [],
        "doc_role_storekeeper": [],
        "doc_role_purchasing": [],
        "doc_role_manager": [],
    }

    @api.depends("group_ids", "parent_id.visible_group_ids")
    def _compute_visible_group_ids(self):
        for rec in self:
            rec.visible_group_ids = rec.group_ids or rec.parent_id.visible_group_ids

    @api.model
    def _nffcd_apply_section_groups(self):
        """Set «يظهر لـ» on module sections from their app menus' groups.
        A missing app (not installed) hides its section from non-editors."""
        admin = self.env.ref("base.group_system")
        for xmlid, menus in self.SECTION_MENUS.items():
            art = self.env.ref("nffcd_system_docs.%s" % xmlid, raise_if_not_found=False)
            if not art:
                continue
            groups = self.env["res.groups"]
            open_to_all = False
            for menu_xmlid in menus:
                menu = self.env.ref(menu_xmlid, raise_if_not_found=False)
                if not menu:
                    continue
                if not menu.group_ids:
                    open_to_all = True
                groups |= menu.group_ids
            if not menus:
                art.group_ids = [(5, 0, 0)]
                continue
            art.group_ids = [(5, 0, 0)] if open_to_all else [(6, 0, (groups or admin).ids)]

    @api.depends("name", "parent_id.complete_name")
    def _compute_complete_name(self):
        for rec in self:
            if rec.parent_id:
                rec.complete_name = "%s / %s" % (rec.parent_id.complete_name, rec.name)
            else:
                rec.complete_name = rec.name

    @api.depends("sequence", "parent_id", "parent_id.sort_key", "parent_id.section_id",
                 "parent_id.depth")
    def _compute_tree(self):
        """section = top-level part under the root; sort_key keeps reading order."""
        for rec in self:
            parent = rec.parent_id
            key = "%05d" % max(rec.sequence, 0)
            rec.sort_key = "%s/%s" % (parent.sort_key, key) if parent else key
            rec.depth = parent.depth + 1 if parent else 0
            if not parent:
                rec.section_id = False
            elif not parent.parent_id:
                rec.section_id = rec
            else:
                rec.section_id = parent.section_id

    @api.depends("body")
    def _compute_has_try(self):
        for rec in self:
            rec.has_try = 'class="nffcd_try"' in (rec.body or "")

    def _compute_child_count(self):
        for rec in self:
            rec.child_count = len(rec.child_ids)

    def _compute_is_editor(self):
        editor = self.env.user.has_group("nffcd_system_docs.group_docs_editor")
        for rec in self:
            rec.is_editor = editor

    @api.depends_context("uid", "doc_edit")
    def _compute_is_editing(self):
        editor = self.env.user.has_group("nffcd_system_docs.group_docs_editor")
        for rec in self:
            rec.is_editing = editor and (bool(self.env.context.get("doc_edit")) or not rec._origin.id)

    def _reopen(self, editing):
        self.ensure_one()
        action = self.action_open_article()
        action["context"] = dict(self.env.context, doc_edit=editing)
        return action

    def action_edit_article(self):
        return self._reopen(True)

    def action_done_editing(self):
        return self._reopen(False)

    def action_open_article(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }
