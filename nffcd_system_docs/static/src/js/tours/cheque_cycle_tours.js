/** @odoo-module **/
// «دورة شيك السلفة من الأول للآخر»: 11 stages chained by try_tour.js as one cycle.
// Each stage has a look-only tour (screen locked, checked by tests/test_cheque_cycle.py) and a `do` list:
// what the user types / presses when he works the same stage hands-on with his own example.
// `real` = the finished Helwan example (scripts/remote_demo/cheque_cycle): look-only opens those records.
// Tour rules are those of accounting_tours.js; `do` steps are instructions, nothing is typed for the user.
import { registry } from "@web/core/registry";

const tours = registry.category("web_tour.tours");
const SHEET = ".o_form_view .o_form_sheet";
const SCREEN = ".o_action_manager .o_view_controller";
const F = (name) => `div[name='${name}']`;
const B = (name) => `button[name='${name}']`;
const ROW = ".o_list_view .o_data_row, .o_kanban_view .o_kanban_record";
const PRINT = ".o_cp_action_menus button, .o_control_panel .o_cp_action_menus";
const CHEQUES = "/odoo/action-nffcd_accounting_enhancement.action_advance_cheque";
const CHEQUE_NEW = "/odoo/action-nffcd_accounting_enhancement.action_advance_cheque/new";
const INBOX = "/odoo/action-nffcd_governance.action_gov_office_inbox";
const FOLDERS = "/odoo/action-nffcd_governance.action_gov_office_files";
const ORDERS = "/odoo/action-purchase.purchase_rfq";
const RECEIPTS = "/odoo/action-stock.method_action_picking_tree_incoming";
const BILLS = "/odoo/action-account.action_move_in_invoice";

tours.add("nffcd_try_chq_office", {
    url: INBOX,
    steps: () => [
        { trigger: SCREEN, content: "«الوارد» عند المكتب الفني: المذكرة بتوصل هنا لوحدها أول ما تتبعت." },
        { trigger: ".o_control_panel .o_searchview", content: "دوّر برقم القيد أو الموضوع وافتح المذكرة." },
        { trigger: SCREEN, content: "جوه المذكرة: اكتب «رأي المكتب الفني» ودوس «عرض على المدير»، وبعدها «طباعة حافظة العرض» وقدّمها للمدير." },
    ],
});

tours.add("nffcd_try_chq_decision", {
    url: FOLDERS,
    steps: () => [
        { trigger: SCREEN, content: "«حافظات العرض»: المذكرات اللي عند المدير على الورق ومستنية توقيعه." },
        { trigger: ".o_control_panel .o_searchview", content: "المذكرة رجعت موقّعة؟ دوّر عليها وافتحها." },
        { trigger: SCREEN, content: "دوس «تسجيل قرار المدير» وارفع صورة الورقة الموقّعة. بعدها «إصدار التكليفات»، وكل مسؤول يدوس «تم التنفيذ»، والمكتب الفني يقفل الملف." },
    ],
});

tours.add("nffcd_try_chq_advance", {
    url: CHEQUE_NEW,
    steps: () => [
        { trigger: SHEET, content: "صرف شيك السلفة من «شيكات السلف»، مش من التحويل الداخلي. في المثال: شيك 5673791 بمبلغ 48,100." },
        { trigger: F("nffcd_is_advance"), content: "«شيك سلفة» متعلّم لوحده: المندوب هيشتري بالشيك ويسوّيه بعدين." },
        { trigger: F("partner_id"), content: "اسم مندوب الصرف اللي الشيك باسمه." },
        { trigger: F("ref"), content: "رقم الشيك المطبوع عليه: 5673791." },
        { trigger: F("amount"), content: "مبلغ الشيك: 48,100." },
        { trigger: F("journal_id"), content: "البنك اللي الشيك طالع منه: بنك مصر." },
        { trigger: F("date"), content: "تاريخ الشيك: 21/10/2026." },
        { trigger: B("action_register"), content: "«تسجيل الشيك»: السلفة تتسجل على المندوب. ولما البنك يصرفه دوس «تأكيد الصرف». (في التجربة مش هندوسه)" },
    ],
});

