"""Funding programme «برنامج التمويل».

Holds every loan number (rates, counts, days, limits, percentages) so nothing is
fixed in code. A contract picks a programme and its fields fill from it; when
the contract is sent for approval it keeps its own frozen copy (``terms_id``),
so later edits to the programme affect new contracts only.
"""

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .funding_contract import FREQUENCIES

INTEREST_METHODS = [
    ("flat", "ثابت على أصل المبلغ"),
    ("reducing", "على الرصيد المتبقي"),
]


class NffcdFundingProgramme(models.Model):
    _name = "nffcd.funding.programme"
    _description = "برنامج التمويل"
    _inherit = ["mail.thread"]
    _order = "sequence, id"

    name = fields.Char(string="اسم البرنامج", required=True, tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True, tracking=True)
    company_id = fields.Many2one(
        "res.company", string="الجهة", tracking=True,
        help="فاضي = البرنامج متاح لكل الجهات.")
    currency_id = fields.Many2one(
        "res.currency", default=lambda self: self.env.ref("base.EGP", raise_if_not_found=False) or self.env.company.currency_id)
    is_copy = fields.Boolean(string="نسخة عقد", readonly=True, copy=False,
                             help="نسخة محفوظة من البرنامج وقت إرسال العقد للاعتماد.")
    source_id = fields.Many2one("nffcd.funding.programme", string="البرنامج الأصلي", readonly=True, copy=False)
    note = fields.Text(string="وصف مختصر")

    # العائد
    rate = fields.Float(string="نسبة العائد السنوية %", digits=(16, 2), default=9.0, tracking=True)
    interest_method = fields.Selection(INTEREST_METHODS, string="طريقة حساب العائد", default="flat",
                                       required=True, tracking=True)
    # السداد
    grace_months = fields.Integer(string="فترة السماح (شهور)", default=6, tracking=True,
                                  help="عدد الشهور بعد الصرف قبل أول قسط أصل.")
    principal_count = fields.Integer(string="عدد أقساط الأصل", default=4, tracking=True)
    principal_frequency = fields.Selection(FREQUENCIES, string="دورية أقساط الأصل", default="semiannual",
                                           required=True, tracking=True)
    interest_count = fields.Integer(string="عدد أقساط العائد", default=24, tracking=True)
    interest_frequency = fields.Selection(FREQUENCIES, string="دورية أقساط العائد", default="monthly",
                                          required=True, tracking=True)
    due_day_1 = fields.Integer(string="يوم الاستحقاق الأول في الشهر", default=1, tracking=True)
    due_day_2 = fields.Integer(string="يوم الاستحقاق الثاني في الشهر", default=15, tracking=True)
    # التأخير
    late_fee_rate = fields.Float(string="غرامة التأخير % شهرياً", default=2.0, tracking=True)
    late_fee_grace_days = fields.Integer(string="الغرامة تبدأ بعد (يوم)", default=3, tracking=True)
    termination_months = fields.Integer(string="فسخ العقد بعد تأخير (شهور)", default=3, tracking=True)
    # الحدود
    min_amount = fields.Monetary(string="أقل مبلغ تمويل", default=200000.0, tracking=True)
    max_amount = fields.Monetary(string="أكبر مبلغ تمويل", default=2000000.0, tracking=True)
    max_tranches = fields.Integer(string="أقصى عدد دفعات", default=4, tracking=True)
    min_use_percent = fields.Float(string="الدفعة التالية بعد استخدام %", default=100.0, tracking=True,
                                   help="نسبة استخدام الدفعة اللي فاتت (من زيارة المتابعة) قبل صرف الدفعة التالية.")
    min_registered_years = fields.Integer(string="أقل مدة إشهار للجمعية (سنين)", default=3, tracking=True)
    one_contract_at_a_time = fields.Boolean(
        string="عقد واحد للجمعية في نفس الوقت", default=True, tracking=True,
        help="عقد جديد للجمعية بعد سداد العقد القديم 100% ومن غير متأخرات.")
    guarantee_cheques = fields.Boolean(
        string="شيك ضمان لكل قسط", default=True, tracking=True,
        help="عند صرف كل دفعة يتسجل شيك ضمان مؤجل لكل ميعاد استحقاق في جدولها (العدد من الجدول).")
    bounce_late_fee = fields.Boolean(
        string="غرامة فورية لو الشيك ارتد", default=True, tracking=True,
        help="الشيك المرتد بيعمل غرامة تأخير شهر على القسط فوراً (بنفس نسبة غرامة التأخير).")
    early_repayment_rate = fields.Float(string="رسم السداد المعجل %", default=5.0, tracking=True,
                                        help="نسبة من باقي الأصل عند السداد قبل الميعاد.")
    # المخصصات والمنحة
    provision_rate = fields.Float(string="نسبة المخصص %", default=100.0, tracking=True)
    provision_months = fields.Integer(string="المخصص بعد تأخير (شهور)", default=24, tracking=True)
    provision_on_judgment = fields.Boolean(string="مخصص عند صدور حكم أول درجة", default=True, tracking=True)
    grant_rate = fields.Float(string="منحة الجمعية %", default=1.0, tracking=True,
                              help="نسبة من المبلغ المصروف بتاخدها الجمعية الملتزمة بعد ما العقد يخلص.")
    grant_late_months = fields.Integer(string="المنحة تسقط بتأخير (شهور)", default=2, tracking=True)
    grant_late_times = fields.Integer(string="عدد مرات التأخير المسموحة للمنحة", default=2, tracking=True,
                                      help="لو الجمعية اتأخرت المدة دي أكتر من العدد ده من المرات، المنحة تسقط.")
    # منحة مشروطة (عقد إسناد - الحد من الفقر بالصعيد)
    conditional_grant = fields.Boolean(
        string="منحة مشروطة (من غير أقساط)", default=False, tracking=True,
        help="التمويل بيتصرف للجمعية منحة مشروطة: من غير جدول سداد، والمؤسسة بتحصّل نسبة وبتسحب الأموال الراكدة.")
    interest_share_rate = fields.Float(string="نسبة المؤسسة من العائد %", default=2.0, tracking=True)
    idle_limit = fields.Monetary(string="حد الأموال الراكدة في بنك القروض", default=150000.0, tracking=True)
    idle_months = fields.Integer(string="سحب الأموال لو فضلت راكدة أكتر من (شهور)", default=3, tracking=True)
    # توزيع العائد (البرامج الدوارة)
    return_split = fields.Boolean(
        string="توزيع العائد تلقائياً (برنامج دوار)", default=False, tracking=True,
        help="لما الجمعية تسدد عائد قسط (أو غرامة)، النظام يعمل قيد يوزّعه على البنود دي بنسبها.")
    split_penalties = fields.Boolean(string="الغرامات المحصلة تدخل في التوزيع", default=True, tracking=True)
    split_capital = fields.Float(string="تعلية رأس المال %", default=3.0, tracking=True)
    split_bad_debt = fields.Float(string="احتياطي ديون معدومة %", default=2.0, tracking=True)
    split_operating = fields.Float(string="مصروفات تشغيل وإدارة %", default=6.0, tracking=True)
    split_association = fields.Float(string="نصيب الجمعية %", default=1.0, tracking=True)
    split_nffcd = fields.Float(string="نصيب المؤسسة %", default=2.0, tracking=True)
    split_total = fields.Float(string="إجمالي توزيع العائد %", compute="_compute_split_total")

    # نموذج تقييم الجمعيات (زيارة دراسة الطلب)
    eval_form = fields.Boolean(string="زيارة الدراسة بنموذج التقييم الرسمي", default=True, tracking=True,
                               help="الزيارة بالدرجات (المقر، الهيكل، السجلات، الدورة المستندية، النقدية) "
                                    "+ 13 مرفق، بدل النجوم.")
    eval_hq_max = fields.Float(string="درجة المقر", default=10.0, tracking=True)
    eval_structure_max = fields.Float(string="درجة الهيكل التنظيمي", default=10.0, tracking=True)
    eval_records_max = fields.Float(string="درجة السجلات الإدارية", default=10.0, tracking=True)
    eval_cycle_max = fields.Float(string="درجة الدورة المستندية المالية", default=10.0, tracking=True)
    eval_cash_max = fields.Float(string="درجة الحركة النقدية", default=5.0, tracking=True)

    # نموذج متابعة الجمعيات (زيارة المتابعة قبل الدفعة التالية)
    followup_form = fields.Boolean(string="زيارة المتابعة بالنموذج الرسمي", default=True, tracking=True,
                                   help="عينة عشوائية من المستفيدين + المرفقات + قرار: صرف الدفعة بمبلغ / عدم صرف / إرجاء.")
    followup_sample_size = fields.Integer(string="عدد المستفيدين في العينة العشوائية", default=7, tracking=True)
    followup_days = fields.Integer(string="زيارة المتابعة بعد صرف الدفعة بـ (يوم)", default=30, tracking=True)

    # المواعيد (الإطار الزمني لبرامج التمويل): كل مدة 0 = بدون تنبيه
    call_date = fields.Date(string="تاريخ نشر الإعلان", tracking=True,
                            help="أول يوم في الإعلان على صفحة المؤسسة. فاضي = بدون مواعيد الإعلان ودراسة الملفات.")
    call_days = fields.Integer(string="مدة الإعلان (يوم)", default=30, tracking=True)
    call_end_date = fields.Date(string="آخر يوم في الإعلان", compute="_compute_deadline_dates")
    review_days = fields.Integer(string="دراسة الملفات خلال (يوم) من نهاية الإعلان", default=30, tracking=True)
    review_end_date = fields.Date(string="آخر يوم لدراسة الملفات", compute="_compute_deadline_dates")
    cheque_days = fields.Integer(string="إصدار شيك التمويل خلال (يوم) من اللجنة", default=30, tracking=True)
    spend_days = fields.Integer(string="الجمعية تصرف للمستفيدين خلال (يوم) من الشيك", default=45, tracking=True)
    lists_days = fields.Integer(string="كشوف التنفيذ خلال (يوم) من الشيك", default=30, tracking=True)

    # كشوف التنفيذ بأسماء المستفيدين (جديد/قائم، إناث/ذكور، القطاع) وشرط السن
    lists_form = fields.Boolean(string="كشوف التنفيذ بأسماء المستفيدين", default=True, tracking=True,
                                help="«استلمنا الكشوف» بيفتح الكشف: الاسم، الرقم القومي، جديد/قائم، القطاع، المبلغ.")
    beneficiary_min_age = fields.Integer(string="أقل سن للمستفيد", default=21, tracking=True)
    beneficiary_max_age = fields.Integer(string="أكبر سن للمستفيد", default=60, tracking=True)

    contract_count = fields.Integer(string="العقود", compute="_compute_contract_count")

    @api.depends("call_date", "call_days", "review_days")
    def _compute_deadline_dates(self):
        for programme in self:
            end = programme.call_date and programme.call_date + timedelta(days=max(programme.call_days, 0))
            programme.call_end_date = end
            programme.review_end_date = end and end + timedelta(days=max(programme.review_days, 0))

    @api.depends("split_capital", "split_bad_debt", "split_operating", "split_association", "split_nffcd")
    def _compute_split_total(self):
        for programme in self:
            programme.split_total = (programme.split_capital + programme.split_bad_debt + programme.split_operating
                                     + programme.split_association + programme.split_nffcd)

    def _compute_contract_count(self):
        groups = self.env["nffcd.funding.contract"]._read_group(
            [("programme_id", "in", self.ids)], ["programme_id"], ["__count"])
        counts = {programme.id: count for programme, count in groups}
        for programme in self:
            programme.contract_count = counts.get(programme.id, 0)

    @api.constrains("rate", "late_fee_rate", "early_repayment_rate", "provision_rate", "grant_rate",
                    "grace_months", "principal_count", "interest_count", "late_fee_grace_days",
                    "termination_months", "provision_months", "grant_late_months", "grant_late_times", "max_tranches", "min_amount", "interest_share_rate", "idle_limit", "idle_months", "conditional_grant", "max_amount",
                    "min_use_percent", "min_registered_years", "return_split", "split_capital", "split_bad_debt",
                    "split_operating", "split_association", "split_nffcd",
                    "due_day_1", "due_day_2", "eval_form", "eval_hq_max", "eval_structure_max",
                    "eval_records_max", "eval_cycle_max", "eval_cash_max")
    def _check_values(self):
        for p in self:
            numbers = (p.rate, p.late_fee_rate, p.early_repayment_rate, p.provision_rate, p.grant_rate,
                       p.grace_months, p.late_fee_grace_days, p.termination_months, p.provision_months, p.grant_late_months, p.grant_late_times,
                       p.interest_share_rate, p.idle_limit, p.idle_months, p.max_tranches,
                       p.min_amount, p.max_amount, p.min_use_percent, p.min_registered_years,
                       p.split_capital, p.split_bad_debt, p.split_operating, p.split_association, p.split_nffcd,
                       p.eval_hq_max, p.eval_structure_max, p.eval_records_max, p.eval_cycle_max, p.eval_cash_max)
            if any(value < 0 for value in numbers):
                raise ValidationError(_("المشكلة: فيه رقم بالسالب في البرنامج «%s».\nالحل: اكتب صفر أو رقماً موجباً.", p.name))
            if p.principal_count < 1 or p.interest_count < 1 or (p.max_tranches < 1 and not p.conditional_grant):
                raise ValidationError(_("المشكلة: عدد الأقساط أو الدفعات لازم يكون 1 على الأقل.\nالحل: صحّح العدد في البرنامج «%s».", p.name))
            if p.return_split and p.conditional_grant:
                raise ValidationError(_("المشكلة: البرنامج «%s» منحة مشروطة، والمنحة مفيهاش توزيع عائد.\n"
                                        "الحل: شيل علامة «توزيع العائد تلقائياً» أو علامة «منحة مشروطة».", p.name))
            if p.return_split and p.split_total <= 0:
                raise ValidationError(_("المشكلة: نسب توزيع العائد كلها صفر في البرنامج «%s».\n"
                                        "الحل: اكتب النسب (مثلاً 3 / 2 / 6 / 1 / 2).", p.name))
            if p.eval_form and not (p.eval_hq_max + p.eval_structure_max + p.eval_records_max
                                    + p.eval_cycle_max + p.eval_cash_max):
                raise ValidationError(_("المشكلة: درجات نموذج التقييم كلها صفر في البرنامج «%s».\n"
                                        "الحل: اكتب الدرجات (مثلاً 10 / 10 / 10 / 10 / 5).", p.name))
            if p.min_use_percent > 100:
                raise ValidationError(_("المشكلة: نسبة الاستخدام أكبر من 100%%.\nالحل: اكتب رقم من 0 إلى 100 في البرنامج «%s».", p.name))
            if p.max_amount and p.min_amount > p.max_amount:
                raise ValidationError(_("المشكلة: أقل مبلغ أكبر من أكبر مبلغ.\nالحل: صحّح حدود المبلغ في البرنامج «%s».", p.name))
            if not (1 <= p.due_day_1 <= 28) or (p.due_day_2 and not (1 <= p.due_day_2 <= 28)):
                raise ValidationError(_("المشكلة: يوم الاستحقاق لازم يكون من 1 إلى 28.\nالحل: صحّح أيام الاستحقاق في البرنامج «%s».", p.name))

    def _contract_values(self):
        """Contract fields filled from this programme (the current engine reads them)."""
        self.ensure_one()
        return {
            "rate": self.rate,
            "frequency": self.interest_frequency,
            "installment_count": self.interest_count,
            "penalty_type": "monthly_rate",
            "penalty_rate": self.late_fee_rate,
            "grace_days": self.late_fee_grace_days,
            "default_days": self.termination_months * 30,
        }

    def _freeze_copy(self):
        """A hidden copy kept by one contract; programme edits never reach it."""
        self.ensure_one()
        source = self.source_id or self
        return self.sudo().with_context(mail_create_nolog=True, tracking_disable=True).copy({
            "name": self.name, "is_copy": True, "active": False, "source_id": source.id,
        })

    def action_view_contracts(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_funding.action_funding_contract")
        action["domain"] = [("programme_id", "=", self.id)]
        action["context"] = {"default_programme_id": self.id}
        return action

    def action_open_guide(self):
        return self.env["nffcd.funding.contract"]._nffcd_open_guide("doc_funding_programme")
