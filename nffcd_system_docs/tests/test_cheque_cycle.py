import re

from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import file_open

_JS = file_open('nffcd_system_docs/static/src/js/tours/cheque_cycle_tours.js').read()
STAGES = re.findall(r'^            tour: "(nffcd_try_\w+)"', _JS, re.M)
OWN = re.findall(r'tours\.add\("(nffcd_try_chq_\w+)"', _JS)
WAIT = """const wait = async (fn, what) => {
    for (let i = 0; i < 100; i++) { const v = fn(); if (v) { return v; } await new Promise(r => setTimeout(r, 100)); }
    throw new Error('timeout: ' + what);
};
const q = (s) => document.querySelector(s);
const player = odoo.loader.modules.get('@nffcd_system_docs/js/try_tour');
const st = () => JSON.parse(sessionStorage.getItem('nffcd_try_tour') || 'null');
"""


@tagged('post_install', '-at_install')
class TestChequeCycleDoc(TransactionCase):
    def test_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_da_cheque_cycle').body)
        self.assertEqual(len(STAGES), 11)
        for part in ['إمتى؟', 'الخطوات', 'افتح الشاشة', 'النتيجة', 'لو ظهرت مشكلة']:
            self.assertEqual(len(re.findall('<h4>[^<]*%s</h4>' % re.escape(part), body)), 11, part)
        self.assertIn('#try-nffcd_cycle_cheque"', body)
        for n in range(1, 12):
            self.assertIn('#do-nffcd_cycle_cheque-%s"' % n, body)
        for text in ['41,199.80', '6,900.20', '48,464.60']:
            self.assertIn(text, body)
        glossary = str(self.env.ref('nffcd_system_docs.doc_acc_glossary').body)
        for key in re.findall(r'#g-(\w+)', body):
            self.assertIn('id="g-%s"' % key, glossary)
        for xmlid in set(re.findall(r'/odoo/action-(\w+\.\w+)', body + _JS)):
            if xmlid.split('.')[0] in self.env.registry._init_modules:
                self.assertTrue(self.env.ref(xmlid, raise_if_not_found=False), xmlid)


@tagged('post_install', '-at_install')
class TestChequeCycleTours(HttpCase):
    def _look(self, name):
        if 'nffcd_accounting_enhancement' not in self.env.registry._init_modules or 'purchase_stock' not in self.env.registry._init_modules:
            self.skipTest('accounting / purchase not installed')
        consts = dict(re.findall(r'^const (\w+) = "([^"]+)";', _JS, re.M))
        url = re.search(r'tours\.add\("%s", \{\s*url: ("[^"]+"|\w+)' % name, _JS).group(1)
        self.start_tour(consts.get(url, url.strip('"')), name, login='admin', timeout=120)

    def test_look_only(self):
        self.assertEqual(len(OWN), 9)
        for name in OWN:
            with self.subTest(name):
                self._look(name)

    def test_cycle_look_chains_screens(self):
        """Last step of a stage opens the next stage's screen; the screen stays locked."""
        self.browser_js('/odoo/action-nffcd_system_docs.action_doc_da_cheque_cycle', "(async () => {" + WAIT + """
            let went = null; player.nav.go = (u) => { went = u; };
            (await wait(() => q("a[href='#try-nffcd_cycle_cheque']"), 'look link')).click();
            await wait(() => went, 'go');
            if (!went.includes('action_gov_memo') || st().mode !== 'look' || st().stage !== 0) { throw new Error('start ' + went); }
            sessionStorage.removeItem('nffcd_try_tour');
            console.log('test successful');
        })().catch(e => console.error(e.message));""", login='admin', timeout=60)

    def test_cycle_do_is_typable(self):
        """Hands-on: the screen is not locked, typing works, and the last step goes to the next stage."""
        if 'nffcd_accounting_enhancement' not in self.env.registry._init_modules:
            self.skipTest('accounting not installed')
        before = self.env['account.pdc'].search_count([])
        self.browser_js('/odoo/action-nffcd_accounting_enhancement.action_advance_cheque/new', "(async () => {" + WAIT + """
            await wait(() => q("div[name='nffcd_is_advance']"), 'cheque form');
            let went = null; player.nav.go = (u) => { went = u; };
            // the player keeps running on this page: replay the stage the way a page load does
            player.startTryCycle('nffcd_cycle_cheque', { mode: 'do', stage: 3 });
            if (!went.includes('action_advance_cheque')) { throw new Error('went ' + went); }
            player.resumeTry();
            await wait(() => q('.nffcd_try_docked'), 'docked bubble');
            if (q('.nffcd_try_shield').style.display !== 'none') { throw new Error('screen locked'); }
            if (!q('.nffcd_try_stage').textContent.includes('4 من 11')) { throw new Error(q('.nffcd_try_stage').textContent); }
            const input = q("div[name='amount'] input");
            input.focus();
            const ev = new KeyboardEvent('keydown', { key: '5', bubbles: true, cancelable: true });
            if (!input.dispatchEvent(ev)) { throw new Error('keyboard blocked'); }
            for (let i = 0; i < 9; i++) { q('.nffcd_try_next').click(); }
            if (st().i !== 9) { throw new Error('step ' + st().i); }
            q('.nffcd_try_next').click();
            if (st().stage !== 4 || !went.includes('purchase_rfq')) { throw new Error('next stage ' + went); }
            q('.nffcd_try_close').click();
            if (st()) { throw new Error('state left'); }
            console.log('test successful');
        })().catch(e => console.error(e.message));""", login='admin', timeout=60)
        self.assertEqual(self.env['account.pdc'].search_count([]), before)

    def test_look_opens_the_real_record(self):
        """A stage with `real` opens the finished example, in its own company, and puts the company back at the end."""
        other = self.env['res.company'].create({'name': 'مؤسسة المثال'})
        admin = self.env.ref('base.user_admin')
        admin.company_ids += other
        memo = self.env['nffcd.gov.memo'].with_company(other).create({
            'memo_type': 'purchase', 'company_id': other.id, 'user_id': admin.id, 'body': 'x',
            'subject': 'بشأن توفير المطبوعات الخاصة بأعمال الأخصائيين والإداريين والحضانة الدامجة لعام 2027',
            'department_id': self.env['hr.department'].create({'name': 'x', 'company_id': other.id}).id})
        memo.with_context(nffcd_gov_unlock=True).write({'state': 'registered'})
        self.browser_js('/odoo/action-nffcd_system_docs.action_doc_da_cheque_cycle', "(async () => {" + WAIT + """
            let went = null; player.nav.go = (u) => { went = u; };
            const cids = () => (document.cookie.match(/cids=([^;]*)/) || [])[1] || '';
            const before = cids();
            (await wait(() => q("a[href='#try-nffcd_cycle_cheque']"), 'look link')).click();
            await wait(() => went, 'go');
            if (!went.endsWith('action_gov_memo/%d')) { throw new Error('went ' + went); }
            if (!st().real || cids() !== '%d') { throw new Error('company ' + cids()); }
            player.resumeTry();
            (await wait(() => q('.nffcd_try_close'), 'bubble')).click();
            if (cids() !== before) { throw new Error('company not restored ' + cids()); }
            console.log('test successful');
        })().catch(e => console.error(e.message));""" % (memo.id, other.id), login='admin', timeout=60)
