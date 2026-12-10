from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestTryTours(HttpCase):
    """Every «جرّبني» tour step still points at a real field/button (Odoo plays the steps in auto mode).
    The URL is the same `url` the tour definition (static/src/js/tours/accounting_tours.js) opens."""

    def _run(self, tour, url, module='account'):
        if not self.env['ir.module.module'].search_count([('name', '=', module), ('state', '=', 'installed')]):
            self.skipTest('%s not installed' % module)
        self.start_tour(url, tour, login='admin', timeout=120)

    def test_customer_invoice(self):
        self._run('nffcd_try_customer_invoice', '/odoo/action-account.action_move_out_invoice_type/new')

    def test_vendor_bill(self):
        self._run('nffcd_try_vendor_bill', '/odoo/action-account.action_move_in_invoice_type/new')

    def test_payment(self):
        self._run('nffcd_try_payment', '/odoo/action-account.action_account_payments/new')

    def test_bank(self):
        self._run('nffcd_try_bank', '/odoo/action-account.open_account_journal_dashboard_kanban')

    def test_reports(self):
        self._run('nffcd_try_reports', '/odoo/action-eh_account_dynamic_reports.action_open_trial_balance_viewer',
                  module='eh_account_dynamic_reports')


    def test_player_bubble(self):
        """The «جرّبني» link opens the bubble; «التالي» moves on; the screen is locked; ✕ ends; nothing is saved."""
        if not self.env['ir.module.module'].search_count([('name', '=', 'account'), ('state', '=', 'installed')]):
            self.skipTest('account not installed')
        moves = self.env['account.move'].search_count([])
        code = """(async () => {
            const wait = async (fn, what) => {
                for (let i = 0; i < 100; i++) {
                    const v = fn();
                    if (v) { return v; }
                    await new Promise(r => setTimeout(r, 100));
                }
                throw new Error('timeout: ' + what);
            };
            await wait(() => document.querySelector("div[name='partner_id']"), 'invoice form');
            const player = odoo.loader.modules.get('@nffcd_system_docs/js/try_tour');
            player.startTryTour('nffcd_try_customer_invoice', { here: true });
            const count = () => document.querySelector('.nffcd_try_count')?.textContent;
            await wait(() => count() === '1 / 8' && document.querySelector('.nffcd_try_hole').style.display === 'block', 'step 1');
            if (!document.querySelector('.nffcd_try_shield')) { throw new Error('screen not locked'); }
            document.querySelector('.nffcd_try_next').click();
            await wait(() => count() === '2 / 8' && document.querySelector('.nffcd_try_text').textContent.includes('العميل'), 'step 2');
            document.querySelector('.nffcd_try_prev').click();
            await wait(() => count() === '1 / 8', 'back to step 1');
            document.querySelector('.nffcd_try_close').click();
            await wait(() => !document.querySelector('.nffcd_try_bubble') && !document.querySelector('.nffcd_try_shield'), 'closed');
            if (sessionStorage.getItem('nffcd_try_tour')) { throw new Error('state left behind'); }
            console.log('test successful');
        })().catch(e => console.error(e.message));"""
        self.browser_js('/odoo/action-account.action_move_out_invoice_type/new', code, login='admin', timeout=60)
        self.assertEqual(self.env['account.move'].search_count([]), moves)


    def test_guide_link_opens_tour_screen(self):
        """Clicking «▶ جرّبني» in the real guide article opens the tour's own screen (not the article)."""
        code = """(async () => {
            const wait = async (fn, what) => {
                for (let i = 0; i < 100; i++) {
                    const v = fn();
                    if (v) { return v; }
                    await new Promise(r => setTimeout(r, 100));
                }
                throw new Error('timeout: ' + what);
            };
            const player = odoo.loader.modules.get('@nffcd_system_docs/js/try_tour');
            let went = null;
            player.nav.go = (url) => { went = url; };
            const link = await wait(() => document.querySelector('a.nffcd_try'), 'guide link');
            link.click();
            await wait(() => went, 'navigation');
            if (went !== '/odoo/action-account.action_move_out_invoice_type/new') { throw new Error('went to ' + went); }
            const st = JSON.parse(sessionStorage.getItem('nffcd_try_tour') || 'null');
            if (!st || st.name !== 'nffcd_try_customer_invoice' || st.i !== 0) { throw new Error('no tour state'); }
            if (document.querySelector('.nffcd_try_bubble')) { throw new Error('bubble opened on the article'); }
            sessionStorage.removeItem('nffcd_try_tour');
            console.log('test successful');
        })().catch(e => console.error(e.message));"""
        self.browser_js('/odoo/action-nffcd_system_docs.action_doc_da_customer_invoice', code, login='admin', timeout=60)
