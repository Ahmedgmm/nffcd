from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from . import test_funding
from ..models.funding_contract import first_due_date, programme_schedule


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingProgramme(test_funding.FundingCase):
    """«برنامج التمويل»: seeded customer numbers, auto-fill, frozen copy, manager-only edits."""

    def test_seeded_programmes(self):
        programme = self.env.ref("nffcd_funding.programme_upper_egypt")
        self.assertTrue(self.env.ref("nffcd_funding.programme_giza"))
        self.assertTrue(self.env.ref("nffcd_funding.programme_association_lending"))
        self.assertEqual((programme.rate, programme.interest_method, programme.grace_months), (9.0, "flat", 6))
        self.assertEqual((programme.principal_count, programme.principal_frequency), (4, "semiannual"))
        self.assertEqual((programme.interest_count, programme.interest_frequency), (24, "monthly"))
        self.assertEqual((programme.due_day_1, programme.due_day_2), (1, 15))
        self.assertEqual((programme.late_fee_rate, programme.late_fee_grace_days, programme.termination_months), (2.0, 3, 3))
        self.assertEqual((programme.min_amount, programme.max_amount, programme.max_tranches), (200000, 2000000, 4))
        self.assertEqual((programme.early_repayment_rate, programme.provision_rate, programme.provision_months), (5.0, 100.0, 24))
        self.assertTrue(programme.provision_on_judgment)
        self.assertEqual(programme.grant_rate, 1.0)
        self.assertEqual(programme.split_total, 14.0)

    def _programme(self, **values):
        return self.env["nffcd.funding.programme"].with_user(self.manager).create({"name": "برنامج اختبار", **values})

    def test_contract_fills_from_programme_and_keeps_copy(self):
        programme = self._programme(rate=10, interest_count=6, interest_frequency="quarterly",
                                    late_fee_rate=2, late_fee_grace_days=3, termination_months=3)
        contract = self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 300000,
            "programme_id": programme.id, "date": self.today, "first_date": self.today,
        })
        self.assertEqual((contract.rate, contract.installment_count, contract.frequency), (10, 6, "quarterly"))
        self.assertEqual((contract.penalty_type, contract.penalty_rate, contract.grace_days), ("monthly_rate", 2, 3))
        self.assertEqual(contract.default_days, 90)
        self.assertIn("10", contract.programme_summary)
        # The manager edits the programme before submit → the contract takes today's numbers at submit.
        programme.with_user(self.manager).rate = 11
        contract.with_user(self.officer).action_compute_schedule()
        self._activate(contract)
        self.assertEqual(contract.rate, 11)
        # 6 quarterly interest dates (3..18 months) + principal at 6/12/18/24 → 7 dates.
        self.assertEqual(len(contract.line_ids), 7)
        terms = contract.terms_id
        self.assertTrue(terms.is_copy)
        self.assertFalse(terms.active)
        self.assertEqual(terms.source_id, programme)
        # Later edits reach new contracts only.
        programme.with_user(self.manager).write({"rate": 15, "interest_count": 12})
        self.assertEqual((terms.rate, contract.rate, len(contract.line_ids)), (11, 11, 7))
        self.assertEqual(programme.contract_count, 1)
        # Every number is tracked in the chatter.
        for name in ("rate", "interest_method", "grace_months", "late_fee_rate", "max_amount", "split_nffcd"):
            self.assertTrue(programme._fields[name].tracking, name)

    def test_only_manager_edits(self):
        programme = self.env.ref("nffcd_funding.programme_giza")
        self.assertEqual(programme.with_user(self.officer).rate, 9.0)
        with self.assertRaises(AccessError):
            programme.with_user(self.officer).write({"rate": 1})
        with self.assertRaises(ValidationError):
            self._programme(min_amount=5, max_amount=1)
        with self.assertRaises(ValidationError):
            self._programme(due_day_2=31)

    def test_contract_without_programme_unchanged(self):
        contract = self._contract()
        self.assertFalse(contract.programme_id)
        self.assertEqual((contract.rate, contract.installment_count, contract.grace_days), (12, 4, 15))
        self._activate(contract)
        self.assertFalse(contract.terms_id)


