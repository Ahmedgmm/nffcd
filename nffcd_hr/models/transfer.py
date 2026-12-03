from odoo import api, fields, models
from odoo.exceptions import UserError


class NffcdHrTransfer(models.Model):
    _name = "nffcd.hr.transfer"
    _description = "أمر إداري بنقل عامل"
    _inherit = ["mail.thread"]
    _order = "date desc, id desc"

    name = fields.Char("رقم الأمر", default="جديد", readonly=True, copy=False)
    date = fields.Date("تاريخ الأمر", default=fields.Date.context_today, required=True)
    employee_id = fields.Many2one("hr.employee", "العامل", required=True, tracking=True)
    old_company_id = fields.Many2one("res.company", "من الجهة", readonly=True)
    old_department_id = fields.Many2one("hr.department", "من القسم", readonly=True)
    old_job_id = fields.Many2one("hr.job", "الوظيفة", readonly=True)
    new_company_id = fields.Many2one("res.company", "إلى الجهة", required=True, tracking=True,
                                     default=lambda self: self.env.company)
    new_department_id = fields.Many2one("hr.department", "إلى القسم", tracking=True,
                                        domain="[('company_id', 'in', (new_company_id, False))]")
    new_job_id = fields.Many2one("hr.job", "الوظيفة الجديدة",
                                 domain="[('company_id', 'in', (new_company_id, False))]",
                                 help="سيبها فاضية لو الوظيفة مش هتتغير.")
    date_effective = fields.Date("اعتباراً من", required=True, default=fields.Date.context_today, tracking=True)
    reason = fields.Selection([("request", "بناء على طلب العامل"), ("work", "لحاجة العمل")],
                              "السبب", required=True, default="request")
    ed_approval_date = fields.Date("تاريخ موافقة المدير التنفيذي")
    state = fields.Selection([("draft", "مسودة"), ("done", "تم النقل")], default="draft", tracking=True)

    @api.onchange("employee_id")
    def _onchange_employee_id(self):
        if self.employee_id:
            self.new_company_id = self.employee_id.company_id

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records:
            rec._nffcd_snapshot_old()
        return records

    def _nffcd_snapshot_old(self):
        for rec in self.filtered(lambda r: r.state == "draft"):
            emp = rec.employee_id
            rec.write({"old_company_id": emp.company_id.id, "old_department_id": emp.department_id.id,
                       "old_job_id": emp.job_id.id})

    def action_confirm(self):
        for rec in self:
            if rec.state != "draft":
                continue
            if not rec.new_department_id and rec.new_company_id == rec.employee_id.company_id:
                raise UserError("المشكلة: مفيش مكان جديد.\nالحل: اختار «إلى القسم» أو «إلى الجهة».")
            if not rec.ed_approval_date:
                raise UserError("المشكلة: النقل محتاج موافقة المدير التنفيذي.\nالحل: اكتب «تاريخ موافقة المدير التنفيذي».")
            rec._nffcd_snapshot_old()
            emp = rec.employee_id.sudo()
            vals = {"department_id": rec.new_department_id.id or False}
            if rec.new_job_id:
                vals["job_id"] = rec.new_job_id.id
            if rec.new_company_id != emp.company_id:
                # another center (company): the old department/job don't exist there, so all versions move;
                # the history stays in this order.
                emp.company_id = rec.new_company_id
                if not rec.new_job_id:
                    vals["job_id"] = False
                emp.with_context(active_test=False).version_ids.write(vals)
            else:
                version = emp.create_version({"date_version": rec.date_effective})
                (version | emp.version_ids.filtered(lambda v: v.date_version > rec.date_effective)).write(vals)
            rec.write({"state": "done",
                       "name": self.env["ir.sequence"].next_by_code("nffcd.hr.transfer") or rec.name})
        return True

    def action_print(self):
        return self.env.ref("nffcd_hr.action_report_nffcd_transfer").report_action(self)
