from dateutil.relativedelta import relativedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from . import test_funding
from .test_funding_programme import TestGuaranteeCheques


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingProvision(test_funding.FundingCase):
    """P4a-2 step 7: automatic provision (judgment / 24 months late), settlement + write-off via Authority."""

    _programme = TestGuaranteeCheques._programme
    _disbursed = TestGuaranteeCheques._disbursed

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.env["account.journal"].search([("type", "=", "general"), ("company_id", "=", cls.company.id)]):
            cls.env["account.journal"].create({"name": "QA misc", "code": "QAMI", "type": "general",
                                               "company_id": cls.company.id})
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.committee = Users.create({
            "name": "QA funding committee", "login": "qa.funding.committee.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("nffcd_funding.group_funding_committee").id])],
        })
        cls.board = Users.create({
            "name": "QA funding board", "login": "qa.funding.board.t", "company_id": cls.company.id,
            "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("nffcd_funding.group_funding_board").id])],
        })

    def _judged(self, **programme_values):
        contract = self._disbursed(self._programme(**programme_values))
        contract.with_user(self.officer).judgment_date = self.today
        return contract

    def _card(self, contract, **values):
        action = contract.with_user(self.officer).action_bad_debt()
        card = self.env["nffcd.funding.bad.debt"].browse(action["res_id"])
        if values:
            card.with_user(self.officer).write(values)
        return card

    def test_overdue_provision_follows_collections(self):
        contract = self._disbursed(self._programme(min_registered_years=0), start=self.today - relativedelta(months=27))
        self.assertFalse(contract.provision_date)
        contract._nffcd_update_provision(self.today - relativedelta(months=12))
        self.assertFalse(contract.provision_date, "not 24 months late yet")
        contract._nffcd_update_provision(self.today)
        self.assertEqual(contract.provision_reason, "overdue")
        self.assertAlmostEqual(contract.provision_amount, 1000000, msg="100% of the principal still due")
        provision, expense, income = self.company._nffcd_funding_provision_accounts()
        move = contract.provision_move_ids
        self.assertEqual(move.state, "posted")
        self.assertAlmostEqual(sum(move.line_ids.filtered(lambda l: l.account_id == expense).mapped("debit")), 1000000)
        # a collection lowers the provision back to income («رد اضمحلال»)
        invoice = contract._invoices().filtered(lambda m: m.amount_residual and contract.all_line_ids.filtered(
            lambda l: l.invoice_id == m and l.principal))[:1]
        principal = contract.all_line_ids.filtered(lambda l: l.invoice_id == invoice).principal
        self._pay(invoice)
        contract._nffcd_update_provision(self.today)
        self.assertAlmostEqual(contract.provision_amount, 1000000 - principal)
        release = contract.provision_move_ids - move
        self.assertAlmostEqual(sum(release.line_ids.filtered(lambda l: l.account_id == income).mapped("credit")), principal)

    def test_judgment_provision_uses_programme_rate(self):
        contract = self._judged(provision_rate=50.0)
        self.assertEqual(contract.provision_reason, "judgment")
        self.assertTrue(contract.debt_principal)
        self.assertAlmostEqual(contract.provision_amount, contract._round(contract.debt_principal * 0.5))
        # old contracts (no programme copy) are never touched
        old = self._activate(self._contract())
        old.with_user(self.officer).judgment_date = self.today
        self.assertFalse(old.provision_date)
        self.assertFalse(old.provision_amount)

    def test_write_off_needs_committee_then_board(self):
        contract = self._judged()
        debt = contract._nffcd_debt_total()
        card = self._card(contract, kind="writeoff")
        self.assertAlmostEqual(card.debt_total, debt)
        self.assertAlmostEqual(card.from_provision, contract.provision_amount)
        card.with_user(self.officer).action_submit()
        request = card.citadel_authority_request_id
        self.assertEqual(request.document_type, "funding_writeoff")
        self.assertEqual(len(request.policy_id.step_ids), 3, "manager → higher committee → board")
        card.with_user(self.manager).action_citadel_approve()
        card.with_user(self.committee).action_citadel_approve()
        self.assertEqual(card.state, "pending", "still waiting for the board")
        card.with_user(self.board).action_citadel_approve()
        self.assertEqual(card.state, "done")
        self.assertEqual(contract.state, "closed")
        self.assertEqual(card.move_id.state, "posted")
        self.assertFalse(contract._nffcd_debt_total())
        self.assertFalse(contract.provision_amount)
        self.assertAlmostEqual(card.loss_amount, debt, msg="frozen after approval")

    def test_settlement_by_committee(self):
        contract = self._judged()
        card = self._card(contract, kind="settlement", settled_amount=contract._nffcd_debt_total() + 1)
        with self.assertRaisesRegex(UserError, "المشكلة"):
            card.with_user(self.officer).action_submit()
        card.with_user(self.officer).settled_amount = 100000
        card.with_user(self.officer).action_submit()
        self.assertEqual(len(card.citadel_authority_request_id.policy_id.step_ids), 2)
        card.with_user(self.manager).action_citadel_approve()
        card.with_user(self.committee).action_citadel_approve()
        self.assertEqual(card.state, "done")
        self.assertEqual(card.invoice_id.state, "posted")
        self.assertAlmostEqual(contract._nffcd_debt_total(), 100000, msg="only the settled amount stays owed")
        self.assertFalse(contract.provision_amount, "what is left of the provision is released")
        self._pay(card.invoice_id)
        contract._check_closed()
        self.assertEqual(contract.state, "closed")

    def test_no_provision_plain_message(self):
        contract = self._disbursed(self._programme())
        card = self.env["nffcd.funding.bad.debt"].create({"contract_id": contract.id, "kind": "writeoff"})
        with self.assertRaisesRegex(UserError, "المشكلة: الدين لسه مالوش مخصص"):
            card.with_user(self.officer).action_submit()
