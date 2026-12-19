"""S14 «لوحة شئون العاملين» (HR-16) + employee smart buttons (HR-11). Same card pattern as «لوحة المكتب الفني»."""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

from .hiring_cycle import HR_TYPES, PROBATION_ALERT_DAYS, RENEWAL_ALERT_MONTHS


class NffcdHrDashboard(models.TransientModel):
    _name = "nffcd.hr.dashboard"
    _description = "لوحة شئون العاملين"

    company_id = fields.Many2one("res.company", "الجهة", readonly=True, default=lambda self: self.env.company)
    job_requests = fields.Integer("طلبات وظائف مفتوحة", compute="_compute_numbers")
    probation = fields.Integer("تحت الاختبار (تنتهي خلال 30 يوم)", compute="_compute_numbers")
    contracts = fields.Integer("عقود تنتهي خلال 3 شهور", compute="_compute_numbers")
    approvals = fields.Integer("بانتظار الاعتماد", compute="_compute_numbers")
    renewal_ids = fields.Many2many("nffcd.hr.contract.renewal", string="قرارات التجديد المفتوحة", compute="_compute_numbers")
    probation_report_ids = fields.Many2many("nffcd.hr.appraisal", string="تقارير فترة الاختبار المفتوحة",
                                            compute="_compute_numbers")

    def _compute_display_name(self):
        for board in self:
            board.display_name = _("لوحة شئون العاملين")

    def _nffcd_domains(self):
        today = fields.Date.context_today(self)
        company = [("company_id", "=", self.company_id.id)]
        current = [("employee_id.active", "=", True), ("employee_id.company_id", "=", self.company_id.id)]
        return {
            "job_requests": ("hr.job", company + [("nffcd_request_approved", "=", False)]),
            "probation": ("hr.employee", company + [
                ("version_id.trial_date_end", ">=", today),
                ("version_id.trial_date_end", "<=", today + relativedelta(days=PROBATION_ALERT_DAYS[0]))]),
            "contracts": ("hr.version", current + [
                ("contract_date_end", ">=", today),
                ("contract_date_end", "<=", today + relativedelta(months=RENEWAL_ALERT_MONTHS))]),
            "approvals": ("citadel.authority.request", company + [
                ("state", "=", "pending"), ("document_type", "in", [code for code, _l in HR_TYPES] + ["hr_penalty"])]),
        }

    @api.depends("company_id")
    def _compute_numbers(self):
        for board in self:
            for key, (model, domain) in board._nffcd_domains().items():
                board[key] = self.env[model].sudo().search_count(domain)
            company = [("company_id", "=", board.company_id.id)]
            board.renewal_ids = self.env["nffcd.hr.contract.renewal"].sudo().search(
                company + [("state", "in", ("draft", "approval"))], limit=20)
            board.probation_report_ids = self.env["nffcd.hr.appraisal"].sudo().search(
                company + [("appraisal_type", "=", "probation"), ("state", "!=", "done")], limit=20)

    def action_open_card(self):
        self.ensure_one()
        key = self.env.context.get("card")
        model, domain = self._nffcd_domains()[key]
        if model == "hr.version":  # versions have no list of their own in the HR menus → open the employees
            model, domain = "hr.employee", [("id", "in", self.env[model].sudo().search(domain).employee_id.ids)]
        return {"type": "ir.actions.act_window", "name": self._fields[key].string, "res_model": model,
                "view_mode": "list,form", "views": [(False, "list"), (False, "form")], "domain": domain,
                "context": {"create": False}}

    def action_refresh(self):
        return True

    @api.model
    def action_open_dashboard(self):
        board = self.create({})
        return {"type": "ir.actions.act_window", "name": _("لوحة شئون العاملين"), "res_model": self._name,
                "view_mode": "form", "res_id": board.id, "target": "current"}


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    nffcd_appraisal_count = fields.Integer(compute="_compute_nffcd_360", groups="hr.group_hr_user")
    nffcd_penalty_count = fields.Integer(compute="_compute_nffcd_360", groups="hr.group_hr_user")
    nffcd_renewal_count = fields.Integer(compute="_compute_nffcd_360", groups="hr.group_hr_user")
    nffcd_asset_count = fields.Integer(compute="_compute_nffcd_360", groups="hr.group_hr_user")

    def _compute_nffcd_360(self):
        for field, model in (("nffcd_appraisal_count", "nffcd.hr.appraisal"), ("nffcd_penalty_count", "nffcd.hr.penalty"),
                             ("nffcd_renewal_count", "nffcd.hr.contract.renewal")):
            data = self.env[model]._read_group([("employee_id", "in", self.ids)], ["employee_id"], ["__count"])
            counts = {employee.id: count for employee, count in data}
            for employee in self:
                employee[field] = counts.get(employee.id, 0)
        # «العهد»: what the employee holds now (om_hr_asset)
        data = self.env["hr.asset.assignment"]._read_group(
            [("employee_id", "in", self.ids), ("state", "=", "assigned")], ["employee_id"], ["__count"])
        counts = {employee.id: count for employee, count in data}
        for employee in self:
            employee.nffcd_asset_count = counts.get(employee.id, 0)

    def _nffcd_open(self, xmlid):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(xmlid)
        action["domain"] = [("employee_id", "=", self.id)]
        action["context"] = {"default_employee_id": self.id}
        return action

    def action_nffcd_open_appraisals(self):
        return self._nffcd_open("nffcd_hr.action_nffcd_hr_appraisal")

    def action_nffcd_open_penalties(self):
        return self._nffcd_open("nffcd_hr.action_nffcd_hr_penalty")

    def action_nffcd_open_renewals(self):
        return self._nffcd_open("nffcd_hr.action_nffcd_hr_contract_renewal")

    def action_nffcd_open_assets(self):
        action = self._nffcd_open("om_hr_asset.om_hr_asset_assignment_action")
        action["context"] = {"search_default_assigned": 1}
        return action
