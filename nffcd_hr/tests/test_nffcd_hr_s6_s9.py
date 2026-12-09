from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestNffcdHrS6S9(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        # tests define their own penalty policy; ignore any configured on the database
        cls.env["citadel.authority.policy"].search([("document_type", "=", "hr_penalty")]).active = False
        cls.employee = cls.env["hr.employee"].create({"name": "موظف جزاءات", "company_id": cls.company.id,
                                                      "wage": 6000, "contract_date_start": date(2026, 1, 1)})
        cls.employee2 = cls.env["hr.employee"].create({"name": "موظف 2", "company_id": cls.company.id})

    def test_s6_appraisal(self):
        app = self.env["nffcd.hr.appraisal"].create({"employee_id": self.employee.id, "year": 2026})
        self.assertEqual(len(app.line_ids), 10)
        self.assertEqual(sum(app.line_ids.mapped("max_score")), 100)
        with self.assertRaises(UserError):
            app.action_send_ed()
        with self.assertRaises(ValidationError):
            app.line_ids[0].manager_score = 25
        for line in app.line_ids:
            line.manager_score = line.max_score - 1
        app.action_send_ed()
        self.assertEqual((app.state, app.ed_total), ("ed", 90))
        with self.assertRaises(UserError):
            app.action_approve()
        self.env.user.group_ids |= self.env.ref("nffcd_hr.group_hr_executive")
        app.action_approve()
        self.assertEqual((app.state, app.final_score, app.grade), ("done", 90, "excellent"))
        html = self.env["ir.actions.report"]._render_qweb_html("nffcd_hr.report_nffcd_appraisal", app.ids)[0]
        self.assertIn("تقرير كفاءة سنوي", html.decode())

    def test_s7_penalty_deduction_to_payroll(self):
        pen = self.env["nffcd.hr.penalty"].create({"employee_id": self.employee.id, "violation": "تأخير متكرر"})
        pen.action_investigate()
        pen.write({"penalty": "deduction", "days": 6})
        with self.assertRaises(UserError):  # cap 5 days
            pen.action_send_decision()
        pen.days = 2
        self.assertEqual(pen.amount, 400)
        pen.action_send_decision()  # no Authority policy on this company → applied directly
        self.assertEqual(pen.state, "done")
        self.assertTrue(pen.name.startswith("جزاء/"))
        self.assertEqual(pen.adjustment_id.amount, 400)
        self.assertEqual(pen.adjustment_id.kind, "deduction")
        self.assertEqual(pen.adjustment_id.state, "running")

    def test_s7_penalty_authority(self):
        approver = new_test_user(self.env, "nffcd_ed", groups="base.group_user,citadel_authority.group_citadel_authority_user")
        role = self.env["citadel.authority.role"].create({"code": "HR_ED_T", "name": "المدير التنفيذي",
                                                          "company_id": self.company.id, "resolver": "users",
                                                          "user_ids": [(6, 0, approver.ids)]})
        self.env["citadel.authority.policy"].create({
            "name": "اعتماد الجزاءات", "company_id": self.company.id, "document_type": "hr_penalty",
            "min_amount": 0.0, "max_amount": 0.0,
            "step_ids": [(0, 0, {"sequence": 10, "role_id": role.id, "action": "approve", "approval_mode": "any"})]})
        pen = self.env["nffcd.hr.penalty"].create({"employee_id": self.employee.id, "violation": "غياب",
                                                   "state": "investigation", "penalty": "warning"})
        pen.action_send_decision()
        self.assertEqual(pen.state, "decision")
        self.assertEqual(pen.citadel_authority_state, "pending")
        pen.with_user(approver).action_citadel_approve()
        self.assertEqual(pen.state, "done")

    def test_s8_exit_clearance(self):
        names = self.env["hr.exit.checklist"].search([]).mapped("name")
        self.assertIn("الشئون القانونية", names)
        self.assertNotIn("Exit Interview", names)
        self.assertEqual(self.company.hr_exit_notice_days, 30)

    def test_s9_pay_inputs(self):
        Wiz = self.env["nffcd.hr.pay.input.wizard"]
        committee = self.env["citadel.committee"].create({
            "name": "لجنة التمويل", "committee_type": "sitting", "company_id": self.company.id, "min_members": 1,
            "member_ids": [(6, 0, self.employee.ids)], "secretary_id": self.employee2.id,
        })
        committee.action_activate()
        wiz = Wiz.create({"kind": "sitting", "sittings": 2, "committee_id": committee.id})
        action = wiz.action_create()
        adjs = self.env["hr.payroll.adjustment"].search(action["domain"])
        self.assertEqual(sorted(adjs.mapped("amount")), [150, 250])
        wiz = Wiz.create({"kind": "incentive", "collection_rate": 94, "collected_amount": 100000,
                          "employee_ids": [(6, 0, (self.employee | self.employee2).ids)]})
        self.assertEqual(wiz.amount_each, 0)
        wiz.collection_rate = 96
        self.assertEqual(wiz.amount_each, 1000)
        wiz = Wiz.create({"kind": "bonus", "collection_rate": 97.5, "employee_ids": [(6, 0, self.employee.ids)]})
        self.assertEqual(wiz.amount_each, 500)

    def test_p3c_fuel_and_trip(self):
        brand = self.env["fleet.vehicle.model.brand"].create({"name": "ماركة"})
        model = self.env["fleet.vehicle.model"].create({"name": "موديل", "brand_id": brand.id})
        car = self.env["fleet.vehicle"].create({"model_id": model.id, "license_plate": "ن ق 123"})
        card = self.env["nffcd.fleet.fuel.card"].create({"vehicle_id": car.id, "loaded_amount": 1000})
        card.line_ids = [(0, 0, {"amount": 300, "quantity": 20, "odometer": 1500})]
        self.assertEqual(card.remaining, 700)
        self.assertEqual(card.line_ids.service_id.service_type_id, self.env.ref("nffcd_hr.fleet_service_fuel"))
        with self.assertRaises(UserError):
            card.line_ids = [(0, 0, {"amount": 800})]
        dep = self.env["hr.department"].create({"name": "قسم الحركة"})
        boss_user = new_test_user(self.env, "nffcd_dep_boss", groups="base.group_user")
        boss = self.env["hr.employee"].create({"name": "مدير القسم", "user_id": boss_user.id})
        dep.manager_id = boss
        self.employee.department_id = dep
        clerk = new_test_user(self.env, "nffcd_clerk", groups="base.group_user")
        trip = self.env["nffcd.fleet.trip"].create({"employee_id": self.employee.id, "purpose": "زيارة جمعية"})
        self.assertEqual(trip.department_id, dep)
        with self.assertRaises(UserError):
            trip.with_user(clerk).action_approve()
        trip.with_user(boss_user).action_approve()
        trip.write({"vehicle_id": car.id, "km_out": 1500, "km_in": 1620})
        trip.action_done()
        self.assertEqual((trip.state, trip.distance, car.odometer), ("done", 120, 1620))
        html = self.env["ir.actions.report"]._render_qweb_html("nffcd_hr.report_nffcd_trip_log", trip.ids)[0]
        self.assertIn("دفتر حركة السيارات", html.decode())
