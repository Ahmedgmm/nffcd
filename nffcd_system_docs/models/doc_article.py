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
    is_editor = fields.Boolean(compute="_compute_is_editor")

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

    def _compute_child_count(self):
        for rec in self:
            rec.child_count = len(rec.child_ids)

    def _compute_is_editor(self):
        editor = self.env.user.has_group("nffcd_system_docs.group_docs_editor")
        for rec in self:
            rec.is_editor = editor

    def action_open_article(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }
