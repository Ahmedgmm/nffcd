import re

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


def _plain(html):
    """Article text without tags (glossary/«افتح الشاشة» links split phrases)."""
    return re.sub(r'<[^>]+>', '', str(html or ''))


@tagged('post_install', '-at_install')
class TestSystemDocs(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Article = cls.env['nffcd.doc.article']
        cls.root = cls.env.ref('nffcd_system_docs.doc_root')
        cls.company_a = cls.env.company
        cls.company_b = cls.env['res.company'].create({'name': 'Docs Test Co B'})
        cls.reader = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Docs Reader', 'login': 'docs.reader.test',
            'company_id': cls.company_a.id, 'company_ids': [(6, 0, [cls.company_a.id])],
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id])],
        })
        cls.editor = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Docs Editor', 'login': 'docs.editor.test',
            'company_id': cls.company_a.id, 'company_ids': [(6, 0, [cls.company_a.id])],
            'group_ids': [(6, 0, [cls.env.ref('nffcd_system_docs.group_docs_editor').id])],
        })

    def test_seeded_tree_arabic(self):
        sections = self.root.child_ids.mapped('name')
        for name in ['المشتريات والاعتمادات', 'المخازن', 'التصنيع', 'المحاسبة',
                     'الموازنة ومراكز التكلفة', 'هيكل الشركات', 'الإدارة والصلاحيات', 'ابدأ هنا']:
            self.assertIn(name, sections)
        self.assertEqual(self.root.name, 'دليل النظام')
        self.assertGreaterEqual(self.Article.search_count([]), 25)
        for art in self.Article.search([]):
            self.assertTrue(art.body, art.name)
        self.assertTrue(self.root.child_ids[0].parent_path.startswith(self.root.parent_path))

    def test_sections_and_order(self):
        purchase = self.env.ref('nffcd_system_docs.doc_purchase')
        cycle = self.env.ref('nffcd_system_docs.doc_purchase_cycle')
        self.assertEqual(cycle.section_id, purchase)
        self.assertEqual(purchase.section_id, purchase)
        self.assertFalse(self.root.section_id)
        ordered = self.Article.search([('id', 'in', (self.root | purchase | cycle | self.env.ref('nffcd_system_docs.doc_warehouse')).ids)])
        self.assertEqual(ordered.mapped('depth'), [0, 1, 2, 1])
        cycle.sequence = 99
        self.assertTrue(cycle.sort_key.endswith('/00099'))

    def test_budget_article(self):
        art = self.env.ref('nffcd_system_docs.doc_budget_overrun')
        self.assertEqual(art.complete_name,
                         'دليل النظام / الموازنة ومراكز التكلفة / تجاوز الموازنة واعتماده')
        for text in ['منع', 'شريط أحمر', 'اعتماد تجاوز الموازنة', 'يتمنع تاني',
                     'من غير طلب شراء', 'ترحيل', 'ولن يُرسل للاعتماد',
                     'قبل ما أي لجنة', 'طلب اعتماد</b> تاني', 'هيفضل مسودة']:
            self.assertIn(text, str(art.body))
        analytic = str(self.env.ref('nffcd_system_docs.doc_analytic').body)
        for text in ['الإدارات', 'البرامج', 'المشروعات', 'مش إجباري']:
            self.assertIn(text, analytic)

    def test_budget_howto_articles(self):
        section = self.env.ref('nffcd_system_docs.doc_budget')
        names = section.child_ids.sorted('sequence').mapped('name')
        self.assertEqual(names[:3], ['إنشاء موازنة جديدة', 'ربط طلب الشراء بالموازنة', 'تجاوز الموازنة واعتماده'])
        create = str(self.env.ref('nffcd_system_docs.doc_budget_create').body)
        for text in ['التخطيط والتكاليف ← الميزانيات', 'سياسة التجاوز', 'الحساب التحليلي',
                     'المبلغ المخصص في الميزانية', 'تأكيد', 'إنشاء إصدار جديد']:
            self.assertIn(text, create)
        link = str(self.env.ref('nffcd_system_docs.doc_budget_po').body)
        for text in ['حساب النفقات', 'الوصول المتوقع', 'التوزيع التحليلي', 'مش هيراجع الموازنة']:
            self.assertIn(text, link)
        self.assertIn('المبلغ المتاح', str(self.env.ref('nffcd_system_docs.doc_budget_follow').body))

    def test_payment_auto_post_after_approval(self):
        body = self.env.ref('nffcd_system_docs.doc_da_payments').body
        self.assertIn('بعد آخر موافقة النظام بيرحّلها لوحده', body)

    def test_search_in_body(self):
        found = self.Article.with_user(self.reader).search([('body', 'ilike', 'طلب اعتماد الاستلام')])
        self.assertIn(self.env.ref('nffcd_system_docs.doc_receipt_committee'), found)

    def test_reader_is_read_only(self):
        art = self.env.ref('nffcd_system_docs.doc_start').with_user(self.reader)
        self.assertTrue(art.name)
        self.assertFalse(art.is_editor)
        with self.assertRaises(AccessError):
            art.write({'name': 'x'})
        with self.assertRaises(AccessError):
            self.Article.with_user(self.reader).create({'name': 'x'})
        with self.assertRaises(AccessError):
            art.unlink()

    def test_editor_and_admin_can_edit(self):
        art = self.Article.with_user(self.editor).create({
            'name': 'مقالة اختبار', 'parent_id': self.root.id, 'body': '<p>نص</p>'})
        self.assertTrue(art.is_editor)
        art.write({'name': 'مقالة معدلة'})
        self.assertEqual(art.complete_name, 'دليل النظام / مقالة معدلة')
        self.assertTrue(self.env.ref('base.user_admin').has_group('nffcd_system_docs.group_docs_editor'))
        art.unlink()

    def test_company_restriction(self):
        only_b = self.Article.create({'name': 'خاص بشركة ب', 'company_ids': [(6, 0, [self.company_b.id])]})
        only_a = self.Article.create({'name': 'خاص بشركة أ', 'company_ids': [(6, 0, [self.company_a.id])]})
        visible = self.Article.with_user(self.reader).search([('id', 'in', (only_a | only_b).ids)])
        self.assertEqual(visible, only_a)

    def test_no_parent_loop(self):
        child = self.env.ref('nffcd_system_docs.doc_purchase')
        with self.assertRaises(UserError):
            self.root.parent_id = child

    def test_views_load(self):
        for vtype in ('kanban', 'list', 'form', 'search'):
            self.Article.with_user(self.reader).get_views([(False, vtype)])
        menu = self.env.ref('nffcd_system_docs.menu_doc_root')
        self.assertEqual(menu.with_context(lang='ar_001').name, 'دليل النظام')

    def test_sister_support_article(self):
        art = self.env.ref('nffcd_system_docs.doc_sister_support')
        self.assertEqual(art.complete_name,
                         'دليل النظام / المحاسبة / الدعم المؤسسي بين المؤسسات الشقيقة')
        for text in ['112401', '533201', '456001', 'المحاسبة ← الدعم المؤسسي ← إرسال دعم نقدي',
                     'دعم نقدي وارد', 'دعم عيني وارد', 'تحويل لمؤسسة شقيقة', 'إلغاء الدعم غير المستلم',
                     'دائم (عند الفوترة)', 'تقرير الدعم المؤسسي', 'مش بتقدر تلغي']:
            self.assertIn(text, _plain(art.body))

    def test_exhibitions_articles(self):
        section = self.env.ref('nffcd_system_docs.doc_exhibitions')
        self.assertEqual(section.complete_name, 'دليل النظام / المعارض')
        sell = self.env.ref('nffcd_system_docs.doc_exhibitions_sell')
        transfer = self.env.ref('nffcd_system_docs.doc_exhibitions_transfer')
        setup = self.env.ref('nffcd_system_docs.doc_exhibitions_setup')
        for art, texts in [
            (section, ['14 يوم', '48 ساعة', 'المدير التنفيذي']),
            (sell, ['فتح الكاشير', 'إغلاق الكاشير', 'استرداد الأموال', 'نقطة البيع ← إعداد التقارير ← تقرير الجلسة']),
            (transfer, ['إرسال للاعتماد', 'الإدارة العليا', 'الصلاحيات ← بانتظار اعتمادي']),
            (setup, ['نقطة البيع ← التهيئة ← إضافة معرض', 'إنشاء المعرض', 'مبيعات المعارض', 'قائمة الأسعار الافتراضية']),
            (self.env.ref('nffcd_system_docs.doc_exhibitions_consignment'),
             ['نوع الأمر', 'أمانة – 3 شهور', 'بضاعة أمانات', 'مخزون بضاعة أمانات', 'مرتجع + تسوية',
              'الشراء ← الطلبات ← كشف حساب بضاعة الأمانات', 'كشف الأسرة', '100 جنيه',
              'مدير الحسابات', 'حسب أرقام الدفعات', 'مورد معتمد']),
            (self.env.ref('nffcd_system_docs.doc_exhibitions_scrap'),
             ['إعدام بضاعة المعارض', 'مجلس الأمناء', 'الإدارة العليا', 'إرسال للاعتماد']),
            (self.env.ref('nffcd_system_docs.doc_exhibitions_sales_rules'),
             ['المبيعات ← الطلبات ← عروض الأسعار', 'متابعة باقي الحجز', 'مصاريف تقسيط',
              'المحاسبة ← التهيئة ← الفوترة ← شروط السداد', 'دفعة مقدمة']),
            (self.env.ref('nffcd_system_docs.doc_exhibitions_profit'),
             ['نقطة البيع ← إعداد التقارير ← أرباح المعارض', 'توزيع أرباح المعرض', '53%', 'الحساب التحليلي']),
            (self.env.ref('nffcd_system_docs.doc_w2_count_minutes'),
             ['طباعة محضر الجرد', 'حالة الصنف', 'تحويل غير الصالح للكهنة', 'كاتب الشطب']),
        ]:
            for text in texts:
                self.assertIn(text, str(art.body))

    def test_donation_article(self):
        art = self.env.ref('nffcd_system_docs.doc_donation')
        self.assertEqual(art.parent_id, self.env.ref('nffcd_system_docs.doc_accounting'))
        for text in ['استلام تبرع', 'مقيد ببرنامج', 'سداد من تبرع', 'تحويل للإيراد', 'التبرعات العينية',
                     'المحاسبة ← التبرعات ← التبرعات', 'المحاسبة ← المصروفات ← الفواتير', '2121', '434', '435', 'إنشاء السداد']:
            self.assertIn(text, str(art.body))

    def test_warehouse_plus_articles(self):
        restrict = self.env.ref('nffcd_system_docs.doc_warehouse_restrict')
        for text in ['الإعدادات ← المستخدمون والشركات ← المستخدمون', 'قصر على مخازن', 'تطبيق',
                     'إلغاء القصر', 'المخزون ← نظرة عامة', 'إظهار التكلفة']:
            self.assertIn(text, str(restrict.body))
        lock = self.env.ref('nffcd_system_docs.doc_warehouse_transfer_lock')
        self.assertEqual(lock.parent_id, self.env.ref('nffcd_system_docs.doc_warehouse'))
        for text in ['مقفول', 'بيبدأ فاضي', 'عبور بين المخازن', 'مدير المخزن بس']:
            self.assertIn(text, str(lock.body))
        cost = self.env.ref('nffcd_system_docs.doc_warehouse_cost')
        for text in ['إظهار التكلفة', 'مدير المخزن، المحاسبين، مدير المشتريات', 'الإخفاء في الشاشة بس']:
            self.assertIn(text, str(cost.body))

    def test_warehouse_issue_articles(self):
        warehouse = self.env.ref('nffcd_system_docs.doc_warehouse')
        issue = self.env.ref('nffcd_system_docs.doc_warehouse_issue')
        setup = self.env.ref('nffcd_system_docs.doc_warehouse_issue_setup')
        self.assertEqual((issue | setup).parent_id, warehouse)
        for text in ['طلبات الصرف ← طلب جديد', 'إرسال للاعتماد', 'طلبات فريقي', 'المخزون ← نظرة عامة',
                     'تصديق', 'المدير المباشر', 'طلب عرض سعر', 'مركز تكلفة الإدارة', 'حساب المصروفات']:
            self.assertIn(text, str(issue.body))
        for text in ['طالب صرف', 'الموظفون ← الأقسام', 'موقع الاستهلاك', 'مركز التكلفة', 'مصفوفة الصلاحيات']:
            self.assertIn(text, str(setup.body))
        for text in ['طلبات الإدارة ← طلب جديد', 'المدير التنفيذي ورقيًا', 'المكتب الفني', 'مذكرة المدير',
                     'مطلوب استيضاح', 'عند المدير التنفيذي (ورقي)', 'تسجيل قرار المدير']:
            self.assertIn(text, str(issue.body))
        self.assertNotIn('للتجهيز والصرف', str(issue.body))
        for text in ['الفكرة باختصار', 'المطلوب منك (خطوتين بس)', 'النظام بيعمل إيه لوحده؟',
                     'مخزن واحد باسمها', 'مخزن الخامات', 'طلب شراء مسودة', 'الحساب الافتراضي للجهة']:
            self.assertIn(text, str(setup.body))
        self.assertNotIn('مرة واحدة لكل جهة', str(setup.summary))

    def test_mfg_enable_article(self):
        art = self.env.ref('nffcd_system_docs.doc_mrp_enable')
        self.assertEqual(art.parent_id, self.env.ref('nffcd_system_docs.doc_mrp'))
        for text in ['التصنيع ← التهيئة ← تفعيل التصنيع للجهة', 'تفعيل', 'مخزن الخامات', 'الورشة',
                     'مخزن المنتج التام', 'خامات التصنيع', 'منتجات تامة الصنع', 'طلبات الصرف',
                     'التصنيع مفعّل بالفعل لهذه الجهة', 'المخزون ← التهيئة ← المنتجات ← الفئات']:
            self.assertIn(text, str(art.body))

    def test_funding_articles(self):
        section = self.env.ref('nffcd_system_docs.doc_funding')
        self.assertEqual(section.parent_id, self.root)
        for text in ['نسبة العائد ثابتة', 'الرصيد المتناقص', '113001', '457001', '457002', 'طلب تمويل', 'زيارة ميدانية', 'لجنة']:
            self.assertIn(text, str(section.body))
        contract = self.env.ref('nffcd_system_docs.doc_funding_contract')
        for text in ['تمويل الجمعيات ← عقود التمويل', 'احتساب الأقساط', 'إرسال للاعتماد', 'اعتماد',
                     'رجوع للمسودة للتعديل', 'صرف دفعة', 'دفعات الصرف', 'برنامج التمويل']:
            self.assertIn(text, str(contract.body))
        programme = self.env.ref('nffcd_system_docs.doc_funding_programme')
        self.assertEqual(programme.parent_id, section)
        for text in ['تمويل الجمعيات ← برامج التمويل', 'الحد من الفقر بالصعيد', 'إقراض الجمعيات', '9%',
                     'ثابت على أصل المبلغ', '24 قسط شهري', '2% شهرياً', 'شروط البرنامج', 'إرسال للاعتماد',
                     'العقود الجديدة بس', 'مدير التمويل']:
            self.assertIn(text, str(programme.body))
        self.assertIn('إصدار الجدول', str(contract.body))
        self.assertIn('ملخص الجدول', str(contract.body))
        schedule = self.env.ref('nffcd_system_docs.doc_funding_schedule')
        self.assertEqual(schedule.parent_id, section)
        for text in ['كل دفعة صرف قرض مستقل', 'فترة السماح', '4 أقساط نصف سنوية', '24 قسط شهري',
                     'الاستحقاق يوم 1 أو 15', 'إصدار الجدول', 'ملخص الجدول', 'عمود <b>الدفعة</b>',
                     'على الرصيد المتبقي', 'صرف دفعة', 'إعادة جدولة']:
            self.assertIn(text, str(schedule.body))
        collect = self.env.ref('nffcd_system_docs.doc_funding_collect')
        for text in ['تسجيل سداد', 'إنشاء المدفوعات', 'أيام سماح', 'نسبة سنوية × أيام التأخير',
                     'مبلغ ثابت مرة واحدة', 'تمويل الجمعيات ← غرامات التأخير']:
            self.assertIn(text, str(collect.body))
        late = self.env.ref('nffcd_system_docs.doc_funding_late_fee')
        self.assertEqual(late.parent_id, section)
        for text in ['2% شهرياً', '3 أيام', 'أكتر من 3 شهور', 'مفسوخ', 'فاتورة واحدة',
                     'تمويل الجمعيات ← غرامات التأخير', 'إعادة جدولة', 'الملف القانوني']:
            self.assertIn(text, str(late.body))
        self.assertIn('عقود البرنامج', str(collect.body))
        limits = self.env.ref('nffcd_system_docs.doc_funding_limits')
        self.assertEqual(limits.parent_id, section)
        for text in ['200,000', '2,000,000', '4 دفعات', '100%', '3 سنين', 'تصريح الهيئة العامة للرقابة المالية',
                     'حساب بنكي مستقل', 'نسبة استخدام الدفعة %', 'المشكلة / الحل', 'شرط لعقد البرنامج',
                     'تمويل الجمعيات ← الإعدادات ← أنواع المستندات', 'ملف الجمعية']:
            self.assertIn(text, str(limits.body))
        cheques = self.env.ref('nffcd_system_docs.doc_funding_cheques')
        self.assertEqual(cheques.parent_id, section)
        for text in ['شيك لكل ميعاد استحقاق', 'صرف دفعة', 'تمويل الجمعيات ← شيكات الضمان', 'في الخزنة / بالبنك / محصّل / مرتد',
                     'جه ميعاده (يتودع)', 'إيداع بالبنك', 'محصّل', 'مرتد', 'غرامة تأخير', 'المشكلة / الحل',
                     'شيك ضمان لكل قسط', 'غرامة فورية لو الشيك ارتد']:
            self.assertIn(text, str(cheques.body))
        early = self.env.ref('nffcd_system_docs.doc_funding_early')
        self.assertEqual(early.parent_id, section)
        for text in ['سداد معجل', 'رسم السداد المعجل %', '5%', 'العائد المُعفى', 'المدير التنفيذي',
                     'إرسال للمدير التنفيذي', 'الصلاحيات ← بانتظار اعتمادي', 'تسجيل سداد', 'المشكلة / الحل',
                     'تمويل الجمعيات ← تقارير ← السداد المعجل والفوائد المعفاة', 'الإدارة العليا']:
            self.assertIn(text, str(early.body))
        provision = self.env.ref('nffcd_system_docs.doc_funding_provision')
        self.assertEqual(provision.parent_id, section)
        for text in ['حكم أول درجة', '24 شهر', '100%', 'تاريخ حكم أول درجة', 'المخصص والديون',
                     'تسوية / إعدام الدين', 'اللجنة العليا لبرامج التمويل', 'مجلس الأمناء', 'إرسال للاعتماد',
                     'الصلاحيات ← بانتظار اعتمادي', 'المشكلة / الحل', 'رد الاضمحلال',
                     'تمويل الجمعيات ← تقارير ← مخصصات اضمحلال القروض', 'الإدارة العليا']:
            self.assertIn(text, str(provision.body))
        grant = self.env.ref('nffcd_system_docs.doc_funding_grant')
        self.assertEqual(grant.parent_id, section)
        for text in ['منحة 1%', 'منحة الجمعية', 'إرسال للجنة العليا', 'تسجيل عدم الصرف', 'شهرين', 'أكتر من مرتين',
                     'اللجنة العليا لبرامج التمويل', 'شيك المنحة', 'م.نشاط - منح جمعيات (1%)', 'المشكلة / الحل',
                     'تمويل الجمعيات ← تقارير ← منح الجمعيات', 'عدد مرات التأخير المسموحة للمنحة']:
            self.assertIn(text, str(grant.body))
        poverty = self.env.ref('nffcd_system_docs.doc_funding_poverty')
        self.assertEqual(poverty.parent_id, section)
        for text in ['منحة مشروطة', 'من غير جدول سداد ولا أقساط', 'احتياطي دعم الجمعيات', 'تمويل إضافي',
                     'رصيد بنك القروض', 'أموال راكدة', 'سحب أموال غير مستغلة', 'تحصيل نسبة المؤسسة',
                     'تسجيل التحصيل', 'اللجنة العليا لبرامج التمويل', 'المشكلة / الحل',
                     'تمويل الجمعيات ← تقارير ← تحصيل وسحب المنح المشروطة', 'نسبة المؤسسة من العائد %']:
            self.assertIn(text, str(poverty.body))
        split = self.env.ref('nffcd_system_docs.doc_funding_return_split')
        self.assertEqual(split.parent_id, section)
        for text in ['تعلية رأس المال 3', 'احتياطي مخاطر عدم السداد 2', 'مصروفات التشغيل والإدارة 6',
                     'نصيب الجمعية 1', 'نصيب المؤسسة 2', 'الغرامات المحصلة', 'توزيع العائد تلقائياً (برنامج دوار)',
                     'العائد الموزّع', 'تمويل الجمعيات ← تقارير ← توزيع عائد البرامج الدوارة', 'المشكلة / الحل']:
            self.assertIn(text, str(split.body))
        accounts = self.env.ref('nffcd_system_docs.doc_funding_programme_accounts')
        self.assertEqual(accounts.parent_id, section)
        for text in ['حسابات ختامية مستقلة', 'حساب تحليلي', 'برامج التمويل', 'الحساب الختامي',
                     'تمويل الجمعيات ← تقارير ← الحسابات الختامية للبرامج', 'الفائض / العجز', 'البرنامج / المشروع']:
            self.assertIn(text, str(accounts.body))
        chart = self.env.ref('nffcd_system_docs.doc_funding_sector_chart')
        self.assertEqual(chart.parent_id, section)
        for text in ['7 أرقام', 'مش بيستورد', 'دليل المؤسسة الموحد', 'تمويل الجمعيات ← دليل حسابات القطاع',
                     'حساب النظام', 'مدير الحسابات بس', 'الأحمر', '457005', 'مخصومة من الأصل']:
            self.assertIn(text, str(chart.body))
        eval_form = self.env.ref('nffcd_system_docs.doc_funding_eval_form')
        self.assertEqual(eval_form.parent_id, section)
        for text in ['برنامج تمويل', 'المقر 10', 'الحركة النقدية 5', '45', 'المرفقات الـ 13', 'غير مستوفى',
                     'المسئول المالي', 'المقر والهيكل', 'إنهاء الزيارة', 'زيارة الدراسة بنموذج التقييم الرسمي']:
            self.assertIn(text, str(eval_form.body))
        followup_form = self.env.ref('nffcd_system_docs.doc_funding_followup_form')
        self.assertEqual(followup_form.parent_id, section)
        for text in ['برنامج تمويل', 'العينة العشوائية', 'عدد المشروعات المنفذة', 'إجمالي تمويلات منصرفة',
                     'كشف تنفيذ الدفعة', 'مستوفى', 'صرف الدفعة', 'بمبلغ', 'إرجاء صرف الدفعة', 'الصرف مؤجل',
                     'دفعات الصرف', 'زيارة المتابعة بالنموذج الرسمي', 'بيتملوا لوحدهم من الكشوف']:
            self.assertIn(text, str(followup_form.body))
        self.assertIn('نموذج متابعة الجمعيات', str(self.env.ref('nffcd_system_docs.doc_funding_followup').body))
        alerts_doc = self.env.ref('nffcd_system_docs.doc_funding_alerts')
        self.assertIn('تنبيه: شيك ضمان مرتد', str(alerts_doc.body))
        self.assertIn('تنبيه: أموال راكدة عند جمعية', str(alerts_doc.body))
        self.assertIn('تنبيه: موعد فات', str(alerts_doc.body))
        deadlines = self.env.ref('nffcd_system_docs.doc_funding_deadlines')
        self.assertEqual(deadlines.parent_id, section)
        for text in ['مدة الإعلان', 'تاريخ نشر الإعلان', 'آخر يوم لدراسة الملف', '45 يوم', 'كشوف التنفيذ',
                     'المواعيد', 'الجمعية صرفت', 'استلمنا الكشوف', 'دفعات الصرف', 'إرسال للجنة']:
            self.assertIn(text, str(deadlines.body))
        lists_doc = self.env.ref('nffcd_system_docs.doc_funding_lists')
        self.assertEqual(lists_doc.parent_id, section)
        for text in ['كشوف التنفيذ', 'جديد', 'إناث', 'زراعي – حرفي – تجاري – خدمي', 'أقل سن للمستفيد',
                     'الرقم القومي', 'ملخص الكشف', 'استلمنا الكشوف', 'اختار العينة من الكشوف',
                     'مستفيدين كشوف التنفيذ']:
            self.assertIn(text, str(lists_doc.body))
        self.assertIn('كشوف التنفيذ بأسماء المستفيدين', str(deadlines.body))
        resched = self.env.ref('nffcd_system_docs.doc_funding_reschedule')
        for text in ['ضم المتأخرات للأصل', 'نسبة العائد السنوية الجديدة %', 'الجدول الجديد', 'السجل']:
            self.assertIn(text, str(resched.body))
        setup = self.env.ref('nffcd_system_docs.doc_funding_setup')
        for text in ['موظف التمويل', 'مدير التمويل', 'مصفوفة الصلاحيات', 'تمويل الجمعيات ← الإعدادات']:
            self.assertIn(text, str(setup.body))
        self.assertEqual((contract | collect | resched | setup).parent_id, section)

    def test_social_care_articles(self):
        section = self.env.ref('nffcd_system_docs.doc_care')
        self.assertEqual(section.parent_id, self.root)
        for text in ['الجهة التابعة', 'الصلاحيات', 'التقييم %', 'الأعداد ونسبة الإشغال']:
            self.assertIn(text, str(section.body))
        inst = self.env.ref('nffcd_system_docs.doc_care_institution')
        for text in ['الرعاية الاجتماعية ← المؤسسات', 'التراخيص والمستندات', 'خطة الإشراف', 'طلب اعتماد',
                     'رجوع للمسودة للتعديل', 'إيقاف', 'تقرير الأداء']:
            self.assertIn(text, str(inst.body))
        visit = self.env.ref('nffcd_system_docs.doc_care_visit')
        for text in ['نموذج التقييم', 'بدء الاستطلاع', 'تسجيل الموقع', 'إنهاء الزيارة', 'اعتماد التقرير', 'تم التنفيذ',
                     'تنتظر الاعتماد']:
            self.assertIn(text, str(visit.body))
        ben = self.env.ref('nffcd_system_docs.doc_care_beneficiary')
        for text in ['الرعاية الاجتماعية ← المستفيدين', 'الرقم القومي', 'دراسة الحالة', 'خروج من المؤسسة']:
            self.assertIn(text, str(ben.body))
        setup = self.env.ref('nffcd_system_docs.doc_care_setup')
        for text in ['لوحة المتابعة', 'نماذج التقييم', 'مصفوفة الصلاحيات', 'اعتماد مؤسسة رعاية']:
            self.assertIn(text, str(setup.body))
        self.assertEqual((inst | visit | ben | setup).parent_id, section)

    def test_legal_articles(self):
        section = self.env.ref('nffcd_system_docs.doc_legal')
        self.assertEqual(section.parent_id, self.root)
        for text in ['60 يوم', 'إحالة للقانونية', 'تسجيل مخالفة', '15 يوم', 'المدير التنفيذي', 'فاتورة واحدة', '113001']:
            self.assertIn(text, str(section.body))
        how = self.env.ref('nffcd_system_docs.doc_legal_violation')
        for text in ['الشئون القانونية ← المخالفات', 'إرسال إنذار', 'انتهت المهلة', 'تمت التسوية', 'طلب فسخ',
                     'اعتماد الفسخ', 'رجوع للمراجعة', 'الملف القانوني']:
            self.assertIn(text, str(how.body))
        setup = self.env.ref('nffcd_system_docs.doc_legal_setup')
        for text in ['موظف الشئون القانونية', 'مدير الشئون القانونية', 'قرار فسخ / إنهاء تعاقد', 'مهلة الإنذار (يوم)']:
            self.assertIn(text, str(setup.body))
        self.assertEqual((how | setup).parent_id, section)

    def test_legal_p4b_articles(self):
        section = self.env.ref('nffcd_system_docs.doc_legal')
        checks = {
            'doc_legal_opinion': ['الشئون القانونية ← طلبات الرأي القانوني', 'استلام الطلب', 'إرسال للاعتماد',
                                  'اعتماد الرأي', 'رأي ملزم', '7 أيام', 'تعديل المذكرة'],
            'doc_legal_case': ['الشئون القانونية ← القضايا', 'أجندة الجلسات', 'تسجيل حكم أول درجة',
                               'تسجيل حكم نهائي', 'إغلاق القضية', 'إرسال للمالية', 'تاريخ حكم أول درجة'],
            'doc_legal_review_reports': ['الفحص القانوني للجمعيات', 'اعتماد قانوني', 'الجمعيات غير الملتزمة',
                                         'المخاطر القانونية', 'تحليلي قضايا الجمعيات', '500 ألف'],
            'doc_legal_complaint': ['الشئون القانونية ← الشكاوى والتحقيق', 'بدء التحقيق', 'إنهاء التحقيق',
                                    'محاضر التحقيق', 'إحالة إلى مخالفة', 'إحالة إلى قضية',
                                    'جهة / شخص من خارج المؤسسة'],
            'doc_legal_case_departments': ['الشئون القانونية ← قضايا إدارتي', 'الإدارة صاحبة الموضوع',
                                           'الإدارات المشاركة', 'طلبات الإدارات', 'إرسال الإفادة'],
        }
        for xmlid, texts in checks.items():
            article = self.env.ref('nffcd_system_docs.%s' % xmlid)
            self.assertEqual(article.parent_id, section)
            for text in texts:
                self.assertIn(text, str(article.body))

    def test_governance_articles(self):
        section = self.env.ref('nffcd_system_docs.doc_gov')
        self.assertEqual(section.parent_id, self.root)
        for text in ['مجلس الأمناء', 'أمين السر', 'أكثر من نصف الأعضاء', 'اعتماد المحضر', 'اجتماع رقم 1']:
            self.assertIn(text, str(section.body))
        how = self.env.ref('nffcd_system_docs.doc_gov_meeting')
        for text in ['الحوكمة ← الاجتماعات', 'إرسال الدعوة', 'بدء الاجتماع', 'بالإنابة', 'إنهاء الاجتماع',
                     'محاضر تنتظر اعتمادي', 'تعديل المحضر', 'الخطوة الجاية']:
            self.assertIn(text, str(how.body))
        setup = self.env.ref('nffcd_system_docs.doc_gov_setup')
        for text in ['الحوكمة ← الإعدادات ← المجالس واللجان', 'عضو مجلس', 'أمين سر المجلس', 'مدير الحوكمة',
                     'قاعدة التصويت', 'صوت الرئيس مرجح عند التعادل']:
            self.assertIn(text, str(setup.body))
        self.assertEqual((how | setup).parent_id, section)
        self.assertIn('إضافة قرار', str(how.body))

    def test_governance_resolution_articles(self):
        section = self.env.ref('nffcd_system_docs.doc_gov')
        self.assertIn('BRD/2026/0001', str(section.body))
        vote = self.env.ref('nffcd_system_docs.doc_gov_resolution')
        for text in ['إضافة قرار', 'فتح التصويت', 'النصاب مكتمل', 'المسؤول عن التنفيذ', 'موعد التنفيذ',
                     'التصويت مفتوح: اختار صوتك', 'قرارات تنتظر صوتي', 'سجله نيابة عنه', 'إغلاق التصويت',
                     'صوت الرئيس مرجح عند التعادل', 'الممتنع يُحسب رافض', 'بالإجماع', 'طباعة المحضر']:
            self.assertIn(text, str(vote.body))
        follow = self.env.ref('nffcd_system_docs.doc_gov_followup')
        for text in ['قيد التنفيذ', 'متأخر', 'تم التنفيذ', 'الحوكمة ← القرارات', 'قرارات مسؤول عنها',
                     'الإدارة المسؤولة']:
            self.assertIn(text, str(follow.body))
        self.assertEqual((vote | follow).parent_id, section)
        self.assertEqual(section.child_ids.sorted('sequence').mapped('sequence')[:3], [10, 20, 30])

    def test_governance_memo_article(self):
        section = self.env.ref('nffcd_system_docs.doc_gov')
        self.assertIn('MEMO/2026/0001', str(section.body))
        memo = self.env.ref('nffcd_system_docs.doc_gov_memo')
        self.assertEqual(memo.parent_id, self.env.ref('nffcd_system_docs.doc_office'))
        for text in ['الحوكمة ← مذكرات العرض', 'نوع المذكرة', 'إرسال للمكتب الفني', 'رأي المكتب الفني',
                     'عرض على المدير', 'اعتماد', 'تحويل إلى إدارة', 'رفض', 'استيضاح', 'ملاحظة المدير',
                     'مسؤول المتابعة', 'موعد التنفيذ', 'متأخرة', 'نتيجة التنفيذ', 'إغلاق', 'تنتظر قراري',
                     'مذكراتي', 'متابعتي', 'مطلوب توضيح', 'طباعة المذكرة']:
            self.assertIn(text, str(memo.body))
        setup = self.env.ref('nffcd_system_docs.doc_gov_setup')
        for text in ['مكتب المدير التنفيذي', 'المدير التنفيذي', 'موظف عادي', 'مذكرة عرض']:
            self.assertIn(text, str(setup.body))

    def test_governance_budget_article(self):
        section = self.env.ref('nffcd_system_docs.doc_gov')
        art = self.env.ref('nffcd_system_docs.doc_gov_budget')
        self.assertEqual(art.parent_id, section)
        for text in ['يعتمد الموازنة', 'رفع للمجلس', 'بند موازنة جديد', 'إضافة قرار', 'صادر', 'اعتمدها المجلس',
                     'رفضها المجلس', 'اتغيرت بعد اعتماد المجلس', 'تأكيد', 'قرار المجلس',
                     'المحاسبة ← المحاسبة ← التخطيط والتكاليف ← الميزانيات']:
            self.assertIn(text, str(art.body))
        self.assertIn('رفع للمجلس', str(self.env.ref('nffcd_system_docs.doc_budget_create').body))
        self.assertIn('يعتمد الموازنة', str(self.env.ref('nffcd_system_docs.doc_gov_setup').body))

    def test_governance_policy_article(self):
        section = self.env.ref('nffcd_system_docs.doc_gov')
        self.assertIn('السياسات واللوائح', str(section.body))
        self.assertNotIn('جاية في المراحل الجاية', str(section.body))
        art = self.env.ref('nffcd_system_docs.doc_gov_policy')
        self.assertEqual(art.parent_id, section)
        for text in ['الحوكمة ← السياسات واللوائح', 'رفع للاعتماد', 'موافقة وعرض على المجلس', 'بند سياسة جديد',
                     'سبب الرفض', 'إضافة قرار', 'صادر', 'سارية', 'ملغاة', 'إصدار جديد', 'كل الإصدارات',
                     'الإصدارات الملغاة', 'تنتظر موافقتي', 'إلغاء السياسة', 'تاريخ السريان', 'طباعة']:
            self.assertIn(text, str(art.body))
        self.assertIn('سياسة / لائحة', str(self.env.ref('nffcd_system_docs.doc_gov_setup').body))

    def test_governance_deviation_article(self):
        section = self.env.ref('nffcd_system_docs.doc_gov')
        self.assertIn('DEV/2026/0001', str(section.body))
        art = self.env.ref('nffcd_system_docs.doc_gov_deviation')
        self.assertEqual(art.parent_id, section)
        for text in ['الحوكمة ← الانحرافات', 'تسجيل البلاغ', 'بلاغ انحراف جديد', 'رأي المكتب الفني', 'عرض على المدير',
                     'قرار تصحيحي مطلوب', 'القرار التصحيحي', 'اعتماد القرار التصحيحي', 'حفظ بدون تصحيح',
                     'المسؤول عن التصحيح', 'موعد التصحيح', 'نتيجة التصحيح', 'إغلاق', 'متأخر', 'تأخير',
                     'بلاغاتي', 'عندي للتصحيح', 'تنتظر قرار المدير', 'عند المكتب الفني']:
            self.assertIn(text, str(art.body))
        self.assertIn('مدير', str(self.env.ref('nffcd_system_docs.doc_gov_setup').body))
        self.assertIn('الانحرافات', str(self.env.ref('nffcd_system_docs.doc_gov_setup').body))

    def test_governance_letter_article(self):
        art = self.env.ref('nffcd_system_docs.doc_gov_letter')
        self.assertEqual(art.parent_id, self.env.ref('nffcd_system_docs.doc_office'))
        for text in ['الحوكمة ← الوارد والصادر ← الوارد', 'تسجيل الوارد', 'تسجيل الصادر', 'IN/2026/0001',
                     'OUT/2026/0001', 'التأشيرة', 'الجهات المحول لها', 'تحويل للإدارات', 'استلام',
                     'عندي للاستلام', 'خطاب وارد محول لإدارتك', 'الإدارة المصدرة', 'مذكرة العرض']:
            self.assertIn(text, str(art.body))

    def test_governance_archive_article(self):
        art = self.env.ref('nffcd_system_docs.doc_gov_archive')
        self.assertEqual(art.parent_id, self.env.ref('nffcd_system_docs.doc_office'))
        for text in ['الحوكمة ← الأرشيف الإلكتروني', 'ARC/2026/00001', 'رقم الصندوق / الملف', 'الصورة الممسوحة',
                     'كعوب الشيكات 5 سنين', 'حفظ دائم', 'احفظ لحد', 'أرشفة', 'فتح في الأرشيف',
                     'انتهت مدة الحفظ', 'طلب إتلاف', 'اعتماد الإتلاف', 'رفض الإتلاف', 'سبب / محضر الإتلاف']:
            self.assertIn(text, str(art.body))

    def test_governance_strategy_article(self):
        art = self.env.ref('nffcd_system_docs.doc_gov_strategy')
        self.assertEqual(art.parent_id, self.env.ref('nffcd_system_docs.doc_gov'))
        for text in ['خطة استراتيجية', 'من سنة / إلى سنة', 'تم الاطلاع', 'الاطلاع على الخطة', 'نسبة التنفيذ',
                     'لوحة المدير التنفيذي', 'نسخ للسنة الجاية', 'مقترح استراتيجي', 'برنامج / مشروع / توسع',
                     'رفع للمجلس', 'مجلس الأمناء', 'وافق المجلس', 'رفض المجلس', 'الحوكمة ← مذكرات العرض']:
            self.assertIn(text, str(art.body))

    def test_governance_memo_assignment_article(self):
        art = self.env.ref('nffcd_system_docs.doc_gov_memo_assignment')
        self.assertEqual(art.parent_id, self.env.ref('nffcd_system_docs.doc_office'))
        for text in ['توزيع التكليفات', 'إصدار التكليفات', 'تم التنفيذ', 'بانتظار مستندات', 'مرفقات الإثبات',
                     'اعتماد التكليفات وإغلاق الملف', 'الحوكمة ← متابعة التكليفات', 'المكتب الفني', 'لوحة العمل', 'حافظات العرض', 'الأرشيف',
                     'وارد جديد', 'تحت التجهيز', 'بانتظار القرار', 'تكليفات متأخرة', 'موضوعات تحتاج إجراء',
                     'آخر القرارات', 'المشكلة', 'الحل']:
            self.assertIn(text, str(art.body))
        memo = self.env.ref('nffcd_system_docs.doc_gov_memo')
        for text in ['توزيع التكليفات', 'إصدار التكليفات', 'اعتماد التكليفات وإغلاق الملف', 'وارد', 'فحص']:
            self.assertIn(text, str(memo.body))

    def test_governance_office_cycle_article(self):
        """G6: paper decision recorded by the technical office."""
        art = self.env.ref('nffcd_system_docs.doc_gov_office_cycle')
        self.assertEqual(art.parent_id, self.env.ref('nffcd_system_docs.doc_office'))
        for text in ['طباعة حافظة العرض', 'تسجيل قرار المدير', 'صورة القرار الموقّع', 'قبول مع إرسال نسخ',
                     'إبداء رأي', 'إرسال الرد', 'إرسال المستندات', 'موافقة مدير الإدارة', 'عند المدير ورقيًا',
                     'متابعة الإدارات', 'الملف الكبير', 'إمتى تعملها', 'لو ظهرت مشكلة',
                     'action-nffcd_governance.action_gov_office_files', 'رقم الإحالة', 'رقم الرد', 'REF/', 'REP/',
                     'طلبات الاستكمال', 'ردود الإحالات', 'البت', 'ردود الإدارات',
                     'action-nffcd_governance.action_gov_office_replies']:
            self.assertIn(text, str(art.body))
        self.assertIn('تسجيل قرار المدير', str(self.env.ref('nffcd_system_docs.doc_office').body))

    def test_office_section_workflow(self):
        office = self.env.ref('nffcd_system_docs.doc_office')
        self.assertEqual(office.parent_id, self.env.ref('nffcd_system_docs.doc_root'))
        for xid in ['doc_gov_memo', 'doc_gov_memo_assignment', 'doc_gov_letter', 'doc_gov_archive', 'doc_gov_tech_office']:
            self.assertEqual(self.env.ref('nffcd_system_docs.' + xid).parent_id, office, xid)
        for text in ['office_flow.png', 'الدورة الكاملة خطوة بخطوة', 'تسجيل الوارد', 'إرسال للمكتب الفني',
                     'رأي المكتب الفني', 'عرض على المدير', 'حافظات العرض', 'إصدار التكليفات', 'تم التنفيذ',
                     'اعتماد التكليفات وإغلاق الملف', 'أرشفة', 'لوحة العمل', 'مين بيعمل إيه']:
            self.assertIn(text, str(office.body))
        memo = self.env.ref('nffcd_system_docs.doc_gov_memo')
        for text in ['مسار الاعتماد', 'طلب اعتماد', 'مكتب المدير التنفيذي', 'بانتظار اعتمادي',
                     'الصلاحيات ← الإعدادات ← مصفوفة الصلاحيات', 'كارت <b>مذكرة عرض</b>', 'تعديل السياسة', 'الإعدادات ← المستخدمون']:
            self.assertIn(text, str(memo.body))
        self.assertIn('مسار الاعتماد', str(office.body))
        self.assertIn('بيظهر كارتها أول ما الشركة', str(self.env.ref('nffcd_system_docs.doc_authority').body))

    def test_governance_tech_office_article(self):
        art = self.env.ref('nffcd_system_docs.doc_gov_tech_office')
        self.assertEqual(art.parent_id, self.env.ref('nffcd_system_docs.doc_office'))
        for text in ['المكتب الفني', 'المتابعة', 'نظم المعلومات', 'كاميرات المراقبة', 'الوصف الوظيفي',
                     'مؤقت - المكتب الفني', 'الموظفون ← الأقسام', 'الصيانة ← الصيانة ← طلبات الصيانة',
                     'أعضاء الفريق', 'مسئول تسجيل وتوزيع البوسطة']:
            self.assertIn(text, str(art.body))

    def test_governance_statute_article(self):
        art = self.env.ref('nffcd_system_docs.doc_gov_statute')
        self.assertEqual(art.parent_id, self.env.ref('nffcd_system_docs.doc_gov'))
        for text in ['قرار خاص (75%)', '75% من كل أعضاء المجلس', 'بداية الدورة', 'نهاية الدورة',
                     'الحوكمة ← الإعدادات ← المجالس واللجان', 'الاجتماع السنوي', 'تقرير مراقب الحسابات',
                     '31/10', 'فتح التصويت', 'إرسال الدعوة', 'النظام الأساسي']:
            self.assertIn(text, str(art.body))

    def test_governance_kpi_article(self):
        section = self.env.ref('nffcd_system_docs.doc_gov')
        self.assertIn('لوحة المدير التنفيذي', str(section.body))
        art = self.env.ref('nffcd_system_docs.doc_gov_kpi')
        self.assertEqual(art.parent_id, section)
        for text in ['الحوكمة ← المؤشرات', 'المستهدف السنوي', 'مسؤول الإدخال', 'الفعلي الشهري', 'على المسار',
                     'تحت الملاحظة', 'متأخر', 'نسخ للسنة الجاية', 'الحوكمة ← التقارير ← لوحة المدير التنفيذي',
                     'تحديث', 'تنفيذ القرارات', 'حالة المذكرات', 'أداء المدير التنفيذي', 'تقرير الانحرافات',
                     'تقرير المؤشرات', 'الموازنة مقابل الفعلي', 'طريقة الحساب']:
            self.assertIn(text, str(art.body))
        self.assertIn('المؤشرات والتقارير', str(self.env.ref('nffcd_system_docs.doc_gov_setup').body))
        rep = self.env.ref('nffcd_system_docs.doc_gov_reports')
        self.assertEqual(rep.parent_id, section)
        for text in ['السنة المالية', 'ربع سنوي', 'طباعة التقرير', 'تقرير الأداء الدوري', 'إعداد تقرير للمجلس',
                     'تقرير أداء للمجلس', 'تقرير الربع للمجلس', 'عرض على المدير', 'جدول أعمال', 'يعتمد الموازنة']:
            self.assertIn(text, str(rep.body))

    def test_governance_final_pass_texts(self):
        meeting = str(self.env.ref('nffcd_system_docs.doc_gov_meeting').body)
        for text in ['بنود مؤجلة', 'بند موازنة أو سياسة ما اتقررش', 'الأعضاء الحاليين']:
            self.assertIn(text, meeting)
        self.assertIn('بيتنقل لوحده للاجتماع الجاي', str(self.env.ref('nffcd_system_docs.doc_gov_budget').body))
        policy = str(self.env.ref('nffcd_system_docs.doc_gov_policy').body)
        self.assertIn('بيتنقل لوحده للاجتماع الجاي', policy)
        self.assertIn('ميقدرش يعدلها', policy)

    def test_demo_tour_and_whats_new(self):
        tour = self.env.ref('nffcd_system_docs.doc_demo_tour')
        self.assertEqual(tour.parent_id, self.env.ref('nffcd_system_docs.doc_start'))  # under «ابدأ هنا» since item 2
        for text in ('بانتظار اعتمادي', 'طلبات فريقي', 'اعتماد تجاوز الموازنة', 'تفعيل التصنيع للجهة',
                     'احتساب الأقساط', 'طلب فسخ', 'اعتماد التقرير'):
            self.assertIn(text, str(tour.body))
        new = self.env.ref('nffcd_system_docs.doc_whats_new_20261130')
        self.assertIn('عرض سريع للنظام', str(new.body))

    def test_quick_wins_articles(self):
        ref = lambda xid: self.env.ref('nffcd_system_docs.' + xid)
        section = ref('doc_qw_admin_hr')
        self.assertEqual(section.parent_id, self.root)
        expected = {
            'doc_qw_fleet': ('doc_qw_admin_hr', ['الأسطول ← الأسطول ← الأسطول', 'الأسطول ← الأسطول ← الخدمات']),
            'doc_qw_maintenance': ('doc_qw_admin_hr', ['الصيانة ← الصيانة ← طلبات الصيانة', 'فريق الصيانة', 'متكرر']),
            'doc_qw_leave': ('doc_qw_admin_hr', ['الإجازات ← إجازاتي ← طلبات الإجازة', 'المدير المباشر',
                                                 'الإجازات ← الإدارة ← المخصصات', 'موافقة']),
            'doc_qw_attendance': ('doc_qw_admin_hr', ['الحضور ← حضوري', 'الحضور ← وضع الكشك']),
            'doc_qw_period_close': ('doc_accounting', ['المحاسبة ← المحاسبة ← جاري الإغلاق ← إقفال الفترة',
                                                       'إقفال الفترة', 'إعادة فتح', 'السنين 2024/2025 و2025/2026 و2026/2027']),
            'doc_qw_bank_import': ('doc_accounting', ['كشف بنك - القالب الموحد', 'استيراد كشف الحساب',
                                                      'المحاسبة ← المحاسبة ← التسوية ← التسوية البنكية']),
            'doc_qw_scrap_store': ('doc_warehouse', ['مخزن الكهنة', 'تحويل للكهنة', 'مخلفات التصنيع']),
            'doc_mrp_waste': ('doc_mrp', ['هالك المخزون', 'المخزون ← إعداد التقارير ← تقرير الهالك',
                                          'التصنيع ← العمليات ← أوامر التصنيع', 'سبب التحويل إلى مخلفات تصنيع',
                                          'فروق جرد', 'تكلفة الإنتاج تحت التشغيل', 'مصروف مستلزمات مستهلكة',
                                          'كل فئات الأصناف']),
            'doc_qw_stock_count': ('doc_warehouse', ['المخزون ← العمليات ← التعديلات ← الجرد بالاعتماد',
                                                     'تحميل رصيد المخزن', 'إرسال للاعتماد', 'مدير المخازن', 'الجرد المادي» الافتراضية في أودو مقفولة',
                                                     'رئيس لجنة الجرد', 'محضر اللجنة الموقّع']),
            'doc_w2_store_forms': ('doc_warehouse', ['إذن مخزن (صرف / إضافة / ارتجاع)', 'تبرعات عينية',
                                                     'المخزون ← العمليات ← دفتر العهدة', 'أمين العهدة', '30/6']),
            'doc_qw_vendor_approval': ('doc_purchase', ['اعتماد المورد', 'سجل تجاري', 'بطاقة ضريبية', 'إيقاف المورد']),
            'doc_funding_request': ('doc_funding', ['تمويل الجمعيات ← الجمعيات', 'تمويل الجمعيات ← طلبات التمويل',
                                                    'إرسال للدراسة', 'مسودة عقد', 'رجوع «جديد» للتعديل', 'ينتهي قريباً',
                                                    'تمويل الجمعيات ← أنواع المستندات']),
            'doc_funding_visit_committee': ('doc_funding', ['تمويل الجمعيات ← الزيارات الميدانية', 'زيارة ميدانية',
                                                            'تسجيل الموقع', 'إنهاء الزيارة', 'التعامل السابق',
                                                            'إرسال للجنة', 'محضر اللجنة', 'إرسال القرار للاعتماد',
                                                            'اعتماد القرار', 'رفض القرار', 'مؤجل حتى',
                                                            'تمويل الجمعيات ← بنود الزيارة']),
            'doc_funding_followup': ('doc_funding', ['زيارة المتابعة', 'دفعة جديدة', 'إيقاف', 'الصرف موقوف', 'مخالفة تنفيذ',
                                                     'إنهاء الزيارة', 'زيارات المتابعة', 'صرف دفعة',
                                                     'تمويل الجمعيات ← الزيارات الميدانية']),
            'doc_funding_closing': ('doc_funding', ['مراجعة الإغلاق', 'تقرير الإغلاق', 'مؤهلة لتمويل جديد',
                                                    'غير مؤهلة', 'إنهاء المراجعة', 'الأهلية لتمويل جديد',
                                                    'التعامل السابق', 'مراجعات الإغلاق', 'يُستخدم في']),
            'doc_funding_alerts': ('doc_funding', ['تمويل الجمعيات ← التنبيهات', 'تنبيه: قسط متأخر',
                                                   'تنبيه: زيارة متأخرة', 'تنبيه: مستند ناقص أو منتهي',
                                                   'تنبيه: مخالفة تنفيذ', 'عليها تنبيه', 'بيتقفل لوحده',
                                                   'تنبيه: عقد متعثر', 'مدير التمويل', 'ينتهي قريباً']),
            'doc_qw_funding_aging': ('doc_funding', ['تمويل الجمعيات ← أعمار المتأخرات', 'متعثر', '60 يوم']),
            'doc_funding_reports': ('doc_funding', ['تمويل الجمعيات ← تقارير', 'الصرف', 'المتابعة الميدانية', 'التحصيل',
                                                    'المحفظة حسب المحافظة', 'أداء الجمعيات', 'الأثر الاجتماعي',
                                                    'عدد المستفيدين', 'نسبة التحصيل %', 'المحافظة']),
            'doc_qw_legal_contracts': ('doc_legal', ['الشئون القانونية ← سجل العقود', 'قارب على الانتهاء', 'تجديد', 'إنهاء العقد']),
        }
        for xid, (parent, texts) in expected.items():
            art = ref(xid)
            self.assertEqual(art.parent_id, ref(parent), xid)
            for text in texts:
                self.assertIn(text, _plain(art.body), '%s: %s' % (xid, text))

    def test_mfg_estimate_articles(self):
        body = str(self.env.ref('nffcd_system_docs.doc_mrp_estimate').body)
        for text in ['مقايسة', 'اعتماد المقايسة', 'تعديل المقايسة', 'إشراف خارجي ١٠٪', 'ضميمة ٢٠٪', 'عائد ٥٪',
                     'المبيعات ← الطلبات ← المقايسات', 'إيصال تسليم مشغولات', 'المشكلة / الحل']:
            self.assertIn(text, body)
        setup = str(self.env.ref('nffcd_system_docs.doc_mrp_estimate_setup').body)
        self.assertIn('مقايسة تصنيع', setup)
        self.assertIn('الأجور الخارجية', str(self.env.ref('nffcd_system_docs.doc_mrp_percent').body))
        approve = str(self.env.ref('nffcd_system_docs.doc_mrp_estimate_approve').body)
        for text in ['مدير المركز', 'الصلاحيات ← بانتظار اعتمادي', '«اعتماد»', '«رفض»', 'تفويضاتي']:
            self.assertIn(text, approve)

    def test_p12_advance_wht_article(self):
        body = _plain(self.env.ref('nffcd_system_docs.doc_p12_advance_wht').body)
        for text in ['السلفة المؤقتة', 'خصم تحت حساب الضريبة 1%', 'شيكات السلف', 'دفع فاتورة من السلفة', 'رد الباقي للبنك',
                     'دفتر النقدية', 'فروق نقدية', 'التنبيهات التلقائية']:
            self.assertIn(text, body)

    def test_p12_vouchers_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_p12_vouchers').body)
        for text in ['إذن صرف بنك', 'بيان تسوية السلفة', 'توقيعات الشيكات', 'التوقيع الأول',
                     'المحاسبة ← التهيئة ← المحاسبة ← دفاتر اليومية', 'المتبقي على المندوب']:
            self.assertIn(text, body)

    def test_p2a2_purchase_forms_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_purchase_forms').body)
        for text in ['عرض أسعار', 'أمر توريد', 'مذكرة الترسية', 'محضر شراء (بدون فواتير رسمية)',
                     'خطاب مستندات الشيك', 'حدود طرق الشراء (لائحة المشتريات)', 'ممنوع تجزئة الشراء']:
            self.assertIn(text, body)

    def test_p12_donation_fields_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_p12_donation_fields').body)
        for text in ['التصنيف الشرعي', 'فاعل خير', 'الحد الأقصى للتبرع النقدي', 'إيصال تبرع',
                     'المحاسبة ← التبرعات ← التبرعات', 'المشكلة / الحل']:
            self.assertIn(text, body)

    def test_p12_fundraising_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_p12_fundraising').body)
        for text in ['ترخيص جمع المال', 'حالة الصنف', 'محضر تلقي وتقييم تبرعات عينية', 'عن طريق فريق التنمية',
                     'المحاسبة ← التبرعات ← تقرير تنمية الموارد', '12%', '45%', 'المشكلة / الحل']:
            self.assertIn(text, body)

    def test_p12_donation_circulars_article(self):
        """P1-2 D1–D7: circulars 2026 article, 5-part tasks, glossary terms, day-5 alert."""
        ref = lambda xid: self.env.ref('nffcd_system_docs.' + xid)
        body = str(ref('doc_p12_donation_circulars').body)
        for text in ['منشور 6/2026', '150 ج', 'مش طبي', '2027/1/1', 'محضر تلقي وتقييم تبرعات خدمية',
                     'المحاسبة ← التبرعات ← التبرعات الخدمية', 'سبب إلغاء الإيصال', 'تبرع تلقائي',
                     'بالمؤسسة والشهر', 'عمود «<b>خدمي</b>»', 'تبرع إنشاءات', 'عيني + نقدي + خدمي + إنشاءات', 'دفتر الأمن على البوابة', 'ميزان على البوابة',
                     'الصلاحيات ← اللجان ← اللجان', 'أسعار التبرعات المعتمدة', 'المشكلة / الحل']:
            self.assertIn(text, body)
        for part in ['إمتى تعملها', 'الخطوات', 'افتح الشاشة', 'النتيجة', 'لو ظهرت مشكلة']:
            self.assertGreaterEqual(body.count(part), 5, part)
        glossary = str(ref('doc_acc_glossary').body)
        for key in ['g-approved_price', 'g-service_donation', 'g-receipt_shift', 'g-value_proof',
                    'g-auto_donation', 'g-rd_statement']:
            self.assertIn('id="%s"' % key, glossary)
        self.assertIn('قبل يوم 5', str(ref('doc_acc_alerts').body))

    def test_hr_payroll_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_hr_payroll').body)
        for text in ['الأجر التأميني', 'مش مؤمن عليه', 'المرتبات ← قسيمات المرتب', 'احسب الورقة',
                     'المرتبات ← دفعات المرتب', 'المشكلة / الحل']:
            self.assertIn(text, body)

    def test_hr_s2_s5_articles(self):
        checks = {
            'doc_hr_hiring_file': ['تاريخ بدء العقد', 'ملف التعيين', 'إقرار استلام عمل', 'بإيدها'],
            'doc_hr_recruitment': ['موافقة المدير التنفيذي', 'محضر نتيجة اختبار', 'القائمون بالمقابلات', 'المشكلة / الحل'],
            'doc_hr_mission': ['مأمورية', 'مصروفات المأمورية', 'الإيصالات', 'نموذج مأمورية'],
            'doc_hr_transfer': ['نقل عامل', 'تنفيذ النقل', 'طباعة الأمر', 'أوامر النقل'],
            'doc_hr_appraisal': ['تقارير الكفاءة', 'إرسال للمدير التنفيذي', 'طباعة التقرير', '100 درجة'],
            'doc_hr_penalty': ['إحالة للتحقيق', 'اعتماد الجزاء', '5 أيام', 'طباعة القرار'],
            'doc_hr_exit': ['30 يوم', 'إخلاء الطرف', 'الشئون القانونية', 'طباعة إخلاء الطرف'],
            'doc_hr_funding_pay': ['مستحقات التمويل', '125', 'إضافة على المرتب', '95%'],
            'doc_fleet_fuel_trip': ['كروت الوقود', 'أوامر الحركة', 'تم المشوار', 'دفتر حركة السيارات'],
            'doc_hr_volunteer': ['تكليف ببرنامج', 'شهادة إتمام', 'اعتماد الشهادة', 'انتهاء التطوع'],
            'doc_hr_attendance_lateness': ['نموذج إكسل لاستيراد الحضور والانصراف', 'سماح 15 دقيقة', 'جزاءات التأخير', 'لوائح التأخير', 'المشكلة / الحل'],
        }
        for xmlid, texts in checks.items():
            body = str(self.env.ref('nffcd_system_docs.' + xmlid).body)
            for text in texts:
                self.assertIn(text, body, '%s: %s' % (xmlid, text))

    def test_warehouse_item_coding_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_warehouse_item_coding').body)
        for text in ['بادئة الكود', 'RM-0001', 'طلبات الصرف ← طلب صنف جديد', 'إرسال للجنة التكويد',
                     'اعتماد وتكويد', 'المخزون ← الإعدادات ← الفئات', 'المشكلة / الحل']:
            self.assertIn(text, body)

    def test_p1_budget_department_report_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_budget_dept_report').body)
        for text in ['المحاسبة ← إعداد التقارير ← الإدارة ← الميزانية مقابل الفعلي حسب الإدارة',
                     'طباعة ← تقرير الميزانية حسب الإدارة', 'المرحّلة', 'التوزيع التحليلي', 'المشكلة / الحل']:
            self.assertIn(text, body)

    def test_mrp_qc_approval_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_mrp_qc_approval').body)
        for text in ['فحص جودة أمر تشغيل', 'طلب فحص الجودة', 'ينتج', 'الجودة سليمة (اعتماد)', 'رفض الجودة',
                     'التصنيع ← أوامر التصنيع', 'MFG_QC_28', 'المشكلة / الحل']:
            self.assertIn(text, body)

    def test_eng_projects_article(self):
        art = self.env.ref('nffcd_system_docs.doc_mrp_eng_projects')
        for text in ['المشروع ← المشروعات الهندسية', 'اطلب الاعتماد الفني', 'أمر شراء للمقاول', 'استلام ابتدائي',
                     'تمت معالجة الملاحظات', 'تسليم الأصل', 'التأمين المحجوز',
                     'المحاسبة ← التهيئة ← فئات الأصول']:
            self.assertIn(text, art.body)

    def test_printing_letterhead_lines(self):
        art = self.env.ref('nffcd_system_docs.doc_companies')
        for text in ['كل المطبوعات بالعربي', 'نموذج أودو الافتراضي متخفي', 'الإعدادات ← الشركات ← الشركة', 'تفاصيل الشركة']:
            self.assertIn(text, art.body)

    def test_guide_diagrams(self):
        """Each guide diagram <img> is in its article body and the PNG ships with the module."""
        from odoo.tools.misc import file_path
        pairs = [
        ('doc_purchase', 'purchase_cycle'),
        ('doc_receipt_committee', 'purchase_receipt'),
        ('doc_bills_payments', 'purchase_bill_pay'),
        ('doc_warehouse_issue', 'warehouse_issue'),
        ('doc_qw_stock_count', 'warehouse_count'),
        ('doc_warehouse_asmarat', 'warehouse_asmarat'),
        ('doc_mrp_estimate', 'mrp_estimate'),
        ('doc_mrp_flow', 'mrp_flow'),
        ('doc_mrp_qc_approval', 'mrp_qc'),
        ('doc_accounting', 'accounting_levels'),
        ('doc_pdc', 'accounting_pdc'),
        ('doc_p12_advance_wht', 'accounting_advance'),
        ('doc_sister_support', 'accounting_sister'),
        ('doc_budget', 'budget_steps'),
        ('doc_companies', 'companies_structure'),
        ('doc_admin_errors', 'admin_errors'),
        ('doc_funding', 'funding_lifecycle'),
        ('doc_funding_visit_committee', 'funding_request_stages'),
        ('doc_funding_late_fee', 'funding_late_fee'),
        ('doc_care', 'care_steps'),
        ('doc_care_visit', 'care_visit'),
        ('doc_legal', 'legal_violation'),
        ('doc_legal_opinion', 'legal_opinion'),
        ('doc_legal_case', 'legal_case'),
        ('doc_gov_meeting', 'gov_meeting'),
        ('doc_gov_resolution', 'gov_resolution'),
        ('doc_gov_memo', 'gov_memo'),
        ('doc_office', 'office_flow'),
        ('doc_hr_recruitment', 'hr_recruitment'),
        ('doc_hr_payroll', 'hr_payroll'),
        ('doc_fleet_fuel_trip', 'hr_trip'),
        ('doc_exhibitions_sell', 'exhibitions_daily'),
        ('doc_exhibitions_transfer', 'exhibitions_transfer'),
        ]
        for xmlid, slug in pairs:
            src = '/nffcd_system_docs/static/img/diagrams/%s.png' % slug
            self.assertIn(src, str(self.env.ref('nffcd_system_docs.' + xmlid).body), xmlid)
            self.assertTrue(file_path('nffcd_system_docs/static/img/diagrams/%s.png' % slug), slug)

    def test_alternatives_item_award_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_alternatives').body)
        for text in ['ومش بتتقسم بين الموردين', 'إجمالي العرض', 'أقل إجمالي', 'ناقص N صنف',
                     'ترسية بالبند', 'اختيار', 'أمر شراء لكل مورد فايز']:
            self.assertIn(text, body)
        self.assertNotIn('توزيع الكميات', body)

    def test_home_screen_article(self):
        body = str(self.env.ref('nffcd_system_docs.doc_home_screen').body)
        for text in ['خدماتي', 'مدير النظام بس', 'التطبيقات الأساسية', 'مفيش سحب وإفلات']:
            self.assertIn(text, body)

    def test_committee_engine_article(self):
        art = self.env.ref('nffcd_system_docs.doc_committees_engine')
        self.assertEqual(art.parent_id, self.env.ref('nffcd_system_docs.doc_purchase'))
        for text in ['الصلاحيات ← اللجان ← اللجان', 'اعتماد التشكيل', 'تغيير عضو', 'سبب التغيير',
                     'إرسال للاعتماد', 'أعضاء اللجنة وقت القرار', 'تغييرات الأعضاء', 'القرارات والمحاضر']:
            self.assertIn(text, str(art.body))
        self.assertIn('حفظ وطباعة المحضر', str(self.env.ref('nffcd_system_docs.doc_pricing_committee').body))
        self.assertIn('لجنة الجرد', str(self.env.ref('nffcd_system_docs.doc_qw_stock_count').body))

    def test_accounting_glossary_links_alerts(self):
        """Accounting guide: glossary anchors, «افتح الشاشة» links resolve, alerts on their own page."""
        import re
        ref = lambda xid: self.env.ref('nffcd_system_docs.' + xid)
        acc = ref('doc_accounting')
        glossary, alerts = ref('doc_acc_glossary'), ref('doc_acc_alerts')
        self.assertEqual(glossary.parent_id, self.root)  # top-level since the role layout (item 2)
        self.assertEqual(alerts.parent_id, acc)
        self.assertEqual(ref('action_doc_acc_glossary').res_id, glossary.id)
        self.assertEqual(ref('action_doc_acc_alerts').res_id, alerts.id)
        anchors = set(re.findall(r'id="(g-[a-z_]+)"', str(glossary.body)))
        for key in ['g-entry', 'g-journal', 'g-account', 'g-analytic', 'g-settle', 'g-advance', 'g-pdc',
                    'g-cashbox', 'g-post', 'g-draft', 'g-budget', 'g-sharia', 'g-bank_rec', 'g-balance',
                    'g-opening_entry', 'g-catalog', 'g-company_bank', 'g-vat_exempt']:
            self.assertIn(key, anchors)
        articles = acc.child_ids.filtered(lambda a: a != glossary) | acc
        self.assertGreaterEqual(len(articles), 13)
        open_links = 0
        for art in articles:
            body = str(art.body)
            for key in re.findall(r'action_doc_acc_glossary#(g-[a-z_]+)', body):
                self.assertIn(key, anchors, art.name)
            for xmlid in re.findall(r'/odoo/action-([\w.]+)', body):
                if xmlid.split('.')[0] in ('gm_pdc', 'nffcd_settlement', 'om_fiscal_year', 'om_account_reconcile',
                                           'om_account_daily_reports', 'om_account_bank_statement_import',
                                           'eh_account_dynamic_reports', 'nffcd_accounting_enhancement', 'sale', 'stock') \
                        and not self.env['ir.module.module'].search_count(
                            [('name', '=', xmlid.split('.')[0]), ('state', '=', 'installed')]):
                    continue
                self.assertTrue(self.env.ref(xmlid, raise_if_not_found=False), xmlid)
            open_links += body.count('افتح الشاشة')
        self.assertGreaterEqual(open_links, 40)
        text = str(alerts.body)
        for t in ['سوّ السلفة المؤقتة', '30 يوم', '3 شهور', '6 شهور', 'تنبيه أصفر', 'ترخيص', 'بالأحمر',
                  'التعيين كمكتمل', 'مين بيوصله', 'تعمل إيه']:
            self.assertIn(t, text)
        adv = str(ref('doc_p12_advance_wht').body)
        self.assertNotIn('بعد تحويل سلفة', adv)
        self.assertIn('action_doc_acc_alerts', adv)
        self.assertIn('action_doc_acc_glossary', str(acc.body))

    def test_start_roles_tasks_layout(self):
        """Item 2: «ابدأ هنا», one page per role with checklist, every task in the 5-part layout."""
        import re
        ref = lambda xid: self.env.ref('nffcd_system_docs.' + xid)
        start = ref('doc_start')
        self.assertEqual(start.name, 'ابدأ هنا')
        self.assertEqual(self.root.child_ids.sorted('sequence')[:1], start)
        self.assertEqual(ref('doc_home_screen').parent_id, start)
        self.assertEqual(ref('doc_start_basics').parent_id, start)
        roles = ref('doc_role_accountant') | ref('doc_role_storekeeper') | ref('doc_role_purchasing') | ref('doc_role_manager')
        # no role pages: each «شغلك اليومي» sits inside its app section, approvals page 2nd in purchase
        self.assertEqual(roles.mapped('name'), ['شغلك اليومي في المحاسبة', 'شغلك اليومي في المخازن',
                                                'شغلك اليومي في المشتريات', 'الاعتمادات والتفويض'])
        self.assertEqual(roles.mapped('parent_id'), ref('doc_accounting') | ref('doc_warehouse') | ref('doc_purchase'))
        self.assertFalse(self.root.child_ids.filtered(lambda a: a in roles))
        for role in roles[:3]:
            self.assertEqual(role.parent_id.child_ids.sorted('sort_key')[:1], role)
        self.assertEqual(ref('doc_purchase').child_ids.sorted('sort_key')[1:2], roles[3])
        self.assertNotIn('لو انت مدير', _plain(start.body))
        self.assertFalse(start.child_ids & roles)
        self.assertNotIn('اختار دورك', _plain(start.body))
        self.assertIn('شغلك اليومي', _plain(start.body))
        self.assertIn('action_doc_role_manager', str(start.body))
        self.assertLess(ref('doc_purchase').sequence, ref('doc_admin').sequence)
        tasks = roles.child_ids
        self.assertGreaterEqual(len(tasks), 16)
        for role in roles:
            body = str(role.body)
            self.assertIn('o_checklist', body, role.name)
            self.assertIn('جاهز تبدأ', body, role.name)
            self.assertGreaterEqual(len(role.child_ids), 4, role.name)
            for t in role.child_ids:
                self.assertIn('action_' + t.get_external_id()[t.id].split('.')[1], body, t.name)
        for t in tasks:
            text = _plain(t.body)
            pos = [text.find(h) for h in ('إمتى؟', 'الخطوات', 'افتح الشاشة', 'النتيجة', 'لو ظهرت مشكلة')]
            self.assertTrue(all(p >= 0 for p in pos) and pos == sorted(pos), t.name)
            self.assertIn('الحل:', text, t.name)
            for xmlid in re.findall(r'/odoo/action-([\w.]+)', str(t.body)):
                self.assertTrue(self.env.ref(xmlid, raise_if_not_found=False), (t.name, xmlid))
        for art in roles | start | ref('doc_problems') | ref('doc_start_basics'):
            for xmlid in re.findall(r'/odoo/action-(nffcd_system_docs\.[\w]+)', str(art.body)):
                self.assertTrue(self.env.ref(xmlid, raise_if_not_found=False), (art.name, xmlid))
        self.assertIn('الحل', str(ref('doc_problems').body))

    def test_article_feedback(self):
        """Readers rate / ask under any article, see only their own rows; editors see all and answer."""
        art = self.env.ref('nffcd_system_docs.doc_start_basics')
        action = art.with_user(self.reader).action_rate_article()
        self.assertEqual(action['target'], 'new')
        Fb = self.env['nffcd.doc.feedback']
        mine = Fb.with_user(self.reader).with_context(**action['context']).create(
            {'rating': '2', 'kind': 'question', 'comment': 'الخطوة 3 مش واضحة'})
        self.assertEqual(mine.article_id, art)
        Fb.with_user(self.editor).create({'article_id': art.id, 'rating': '4', 'comment': 'تمام'})
        self.assertEqual(Fb.with_user(self.reader).search([('article_id', '=', art.id)]), mine)
        self.assertEqual(Fb.with_user(self.editor).search_count([('article_id', '=', art.id)]), 2)
        art.invalidate_recordset()
        self.assertEqual(art.feedback_count, 2)
        self.assertAlmostEqual(art.rating_avg, 3.0)
        with self.assertRaises(AccessError):
            mine.with_user(self.reader).write({'state': 'done'})
        mine.with_user(self.editor).write({'answer': 'اتعدلت، شكراً'})
        mine.with_user(self.editor).action_done()
        self.assertEqual(mine.state, 'done')
        self.assertIn('اتعدلت', ''.join(mine.message_ids.mapped('body')))

    def test_egypt_taxes_fiscal_year_article(self):
        """Tax review 2026-12-10: all Egyptian taxes, July–June year, «النشاط» wording."""
        taxes = _plain(self.env.ref('nffcd_system_docs.doc_acc_taxes').body)
        for text in ('14%', '1%', '3%', '5%', 'ضريبة الجدول', '1/7 لـ 30/6', 'معفى / غير خاضع 0%', 'تصدير 0%', 'استيراد - قيمة البضاعة 0%', 'قيمة مضافة جمارك 14%'):
            self.assertIn(text, taxes)
        glossary = _plain(self.env.ref('nffcd_system_docs.doc_acc_glossary').body)
        self.assertIn('من 1/7 لـ 30/6', glossary)
        self.assertNotIn('يناير لديسمبر', glossary)
        self.assertIn('النشاط', glossary)
        self.assertIn('اختيار النشاط', _plain(self.env.ref('nffcd_system_docs.doc_accounting').body))

    def test_daily_accounting_section(self):
        """Item 4: «المحاسبة اليومية» — 10 standard-accounting tasks, 5-part layout, real Arabic menu paths."""
        import re
        ref = lambda xid: self.env.ref('nffcd_system_docs.' + xid)
        section = ref('doc_daily_acc')
        self.assertEqual(section.parent_id, ref('doc_accounting'))
        xids = ['doc_da_customer_invoice', 'doc_da_vendor_bill', 'doc_da_payments', 'doc_da_bank', 'doc_da_manual_entry',
                'doc_da_assets', 'doc_da_taxes', 'doc_da_budget', 'doc_da_close', 'doc_da_reports']
        tasks = self.env['nffcd.doc.article'].browse([ref(x).id for x in xids])
        self.assertEqual(section.child_ids.sorted('sequence'), tasks)
        role = str(ref('doc_role_accountant').body)
        Menu = self.env['ir.ui.menu'].with_context(lang='ar_001')
        for xid, t in zip(xids, tasks):
            self.assertIn('action_' + xid, str(section.body), t.name)
            self.assertIn('action_' + xid, role, t.name)
            text = _plain(t.body)
            pos = [text.find(h) for h in ('إمتى؟', 'الخطوات', 'افتح الشاشة', 'النتيجة', 'لو ظهرت مشكلة')]
            self.assertTrue(all(p >= 0 for p in pos) and pos == sorted(pos), t.name)
            self.assertIn('الحل:', text, t.name)
            for xmlid in re.findall(r'/odoo/action-([\w.]+)', str(t.body)):
                self.assertTrue(self.env.ref(xmlid, raise_if_not_found=False), (t.name, xmlid))
            # the «افتح الشاشة» path is the real Arabic menu of that action
            m = re.search(r'<h4>🔗 افتح الشاشة</h4><p><b>([^<(]+?)\s*(?:\(|</b>).*?/odoo/action-([\w.]+)', str(t.body))
            path, act = m.group(1).strip(), self.env.ref(m.group(2))
            menus = Menu.search([('action', '=', '%s,%s' % (act._name, act.id))])
            full = set()
            for mn in menus:
                names, cur = [], mn
                while cur:
                    names.insert(0, cur.name.strip())
                    cur = cur.parent_id
                full.add(' ← '.join(names))
            if 'ar_001' in dict(self.env['res.lang'].get_installed()):
                self.assertIn(path, full, t.name)
        self.assertIn('المتأخر المدين', _plain(ref('doc_da_reports').body))
        self.assertIn('إشعار دائن', _plain(ref('doc_da_customer_invoice').body))
        self.assertIn('عكس القيد', _plain(ref('doc_da_manual_entry').body))
        self.assertIn('إقفال السنة المالية', _plain(ref('doc_da_close').body))
        self.assertIn('action_doc_acc_taxes', str(ref('doc_da_taxes').body))

    def test_sections_follow_app_access(self):
        """General parts for everyone; app sections only for users of that app."""
        self.Article._nffcd_apply_section_groups()
        general = self.env.ref('nffcd_system_docs.doc_start')
        acc = self.env.ref('nffcd_system_docs.doc_accounting')
        acc_child = acc.child_ids[:1]
        self.assertTrue(acc.visible_group_ids)
        self.assertEqual(acc_child.visible_group_ids, acc.visible_group_ids)
        ids = (general | acc | acc_child).ids
        seen = self.Article.with_user(self.reader).search([('id', 'in', ids)])
        self.assertEqual(seen, general)
        self.reader.group_ids = [(4, self.env.ref('account.group_account_invoice').id)]
        seen = self.Article.with_user(self.reader).search([('id', 'in', ids)])
        self.assertEqual(seen, general | acc | acc_child)
        self.assertEqual(self.Article.with_user(self.editor).search_count([('id', 'in', ids)]), 3)
        home = self.env.ref('nffcd_system_docs.doc_home_screen')
        self.assertIn('شرح التطبيقات المسموحة له بس', _plain(home.body))
        self.assertNotIn('متتبع الرابط', _plain(home.body))
        self.assertNotIn('عمره ما شاف النظام', _plain(general.body))

    def test_article_opens_in_read_mode(self):
        """Links must be clickable: editors see the article read-only until «تعديل المقالة»."""
        art = self.env.ref('nffcd_system_docs.doc_start')
        self.assertFalse(art.with_user(self.editor).is_editing)
        self.assertFalse(art.with_user(self.reader).is_editing)
        action = art.with_user(self.editor).action_edit_article()
        self.assertTrue(action['context']['doc_edit'])
        self.assertTrue(art.with_user(self.editor).with_context(doc_edit=True).is_editing)
        self.assertFalse(art.with_user(self.reader).with_context(doc_edit=True).is_editing)
        self.assertFalse(art.with_user(self.editor).action_done_editing()['context']['doc_edit'])
        guide = _plain(self.env.ref('nffcd_system_docs.doc_admin_edit_guide').body)
        self.assertIn('تعديل المقالة', guide)
        self.assertIn('يظهر لـ', guide)

    def test_try_tour_buttons(self):
        """Item 6: «جرّبني» look-only tours start from five daily-accounting articles."""
        ref = lambda xid: self.env.ref('nffcd_system_docs.' + xid)
        tours = {'doc_da_customer_invoice': 'nffcd_try_customer_invoice', 'doc_da_vendor_bill': 'nffcd_try_vendor_bill',
                 'doc_da_payments': 'nffcd_try_payment', 'doc_da_bank': 'nffcd_try_bank',
                 'doc_da_reports': 'nffcd_try_reports'}
        for xid, tour in tours.items():
            body = str(ref(xid).body)
            self.assertIn('#try-%s' % tour, body, xid)
            self.assertIn('class="nffcd_try"', body, xid)
            self.assertIn('▶ جرّبني', _plain(body), xid)
        section = _plain(ref('doc_daily_acc').body)
        for key in ('▶ جرّبني: جولة على الشاشة', 'التالي', 'السابق', 'خلصت ✔', 'ارجع للدليل', 'مش هتكتب ولا هتحفظ'):
            self.assertIn(key, section)

    def test_hr_hiring_cycle_article(self):
        """nffcd_hr S10–S14: general info, 4 five-part tasks, glossary terms, alerts, «جرّبني»."""
        art = self.env.ref('nffcd_system_docs.doc_hr_hiring_cycle')
        body, text = str(art.body), _plain(art.body)
        for key in ('طلب الوظيفة', 'تاريخ الإعلان', 'احتياطي', 'عدم تثبيت', 'تجديد العقود', 'لوحة العمل',
                    'بانتظار اعتمادي', 'خلال 3 شهور', 'خلال 7 يوم'):
            self.assertIn(key, text)
        self.assertEqual(body.count('🕐 إمتى؟'), 5)
        self.assertEqual(body.count('⚠️ لو ظهرت مشكلة'), 5)
        for key in ('عهدة الموظف', 'تسليم لموظف', 'إقرار استلام عهدة', 'استرداد', 'تسجيل ضياع',
                    'المبلغ على الموظف', 'خصم العهد', 'الموظفون ← العهد ← كل العهد', 'خدماتي ← عهدتي'):
            self.assertIn(key, text)
        self.assertIn('/odoo/action-om_hr_asset.om_hr_asset_action', body)
        self.assertIn('id="g-hr_custody"', str(self.env.ref('nffcd_system_docs.doc_acc_glossary').body))
        self.assertIn('hr-custody', str(self.env.ref('nffcd_system_docs.doc_hr_exit').body))
        for tour in ('job_request', 'probation', 'renewal', 'dashboard', 'custody'):
            self.assertIn('#try-nffcd_try_hr_%s' % tour, body)
        glossary = str(self.env.ref('nffcd_system_docs.doc_acc_glossary').body)
        for key in re.findall(r'action_doc_acc_glossary#(g-[a-z_]+)', body):
            self.assertIn('id="%s"' % key, glossary)
        self.assertIn('g-hr_probation', body)
        self.assertIn('action_doc_hr_hiring_cycle', str(self.env.ref('nffcd_system_docs.doc_acc_alerts').body))

    def test_user_permissions_article(self):
        """One list of levels per app, «الإدارة العليا» and the yes/no special permissions."""
        text = _plain(self.env.ref('nffcd_system_docs.doc_admin_groups').body)
        for key in ('قائمة واحدة', 'مدير الحسابات', 'الموازنات والتقارير المتقدمة', 'تمويل الجمعيات', 'الشئون القانونية',
                    'الإدارة العليا', 'اللجنة العليا', 'صلاحيات خاصة', 'إظهار التكلفة', 'لو ظهرت مشكلة'):
            self.assertIn(key, text)

    def test_case_care_donation_article(self):
        """Example case 2: sub-institution → accreditation → 4 donation kinds → «تقرير تنمية الموارد»."""
        article = self.env.ref('nffcd_system_docs.doc_case_care_donation')
        body = str(article.body)
        text = _plain(article.body)
        for key in ('CARE/0004', 'DON00001', 'DON00002', 'SRV/2026/0001', 'تبرع إنشاءات', 'استلام تبرع', 'كفالة',
                    'تقرير تنمية الموارد', 'طلب اعتماد', 'اعتماد المحضر', 'المشكلة', 'الحل', '1,487,000'):
            self.assertIn(key, text)
        for part in ('إمتى تعملها', 'الخطوات', 'افتح الشاشة', 'النتيجة', 'لو ظهرت مشكلة'):
            self.assertEqual(text.count(part), 5, part)
        glossary = str(self.env.ref('nffcd_system_docs.doc_acc_glossary').body)
        for key in re.findall(r'action_doc_acc_glossary#(g-[a-z_]+)', body):
            self.assertIn('id="%s"' % key, glossary)
        for xid in re.findall(r'/odoo/action-([a-z_]+\.[a-z_]+)', body):
            self.assertTrue(self.env.ref(xid, raise_if_not_found=False), xid)

    def test_examples_section_and_dept_request_case(self):
        """«أمثلة و تجارب» holds the cheque cycle and the 16-stage department-request case."""
        examples = self.env.ref('nffcd_system_docs.doc_examples')
        self.assertEqual(examples.parent_id, self.env.ref('nffcd_system_docs.doc_root'))
        cheque = self.env.ref('nffcd_system_docs.doc_da_cheque_cycle')
        self.assertEqual((cheque.parent_id, cheque.name), (examples, 'دورة شيك السلفة'))
        article = self.env.ref('nffcd_system_docs.doc_case_dept_request')
        self.assertEqual(article.parent_id, examples)
        body, text = str(article.body), _plain(article.body)
        for key in ('AMRF/ISS/00010', 'MEMO/2026/0016', 'P00022', 'مناقصة محدودة', 'BILL/2026/12/0020', 'PDC/2026/0005',
                    'CNT/2026/0003', 'عمل طلب للباقي', 'المدفوعات الصادرة', 'مستنية الاعتماد', 'بيتملى لوحده بحساب البنك', '15,075.00', '5,925'):
            self.assertIn(key, text)
        for part in ('إمتى؟', 'الخطوات', '🔗 افتح الشاشة', 'النتيجة', 'لو ظهرت مشكلة'):
            self.assertEqual(text.count(part), 16, part)
        glossary = str(self.env.ref('nffcd_system_docs.doc_acc_glossary').body)
        for key in re.findall(r'action_doc_acc_glossary#(g-[a-z_]+)', body):
            self.assertIn('id="%s"' % key, glossary)
        for xid in re.findall(r'/odoo/action-([a-zA-Z_]+\.[a-z_]+)', body):
            self.assertTrue(self.env.ref(xid, raise_if_not_found=False), xid)

    def test_purchase_intercompany_article(self):
        """Sister-company purchase: confirmed PO → draft SO at seller → draft bill at buyer."""
        article = self.env.ref('nffcd_system_docs.doc_purchase_intercompany')
        self.assertEqual(article.parent_id, self.env.ref('nffcd_system_docs.doc_purchase'))
        text = _plain(article.body)
        for key in ('أمر بيع', 'مسودة', 'دعم عيني', 'أمر تصنيع', 'فواتير البيع', 'فواتير الموردين', 'تأكيد الطلب',
                    'الشراء ← الطلبات ← طلبات عروض الأسعار', 'المحاسبة ← المصروفات ← الفواتير'):
            self.assertIn(key, text)
        for part in ('إمتى تعملها', 'الخطوات', 'افتح الشاشة', 'النتيجة', 'لو ظهرت مشكلة'):
            self.assertEqual(text.count(part), 3, part)
        for xid in re.findall(r'/odoo/action-([a-z_]+\.[a-z_]+)', str(article.body)):
            self.assertTrue(self.env.ref(xid, raise_if_not_found=False), xid)
