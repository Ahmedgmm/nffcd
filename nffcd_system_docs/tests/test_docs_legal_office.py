import re

from odoo.tools import file_open

from odoo.tests import HttpCase, TransactionCase, tagged

from .test_system_docs import _plain

SECTIONS = {
    'doc_daily_legal': ('doc_legal', 'doc_dl_alerts', 'lg_',
                        ['doc_dl_contract', 'doc_dl_violation', 'doc_dl_termination', 'doc_dl_opinion', 'doc_dl_complaint',
                         'doc_dl_case', 'doc_dl_judgment', 'doc_dl_dept', 'doc_dl_issue', 'doc_dl_review', 'doc_dl_reports']),
    'doc_daily_office': ('doc_office', 'doc_do_alerts', 'of_',
                         ['doc_do_dashboard', 'doc_do_letter_in', 'doc_do_letter_out', 'doc_do_memo', 'doc_do_screen',
                          'doc_do_folder', 'doc_do_decision', 'doc_do_assign', 'doc_do_execute', 'doc_do_waiting',
                          'doc_do_close', 'doc_do_archive', 'doc_do_issue', 'doc_do_reports']),
}
# tour name → start url, read from the JS (listTour(...) and tours.add(...) both carry the url)
_JS = file_open('nffcd_system_docs/static/src/js/tours/legal_office_tours.js').read()
TOURS = dict(re.findall(r'listTour\("(nffcd_try_\w+)",\s*"([^"]+)"', _JS))
TOURS.update(re.findall(r'tours\.add\("(nffcd_try_\w+)",\s*\{\s*url:\s*"([^"]+)"', _JS))
# every screen of the two apps, plus the «الحوكمة» screens the office works in
APP_ROOTS = ('nffcd_legal.menu_legal_root', 'nffcd_governance.menu_gov_office_root')
GOV_SCREENS = ('nffcd_governance.action_gov_letter_in', 'nffcd_governance.action_gov_letter_out',
               'nffcd_governance.action_gov_memo', 'nffcd_governance.action_gov_memo_assignment',
               'nffcd_governance.action_gov_archive', 'nffcd_governance.action_gov_report_memo')
OPTIONAL = ('nffcd_legal', 'nffcd_governance', 'citadel_authority')
HEADS = ('🕐 إمتى؟', '👣 الخطوات', '🔗 افتح الشاشة', '✅ النتيجة', '⚠️ لو ظهرت مشكلة')