@tagged("post_install", "-at_install", "nffcd_funding")
class TestProgrammeSchedule(test_funding.FundingCase):
    """P4a-2 step 2: each tranche = own loan; principal after grace, interest monthly, due 1st/15th."""

    def _programme(self, **values):
        return self.env["nffcd.funding.programme"].with_user(self.manager).create({"name": "برنامج جدول", **values})

    def _contract(self, programme, **values):
        return self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 1000000,
            "programme_id": programme.id, **values})

    def test_due_day_snaps_to_1st_or_15th(self):
        self.assertEqual(first_due_date(date(2027, 1, 1), 1, 15), date(2027, 1, 1))
        self.assertEqual(first_due_date(date(2027, 1, 10), 1, 15), date(2027, 1, 15))
        self.assertEqual(first_due_date(date(2027, 1, 20), 1, 15), date(2027, 2, 1))
        self.assertEqual(first_due_date(date(2027, 12, 20), 1, 0), date(2028, 1, 1))

    def test_customer_defaults_flat(self):
        programme = self._programme()  # customer defaults: 9% flat, 6m grace, 4 semi-annual, 24 monthly
        contract = self._contract(programme, date=date(2027, 1, 10))
        self.assertIn("الدفعة 1", str(contract.schedule_preview))
        self.assertIn("180,000.00", str(contract.schedule_preview))
        contract.action_compute_schedule()  # «إصدار الجدول»: nothing typed but the amount
        lines = contract.line_ids
        self.assertEqual(len(lines), 24)
        self.assertEqual(len(contract.tranche_ids), 1)
        self.assertEqual(set(lines.mapped("tranche_id")), {contract.tranche_ids})
        self.assertEqual(set(lines.mapped("interest")), {7500.0})
        self.assertEqual(sum(lines.mapped("interest")), 180000)
        principal = lines.filtered("principal")
        self.assertEqual(principal.mapped("date"),
                         [date(2027, 7, 15), date(2028, 1, 15), date(2028, 7, 15), date(2029, 1, 15)])
        self.assertEqual(set(principal.mapped("principal")), {250000.0})
        self.assertEqual((lines[0].date, lines[-1].date), (date(2027, 2, 15), date(2029, 1, 15)))
        self.assertEqual(contract.first_date, date(2027, 2, 15))
        self.assertEqual(lines[-1].closing_balance, 0)

    def test_reducing_method_and_grace(self):
        programme = self._programme(interest_method="reducing", grace_months=12)
        terms = programme
        _first, lines = programme_schedule(1000000, date(2027, 1, 1), terms, round)
        principal = [line for line in lines if line["principal"]]
        self.assertEqual(principal[0]["date"], date(2028, 1, 1))  # nothing due inside the grace
        by_date = {line["date"]: line for line in lines}
        self.assertEqual(by_date[date(2028, 1, 1)]["interest"], 7500)
        self.assertEqual(by_date[date(2028, 2, 1)]["interest"], 5625)  # 750,000 left
        self.assertEqual(lines[-1]["date"], date(2029, 7, 1))  # principal goes past the interest term
        self.assertEqual(lines[-1]["closing_balance"], 0)

    def test_each_tranche_own_loan_and_amount_sync(self):
        programme = self._programme()
        contract = self._contract(programme, date=date(2027, 1, 1), tranche_ids=[
            Command.create({"date": date(2027, 1, 1), "amount": 600000}),
            Command.create({"date": date(2027, 7, 1), "amount": 400000})])
        contract.action_compute_schedule()
        first, second = contract.tranche_ids.sorted("date")
        self.assertEqual(len(contract.line_ids), 48)
        self.assertEqual(len(set(contract.line_ids.mapped("number"))), 48)
        self.assertEqual(sum(contract.line_ids.filtered(lambda l: l.tranche_id == second).mapped("principal")), 400000)
        self.assertEqual(contract.line_ids.filtered(lambda l: l.tranche_id == second)[:1].date, date(2027, 8, 1))
        self.assertEqual(second.display_name, "الدفعة 2")
        self.assertIn("الدفعة 2", str(contract.schedule_preview))
        # One tranche follows the amount by itself.
        single = self._contract(programme, date=date(2027, 1, 1))
        single.action_compute_schedule()
        single.amount = 500000
        single.action_compute_schedule()
        self.assertEqual(single.tranche_ids.amount, 500000)
        self.assertEqual(sum(single.line_ids.mapped("principal")), 500000)

    def test_cron_invoices_penalty_and_reschedule(self):
        programme = self._programme(late_fee_grace_days=3)
        start = self.today - timedelta(days=75)
        contract = self._activate(self._contract(programme, date=start))
        self.assertTrue(contract.terms_id)
        contract._create_due_invoices(self.today)
        invoiced = contract.line_ids.filtered("invoice_id")
        self.assertIn(len(invoiced), (1, 2))
        self.assertEqual(invoiced[0].invoice_id.amount_total, 7500)
        penalties = invoiced.sorted("date")[:1]._create_penalties(self.today)
        self.assertTrue(penalties.invoice_id)
        resch = self.env["nffcd.funding.reschedule"].create({"contract_id": contract.id})
        self.assertAlmostEqual(resch.remaining_principal, 1000000, places=2)
        resch.with_user(self.officer).action_submit()
        resch.with_user(self.manager).action_citadel_approve()
        self.assertEqual(resch.state, "done")
        new_lines = contract.line_ids.filtered(lambda l: l.version == resch.version)
        self.assertTrue(new_lines)
        self.assertAlmostEqual(sum(new_lines.mapped("principal")), resch.applied_principal, places=2)
        self.assertTrue(all(line.state == "rescheduled" for line in contract.history_line_ids))

    def test_late_fee_monthly_after_grace_and_default_months(self):
        programme = self._programme(late_fee_rate=2, late_fee_grace_days=3, termination_months=3)
        contract = self._activate(self._contract(programme, date=self.today - timedelta(days=75)))
        contract._create_due_invoices(self.today)
        line = contract.line_ids.filtered("invoice_id").sorted("date")[:1]
        residual = line.invoice_id.amount_residual
        self.assertFalse(line._create_penalties(line.date + timedelta(days=3)), "3 grace days: no fee")
        fee = line._create_penalties(line.date + timedelta(days=30))
        self.assertAlmostEqual(fee.amount, contract._round(residual * 0.02), places=2)
        self.assertTrue(fee.invoice_id)
        self.assertFalse(line._create_penalties(line.date + timedelta(days=45)), "next fee after 30 more days")
        # Default / termination limit: more than 3 calendar months after the due date.
        due = date(2027, 1, 15)
        self.assertFalse(contract._is_default_due(due, date(2027, 4, 15)))
        self.assertTrue(contract._is_default_due(due, date(2027, 4, 16)))
        self.assertIn("فسخ تلقائي بعد تأخير 3 شهور", contract.programme_summary)

    def test_disbursement_date_moves_tranche_schedule(self):
        programme = self._programme()
        contract = self._activate(self._contract(programme, date=self.today - timedelta(days=1),
                                                 tranche_ids=[Command.create({"date": self.today + timedelta(days=40),
                                                                              "amount": 1000000})]))
        contract.with_user(self.manager).action_disburse()
        tranche = contract.tranche_ids
        self.assertEqual(tranche.date, self.today)
        anchor = first_due_date(self.today, 1, 15)
        self.assertEqual(contract.line_ids[:1].date, programme_schedule(1000000, self.today, contract.terms_id,
                                                                        round)[1][0]["date"])
        self.assertGreater(contract.line_ids[:1].date, anchor)
        self.assertEqual(len(contract.line_ids), 24)

    def test_bad_programme_plain_message(self):
        programme = self._programme()
        with self.assertRaises(UserError):
            programme_schedule(0, date(2027, 1, 1), programme, round)


