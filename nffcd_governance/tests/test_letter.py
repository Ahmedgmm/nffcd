from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceLetter(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار الوارد والصادر"})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.office = user("qa.let.office.t", "nffcd_governance.group_gov_office")
        cls.manager_a = user("qa.let.mgr.a.t")
        cls.manager_b = user("qa.let.mgr.b.t")
        cls.clerk = user("qa.let.clerk.t")
        cls.stranger = user("qa.let.stranger.t")
        Dept, Emp = cls.env["hr.department"], cls.env["hr.employee"]
        cls.dept_a = Dept.create({"name": "الشئون المالية (اختبار)", "company_id": cls.company.id})
        cls.dept_b = Dept.create({"name": "الشئون القانونية (اختبار)", "company_id": cls.company.id})
        cls.dept_empty = Dept.create({"name": "إدارة بدون مدير (اختبار)", "company_id": cls.company.id})
        cls.dept_a.manager_id = Emp.create({"name": "مدير المالية", "user_id": cls.manager_a.id,
                                            "department_id": cls.dept_a.id, "company_id": cls.company.id})
        cls.dept_b.manager_id = Emp.create({"name": "مدير القانونية", "user_id": cls.manager_b.id,
                                            "department_id": cls.dept_b.id, "company_id": cls.company.id})
        Emp.create({"name": "كاتب", "user_id": cls.clerk.id, "department_id": cls.dept_b.id,
                    "company_id": cls.company.id})

    def _as(self, record, user):
        return record.with_user(user).with_company(self.company)

    def _incoming(self):
        Letter = self._as(self.env["nffcd.gov.letter"], self.office)
        return Letter.create({"direction": "in", "party": "وزارة التضامن", "subject": "طلب بيانات",
                              "letter_ref": "123"})

    def test_incoming_register_refer_receive(self):
        letter = self._incoming()
        self.assertIn("تسجيل الوارد", letter.next_step)
        letter.action_register()
        self.assertTrue(letter.name.startswith("IN/"))
        self.assertEqual(letter.state, "registered")
        with self.assertRaises(UserError):
            letter.action_refer()  # no departments yet
        letter.write({"annotation": "للدراسة والعرض", "route_ids": [
            Command.create({"department_id": self.dept_a.id}), Command.create({"department_id": self.dept_b.id})]})
        self.assertEqual(letter.route_ids.user_id, self.manager_a | self.manager_b)
        letter.action_refer()
        self.assertEqual(letter.state, "referred")
        self.assertEqual(len(letter.activity_ids), 2)
        # receiver reads it and receives only his own line
        mine = self._as(letter, self.manager_a)
        self.assertTrue(mine.can_receive)
        self.assertIn("استلام", mine.next_step)
        mine.action_receive()
        self.assertEqual(letter.state, "referred")
        self.assertEqual(letter.pending_count, 1)
        self.assertIn(self.dept_b.name, letter.next_step)
        self._as(letter, self.manager_b).action_receive()
        self.assertEqual(letter.state, "done")
        self.assertFalse(letter.activity_ids)

    def test_locks_and_rules(self):
        letter = self._incoming()
        letter.action_register()
        with self.assertRaises(UserError):
            letter.subject = "تعديل"
        with self.assertRaises(UserError):
            letter.unlink()
        letter.route_ids = [Command.create({"department_id": self.dept_empty.id})]
        with self.assertRaises(UserError) as err:
            letter.action_refer()
        self.assertIn("الحل", str(err.exception))
        with self.assertRaises(AccessError):
            self._as(letter, self.stranger).read(["subject"])
        with self.assertRaises(UserError):
            self._as(letter, self.manager_a).action_receive()

    def test_outgoing_by_employee(self):
        Letter = self._as(self.env["nffcd.gov.letter"], self.clerk).with_context(default_direction="out")
        letter = Letter.create({"party": "البنك الأهلي", "subject": "طلب كشف حساب"})
        self.assertEqual(letter.department_id, self.dept_b)
        self.assertFalse(letter.can_register)
        with self.assertRaises(UserError):
            letter.action_register()
        office = self._as(letter, self.office)
        office.action_register()
        self.assertTrue(letter.name.startswith("OUT/"))
        self.assertEqual(letter.state, "done")
        with self.assertRaises(AccessError):
            self._as(self.env["nffcd.gov.letter"], self.clerk).create({"direction": "in", "party": "x", "subject": "y"})
