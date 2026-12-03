import base64
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

PDF = base64.b64encode(b"%PDF-1.4 test").decode()


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingRequest(TransactionCase):
    """Association profile + funding request checklist → contract draft."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.officer = Users.create({
            "name": "QA request officer", "login": "qa.funding.req.officer.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("nffcd_funding.group_funding_user").id])],
        })
        cls.manager = Users.create({
            "name": "QA request manager", "login": "qa.funding.req.manager.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("nffcd_funding.group_funding_manager").id])],
        })
        cls.types = cls.env["nffcd.funding.document.type"].search([])
        cls.required = cls.types.filtered("required")
        cls.association = cls.env["res.partner"].create({
            "name": "جمعية اختبار الطلب", "is_company": True, "nffcd_is_association": True})
        cls.today = fields.Date.context_today(cls.env["nffcd.funding.request"])

    def _request(self, **values):
        vals = {"partner_id": self.association.id, "amount": 50000, "purpose": "مشروع خياطة"}
        vals.update(values)
        return self.env["nffcd.funding.request"].with_user(self.officer).create(vals)

    def _upload_all(self, request, expiry=None):
        for line in request.document_line_ids.filtered("required"):
            line.with_user(self.officer).write({
                "file": PDF, "file_name": "doc.pdf",
                "expiry_date": expiry if line.has_expiry else False})

    def test_seeded_types(self):
        self.assertGreaterEqual(len(self.required), 5)
        self.assertTrue(self.types.filtered(lambda t: not t.required))

    def test_checklist_and_profile(self):
        request = self._request()
        self.assertTrue(request.name.startswith("REQ/"))
        self.assertEqual(request.document_line_ids.type_id, self.types)
        self.assertEqual(request.missing_count, len(self.required))
        self.assertTrue(self.association.nffcd_missing_documents)
        self.assertEqual(self.association.nffcd_funding_status, "new")
        with self.assertRaisesRegex(UserError, "ناقصة أو منتهية"):
            request.with_user(self.officer).action_submit()
        self._upload_all(request, self.today + timedelta(days=365))
        self.assertEqual(request.missing_count, 0)
        # Uploads were saved to the association profile.
        self.assertEqual(self.association.nffcd_document_ids.type_id, self.required)
        self.assertFalse(self.association.nffcd_missing_documents)
        request.with_user(self.officer).action_submit()
        self.assertEqual(request.state, "review")
        # A second request reuses the profile: nothing missing.
        second = self._request(amount=10000)
        self.assertEqual(second.missing_count, 0)
        self.assertEqual(self.association.nffcd_funding_request_count, 2)

    def test_expired_and_expiring(self):
        request = self._request()
        self._upload_all(request, self.today - timedelta(days=1))
        expired = request.document_line_ids.filtered(lambda l: l.required and l.has_expiry)
        self.assertTrue(expired)
        self.assertEqual(set(expired.mapped("state")), {"expired"})
        with self.assertRaises(UserError):
            request.with_user(self.officer).action_submit()
        # Uploading a new file keeps the expired one for history and adds a new document.
        line = expired[0]
        count = len(self.association.nffcd_document_ids)
        line.with_user(self.officer).write({
            "file": base64.b64encode(b"%PDF-1.4 new").decode(), "file_name": "new.pdf",
            "expiry_date": self.today + timedelta(days=10)})
        self.assertEqual(len(self.association.nffcd_document_ids), count + 1)
        self.assertEqual(line.state, "expiring")
        self.assertEqual(self._request().document_line_ids.filtered(lambda l: not l.required)[:1].file_name, "ارفع الملف")

    def test_alerts_document_and_late_visit(self):
        """Request in study: expired document / late visit → alert for the officer, closed when fixed."""
        from odoo.addons.nffcd_funding.models.funding_alert import ALERT_TYPES
        request = self._request()
        request._nffcd_refresh_alerts()
        self.assertFalse(request.activity_search([ALERT_TYPES["document"]]), "no alert while still «جديد»")
        self._upload_all(request, self.today + timedelta(days=365))
        request.with_user(self.officer).action_submit()
        dated = self.association.nffcd_document_ids.filtered("expiry_date")
        self.assertTrue(dated)
        dated.write({"expiry_date": self.today - timedelta(days=1)})
        request.invalidate_recordset()
        self.env["nffcd.funding.contract"]._cron_nffcd_funding_daily()
        self.env["nffcd.funding.contract"]._cron_nffcd_funding_daily()
        alert = request.activity_search([ALERT_TYPES["document"]])
        self.assertEqual(len(alert), 1)
        self.assertEqual(alert.user_id, self.officer)
        self.assertIn(request, request.search([("nffcd_has_alert", "=", True)]))
        self.assertIn("منتهي", alert.note)
        # Expiring within 30 days also alerts (note says «ينتهي قريباً»).
        alert.action_feedback()
        dated.write({"expiry_date": self.today + timedelta(days=10)})
        request.invalidate_recordset()
        request._nffcd_refresh_alerts()
        self.assertIn("ينتهي قريباً", request.activity_search([ALERT_TYPES["document"]]).note)
        dated.write({"expiry_date": self.today + timedelta(days=365)})
        request.invalidate_recordset()
        request._nffcd_refresh_alerts()
        self.assertFalse(request.activity_search([ALERT_TYPES["document"]]))
        # Late field visit.
        request.with_user(self.officer).action_plan_visit()
        request.visit_ids.write({"date": self.today - timedelta(days=2)})
        request._nffcd_refresh_alerts()
        self.assertEqual(len(request.activity_search([ALERT_TYPES["late_visit"]])), 1)

    def _to_committee(self, scores=("4", "4", "4")):
        """Submit → visit (checklist, GPS, rating) → scoring → committee."""
        request = self._request()
        self._upload_all(request, self.today + timedelta(days=365))
        officer = request.with_user(self.officer)
        officer.action_submit()
        action = officer.action_plan_visit()
        self.assertEqual(request.state, "visit")
        visit = self.env["nffcd.funding.visit"].with_user(self.officer).browse(action["res_id"])
        self.assertTrue(visit.name.startswith("VIS/"))
        self.assertEqual(len(visit.line_ids), len(self.env["nffcd.funding.visit.item"].search([("kind", "=", "visit")])))
        with self.assertRaisesRegex(UserError, "من غير إجابة"):
            visit.action_done()
        visit.line_ids.write({"answer": "yes"})
        with self.assertRaisesRegex(UserError, "التقييم المبدئي"):
            visit.action_done()
        visit.write({"rating": "3", "gps_location": "30.044400,31.235700"})
        visit.action_done()
        self.assertEqual((visit.state, request.state, request.technical_score), ("done", "scoring", "3"))
        # Past dealings come from the association profile (no history = 3 stars).
        self.assertEqual(request.history_score, "3")
        with self.assertRaisesRegex(UserError, "التقييم ناقص"):
            officer.action_send_committee()
        officer.write({"admin_score": scores[0], "financial_score": scores[1], "technical_score": scores[2]})
        officer.action_send_committee()
        self.assertEqual(request.state, "committee")
        return request

    def test_scoring_grade(self):
        request = self._request()
        request.write({"admin_score": "5", "financial_score": "5", "technical_score": "4", "history_score": "3"})
        self.assertEqual((request.total_score, request.grade, request.recommendation), (85.0, "a", "approve"))
        request.write({"admin_score": "2", "financial_score": "3", "technical_score": "3"})
        self.assertEqual((request.grade, request.recommendation), ("c", "postpone"))
        request.write({"admin_score": "1", "financial_score": "1"})
        self.assertEqual((request.grade, request.recommendation), ("d", "reject"))

    def test_committee_approve_creates_contract(self):
        request = self._to_committee()
        self.assertEqual(request.committee_decision, "approve")  # recommendation 4,4,3,3 → 70% → قبول
        with self.assertRaisesRegex(UserError, "محضر اللجنة"):
            request.with_user(self.officer).action_submit_decision()
        request.with_user(self.officer).committee_minutes = "<p>حضر 3 أعضاء ووافقوا.</p>"
        request.with_user(self.officer).action_submit_decision()
        self.assertEqual(request.citadel_authority_state, "pending")
        self.assertEqual(request.state, "committee")
        with self.assertRaises(UserError):
            request.with_user(self.officer).action_citadel_approve()
        request.with_user(self.manager).action_citadel_approve()
        self.assertEqual(request.state, "approved")
        contract = request.contract_id
        self.assertEqual(contract.state, "draft")
        self.assertEqual((contract.partner_id, contract.amount, contract.request_id),
                         (self.association, 50000, request))
        self.assertEqual(self.association.nffcd_funding_contract_count, 1)
        # Pilot 2026-12-04: the officer stays «المسؤول», so the manager can still approve the contract.
        self.assertEqual(contract.user_id, request.user_id)
        self.assertNotEqual(contract.user_id, self.manager)
        with self.assertRaises(UserError):
            request.with_user(self.manager).unlink()

    def test_committee_reject_and_postpone(self):
        request = self._to_committee(scores=("1", "1", "1"))
        self.assertEqual(request.committee_decision, "reject")
        request.with_user(self.officer).committee_minutes = "<p>محضر</p>"
        with self.assertRaisesRegex(UserError, "سبب الرفض أو التأجيل"):
            request.with_user(self.officer).action_submit_decision()
        request.with_user(self.officer).reject_reason = "المشروع غير مناسب"
        request.with_user(self.officer).action_submit_decision()
        request.with_user(self.manager).action_citadel_approve()
        self.assertEqual((request.state, request.contract_id.id), ("rejected", False))
        request.with_user(self.officer).action_back_to_draft()
        self.assertEqual(request.state, "draft")

        postponed = self._to_committee(scores=("3", "2", "3"))
        self.assertEqual(postponed.committee_decision, "postpone")
        postponed.with_user(self.officer).write({
            "committee_minutes": "<p>محضر</p>", "reject_reason": "استكمال الدفاتر",
            "postpone_date": self.today + timedelta(days=60)})
        postponed.with_user(self.officer).action_submit_decision()
        postponed.with_user(self.manager).action_citadel_approve()
        self.assertEqual(postponed.state, "postponed")

    def test_history_score_from_profile(self):
        request = self._request()
        self.assertEqual(request.history_score, "3")

    def test_officer_cannot_edit_document_types(self):
        with self.assertRaises(AccessError):
            self.env["nffcd.funding.document.type"].with_user(self.officer).create({"name": "x"})