@tagged('post_install', '-at_install')
class TestDocsLegalOffice(TransactionCase):
    """«شغلك اليومي» in الشئون القانونية + المكتب الفني: 5-part tasks, real Arabic menus, glossary, alerts, tours."""

    def ref(self, xid):
        return self.env.ref('nffcd_system_docs.' + xid)

    def _xmlid_ok(self, xmlid):
        if self.env.ref(xmlid, raise_if_not_found=False):
            return True
        module = xmlid.split('.')[0]
        return module in OPTIONAL and not self.env['ir.module.module'].search_count(
            [('name', '=', module), ('state', '=', 'installed')])

    def test_sections_tasks_five_parts(self):
        Menu = self.env['ir.ui.menu'].with_context(lang='ar_001')
        arabic = 'ar_001' in dict(self.env['res.lang'].get_installed())
        for sec_xid, (app, alerts_xid, _p, task_xids) in SECTIONS.items():
            section = self.ref(sec_xid)
            self.assertEqual(section.parent_id, self.ref(app))
            self.assertEqual(section.sequence, 0, 'daily section first in its app')
            self.assertIn('action_' + sec_xid, str(self.ref(app).body), 'app section points to the daily flow')
            tasks = self.env['nffcd.doc.article'].browse([self.ref(x).id for x in task_xids])
            self.assertEqual(section.child_ids.sorted('sequence'), tasks | self.ref(alerts_xid))
            for xid, t in zip(task_xids, tasks):
                self.assertIn('action_' + xid, str(section.body), t.name)
                text = _plain(t.body)
                pos = [text.find(h) for h in HEADS]
                self.assertTrue(all(p >= 0 for p in pos) and pos == sorted(pos), t.name)
                self.assertIn('الحل:', text, t.name)
                for xmlid in re.findall(r'/odoo/action-([\w.]+)', str(t.body)):
                    self.assertTrue(self._xmlid_ok(xmlid), (t.name, xmlid))
                m = re.search(r'<h4>🔗 افتح الشاشة</h4><p><b>([^<(]+?)\s*(?:\(|</b>).*?/odoo/action-([\w.]+)', str(t.body))
                self.assertTrue(m, t.name)
                act = self.env.ref(m.group(2), raise_if_not_found=False)
                if not act or not arabic:
                    continue
                full = set()
                for mn in Menu.search([('action', '=', '%s,%s' % (act._name, act.id))]):
                    names, cur = [], mn
                    while cur:
                        names.insert(0, cur.name.strip())
                        cur = cur.parent_id
                    full.add(' ← '.join(names))
                self.assertIn(m.group(1).strip(), full, t.name)

    def test_key_texts_and_links(self):
        plain = lambda x: _plain(self.ref(x).body)
        for xid, key in [('doc_dl_contract', 'نبّهني قبل الانتهاء'), ('doc_dl_violation', 'إرسال إنذار'),
                         ('doc_dl_termination', 'اعتماد الفسخ'), ('doc_dl_opinion', 'رأي ملزم'),
                         ('doc_dl_complaint', 'إنهاء التحقيق'), ('doc_dl_case', 'أجندة الجلسات'),
                         ('doc_dl_judgment', 'إرسال للمالية'), ('doc_dl_dept', 'إرسال الإفادة'),
                         ('doc_dl_review', 'اعتماد قانوني'), ('doc_dl_reports', 'المخاطر القانونية'),
                         ('doc_do_dashboard', 'تكليفات متأخرة'), ('doc_do_letter_in', 'تحويل للإدارات'),
                         ('doc_do_letter_out', 'تسجيل الصادر'), ('doc_do_memo', 'إرسال للمكتب الفني'),
                         ('doc_do_screen', 'عرض على المدير'), ('doc_do_folder', 'طباعة حافظة العرض'),
                         ('doc_do_decision', 'تسجيل قرار المدير'), ('doc_do_assign', 'إصدار التكليفات'),
                         ('doc_do_execute', 'تم التنفيذ'), ('doc_do_waiting', 'إرسال المستندات'),
                         ('doc_do_close', 'اعتماد التكليفات وإغلاق الملف'), ('doc_do_archive', 'طلب إتلاف'),
                         ('doc_do_reports', 'حالة المذكرات'), ('doc_dl_issue', 'إرسال للاعتماد'),
                         ('doc_do_issue', 'عند المدير التنفيذي (ورقي)')]:
            self.assertIn(key, plain(xid), xid)
        # existing detail articles are linked from the tasks, not duplicated
        for sec_xid, (_a, _al, _p, task_xids) in SECTIONS.items():
            bodies = ' '.join(str(self.ref(x).body) for x in task_xids + [sec_xid])
            existing = ('doc_legal_violation', 'doc_legal_opinion', 'doc_legal_complaint', 'doc_legal_case',
                        'doc_legal_case_departments', 'doc_legal_review_reports', 'doc_legal_setup') \
                if sec_xid == 'doc_daily_legal' else \
                ('doc_gov_letter', 'doc_gov_memo', 'doc_gov_office_cycle', 'doc_gov_memo_assignment',
                 'doc_gov_archive', 'doc_gov_tech_office')
            for xid in existing:
                self.assertIn('action_' + xid, bodies, xid)
                self.assertEqual(self.ref('action_' + xid).res_id, self.ref(xid).id, xid)

    def test_glossary_terms(self):
        glossary = str(self.ref('doc_acc_glossary').body)
        anchors = set(re.findall(r'id="(g-[a-z_]+)"', glossary))
        self.assertIn('<h3>الشئون القانونية</h3>', glossary)
        self.assertIn('<h3>المكتب الفني</h3>', glossary)
        for sec_xid, (_a, alerts_xid, prefix, task_xids) in SECTIONS.items():
            mine = {a for a in anchors if a.startswith('g-' + prefix)}
            self.assertGreaterEqual(len(mine), 10, sec_xid)
            used = set()
            for xid in task_xids + [sec_xid, alerts_xid]:
                for key in re.findall(r'action_doc_acc_glossary#(g-[a-z_]+)', str(self.ref(xid).body)):
                    self.assertIn(key, anchors, xid)
                    used.add(key)
            self.assertFalse(mine - used, 'every new term is linked somewhere in its app guide')

    def test_alerts_pages(self):
        common = ('إمتى بيظهر', 'مين بيوصله', 'تشوفه فين', 'تعمل إيه', 'التعيين كمكتمل')
        legal = _plain(self.ref('doc_dl_alerts').body)
        for key in common + ('انتهاء مهلة الإنذار', 'مطلوب منك اعتماد', 'قارب على الانتهاء', 'مطلوب إفادة للقضية',
                             'تحقيق في الشكوى', 'فسخ تلقائي'):
            self.assertIn(key, legal)
        office = _plain(self.ref('doc_do_alerts').body)
        for key in common + ('استيضاح على مذكرة', 'اطبع حافظة العرض', 'توزيع تكليفات مذكرة', 'مطلوب مستندات',
                             'تكليف متأخر', 'إغلاق ملف', 'خطاب وارد محول لإدارتك', 'اعتماد إتلاف ملف من الأرشيف'):
            self.assertIn(key, office)
        index = str(self.ref('doc_acc_alerts').body)
        self.assertIn('action_doc_dl_alerts', index)
        self.assertIn('action_doc_do_alerts', index)

    def test_try_buttons(self):
        self.assertGreaterEqual(len(TOURS), 25)
        bodies = ' '.join(str(a.body) for a in self.env['nffcd.doc.article'].search(
            [('parent_id', 'in', [self.ref(x).id for x in SECTIONS])]))
        for tour in TOURS:
            self.assertIn('href="#try-%s" class="nffcd_try"' % tour, bodies, tour)
        for sec_xid in SECTIONS:
            section = _plain(self.ref(sec_xid).body)
            for key in ('▶ جرّبني: جولة على الشاشة', 'التالي', 'السابق', 'خلصت ✔', 'مش هتكتب ولا هتحفظ'):
                self.assertIn(key, section, sec_xid)
        # the «▶ جرّبني» mark outside the article (cards / lists / filter)
        self.assertTrue(self.ref('doc_dl_contract').has_try)
        self.assertFalse(self.ref('doc_dl_alerts').has_try)
        self.assertIn(self.ref('doc_dl_reports'), self.env['nffcd.doc.article'].search([('has_try', '=', True)]))

    def test_every_screen_has_a_tour(self):
        """Ahmed 2026-12-14: every screen of الشئون القانونية / المكتب الفني has «▶ جرّبني»."""
        urls = ' '.join(TOURS.values()) + ' '
        actions = set(GOV_SCREENS)
        for root_xid in APP_ROOTS:
            root = self.env.ref(root_xid, raise_if_not_found=False)
            if not root:
                continue
            for menu in self.env['ir.ui.menu'].with_context(active_test=False).search([('id', 'child_of', root.id)]):
                if menu.action:
                    actions.add(menu.action.get_external_id()[menu.action.id])
        for xmlid in actions:
            if not xmlid or not self.env.ref(xmlid, raise_if_not_found=False):
                continue
            self.assertTrue(re.search(r'/odoo/action-%s(/| )' % re.escape(xmlid), urls),
                            'no «جرّبني» tour for screen %s' % xmlid)