tours.add("nffcd_try_chq_offers", {
    url: ORDERS,
    steps: () => [
        { trigger: SCREEN, content: "بعد ما عروض الأسعار توصل، افتح طلب الشراء من القايمة دي. في المثال 3 عروض: الفيروز 36,460، أريزونا أعلى، وزوتكس أعلى." },
        { trigger: ".o_control_panel .o_searchview", content: "دوّر برقم الطلب أو اسم المورد. جوه الطلب دوس «مقارنة العروض» واكتب سعر كل مورد قدام كل صنف." },
        { trigger: SCREEN, content: "اللجنة بتختار الأقل المطابق للمواصفات. اطبع «كشف التفريغ» ووقّعوه، وبعدها «ترسية»." },
    ],
});

tours.add("nffcd_try_chq_receipt", {
    url: RECEIPTS,
    steps: () => [
        { trigger: SCREEN, content: "البضاعة وصلت: الإيصال بيتعمل لوحده من أمر الشراء، وتلاقيه هنا." },
        { trigger: ".o_control_panel .o_searchview", content: "دوّر برقم أمر الشراء أو المورد، وافتح الإيصال." },
        { trigger: SCREEN, content: "اللجنة تعدّ وتفحص، تكتب الكمية اللي وصلت فعلاً، وتطبع «محضر فحص واستلام». من غير الخطوة دي متدفعش للمورد." },
    ],
});

tours.add("nffcd_try_chq_bill", {
    url: "/odoo/action-account.action_move_in_invoice_type/new",
    steps: () => [
        { trigger: SHEET, content: "فاتورة المورد. الأسهل تعملها من أمر الشراء، فالأصناف والأسعار تيجي لوحدها. في المثال: الأصناف 36,460." },
        { trigger: F("partner_id"), content: "المورد اللي اسمه على الفاتورة الضريبية." },
        { trigger: F("ref"), content: "رقم الفاتورة الورقية أو الإلكترونية." },
        { trigger: F("invoice_date"), content: "تاريخ الفاتورة: 28/11/2026." },
        { trigger: ".o_notebook .nav-link[name='invoice_tab']", content: "على كل سطر ضريبتين: «القيمة المضافة 14%» و«خصم تحت حساب الضريبة 1%»." },
        { trigger: F("tax_totals"), content: "راجع: 36,460 + ضريبة 5,104.40 - خصم 364.60 = الصافي للمورد 41,199.80." },
        { trigger: B("action_post"), content: "طابق الصافي مع الورقة، وبعدها «تأكيد». (في التجربة مش هندوسه)" },
    ],
});

tours.add("nffcd_try_chq_pay", {
    url: CHEQUES,
    steps: () => [
        { trigger: SCREEN, content: "الدفع من السلفة بيتعمل من الشيك نفسه: افتح شيك المندوب من القايمة دي." },
        { trigger: ".o_control_panel .o_searchview", content: "دوّر برقم الشيك أو اسم المندوب." },
        { trigger: SCREEN, content: "دوس «دفع فاتورة من السلفة» واختار فاتورة المورد. المبلغ 41,199.80 بيتملى لوحده. وبعدها اطبع «إيصال صرف نقدية» والمورد نفسه يوقّعه." },
    ],
});

tours.add("nffcd_try_chq_return", {
    url: CHEQUES,
    steps: () => [
        { trigger: SCREEN, content: "المندوب ورّد الباقي في البنك؟ افتح نفس الشيك. الباقي في المثال: 48,100 - 41,199.80 = 6,900.20." },
        { trigger: SCREEN, content: "دوس «رد الباقي للبنك»: المبلغ بيتملى لوحده، وإنت تكتب رقم قسيمة الإيداع وتاريخها 3/12/2026." },
    ],
});

tours.add("nffcd_try_chq_settle", {
    url: CHEQUES,
    steps: () => [
        { trigger: SCREEN, content: "آخر خطوة: الشيك اللي اتسوّى بيبقى أخضر في القايمة، والباقي مع المندوب صفر." },
        { trigger: SCREEN, content: "افتحه ومن «طباعة» اطبع «بيان تسوية السلفة»: الشيك 48,100، الفاتورة 41,564.40، الخصم 364.60، والباقي 6,900.20. وقّعوه وكده السلفة اتقفلت 👍" },
    ],
});