@tagged("post_install", "-at_install", "nffcd_funding")
class TestProgrammeLimits(test_funding.FundingCase):
    """P4a-2 step 4: limits + eligibility from the programme, plain messages."""

    def _programme(self, **values):
        return self.env["nffcd.funding.programme"].with_user(self.manager).create({"name": "برنامج حدود", **values})

    def _contract(self, programme, **values):
        return self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 1000000,
            "date": self.today, "first_date": self.today, "programme_id": programme.id, **values})

    def _submit_error(self, contract):
        with self.assertRaises(UserError) as error:
            contract.with_user(self.officer).action_submit()
        self.assertEqual(contract.state, "draft")
        return str(error.exception)

    def test_seeded_limits_and_eligibility_documents(self):
        programme = self.env.ref("nffcd_funding.programme_upper_egypt")
        self.assertEqual((programme.min_use_percent, programme.min_registered_years), (100.0, 3))
        self.assertTrue(programme.one_contract_at_a_time)
        self.assertTrue(self.env.ref("nffcd_funding.doc_type_fra_licence").eligibility)
        self.assertTrue(self.env.ref("nffcd_funding.doc_type_project_bank").eligibility)

    def test_amount_and_tranche_limits(self):
        programme = self._programme(max_tranches=2)
        message = self._submit_error(self._contract(programme, amount=150000))
        self.assertIn("المشكلة", message)
        self.assertIn("الحل", message)
        self.assertIn("قيمة التمويل", message)
        self._submit_error(self._contract(programme, amount=2500000))
        three = self._contract(programme, tranche_ids=[
            Command.create({"date": self.today, "amount": 400000}),
            Command.create({"date": self.today, "amount": 300000}),
            Command.create({"date": self.today, "amount": 300000})])
        self.assertIn("عدد دفعات الصرف 3", self._submit_error(three))
        # The numbers come from the programme: raise the limit → accepted.
        programme.max_tranches = 3
        three.with_user(self.officer).action_submit()
        self.assertEqual(three.state, "pending")

    def test_one_contract_at_a_time(self):
        programme = self._programme()
        first = self._activate(self._contract(programme))
        self.assertIn(first.name, self._submit_error(self._contract(programme)))
        # Programme switched off → a second contract is allowed.
        other = self._programme(one_contract_at_a_time=False)
        second = self._contract(other)
        second.with_user(self.officer).action_submit()
        self.assertEqual(second.state, "pending")

    def test_eligibility_registration_and_documents(self):
        programme = self._programme()
        young = self.env["res.partner"].create({"name": "جمعية جديدة", "is_company": True})
        message = self._submit_error(self._contract(programme, partner_id=young.id))
        self.assertIn("تاريخ الإشهار", message)
        self.assertIn("تصريح الهيئة العامة للرقابة المالية", message)
        self.assertIn("حساب بنكي مستقل", message)
        young.nffcd_registration_date = self.today - timedelta(days=365)
        self.assertIn("أقل من 3 سنين", self._submit_error(self._contract(programme, partner_id=young.id)))
        self._make_eligible(young)
        expired = young.nffcd_document_ids.filtered(lambda d: d.type_id.has_expiry)
        expired.expiry_date = self.today - timedelta(days=1)
        self.assertIn("ناقص أو منتهي", self._submit_error(self._contract(programme, partner_id=young.id)))
        expired.expiry_date = self.today + timedelta(days=200)
        ok = self._contract(programme, partner_id=young.id)
        ok.with_user(self.officer).action_submit()
        self.assertEqual(ok.state, "pending")

    def test_old_contract_skips_rules(self):
        young = self.env["res.partner"].create({"name": "جمعية بدون برنامج", "is_company": True})
        contract = self._activate(test_funding.FundingCase._contract(self, partner_id=young.id))
        self.assertEqual(contract.state, "active")

    def test_next_tranche_needs_full_use(self):
        programme = self._programme(followup_form=False)
        contract = self._activate(self._contract(programme, date=self.today - timedelta(days=1), tranche_ids=[
            Command.create({"date": self.today, "amount": 500000}),
            Command.create({"date": self.today, "amount": 500000})]))

        def disburse_and_post():
            action = contract.with_user(self.manager).action_disburse()
            self.env["account.payment"].browse(action["res_id"]).with_user(self.manager).action_post()

        disburse_and_post()
        visit = contract.followup_visit_ids.with_user(self.officer)
        visit.line_ids.write({"answer": "yes"})
        visit.write({"rating": "4", "recommendation": "continue", "use_percent": 80})
        visit.action_done()
        with self.assertRaises(UserError) as error:
            contract.with_user(self.manager).action_disburse()
        self.assertIn("80", str(error.exception))
        self.assertIn("100", str(error.exception))
        visit.action_reopen()
        visit.write({"use_percent": 100})
        visit.action_done()
        disburse_and_post()
        self.assertEqual(len(contract.tranche_ids.filtered(lambda t: t.state == "paid")), 2)


