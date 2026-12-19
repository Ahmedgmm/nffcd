from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

PROBATION_MONTHS = 3  # لائحة النظام الداخلي: التعيين لأول مرة تحت الاختبار 3 شهور


class NffcdHiringDocument(models.Model):
    _name = "nffcd.hr.hiring.document"
    _description = "مستند مطلوب للتعيين"
    _order = "sequence, id"

    name = fields.Char("المستند", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)


class HrVersion(models.Model):
    _inherit = "hr.version"

    @api.onchange("contract_date_start")
    def _onchange_nffcd_probation(self):
        for version in self:
            if version.contract_date_start and not version.trial_date_end:
                version.trial_date_end = version.contract_date_start + relativedelta(months=PROBATION_MONTHS, days=-1)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if self.env.context.get("nffcd_no_probation"):
                break  # renewal (S12): no new trial period
            start = vals.get("contract_date_start")
            if start and not vals.get("trial_date_end"):
                vals["trial_date_end"] = fields.Date.to_date(start) + relativedelta(months=PROBATION_MONTHS, days=-1)
        return super().create(vals_list)


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    nffcd_hiring_doc_ids = fields.Many2many(
        "nffcd.hr.hiring.document", string="المستندات المستلمة", groups="hr.group_hr_user",
        help="علِّم على كل مستند استلمته شئون العاملين من الموظف عند التعيين.")
    nffcd_missing_doc_count = fields.Integer(
        "مستندات ناقصة", compute="_compute_nffcd_missing_doc_count", groups="hr.group_hr_user")
    nffcd_transfer_count = fields.Integer(compute="_compute_nffcd_transfer_count", groups="hr.group_hr_user")

    @api.depends("nffcd_hiring_doc_ids")
    def _compute_nffcd_missing_doc_count(self):
        total = self.env["nffcd.hr.hiring.document"].search_count([])
        for employee in self:
            employee.nffcd_missing_doc_count = max(total - len(employee.nffcd_hiring_doc_ids), 0)

    def _compute_nffcd_transfer_count(self):
        data = self.env["nffcd.hr.transfer"]._read_group(
            [("employee_id", "in", self.ids)], ["employee_id"], ["__count"])
        counts = {employee.id: count for employee, count in data}
        for employee in self:
            employee.nffcd_transfer_count = counts.get(employee.id, 0)

    def _nffcd_first_applicant(self):
        """Applicant that produced this employee (for the work-start acknowledgement)."""
        self.ensure_one()
        return self.sudo().applicant_ids[:1]

    def action_nffcd_new_transfer(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "أمر نقل عامل",
            "res_model": "nffcd.hr.transfer",
            "view_mode": "form",
            "target": "current",
            "context": {"default_employee_id": self.id},
        }

    def action_nffcd_open_transfers(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_hr.action_nffcd_hr_transfer")
        action["domain"] = [("employee_id", "=", self.id)]
        action["context"] = {"default_employee_id": self.id}
        return action