@tagged('post_install', '-at_install')
class TestLegalOfficeTryTours(HttpCase):
    """Every legal / technical-office «جرّبني» step still points at a real field/button; nothing is saved."""

    def test_all_tours(self):
        installed = set(self.env['ir.module.module'].search([('state', '=', 'installed')]).mapped('name'))
        if not {'nffcd_legal', 'nffcd_governance'} <= installed:
            self.skipTest('legal / governance not installed')
        admin = self.env.ref('base.user_admin')
        admin.write({'group_ids': [(4, self.env.ref(x).id) for x in (  # office app, archive, legal settings
            'nffcd_governance.group_gov_office', 'nffcd_legal.group_legal_manager', 'base.group_system')]})
        models = ['nffcd.legal.contract', 'nffcd.legal.violation', 'nffcd.legal.opinion', 'nffcd.legal.complaint',
                  'nffcd.legal.case', 'nffcd.legal.case.request', 'nffcd.gov.letter', 'nffcd.gov.memo',
                  'nffcd.gov.memo.assignment', 'nffcd.gov.archive']
        count = lambda: {m: self.env[m].sudo().with_context(active_test=False).search_count([]) for m in models}
        before = count()
        for tour, url in sorted(TOURS.items()):
            with self.subTest(tour=tour):
                self.start_tour(url, tour, login='admin', timeout=120)
        self.assertEqual(count(), before, 'a «جرّبني» tour saved data')
