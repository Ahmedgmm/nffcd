from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from . import test_funding
from ..models.funding_chart import SECTOR_CHART


@tagged("post_install", "-at_install", "nffcd_funding")
class TestFundingChart(test_funding.FundingCase):
    """P4a-2 Phase B step 5: sector 7-digit chart mapped onto the clean chart (prefixes 1–5)."""

    def _lines(self):
        Chart = self.env["nffcd.funding.chart.line"].with_company(self.company)
        Chart._nffcd_seed_chart()
        return Chart.search([])

    def test_every_sector_account_has_a_clean_home(self):
        lines = self._lines()
        self.assertEqual(len(lines), len(SECTOR_CHART))
        self.assertFalse(self.env["nffcd.funding.chart.line"].with_company(self.company)._nffcd_missing())
        for line in lines:
            code = line.account_id.with_company(self.company).code
            self.assertTrue(code, line.code)
            # clean chart only: same first digit (1–5) except contra provisions/depreciation (23…) shown
            # under the asset they reduce; never the raw 7-digit sector code
            if not line.code.startswith("23"):
                self.assertEqual(code[0], line.code[0], line.code)
            self.assertNotEqual(code, line.code)

    def test_funding_settings_rows_follow_company_settings(self):
        lines = {line.code: line for line in self._lines()}
        loans, interest, penalty = self.company._nffcd_funding_accounts()
        self.assertEqual(lines["1141001"].account_id, loans)
        self.assertEqual(lines["4111000"].account_id, interest)
        self.assertEqual(lines["4112000"].account_id, penalty)
        self.assertEqual(lines["2321000"].account_id, self.company.nffcd_funding_provision_account_id)
        self.assertEqual(lines["3310000"].account_id.with_company(self.company).code, "308")
        self.assertEqual(lines["5113000"].account_id, self.company._nffcd_funding_grant_account())
        for code, clean in (("4113000", "457005"), ("2124000", "2155"), ("5151000", "5333"), ("3210000", "311")):
            self.assertEqual(lines[code].account_id.with_company(self.company).code, clean)
        # changing the row (account manager) changes the company setting used by the funding entries
        other = lines["4116000"].account_id
        lines["4112000"].with_user(self.manager).account_id = other
        self.assertEqual(self.company.nffcd_funding_penalty_account_id, other)

    def test_seed_keeps_manual_changes_and_officer_cannot_edit(self):
        line = self._lines().filtered(lambda l: l.code == "5152000")
        other = self.company._nffcd_funding_accounts()[1]
        line.with_user(self.manager).account_id = other
        self._lines()
        self.assertEqual(line.account_id, other)
        self.assertFalse(line.with_user(self.officer).can_edit)
        with self.assertRaises((AccessError, UserError)):
            line.with_user(self.officer).account_id = self.company._nffcd_funding_accounts()[0]
