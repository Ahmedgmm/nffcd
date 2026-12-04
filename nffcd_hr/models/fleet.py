"""P3c fuel card «كارت صرف وقود» + movement order «أمر حركة» / «دفتر حركة السيارات» on top of std Fleet.

Fuel issues become std Fleet service logs (type «وقود») with the odometer, so std Fleet cost reports work.
A trip: request → department manager approves → admin records km out/in → done (std odometer log).
"""
from odoo import api, fields, models
from odoo.exceptions import UserError


class NffcdFuelCard(models.Model):
    _name = "nffcd.fleet.fuel.card"
    _description = "كارت صرف وقود"
    _inherit = ["mail.thread"]

    vehicle_id = fields.Many2one("fleet.vehicle", "السيارة", required=True, tracking=True)
    company_id = fields.Many2one(related="vehicle_id.company_id", store=True)
    currency_id = fields.Many2one("res.currency", default=lambda self: self.env.company.currency_id)
    card_number = fields.Char("الرقم السري", groups="fleet.fleet_group_manager",
                              help="رقم الكارت السري، بيظهر لمسئول الأسطول بس.")
    date = fields.Date("تاريخ الصرف", default=fields.Date.context_today)
    loaded_amount = fields.Monetary("إجمالي المبلغ", tracking=True, help="المبلغ المشحون على الكارت.")
    line_ids = fields.One2many("nffcd.fleet.fuel.line", "card_id", "عمليات الصرف")
    spent_amount = fields.Monetary("المصروف", compute="_compute_remaining", store=True)
    remaining = fields.Monetary("المتبقي", compute="_compute_remaining", store=True)
    active = fields.Boolean(default=True)

    @api.depends("loaded_amount", "line_ids.amount")
    def _compute_remaining(self):
        for card in self:
            card.spent_amount = sum(card.line_ids.mapped("amount"))
            card.remaining = card.loaded_amount - card.spent_amount

    def _compute_display_name(self):
        for card in self:
            card.display_name = "كارت وقود %s" % (card.vehicle_id.license_plate or card.vehicle_id.name or "")

    def action_print(self):
        return self.env.ref("nffcd_hr.action_report_nffcd_fuel_card").report_action(self)


class NffcdFuelLine(models.Model):
    _name = "nffcd.fleet.fuel.line"
    _description = "صرف وقود"
    _order = "date, id"

    card_id = fields.Many2one("nffcd.fleet.fuel.card", required=True, ondelete="cascade", index=True)
    vehicle_id = fields.Many2one(related="card_id.vehicle_id", store=True)
    currency_id = fields.Many2one(related="card_id.currency_id")
    date = fields.Date("التاريخ", required=True, default=fields.Date.context_today)
    amount = fields.Monetary("المبلغ", required=True)
    quantity = fields.Float("الكمية (لتر)")
    odometer = fields.Float("رقم العداد")
    note = fields.Char("ملاحظات")
    service_id = fields.Many2one("fleet.vehicle.log.services", readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        for line in lines:
            if line.card_id.remaining < 0:
                raise UserError("المشكلة: المبلغ أكبر من المتبقي في الكارت (%s).\nالحل: اشحن الكارت الأول أو صحح المبلغ."
                                % round(line.card_id.remaining + line.amount, 2))
            line.service_id = self.env["fleet.vehicle.log.services"].create({
                "vehicle_id": line.vehicle_id.id, "service_type_id": self.env.ref("nffcd_hr.fleet_service_fuel").id,
                "date_from": line.date, "date_to": line.date, "amount": line.amount, "odometer": line.odometer or False,
                "description": "صرف وقود %g لتر" % line.quantity, "state": "done",
            })
        return lines


class NffcdFleetTrip(models.Model):
    _name = "nffcd.fleet.trip"
    _description = "أمر حركة سيارة"
    _inherit = ["mail.thread"]
    _order = "date desc, id desc"

    name = fields.Char("رقم الأمر", default="جديد", readonly=True, copy=False)
    date = fields.Date("التاريخ", required=True, default=fields.Date.context_today)
    employee_id = fields.Many2one("hr.employee", "طالب الحركة", required=True,
                                  default=lambda self: self.env.user.employee_id)
    department_id = fields.Many2one("hr.department", "القسم", compute="_compute_department_id", store=True,
                                    readonly=False, help="تكلفة الحركة بتتحسب على القسم ده.")
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)
    purpose = fields.Char("الموضوع والتحركات", required=True, help="رايح فين وليه.")
    vehicle_id = fields.Many2one("fleet.vehicle", "السيارة", tracking=True)
    driver_id = fields.Many2one(related="vehicle_id.driver_id", string="السائق", readonly=False)
    km_out = fields.Float("العداد عند القيام")
    km_in = fields.Float("العداد عند العودة")
    distance = fields.Float("المسافة (كم)", compute="_compute_distance", store=True)
    note = fields.Char("إصلاحات / غيار زيت / بنزين")
    approved_by = fields.Many2one("res.users", "وافق", readonly=True, copy=False)
    state = fields.Selection([("draft", "طلب"), ("approved", "موافق عليه"), ("done", "تم")],
                             default="draft", tracking=True)

    @api.depends("employee_id")
    def _compute_department_id(self):
        for trip in self:
            trip.department_id = trip.employee_id.department_id

    @api.depends("km_out", "km_in")
    def _compute_distance(self):
        for trip in self:
            trip.distance = max(trip.km_in - trip.km_out, 0.0)

    @api.onchange("vehicle_id")
    def _onchange_vehicle_id(self):
        if self.vehicle_id and not self.km_out:
            self.km_out = self.vehicle_id.odometer

    def action_approve(self):
        for trip in self.filtered(lambda t: t.state == "draft"):
            manager = trip.department_id.manager_id.user_id
            if self.env.user != manager and not self.env.user.has_group("fleet.fleet_group_manager"):
                raise UserError("المشكلة: الموافقة لمدير القسم (%s).\nالحل: اطلب منه يفتح الأمر ويضغط «موافقة»."
                                % (manager.name or "مش متحدد"))
            trip.write({"state": "approved", "approved_by": self.env.user.id,
                        "name": self.env["ir.sequence"].next_by_code("nffcd.fleet.trip") or trip.name})
        return True

    def action_done(self):
        for trip in self.filtered(lambda t: t.state == "approved"):
            if not trip.vehicle_id or trip.km_in <= trip.km_out:
                raise UserError("المشكلة: لازم السيارة وعداد العودة أكبر من عداد القيام.\n"
                                "الحل: اختار السيارة واكتب «العداد عند القيام» و«العداد عند العودة».")
            self.env["fleet.vehicle.odometer"].create({"vehicle_id": trip.vehicle_id.id, "date": trip.date,
                                                       "value": trip.km_in})
            trip.state = "done"
        return True

    def action_print_log(self):
        return self.env.ref("nffcd_hr.action_report_nffcd_trip_log").report_action(self)
