/** @odoo-module **/
// «دورة شيك السلفة من الأول للآخر»: 9 screens chained by try_tour.js as one cycle.
// Each stage has a look-only tour (screen locked, checked by tests/test_cheque_cycle.py) and a `do` list:
// what the user types / presses when he works the same stage hands-on with his own example.
// Tour rules are those of accounting_tours.js; `do` steps are instructions, nothing is typed for the user.
import { registry } from "@web/core/registry";

const tours = registry.category("web_tour.tours");
const SHEET = ".o_form_view .o_form_sheet";
const SCREEN = ".o_action_manager .o_view_controller";
const F = (name) => `div[name='${name}']`;
const B = (name) => `button[name='${name}']`;
const ROW = ".o_list_view .o_data_row, .o_kanban_view .o_kanban_record";
const PRINT = ".o_cp_action_menus button, .o_control_panel .o_cp_action_menus";
const TRANSFER = "/odoo/action-nffcd_accounting_enhancement.action_advance_transfer/new";
const ORDERS = "/odoo/action-purchase.purchase_rfq";
const RECEIPTS = "/odoo/action-stock.method_action_picking_tree_incoming";
const BILLS = "/odoo/action-account.action_move_in_invoice";
const FUNDS = "/odoo/action-nffcd_accounting_enhancement.action_cash_funds";

