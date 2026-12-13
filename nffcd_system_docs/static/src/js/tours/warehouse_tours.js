/** @odoo-module **/
// «جرّبني» warehouse tours: look-only walkthroughs started from the «المخازن اليومية» articles.
// Played by try_tour.js (screen locked, nothing typed or saved); tests/test_docs_warehouse.py plays
// them in auto mode to prove every highlighted field/button still exists.
// Rules: no step types or picks a value; steps marked isActive ["manual"] are optional
// (shown only if found on screen, skipped by tests).
import { registry } from "@web/core/registry";

const tours = registry.category("web_tour.tours");
const SHEET = ".o_form_view .o_form_sheet";
const OPS_TAB = ".o_notebook .nav-link[name='operations']";
const ADD_LINE = ".o_notebook .o_field_x2many_list_row_add";

tours.add("nffcd_try_wh_product_request", {
    url: "/odoo/action-nffcd_warehouse_Plus.action_nffcd_product_request/new",
    steps: () => [
        {
            trigger: SHEET,
            content: "دي شاشة «طلب صنف جديد». أي صنف مش موجود بيتطلب من هنا عشان ياخد كود. التجربة للفرجة بس. دوس «التالي».",
        },
        {
            trigger: "div[name='name']",
            content: "«اسم الصنف»: اكتبه واضح زي ما هيتشاف في الأذون (مثلاً: ورق تصوير A4 أبيض).",
        },
        {
            trigger: "div[name='categ_id']",
            content: "«الفئة»: مجموعة الصنف. منها بيطلع الكود والحسابات لوحدهم.",
        },
        {
            trigger: "div[name='uom_id']",
            content: "«وحدة القياس»: بنعدّه بإيه (قطعة، كيلو، علبة…).",
        },
        {
            trigger: "div[name='default_code']",
            content: "«الكود»: بيتملى لوحده لما اللجنة تعتمد. متكتبش فيه.",
            isActive: ["manual"],
        },
        {
            trigger: "div[name='note']",
            content: "«الوصف / سبب الطلب»: الصنف إيه وهيستخدم في إيه؛ بيساعد اللجنة تعتمد بسرعة.",
        },
        {
            trigger: "button[name='action_submit']",
            content: "لما تخلص دوس «إرسال للجنة التكويد». بعد «اعتماد وتكويد» الصنف بيتعمل لوحده. (في التجربة مش هندوسه)",
        },
    ],
});

tours.add("nffcd_try_wh_receipt", {
    url: "/odoo/action-stock.method_action_picking_tree_incoming/new",
    steps: () => [
        {
            trigger: SHEET,
            content: "دي شاشة «إيصال» (إذن استلام). عادة بيتعمل لوحده من أمر الشراء، وإنت بتفتحه من القائمة. دوس «التالي».",
        },
        {
            trigger: "div[name='partner_id']",
            content: "«جهة الاتصال»: المورد اللي جاي منه البضاعة.",
        },
        {
            trigger: "div[name='scheduled_date']",
            content: "«التاريخ المجدول»: إمتى البضاعة متوقع توصل. لو عدّى بيبان بالأحمر.",
        },
        {
            trigger: "div[name='origin']",
            content: "«المستند المصدر»: رقم أمر الشراء اللي الإيصال طالع منه.",
            isActive: ["manual"],
        },
        {
            trigger: "div[name='citadel_receipt_manager_id']",
            content: "«مسؤول المخزن»: أمين المخزن اللي بيطلب اعتماد الاستلام.",
            isActive: ["manual"],
        },
        {
            trigger: "div[name='citadel_committee_id']",
            content: "«لجنة الفحص والاستلام»: الأعضاء اللي بيفحصوا ويعتمدوا قبل ما الاستلام يترحّل.",
            isActive: ["manual"],
        },
        {
            trigger: OPS_TAB,
            content: "تبويب «العمليات»: الأصناف والكميات. اكتب الكمية اللي وصلت فعلاً بس.",
        },
        {
            trigger: ADD_LINE,
            content: "من هنا بيتضاف صنف لو الإيصال يدوي. في الاستلام من أمر شراء الأصناف موجودة لوحدها.",
        },
        {
            trigger: "button[name='action_confirm']",
            content: "«تحديد كجاهز»: بيجهّز الإيصال. بعدها بيظهر زرار «طلب اعتماد الاستلام»: دوسه، واللجنة تعتمد، والاستلام يترحّل لوحده. متدوسش «تصديق». (في التجربة مش هندوس حاجة)",
        },
    ],
});

