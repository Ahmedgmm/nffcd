/** @odoo-module **/
// «جرّبني» accounting tours: look-only walkthroughs started from the guide articles.
// They are played by try_tour.js (bubble with «التالي / السابق / إنهاء», screen locked so
// nothing can be typed or saved). Odoo's own test runner (start_tour) plays the same
// definitions in auto mode to prove every highlighted field/button still exists.
// Rules: no step types or picks a value; `run: "click"` only for harmless navigation;
// steps marked isActive ["manual"] are optional (shown only if found, skipped by tests).
import { registry } from "@web/core/registry";

const tours = registry.category("web_tour.tours");
const SHEET = ".o_form_view .o_form_sheet";
const LINES_TAB = ".o_notebook .nav-link[name='invoice_tab']";
const ADD_LINE = ".o_notebook .o_field_x2many_list_row_add";

tours.add("nffcd_try_customer_invoice", {
    url: "/odoo/action-account.action_move_out_invoice_type/new",
    steps: () => [
        {
            trigger: SHEET,
            content: "دي شاشة «فاتورة عميل» جديدة. التجربة بتفرّجك بس، مش هتكتب ولا تحفظ حاجة. دوس «التالي».",
        },
        {
            trigger: "div[name='partner_id']",
            content: "هنا تختار «العميل». لو مش موجود اكتب اسمه واختار «إنشاء».",
        },
        {
            trigger: "div[name='invoice_date']",
            content: "«تاريخ الفاتورة». لازم يكون في شهر مفتوح.",
        },
        {
            trigger: "div[name='invoice_payment_term_id'], div[name='invoice_date_due']",
            content: "«تاريخ الاستحقاق»: آخر يوم العميل يدفع فيه.",
        },
        {
            trigger: LINES_TAB,
            content: "«بنود الفاتورة»: كل صنف أو خدمة في سطر.",
        },
        {
            trigger: ADD_LINE,
            content: "من «إضافة بند» تختار المنتج والكمية والسعر. الضريبة بتتملى لوحدها.",
        },
        {
            trigger: "div[name='tax_totals']",
            content: "هنا الإجمالي والضريبة بيتحسبوا لوحدهم.",
        },
        {
            trigger: "button[name='action_post']",
            content: "لما تخلص دوس «تأكيد»: الفاتورة بتترحّل وتاخد رقم، ويظهر زرار «الدفع». (في التجربة مش هندوسه)",
        },
    ],
});

tours.add("nffcd_try_vendor_bill", {
    url: "/odoo/action-account.action_move_in_invoice_type/new",
    steps: () => [
        {
            trigger: SHEET,
            content: "دي شاشة «فاتورة مورد» جديدة. لو فيه أمر شراء، الأسهل تعمل الفاتورة منه. دوس «التالي».",
        },
        {
            trigger: "div[name='partner_id']",
            content: "هنا تختار «المورد».",
        },
        {
            trigger: "div[name='ref']",
            content: "«الرقم المرجعي للفاتورة»: اكتب رقم الفاتورة الورقية بتاعة المورد.",
        },
        {
            trigger: "div[name='invoice_date']",
            content: "«تاريخ الفاتورة» زي ما هو مكتوب على ورقة المورد.",
        },
        {
            trigger: LINES_TAB,
            content: "«بنود الفاتورة»: الحساب أو المنتج والمبلغ والضريبة.",
        },
        {
            trigger: ADD_LINE,
            content: "من «إضافة بند» تزوّد سطر. لو الصنف أصل (جهاز، عربية) النظام بيعمل الأصل لوحده.",
        },
        {
            trigger: ".o-mail-Chatter-attachFiles, .o-mail-Chatter button[title*='ملف']",
            content: "من 📎 ترفع صورة فاتورة المورد.",
            isActive: ["manual"],
        },
        {
            trigger: "button[name='action_post']",
            content: "في الآخر «تأكيد». لو عليها اعتماد هتفضل مسودة لحد ما المعتمد يوافق. (في التجربة مش هندوسه)",
        },
    ],
});

