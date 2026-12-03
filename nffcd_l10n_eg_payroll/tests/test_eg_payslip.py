from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestEgPayslip(TransactionCase):

    def test_insurance_and_tax(self):
        struct = self.env.ref('nffcd_l10n_eg_payroll.structure_eg_monthly', raise_if_not_found=False) or \
            self.env['hr.payroll.structure'].search([('code', '=', 'NFFCD_EG_MONTHLY')], limit=1)
        emp = self.env['hr.employee'].create({'name': 'EG payroll test'})
        version = emp.version_id
        version.write({'wage': 10000, 'struct_id': struct.id,
                       'contract_date_start': '2026-01-01', 'date_version': '2026-01-01'})
        component = self.env['hr.salary.component'].search([('code', '=', 'EG_INSURANCE_WAGE')], limit=1)
        self.env['hr.version.salary.component'].create(
            {'version_id': version.id, 'component_id': component.id, 'amount': 8000})
        slip = self.env['hr.payslip'].create({
            'employee_id': emp.id, 'version_id': version.id, 'struct_id': struct.id,
            'date_from': '2026-11-01', 'date_to': '2026-11-30'})
        slip.compute_sheet()
        totals = {line.code: line.total for line in slip.line_ids}
        self.assertAlmostEqual(totals['EGSSEMP'], -880.0, places=2)
        self.assertAlmostEqual(totals['EGSSCOMP'], 1500.0, places=2)
        self.assertAlmostEqual(totals['EGTAXBASE'], 89440.0, places=2)
        self.assertAlmostEqual(totals['NET'], 8483.5, places=2)