@tagged("post_install", "-at_install", "nffcd_funding")
class TestGuaranteeCheques(test_funding.FundingCase):
    """P4a-2 step 5: one guarantee cheque per due date of each disbursed tranche; board + bounce."""

    def _programme(self, **values):
        return self.env["nffcd.funding.programme"].with_user(self.manager).create({
            "name": "برنامج شيكات", "one_contract_at_a_time": False, **values})

    def _disbursed(self, programme, start=None):
        """Active contract, due instalments invoiced, then the tranche disbursed (keeps the dates)."""
        start = start or self.today - timedelta(days=75)
        contract = self._activate(self.env["nffcd.funding.contract"].with_user(self.officer).create({
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 1000000,
            "programme_id": programme.id, "date": start}))
        contract._create_due_invoices(self.today)
        contract.tranche_ids.with_user(self.manager).action_disburse()
        return contract

    def test_cheques_follow_the_schedule(self):
        contract = self._disbursed(self._programme())
        cheques = contract.cheque_ids
        self.assertEqual(len(cheques), len(contract.line_ids))
        self.assertEqual(len(cheques), 24, "customer default: 24 monthly dates")
        self.assertEqual(set(cheques.mapped("state")), {"vault"})
        for cheque in cheques:
            self.assertEqual((cheque.date, cheque.amount), (cheque.line_id.date, cheque.line_id.installment))
        self.assertEqual(contract.cheque_count, 24)
        # count is never fixed: it is the number of due dates in the programme schedule
        other = self._programme(interest_count=12, principal_count=2)
        contract2 = self._disbursed(other)
        self.assertEqual(len(contract2.cheque_ids), len(contract2.line_ids))
        self.assertNotEqual(len(contract2.cheque_ids), 24)
        # programme switch off / old contracts: no cheques
        self.assertFalse(self._disbursed(self._programme(guarantee_cheques=False)).cheque_ids)
        old = self._activate(self._contract())
        old.tranche_ids.with_user(self.manager).action_disburse()
        self.assertFalse(old.cheque_ids)
        # disbursing again does not duplicate
        contract._nffcd_sync_cheques()
        self.assertEqual(len(contract.cheque_ids), 24)

    def test_board_moves_and_plain_messages(self):
        contract = self._disbursed(self._programme())
        future = contract.cheque_ids.filtered(lambda c: c.date > self.today)[:1]
        with self.assertRaisesRegex(UserError, "المشكلة"):
            future.with_user(self.officer).action_to_bank()
        due = contract.cheque_ids.filtered(lambda c: c.date <= self.today)[:1]
        self.assertTrue(due.is_due)
        self.assertIn(due, self.env["nffcd.funding.cheque"].search([("is_due", "=", True)]))
        with self.assertRaisesRegex(UserError, "المشكلة"):
            due.with_user(self.officer).action_collected()
        due.with_user(self.officer).write({"cheque_number": "123456", "bank_name": "بنك مصر"})
        due.with_user(self.officer).action_to_bank()
        due.with_user(self.officer).action_collected()
        self.assertEqual(due.state, "collected")
        with self.assertRaisesRegex(UserError, "المشكلة"):
            due.with_user(self.officer).action_to_vault()
        self.assertFalse(contract.line_ids.penalty_ids, "collecting a cheque charges nothing")

    def test_bounce_alert_and_late_fee(self):
        contract = self._disbursed(self._programme(late_fee_rate=2))
        cheque = contract.cheque_ids.filtered(lambda c: c.line_id.invoice_id).sorted("date")[:1]
        residual = cheque.line_id.invoice_id.amount_residual
        cheque.with_user(self.officer).action_to_bank()
        cheque.with_user(self.officer).action_bounced()
        self.assertEqual((cheque.state, cheque.bounce_count), ("bounced", 1))
        fee = cheque.line_id.penalty_ids
        self.assertEqual(len(fee), 1)
        self.assertAlmostEqual(fee.amount, contract._round(residual * 0.02), places=2)
        self.assertEqual(fee.invoice_id.state, "posted")
        alert = contract.activity_search(["nffcd_funding.activity_alert_bounced"])
        self.assertTrue(alert)
        self.assertIn(self.manager, alert.user_id)
        # bounced again within 30 days: alert stays, no second fee this month
        cheque.with_user(self.officer).action_to_bank()
        cheque.with_user(self.officer).action_bounced()
        self.assertEqual((cheque.bounce_count, len(cheque.line_id.penalty_ids)), (2, 1))
        # back to the bank and collected: the alert closes by itself
        cheque.with_user(self.officer).action_to_bank()
        self.assertFalse(contract.activity_search(["nffcd_funding.activity_alert_bounced"]))
        cheque.with_user(self.officer).action_collected()
        # programme switch off the immediate fee
        contract2 = self._disbursed(self._programme(bounce_late_fee=False))
        cheque2 = contract2.cheque_ids.filtered(lambda c: c.line_id.invoice_id)[:1]
        cheque2.with_user(self.officer).write({"state": "bank"})
        cheque2.with_user(self.officer).write({"state": "bounced"})  # board drag & drop
        self.assertFalse(cheque2.line_id.penalty_ids)
        self.assertTrue(contract2.activity_search(["nffcd_funding.activity_alert_bounced"]))

    def test_reschedule_replaces_vault_cheques(self):
        contract = self._disbursed(self._programme())
        kept = contract.cheque_ids.filtered(lambda c: c.date <= self.today)[:1]
        kept.with_user(self.officer).action_to_bank()
        resch = self.env["nffcd.funding.reschedule"].create({"contract_id": contract.id})
        resch.with_user(self.officer).action_submit()
        resch.with_user(self.manager).action_citadel_approve()
        self.assertEqual(resch.state, "done")
        self.assertTrue(kept.exists(), "cheques already at the bank stay")
        active = contract.cheque_ids.filtered(lambda c: c.state == "vault")
        self.assertTrue(active)
        self.assertFalse(active.line_id.filtered("rescheduled"))
        self.assertFalse(contract.line_ids.filtered(lambda l: not l.rescheduled) - contract.cheque_ids.line_id)


