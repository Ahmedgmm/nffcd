import re

from odoo.tests import HttpCase, TransactionCase, tagged

from .test_system_docs import _plain

TASKS = ['doc_dp_vendor', 'doc_dp_product', 'doc_dp_request', 'doc_dp_rfq', 'doc_dp_compare', 'doc_dp_approve',
         'doc_dp_order', 'doc_dp_receipt', 'doc_dp_bill', 'doc_dp_payment', 'doc_dp_return', 'doc_dp_reports']
TOURS = {'doc_dp_vendor': 'nffcd_try_po_vendor', 'doc_dp_product': 'nffcd_try_po_product',
         'doc_dp_request': 'nffcd_try_po_request', 'doc_dp_approve': 'nffcd_try_po_approvals',
         'doc_dp_reports': 'nffcd_try_po_reports'}
OPTIONAL = ('stock', 'citadel_authority', 'Purchasing_alternatives', 'gm_pdc', 'nffcd_warehouse_Plus')


@tagged('post_install', '-at_install')
class TestDocsPurchase(TransactionCase):
    """«المشتريات اليومية»: every standard purchasing task in 5 parts, real Arabic menus, glossary, alerts, tours."""

    def ref(self, xid):
        return self.env.ref('nffcd_system_docs.' + xid)

    def _xmlid_ok(self, xmlid):
        if self.env.ref(xmlid, raise_if_not_found=False):
            return True
        module = xmlid.split('.')[0]
        return module in OPTIONAL and not self.env['ir.module.module'].search_count(
            [('name', '=', module), ('state', '=', 'installed')])

    def test_section_tasks_five_parts(self):
        section = self.ref('doc_daily_po')
        self.assertEqual(section.parent_id, self.ref('doc_purchase'))
        tasks = self.env['nffcd.doc.article'].browse([self.ref(x).id for x in TASKS])
        alerts = self.ref('doc_dp_alerts')
        self.assertEqual(section.child_ids.sorted('sequence'), tasks | alerts)
        role = str(self.ref('doc_role_purchasing').body)
        self.assertIn('action_doc_daily_po', role)
        Menu = self.env['ir.ui.menu'].with_context(lang='ar_001')
        arabic = 'ar_001' in dict(self.env['res.lang'].get_installed())
        for xid, t in zip(TASKS, tasks):
            self.assertIn('action_' + xid, str(section.body), t.name)
            self.assertIn('action_' + xid, role, t.name)
            text = _plain(t.body)
            pos = [text.find(h) for h in ('إمتى؟', 'الخطوات', 'افتح الشاشة', 'النتيجة', 'لو ظهرت مشكلة')]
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
        self.assertIn('اعتماد المورد', plain('doc_dp_vendor'))
        self.assertIn('قائمة أسعار المورد', plain('doc_dp_product'))
        self.assertIn('طلب اعتماد', plain('doc_dp_request'))
        self.assertIn('لجنة التسعير', plain('doc_dp_rfq'))
        self.assertIn('بالبند', plain('doc_dp_compare'))
        self.assertIn('بانتظار اعتمادي', plain('doc_dp_approve'))
        self.assertIn('أمر توريد', plain('doc_dp_order'))
        self.assertIn('طلب اعتماد الاستلام', plain('doc_dp_receipt'))
        self.assertIn('الإكمال التلقائي', plain('doc_dp_bill'))
        self.assertIn('إشعار دائن', plain('doc_dp_return'))
        self.assertIn('تجميع حسب', plain('doc_dp_reports'))
        # existing custom articles are linked, not duplicated
        bodies = ' '.join(str(self.ref(x).body) for x in TASKS)
        for xid in ('action_doc_qw_vendor_approval', 'action_doc_purchase_cycle', 'action_doc_alternatives',
                    'action_doc_authority', 'action_doc_receipt_committee', 'action_doc_bills_payments',
                    'action_doc_po_pricing', 'action_doc_po_committees', 'action_doc_po_budget_overrun'):
            self.assertIn(xid, bodies, xid)
        for axid, res in [('action_doc_po_committees', 'doc_committees_engine'), ('action_doc_po_pricing', 'doc_pricing_committee'),
                          ('action_doc_po_forms', 'doc_purchase_forms'), ('action_doc_po_budget', 'doc_budget_po'),
                          ('action_doc_po_budget_overrun', 'doc_budget_overrun')]:
            self.assertEqual(self.ref(axid).res_id, self.ref(res).id, axid)

    def test_glossary_terms(self):
        glossary = str(self.ref('doc_acc_glossary').body)
        anchors = set(re.findall(r'id="(g-[a-z_]+)"', glossary))
        self.assertIn('<h3>المشتريات</h3>', glossary)
        for key in ('g-po_rfq', 'g-po_approved_vendor', 'g-po_method', 'g-po_award', 'g-po_receipt_committee',
                    'g-po_backorder', 'g-po_credit_note', 'g-po_overrun', 'g-po_escalation'):
            self.assertIn(key, anchors)
        used = set()
        for xid in TASKS + ['doc_daily_po', 'doc_dp_alerts']:
            for key in re.findall(r'action_doc_acc_glossary#(g-[a-z_]+)', str(self.ref(xid).body)):
                self.assertIn(key, anchors, xid)
                used.add(key)
        # every new purchasing term is linked somewhere in the purchasing guide
        self.assertFalse({a for a in anchors if a.startswith('g-po_')} - used)

    def test_alerts_page(self):
        text = _plain(self.ref('doc_dp_alerts').body)
        for t in ('مطلوب منك اعتماد', 'تصعيد', 'أكمل تأكيد طلب الشراء', 'أكمل ترحيل الاستلام', 'تنبيه المستندات',
                  'تجاوز الموازنة', 'مين بيوصله', 'تعمل إيه', 'التعيين كمكتمل'):
            self.assertIn(t, text)
        self.assertIn('action_doc_dp_alerts', str(self.ref('doc_acc_alerts').body))

    def test_try_buttons(self):
        for xid, tour in TOURS.items():
            body = str(self.ref(xid).body)
            self.assertIn('#try-%s' % tour, body, xid)
            self.assertIn('class="nffcd_try"', body, xid)
        section = _plain(self.ref('doc_daily_po').body)
        for key in ('▶ جرّبني: جولة على الشاشة', 'التالي', 'السابق', 'خلصت ✔', 'مش هتكتب ولا هتحفظ'):
            self.assertIn(key, section)


