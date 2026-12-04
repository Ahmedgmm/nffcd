from datetime import date, datetime

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestNffcdAttendance(TransactionCase):

    def test_setup_and_template(self):
        policy = self.env.ref("nffcd_hr.lateness_policy_nffcd")
        calendar = self.env.ref("nffcd_hr.calendar_nffcd_sun_thu")
        self.assertEqual((policy.grace_in, policy.grace_out, policy.monthly_cap_days), (15, 15, 5))
        self.assertEqual(len(policy.line_ids), 8)
        self.assertFalse(any(calendar.attendance_ids.mapped("duration_based")))
        self.assertEqual(sorted(calendar.attendance_ids.mapped("dayofweek")), ["0", "1", "2", "3", "6"])
        templates = self.env["hr.attendance"].get_import_templates()
        self.assertIn("attendance_import_template.xlsx", templates[0]["template"])
        company = self.env["res.company"].create({"name": "NFFCD lateness test co"})
        company.resource_calendar_id.attendance_ids.write({"duration_based": True})
        self.env["res.company"]._nffcd_setup_lateness()
        self.assertEqual(company.lateness_policy_id, policy)
        self.assertTrue(company.lateness_auto_penalties)
        self.assertEqual(company.resource_calendar_id, calendar)
        # HR edits are kept when the setup runs again
        other = policy.copy({"name": "سياسة أخرى"})
        company.lateness_policy_id = other
        self.env["res.company"]._nffcd_setup_lateness()
        self.assertEqual(company.lateness_policy_id, other)

    def test_lateness_bands(self):
        calendar = self.env.ref("nffcd_hr.calendar_nffcd_sun_thu")
        employee = self.env["hr.employee"].create({
            "name": "موظف اختبار التأخير", "resource_calendar_id": calendar.id, "tz": "Africa/Cairo",
            "lateness_policy_id": self.env.ref("nffcd_hr.lateness_policy_nffcd").id})
        # Sundays of December 2026, Cairo = UTC+2: 9:40 late 40 min, 9:20 late 20 min, 9:10 within grace
        Attendance = self.env["hr.attendance"]
        Attendance.create([
            {"employee_id": employee.id, "check_in": datetime(2026, 12, 6, 7, 40), "check_out": datetime(2026, 12, 6, 15, 0)},
            {"employee_id": employee.id, "check_in": datetime(2026, 12, 13, 7, 20), "check_out": datetime(2026, 12, 13, 15, 0)},
            {"employee_id": employee.id, "check_in": datetime(2026, 12, 20, 7, 10), "check_out": datetime(2026, 12, 20, 15, 0)},
        ])
        employee._compute_lateness(date(2026, 12, 1), date(2026, 12, 31))
        latenesses = self.env["hr.lateness"].search([("employee_id", "=", employee.id)], order="date")
        self.assertEqual(latenesses.mapped("minutes"), [40, 20])
        self.assertEqual(latenesses.mapped("kind"), ["late_in", "late_in"])
        self.assertEqual(latenesses[0].policy_line_id.percent, 25)
        self.assertEqual(latenesses[1].penalty, "warning")
