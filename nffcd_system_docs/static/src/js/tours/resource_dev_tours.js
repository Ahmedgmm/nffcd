/** @odoo-module **/
// «جرّبني» tours for «شغلك اليومي في تنمية الموارد»: look-only walkthroughs (same rules as legal_office_tours.js).
import { registry } from "@web/core/registry";

const tours = registry.category("web_tour.tours");
const SHEET = ".o_form_view .o_form_sheet";
const F = (name) => `.o_form_view div[name='${name}']`;
const BTN = (name) => `.o_form_view button[name='${name}']`;

tours.add("nffcd_try_rd_dashboard", {
    url: "/odoo/action-nffcd_accounting_enhancement.action_rd_dashboard",
    steps: () => [
        { trigger: ".o_nffcd_rd_head", content: "دي لوحة متابعة التبرعات. من هنا بتغيّر الشهر. دوس «التالي»." },
        { trigger: ".o_nffcd_rd_journey", content: "خطوات الشغل: من تسجيل التبرع لحد العرض على الإدارة." },
        { trigger: ".o_nffcd_rd_tiles", content: "أرقام الشهر من التبرعات المعتمدة. أي رقم تدوسه بيفتح قايمته." },
        { trigger: ".o_nffcd_tile_late", content: "الكروت الحمرا محتاجة منك حركة: كشوف متأخرة أو فروق." },
        { trigger: ".o_nffcd_rd_card", content: "«كشوف الشهر»: كل جهة بعتت ولا لسه، واتأخرت كام يوم." },
    ],
});

tours.add("nffcd_try_rd_register", {
    url: "/odoo/action-nffcd_accounting_enhancement.action_rd_register",
    steps: () => [
        { trigger: ".o_list_view, .o_view_nocontent", content: "ده السجل المركزي: كل التبرعات بتتجمع هنا لوحدها، ومفيش كتابة. دوس «التالي»." },
        { trigger: ".o_searchview", content: "من البحث: دوّر بالمتبرع أو رقم المستند، أو اختار «يوجد فرق» أو «إيصالات ملغاة»." },
    ],
});

tours.add("nffcd_try_rd_statements", {
    url: "/odoo/action-nffcd_accounting_enhancement.action_rd_statements",
    steps: () => [
        { trigger: ".o_list_view, .o_view_nocontent", content: "كشف لكل جهة لكل شهر. الأحمر = متأخر عن يوم 5. افتح كشفك واضغط «اعتماد الجهة وإرسال»." },
        { trigger: ".o_searchview", content: "من هنا اختار «تحت المراجعة» أو «متأخر»." },
    ],
});

tours.add("nffcd_try_rd_note", {
    url: "/odoo/action-nffcd_accounting_enhancement.action_rd_notes/new",
    steps: () => [
        { trigger: SHEET, content: "دي ملاحظة جديدة. التجربة بتفرّجك بس. دوس «التالي»." },
        { trigger: F("subject"), content: "«الموضوع»: المشكلة في سطر." },
        { trigger: F("note_type"), content: "«النوع»: ملاحظة، أو مخالفة، أو طلب إفادة." },
        { trigger: F("responsible_id"), content: "«المسئول عن التصحيح»: بيتملى لوحده بمسئول الجهة، وبيوصله نشاط." },
        { trigger: F("date_due"), content: "«المهلة»: 7 أيام، وتقدر تغيّرها." },
    ],
});

tours.add("nffcd_try_rd_visit", {
    url: "/odoo/action-nffcd_accounting_enhancement.action_rd_visits/new",
    steps: () => [
        { trigger: SHEET, content: "دي زيارة رقابية جديدة. دوس «التالي»." },
        { trigger: F("company_id"), content: "«الجهة»: المكان اللي بتزوره." },
        { trigger: F("check_books"), content: "علّم اللي راجعته: الدفاتر، المحاضر، المخزن، الميزان." },
        { trigger: F("result"), content: "«نتيجة الزيارة»: ملخص قصير. من غيره الزيارة مابتخلصش." },
        { trigger: F("note_ids"), content: "كل ملاحظة هنا بتروح لمسئول الجهة بمهلة." },
        { trigger: BTN("action_done"), content: "«إنهاء الزيارة»: بتتحفظ وماتتمسحش. (في التجربة مش هندوسه)", isActive: ["manual"] },
    ],
});
