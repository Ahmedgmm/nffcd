from odoo import api, fields, models

RATINGS = [("0", "بدون تقييم"), ("1", "ضعيفة"), ("2", "مقبولة"), ("3", "كويسة"),
           ("4", "جيدة جداً"), ("5", "ممتازة")]


class NffcdDocFeedback(models.Model):
    """Reader rating / suggestion / question on one guide article.

    Readers see only their own rows; guide editors see all and answer in the chatter
    (the reader follows the row, so the answer reaches him in Discuss)."""
    _name = "nffcd.doc.feedback"
    _description = "تقييم وملاحظة على مقالة الدليل"
    _inherit = ["mail.thread"]
    _order = "state, id desc"
    _rec_name = "article_id"

    article_id = fields.Many2one("nffcd.doc.article", string="المقالة", required=True,
                                 ondelete="cascade", index=True)
    rating = fields.Selection(RATINGS, string="التقييم", default="0")
    kind = fields.Selection([("suggest", "اقتراح لتحسين المقالة"), ("question", "عندي سؤال")],
                            string="النوع", default="suggest", required=True)
    comment = fields.Text(string="اكتب هنا")
    user_id = fields.Many2one("res.users", string="المستخدم", default=lambda s: s.env.user,
                              readonly=True, index=True)
    state = fields.Selection([("new", "جديد"), ("done", "تم الرد")], string="الحالة",
                             default="new", tracking=True)
    answer = fields.Text(string="الرد")

    def action_done(self):
        for rec in self:
            if rec.answer:
                rec.message_post(body=rec.answer, partner_ids=rec.user_id.partner_id.ids,
                                 subtype_xmlid="mail.mt_comment")
        self.state = "done"

    def action_submit(self):
        """Close the dialog with a friendly toast."""
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"type": "success", "message": "شكراً! ملاحظتك وصلت لمسؤول الدليل.",
                           "next": {"type": "ir.actions.act_window_close"}}}


class NffcdDocArticleFeedback(models.Model):
    _inherit = "nffcd.doc.article"

    feedback_ids = fields.One2many("nffcd.doc.feedback", "article_id", string="الملاحظات")
    feedback_count = fields.Integer(compute="_compute_feedback_stats", string="عدد الملاحظات")
    rating_avg = fields.Float(compute="_compute_feedback_stats", string="متوسط التقييم", digits=(2, 1))

    @api.depends("feedback_ids.rating")
    def _compute_feedback_stats(self):
        for rec in self:
            rows = rec.feedback_ids
            rated = [int(r) for r in rows.mapped("rating") if r and r != "0"]
            rec.feedback_count = len(rows)
            rec.rating_avg = sum(rated) / len(rated) if rated else 0.0

    def action_rate_article(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "قيّم المقالة أو اسأل",
            "res_model": "nffcd.doc.feedback",
            "view_mode": "form",
            "views": [(self.env.ref("nffcd_system_docs.view_doc_feedback_quick_form").id, "form")],
            "target": "new",
            "context": {"default_article_id": self.id},
        }

    def action_open_feedback(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_system_docs.action_doc_feedback")
        action["domain"] = [("article_id", "=", self.id)]
        action["context"] = {"default_article_id": self.id}
        return action
