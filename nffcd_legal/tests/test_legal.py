from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_legal")
class TestLegalViolation(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        sale = cls.env["account.journal"].search([("type", "=", "sale")])
        bank = cls.env["account.journal"].search([("type", "=", "bank")])
        cls.company = (sale.company_id & bank.company_id).sorted("id")[:1]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids, tracking_disable=True))
        # Isolate from live approval policies of the clone.
        cls.env["citadel.authority.policy"].search([("company_id", "=", cls.company.id)]).active = False
        cls.company.write({"nffcd_legal_referral_days": 60, "nffcd_legal_grace_days": 15})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in xmlids])],
            })

        cls.officer = user("qa.legal.fund.officer.t", "nffcd_funding.group_funding_user")
        cls.fund_manager = user("qa.legal.fund.manager.t", "nffcd_funding.group_funding_manager",
                                "account.group_account_manager")
        cls.lawyer = user("qa.legal.lawyer.t", "nffcd_legal.group_legal_user")
        cls.legal_manager = user("qa.legal.manager.t", "nffcd_legal.group_legal_manager")
        cls.executive = user("qa.legal.executive.t", "nffcd_legal.group_legal_executive")
        cls.association = cls.env["res.partner"].create({"name": "جمعية اختبار القانونية", "is_company": True})
        cls.today = fields.Date.context_today(cls.env["nffcd.legal.violation"])
        cls.Violation = cls.env["nffcd.legal.violation"]

    def _active_contract(self, count=12, first_days_ago=120):
        contract = self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 12000,
            "rate": 12, "installment_count": count, "date": self.today - timedelta(days=first_days_ago + 30),
            "first_date": self.today - timedelta(days=first_days_ago), "grace_days": 15,
        })
        contract.with_user(self.officer).action_submit()
        contract.with_user(self.fund_manager).action_citadel_approve()
        self.assertEqual(contract.state, "active")
        contract._create_due_invoices(self.today)
        return contract

    def _pay(self, invoices):
        wizard = self.env["account.payment.register"].with_user(self.fund_manager).with_context(
            active_model="account.move", active_ids=invoices.ids).create({})
        return wizard._create_payments()

    def test_auto_referral_warning_termination(self):
        contract = self._active_contract()
        recent = self._active_contract(count=3, first_days_ago=20)
        self.Violation._cron_nffcd_legal_daily(self.today)
        violation = self.Violation.search([("funding_contract_id", "=", contract.id)])
        self.assertEqual(len(violation), 1, "one file for the contract late > 60 days")
        self.assertFalse(self.Violation.search([("funding_contract_id", "=", recent.id)]), "20 days late: no referral")
        self.assertEqual(violation.source, "funding")
        self.assertEqual(violation.partner_id, self.association)
        self.assertTrue(violation.name.startswith("LEG/"))
        self.assertGreater(violation.overdue_amount, 0)
        self.assertEqual(contract.nffcd_legal_open_violation_id, violation)
        # Running again never duplicates.
        self.Violation._cron_nffcd_legal_daily(self.today)
        self.assertEqual(self.Violation.search_count([("funding_contract_id", "=", contract.id)]), 1)

        violation = violation.with_user(self.lawyer)
        violation.user_id = self.lawyer
        violation.action_send_warning()
        self.assertEqual(violation.state, "warned")
        self.assertEqual(violation.grace_end, self.today + timedelta(days=15))
        with self.assertRaises(UserError):
            violation.action_request_termination()  # grace not over
        with self.assertRaises(UserError):
            violation.unlink()
        self.Violation._cron_nffcd_legal_daily(self.today + timedelta(days=15))
        self.assertEqual(violation.state, "warned", "grace day itself is still inside the grace")
        self.Violation._cron_nffcd_legal_daily(self.today + timedelta(days=16))
        self.assertEqual(violation.state, "expired")
        with self.assertRaises(UserError):
            violation.action_request_termination()  # no recommendation
        violation.recommendation = "الجمعية لم تسدد رغم الإنذار، نوصي بالفسخ."
        violation.action_request_termination()
        self.assertEqual(violation.state, "pending")
        self.assertAlmostEqual(violation.claim_amount, violation.overdue_amount + violation.remaining_principal, 2)
        request = violation.citadel_authority_request_id
        self.assertEqual(request.document_type, "legal_termination")
        steps = request.sudo().step_ids.sorted("sequence")
        self.assertEqual(len(steps), 2)
        self.assertIn(self.legal_manager, steps[0].eligible_user_ids)
        self.assertNotIn(self.lawyer, steps[0].eligible_user_ids)
        self.assertIn(self.executive, steps[1].eligible_user_ids)

        unbilled = contract.line_ids.filtered(lambda l: not l.invoice_id)
        principal = sum(unbilled.mapped("principal"))
        self.assertTrue(unbilled)
        self.assertAlmostEqual(violation.remaining_principal, principal, places=2)
        violation.with_user(self.legal_manager).action_citadel_approve()
        self.assertEqual(violation.state, "pending", "executive still to approve")
        violation.with_user(self.executive).action_citadel_approve()
        self.assertEqual(violation.state, "terminated")
        self.assertEqual(violation.decision_date, self.today)

        self.assertEqual(contract.state, "terminated")
        invoice = contract.nffcd_legal_termination_invoice_id
        self.assertEqual(invoice.state, "posted")
        self.assertAlmostEqual(invoice.amount_total, principal, places=2)
        loans = self.company._nffcd_funding_accounts()[0]
        self.assertEqual(invoice.invoice_line_ids.account_id, loans)
        self.assertTrue(all(line.state == "terminated" for line in unbilled))
        self.assertIn(invoice, contract._invoices())
        self.assertEqual(contract.remaining_principal, 0)
        violation.invalidate_recordset(["remaining_principal"])
        self.assertEqual(violation.remaining_principal, 0)
        # The funding cron no longer invoices a terminated contract.
        self.assertFalse(contract._create_due_invoices(self.today + timedelta(days=400)))
        self.assertFalse(contract.line_ids.filtered(lambda l: l.invoice_id == invoice))
        # A terminated contract is not referred again.
        self.Violation._cron_nffcd_legal_daily(self.today + timedelta(days=20))
        self.assertEqual(self.Violation.search_count([("funding_contract_id", "=", contract.id)]), 1)

    def test_programme_contract_auto_termination_after_months(self):
        programme = self.env["nffcd.funding.programme"].create({
            "name": "برنامج اختبار الفسخ", "termination_months": 3, "late_fee_rate": 2, "late_fee_grace_days": 3,
            "one_contract_at_a_time": False})
        self.association.nffcd_registration_date = self.today - timedelta(days=5 * 366)
        for doc_type in self.env["nffcd.funding.document.type"].search([("eligibility", "=", True)]):
            self.env["nffcd.funding.document"].create({"partner_id": self.association.id, "type_id": doc_type.id})
        Contract = self.env["nffcd.funding.contract"].with_user(self.officer)

        def contract_since(days):
            contract = Contract.create({
                "partner_id": self.association.id, "company_id": self.company.id, "amount": 1000000,
                "programme_id": programme.id, "date": self.today - timedelta(days=days)})
            contract.with_user(self.officer).action_submit()
            contract.with_user(self.fund_manager).action_citadel_approve()
            contract._create_due_invoices(self.today)
            return contract

        late_75 = contract_since(100)   # first instalment ~70-85 days late: no 60-day referral any more
        late_long = contract_since(160)  # first instalment > 3 months late → terminated
        self.Violation._cron_nffcd_legal_daily(self.today)
        self.assertFalse(self.Violation.search([("funding_contract_id", "=", late_75.id)]))
        self.assertEqual(late_75.state, "active")
        violation = self.Violation.search([("funding_contract_id", "=", late_long.id)])
        self.assertEqual(len(violation), 1)
        self.assertEqual(violation.state, "terminated")
        self.assertEqual(late_long.state, "terminated")
        self.assertTrue(late_long.nffcd_legal_termination_invoice_id)
        self.assertTrue(late_long.message_ids.filtered(lambda m: "تلقائياً" in (m.body or "")))
        # Running again never duplicates.
        self.Violation._cron_nffcd_legal_daily(self.today)
        self.assertEqual(self.Violation.search_count([("funding_contract_id", "=", late_long.id)]), 1)

    def test_manual_referral_and_auto_close(self):
        contract = self._active_contract(count=6, first_days_ago=40)
        contract.with_user(self.officer).action_refer_legal()
        violation = contract.nffcd_legal_open_violation_id
        self.assertTrue(violation)
        contract.with_user(self.officer).action_refer_legal()
        self.assertEqual(self.Violation.search_count([("funding_contract_id", "=", contract.id)]), 1)
        violation.with_user(self.lawyer).action_send_warning()
        # The association pays every overdue invoice → file closes itself.
        self._pay(contract._invoices().filtered(lambda m: m.amount_residual > 0))
        self.Violation._cron_nffcd_legal_daily(self.today)
        self.assertEqual(violation.state, "closed")
        self.assertEqual(contract.state, "active")

    def test_vendor_violation_settle(self):
        vendor = self.env["res.partner"].create({"name": "مورد اختبار مخالفة", "is_company": True})
        product = self.env["product.product"].create({"name": "صنف مخالفة"})
        order = self.env["purchase.order"].create({
            "partner_id": vendor.id, "company_id": self.company.id,
            "order_line": [Command.create({"product_id": product.id, "product_qty": 1, "price_unit": 100})],
        })
        action = self.Violation._nffcd_legal_new_action(purchase_order=order)
        self.assertEqual(action["context"]["default_purchase_order_id"], order.id)
        violation = self.Violation.with_user(self.lawyer).create({
            "purchase_order_id": order.id, "description": "تأخير توريد",
        })
        self.assertEqual(violation.source, "vendor")
        self.assertEqual(violation.partner_id, vendor)
        violation.action_send_warning()
        violation.action_settle()
        self.assertEqual(violation.state, "closed")
        with self.assertRaises(UserError):
            violation.action_send_warning()

    def test_views_and_menu(self):
        for model in ("nffcd.legal.violation", "nffcd.funding.contract"):
            self.env[model].get_views([(False, "form"), (False, "list")])
        self.assertTrue(self.env.ref("nffcd_legal.menu_legal_root"))
        policy = self.env["citadel.authority.policy"]._nffcd_legal_default_policy(self.company)
        self.assertEqual(policy.step_ids.role_id.mapped("code"), ["LEGAL_MANAGER", "LEGAL_EXECUTIVE"])
        self.assertEqual(self.env["citadel.authority.policy"]._nffcd_legal_default_policy(self.company), policy)
