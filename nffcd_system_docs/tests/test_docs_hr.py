from odoo.tests import HttpCase, tagged

TOURS = {
    'nffcd_try_hr_job_request': '/odoo/action-hr_recruitment.action_hr_job/new',
    'nffcd_try_hr_probation': '/odoo/action-nffcd_hr.action_nffcd_hr_appraisal/new',
    'nffcd_try_hr_renewal': '/odoo/action-nffcd_hr.action_nffcd_hr_contract_renewal/new',
    'nffcd_try_hr_dashboard': '/odoo/action-nffcd_hr.action_nffcd_hr_dashboard',
    'nffcd_try_hr_custody': '/odoo/action-om_hr_asset.om_hr_asset_action/new',
}


@tagged('post_install', '-at_install')
class TestHrTryTours(HttpCase):
    """nffcd_hr S10–S14 «جرّبني» steps still point at real fields/buttons; nothing is saved."""

    def test_hr_tours(self):
        if not self.env['ir.module.module'].search_count([('name', '=', 'nffcd_hr'), ('state', '=', 'installed')]):
            self.skipTest('nffcd_hr not installed')
        admin = self.env.ref('base.user_admin')
        admin.write({'group_ids': [(4, self.env.ref(x).id) for x in (
            'hr.group_hr_manager', 'hr_recruitment.group_hr_recruitment_manager',
            'maintenance.group_equipment_manager')]})
        models = ['hr.job', 'nffcd.hr.appraisal', 'nffcd.hr.contract.renewal', 'maintenance.equipment',
                  'hr.asset.assignment']
        count = lambda: {m: self.env[m].sudo().with_context(active_test=False).search_count([]) for m in models}
        before = count()
        for tour, url in sorted(TOURS.items()):
            with self.subTest(tour=tour):
                self.start_tour(url, tour, login='admin', timeout=120)
        self.assertEqual(count(), before, 'a «جرّبني» tour saved data')
