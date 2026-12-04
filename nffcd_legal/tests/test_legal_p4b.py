from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_legal")
class TestLegalP4b(TransactionCase):
    """Opinion → memo → binding; due diligence; cases (hearings, judgment, finance); reports."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        sale = cls.env["account.journal"].search([("type", "=", "sale")])
        purchase = cls.env["account.journal"].search([("type", "=", "purchase")])
        cls.company = (sale.company_id & purchase.company_id).sorted("id")[:1]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids, tracking_disable=True))
        cls.env["citadel.authority.policy"].search([("company_id", "=", cls.company.id)]).active = False
        cls.company.write({"nffcd_legal_opinion_days": 7, "nffcd_legal_risk_high": 500000,
                           "nffcd_legal_risk_medium": 100000})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in xmlids])],
            })

        cls.employee = user("qa.legal.p4b.emp.t", "base.group_user")
        cls.lawyer = user("qa.legal.p4b.lawyer.t", "nffcd_legal.group_legal_user")
        cls.manager = user("qa.legal.p4b.manager.t", "nffcd_legal.group_legal_manager")
        cls.officer = user("qa.legal.p4b.officer.t", "nffcd_funding.group_funding_user")
        cls.fund_manager = user("qa.legal.p4b.fmanager.t", "nffcd_funding.group_funding_manager",
                                "account.group_account_manager")
        cls.association = cls.env["res.partner"].create({"name": "جمعية فحص قانوني", "is_company": True})
        cls.today = fields.Date.context_today(cls.env["nffcd.legal.case"])

    # ------------------------------------------------------------------ opinion
    def test_opinion_request_memo_binding(self):
        opinion = self.env["nffcd.legal.opinion"].with_user(self.employee).create({
            "subject": "صياغة بند غرامة تأخير", "question": "هل يجوز غرامة 1% أسبوعياً؟"})
        self.assertTrue(opinion.name.startswith("OPN/"))
        self.assertEqual(opinion.deadline, opinion.date + timedelta(days=7))
        with self.assertRaises(UserError):
            opinion.with_user(self.employee).action_start()
        opinion = opinion.with_user(self.lawyer)
        opinion.action_start()
        self.assertEqual((opinion.state, opinion.user_id), ("study", self.lawyer))
        with self.assertRaises(UserError):
            opinion.action_submit_memo()  # empty memo
        opinion.memo = "<p>يجوز بحد أقصى 10% من قيمة العقد.</p>"
        opinion.action_submit_memo()
        self.assertEqual(opinion.state, "memo")
        self.assertEqual(opinion.citadel_authority_state, "pending")
        opinion.with_user(self.manager).action_citadel_approve()
        self.assertEqual(opinion.state, "binding")
        self.assertEqual(opinion.opinion_date, self.today)
        # The employee still sees his request and its answer.
        self.assertEqual(opinion.with_user(self.employee).read(["state"])[0]["state"], "binding")

    def test_opinion_late_badge(self):
        opinion = self.env["nffcd.legal.opinion"].create({"subject": "قديم", "question": "؟"})
        opinion.date = self.today - timedelta(days=10)
        self.assertTrue(opinion.is_late)

    # ------------------------------------------------------------------ due diligence
    def test_due_diligence_and_risk(self):
        Partner = self.env["res.partner"].with_user(self.lawyer)
        partner = Partner.browse(self.association.id)
        partner.action_nffcd_legal_approve()
        self.assertTrue(partner.nffcd_legal_approved)
        self.assertFalse(partner.nffcd_legal_risk)
        case = self.env["nffcd.legal.case"].with_user(self.lawyer).create({
            "court": "محكمة شمال القاهرة", "partner_id": partner.id, "claim_amount": 600000})
        partner.invalidate_recordset()
        self.assertFalse(partner.nffcd_legal_compliant)
        self.assertEqual(partner.nffcd_legal_risk, "high")
        self.assertIn(partner, Partner.search([("nffcd_legal_risk", "!=", False)]))
        partner.action_nffcd_legal_unapprove()
        with self.assertRaises(UserError):
            partner.action_nffcd_legal_approve()
        case.claim_amount = 150000
        partner.invalidate_recordset()
        self.assertEqual(partner.nffcd_legal_risk, "medium")

    # ------------------------------------------------------------------ cases
    def test_case_hearings_judgment_finance(self):
        Case = self.env["nffcd.legal.case"].with_user(self.lawyer)
        case = Case.create({
            "court": "محكمة الجيزة", "case_number": "123/2026", "partner_id": self.association.id,
            "claim_amount": 50000,
            "hearing_ids": [Command.create({"date": fields.Datetime.now() + timedelta(days=5)})],
        })
        self.assertTrue(case.name.startswith("CASE/"))
        hearing = case.hearing_ids
        self.assertTrue(hearing.event_id)
        self.assertEqual(case.next_hearing, hearing.date)
        new_date = hearing.date + timedelta(days=7)
        hearing.date = new_date
        self.assertEqual(hearing.event_id.start, new_date)
        with self.assertRaises(UserError):
            case.action_first_judgment()  # no judgment data
        case.write({"judgment_result": "for_us", "judgment_date": self.today, "judgment_amount": 40000})
        case.action_first_judgment()
        self.assertEqual(case.state, "first")
        vendor = self.env["res.partner"].create({"name": "محامي خارجي"})
        case.write({"money_ids": [
            Command.create({"money_type": "fee", "name": "أتعاب", "partner_id": vendor.id, "amount": 3000}),
            Command.create({"money_type": "award", "name": "مبلغ الحكم", "amount": 40000}),
        ]})
        case.action_final_judgment()
        with self.assertRaises(UserError):
            case.action_close()  # money not sent yet
        case.action_send_to_finance()
        fee, award = case.money_ids.sorted("id")
        self.assertEqual((fee.move_id.move_type, fee.move_id.state), ("in_invoice", "draft"))
        self.assertEqual((award.move_id.move_type, award.move_id.partner_id), ("out_invoice", self.association))
        self.assertEqual(award.move_id.amount_untaxed, 40000)
        case.action_close()
        self.assertEqual(case.state, "closed")
        hearing_event = hearing.event_id
        case.sudo().hearing_ids.unlink()
        self.assertFalse(hearing_event.exists())

    def test_first_judgment_fills_funding_judgment_date(self):
        contract = self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 12000,
            "rate": 12, "installment_count": 12, "date": self.today - timedelta(days=150),
            "first_date": self.today - timedelta(days=120), "grace_days": 15,
        })
        contract.with_user(self.officer).action_submit()
        contract.with_user(self.fund_manager).action_citadel_approve()
        violation = self.env["nffcd.legal.violation"].with_user(self.lawyer).create({
            "funding_contract_id": contract.id, "description": "تعثر"})
        case = self.env["nffcd.legal.case"].with_user(self.lawyer).create({
            "court": "محكمة أسيوط", "violation_id": violation.id, "case_type": "criminal"})
        self.assertEqual((case.partner_id, case.funding_contract_id), (self.association, contract))
        case.write({"judgment_result": "for_us", "judgment_date": self.today})
        case.action_first_judgment()
        self.assertEqual(contract.judgment_date, self.today)
        self.assertIn(case, self.env["nffcd.legal.case"].search([("funding_contract_id", "!=", False)]))

    def test_views_and_menus(self):
        for xmlid in ("view_legal_opinion_form", "view_legal_case_form", "view_partner_legal_review_form",
                      "view_legal_hearing_calendar", "view_partner_legal_risk_list"):
            self.assertTrue(self.env.ref("nffcd_legal.%s" % xmlid))
        menus = self.env["ir.ui.menu"].with_user(self.employee)._visible_menu_ids()
        self.assertIn(self.env.ref("nffcd_legal.menu_legal_opinions").id, menus)
        self.assertNotIn(self.env.ref("nffcd_legal.menu_legal_cases").id, menus)
        for action in ("action_partner_legal_review", "action_partner_legal_noncompliant",
                       "action_partner_legal_risk", "action_legal_case_funding_report"):
            act = self.env.ref("nffcd_legal.%s" % action)
            self.env[act.res_model].with_user(self.lawyer).search(eval(act.domain or "[]"), limit=5)
