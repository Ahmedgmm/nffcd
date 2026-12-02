import base64
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

PDF = base64.b64encode(b"%PDF-1.4 test").decode()


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingEvalForm(TransactionCase):
    """P4a-2 C1: request visit on a programme = real «نموذج تقييم الجمعيات» (scores + 13 attachments)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.officer = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "QA eval officer", "login": "qa.funding.eval.officer.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("nffcd_funding.group_funding_user").id])],
        })
        cls.programme = cls.env["nffcd.funding.programme"].create({"name": "برنامج اختبار التقييم"})
        cls.association = cls.env["res.partner"].create({
            "name": "جمعية اختبار التقييم", "is_company": True, "nffcd_is_association": True})
        cls.today = fields.Date.context_today(cls.env["nffcd.funding.request"])

    def _visit(self, programme=True):
        request = self.env["nffcd.funding.request"].with_user(self.officer).create({
            "partner_id": self.association.id, "amount": 300000, "purpose": "مشروع تقييم",
            "programme_id": self.programme.id if programme else False})
        for line in request.document_line_ids.filtered("required"):
            line.with_user(self.officer).write({
                "file": PDF, "file_name": "doc.pdf",
                "expiry_date": self.today + timedelta(days=365) if line.has_expiry else False})
        request.with_user(self.officer).action_submit()
        action = request.with_user(self.officer).action_plan_visit()
        return request, self.env["nffcd.funding.visit"].with_user(self.officer).browse(action["res_id"])

    def test_programme_defaults(self):
        p = self.programme
        self.assertTrue(p.eval_form)
        self.assertEqual((p.eval_hq_max, p.eval_structure_max, p.eval_records_max, p.eval_cycle_max,
                          p.eval_cash_max), (10, 10, 10, 10, 5))
        with self.assertRaisesRegex(ValidationError, "كلها صفر"):
            p.write({"eval_hq_max": 0, "eval_structure_max": 0, "eval_records_max": 0,
                     "eval_cycle_max": 0, "eval_cash_max": 0})

    def test_eval_form_flow(self):
        request, visit = self._visit()
        self.assertTrue(visit.is_eval_form)
        self.assertEqual(visit.eval_max, 45)
        self.assertEqual((len(visit.records_line_ids), len(visit.cycle_line_ids), len(visit.attach_line_ids)),
                         (6, 8, 13))
        self.assertFalse(visit.line_ids.filtered(lambda l: l.kind == "visit"))
        with self.assertRaisesRegex(UserError, "من غير إجابة"):
            visit.action_done()
        visit.records_line_ids.write({"answer": "yes"})
        visit.cycle_line_ids[:6].write({"answer": "yes"})
        visit.cycle_line_ids[6:].write({"answer": "no"})
        self.assertEqual((visit.records_score, visit.cycle_score), (10, 7.5))
        with self.assertRaisesRegex(UserError, "مرفقات من غير حالة"):
            visit.action_done()
        visit.attach_line_ids.write({"doc_state": "before"})
        visit.attach_line_ids[-1].doc_state = "missing"
        self.assertEqual(visit.attach_missing, 1)
        visit.write({"hq_score": 12})
        with self.assertRaisesRegex(UserError, "أقصى درجة"):
            visit.action_done()
        visit.write({"hq_score": 8, "structure_score": 6, "cash_score": 4,
                     "cash_opening": 1000, "cash_in": 500, "cash_out": 300})
        self.assertEqual(visit.cash_balance, 1200)
        self.assertAlmostEqual(visit.eval_percent, 35.5 * 100 / 45, places=1)
        visit.action_done()
        self.assertEqual((visit.state, visit.rating, request.state), ("done", "4", "scoring"))
        # admin 24/30 = 80% → 4, financial 11.5/15 = 77% → 4, technical = whole form → 4.
        self.assertEqual((request.admin_score, request.financial_score, request.technical_score), ("4", "4", "4"))
        self.assertTrue(request.grade)

    def test_without_programme_keeps_stars(self):
        _request, visit = self._visit(programme=False)
        self.assertFalse(visit.is_eval_form)
        self.assertFalse(visit.records_line_ids | visit.attach_line_ids)
        self.assertTrue(visit.line_ids)

    def test_programme_passes_to_contract(self):
        request, _visit = self._visit()
        request.sudo().write({"state": "committee", "committee_decision": "approve"})
        request.sudo()._citadel_authority_on_final_approval()
        self.assertEqual(request.contract_id.programme_id, self.programme)