@tagged("post_install", "-at_install", "nffcd_funding")
class TestEarlyRepayment(test_funding.FundingCase):
    """P4a-2 step 6: one button → fee on remaining principal, future interest waived, ED approval."""

    _programme = TestGuaranteeCheques._programme
    _disbursed = TestGuaranteeCheques._disbursed

    def _executive(self):
        return self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "QA funding executive", "login": "qa.funding.exec.t", "company_id": self.company.id,
            "company_ids": [Command.set(self.company.ids)],
            "group_ids": [Command.set([self.env.ref("nffcd_funding.group_funding_executive").id])],
        })

    def test_early_repayment_flow(self):
        executive = self._executive()
        contract = self._disbursed(self._programme())
        overdue = sum(contract._invoices().mapped("amount_residual"))
        upcoming = contract.line_ids.filtered(lambda l: not l.invoice_id)
        principal, interest = sum(upcoming.mapped("principal")), sum(upcoming.mapped("interest"))
        self.assertTrue(principal and interest)
        action = contract.with_user(self.officer).action_early_repayment()
        early = self.env["nffcd.funding.early.repayment"].browse(action["res_id"])
        self.assertEqual(contract.with_user(self.officer).action_early_repayment()["res_id"], early.id, "one open card")
        self.assertEqual(early.fee_rate, 5.0)
        self.assertAlmostEqual(early.remaining_principal, principal)
        self.assertAlmostEqual(early.fee_amount, contract._round(principal * 0.05))
        self.assertAlmostEqual(early.waived_interest, interest)
        self.assertAlmostEqual(early.total_amount, principal + early.fee_amount + overdue)
        early.with_user(self.officer).action_submit()
        request = early.citadel_authority_request_id
        self.assertEqual(request.document_type, "funding_early")
        self.assertEqual(len(request.policy_id.step_ids), 2, "default: funding manager → executive director")
        early.with_user(self.manager).action_citadel_approve()
        self.assertEqual(early.state, "pending", "still waiting for the executive director")
        with self.assertRaises(UserError):
            early.with_user(self.officer).write({"date": self.today})
        early.with_user(executive).action_citadel_approve()
        self.assertEqual(early.state, "done")
        invoice = early.invoice_id
        self.assertEqual(invoice.state, "posted")
        self.assertAlmostEqual(invoice.amount_total, principal + early.fee_amount)
        self.assertTrue(all(upcoming.mapped("rescheduled")), "future instalments go to history")
        self.assertEqual(contract.line_ids.filtered(lambda l: not l.invoice_id), self.env["nffcd.funding.line"])
        self.assertEqual(early.line_id.invoice_id, invoice)
        self.assertFalse(contract.cheque_ids.filtered(lambda c: c.state == "vault" and c.line_id.rescheduled))
        self.assertAlmostEqual(early.applied_waived_interest, interest)
        # numbers stay frozen after approval
        self.assertAlmostEqual(early.remaining_principal, principal)
        # paying everything closes the contract
        self._pay(contract._invoices().filtered(lambda m: m.amount_residual > 0))
        contract._check_closed()
        self.assertEqual(contract.state, "closed")

    def test_programme_rate_and_plain_messages(self):
        contract = self._disbursed(self._programme(early_repayment_rate=3.0))
        early = self.env["nffcd.funding.early.repayment"].browse(
            contract.with_user(self.officer).action_early_repayment()["res_id"])
        self.assertEqual(early.fee_rate, 3.0)
        old = self._activate(self._contract())
        with self.assertRaisesRegex(UserError, "المشكلة"):
            old.with_user(self.officer).action_early_repayment()
