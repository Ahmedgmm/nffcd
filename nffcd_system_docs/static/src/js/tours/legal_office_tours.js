/** @odoo-module **/
// «جرّبني» tours for «شغلك اليومي في الشئون القانونية» and «… في المكتب الفني»: look-only walkthroughs.
// Played by try_tour.js (screen locked, nothing typed or saved); Odoo's start_tour plays them in auto
// mode in tests/test_docs_legal_office.py to prove every highlighted field/button still exists.
// Rules (same as accounting_tours.js): no step types or picks a value; isActive ["manual"] = optional
// step (shown only if found, skipped by tests).
import { registry } from "@web/core/registry";

const tours = registry.category("web_tour.tours");
const SHEET = ".o_form_view .o_form_sheet";
const TAB = (name) => `.o_notebook .nav-link[name='${name}']`;
const F = (name) => `.o_form_view div[name='${name}']`;
const BTN = (name) => `.o_form_view button[name='${name}']`;

// ---------------------------------------------------------------- الشئون القانونية
tours.add("nffcd_try_legal_contract", {
    url: "/odoo/action-nffcd_legal.action_legal_contract/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «عقد» جديد في سجل العقود. التجربة بتفرّجك بس، مش هتكتب ولا تحفظ حاجة. دوس «التالي»." },
        { trigger: F("subject"), content: "«موضوع العقد»: في سطر واحد العقد ده على إيه." },
        { trigger: F("partner_id"), content: "«الطرف الآخر»: المورد أو الجمعية أو الجهة اللي مضينا معاها." },
        { trigger: F("contract_type"), content: "«نوع العقد»: توريد، خدمات، إيجار، تمويل، بروتوكول، عمل…" },
        { trigger: F("date_end"), content: "«تاريخ النهاية»: من غيره مفيش تنبيه قبل ما العقد يخلص." },
        { trigger: F("alert_days"), content: "«نبّهني قبل الانتهاء بـ (يوم)»: قبلها بكام يوم يوصل للمسؤول نشاط «جدّده أو أنهِه»." },
        { trigger: F("user_id"), content: "«المسؤول»: اللي هيوصله التنبيه. اختار نفسك أو الزميل المتابع." },
        { trigger: BTN("action_renew"), content: "«تجديد»: بيعمل إصدار جديد بنفس البيانات يبدأ بعد آخر يوم. (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});

tours.add("nffcd_try_legal_violation", {
    url: "/odoo/action-nffcd_legal.action_legal_violation/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «ملف مخالفة». ملفات تعثر التمويل بتتفتح لوحدها؛ هنا بتشوف الخانات. دوس «التالي»." },
        { trigger: F("partner_id"), content: "«الطرف المخالف»: الجمعية أو المورد." },
        { trigger: F("source"), content: "«مصدر المخالفة»: تعثر تمويل، مخالفة مورد، تقرير متابعة، أخرى." },
        { trigger: F("user_id"), content: "«المسؤول القانوني»: اختار نفسك عشان يوصلك تنبيه نهاية المهلة." },
        { trigger: F("description"), content: "«وصف المخالفة»: إيه اللي حصل بالظبط (في التعثر النظام بيكتب عدد الأقساط المتأخرة)." },
        { trigger: TAB("options"), content: "تبويب «خيارات»: مهلة الإنذار بالأيام (15 عادةً) لو عايز تغيرها للملف ده قبل الإنذار.", isActive: ["manual"] },
        { trigger: BTN("action_send_warning"), content: "«إرسال إنذار»: الملف يبقى «تم الإنذار» وتبدأ المهلة. اطبع الإنذار وارفع صورته الموقعة. (في التجربة مش هندوسه)", isActive: ["manual"] },
        { trigger: BTN("action_settle"), content: "«تمت التسوية»: الطرف التزم، فالملف يتقفل من غير فسخ.", isActive: ["manual"] },
    ],
});