tours.add("nffcd_try_chq_advance", {
    url: TRANSFER,
    steps: () => [
        { trigger: SHEET, content: "صرف شيك السلفة: تحويل من البنك للخزينة باسم المندوب. في المثال: شيك 5673791 بمبلغ 48,100." },
        { trigger: F("cash_operation"), content: "«تحويل داخلي»: الفلوس لسه بتاعتنا، بس بقت عهدة مع المندوب." },
        { trigger: F("amount"), content: "مبلغ الشيك. في المثال 48,100." },
        { trigger: F("date"), content: "تاريخ الشيك: 21/10/2026." },
        { trigger: F("journal_id"), content: "البنك اللي الشيك طالع منه: بنك مصر." },
        { trigger: F("cash_destination_journal_id"), content: "الخزينة اللي السلفة هتتسجل فيها." },
        { trigger: F("cash_destination_fund_id"), content: "التصنيف: «سلفة مؤقتة - اسم المندوب». كده رصيد كل مندوب ظاهر لوحده.", isActive: ["manual"] },
        { trigger: F("memo"), content: "اكتب رقم الشيك وسبب السلفة، عشان تلاقيها بالبحث.", isActive: ["manual"] },
        { trigger: B("action_post"), content: "«تأكيد»، وبعدها من «طباعة» اطبع «إذن صرف بنك» للتوقيعات. (في التجربة مش هندوسه)" },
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
    url: BILLS,
    steps: () => [
        { trigger: SCREEN, content: "الدفع من السلفة: افتح فاتورة المورد من هنا ودوس «الدفع»." },
        { trigger: ".o_control_panel .o_searchview", content: "دوّر باسم المورد أو رقم الفاتورة." },
        { trigger: SCREEN, content: "في شاشة الدفع اختار الخزينة، وتصنيف «سلفة مؤقتة - اسم المندوب». المبلغ 41,199.80 بيتملى لوحده. وبعدها اطبع «إيصال صرف نقدية» والمورد نفسه يوقّعه." },
    ],
});

tours.add("nffcd_try_chq_return", {
    url: TRANSFER,
    steps: () => [
        { trigger: SHEET, content: "رد باقي السلفة للبنك: نفس شاشة التحويل، بس بالعكس. الباقي في المثال: 48,100 - 41,199.80 = 6,900.20." },
        { trigger: F("amount"), content: "الباقي مع المندوب بالظبط: 6,900.20." },
        { trigger: F("date"), content: "تاريخ قسيمة الإيداع: 3/12/2026." },
        { trigger: F("journal_id"), content: "المرة دي هنا «الخزينة»، ومعاها تصنيف السلفة نفسه." },
        { trigger: F("cash_destination_journal_id"), content: "وهنا «البنك» اللي اتورّدله الباقي." },
        { trigger: B("action_post"), content: "«تأكيد»، وارفع صورة قسيمة الإيداع من 📎. (في التجربة مش هندوسه)" },
    ],
});

tours.add("nffcd_try_chq_settle", {
    url: FUNDS,
    steps: () => [
        { trigger: SCREEN, content: "آخر خطوة: افتح تصنيف السلفة باسم المندوب." },
        { trigger: ".o_control_panel .o_searchview", content: "دوّر بكلمة «سلفة» أو اسم المندوب." },
        { trigger: SCREEN, content: "الرصيد لازم يكون صفر. من «طباعة» اطبع «بيان تسوية السلفة»: الشيك 48,100، الفاتورة 41,564.40، الخصم 364.60، والباقي 6,900.20. وقّعوه وكده السلفة اتقفلت 👍" },
    ],
});

const say = (trigger, content) => ({ trigger, content });

registry.category("nffcd_try_cycles").add("nffcd_cycle_cheque", {
    stages: [
        {
            title: "مذكرة العرض",
            tour: "nffcd_try_office_memo",
            do: [
                say(SHEET, "ابدأ بمثالك: اكتب مذكرة بالاحتياج والسعر التقديري. لو المذكرة عندك ورق، أو الشاشة دي مش ظاهرالك، دوس «التالي» لحد المرحلة اللي بعدها."),
                say(F("memo_type"), "اختار نوع المذكرة: «مشتريات»."),
                say(SHEET, "املى الموضوع والمطلوب: «الموافقة على استخراج شيك باسم مندوب الصرف تحت العجز والزيادة»، واحفظ ☁. استنى الموافقة قبل ما تكمّل."),
            ],
        },
        {
            title: "صرف شيك السلفة",
            tour: "nffcd_try_chq_advance",
            do: [
                say(F("amount"), "اكتب مبلغ الشيك بتاعك."),
                say(F("date"), "اكتب تاريخ الشيك."),
                say(F("journal_id"), "اختار البنك اللي الشيك طالع منه."),
                say(F("cash_destination_journal_id"), "اختار الخزينة. لو القايمة فاضية: مؤسستك لسه ملهاش خزينة، اطلبها من مدير الحسابات."),
                say(F("cash_destination_fund_id"), "اختار «سلفة مؤقتة - اسم المندوب». أول مرة للمندوب ده؟ اكتب الاسم واختار «إنشاء وتحرير»."),
                say(F("memo"), "اكتب رقم الشيك وسبب السلفة. هتحتاج الرقم ده في باقي المراحل."),
                say(B("action_post"), "راجع المبلغ ودوس «تأكيد». لو ظهر طلب اعتماد، استنى الموافقة وارجع كمّل."),
                say(PRINT, "من ⚙ «طباعة» اختار «إذن صرف بنك» ووقّعوه، وارفع صورة الشيك من 📎."),
            ],
        },
        {
            title: "طلب الشراء",
            tour: "nffcd_try_po_request",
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
            do: [
                say(ROW, "افتح الفاتورة اللي لسه مأكّدها."),
                say(B("action_register_payment"), "دوس «الدفع»."),
                say(`.modal ${F("journal_id")}`, "اختار «الخزينة»، مش البنك."),
                say(`.modal ${F("cash_fund_id")}`, "اختار تصنيف السلفة باسم المندوب. ده أهم اختيار: من غيره السلفة مش هتتسوّى."),
                say(".modal .modal-footer", "راجع المبلغ ودوس زرار إنشاء الدفعة."),
                say(PRINT, "افتح الدفعة ومن ⚙ «طباعة» اطبع «إيصال صرف نقدية». المورد نفسه يوقّع، مش حد من اللجنة."),
            ],
        },
        {
            title: "رد الباقي للبنك",
            tour: "nffcd_try_chq_return",
            do: [
                say(F("amount"), "اكتب الباقي مع المندوب = مبلغ الشيك - اللي اتدفع. مفيش باقي؟ دوس «التالي» لحد المرحلة اللي بعدها."),
                say(F("date"), "اكتب تاريخ قسيمة الإيداع."),
                say(F("journal_id"), "اختار «الخزينة»."),
                say(F("cash_fund_id"), "اختار نفس تصنيف السلفة. الرصيد جنبه لازم يساوي الباقي."),
                say(F("cash_destination_journal_id"), "اختار البنك اللي اتورّدله الباقي."),
                say(F("memo"), "اكتب «رد باقي شيك رقم …» ورقم قسيمة الإيداع."),
                say(B("action_post"), "دوس «تأكيد» وارفع صورة القسيمة من 📎."),
            ],
        },
        {
            title: "بيان التسوية",
            tour: "nffcd_try_chq_settle",
            do: [
                say(ROW, "افتح تصنيف السلفة باسم المندوب. لو القايمة متجمّعة، افتح الخزينة الأول."),
                say(F("balance"), "الرصيد لازم يبقى صفر. مش صفر؟ فيه فاتورة مادفعتش من السلفة أو باقي ماترجعش."),
                say(PRINT, "من ⚙ «طباعة» اطبع «بيان تسوية السلفة» ووقّعوه من المندوب والحسابات والمدير. كده خلّصت الدورة كلها."),
            ],
        },
    ],
});