@tagged('post_install', '-at_install')
class TestPurchaseTryTours(HttpCase):
    """Every purchasing «جرّبني» step still points at a real field/button; nothing is saved."""

    def _run(self, tour, url, module='purchase'):
        if not self.env['ir.module.module'].search_count([('name', '=', module), ('state', '=', 'installed')]):
            self.skipTest('%s not installed' % module)
        before = self.env['purchase.order'].search_count([])
        self.start_tour(url, tour, login='admin', timeout=120)
        self.assertEqual(self.env['purchase.order'].search_count([]), before)

    def test_vendor(self):
        self._run('nffcd_try_po_vendor', '/odoo/action-account.res_partner_action_supplier/new', 'Purchasing_alternatives')

    def test_product(self):
        self._run('nffcd_try_po_product', '/odoo/action-purchase.product_normal_action_puchased/new')

    def test_request(self):
        self._run('nffcd_try_po_request', '/odoo/action-purchase.purchase_rfq/new', 'citadel_authority')

    def test_approvals(self):
        self._run('nffcd_try_po_approvals', '/odoo/action-citadel_authority.action_citadel_authority_waiting',
                  'citadel_authority')

    def test_reports(self):
        self._run('nffcd_try_po_reports', '/odoo/action-purchase.action_purchase_order_report_all')
