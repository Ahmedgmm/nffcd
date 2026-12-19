/** @odoo-module **/
// «جرّبني» tours for the HR hiring-to-confirmation cycle (nffcd_hr S10–S14): look-only walkthroughs.
// Same rules as legal_office_tours.js: no step types or saves; isActive ["manual"] = optional step.
import { registry } from "@web/core/registry";

const tours = registry.category("web_tour.tours");
const SHEET = ".o_form_view .o_form_sheet";
const TAB = (name) => `.o_notebook .nav-link[name='${name}']`;
const F = (name) => `.o_form_view div[name='${name}']`;
const BTN = (name) => `.o_form_view button[name='${name}']`;

tours.add("nffcd_try_hr_job_request", {
    url: "/odoo/action-hr_recruitment.action_hr_job/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «منصب وظيفي» جديد = «طلب شغل وظيفة». التجربة بتفرّجك بس، مش هتكتب ولا تحفظ حاجة. دوس «التالي»." },
        { trigger: TAB("nffcd_request"), content: "تبويب «طلب الوظيفة»: هنا الإدارة بتكتب بيانات الطلب.", isActive: ["manual"] },
        { trigger: F("nffcd_monthly_cost"), content: "«التكلفة الشهرية للوظيفة»: المرتب الشامل المتوقع للفرد. المالية بتراجعه.", isActive: ["manual"] },
        { trigger: F("nffcd_qualification"), content: "«المؤهل المطلوب» و«سنوات الخبرة»: شروط الإعلان.", isActive: ["manual"] },
        { trigger: BTN("action_nffcd_request_approval"), content: "«إرسال طلب الوظيفة للاعتماد»: الطلب بيعدّي على مدير الإدارة ← شئون العاملين ← المالية ← المدير التنفيذي. قبل آخر اعتماد مينفعش تكتب «تاريخ الإعلان». (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});

tours.add("nffcd_try_hr_probation", {
    url: "/odoo/action-nffcd_hr.action_nffcd_hr_appraisal/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «تقرير كفاءة». لقرار التثبيت اختار النوع «تقرير فترة الاختبار». دوس «التالي»." },
        { trigger: F("appraisal_type"), content: "«نوع التقرير»: سنوي أو فترة اختبار. البنود العشرة (100 درجة) هي هي." },
        { trigger: F("employee_id"), content: "«العامل»: الرئيس المباشر بيتملى لوحده." },
        { trigger: F("line_ids"), content: "الرئيس المباشر يكتب الدرجة قدام كل بند، وبعدين «إرسال للمدير التنفيذي»." },
        { trigger: BTN("action_send_ed"), content: "«إرسال للمدير التنفيذي»: المدير التنفيذي يختار «تثبيت» أو «عدم تثبيت» ويكتب السبب ويعتمد. (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});

tours.add("nffcd_try_hr_renewal", {
    url: "/odoo/action-nffcd_hr.action_nffcd_hr_contract_renewal/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «قرار تجديد عقد». البرنامج بينبهك قبل نهاية العقد بـ 3 شهور. دوس «التالي»." },
        { trigger: F("employee_id"), content: "«العامل»: بعد ما تختاره بيظهر عقده الحالي وتاريخ نهايته وآخر تقرير كفاءة." },
        { trigger: F("decision"), content: "«القرار»: تجديد أو عدم تجديد." },
        { trigger: F("duration_months"), content: "«مدة التجديد (شهور)» و«الأجر الجديد»: للتجديد بس.", isActive: ["manual"] },
        { trigger: BTN("action_submit"), content: "«إرسال للاعتماد»: شئون العاملين ← القانونية ← المالية ← المدير التنفيذي. بعد آخر اعتماد العقد الجديد بيتعمل لوحده. (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});

tours.add("nffcd_try_hr_dashboard", {
    url: "/odoo/action-nffcd_hr.action_nffcd_hr_dashboard",
    steps: () => [
        { trigger: ".o_nffcd_hrdash", content: "دي «لوحة شئون العاملين»: كل اللي محتاج منك إجراء في شاشة واحدة. دوس «التالي»." },
        { trigger: ".o_nffcd_hrdash_journey", content: "الشريط ده بيوريك رحلة الموظف من طلب الوظيفة لحد التثبيت والتجديد." },
        { trigger: ".o_nffcd_hrdash_tiles", content: "كل مربع رقم: طلبات وظائف، فترة اختبار قربت تخلص، عقود بتخلص، اعتمادات مستنياك. دوس أي رقم يفتح القائمة." },
    ],
});

tours.add("nffcd_try_hr_custody", {
    url: "/odoo/action-om_hr_asset.om_hr_asset_action/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «عهدة»: جهاز أو أداة الجهة بتسلّمها لموظف. التجربة بتفرّجك بس، مش هتكتب ولا تحفظ حاجة. دوس «التالي»." },
        { trigger: F("name"), content: "اسم العهدة، مثلاً «لابتوب Dell - شئون العاملين»." },
        { trigger: F("category_id"), content: "«النوع»: لابتوب، موبايل، أدوات… بيساعدك تدوّر وتعمل تقارير.", isActive: ["manual"] },
        { trigger: F("serial_no"), content: "«الرقم المسلسل»: بيتطبع في إقرار الاستلام عشان مايحصلش لبس.", isActive: ["manual"] },
        { trigger: BTN("action_assign"), content: "بعد الحفظ: «تسليم لموظف» ← تختار الموظف ← «تأكيد» ← بيطبع «إقرار استلام عهدة» يوقّع عليه. وبعدين «استرداد» أو «تسجيل ضياع». (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});
