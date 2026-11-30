from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_social_care")
class TestSocialCare(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hq = cls.env.company
        cls.inst_company = cls.env["res.company"].create({"name": "دار اختبار الرعاية"})
        cls.other_company = cls.env["res.company"].create({"name": "دار اختبار أخرى"})
        both = [cls.hq.id, cls.inst_company.id, cls.other_company.id]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=both, tracking_disable=True))
        cls.env["citadel.authority.policy"].search([("document_type", "=", "care_accreditation")]).active = False
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, groups, companies, company):
            return Users.create({
                "name": login, "login": login, "company_id": company.id,
                "company_ids": [Command.set([c.id for c in companies])],
                "group_ids": [Command.set([cls.env.ref(g).id for g in groups])],
            })
        cls.officer = user("qa.care.officer.t", ["nffcd_social_care.group_care_officer"], [cls.hq, cls.inst_company], cls.hq)
        cls.manager = user("qa.care.manager.t", ["nffcd_social_care.group_care_manager"],
                           [cls.hq, cls.inst_company, cls.other_company], cls.hq)
        cls.visitor = user("qa.care.visitor.t", ["nffcd_social_care.group_care_visitor"], [cls.hq], cls.hq)
        cls.staff = user("qa.care.staff.t", ["nffcd_social_care.group_care_institution"], [cls.inst_company], cls.inst_company)
        cls.staff_other = user("qa.care.staff2.t", ["nffcd_social_care.group_care_institution"],
                               [cls.other_company], cls.other_company)
        cls.today = fields.Date.context_today(cls.env["nffcd.care.institution"])
        cls.inst = cls.env["nffcd.care.institution"].with_user(cls.officer).with_context(allowed_company_ids=cls.officer.company_ids.ids).create({
            "name": "دار اختبار", "type_id": cls.env.ref("nffcd_social_care.type_orphans").id,
            "linked_company_id": cls.inst_company.id, "company_id": cls.hq.id, "capacity": 4,
            "visitor_user_id": cls.visitor.id, "manager_user_id": cls.staff.id,
        })

    def _docs(self, inst, expiry=None):
        expiry = expiry or self.today + timedelta(days=365)
        for xmlid in ("doctype_licence", "doctype_civil_defence", "doctype_registration"):
            self.env["nffcd.care.document"].with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).create({
                "institution_id": inst.id, "type_id": self.env.ref("nffcd_social_care.%s" % xmlid).id,
                "expiry_date": expiry, "number": "1",
            })

    def _answer(self, visit, choice_index=0):
        """Fill the evaluation form as the visitor: all questions get the same choice."""
        visit.with_user(self.visitor).with_context(allowed_company_ids=self.visitor.company_ids.ids).action_open_survey()
        answer = visit.sudo().user_input_id
        for question in visit.survey_id.sudo().question_ids.filtered(lambda q: q.question_type == "simple_choice"):
            self.env["survey.user_input.line"].sudo().create({
                "user_input_id": answer.id, "question_id": question.id, "answer_type": "suggestion",
                "suggested_answer_id": question.suggested_answer_ids.sorted("sequence")[choice_index].id,
            })
        answer.sudo()._mark_done()
        return answer

    def _done_visit(self, inst, choice_index=0):
        visit = self.env["nffcd.care.visit"].with_user(self.visitor).with_context(allowed_company_ids=self.visitor.company_ids.ids).create({"institution_id": inst.id})
        self._answer(visit, choice_index)
        visit.with_user(self.visitor).with_context(allowed_company_ids=self.visitor.company_ids.ids).action_done()
        return visit

    # ------------------------------------------------------------------ profile + accreditation
    def test_profile_defaults(self):
        self.assertTrue(self.inst.code.startswith("CARE/"))
        self.assertEqual(self.inst.partner_id, self.inst_company.partner_id)
        self.assertEqual(self.inst.state, "draft")
        self.assertEqual(self.inst.document_alert, "expired")  # required licences missing
        with self.assertRaises(UserError):
            self.inst.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).write({"state": "accredited"})

    def test_accreditation_flow(self):
        with self.assertRaises(UserError):  # no documents, no visit
            self.inst.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).action_submit()
        self._docs(self.inst)
        self.assertEqual(self.inst.document_alert, "ok")
        with self.assertRaises(UserError):  # still no visit
            self.inst.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).action_submit()
        self._done_visit(self.inst)
        self.inst.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).action_submit()
        self.assertEqual(self.inst.state, "pending")
        request = self.inst.citadel_authority_request_id
        self.assertEqual(request.document_type, "care_accreditation")
        self.assertIn(self.manager, request.sudo().step_ids.eligible_user_ids)
        self.assertNotIn(self.officer, request.sudo().step_ids.eligible_user_ids)
        with self.assertRaises(UserError):  # guarded field locked while pending
            self.inst.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).write({"capacity": 99})
        self.inst.with_user(self.manager).with_context(allowed_company_ids=self.manager.company_ids.ids).action_citadel_approve()
        self.assertEqual(self.inst.state, "accredited")
        self.assertEqual(self.inst.accreditation_date, self.today)
        self.assertTrue(self.inst.next_visit_date)
        # suspend / resume: manager only
        with self.assertRaises(UserError):
            self.inst.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).action_suspend()
        self.inst.with_user(self.manager).with_context(allowed_company_ids=self.manager.company_ids.ids).action_suspend()
        self.assertEqual(self.inst.state, "suspended")
        self.inst.with_user(self.manager).with_context(allowed_company_ids=self.manager.company_ids.ids).action_resume()
        self.assertEqual(self.inst.state, "accredited")

    def test_reject_back_to_draft(self):
        self._docs(self.inst)
        self._done_visit(self.inst)
        self.inst.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).action_submit()
        self.inst.citadel_authority_request_id.with_user(self.manager).with_context(allowed_company_ids=self.manager.company_ids.ids)._citadel_reject("اختبار")
        self.inst.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).action_back_to_draft()
        self.assertEqual(self.inst.state, "draft")

    # ------------------------------------------------------------------ documents
    def test_document_expiry_and_alert(self):
        self._docs(self.inst, expiry=self.today + timedelta(days=10))
        docs = self.inst.document_ids
        self.assertEqual(set(docs.filtered("has_expiry").mapped("state")), {"warn"})
        self.assertEqual(self.inst.document_alert, "warn")
        self.env["nffcd.care.institution"]._cron_nffcd_care_daily()
        self.assertTrue(all(docs.filtered("has_expiry").mapped("alert_sent")))
        self.assertTrue(docs.filtered("has_expiry")[0].activity_ids)
        docs.filtered("has_expiry")._refresh_state(today=self.today + timedelta(days=11))
        self.assertEqual(self.inst.document_alert, "expired")
        no_expiry = docs.filtered(lambda d: not d.has_expiry)
        self.assertEqual(no_expiry.state, "valid")

    # ------------------------------------------------------------------ visits
    def test_visit_survey_score_and_approve(self):
        visit = self.env["nffcd.care.visit"].with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).create({"institution_id": self.inst.id})
        self.assertTrue(visit.name.startswith("VIS/"))
        self.assertEqual(visit.visitor_id, self.officer)
        visit.visitor_id = self.visitor
        self.assertEqual(visit.survey_id, self.env.ref("nffcd_social_care.survey_care_quality"))
        with self.assertRaises(UserError):  # form not filled
            visit.with_user(self.visitor).with_context(allowed_company_ids=self.visitor.company_ids.ids).action_done()
        action = visit.with_user(self.visitor).with_context(allowed_company_ids=self.visitor.company_ids.ids).action_open_survey()
        self.assertIn("answer_token=", action["url"])
        self._answer(visit, choice_index=1)  # all «جيد» = 2/3
        visit.with_user(self.visitor).with_context(allowed_company_ids=self.visitor.company_ids.ids).write({"gps_location": "30.044400,31.235700"})
        visit.with_user(self.visitor).with_context(allowed_company_ids=self.visitor.company_ids.ids).action_done()
        self.assertEqual(visit.state, "done")
        self.assertAlmostEqual(visit.score, 66.67, places=1)
        self.assertEqual(self.inst.last_score, visit.score)
        self.assertEqual(self.inst.visit_count, 1)
        with self.assertRaises(UserError):
            visit.with_user(self.visitor).with_context(allowed_company_ids=self.visitor.company_ids.ids).action_approve()
        visit.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).action_approve()
        self.assertEqual(visit.state, "approved")
        with self.assertRaises(UserError):
            visit.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).write({"notes": "<p>x</p>"})

    def test_cron_creates_planned_visit(self):
        self._docs(self.inst)
        self._done_visit(self.inst)
        self.inst.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).action_submit()
        self.inst.with_user(self.manager).with_context(allowed_company_ids=self.manager.company_ids.ids).action_citadel_approve()
        self.inst.next_visit_date = self.today + timedelta(days=3)
        self.env["nffcd.care.institution"]._cron_nffcd_care_daily()
        planned = self.inst.visit_ids.filtered(lambda v: v.state == "planned")
        self.assertEqual(len(planned), 1)
        self.assertEqual(planned.visitor_id, self.visitor)
        self.assertEqual(planned.date, self.today + timedelta(days=3))
        self.assertTrue(planned.activity_ids.filtered(lambda a: a.user_id == self.visitor))
        self.env["nffcd.care.institution"]._cron_nffcd_care_daily()  # idempotent
        self.assertEqual(len(self.inst.visit_ids.filtered(lambda v: v.state == "planned")), 1)
        self._answer(planned)
        planned.with_user(self.visitor).with_context(allowed_company_ids=self.visitor.company_ids.ids).action_done()
        self.assertEqual(self.inst.next_visit_date, self.inst._next_date(planned.date))

    # ------------------------------------------------------------------ recommendations
    def test_recommendation_owner_and_done(self):
        visit = self._done_visit(self.inst)
        reco = self.env["nffcd.care.recommendation"].with_user(self.visitor).with_context(allowed_company_ids=self.visitor.company_ids.ids).create({
            "visit_id": visit.id, "name": "تجديد طفايات الحريق", "due_date": self.today - timedelta(days=1),
        })
        self.assertEqual(reco.institution_id, self.inst)
        self.assertEqual(reco.owner_id, self.staff)
        self.assertTrue(reco.is_late)
        self.assertTrue(reco.activity_ids.filtered(lambda a: a.user_id == self.staff))
        self.assertEqual(self.inst.open_recommendation_count, 1)
        reco.with_user(self.staff).with_context(allowed_company_ids=self.staff.company_ids.ids).action_mark_done()
        self.assertEqual(reco.state, "done")
        self.assertFalse(reco.is_late)
        self.assertEqual(self.inst.open_recommendation_count, 0)

    # ------------------------------------------------------------------ beneficiaries + privacy
    def test_beneficiary_privacy(self):
        Ben = self.env["nffcd.care.beneficiary"]
        ben = Ben.with_user(self.staff).with_context(allowed_company_ids=self.staff.company_ids.ids).create({
            "name": "مستفيد اختبار", "national_id": "29001011234567",
        })
        self.assertEqual(ben.institution_id, self.inst)
        self.assertEqual(ben.company_id, self.inst_company)
        self.assertEqual(self.inst.beneficiary_count, 1)
        self.assertEqual(self.inst.occupancy, 25.0)
        # Central department: counts only, no names.
        with self.assertRaises(AccessError):
            ben.with_user(self.manager).with_context(allowed_company_ids=self.manager.company_ids.ids).read(["name"])
        with self.assertRaises(AccessError):
            ben.with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).read(["name"])
        # Staff of another institution cannot see it.
        self.assertFalse(Ben.with_user(self.staff_other).with_context(allowed_company_ids=self.staff_other.company_ids.ids).search([("id", "=", ben.id)]))
        # Staff reads their own institution's profile.
        self.assertEqual(self.inst.with_user(self.staff).with_context(allowed_company_ids=self.staff.company_ids.ids).read(["name"])[0]["name"], "دار اختبار")
        ben.with_user(self.staff).with_context(allowed_company_ids=self.staff.company_ids.ids).action_leave()
        self.assertEqual(self.inst.beneficiary_count, 0)
        with self.assertRaises(ValidationError):
            Ben.with_user(self.staff).with_context(allowed_company_ids=self.staff.company_ids.ids).create({"name": "x", "institution_id": self.inst.id, "national_id": "123"})

    def test_beneficiary_needs_linked_company(self):
        outside = self.env["nffcd.care.institution"].with_user(self.officer).with_context(allowed_company_ids=self.officer.company_ids.ids).create({
            "name": "جمعية خارجية", "type_id": self.env.ref("nffcd_social_care.type_elderly").id,
            "partner_id": self.env["res.partner"].create({"name": "جمعية خارجية"}).id,
        })
        with self.assertRaises(ValidationError):
            self.env["nffcd.care.beneficiary"].sudo().create({"name": "x", "institution_id": outside.id})

    def test_enrolment_program_plan(self):
        plan = self.env["nffcd.care.institution"]._program_plan()
        program = self.env["account.analytic.account"].create({
            "name": "برنامج اختبار", "plan_id": plan.id, "company_id": self.inst_company.id,
        })
        ben = self.env["nffcd.care.beneficiary"].with_user(self.staff).with_context(
            allowed_company_ids=self.staff.company_ids.ids).create({
                "name": "مستفيد برنامج", "enrolment_ids": [Command.create({"program_id": program.id})],
            })
        self.assertEqual(ben.enrolment_ids.program_id, program)
        self.assertEqual(ben.enrolment_ids.program_plan_id, plan)

    def test_views_and_report(self):
        for model in ("nffcd.care.institution", "nffcd.care.visit", "nffcd.care.recommendation",
                      "nffcd.care.beneficiary"):
            for view_type in ("form", "list", "search"):
                self.env[model].get_views([(False, view_type)])
        self._docs(self.inst)
        html, _type = self.env["ir.actions.report"]._render_qweb_html(
            "nffcd_social_care.report_care_institution", self.inst.ids)
        self.assertIn("تقرير أداء المؤسسة", html.decode())
        self.assertTrue(self.env.ref("nffcd_social_care.menu_care_root"))

    def test_officer_picks_any_subsidiary(self):
        """The officer sees every company / internal user in the institution dropdowns."""
        Company = self.env["res.company"].with_user(self.visitor).with_context(
            allowed_company_ids=self.visitor.company_ids.ids)
        self.assertFalse(Company.web_name_search("دار اختبار أخرى", {"display_name": {}}))
        Company = self.env["res.company"].with_user(self.officer).with_context(
            allowed_company_ids=self.hq.ids, nffcd_care_pick_any=True)
        self.assertTrue(Company.web_name_search("دار اختبار أخرى", {"display_name": {}}))
        form_inst = self.env["nffcd.care.institution"].with_user(self.officer).with_context(
            allowed_company_ids=self.hq.ids).new({"linked_company_id": self.other_company.id})
        form_inst._onchange_linked_company_id()
        self.assertEqual(form_inst.name, "دار اختبار أخرى")
        Users = self.env["res.users"].with_user(self.officer).with_context(
            allowed_company_ids=self.hq.ids, nffcd_care_pick_any=True)
        self.assertTrue(Users.web_name_search("qa.care.staff2.t", {"display_name": {}}))
