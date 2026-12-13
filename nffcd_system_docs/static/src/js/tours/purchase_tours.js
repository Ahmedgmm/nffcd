/** @odoo-module **/
// «جرّبني» purchasing tours: look-only walkthroughs started from the «المشتريات اليومية» articles.
// Played by try_tour.js (screen locked, nothing typed or saved); Odoo's start_tour plays them in auto
// mode in tests/test_docs_purchase.py to prove every highlighted field/button still exists.
// Rules (same as accounting_tours.js): no step types or picks a value; isActive ["manual"] = optional
// step (shown only if found, skipped by tests).
import { registry } from "@web/core/registry";

const tours = registry.category("web_tour.tours");
const SHEET = ".o_form_view .o_form_sheet";
const TAB = (name) => `.o_notebook .nav-link[name='${name}']`;

tours.add("nffcd_try_po_vendor", {
    url: "/odoo/action-account.res_partner_action_supplier/new",
    steps: () => [
        {
            trigger: SHEET,
            content: "دي شاشة «مورد» جديد. التجربة بتفرّجك بس، مش هتكتب ولا تحفظ حاجة. دوس «التالي».",
        },
        {
            trigger: "div[name='name']",
            content: "اسم المورد. دوّر عليه الأول في القايمة عشان متكررهوش.",
        },
        {
            trigger: "div[name='vat']",
            content: "«معرف الضريبة»: الرقم الضريبي للمورد. النظام بينبّهك لو متسجل قبل كده.",
        },
        {
            trigger: TAB("sales_purchases"),
            content: "تبويب «المبيعات والمشتريات»: فيه «شروط سداد المورد» (ندفعله إمتى).",
        },
        {
            trigger: TAB("accounting"),
            content: "تبويب «محاسبة»: هنا حساب البنك بتاع المورد عشان التحويل.",
            isActive: ["manual"],
        },
        {
            trigger: TAB("nffcd_vendor_approval"),
            content: "تبويب «اعتماد المورد»: ترفع فيه السجل التجاري والبطاقة الضريبية بتاريخ الانتهاء.",
        },
        {
            trigger: "button[name='action_nffcd_vendor_approve']",
            content: "مدير المشتريات يدوس «اعتماد المورد» بعد ما يراجع المستندات. من غيره مفيش طلب شراء للمورد. (في التجربة مش هندوسه)",
            isActive: ["manual"],
        },
    ],
});

tours.add("nffcd_try_po_product", {
    url: "/odoo/action-purchase.product_normal_action_puchased/new",
    steps: () => [
        {
            trigger: SHEET,
            content: "دي شاشة «منتج». الأصناف الجديدة بيعملها المخزن بطلب صنف جديد؛ هنا بتكمّل بيانات الشراء. دوس «التالي».",
        },
        {
            trigger: "div[name='name']",
            content: "اسم المنتج زي ما هو في الكتالوج.",
        },
        {
            trigger: "div[name='purchase_ok']",
            content: "«الشراء»: لازم تكون متعلّم عليها عشان المنتج يظهر في طلب الشراء.",
        },
        {
            trigger: "div[name='type']",
            content: "«نوع المنتج»: بضاعة (بتتخزن) أو خدمة.",
        },
        {
            trigger: TAB("purchase"),
            content: "تبويب «الشراء»: سعر المنتج عند كل مورد (قائمة أسعار المورد) وضرائب الشراء و«سياسة التحكم».",
        },
    ],
});

