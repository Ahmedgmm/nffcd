from datetime import date, timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.nffcd_funding.models.funding_alert import ALERT_TYPES
from odoo.addons.nffcd_funding.models.funding_contract import annuity_schedule


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingSchedule(TransactionCase):
    """Pure maths: annuity in arrears, r = 0, rounding absorbed by the last line."""

    def r(self, value):
        return round(value + 0.0, 2)

    def test_annuity_monthly(self):
        installment, lines = annuity_schedule(120000, 12, "monthly", 12, date(2027, 1, 31), self.r)
        # P·r / (1 − (1+r)^−n) with r = 1 % → 10,661.85
        self.assertAlmostEqual(installment, 10661.85, places=2)
        self.assertEqual(len(lines), 12)
        self.assertAlmostEqual(lines[0]["interest"], 1200.00, places=2)
        self.assertAlmostEqual(lines[0]["principal"], 9461.85, places=2)
        self.assertAlmostEqual(sum(line["principal"] for line in lines), 120000.0, places=2)
        self.assertEqual(lines[-1]["closing_balance"], 0.0)
        for line in lines[:-1]:
            self.assertAlmostEqual(line["installment"], installment, places=2)
        # Month-end dates stay sensible (31 Jan → 28 Feb → 31 Mar handled by relativedelta).
        self.assertEqual(lines[1]["date"], date(2027, 2, 28))
        self.assertEqual(lines[11]["date"], date(2027, 12, 31))

    def test_zero_rate_rounding(self):
        installment, lines = annuity_schedule(1000, 0, "monthly", 3, date(2027, 1, 1), self.r)
        self.assertEqual(installment, 333.33)
        self.assertEqual([line["principal"] for line in lines], [333.33, 333.33, 333.34])
        self.assertTrue(all(line["interest"] == 0 for line in lines))
        self.assertEqual(lines[-1]["closing_balance"], 0.0)

    def test_quarterly_and_last_line_absorbs(self):
        installment, lines = annuity_schedule(100000, 10, "quarterly", 7, date(2027, 3, 31), self.r)
        self.assertEqual(lines[1]["date"], date(2027, 6, 30))
        self.assertAlmostEqual(sum(line["principal"] for line in lines), 100000.0, places=2)
        self.assertEqual(lines[-1]["closing_balance"], 0.0)
        self.assertLessEqual(abs(lines[-1]["installment"] - installment), 0.05)
        for line in lines:
            self.assertAlmostEqual(line["interest"], round(line["opening_balance"] * 0.025, 2), places=2)

    def test_invalid_input(self):
        with self.assertRaises(UserError):
            annuity_schedule(1000, 5, "monthly", 0, date(2027, 1, 1), self.r)
        with self.assertRaises(UserError):
            annuity_schedule(0, 5, "monthly", 3, date(2027, 1, 1), self.r)


