import re

from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import file_open

_JS = file_open('nffcd_system_docs/static/src/js/tours/resource_dev_tours.js').read()
TOURS = dict(re.findall(r'tours\.add\("(nffcd_try_\w+)",\s*\{\s*url:\s*"([^"]+)"', _JS))
TASKS = ['dashboard', 'register', 'pricing', 'statement', 'matching', 'notes', 'visits', 'allocation', 'books',
         'circulars', 'construction', 'reports', 'incentive']


@tagged('post_install', '-at_install')
class TestResourceDevDocs(TransactionCase):
    """«تنمية الموارد» section: 5-part tasks, live links, glossary, menus as on screen."""

    def _body(self, xid):
        return str(self.env.ref('nffcd_system_docs.' + xid).body)

    def test_tasks(self):
        for name in TASKS:
            body = self._body('doc_rd_' + name)
            for part in ['إمتى تعملها', 'الخطوات', 'افتح الشاشة', 'النتيجة', 'لو ظهرت مشكلة']:
                self.assertIn(part, body, name)
            for xmlid in re.findall(r'/odoo/action-(nffcd_accounting_enhancement\.\w+)', body):
                self.assertTrue(self.env.ref(xmlid, raise_if_not_found=False), xmlid)
            for tour in re.findall(r'#try-(\w+)', body):
                self.assertIn(tour, TOURS)
        self.assertEqual(len(TOURS), 5)

    def test_key_text_and_glossary(self):
        for text in ['السعر لاحقاً', 'تسجيل السعر', 'معلقة للتسعير']:
            self.assertIn(text, self._body('doc_rd_pricing'))
        for text in ['اعتماد الجهة وإرسال', 'اعتماد للتجميع', 'إعادة للجهة', 'يوم 5']:
            self.assertIn(text, self._body('doc_rd_statement'))
        self.assertIn('السعر لاحقاً', self._body('doc_p12_donation_circulars'))
        glossary = self._body('doc_acc_glossary')
        used = set()
        for name in TASKS:
            used |= set(re.findall(r'#g-(\w+)', self._body('doc_rd_' + name)))
        for key in used:
            self.assertIn('id="g-%s"' % key, glossary)

    def test_menus_match_the_app(self):
        root = self.env.ref('nffcd_accounting_enhancement.menu_rd_root')
        names = set(self.env['ir.ui.menu'].with_context(lang='ar_001').search([('id', 'child_of', root.id)]).mapped('name'))
        for name in ['لوحة المتابعة', 'سجل التبرعات المركزي', 'معلقة للتسعير', 'المطابقة المالية والمخزنية',
                     'الملاحظات والمخالفات', 'الزيارات الرقابية', 'دفاتر الإيصالات', 'الأسعار والمنشورات',
                     'الكشوف الشهرية', 'التقرير الشهري المجمع', 'مستحقات تنمية الموارد', 'الإحالات للمكتب الفني']:
            self.assertIn(name, names)


@tagged('post_install', '-at_install')
class TestResourceDevTryTours(HttpCase):
    """Every «جرّبني» step still points at a real field/button; nothing is saved."""

    def test_rd_tours(self):
        models = ['nffcd.donation.note', 'nffcd.donation.visit', 'nffcd.donation.statement']
        count = lambda: {m: self.env[m].sudo().search_count([]) for m in models}
        before = count()
        for tour, url in sorted(TOURS.items()):
            with self.subTest(tour=tour):
                self.start_tour(url, tour, login='admin', timeout=60)
        self.assertEqual(count(), before, 'a «جرّبني» tour saved data')
