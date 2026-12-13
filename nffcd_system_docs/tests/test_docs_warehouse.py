import re

from odoo.tests import HttpCase, TransactionCase, tagged


def _plain(html):
    return re.sub(r'<[^>]+>', '', str(html or ''))


TASKS = ['doc_dw_setup', 'doc_dw_products', 'doc_task_wh_receipt', 'doc_task_wh_issue', 'doc_task_wh_transfer',
         'doc_dw_delivery', 'doc_dw_returns', 'doc_dw_scrap', 'doc_dw_reorder', 'doc_task_wh_count', 'doc_dw_reports']
TOURS = {'doc_dw_products': 'nffcd_try_wh_product_request', 'doc_task_wh_receipt': 'nffcd_try_wh_receipt',
         'doc_task_wh_transfer': 'nffcd_try_wh_transfer', 'doc_task_wh_count': 'nffcd_try_wh_count',
         'doc_dw_reports': 'nffcd_try_wh_stock'}


@tagged('post_install', '-at_install')
class TestDocsWarehouse(TransactionCase):
    """«المخازن اليومية»: all standard + custom warehouse work, 5-part tasks, real Arabic menus, glossary, alerts."""

    def ref(self, xid):
        return self.env.ref('nffcd_system_docs.' + xid)

    def _installed(self, module):
        return self.env['ir.module.module'].search_count([('name', '=', module), ('state', '=', 'installed')])

    def test_daily_warehouse_section(self):
        wh = self.ref('doc_warehouse')
        daily = self.ref('doc_daily_wh')
        self.assertEqual(daily.parent_id, wh)
        self.assertEqual(self.ref('doc_dw_alerts').parent_id, wh)
        new = ['doc_dw_setup', 'doc_dw_products', 'doc_dw_delivery', 'doc_dw_returns', 'doc_dw_scrap',
               'doc_dw_reorder', 'doc_dw_reports']
        self.assertEqual(daily.child_ids.sorted('sequence').mapped('id'), [self.ref(x).id for x in new])
        role = str(self.ref('doc_role_storekeeper').body)
        body = str(daily.body)
        last = -1
        for xid in TASKS:
            self.assertIn('action_' + xid, role, xid)
            pos = body.find('action_' + xid + '"')
            self.assertGreater(pos, last, xid)  # flow order: setup → daily → month end → reports
            last = pos
        self.assertIn('action_doc_daily_wh', role)
        self.assertIn('action_doc_acc_glossary', body)
        self.assertIn('action_doc_dw_alerts', body)

    def test_tasks_five_parts_and_real_menus(self):
        Menu = self.env['ir.ui.menu'].with_context(lang='ar_001')
        has_ar = 'ar_001' in dict(self.env['res.lang'].get_installed())
        for xid in TASKS:
            t = self.ref(xid)
            text = _plain(t.body)
            pos = [text.find(h) for h in ('إمتى؟', 'الخطوات', 'افتح الشاشة', 'النتيجة', 'لو ظهرت مشكلة')]
            self.assertTrue(all(p >= 0 for p in pos) and pos == sorted(pos), t.name)
            self.assertIn('الحل:', text, t.name)
            for x in re.findall(r'/odoo/action-([\w.]+)', str(t.body)):
                if not self._installed(x.split('.')[0]):
                    continue
                self.assertTrue(self.env.ref(x, raise_if_not_found=False), (t.name, x))
            m = re.search(r'<h4>🔗 افتح الشاشة</h4><p><b>([^<(]+?)\s*(?:\(|</b>).*?/odoo/action-([\w.]+)', str(t.body))
            self.assertTrue(m, t.name)
            act = self.env.ref(m.group(2), raise_if_not_found=False)
            if not act or not has_ar:
                continue
            full = set()
            for mn in Menu.search([('action', '=', '%s,%s' % (act._name, act.id))]):
                names, cur = [], mn
                while cur:
                    names.insert(0, cur.name.strip())
                    cur = cur.parent_id
                full.add(' ← '.join(names))
            self.assertIn(m.group(1).strip(), full, t.name)
        self.assertIn('إرسال للجنة التكويد', _plain(self.ref('doc_dw_products').body))
        self.assertIn('إرجاع', _plain(self.ref('doc_dw_returns').body))
        scrap = _plain(self.ref('doc_dw_scrap').body)
        self.assertIn('تحويل للكهنة', scrap)
        self.assertIn('هالك', scrap)
        self.assertIn('بحاجة إلى الطلب', _plain(self.ref('doc_dw_reorder').body))
        self.assertIn('تقرير الهالك', _plain(self.ref('doc_dw_reports').body))

    def test_glossary_terms_and_links(self):
        glossary = self.ref('doc_acc_glossary')
        anchors = set(re.findall(r'id="(g-[a-z_]+)"', str(glossary.body)))
        for key in ['g-wh_warehouse', 'g-wh_location', 'g-wh_item_code', 'g-wh_picking', 'g-wh_validate',
                    'g-wh_backorder', 'g-wh_return', 'g-wh_scrap_store', 'g-wh_waste', 'g-wh_count',
                    'g-wh_reorder', 'g-wh_valuation', 'g-wh_committee', 'g-wh_issue']:
            self.assertIn(key, anchors)
        self.assertEqual(len(re.findall(r'id="(g-[a-z_]+)"', str(glossary.body))), len(anchors))  # no duplicates
        self.assertIn('المخازن', _plain(glossary.body))
        arts = self.ref('doc_warehouse').child_ids | self.ref('doc_daily_wh').child_ids \
            | self.ref('doc_role_storekeeper').child_ids
        used = set()
        for art in arts:
            for key in re.findall(r'action_doc_acc_glossary#(g-[a-z_]+)', str(art.body)):
                self.assertIn(key, anchors, art.name)
                used.add(key)
        self.assertGreaterEqual(len({k for k in used if k.startswith('g-wh_')}), 20)
        stock_root = self.env.ref('stock.menu_stock_root')
        self.env['nffcd.doc.article']._nffcd_apply_section_groups()
        if stock_root.group_ids:
            self.assertTrue(stock_root.group_ids <= glossary.group_ids)

    def test_alerts_page(self):
        text = _plain(self.ref('doc_dw_alerts').body)
        for t in ['مطلوب منك اعتماد', 'أكمل ترحيل الاستلام', 'متأخر', 'بحاجة إلى الطلب', '14 يوم',
                  'مين بيوصله', 'تعمل إيه', 'التعيين كمكتمل']:
            self.assertIn(t, text)
        self.assertIn('action_doc_dw_alerts', str(self.ref('doc_acc_alerts').body))

    def test_try_buttons(self):
        for xid, tour in TOURS.items():
            self.assertIn('href="#try-%s" class="nffcd_try"' % tour, str(self.ref(xid).body), xid)
        self.assertIn('جرّبني', _plain(self.ref('doc_daily_wh').body))


@tagged('post_install', '-at_install')
class TestWarehouseTours(HttpCase):
    """Every warehouse «جرّبني» step still points at a real field/button (auto mode, nothing saved)."""

    def _run(self, tour, url, module='stock'):
        if not self.env['ir.module.module'].search_count([('name', '=', module), ('state', '=', 'installed')]):
            self.skipTest('%s not installed' % module)
        self.start_tour(url, tour, login='admin', timeout=120)

    def test_product_request(self):
        self._run('nffcd_try_wh_product_request', '/odoo/action-nffcd_warehouse_Plus.action_nffcd_product_request/new',
                  module='nffcd_warehouse_Plus')

    def test_receipt(self):
        self._run('nffcd_try_wh_receipt', '/odoo/action-stock.method_action_picking_tree_incoming/new')

    def test_transfer(self):
        self._run('nffcd_try_wh_transfer', '/odoo/action-stock.method_action_picking_tree_internal/new')

    def test_count(self):
        self._run('nffcd_try_wh_count', '/odoo/action-nffcd_warehouse_Plus.action_nffcd_stock_count/new',
                  module='nffcd_warehouse_Plus')

    def test_stock_report(self):
        self._run('nffcd_try_wh_stock', '/odoo/action-stock.action_view_quants')