tours.add("nffcd_try_wh_transfer", {
    url: "/odoo/action-stock.method_action_picking_tree_internal/new",
    steps: () => [
        {
            trigger: SHEET,
            content: "دي شاشة «تحويل داخلي»: نقل بضاعة من مخزن لمخزن. دوس «التالي».",
        },
        {
            trigger: "div[name='picking_type_id']",
            content: "«نوع العملية»: بيحدد التحويل رايح منين لفين.",
        },
        {
            trigger: "div[name='location_id']",
            content: "«الموقع المصدري»: المخزن اللي البضاعة طالعة منه. بيتملى لوحده ومش بيتغير؛ ده مقصود.",
        },
        {
            trigger: "div[name='location_dest_id']",
            content: "«الموقع الوجهة»: المخزن اللي البضاعة رايحاله.",
        },
        {
            trigger: OPS_TAB,
            content: "تبويب «العمليات»: الأصناف اللي هتتنقل.",
        },
        {
            trigger: ADD_LINE,
            content: "من هنا تضيف صنف وتكتب الكمية.",
        },
        {
            trigger: "button[name='action_confirm']",
            content: "«تحديد كجاهز» ثم «تصديق» لما البضاعة تتنقل فعلاً: الرصيد بيقل من هنا ويزيد هناك. (في التجربة مش هندوسه)",
        },
    ],
});

tours.add("nffcd_try_wh_count", {
    url: "/odoo/action-nffcd_warehouse_Plus.action_nffcd_stock_count/new",
    steps: () => [
        {
            trigger: SHEET,
            content: "دي شاشة «الجرد بالاعتماد»: عدّ المخزن وتسجيل الفروق بعد موافقة اللجنة. دوس «التالي».",
        },
        {
            trigger: "div[name='location_id']",
            content: "«المخزن / المكان» اللي هتجرده.",
        },
        {
            trigger: "div[name='date']",
            content: "«تاريخ الجرد».",
        },
        {
            trigger: "div[name='citadel_committee_id']",
            content: "«لجنة الجرد»: لازم تتختار، وارفق المحضر الموقّع (📎) قبل الإرسال.",
            isActive: ["manual"],
        },
        {
            trigger: "button[name='action_load_stock']",
            content: "«تحميل رصيد المخزن»: بيجيب كل الأصناف ورصيدها في النظام.",
            isActive: ["manual"],
        },
        {
            trigger: "div[name='line_ids']",
            content: "«الأصناف»: قدام كل صنف اكتب الكمية اللي عدّيتها فعلاً؛ الفرق بيتحسب لوحده.",
        },
        {
            trigger: "button[name='action_submit']",
            content: "«إرسال للاعتماد»: بعد اعتماد رئيس اللجنة ومدير المخازن الفروق بتتطبق لوحدها. (في التجربة مش هندوسه)",
            isActive: ["manual"],
        },
    ],
});

tours.add("nffcd_try_wh_stock", {
    url: "/odoo/action-stock.action_view_quants",
    steps: () => [
        {
            trigger: ".o_list_view, .o_list_renderer",
            content: "ده تقرير «المخزون حسب الموقع»: كل صنف موجود فين وكام. دوس «التالي».",
        },
        {
            trigger: ".o_searchview_input",
            content: "اكتب هنا اسم الصنف أو كوده عشان تلاقيه بسرعة.",
        },
        {
            trigger: ".o_searchview_dropdown_toggler",
            content: "من هنا «التجميع حسب»: المخزن أو الموقع أو الفئة.",
            isActive: ["manual"],
        },
        {
            trigger: "th[data-name='product_id']",
            content: "عمود «المنتج».",
            isActive: ["manual"],
        },
        {
            trigger: "th[data-name='location_id']",
            content: "عمود «الموقع»: المخزن أو المكان اللي فيه الصنف.",
            isActive: ["manual"],
        },
        {
            trigger: "th[data-name='inventory_quantity_auto_apply']",
            content: "«الكمية في المخزون»: الرصيد الموجود فعلاً.",
            isActive: ["manual"],
        },
        {
            trigger: "th[data-name='reserved_quantity']",
            content: "«الكمية المحجوزة»: متشالة لتحويل ومش متاحة لغيره.",
            isActive: ["manual"],
        },
        {
            trigger: "th[data-name='value']",
            content: "«القيمة» بالجنيه: بتظهر بس لمين ليه صلاحية التكلفة.",
            isActive: ["manual"],
        },
    ],
});