const say = (trigger, content) => ({ trigger, content });

registry.category("nffcd_try_cycles").add("nffcd_cycle_cheque", {
    stages: [
        {
            title: "مذكرة العرض",
            tour: "nffcd_try_office_memo",
            real: {
                model: "nffcd.gov.memo",
                domain: [["subject", "ilike", "بأعمال الأخصائيين والإداريين والحضانة الدامجة لعام 2027"], ["state", "!=", "draft"]],
                url: "/odoo/action-nffcd_governance.action_gov_memo",
                steps: [
                    say(SHEET, "دي المذكرة الحقيقية بتاعة مؤسسة حلوان: محتاجين مطبوعات لعام 2027."),
                    say(F("subject"), "الموضوع زي ما هو مكتوب في الورقة."),
                    say(F("body"), "نص المذكرة: السعر التقديري 42,130 قبل الضريبة، والمطلوب شيك باسم مندوب الصرف تحت العجز والزيادة."),
                    say(".o_form_view .o_statusbar_status", "المراحل فوق: وارد، فحص، عرض، قرار، تنفيذ، مغلق. كل مرحلة بتتحرك لوحدها مع الأزرار."),
                ],
            },
            do: [
                say(SHEET, "ابدأ بمثالك: اكتب مذكرة بالاحتياج والسعر التقديري. لو الشاشة دي مش ظاهرالك، دوس «التالي» لحد المرحلة اللي بعدها."),
                say(F("memo_type"), "اختار نوع المذكرة: «مشتريات»."),
                say(F("subject"), "اكتب الموضوع. مثلاً: توفير مطبوعات لعام كذا."),
                say(F("body"), "اكتب الاحتياج والسعر التقديري والمطلوب: «الموافقة على استخراج شيك باسم مندوب الصرف تحت العجز والزيادة»."),
                say(F("attachment_ids"), "ارفع كشف الأسعار التقديرية."),
                say(B("action_submit"), "دوس «إرسال للمكتب الفني»: المذكرة تاخد رقم قيد وتتقفل."),
            ],
        },
        {
            title: "المكتب الفني: الفحص والعرض",
            tour: "nffcd_try_chq_office",
            doUrl: INBOX,
            real: {
                model: "nffcd.gov.memo",
                domain: [["subject", "ilike", "بأعمال الأخصائيين والإداريين والحضانة الدامجة لعام 2027"], ["state", "!=", "draft"]],
                url: "/odoo/action-nffcd_governance.action_gov_memo",
                steps: [
                    say(F("screening_note"), "المكتب الفني فحص المذكرة وكتب رأيه هنا قبل ما تتعرض. في المثال: الكميات تكفي سنة والأسعار مناسبة للسوق."),
                    say(SHEET, "بعد الرأي بيدوس «عرض على المدير»، ويطبع «حافظة العرض» والمدير يوقّع على الورق."),
                ],
            },
            do: [
                say(ROW, "الخطوة دي للمكتب الفني. افتح المذكرة من «الوارد». مش شايفها؟ يبقى دور المكتب الفني: استناهم، أو دوس «التالي» للآخر."),
                say(F("screening_note"), "اكتب «رأي المكتب الفني»: الكميات والأسعار مناسبة ولا لأ."),
                say(B("action_screen"), "دوس «عرض على المدير»."),
                say(B("action_print_folder"), "دوس «طباعة حافظة العرض» وقدّمها للمدير ورقيًا."),
            ],
        },
        {
            title: "قرار المدير والتكليفات",
            tour: "nffcd_try_chq_decision",
            doUrl: FOLDERS,
            real: {
                model: "nffcd.gov.memo",
                domain: [["subject", "ilike", "بأعمال الأخصائيين والإداريين والحضانة الدامجة لعام 2027"], ["state", "!=", "draft"]],
                url: "/odoo/action-nffcd_governance.action_gov_memo",
                steps: [
                    say(F("decision"), "قرار المدير: قبول."),
                    say(F("decision_attachment_ids"), "صورة الورقة الموقّعة. من غيرها القرار مايتسجلش."),
                    say(F("assignment_ids"), "التكليف: استخراج شيك السلفة باسم المندوب. المسؤول نفّذه وكتب النتيجة."),
                ],
            },
            do: [
                say(ROW, "المذكرة رجعت موقّعة من المدير؟ افتحها من «حافظات العرض»."),
                say(B("action_record_decision"), "دوس «تسجيل قرار المدير»، اختار «قبول»، وارفع صورة الورقة الموقّعة."),
                say(F("assignment_ids"), "راجع التكليف الجاهز: الإجراء «استخراج الشيك»، والمسؤول، والموعد."),
                say(B("action_issue_assignments"), "دوس «إصدار التكليفات»: كل مسؤول يوصله المطلوب منه."),
                say(F("assignment_ids"), "بعد التنفيذ المسؤول يدوس «تم التنفيذ» ويكتب النتيجة."),
                say(B("action_close"), "المكتب الفني يدوس «اعتماد التكليفات وإغلاق الملف». دلوقتي الشيك يتصرف."),
            ],
        },
        {
            title: "صرف شيك السلفة",
            tour: "nffcd_try_chq_advance",
            real: {
                model: "account.pdc",
                domain: [["ref", "=", "5673791"], ["nffcd_is_advance", "=", true], ["state", "!=", "cancelled"]],
                url: CHEQUES,
                steps: [
                    say(SHEET, "ده الشيك الحقيقي: 5673791."),
                    say(F("partner_id"), "باسم مندوب الصرف ندا النقيب عبد المجيد."),
                    say(F("amount"), "بمبلغ 48,100 من بنك مصر."),
                    say(F("nffcd_is_advance"), "«شيك سلفة»: المبلغ عهدة على المندوب لحد ما يسوّيه، مش مصروف."),
                    say(F("collect_date"), "تاريخ صرف البنك للشيك: 21/10/2026."),
                ],
            },
            do: [
                say(F("partner_id"), "اكتب اسم مندوب الصرف اللي الشيك باسمه. أول مرة؟ اكتب الاسم واختار «إنشاء»."),
                say(F("ref"), "اكتب رقم الشيك المطبوع عليه."),
                say(F("amount"), "اكتب مبلغ الشيك بتاعك."),
                say(F("journal_id"), "اختار البنك اللي الشيك طالع منه."),
                say(F("date"), "اكتب تاريخ الشيك."),
                say(F("memo"), "اكتب سبب السلفة في «ملاحظة»."),
                say(B("action_register"), "راجع المبلغ ودوس «تسجيل الشيك». لو ظهرت رسالة، اعمل اللي مكتوب في «الحل»."),
                say(B("action_nffcd_print_voucher"), "دوس «طباعة إذن صرف بنك» ووقّعوه، وارفع صورة الشيك من 📎."),
                say(F("collect_date"), "البنك صرف الشيك؟ اكتب تاريخ الصرف."),
                say(B("action_done"), "دوس «تأكيد الصرف». لو البنك لسه ماصرفش، استنى وارجع كمّل."),
            ],
        },
        {
            title: "طلب الشراء",
            tour: "nffcd_try_po_request",
            real: {
                model: "purchase.order",
                domain: [["origin", "=", "شيك 5673791"]],
                url: ORDERS,
                steps: [
                    say(F("partner_id"), "المورد الفايز: تامر أحمد ليثي (مطبعة الفيروز)."),
                    say(F("citadel_purchase_purpose"), "الغرض من الشراء، ومعاه رقم شيك السلفة."),
                    say(".o_notebook .nav-link[name='products']", "36 صنف مطبوعات، كل صنف بالكمية والسعر."),
                    say(F("tax_totals"), "36,460 + ضريبة 5,104.40 - خصم 364.60 = 41,199.80."),
                ],
            },
            do: [
                say(F("partner_id"), "اختار أول مورد جالك منه عرض. لازم يكون مورد معتمد."),
                say(F("citadel_purchase_purpose"), "اكتب الغرض من الشراء في سطر، ومعاه رقم شيك السلفة."),
                say(".o_notebook .o_field_x2many_list_row_add", "أضف الأصناف: الصنف والكمية والسعر. للتجربة صنف أو اتنين كفاية."),
                say(F("tax_totals"), "راجع الإجمالي. لازم مايزيدش عن مبلغ السلفة."),
                say(SHEET, "احفظ ☁ واطبع «طلب شراء» من ⚙، وخلّي بالك من رقم الطلب."),
            ],
        },
        {
            title: "عروض الأسعار والترسية",
            tour: "nffcd_try_chq_offers",
            real: {
                model: "purchase.alternative.comparison",
                domain: [["order_id.origin", "=", "شيك 5673791"]],
                url: "/odoo/action-Purchasing_alternatives.action_purchase_alternative_comparisons",
                steps: [
                    say(SCREEN, "المقارنة الحقيقية بين 3 عروض: الفيروز 36,460، أريزونا 40,195، وزوتكس 42,454."),
                    say(SCREEN, "اللجنة اختارت الفيروز: الأقل ومطابق للمواصفات. وقّعوا «كشف التفريغ» وبعده الترسية."),
                ],
            },
            do: [
                say(ROW, "افتح طلب الشراء بتاعك من القايمة."),
                say(B("action_open_alternative_generator"), "دوس «مقارنة العروض»، زوّد باقي الموردين واكتب أسعارهم."),
                say(SCREEN, "اللجنة تختار الأنسب: ارفع المحضر الموقّع ودوس «ترسية». لو عندك مورد واحد بس، كمّل من غير مقارنة."),
                say(`${B("action_citadel_request_approval")}, ${B("button_confirm")}`, "ارجع للطلب ودوس «طلب اعتماد»، أو «تأكيد الطلب» لو مفيش اعتماد. لازم يبقى «أمر شراء» قبل ما تكمّل."),
            ],
        },
        {
            title: "الفحص والاستلام",
            tour: "nffcd_try_chq_receipt",
            real: {
                model: "stock.picking",
                domain: [["purchase_id.origin", "=", "شيك 5673791"]],
                url: RECEIPTS,
                steps: [
                    say(SHEET, "إيصال الاستلام الحقيقي: الـ 36 صنف وصلوا."),
                    say(".o_notebook", "الكمية اللي اللجنة عدّتها فعلاً قدام كل صنف. من «طباعة» بيطلع «محضر فحص واستلام»."),
                ],
            },
            do: [
                say(ROW, "افتح الإيصال بتاع أمر الشراء بتاعك."),
                say(".o_notebook", "عدّوا وافحصوا، واكتب الكمية اللي وصلت فعلاً قدام كل صنف."),
                say(`${B("action_citadel_request_approval")}, ${B("button_validate")}`, "لو ظاهر «طلب اعتماد الاستلام» دوسه واللجنة تعتمد. لو مش ظاهر دوس «تصديق»."),
                say(PRINT, "من ⚙ «طباعة» اطبع «محضر فحص واستلام» و«إذن مخزن»، ووقّعوهم."),
            ],
        },
        {
            title: "فاتورة المورد وخصم 1%",
            tour: "nffcd_try_chq_bill",
            doUrl: "/odoo/action-purchase.purchase_form_action",
            real: {
                model: "account.move",
                domain: [["move_type", "=", "in_invoice"], ["ref", "ilike", "شيك 5673791"], ["state", "!=", "cancel"]],
                url: BILLS,
                steps: [
                    say(F("partner_id"), "فاتورة المورد الحقيقية."),
                    say(F("invoice_date"), "تاريخها: 28/11/2026."),
                    say(".o_notebook .nav-link[name='invoice_tab']", "على كل سطر: القيمة المضافة 14% وخصم تحت حساب الضريبة 1%."),
                    say(F("tax_totals"), "36,460 + 5,104.40 - 364.60 = الصافي للمورد 41,199.80."),
                ],
            },
            do: [
                say(ROW, "افتح أمر الشراء بتاعك."),
                say(B("action_create_invoice"), "دوس «إنشاء فاتورة»: الأصناف والأسعار هتيجي لوحدها."),
                say(F("ref"), "اكتب رقم فاتورة المورد."),
                say(F("invoice_date"), "اكتب تاريخ الفاتورة زي الورقة."),
                say(".o_notebook .nav-link[name='invoice_tab']", "تأكد إن كل سطر عليه «القيمة المضافة 14%» و«خصم تحت حساب الضريبة 1%»."),
                say(F("tax_totals"), "طابق الصافي مع ورقة المورد. مختلف؟ راجع السعر والضريبة قبل ما تكمّل."),
                say(B("action_post"), "ارفع صورة الفاتورة من 📎 ودوس «تأكيد»."),
            ],
        },
        {
            title: "الدفع من السلفة",
            tour: "nffcd_try_chq_pay",
            real: {
                model: "account.pdc",
                domain: [["ref", "=", "5673791"], ["nffcd_is_advance", "=", true], ["state", "!=", "cancelled"]],
                url: CHEQUES,
                steps: [
                    say(".o_notebook .nav-link[name='nffcd_advance']", "تبويب «تسوية السلفة» في نفس الشيك."),
                    say(F("nffcd_advance_line_ids"), "أول سطر: فاتورة المورد اتدفعت من السلفة بـ 41,199.80. الزرار 🖨 بيطبع «إيصال صرف نقدية»."),
                ],
            },
            do: [
                say(ROW, "افتح شيك السلفة بتاعك."),
                say(B("action_nffcd_pay_bill"), "دوس «دفع فاتورة من السلفة»."),
                say(`.modal ${F("bill_id")}`, "اختار فاتورة المورد. المبلغ بيتملى لوحده."),
                say(".modal .modal-footer", "راجع المبلغ والتاريخ ودوس «تأكيد»."),
                say(F("nffcd_advance_line_ids"), "في تبويب «تسوية السلفة» دوس 🖨 جنب الفاتورة واطبع «إيصال صرف نقدية». المورد نفسه يوقّع، مش حد من اللجنة."),
            ],
        },
        {
            title: "رد الباقي للبنك",
            tour: "nffcd_try_chq_return",
            real: {
                model: "account.pdc",
                domain: [["ref", "=", "5673791"], ["nffcd_is_advance", "=", true], ["state", "!=", "cancelled"]],
                url: CHEQUES,
                steps: [
                    say(F("nffcd_advance_line_ids"), "تاني سطر: الباقي 6,900.20 رجع البنك يوم 3/12/2026، ومعاه رقم قسيمة الإيداع."),
                ],
            },
            do: [
                say(ROW, "المندوب ورّد الباقي في البنك؟ افتح نفس الشيك. مفيش باقي؟ عدّي المرحلة دي."),
                say(B("action_nffcd_return_rest"), "دوس «رد الباقي للبنك». المبلغ بيتملى لوحده."),
                say(`.modal ${F("ref")}`, "اكتب رقم قسيمة الإيداع وتاريخها."),
                say(".modal .modal-footer", "دوس «تأكيد»، وبعدها ارفع صورة القسيمة من 📎."),
            ],
        },
        {
            title: "بيان التسوية",
            tour: "nffcd_try_chq_settle",
            real: {
                model: "account.pdc",
                domain: [["ref", "=", "5673791"], ["nffcd_is_advance", "=", true], ["state", "!=", "cancelled"]],
                url: CHEQUES,
                steps: [
                    say(F("nffcd_advance_balance"), "الباقي مع المندوب: صفر. السلفة اتقفلت."),
                    say(F("nffcd_advance_line_ids"), "48,100 = فاتورة 41,199.80 + رد للبنك 6,900.20. من ⚙ «طباعة» بيطلع «بيان تسوية السلفة» 👍"),
                ],
            },
            do: [
                say(ROW, "افتح الشيك. لازم يكون مكتوب عليه «السلفة اتسوّت»."),
                say(F("nffcd_advance_balance"), "الباقي مع المندوب لازم يبقى صفر. مش صفر؟ فيه فاتورة مادفعتش أو باقي ماترجعش."),
                say(PRINT, "من ⚙ «طباعة» اطبع «بيان تسوية السلفة» ووقّعوه من المندوب والحسابات والمدير. كده خلّصت الدورة كلها."),
            ],
        },
    ],
});