tours.add("nffcd_try_po_request", {
    url: "/odoo/action-purchase.purchase_rfq/new",
    steps: () => [
        {
            trigger: SHEET,
            content: "دي شاشة «طلب شراء» جديد. التجربة بتفرّجك بس، مش هتكتب ولا تحفظ حاجة. دوس «التالي».",
        },
        {
            trigger: "div[name='partner_id']",
            content: "«المورد»: لازم يكون مورد معتمد.",
        },
        {
            trigger: "div[name='citadel_request_department_id']",
            content: "«القسم الطالب للشراء»: بيتملى لوحده باسم إدارتك.",
        },
        {
            trigger: "div[name='citadel_purchase_purpose']",
            content: "«الغرض من الشراء»: اكتب في سطر إحنا محتاجين ده ليه.",
        },
        {
            trigger: "div[name='citadel_purchase_method']",
            content: "«طريقة الشراء»: أمر مباشر أو ممارسة أو مناقصة، حسب المبلغ ولائحة المشتريات.",
        },
        {
            trigger: "div[name='citadel_committee_id']",
            content: "«لجنة الفحص والاستلام»: بتتملى لوحدها باللجنة الدائمة لما المخزن يكون له مسؤول.",
            isActive: ["manual"],
        },
        {
            trigger: TAB("products"),
            content: "تبويب «المنتجات»: كل صنف في سطر: المنتج والكمية والسعر.",
        },
        {
            trigger: ".o_notebook .o_field_x2many_list_row_add",
            content: "من «إضافة منتج» تختار الصنف. السعر بيتملى من قائمة أسعار المورد.",
        },
        {
            trigger: "div[name='tax_totals']",
            content: "الإجمالي والضريبة بيتحسبوا لوحدهم.",
        },
        {
            trigger: "button[name='action_open_alternative_generator']",
            content: "«مقارنة العروض»: لو عندك أكتر من مورد، لجنة البت تقارن وتختار من هنا.",
            isActive: ["manual"],
        },
        {
            trigger: "button[name='action_rfq_send']",
            content: "«إرسال طلب عرض سعر»: يبعت الطلب للمورد بالإيميل عشان يرد بسعره.",
        },
        {
            trigger: "button[name='action_citadel_request_approval']",
            content: "لما تخلص دوس «طلب اعتماد». بعد آخر اعتماد الطلب بيتأكد لوحده. (في التجربة مش هندوسه)",
            isActive: ["manual"],
        },
    ],
});

tours.add("nffcd_try_po_approvals", {
    url: "/odoo/action-citadel_authority.action_citadel_authority_waiting",
    steps: () => [
        {
            trigger: ".o_action_manager .o_view_controller",
            content: "دي «بانتظار اعتمادي»: كل اللي مستني اعتمادك إنت بس. دوس «التالي».",
        },
        {
            trigger: ".o_control_panel .o_searchview",
            content: "دوّر برقم المستند أو اسم صاحبه.",
        },
        {
            trigger: ".o_control_panel .o_searchview_dropdown_toggler",
            content: "من هنا الفلاتر والتجميع (مثلاً حسب نوع المستند).",
        },
        {
            trigger: ".o_list_renderer, .o_view_nocontent, .o_kanban_renderer",
            content: "افتح أي سطر وراجع المستند ومسار الاعتماد، ودوس «اعتماد» أو «رفض» بسبب. القايمة فاضية؟ يبقى مفيش حاجة مستنياك.",
        },
    ],
});

tours.add("nffcd_try_po_reports", {
    url: "/odoo/action-purchase.action_purchase_order_report_all",
    steps: () => [
        {
            trigger: ".o_action_manager .o_view_controller",
            content: "ده «تحليل المشتريات»: اشترينا إيه، من مين، وبكام. دوس «التالي».",
        },
        {
            trigger: ".o_control_panel .o_searchview_dropdown_toggler",
            content: "من هنا «الفلاتر» (الفترة والحالة) و«تجميع حسب» (المورد، المنتج، الفئة).",
        },
        {
            trigger: ".o_control_panel .o_switch_view.o_graph",
            content: "عرض الرسم البياني.",
        },
        {
            trigger: ".o_control_panel .o_switch_view.o_pivot",
            content: "الجدول المحوري: أرقام بالصفوف والأعمدة، وتقدر تنزّله Excel.",
        },
    ],
});
