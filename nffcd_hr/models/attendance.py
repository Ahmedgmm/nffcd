from odoo import api, models

class HrAttendance(models.Model):
    _inherit = "hr.attendance"

    @api.model
    def get_import_templates(self):
        return [{
            "label": self.env._("نموذج إكسل لاستيراد الحضور والانصراف"),
            "template": "/nffcd_hr/static/xls/attendance_import_template.xlsx",
        }]


def _hours_only(calendar):
    """True when the schedule has no start/end time (only hours per day), so lateness cannot be measured."""
    return not calendar or (bool(calendar.attendance_ids) and all(calendar.attendance_ids.mapped("duration_based")))


class ResCompany(models.Model):
    _inherit = "res.company"

    @api.model
    def _nffcd_setup_lateness(self):
        """Once (install / upgrade to 20.0.1.3.0): every company without its own rules gets the NFFCD
        lateness rules, monthly payslip deductions and the Sun-Thu 9-5 schedule when its schedule only
        counts hours (no start time, so lateness cannot be measured). Later edits by HR are kept."""
        policy = self.env.ref("nffcd_hr.lateness_policy_nffcd", raise_if_not_found=False)
        calendar = self.env.ref("nffcd_hr.calendar_nffcd_sun_thu", raise_if_not_found=False)
        if not policy or not calendar:
            return
        for company in self.sudo().search([]):
            vals = {}
            if not company.lateness_policy_id:
                vals["lateness_policy_id"] = policy.id
                vals["lateness_auto_penalties"] = True
            old = company.resource_calendar_id
            if _hours_only(old):
                vals["resource_calendar_id"] = calendar.id
            if vals:
                company.write(vals)
        employees = self.env["hr.employee"].sudo().with_context(active_test=False).search([])
        for employee in employees.filtered(
                lambda e: _hours_only(e.resource_calendar_id)):
            employee.resource_calendar_id = calendar
