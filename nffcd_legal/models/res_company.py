from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    nffcd_legal_referral_days = fields.Integer(
        string="إحالة تعثر التمويل بعد (يوم تأخير)", default=60,
        help="قسط متأخر أكثر من هذا العدد من الأيام يفتح ملف مخالفة في الشئون القانونية تلقائياً. صفر = بدون إحالة تلقائية.")
    nffcd_legal_grace_days = fields.Integer(string="مهلة الإنذار (يوم)", default=15)
    nffcd_legal_opinion_days = fields.Integer(string="مدة الرد على طلب الرأي القانوني (يوم)", default=7)
    nffcd_legal_risk_high = fields.Monetary(string="خطر عالي من مبلغ", default=500000,
                                            currency_field="currency_id")
    nffcd_legal_risk_medium = fields.Monetary(string="خطر متوسط من مبلغ", default=100000,
                                              currency_field="currency_id")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    nffcd_legal_referral_days = fields.Integer(related="company_id.nffcd_legal_referral_days", readonly=False)
    nffcd_legal_grace_days = fields.Integer(related="company_id.nffcd_legal_grace_days", readonly=False)
    nffcd_legal_opinion_days = fields.Integer(related="company_id.nffcd_legal_opinion_days", readonly=False)
    nffcd_legal_risk_high = fields.Monetary(related="company_id.nffcd_legal_risk_high", readonly=False)
    nffcd_legal_risk_medium = fields.Monetary(related="company_id.nffcd_legal_risk_medium", readonly=False)
