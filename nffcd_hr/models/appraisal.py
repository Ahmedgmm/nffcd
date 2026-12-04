"""S6 «تقرير كفاءة سنوي» (forms pack p3): 100 points = 50 work + 15 aptitude + 35 personal.

A small score form instead of om_hr_appraisal (self-assessment / 9-box flow the customer doesn't use):
the direct manager scores, the Executive Director confirms (or changes) the score, then print.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

CRITERIA = [
    ("work", "مدى الإلمام بالعمل والخبرة", 20),
    ("work", "كمية الإنتاج", 15),
    ("work", "مستوى الأداء", 15),
    ("aptitude", "المقدرة الإشرافية وتحمل المسئولية", 10),
    ("aptitude", "القدرة على التصرف", 5),
    ("personal", "الخلق ومدى تقبل النقد", 5),
    ("personal", "العلاقة مع الزملاء والتعاون", 10),
    ("personal", "المظهر والسلوك والسمعة", 5),
    ("personal", "الجزاءات والعقوبات", 10),
    ("personal", "الالتزام بمواعيد العمل", 5),
]
SECTIONS = [("work", "العمل والإنتاج"), ("aptitude", "الاستعداد الذاتي والقدرات"),
            ("personal", "الصفات الشخصية والأخلاقية")]


class NffcdHrAppraisal(models.Model):
    _name = "nffcd.hr.appraisal"
    _description = "تقرير كفاءة سنوي"
    _inherit = ["mail.thread"]
    _order = "year desc, id desc"

    employee_id = fields.Many2one("hr.employee", "العامل", required=True, tracking=True)
    company_id = fields.Many2one(related="employee_id.company_id", store=True)
    department_id = fields.Many2one(related="employee_id.department_id", store=True)
    job_id = fields.Many2one(related="employee_id.job_id")
    year = fields.Integer("عن عام", required=True, default=lambda self: fields.Date.context_today(self).year)
    manager_id = fields.Many2one("hr.employee", "الرئيس المباشر", compute="_compute_manager_id", store=True,
                                 readonly=False)
    line_ids = fields.One2many("nffcd.hr.appraisal.line", "appraisal_id", "مواد التقدير",
                               default=lambda self: [(0, 0, {"sequence": i, "section": s, "name": n, "max_score": m})
                                                     for i, (s, n, m) in enumerate(CRITERIA)])
    manager_total = fields.Float("تقدير الرئيس المباشر", compute="_compute_totals", store=True)
    ed_total = fields.Float("تقدير المدير التنفيذي", compute="_compute_totals", store=True)
    final_score = fields.Float("الدرجة النهائية", compute="_compute_totals", store=True)
    grade = fields.Selection([("excellent", "ممتاز"), ("very_good", "جيد جداً"), ("good", "جيد"),
                              ("fair", "مقبول"), ("weak", "ضعيف")], "التقدير", compute="_compute_totals", store=True)
    note = fields.Text("ملاحظات")
    state = fields.Selection([("draft", "تقدير الرئيس المباشر"), ("ed", "اعتماد المدير التنفيذي"),
                              ("done", "معتمد")], default="draft", tracking=True)

    _year_employee_unique = models.Constraint("unique(employee_id, year)", "العامل له تقرير كفاءة عن نفس السنة.")

    @api.depends("employee_id")
    def _compute_manager_id(self):
        for rec in self:
            rec.manager_id = rec.employee_id.parent_id

    @api.depends("line_ids.manager_score", "line_ids.ed_score", "state")
    def _compute_totals(self):
        for rec in self:
            rec.manager_total = sum(rec.line_ids.mapped("manager_score"))
            rec.ed_total = sum(rec.line_ids.mapped("ed_score"))
            rec.final_score = rec.ed_total if rec.state in ("ed", "done") else rec.manager_total
            s = rec.final_score
            rec.grade = bool(s) and ("excellent" if s >= 90 else "very_good" if s >= 80 else "good" if s >= 65
                               else "fair" if s >= 50 else "weak")

    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "تقرير كفاءة %s - %s" % (rec.year, rec.employee_id.name or "")

    def action_send_ed(self):
        for rec in self:
            if not rec.manager_total:
                raise UserError("المشكلة: لسه ما اتكتبتش درجات الرئيس المباشر.\n"
                                "الحل: اكتب الدرجة قدام كل بند في عمود «الرئيس المباشر»، وبعدين اضغط «إرسال للمدير التنفيذي».")
            for line in rec.line_ids:
                line.ed_score = line.manager_score
            rec.state = "ed"
        return True

    def action_approve(self):
        if not self.env.user.has_group("nffcd_hr.group_hr_executive"):
            raise UserError("المشكلة: الاعتماد للمدير التنفيذي بس.\nالحل: ابعت التقرير للمدير التنفيذي يعتمده.")
        self.filtered(lambda r: r.state == "ed").write({"state": "done"})
        return True

    def action_reset(self):
        self.write({"state": "draft"})
        return True

    def action_print(self):
        return self.env.ref("nffcd_hr.action_report_nffcd_appraisal").report_action(self)


class NffcdHrAppraisalLine(models.Model):
    _name = "nffcd.hr.appraisal.line"
    _description = "بند تقرير الكفاءة"
    _order = "sequence, id"

    appraisal_id = fields.Many2one("nffcd.hr.appraisal", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer()
    section = fields.Selection(SECTIONS, "المجموعة", required=True)
    name = fields.Char("مادة التقدير", required=True)
    max_score = fields.Float("الدرجة المقررة", required=True)
    manager_score = fields.Float("الرئيس المباشر")
    ed_score = fields.Float("المدير التنفيذي")

    @api.constrains("manager_score", "ed_score", "max_score")
    def _check_score(self):
        for line in self:
            if not 0 <= line.manager_score <= line.max_score or not 0 <= line.ed_score <= line.max_score:
                raise ValidationError("المشكلة: درجة «%s» أكبر من المقررة.\nالحل: اكتب درجة من 0 لحد %g."
                                      % (line.name, line.max_score))