class FundingCase(TransactionCase):
    """Shared setup: one company with sale + bank journals, an officer and a manager."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        sale = cls.env["account.journal"].search([("type", "=", "sale")])
        bank = cls.env["account.journal"].search([("type", "=", "bank")])
        cls.company = (sale.company_id & bank.company_id).sorted("id")[:1]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids, tracking_disable=True))
        # Isolate from live approval policies of the clone (payments / invoices).
        cls.env["citadel.authority.policy"].search([("company_id", "=", cls.company.id)]).active = False
        groups_user = cls.env.ref("nffcd_funding.group_funding_user")
        groups_manager = cls.env.ref("nffcd_funding.group_funding_manager")
        account_manager = cls.env.ref("account.group_account_manager")
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.officer = Users.create({
            "name": "QA funding officer", "login": "qa.funding.officer.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)], "group_ids": [Command.set([groups_user.id])],
        })
        cls.manager = Users.create({
            "name": "QA funding manager", "login": "qa.funding.manager.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([groups_manager.id, account_manager.id])],
        })
        cls.association = cls.env["res.partner"].create({"name": "جمعية اختبار التمويل", "is_company": True})
        cls._make_eligible(cls.association)
        cls.today = fields.Date.context_today(cls.env["nffcd.funding.contract"])

    @classmethod
    def _make_eligible(cls, partner):
        """Programme eligibility: registered 5 years ago + every eligibility document."""
        partner.nffcd_registration_date = fields.Date.today() - timedelta(days=5 * 366)
        for doc_type in cls.env["nffcd.funding.document.type"].search([("eligibility", "=", True)]):
            cls.env["nffcd.funding.document"].create({"partner_id": partner.id, "type_id": doc_type.id})

    def _contract(self, **values):
        vals = {
            "partner_id": self.association.id, "company_id": self.company.id, "amount": 12000,
            "rate": 12, "installment_count": 4, "date": self.today - timedelta(days=200),
            "first_date": self.today - timedelta(days=120), "penalty_type": "daily_rate",
            "penalty_rate": 12, "grace_days": 15,
        }
        vals.update(values)
        return self.env["nffcd.funding.contract"].with_user(self.officer).create(vals)

    def _activate(self, contract):
        contract.with_user(self.officer).action_submit()
        self.assertEqual(contract.state, "pending")
        contract.with_user(self.manager).action_citadel_approve()
        self.assertEqual(contract.state, "active")
        return contract

    def _pay(self, invoices, amount=None):
        wizard = self.env["account.payment.register"].with_user(self.manager).with_context(
            active_model="account.move", active_ids=invoices.ids).create({"amount": amount} if amount else {})
        return wizard._create_payments()


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingFlow(FundingCase):

    def test_contract_flow(self):
        contract = self._contract()
        self.assertTrue(contract.name.startswith("FND/"))
        self.assertTrue(self.association.nffcd_is_association)
        contract.with_user(self.officer).action_compute_schedule()
        self.assertEqual(len(contract.line_ids), 4)
        self.assertAlmostEqual(sum(contract.line_ids.mapped("principal")), 12000, places=2)
        # Submit: one tranche = contract amount is created, default policy = «مدير التمويل».
        contract.with_user(self.officer).action_submit()
        self.assertEqual(len(contract.tranche_ids), 1)
        self.assertEqual(contract.tranche_ids.amount, 12000)
        request = contract.citadel_authority_request_id
        self.assertEqual(request.document_type, "funding_contract")
        self.assertIn(self.manager, request.sudo().step_ids.eligible_user_ids)
        self.assertNotIn(self.officer, request.sudo().step_ids.eligible_user_ids)
        with self.assertRaises(UserError):
            contract.with_user(self.officer).write({"amount": 15000})
        contract.with_user(self.manager).action_citadel_approve()
        self.assertEqual(contract.state, "active")

        # Disburse: draft outbound payment to the loans account, posted by the accountant.
        action = contract.with_user(self.officer).action_disburse()
        payment = self.env["account.payment"].browse(action["res_id"])
        loans, interest, penalty_account = self.company._nffcd_funding_accounts()
        self.assertEqual(loans.code, "113001")
        self.assertEqual(payment.payment_type, "outbound")
        self.assertEqual(payment.destination_account_id, loans)
        self.assertEqual(contract.tranche_ids.state, "waiting")
        payment.with_user(self.manager).action_post()
        self.assertEqual(contract.tranche_ids.state, "paid")
        loan_line = payment.move_id.line_ids.filtered(lambda l: l.account_id == loans)
        self.assertEqual(loan_line.debit, 12000)
        self.assertEqual(contract.disbursed_amount, 12000)

        # Cron: lines due by today are invoiced (first two: 120 and 90 days ago... monthly → 4 lines).
        self.env["nffcd.funding.contract"]._cron_nffcd_funding_daily()
        due = contract.line_ids.filtered(lambda l: l.date <= self.today)
        self.assertTrue(due)
        self.assertEqual(due.invoice_id.mapped("state"), ["posted"] * len(due))
        first = contract.line_ids[0]
        inv_lines = first.invoice_id.invoice_line_ids
        self.assertEqual(inv_lines.filtered(lambda l: l.account_id == loans).price_subtotal, first.principal)
        self.assertEqual(inv_lines.filtered(lambda l: l.account_id == interest).price_subtotal, first.interest)
        self.assertFalse(inv_lines.tax_ids)
        # Running twice never duplicates invoices.
        self.env["nffcd.funding.contract"]._cron_nffcd_funding_daily()
        self.assertEqual(len(first.invoice_id), 1)
        self.assertEqual(len(self.env["account.move"].search([("invoice_origin", "=", contract.name),
                                                               ("ref", "=", first.invoice_id.ref)])), 1)

        # Payment of the first instalment → line paid.
        self._pay(first.invoice_id)
        self.assertEqual(first.state, "paid")
        self.assertIn(first.invoice_id, contract._invoices())
        contract.invalidate_recordset(["payment_count"])
        self.assertEqual(contract.payment_count, 2, "disbursement + collection")

    def test_followup_gate(self):
        """Paid tranche → auto follow-up visit; next tranche blocked until «دفعة جديدة»; «إيقاف» stops."""
        contract = self._contract()
        contract.with_user(self.officer).write({"tranche_ids": [
            Command.create({"date": self.today - timedelta(days=200), "amount": 4000}),
            Command.create({"date": self.today - timedelta(days=190), "amount": 4000}),
            Command.create({"date": self.today - timedelta(days=180), "amount": 4000}),
        ]})
        self._activate(contract)
        self.assertEqual(contract.followup_state, "none")

        def disburse_and_post():
            action = contract.with_user(self.officer).action_disburse()
            self.env["account.payment"].browse(action["res_id"]).with_user(self.manager).action_post()

        disburse_and_post()
        visit = contract.followup_visit_ids
        self.assertEqual(len(visit), 1)
        self.assertEqual((visit.visit_type, visit.visitor_id, visit.partner_id), ("followup", self.officer, self.association))
        self.assertTrue(visit.activity_ids.filtered(lambda a: a.user_id == self.officer))
        self.assertEqual(contract.followup_state, "pending")
        with self.assertRaises(UserError):
            contract.with_user(self.officer).action_disburse()

        # Finish the visit: recommendation is required.
        officer_visit = visit.with_user(self.officer)
        officer_visit.line_ids.write({"answer": "yes"})
        officer_visit.write({"rating": "4"})
        with self.assertRaises(UserError):
            officer_visit.action_done()
        officer_visit.write({"recommendation": "continue"})
        officer_visit.action_done()
        self.assertEqual(contract.followup_state, "ok")
        disburse_and_post()
        self.assertEqual(len(contract.followup_visit_ids), 2)
        self.assertEqual(contract.followup_state, "pending")
        with self.assertRaises(UserError):
            visit.with_user(self.officer).action_reopen()  # a later tranche was paid

        # «إيقاف» stops disbursement until a new visit says «دفعة جديدة».
        second = contract._latest_followup().with_user(self.officer)
        second.line_ids.write({"answer": "no"})
        second.write({"rating": "1", "recommendation": "stop"})
        second.action_done()
        self.assertEqual(contract.followup_state, "stopped")
        with self.assertRaises(UserError):
            contract.with_user(self.officer).action_disburse()
        action = contract.with_user(self.officer).action_followup_visit()
        third = self.env["nffcd.funding.visit"].with_user(self.officer).browse(action["res_id"])
        self.assertEqual(third.visit_type, "followup")
        self.assertEqual(contract.followup_state, "pending")
        third.line_ids.write({"answer": "yes"})
        third.write({"rating": "3", "recommendation": "continue"})
        third.action_done()
        disburse_and_post()
        self.assertEqual(contract.disbursed_amount, 12000)

    def _alerts(self, record, kind):
        return record.activity_search([ALERT_TYPES[kind]])

    def test_alerts_late_line_and_document(self):
        """Daily cron: one alert per kind for the officer, never duplicated, closed when the cause is gone."""
        contract = self._activate(self._contract())
        Contract = self.env["nffcd.funding.contract"]
        Contract._cron_nffcd_funding_daily()
        Contract._cron_nffcd_funding_daily()
        late = self._alerts(contract, "late_line")
        self.assertEqual(len(late), 1)
        self.assertEqual(late.user_id, self.officer)
        self.assertIn("قسط متأخر", late.summary)
        self.assertEqual(len(self._alerts(contract, "document")), 1, "association has no documents")
        # 120 days late ≥ 60 → «متعثر»: one alert per «مدير التمويل», not for the officer.
        self.assertTrue(contract.nffcd_is_defaulted)
        defaulted = self._alerts(contract, "defaulted")
        self.assertIn(self.manager, defaulted.user_id)
        self.assertNotIn(self.officer, defaulted.user_id)
        self.assertEqual(len(defaulted), len(defaulted.user_id), "no duplicate per manager")
        self.assertIn(contract, Contract.search([("nffcd_has_alert", "=", True)]))
        action = Contract.action_open_alerts()
        self.assertIn(late, self.env["mail.activity"].search(action["domain"]))
        # Pay what is due → the late alert closes by itself on the next run (no duplicate notes).
        self._pay(contract._invoices().filtered(lambda m: m.amount_residual > 0))
        Contract._cron_nffcd_funding_daily()
        self.assertFalse(self._alerts(contract, "late_line"))
        self.assertFalse(self._alerts(contract, "defaulted"))
        # Contract no longer active → every alert is closed.
        if contract.state == "active":
            contract.with_context(nffcd_funding_internal=True).state = "closed"
            Contract._cron_nffcd_funding_daily()
        self.assertFalse(contract.activity_search(list(ALERT_TYPES.values())))
        self.assertNotIn(contract, Contract.search([("nffcd_has_alert", "=", True)]))

    def test_alerts_late_visit_and_breach(self):
        """Late follow-up visit → alert; «إيقاف» → «مخالفة تنفيذ» until a new visit says «دفعة جديدة»."""
        contract = self._activate(self._contract(first_date=self.today + timedelta(days=30)))
        Visit = self.env["nffcd.funding.visit"].with_user(self.officer)
        visit = Visit.create({"visit_type": "followup", "contract_id": contract.id,
                              "visitor_id": self.officer.id, "date": self.today - timedelta(days=3)})
        contract._nffcd_refresh_alerts()
        self.assertFalse(self._alerts(contract, "late_line"))
        self.assertEqual(len(self._alerts(contract, "late_visit")), 1)
        visit.line_ids.write({"answer": "no"})
        visit.write({"rating": "1", "recommendation": "stop"})
        visit.action_done()
        self.assertFalse(self._alerts(contract, "late_visit"))
        breach = self._alerts(contract, "breach")
        self.assertEqual(len(breach), 1)
        self.assertEqual(breach.user_id, self.officer)
        self.env["nffcd.funding.contract"]._cron_nffcd_funding_daily()
        self.assertEqual(len(self._alerts(contract, "breach")), 1, "no duplicate on the next run")
        again = Visit.create({"visit_type": "followup", "contract_id": contract.id, "visitor_id": self.officer.id})
        again.line_ids.write({"answer": "yes"})
        again.write({"rating": "4", "recommendation": "continue"})
        again.action_done()
        self.assertFalse(self._alerts(contract, "breach"))

    def test_penalty_daily_rate(self):
        contract = self._activate(self._contract())
        contract._create_due_invoices(self.today)
        first = contract.line_ids[0]
        residual = first.invoice_id.amount_residual
        # Within grace → nothing.
        self.assertFalse(first._create_penalties(first.date + timedelta(days=15)))
        day20 = first.date + timedelta(days=20)
        penalty = first._create_penalties(day20)
        self.assertEqual(len(penalty), 1)
        self.assertEqual(penalty.days, 20)
        self.assertAlmostEqual(penalty.amount, round(residual * 0.12 * 20 / 365, 2), places=2)
        self.assertEqual(penalty.invoice_id.state, "posted")
        _l, _i, penalty_account = self.company._nffcd_funding_accounts()
        self.assertEqual(penalty.invoice_id.invoice_line_ids.account_id, penalty_account)
        # Next one only after 30 more days, counted from the last penalty.
        self.assertFalse(first._create_penalties(day20 + timedelta(days=29)))
        second = first._create_penalties(day20 + timedelta(days=30))
        self.assertEqual(second.date_from, day20)
        self.assertEqual(second.days, 30)
        # Paid → no more penalty.
        self._pay(first.invoice_id)
        self.assertFalse(first._create_penalties(day20 + timedelta(days=90)))

    def test_penalty_once_types(self):
        contract = self._activate(self._contract(penalty_type="percent_once", penalty_rate=2))
        contract._create_due_invoices(self.today)
        line = contract.line_ids[0]
        p1 = line._create_penalties(line.date + timedelta(days=16))
        self.assertAlmostEqual(p1.amount, round(line.invoice_id.amount_residual * 0.02, 2), places=2)
        self.assertFalse(line._create_penalties(line.date + timedelta(days=100)))

        fixed = self._activate(self._contract(penalty_type="fixed_once", penalty_amount=250, grace_days=0))
        fixed._create_due_invoices(self.today)
        line2 = fixed.line_ids[0]
        self.assertEqual(line2._create_penalties(line2.date + timedelta(days=1)).amount, 250)
        self.assertFalse(line2._create_penalties(line2.date + timedelta(days=60)))

    def test_reschedule_with_overdue(self):
        contract = self._activate(self._contract(installment_count=6, first_date=self.today - timedelta(days=40)))
        contract._create_due_invoices(self.today)
        invoiced = contract.line_ids.filtered("invoice_id")
        self.assertEqual(len(invoiced), 2)
        # Pay the first, leave the second overdue.
        self._pay(invoiced[0].invoice_id)
        overdue_line = invoiced[1]
        overdue = overdue_line.invoice_id.amount_residual
        upcoming = contract.line_ids - invoiced
        remaining = sum(upcoming.mapped("principal"))

        action = contract.with_user(self.officer).action_reschedule()
        resch = self.env["nffcd.funding.reschedule"].browse(action["res_id"])
        self.assertEqual(resch.rate, 12)
        self.assertEqual(resch.installment_count, 4)
        self.assertAlmostEqual(resch.remaining_principal, remaining, places=2)
        self.assertAlmostEqual(resch.overdue_amount, overdue, places=2)
        self.assertAlmostEqual(resch.new_principal, remaining + overdue, places=2)
        self.assertIn("o_nffcd_funding_preview", str(resch.preview_html))
        resch.with_user(self.officer).write({"rate": 8, "installment_count": 5,
                                              "first_date": self.today + timedelta(days=30)})
        resch.with_user(self.officer).action_submit()
        self.assertEqual(resch.citadel_authority_request_id.document_type, "funding_reschedule")
        resch.with_user(self.manager).action_citadel_approve()
        self.assertEqual(resch.state, "done")

        self.assertEqual(contract.schedule_version, 2)
        self.assertEqual(contract.rate, 8)
        new_lines = contract.line_ids.filtered(lambda l: l.version == 2)
        self.assertEqual(len(new_lines), 5)
        self.assertAlmostEqual(sum(new_lines.mapped("principal")), remaining + overdue, places=2)
        self.assertEqual(new_lines[-1].closing_balance, 0)
        self.assertEqual(new_lines[0].number, 7)
        # History kept: old unbilled lines and the folded overdue line.
        self.assertEqual(set(contract.history_line_ids.ids), set((upcoming | overdue_line).ids))
        self.assertEqual(overdue_line.state, "rescheduled")
        # The folded invoice is closed by a credit note to the loans account.
        self.assertEqual(overdue_line.invoice_id.amount_residual, 0)
        loans = self.company._nffcd_funding_accounts()[0]
        refund = self.env["account.move"].search([("reversed_entry_id", "=", overdue_line.invoice_id.id)])
        self.assertEqual(refund.move_type, "out_refund")
        self.assertEqual(refund.invoice_line_ids.account_id, loans)
        self.assertEqual(resch.new_principal, resch.applied_principal)
        # Paid first line is kept in the current schedule.
        self.assertIn(invoiced[0], contract.line_ids)

    def test_reschedule_without_overdue_and_rejection(self):
        contract = self._activate(self._contract(installment_count=6, first_date=self.today - timedelta(days=40)))
        contract._create_due_invoices(self.today)
        resch = self.env["nffcd.funding.reschedule"].create({"contract_id": contract.id, "include_overdue": False})
        upcoming = resch._upcoming_lines()
        self.assertAlmostEqual(resch.new_principal, sum(upcoming.mapped("principal")), places=2)
        resch.action_submit()
        resch.citadel_authority_request_id.with_user(self.manager)._citadel_reject("اختبار")
        self.assertEqual(resch.state, "pending")
        resch.action_back_to_draft()
        self.assertEqual(resch.state, "draft")
        resch.action_submit()
        resch.with_user(self.manager).action_citadel_approve()
        overdue_lines = contract.line_ids.filtered(lambda l: l.version == 1)
        self.assertEqual(len(overdue_lines), 2, "overdue invoices stay due when not folded")
        self.assertTrue(all(line.invoice_id.amount_residual > 0 for line in overdue_lines))

    def test_close_when_all_paid(self):
        contract = self._activate(self._contract(installment_count=2, first_date=self.today - timedelta(days=40)))
        contract._create_due_invoices(self.today)
        self._pay(contract.line_ids.invoice_id)
        contract._check_closed()
        self.assertEqual(contract.state, "closed")

    def test_closing_review_eligibility(self):
        """Closed contract → closing review for the officer → eligibility on profile + history score."""
        contract = self._activate(self._contract(installment_count=2, first_date=self.today - timedelta(days=40)))
        contract._create_due_invoices(self.today)
        self._pay(contract.line_ids.invoice_id)
        contract._check_closed()
        review = contract.closing_visit_ids
        self.assertEqual(len(review), 1)
        self.assertEqual((review.visit_type, review.visitor_id), ("closing", self.officer))
        self.assertFalse(contract.followup_visit_ids)
        self.assertEqual(set(review.line_ids.item_id.mapped("kind")), {"closing"})
        self.assertTrue(review.activity_ids.filtered(lambda a: a.user_id == self.officer))
        self.assertEqual(contract.closing_state, "pending")
        self.assertEqual(self.association.nffcd_funding_eligibility, "pending")
        contract._check_closed()
        self.assertEqual(len(contract.closing_visit_ids), 1)

        officer_review = review.with_user(self.officer)
        officer_review.line_ids.write({"answer": "yes"})
        with self.assertRaisesRegex(UserError, "نتيجة المراجعة"):
            officer_review.action_done()
        officer_review.write({"eligibility": "not_eligible", "notes": "<p>تأخير كتير</p>"})
        officer_review.action_done()
        self.assertEqual(contract.closing_state, "not_eligible")
        self.association.invalidate_recordset()
        self.assertEqual(self.association.nffcd_funding_eligibility, "not_eligible")
        Request = self.env["nffcd.funding.request"].with_user(self.officer)
        new = Request.create({"partner_id": self.association.id, "amount": 1000, "purpose": "x"})
        self.assertEqual((new.history_score, new.partner_eligibility), ("1", "not_eligible"))

        officer_review.action_reopen()
        officer_review.write({"eligibility": "eligible"})
        officer_review.action_done()
        self.association.invalidate_recordset()
        self.assertEqual(self.association.nffcd_funding_eligibility, "eligible")
        new = Request.create({"partner_id": self.association.id, "amount": 1000, "purpose": "y"})
        self.assertEqual(new.history_score, "5")
        action = contract.with_user(self.officer).action_closing_review()
        self.assertEqual(action["res_id"], review.id)

    def test_tranches_must_match_amount(self):
        contract = self._contract()
        contract.tranche_ids = [Command.create({"date": self.today, "amount": 5000})]
        with self.assertRaises(UserError):
            contract.with_user(self.officer).action_submit()
        contract.tranche_ids = [Command.create({"date": self.today, "amount": 7000})]
        contract.with_user(self.officer).action_submit()
        self.assertEqual(contract.state, "pending")

    def test_views_and_menu(self):
        for xmlid in ("view_funding_contract_form", "view_funding_reschedule_form", "view_funding_line_list"):
            view = self.env.ref("nffcd_funding.%s" % xmlid)
            self.env[view.model].get_views([(view.id, view.type)])
        menu = self.env.ref("nffcd_funding.menu_funding_root")
        self.assertEqual(menu.with_context(lang="ar_001").name, "تمويل الجمعيات")
        self.assertIn(menu, self.env["ir.ui.menu"].with_user(self.officer)._visible_menu_ids() and
                      self.env["ir.ui.menu"].browse(self.env["ir.ui.menu"].with_user(self.officer)._visible_menu_ids()))
