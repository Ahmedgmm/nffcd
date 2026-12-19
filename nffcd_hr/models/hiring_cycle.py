"""S10–S12 hiring-to-confirmation cycle (customer doc «تعديلات شؤون الموظفين», HR-01…HR-13).

S10 «طلب شغل وظيفة»: the job position itself is the request (standard hr.job: department, target
count, description) + cost/qualification; Authority policy dept manager → HR → finance → ED; the ad
date can't be set before approval; ED-approved applicants ≤ open places; «احتياطي» stage.
S11 probation alerts (30 / 7 days before trial end) + probation report on the S6 score form.
S12 contract renewal decision (renew = new hr.version, not renew = S8 exit), alert 3 months before end.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.citadel_authority.models import policy as authority_policy

HR_TYPES = [("hr_job_request", "طلب شغل وظيفة"), ("hr_contract_renewal", "قرار تجديد / عدم تجديد عقد")]
authority_policy.DOCUMENT_MODELS["hr_job_request"] = "hr.job"
authority_policy.DOCUMENT_MODELS["hr_contract_renewal"] = "nffcd.hr.contract.renewal"
ONDELETE = {code: "cascade" for code, _label in HR_TYPES}

# (role code, role name, resolver, group xml id). Finance step is the editable default (question to Ahmed).
POLICY_STEPS = {
    "hr_job_request": [
        ("HR_REQ_DEPT", "مدير الإدارة الطالبة", "manager", None),
        ("HR_MANAGER", "مدير شئون العاملين", "group", "hr.group_hr_manager"),
        ("HR_FINANCE", "المدير المالي", "group", "account.group_account_manager"),
        ("HR_EXECUTIVE", "المدير التنفيذي", "group", "nffcd_hr.group_hr_executive"),
    ],
    "hr_contract_renewal": [
        ("HR_MANAGER", "مدير شئون العاملين", "group", "hr.group_hr_manager"),
        ("LEGAL_MANAGER", "مدير الشئون القانونية", "group", "nffcd_legal.group_legal_manager"),
        ("HR_FINANCE", "المدير المالي", "group", "account.group_account_manager"),
        ("HR_EXECUTIVE", "المدير التنفيذي", "group", "nffcd_hr.group_hr_executive"),
    ],
}
POLICY_NAMES = {
    "hr_job_request": ("HR_JOB_REQ_%s", "طلب شغل وظيفة - الإدارة ثم شئون العاملين ثم المالية ثم المدير التنفيذي"),
    "hr_contract_renewal": ("HR_RENEWAL_%s", "تجديد عقد - شئون العاملين ثم القانونية ثم المالية ثم المدير التنفيذي"),
}
PROBATION_ALERT_DAYS = (30, 7)
RENEWAL_ALERT_MONTHS = 3


class CitadelAuthorityPolicy(models.Model):
    _inherit = "citadel.authority.policy"

    document_type = fields.Selection(selection_add=HR_TYPES, ondelete=ONDELETE)

    @api.model
    def _nffcd_hr_default_policy(self, company, document_type):
        """Create once per company (editable afterwards); an existing policy is never overwritten."""
        company = company.sudo()
        exists = self.sudo().search([("document_type", "=", document_type), ("company_id", "=", company.id)], limit=1)
        if exists:
            return exists
        reference, name = POLICY_NAMES[document_type]
        archived = self.sudo().with_context(active_test=False).search([
            ("reference", "=", reference % company.id), ("company_id", "=", company.id)], limit=1)
        if archived:
            archived.active = True
            return archived
        Role = self.env["citadel.authority.role"].sudo().with_context(active_test=False)
        steps = []
        for code, role_name, resolver, group_xmlid in POLICY_STEPS[document_type]:
            group = group_xmlid and self.env.ref(group_xmlid, raise_if_not_found=False)
            if group_xmlid and not group:
                continue  # e.g. legal app not installed
            role = Role.search([("code", "=", code), ("company_id", "=", company.id)], limit=1)
            if not role:
                role = Role.create({
                    "name": role_name, "code": code, "company_id": company.id, "resolver": resolver,
                    "group_id": group.id if group else False,
                    "description": "مدير إدارة صاحب الطلب." if resolver == "manager"
                    else "مستخدمو مجموعة «%s» في الجهة." % role_name,
                })
            elif not role.active:
                role.active = True
            steps.append((0, 0, {"sequence": (len(steps) + 1) * 10, "role_id": role.id, "approval_mode": "any"}))
        return self.sudo().create({
            "name": name, "reference": reference % company.id, "company_id": company.id,
            "document_type": document_type, "apply_to_child_companies": False, "domain": "[]",
            "sequence": 100, "step_ids": steps,
        })


class CitadelAuthorityRequest(models.Model):
    _inherit = "citadel.authority.request"

    document_type = fields.Selection(selection_add=HR_TYPES, ondelete=ONDELETE)


class CitadelAuthorityDelegation(models.Model):
    _inherit = "citadel.authority.delegation"

    scope = fields.Selection(selection_add=HR_TYPES, ondelete=ONDELETE)


# ---------------------------------------------------------------------------------------------- S10
class HrRecruitmentStage(models.Model):
    _inherit = "hr.recruitment.stage"

    nffcd_reserve = fields.Boolean(
        "مرحلة احتياطي", help="المتقدم الناجح اللي مش داخل في العدد المطلوب؛ مش بيتحسب من الأماكن المفتوحة.")


class HrJob(models.Model):
    _name = "hr.job"
    _inherit = ["hr.job", "citadel.authority.mixin"]

    _citadel_guard_fields = {"no_of_recruitment", "nffcd_monthly_cost", "department_id"}
    _citadel_amount_fields = {"nffcd_monthly_cost"}
    _citadel_auto_execute = True

    nffcd_currency_id = fields.Many2one(related="company_id.currency_id")
    nffcd_monthly_cost = fields.Monetary("التكلفة الشهرية للوظيفة", currency_field="nffcd_currency_id",
                                         help="المرتب الشامل المتوقع للفرد في الشهر.")
    nffcd_qualification = fields.Char("المؤهل المطلوب")
    nffcd_experience_years = fields.Integer("سنوات الخبرة المطلوبة")
    nffcd_request_reason = fields.Text("سبب الطلب", help="مثال: وظيفة جديدة في الهيكل، أو بدل عامل ترك العمل.")
    nffcd_request_approved = fields.Boolean("الطلب معتمد", readonly=True, copy=False, tracking=True)
    nffcd_requested_by = fields.Many2one("res.users", "مقدم الطلب", readonly=True, copy=False)
    nffcd_request_status = fields.Selection(
        [("draft", "طلب جديد"), ("pending", "في الاعتماد"), ("approved", "معتمد - انشر الإعلان"),
         ("refused", "مرفوض")], "حالة الطلب", compute="_compute_nffcd_request_status")

    @api.depends("nffcd_request_approved", "citadel_authority_state")
    def _compute_nffcd_request_status(self):
        for job in self:
            state = job.citadel_authority_state
            job.nffcd_request_status = ("approved" if job.nffcd_request_approved else
                                        "pending" if state == "pending" else
                                        "refused" if state == "rejected" else "draft")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("nffcd_ad_date") and not vals.get("nffcd_request_approved"):
                raise UserError(self._nffcd_ad_block_message(vals.get("name")))
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("nffcd_ad_date"):
            for job in self.filtered(lambda j: not j.nffcd_request_approved):
                raise UserError(self._nffcd_ad_block_message(job.name))
        return super().write(vals)

    @api.model
    def _nffcd_ad_block_message(self, name):
        return _("المشكلة: طلب شغل وظيفة «%s» لسه ما اتعتمدش، فمينفعش تنشر الإعلان.\n"
                 "الحل: اضغط «إرسال طلب الوظيفة للاعتماد» واستنى آخر اعتماد (المدير التنفيذي).", name or "")

    def action_nffcd_request_approval(self):
        for job in self:
            if job.nffcd_request_approved:
                continue
            missing = [label for field, label in (
                ("department_id", "الإدارة"), ("no_of_recruitment", "العدد المطلوب"),
                ("nffcd_monthly_cost", "التكلفة الشهرية")) if not job[field]]
            if missing:
                raise UserError(_("المشكلة: بيانات الطلب ناقصة: %s.\nالحل: اكتبها في تبويب «طلب الوظيفة» وبعدين ابعت.")
                                % "، ".join(missing))
            if not job._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._nffcd_hr_default_policy(job.company_id or self.env.company,
                                                                              "hr_job_request")
            job.sudo().nffcd_requested_by = self.env.user
            job._citadel_authority_start(require_policy=True)
        return True

    # Authority hooks
    def _citadel_authority_document_type(self):
        return "hr_job_request"

    def _citadel_authority_amount(self):
        return self.nffcd_monthly_cost * max(self.no_of_recruitment, 1)

    def _citadel_authority_currency(self):
        return (self.company_id or self.env.company).currency_id

    def _citadel_authority_requester(self):
        return self.nffcd_requested_by or self.create_uid

    def _citadel_authority_manager_users(self):
        return self.department_id.manager_id.user_id or super()._citadel_authority_manager_users()

    def _citadel_authority_on_final_approval(self):
        for job in self:
            job.with_context(citadel_skip_invalidation=True).write({"nffcd_request_approved": True})
            job._citadel_authority_complete()
            job.sudo().message_post(
                body=_("اتعتمد طلب شغل الوظيفة. تقدر دلوقتي تنشر الإعلان (اكتب «تاريخ الإعلان»)."),
                partner_ids=job.nffcd_requested_by.partner_id.ids)
        return True

    def _nffcd_open_places_check(self):
        """HR-05: ED-approved applicants still waiting to be hired ≤ open places (std «الهدف» field)."""
        ed_stage = self.env["hr.applicant"]._nffcd_ed_stage()
        if not ed_stage:
            return
        for job in self.filtered("no_of_recruitment"):
            count = self.env["hr.applicant"].search_count([
                ("job_id", "=", job.id), ("stage_id.sequence", ">", ed_stage.sequence),
                ("stage_id.hired_stage", "=", False), ("stage_id.nffcd_reserve", "=", False),
                ("application_status", "!=", "refused")])
            if count > job.no_of_recruitment:
                raise UserError(_("المشكلة: عدد المقبولين (%(count)s) أكبر من الأماكن المفتوحة في «%(job)s» (%(open)s).\n"
                                  "الحل: انقل الزيادة لمرحلة «احتياطي».",
                                  count=count, job=job.name, open=job.no_of_recruitment))


class HrApplicant(models.Model):
    _inherit = "hr.applicant"

    def write(self, vals):
        res = super().write(vals)
        if vals.get("stage_id"):
            self.job_id._nffcd_open_places_check()
        return res


# ---------------------------------------------------------------------------------------------- S11
class NffcdHrAppraisal(models.Model):
    _inherit = "nffcd.hr.appraisal"

    appraisal_type = fields.Selection([("annual", "تقرير كفاءة سنوي"), ("probation", "تقرير فترة الاختبار")],
                                      "نوع التقرير", default="annual", required=True, tracking=True)
    trial_date_end = fields.Date("نهاية فترة الاختبار", related="employee_id.version_id.trial_date_end")
    probation_decision = fields.Selection([("confirm", "تثبيت"), ("not_confirm", "عدم تثبيت")], "القرار",
                                          tracking=True, copy=False)
    decision_reason = fields.Text("سبب القرار", copy=False)
    decision_date = fields.Date("تاريخ سريان القرار", copy=False)
    exit_id = fields.Many2one("hr.exit", "إجراء ترك الخدمة", readonly=True, copy=False)

    _year_employee_unique = models.Constraint(
        "unique(employee_id, year, appraisal_type)", "العامل له تقرير من نفس النوع عن نفس السنة.")

    @api.onchange("appraisal_type", "employee_id")
    def _onchange_nffcd_probation_date(self):
        if self.appraisal_type == "probation" and self.trial_date_end and not self.decision_date:
            self.decision_date = self.trial_date_end + relativedelta(days=1)

    def action_approve(self):
        for rec in self.filtered(lambda r: r.appraisal_type == "probation" and r.state == "ed"):
            if not rec.probation_decision or not (rec.decision_reason or "").strip() or not rec.decision_date:
                raise UserError(_("المشكلة: قرار فترة الاختبار ناقص.\n"
                                  "الحل: اختار «تثبيت» أو «عدم تثبيت» واكتب السبب وتاريخ السريان، وبعدين اضغط «اعتماد»."))
        res = super().action_approve()
        for rec in self.filtered(lambda r: r.appraisal_type == "probation" and r.state == "done"):
            label = dict(self._fields["probation_decision"].selection)[rec.probation_decision]
            rec.employee_id.sudo().message_post(body=_("قرار فترة الاختبار: %(d)s من %(date)s. السبب: %(r)s",
                                                       d=label, date=rec.decision_date, r=rec.decision_reason))
        return res

    def action_nffcd_open_exit(self):
        """«عدم التثبيت» → S8 exit (draft, filled from the decision)."""
        self.ensure_one()
        if self.probation_decision != "not_confirm" or self.state != "done":
            raise UserError(_("المشكلة: الزرار ده لقرار «عدم تثبيت» المعتمد بس."))
        if not self.exit_id:
            self.exit_id = self.env["hr.exit"].create({
                "employee_id": self.employee_id.id, "date_notice": fields.Date.context_today(self),
                "note": _("عدم تثبيت بعد فترة الاختبار: %s") % self.decision_reason})
        return {"type": "ir.actions.act_window", "res_model": "hr.exit", "res_id": self.exit_id.id,
                "view_mode": "form", "target": "current"}

    def action_nffcd_print_decision(self):
        return self.env.ref("nffcd_hr.action_report_nffcd_probation_decision").report_action(self)


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    @api.model
    def _nffcd_alert(self, employee, users, summary, note, deadline):
        """One to-do per user and summary (no duplicates on the next cron run)."""
        Activity = self.env["mail.activity"].sudo()
        todo = self.env.ref("mail.mail_activity_data_todo")
        model_id = self.env["ir.model"]._get_id("hr.employee")
        for user in users.filtered(lambda u: u.active and not u.share):
            if Activity.search_count([("res_model", "=", "hr.employee"), ("res_id", "=", employee.id),
                                      ("summary", "=", summary), ("user_id", "=", user.id)]):
                continue
            Activity.create({"res_model_id": model_id, "res_id": employee.id, "activity_type_id": todo.id,
                             "summary": summary, "note": note, "user_id": user.id, "date_deadline": deadline})

    @api.model
    def _nffcd_hr_users(self, company):
        group = self.env.ref("hr.group_hr_manager")
        return group.sudo().all_user_ids.filtered(lambda u: company in u.company_ids)

    @api.model
    def _cron_nffcd_hr_alerts(self):
        """Daily: probation ends in ≤30 / ≤7 days (S11) and contracts end in ≤3 months (S12)."""
        today = fields.Date.context_today(self)
        Version = self.env["hr.version"].sudo()
        for version in Version.search([("employee_id.active", "=", True), ("trial_date_end", ">=", today),
                                       ("trial_date_end", "<=", today + relativedelta(days=PROBATION_ALERT_DAYS[0]))]):
            employee = version.employee_id
            if version != employee.version_id:
                continue
            days = (version.trial_date_end - today).days
            window = PROBATION_ALERT_DAYS[1] if days <= PROBATION_ALERT_DAYS[1] else PROBATION_ALERT_DAYS[0]
            users = self._nffcd_hr_users(employee.company_id) | employee.parent_id.user_id
            self._nffcd_alert(
                employee, users, _("فترة الاختبار تنتهي خلال %s يوم") % window,
                _("اعمل «تقرير فترة الاختبار» للعامل %(e)s واعتمد قرار التثبيت قبل %(d)s.",
                  e=employee.name, d=version.trial_date_end), version.trial_date_end)
        limit = today + relativedelta(months=RENEWAL_ALERT_MONTHS)
        for version in Version.search([("employee_id.active", "=", True), ("contract_date_end", ">=", today),
                                       ("contract_date_end", "<=", limit)]):
            employee = version.employee_id
            if version != employee.version_id or self.env["nffcd.hr.contract.renewal"].sudo().search_count(
                    [("version_id", "=", version.id), ("state", "!=", "cancel")]):
                continue
            self._nffcd_alert(
                employee, self._nffcd_hr_users(employee.company_id), _("العقد ينتهي خلال 3 شهور"),
                _("اعمل «قرار تجديد عقد» للعامل %(e)s قبل نهاية العقد %(d)s.",
                  e=employee.name, d=version.contract_date_end), version.contract_date_end)


# ---------------------------------------------------------------------------------------------- S12
class NffcdHrContractRenewal(models.Model):
    _name = "nffcd.hr.contract.renewal"
    _description = "قرار تجديد / عدم تجديد عقد"
    _inherit = ["mail.thread", "mail.activity.mixin", "citadel.authority.mixin"]
    _order = "id desc"

    _citadel_guard_fields = {"decision", "duration_months", "new_wage"}
    _citadel_amount_fields = {"new_wage"}
    _citadel_auto_execute = True

    name = fields.Char("المرجع", compute="_compute_name", store=True)
    employee_id = fields.Many2one("hr.employee", "العامل", required=True, tracking=True,
                                  domain="[('company_id', 'in', allowed_company_ids)]")
    company_id = fields.Many2one(related="employee_id.company_id", store=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    department_id = fields.Many2one(related="employee_id.department_id", store=True)
    version_id = fields.Many2one("hr.version", "العقد الحالي", compute="_compute_version_id", store=True,
                                 readonly=False)
    contract_date_end = fields.Date("نهاية العقد الحالي", related="version_id.contract_date_end")
    current_wage = fields.Monetary("الأجر الحالي", related="version_id.wage")
    last_appraisal_id = fields.Many2one("nffcd.hr.appraisal", "آخر تقرير كفاءة", compute="_compute_last_appraisal")
    last_grade = fields.Selection(related="last_appraisal_id.grade", string="تقديره")
    decision = fields.Selection([("renew", "تجديد"), ("not_renew", "عدم تجديد")], "القرار", required=True,
                                default="renew", tracking=True)
    duration_months = fields.Integer("مدة التجديد (شهور)", default=12)
    new_wage = fields.Monetary("الأجر الجديد", tracking=True)
    new_date_end = fields.Date("نهاية العقد الجديد", compute="_compute_new_date_end")
    reason = fields.Text("الأسباب / الملاحظات")
    state = fields.Selection([("draft", "قرار جديد"), ("approval", "في الاعتماد"), ("done", "تم التنفيذ"),
                              ("cancel", "ملغي")], default="draft", tracking=True)
    new_version_id = fields.Many2one("hr.version", "العقد الجديد", readonly=True, copy=False)
    exit_id = fields.Many2one("hr.exit", "إجراء ترك الخدمة", readonly=True, copy=False)

    @api.depends("employee_id")
    def _compute_name(self):
        for rec in self:
            rec.name = _("تجديد عقد - %s") % (rec.employee_id.name or "")

    @api.depends("employee_id")
    def _compute_version_id(self):
        for rec in self:
            rec.version_id = rec.employee_id.version_id
            if not rec.new_wage:
                rec.new_wage = rec.employee_id.version_id.wage

    @api.depends("employee_id")
    def _compute_last_appraisal(self):
        for rec in self:
            rec.last_appraisal_id = self.env["nffcd.hr.appraisal"].search(
                [("employee_id", "=", rec.employee_id.id), ("state", "=", "done")], limit=1) if rec.employee_id else False

    @api.depends("contract_date_end", "duration_months")
    def _compute_new_date_end(self):
        for rec in self:
            rec.new_date_end = rec.contract_date_end and rec.duration_months and (
                rec.contract_date_end + relativedelta(months=rec.duration_months))

    def action_submit(self):
        for rec in self.filtered(lambda r: r.state == "draft"):
            if not rec.contract_date_end:
                raise UserError(_("المشكلة: عقد العامل «%s» مالوش تاريخ نهاية.\n"
                                  "الحل: افتح ملف العامل ← العقد واكتب «تاريخ انتهاء العقد».") % rec.employee_id.name)
            if rec.decision == "renew" and (rec.duration_months <= 0 or rec.new_wage <= 0):
                raise UserError(_("المشكلة: مدة التجديد أو الأجر الجديد ناقص.\nالحل: اكتبهم وبعدين ابعت."))
            if not rec._citadel_authority_matching_policy(create=False)[0]:
                self.env["citadel.authority.policy"]._nffcd_hr_default_policy(rec.company_id, "hr_contract_renewal")
            rec.state = "approval"
            rec._citadel_authority_start(require_policy=True)
        return True

    def action_cancel(self):
        self._citadel_authority_cancel_open()
        self.filtered(lambda r: r.state != "done").write({"state": "cancel"})
        return True

    def action_print_notice(self):
        return self.env.ref("nffcd_hr.action_report_nffcd_renewal_notice").report_action(self)

    def _citadel_authority_document_type(self):
        return "hr_contract_renewal"

    def _citadel_authority_amount(self):
        return self.new_wage if self.decision == "renew" else 0.0

    def _citadel_authority_requester(self):
        return self.create_uid

    def _citadel_authority_on_final_approval(self):
        for rec in self.filtered(lambda r: r.state == "approval"):
            rec._nffcd_execute()
            rec._citadel_authority_complete()
        return True

    def _nffcd_execute(self):
        """Renew → new hr.version from the day after the old end (old version kept); not renew → S8 exit."""
        self.ensure_one()
        start = self.contract_date_end + relativedelta(days=1)
        vals = {"state": "done"}
        if self.decision == "renew":
            # create_version writes extra values as the real user (wage is HR-manager only) → set them in sudo
            version = self.employee_id.sudo().with_context(nffcd_no_probation=True).create_version({
                "date_version": start, "contract_date_start": start, "contract_date_end": self.new_date_end})
            version.sudo().write({"wage": self.new_wage, "trial_date_end": False})
            vals["new_version_id"] = version.id
        else:
            vals["exit_id"] = self.env["hr.exit"].sudo().create({
                "employee_id": self.employee_id.id, "date_notice": fields.Date.context_today(self),
                "last_working_day": self.contract_date_end,
                "note": _("عدم تجديد العقد المنتهي في %(d)s. %(r)s", d=self.contract_date_end, r=self.reason or "")}).id
        self.write(vals)
        self.message_post(body=_("اتنفذ القرار بعد آخر اعتماد."))
