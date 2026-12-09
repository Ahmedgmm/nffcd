"""S9 funding HR items paid on the payslip (values are company settings, see res.company in penalty.py):
committee sitting fees (member / secretariat), collection incentive (x% of the collected amount when the
collection rate reaches the minimum, shared equally) and the collection bonus by tier (93 / 97 / 100 %).
Each line becomes a one-time payroll adjustment for the month.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError


class NffcdHrPayInputWizard(models.TransientModel):
    _name = "nffcd.hr.pay.input.wizard"
    _description = "مستحقات التمويل على المرتب"

    kind = fields.Selection([("sitting", "بدل حضور لجان"), ("incentive", "حافز التحصيل"),
                             ("bonus", "مكافأة التحصيل")], "النوع", required=True, default="sitting")
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date("شهر الصرف", required=True,
                       default=lambda self: fields.Date.context_today(self).replace(day=1))
    committee_id = fields.Many2one(
        "citadel.committee", string="اللجنة", domain="[('company_id', '=', company_id), ('state', '=', 'active')]",
        help="الأعضاء (ومعهم الرئيس) بياخدوا بدل العضو، وأمين اللجنة بياخد بدل الأمانة.")
    sittings = fields.Integer("عدد الجلسات", default=1)
    employee_ids = fields.Many2many("hr.employee", "nffcd_pay_wiz_employee_rel", string="العاملين")
    collection_rate = fields.Float("نسبة التحصيل %")
    collected_amount = fields.Monetary("المبلغ المحصّل")
    amount_each = fields.Monetary("المبلغ لكل فرد", compute="_compute_amount_each")
    hint = fields.Char(compute="_compute_amount_each")

    @api.depends("kind", "collection_rate", "collected_amount", "employee_ids", "sittings", "company_id")
    def _compute_amount_each(self):
        for wiz in self:
            c, amount, hint = wiz.company_id, 0.0, ""
            if wiz.kind == "sitting":
                hint = "العضو %g × الجلسات، الأمانة %g × الجلسات" % (c.nffcd_sitting_fee_member, c.nffcd_sitting_fee_secretary)
            elif wiz.kind == "incentive":
                if wiz.collection_rate >= c.nffcd_incentive_min_rate and wiz.employee_ids:
                    amount = wiz.collected_amount * c.nffcd_incentive_percent / 100.0 / len(wiz.employee_ids)
                hint = "%g%% من المحصّل لو التحصيل %g%% أو أكتر، بالتساوي" % (c.nffcd_incentive_percent, c.nffcd_incentive_min_rate)
            else:
                rate = wiz.collection_rate
                amount = (c.nffcd_bonus_100 if rate >= 100 else c.nffcd_bonus_97 if rate >= 97
                          else c.nffcd_bonus_93 if rate >= 93 else 0.0)
                hint = "93%% = %g، 97%% = %g، 100%% = %g" % (c.nffcd_bonus_93, c.nffcd_bonus_97, c.nffcd_bonus_100)
            wiz.amount_each, wiz.hint = round(amount, 2), hint

    def _lines(self):
        c = self.company_id
        if self.kind == "sitting":
            committee = self.committee_id
            secretary = committee.secretary_id - committee.member_ids
            return ([(e, c.nffcd_sitting_fee_member * self.sittings) for e in committee.member_ids]
                    + [(e, c.nffcd_sitting_fee_secretary * self.sittings) for e in secretary])
        return [(e, self.amount_each) for e in self.employee_ids]

    def action_create(self):
        self.ensure_one()
        lines = [(e, a) for e, a in self._lines() if a > 0]
        if not lines:
            raise UserError("المشكلة: مفيش مبالغ مستحقة.\nالحل: اختار الأشخاص، واتأكد إن نسبة التحصيل وصلت للحد المطلوب.")
        adj_type = self.env.ref("nffcd_hr.adjustment_type_%s" % self.kind)
        label = dict(self._fields["kind"].selection)[self.kind]
        adjustments = self.env["hr.payroll.adjustment"]
        for employee, amount in lines:
            adjustments |= adjustments.create({
                "employee_id": employee.id, "type_id": adj_type.id, "recurrence": "once",
                "amount_type": "fixed", "amount": amount, "date_start": self.date,
                "description": "%s %s" % (label, self.date.strftime("%m/%Y")),
            })
        adjustments.action_confirm()
        return {"type": "ir.actions.act_window", "name": label, "res_model": "hr.payroll.adjustment",
                "view_mode": "list,form", "domain": [("id", "in", adjustments.ids)]}
