from odoo import api, fields, models
from odoo.exceptions import UserError


class HrRecruitmentStage(models.Model):
    _inherit = "hr.recruitment.stage"

    nffcd_ed_approval = fields.Boolean(
        "مرحلة موافقة المدير التنفيذي",
        help="المتقدم لازم يعدّي على المرحلة دي قبل العرض/التعاقد، ومدير التوظيف بس هو اللي يعدّيه منها.")


class HrJob(models.Model):
    _inherit = "hr.job"

    nffcd_ad_date = fields.Date("تاريخ الإعلان")
    nffcd_exam_date = fields.Date("تاريخ الاختبار")
    nffcd_exam_place = fields.Char("مكان الاختبار")
    nffcd_exam_max = fields.Integer("الدرجة النهائية", default=200)

    def _nffcd_exam_applicants(self):
        """Applicants of this job ranked by exam score (highest first)."""
        self.ensure_one()
        applicants = self.env["hr.applicant"].with_context(active_test=False).search([("job_id", "=", self.id)])
        return applicants.sorted(lambda a: (-a.nffcd_exam_score, a.partner_name or ""))


class HrApplicant(models.Model):
    _inherit = "hr.applicant"

    nffcd_exam_score = fields.Float("درجة الاختبار", tracking=True,
                                    help="مجموع درجات الاختبار التحريري والشفوي والحاسب الآلي.")
    nffcd_exam_absent = fields.Boolean("لم يحضر الاختبار")
    nffcd_ed_approval_date = fields.Date("تاريخ موافقة المدير التنفيذي", readonly=True, copy=False)

    @api.model
    def _nffcd_ed_stage(self):
        return self.env["hr.recruitment.stage"].search([("nffcd_ed_approval", "=", True)], order="sequence", limit=1)

    def write(self, vals):
        if vals.get("stage_id"):
            new_stage = self.env["hr.recruitment.stage"].browse(vals["stage_id"])
            ed_stage = self._nffcd_ed_stage()
            if ed_stage and new_stage.sequence > ed_stage.sequence:
                is_manager = self.env.user.has_group("hr_recruitment.group_hr_recruitment_manager")
                approved = self.env["hr.applicant"]
                for applicant in self:
                    old = applicant.stage_id
                    if old.sequence < ed_stage.sequence:
                        raise UserError(
                            "المشكلة: المتقدم «%s» لسه ماخدش موافقة المدير التنفيذي.\n"
                            "الحل: انقله الأول لمرحلة «%s»." % (applicant.partner_name or "", ed_stage.name))
                    if old == ed_stage:
                        if not is_manager:
                            raise UserError(
                                "المشكلة: الموافقة دي للمدير التنفيذي/مدير التوظيف بس.\n"
                                "الحل: اطلب منه ينقل المتقدم للمرحلة التالية.")
                        approved |= applicant
                res = super().write(vals)
                if approved:
                    approved.sudo().write({"nffcd_ed_approval_date": fields.Date.context_today(self)})
                return res
        return super().write(vals)