tours.add("nffcd_try_legal_opinion", {
    url: "/odoo/action-nffcd_legal.action_legal_opinion/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «طلب رأي قانوني». أي موظف يقدر يسأل الشئون القانونية من هنا. دوس «التالي»." },
        { trigger: F("subject"), content: "«الموضوع»: عنوان قصير للسؤال." },
        { trigger: F("partner_id"), content: "«الطرف المعني»: لو السؤال عن جهة أو مورد معين (مش إجباري)." },
        { trigger: F("question"), content: "«السؤال / الطلب»: اكتب المطلوب بوضوح، وارفق المستندات من المرفقات (📎)." },
        { trigger: F("deadline"), content: "«آخر موعد للرد»: بيتحسب لوحده (7 أيام). بعده الطلب بيبقى أحمر.", isActive: ["manual"] },
        { trigger: BTN("action_start"), content: "المستشار القانوني يدوس «استلام الطلب» ويكتب المذكرة، وبعدين «إرسال للاعتماد». (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});

tours.add("nffcd_try_legal_complaint", {
    url: "/odoo/action-nffcd_legal.action_legal_complaint/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «شكوى». من هنا بيبدأ التحقيق. دوس «التالي»." },
        { trigger: F("subject"), content: "«موضوع الشكوى»: في سطر." },
        { trigger: F("complainant"), content: "«مقدم الشكوى»: اسم اللي اشتكى." },
        { trigger: F("against_type"), content: "«المشكو في حقه»: موظف (تختاره من الموظفين) أو جهة / شخص من خارج المؤسسة." },
        { trigger: F("department_id"), content: "«الإدارة المعنية»: بتتملى لوحدها لو اخترت موظف." },
        { trigger: F("investigator_id"), content: "«مسؤول التحقيق»: هيوصله نشاط أول ما تدوس «بدء التحقيق»." },
        { trigger: BTN("action_start"), content: "«بدء التحقيق»: بعدها بيظهر تبويب «محاضر التحقيق» و«نتيجة التحقيق». (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});

tours.add("nffcd_try_legal_case", {
    url: "/odoo/action-nffcd_legal.action_legal_case/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «قضية». دوس «التالي»." },
        { trigger: F("court"), content: "«المحكمة / الدائرة» و«رقم الدعوى»: زي ما هم في الورق." },
        { trigger: F("case_type"), content: "«نوع القضية»: مدني، جنائي (شيكات)، عمالي، إداري…" },
        { trigger: F("our_role"), content: "«صفة المؤسسة»: مدعية ولا مدعى عليها." },
        { trigger: F("violation_id"), content: "«ملف المخالفة»: لو القضية جاية من ملف مخالفة اختاره، والخصم وعقد التمويل وقيمة المطالبة بيتملوا لوحدهم." },
        { trigger: F("partner_id"), content: "«الخصم»: الطرف التاني في القضية." },
        { trigger: F("user_id"), content: "«المحامي المسؤول»: الجلسات بتظهر في تقويمه." },
        { trigger: TAB("hearings"), content: "تبويب «الجلسات»: سطر لكل جلسة بتاريخها، وبعدها «قرار الجلسة»." },
        { trigger: TAB("judgment"), content: "تبويب «الحكم»: النتيجة والتاريخ والمبلغ؛ وبعده زرار «تسجيل حكم أول درجة»." },
        { trigger: TAB("money"), content: "تبويب «المبالغ المالية»: رسوم وغرامات ومبالغ محكوم بيها، وتبعتها بـ «إرسال للمالية»." },
    ],
});

// ---------------------------------------------------------------- المكتب الفني
tours.add("nffcd_try_office_dashboard", {
    url: "/odoo/action-nffcd_governance.action_gov_office_dashboard",
    steps: () => [
        { trigger: ".o_form_view", content: "دي «لوحة العمل» بتاعة المكتب الفني: أول شاشة كل صباح. دوس «التالي»." },
        { trigger: F("new_in"), content: "«وارد جديد»: مذكرات وصلت ولسه محدش فحصها. دوس الرقم يفتحها." },
        { trigger: F("preparing"), content: "«تحت التجهيز»: مذكرات عند المكتب بيكتب رأيه فيها." },
        { trigger: F("waiting"), content: "«بانتظار القرار»: مستنية العرض أو القرار." },
        { trigger: F("paper"), content: "«عند المدير ورقيًا»: في الحافظة عند المدير ولسه مارجعتش.", isActive: ["manual"] },
        { trigger: F("late_lines"), content: "«تكليفات متأخرة»: سطور عدّت موعدها؛ تابعها مع الإدارات." },
        { trigger: F("action_memo_ids"), content: "«موضوعات تحتاج إجراء»: وارد للفحص، توزيع تكليفات، ملفات جاهزة للإغلاق.", isActive: ["manual"] },
        { trigger: F("department_ids"), content: "«متابعة الإدارات»: كارت لكل إدارة بالإحالات المفتوحة والمتأخر.", isActive: ["manual"] },
    ],
});

tours.add("nffcd_try_office_letter", {
    url: "/odoo/action-nffcd_governance.action_gov_letter_in/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «خطاب وارد». بدل دفتر الوارد الورق. دوس «التالي»." },
        { trigger: F("party"), content: "«جهة الخطاب»: اللي بعتت الخطاب." },
        { trigger: F("subject"), content: "«ملخص الموضوع»: الخطاب عن إيه في سطر." },
        { trigger: F("letter_ref"), content: "«رقم الخطاب»: الرقم المكتوب على خطابهم." },
        { trigger: F("date"), content: "«التاريخ»: تاريخ الخطاب." },
        { trigger: F("attachment_ids"), content: "«صورة الخطاب»: ارفع الصورة الممسوحة.", isActive: ["manual"] },
        { trigger: BTN("action_register"), content: "«تسجيل الوارد»: الخطاب ياخد رقم IN/… وبعد تأشيرة المدير تحوّله للإدارات. (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});

tours.add("nffcd_try_office_memo", {
    url: "/odoo/action-nffcd_governance.action_gov_memo/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «مذكرة عرض» للمدير التنفيذي. أي موظف يقدر يكتبها. دوس «التالي»." },
        { trigger: F("subject"), content: "«الموضوع»: عنوان واضح للمذكرة." },
        { trigger: F("memo_type"), content: "«نوع المذكرة»: حالات، مالية، إدارية، قانونية، مشتريات، برامج." },
        { trigger: F("department_id"), content: "«الإدارة»: بتتملى لوحدها بإدارتك." },
        { trigger: F("body"), content: "«نص المذكرة»: المطلوب عرضه على المدير التنفيذي." },
        { trigger: F("attachment_ids"), content: "«المرفقات»: ارفع الورق اللي يدعم المذكرة.", isActive: ["manual"] },
        { trigger: BTN("action_submit"), content: "«إرسال للمكتب الفني»: المذكرة تاخد رقم قيد MEMO/… وتتقفل. (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});

tours.add("nffcd_try_office_archive", {
    url: "/odoo/action-nffcd_governance.action_gov_archive/new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «ملف أرشيف». الأسهل: زرار «أرشفة» من الخطاب أو المذكرة. هنا للورق التاني. دوس «التالي»." },
        { trigger: F("title"), content: "«الموضوع»: الورق ده إيه." },
        { trigger: F("doc_type"), content: "«نوع المستند»: منه بتتحسب «مدة الحفظ» لوحدها." },
        { trigger: F("department_id"), content: "«الإدارة»: صاحبة الورق." },
        { trigger: F("box_no"), content: "«رقم الصندوق / الملف»: مكان الورق الحقيقي في الأرشيف." },
        { trigger: F("doc_date"), content: "«تاريخ المستند»: منه بيتحسب «احفظ لحد»." },
        { trigger: F("keep_years"), content: "«مدة الحفظ (سنين)»: بتتملى لوحدها؛ 0 = حفظ دائم.", isActive: ["manual"] },
    ],
});

// ---------------------------------------------------------------- screens (lists, calendar, reports, settings)
// Every menu screen of «الشئون القانونية» and «المكتب الفني» (+ the «الحوكمة» screens the office uses) has a tour;
// tests/test_docs_legal_office.py checks the coverage menu by menu.
const LIST = ".o_list_renderer, .o_view_nocontent";
const COL = (name) => `.o_list_renderer th[data-name='${name}']`;
const SEARCH = [
    { trigger: ".o_control_panel .o_searchview", content: "مربع البحث: اكتب رقم أو اسم وهيجيبلك السطور اللي فيها." },
    { trigger: ".o_control_panel .o_searchview_dropdown_toggler", content: "السهم ده بيفتح «الفلاتر» و«تجميع حسب»: تختار اللي يهمك أو تجمّع السطور." },
];
function listTour(name, url, intro, cols, outro) {
    tours.add(name, {
        url,
        steps: () => [
            { trigger: LIST, content: intro + " التجربة بتفرّجك بس، مش هتكتب ولا تحفظ حاجة. دوس «التالي»." },
            ...SEARCH,
            ...cols.map(([col, text]) => ({ trigger: COL(col), content: text, isActive: ["manual"] })),
            { trigger: LIST, content: outro },
        ],
    });
}

// الشئون القانونية
listTour("nffcd_try_legal_dept", "/odoo/action-nffcd_legal.action_legal_case_request_mine",
    "دي «قضايا إدارتي»: طلبات المحامين من إدارتك في القضايا.",
    [["case_name", "«القضية»: رقم القضية اللي الطلب جاي عليها."], ["name", "«المطلوب»: المستند أو البيان اللي المحامي محتاجه."],
     ["deadline", "«آخر موعد للرد»: بعده السطر بيبقى أحمر."], ["state", "«الحالة»: مطلوب الرد أو تم الرد."]],
    "افتح أي طلب، اكتب الإفادة وارفق المستندات، ودوس «إرسال الإفادة». الفلتر «طلبات مفتوحة» شغال لوحده.");
listTour("nffcd_try_legal_review", "/odoo/action-nffcd_legal.action_partner_legal_review",
    "دي «الفحص القانوني للجمعيات»: كل جمعية ليها ملف في التمويل.",
    [["nffcd_legal_compliant", "علامة الالتزام: الجمعية اللي عليها ملاحظات بتظهر بالأحمر."],
     ["nffcd_legal_issues", "«ملاحظات الالتزام»: السبب (مستند ناقص أو منتهي، مخالفة أو قضية مفتوحة)."],
     ["nffcd_legal_approved", "معتمدة قانونياً ولا لأ، وتاريخ الاعتماد جنبها."]],
    "افتح الجمعية: لو كله سليم دوس «اعتماد قانوني»، وللرجوع «إلغاء الاعتماد».");
listTour("nffcd_try_legal_rep_violations", "/odoo/action-nffcd_legal.action_legal_violation_report",
    "دي «المخالفات حسب الحالة»: كل ملفات المخالفات متجمعة بالحالة.",
    [["partner_id", "«الطرف المخالف»."], ["source", "«مصدر المخالفة»: تعثر تمويل، مورد، متابعة…"],
     ["grace_end", "«نهاية المهلة»: بعدها الملف بيبقى «انتهت المهلة»."], ["state", "«الحالة»: جديد، تم الإنذار، انتهت المهلة، قيد الاعتماد، مفسوخ، مغلق."]],
    "دوس على أي مجموعة تفتحها، وأي سطر يفتح الملف. للطباعة أو Excel: علّم السطور ← ⚙ ← تصدير.");
listTour("nffcd_try_legal_rep_terminations", "/odoo/action-nffcd_legal.action_legal_terminations",
    "دي «قرارات الفسخ»: كل ملف اتعتمد فسخه.",
    [["partner_id", "الجمعية أو المورد اللي اتفسخ عقده."], ["funding_contract_id", "«عقد التمويل» اللي اتفسخ (وعليه فاتورة باقي الأصل)."]],
    "افتح أي ملف تشوف التوصية والاعتمادات وفاتورة الفسخ.");
listTour("nffcd_try_legal_rep_contracts", "/odoo/action-nffcd_legal.action_legal_contract_active",
    "دي «العقود السارية والمنتهية»: سجل العقود متجمع بالحالة.",
    [["partner_id", "«الطرف الآخر»."], ["date_end", "«تاريخ النهاية»."],
     ["state", "«الحالة»: ساري، قارب على الانتهاء، منتهي، تم تجديده، أُنهي."]],
    "المجموعة «قارب على الانتهاء» محتاجة قرار: افتح العقد ودوس «تجديد» أو «إنهاء العقد».");
listTour("nffcd_try_legal_rep_funding_cases", "/odoo/action-nffcd_legal.action_legal_case_funding_report",
    "دي «تحليلي قضايا الجمعيات»: كل قضية على عقد تمويل.",
    [["partner_id", "الجمعية."], ["funding_amount", "قيمة عقد التمويل."], ["funding_debt", "المديونية الحالية."],
     ["state", "الموقف القانوني (حالة القضية)."], ["next_hearing", "الجلسة الجاية."]],
    "التقرير ده للإدارة والمجلس: صدّره من ⚙ ← تصدير.");
listTour("nffcd_try_legal_rep_noncompliant", "/odoo/action-nffcd_legal.action_partner_legal_noncompliant",
    "دي «الجمعيات غير الملتزمة»: كل جمعية عليها ملاحظة قانونية.",
    [["nffcd_legal_issues", "«ملاحظات الالتزام»: السبب بالظبط."]],
    "التمويل يكمّل المستند الناقص، والشئون القانونية تتابع المخالفة أو القضية؛ بعدها الجمعية بتخرج من القايمة لوحدها.");
listTour("nffcd_try_legal_rep_risk", "/odoo/action-nffcd_legal.action_partner_legal_risk",
    "دي «المخاطر القانونية»: الأطراف اللي عليها فلوس معرضة للخطر.",
    [["nffcd_legal_risk", "المستوى: عالي (من 500 ألف) · متوسط (من 100 ألف) · منخفض."],
     ["nffcd_legal_exposure", "المبلغ المعرض للخطر من القضايا والمخالفات المفتوحة."],
     ["nffcd_legal_open_cases", "عدد القضايا المفتوحة."], ["nffcd_legal_open_violations", "عدد المخالفات المفتوحة."]],
    "حدود المستويات بيغيرها مدير الشئون القانونية من «الإعدادات».");

tours.add("nffcd_try_legal_hearings", {
    url: "/odoo/action-nffcd_legal.action_legal_hearing",
    steps: () => [
        { trigger: ".o_calendar_container, .o_calendar_renderer", content: "دي «أجندة الجلسات»: كل جلسات القضايا في تقويم. التجربة بتفرّجك بس. دوس «التالي»." },
        { trigger: ".o_calendar_container, .o_calendar_renderer", content: "كل مربع = جلسة باسم القضية. دوس عليه يفتح الجلسة، ومنها القضية لكتابة «قرار الجلسة»." },
        { trigger: ".o_control_panel .o_switch_view.o_list", content: "الزرار ده بيقلب الأجندة لقايمة: الموعد، القضية، المحكمة، الخصم، القرار.", isActive: ["manual"] },
        ...SEARCH,
    ],
});

tours.add("nffcd_try_legal_settings", {
    url: "/odoo/action-nffcd_legal.action_legal_settings",
    steps: () => [
        { trigger: ".o_form_view", content: "دي «إعدادات الشئون القانونية» (لمدير الشئون القانونية). التجربة بتفرّجك بس، مش هتغير حاجة. دوس «التالي»." },
        { trigger: F("nffcd_legal_referral_days"), content: "«إحالة تعثر التمويل بعد (يوم تأخير)»: 60 عادةً؛ صفر = من غير إحالة تلقائية." },
        { trigger: F("nffcd_legal_grace_days"), content: "«مهلة الإنذار (يوم)»: 15 عادةً لكل ملف جديد." },
        { trigger: F("nffcd_legal_opinion_days"), content: "مدة الرد على طلب الرأي القانوني (7 أيام عادةً)." },
        { trigger: F("nffcd_legal_risk_high"), content: "من المبلغ ده الخطر يبقى «عالي».", isActive: ["manual"] },
        { trigger: F("nffcd_legal_risk_medium"), content: "ومن المبلغ ده يبقى «متوسط».", isActive: ["manual"] },
    ],
});

// المكتب الفني
const MEMO_COLS = [["name", "«رقم القيد» MEMO/…"], ["subject", "«الموضوع»."], ["department_id", "الإدارة صاحبة المذكرة."],
                   ["state", "الحالة (بلون): وارد، بانتظار العرض، عند المدير ورقيًا، قيد التنفيذ…"]];
listTour("nffcd_try_office_inbox", "/odoo/action-nffcd_governance.action_gov_office_inbox",
    "دي «الوارد»: المذكرات الجديدة اللي مستنية فحص المكتب الفني.", MEMO_COLS,
    "افتح المذكرة، اكتب «رأي المكتب الفني»، ودوس «عرض على المدير» (أو «استيضاح»).");
listTour("nffcd_try_office_files", "/odoo/action-nffcd_governance.action_gov_office_files",
    "دي «حافظات العرض»: المذكرات بانتظار العرض أو عند المدير، متجمعة بالحالة.", MEMO_COLS,
    "علّم على «بانتظار العرض» ← «طباعة حافظة العرض». ولما الحافظة ترجع: افتح المذكرة ← «تسجيل قرار المدير».");
listTour("nffcd_try_office_decisions", "/odoo/action-nffcd_governance.action_gov_office_decisions",
    "دي «البت»: كل مذكرة المدير قرر فيها.",
    [["name", "«رقم القيد»."], ["decision", "«قرار المدير»: قبول، قبول مع إرسال نسخ، إبداء رأي، رفض."], ["state", "وصلت لفين بعد القرار."]],
    "افتح أي مذكرة تشوف التأشيرة وصورة القرار الموقّع واسم اللي سجّله.");
const LINE_COLS = [["ref_name", "«رقم الإحالة» REF/…"], ["memo_id", "«المذكرة»."], ["line_type", "«النوع»: تنفيذ أو إبداء رأي."],
                   ["department_id", "«الجهة»."], ["user_id", "«المسؤول»."], ["date_due", "«الموعد»: بعده السطر بيبقى أحمر."]];
listTour("nffcd_try_office_assignments", "/odoo/action-nffcd_governance.action_gov_office_assignments",
    "دي «الإحالات»: كل سطور التنفيذ وإبداء الرأي اللي اتبعتت للإدارات.", LINE_COLS,
    "افتح السطر تشوف المطلوب والملفات والرد. «فتح المذكرة» بيوديك للمذكرة نفسها.");
listTour("nffcd_try_office_replies", "/odoo/action-nffcd_governance.action_gov_office_replies",
    "دي «ردود الإحالات»: ردود الإدارات متجمعة بالمذكرة.",
    [["reply_name", "«رقم الرد» REP/…"], ["department_id", "الإدارة اللي ردت."], ["result", "«نتيجة التنفيذ» أو الرأي."]],
    "لما آخر إدارة ترد في «إبداء رأي»، المذكرة بترجع «بانتظار العرض» وحافظة العرض بتطبع الردود معاها.");
listTour("nffcd_try_office_waiting", "/odoo/action-nffcd_governance.action_gov_office_waiting_docs",
    "دي «طلبات الاستكمال»: سطور مستنية ورق من صاحب المذكرة.", LINE_COLS,
    "كلّم صاحب المذكرة المتأخر. أول ما يدوس «إرسال المستندات» السطر بيرجع «جار التنفيذ» ويختفي من هنا.");
listTour("nffcd_try_office_closed", "/odoo/action-nffcd_governance.action_gov_office_closed",
    "دي «الأرشيف» في المكتب الفني: كل مذكرة اتقفلت.", MEMO_COLS,
    "المذكرة المقفولة بتتأرشف لوحدها بكل ملفاتها. «طباعة المذكرة» من جوه بتطبعها كاملة.");
listTour("nffcd_try_office_letter_out", "/odoo/action-nffcd_governance.action_gov_letter_out",
    "دي «الصادر»: دفتر الخطابات الطالعة من المؤسسة.",
    [["name", "«رقم الصادر» OUT/…"], ["party", "«جهة الخطاب»: اللي رايح لها."], ["subject", "«ملخص الموضوع»."], ["state", "مسودة أو تم."]],
    "خطاب جديد: «جديد» واكتب الجهة والموضوع وارفق الخطاب؛ المكتب الفني يدوس «تسجيل الصادر».");
listTour("nffcd_try_office_followup", "/odoo/action-nffcd_governance.action_gov_memo_assignment",
    "دي «متابعة التكليفات»: التكليفات اللي عليك (فلتر «عليّ» شغال لوحده).", LINE_COLS,
    "افتح التكليف، اكتب «نتيجة التنفيذ» أو ارفق الإثبات، ودوس «تم التنفيذ» (أو «بانتظار مستندات»).");

tours.add("nffcd_try_office_report", {
    url: "/odoo/action-nffcd_governance.action_gov_report_memo",
    steps: () => [
        { trigger: ".o_pivot, .o_view_nocontent", content: "دي «حالة المذكرات»: جدول بيعدّ المذكرات. التجربة بتفرّجك بس. دوس «التالي»." },
        { trigger: ".o_pivot .o_pivot_header_cell_closed, .o_pivot .o_pivot_header_cell_opened", content: "دوس على أي عنوان (الإجمالي) وتختار تقسّم بإيه: الحالة، الإدارة، النوع، الشهر.", isActive: ["manual"] },
        ...SEARCH,
        { trigger: ".o_control_panel .o_switch_view.o_graph", content: "الزرار ده بيقلب الجدول لرسم بياني.", isActive: ["manual"] },
        { trigger: ".o_control_panel .o_switch_view.o_list", content: "والزرار ده لقايمة المذكرات نفسها.", isActive: ["manual"] },
    ],
});

// ---------------------------------------------------------------- طلبات الإدارة (في كل تطبيق)
tours.add("nffcd_try_dept_request_new", {
    url: "/odoo/action-nffcd_warehouse_Plus.action_nffcd_issue_new",
    steps: () => [
        { trigger: SHEET, content: "دي شاشة «طلب جديد» لإدارتك (لابتوب، أدوات مكتبية، أي حاجة محتاجينها). التجربة بتفرّجك بس، مش هتكتب ولا تحفظ حاجة. دوس «التالي»." },
        { trigger: F("nffcd_department_id"), content: "«الإدارة»: بتتملى لوحدها بإدارتك." },
        { trigger: F("move_ids"), content: "الأصناف: دوس «إضافة بند»، اختار الصنف واكتب الكمية. خانة التوفر بتقولك موجود في المخزن ولا هيتشترى." },
        { trigger: BTN("action_nffcd_issue_submit"), content: "«إرسال للاعتماد»: الطلب يروح لمديرك، وبعده للمدير التنفيذي ورقيًا عن طريق المكتب الفني. (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});
listTour("nffcd_try_dept_request_mine", "/odoo/action-nffcd_warehouse_Plus.action_nffcd_issue_mine",
    "دي «طلباتي»: كل الطلبات اللي عملتها.",
    [["name", "«رقم الطلب»."], ["nffcd_department_id", "«الإدارة» اللي طالبة."],
     ["nffcd_issue_state", "«حالة الطلب»: اعتماد المدير، عند المدير التنفيذي (ورقي)، معتمد، تم الصرف، أو مطلوب استيضاح."]],
    "افتح أي طلب عشان تشوف هو فين. لو «مطلوب استيضاح» دوس «مذكرة المدير» ورد.");
listTour("nffcd_try_dept_request_team", "/odoo/action-nffcd_warehouse_Plus.action_nffcd_issue_team",
    "دي «طلبات فريقي»: طلبات موظفينك، وبتفتح على «تنتظر اعتمادي».",
    [["nffcd_requester_id", "«الطالب»: الموظف اللي طلب."], ["nffcd_issue_state", "«حالة الطلب»."]],
    "افتح الطلب ودوس «اعتماد» أو «رفض». بعد اعتمادك بيروح للمكتب الفني لوحده.");