tours.add("nffcd_try_payment", {
    url: "/odoo/action-account.action_account_payments/new",
    steps: () => [
        {
            trigger: SHEET,
            content: "الأسهل: افتح الفاتورة ودوس «الدفع». الشاشة دي للفلوس اللي وصلت أو اتدفعت من غير فاتورة. دوس «التالي».",
        },
        {
            trigger: "div[name='payment_type']",
            content: "«نوع السداد»: استلام (فلوس جاية) ولا إرسال (فلوس رايحة).",
            isActive: ["manual"],
        },
        {
            trigger: "div[name='partner_id']",
            content: "هنا تختار العميل أو المورد.",
        },
        {
            trigger: "div[name='amount']",
            content: "«المبلغ» اللي اتدفع فعلاً.",
        },
        {
            trigger: "div[name='date']",
            content: "تاريخ الدفع.",
        },
        {
            trigger: "div[name='journal_id']",
            content: "«دفتر اليومية»: البنك اللي الفلوس دخلت أو خرجت منه.",
        },
        {
            trigger: "div[name='memo']",
            content: "ملاحظة أو رقم الشيك أو التحويل.",
            isActive: ["manual"],
        },
        {
            trigger: "button[name='action_post']",
            content: "في الآخر «تأكيد». (في التجربة مش هندوسه)",
        },
    ],
});

tours.add("nffcd_try_bank", {
    url: "/odoo/action-account.open_account_journal_dashboard_kanban",
    steps: () => [
        {
            trigger: ".o_kanban_view .o_kanban_record",
            content: "دي «لوحة بيانات المحاسبة»: كارت لكل دفتر (مبيعات، مشتريات، بنك، خزينة). دوس «التالي».",
        },
        {
            trigger: "div[name='bank_cash_buttons']",
            content: "ده كارت البنك: كل الشغل على البنك بيبدأ من هنا.",
        },
        {
            trigger: "#dashboard_bank_cash_balance",
            content: "هنا رصيد البنك عندنا.",
            isActive: ["manual"],
        },
        {
            trigger: ".o_om_dashboard_reconcile",
            content: "«تسوية» والرقم جنبها = حركات من كشف البنك مستنية تتطابق. في التسوية النظام بيقترح الدفعة أو الفاتورة؛ لو صح دوس «تسوية».",
            isActive: ["manual"],
        },
        {
            trigger: ".o_om_dashboard_new_transaction",
            content: "«معاملة جديدة»: تسجّل سطر من كشف البنك بإيدك لو مش هترفع الكشف.",
            isActive: ["manual"],
        },
        {
            trigger: "#all_transactions_btn",
            content: "«المعاملات»: كل حركات البنك. مصاريف البنك والفوائد تختار حسابها من التسوية.",
        },
    ],
});

tours.add("nffcd_try_reports", {
    url: "/odoo/action-eh_account_dynamic_reports.action_open_trial_balance_viewer",
    steps: () => [
        {
            trigger: ".eh_dr_title",
            content: "ده «ميزان المراجعة»: كل الحسابات وأرصدتها. باقي التقارير بنفس الشكل. دوس «التالي».",
        },
        {
            trigger: ".eh_dr_filters",
            content: "هنا تختار الفترة والجهة (الجهة التابعة، القطاع، أو المؤسسة كلها).",
        },
        {
            trigger: ".eh_dr_table",
            content: "الجدول: دوس على أي رقم يفتحلك القيود اللي وراه.",
        },
        {
            trigger: ".eh_dr_actions button:has(i[data-icon='picture_as_pdf'])",
            content: "«طباعة ملف PDF» للورق أو للمدير.",
        },
        {
            trigger: ".eh_dr_actions button:has(i[data-icon='table_chart'])",
            content: "«تصدير إلى Excel» لو عايز تشتغل على الأرقام.",
        },
    ],
});
