"""Small configurable lists: institution types, services, licence/document types."""

from odoo import fields, models


class NffcdCareInstitutionType(models.Model):
    _name = "nffcd.care.institution.type"
    _description = "نوع مؤسسة رعاية"
    _order = "sequence, id"

    name = fields.Char(string="النوع", required=True, translate=True)
    sequence = fields.Integer(default=10)
    survey_id = fields.Many2one(
        "survey.survey", string="نموذج التقييم",
        help="نموذج التقييم اللي بيفتح في زيارة الإشراف لمؤسسات النوع ده. فاضي = النموذج العام.")
    active = fields.Boolean(default=True)


class NffcdCareService(models.Model):
    _name = "nffcd.care.service"
    _description = "خدمة رعاية"
    _order = "name"

    name = fields.Char(string="الخدمة", required=True, translate=True)
    color = fields.Integer()


class NffcdCareDocumentType(models.Model):
    _name = "nffcd.care.document.type"
    _description = "نوع ترخيص / مستند"
    _order = "sequence, id"

    name = fields.Char(string="نوع المستند", required=True, translate=True)
    sequence = fields.Integer(default=10)
    required = fields.Boolean(string="مطلوب للاعتماد", default=True,
                              help="لازم يكون موجود وساري قبل «طلب اعتماد».")
    has_expiry = fields.Boolean(string="له تاريخ انتهاء", default=True)
    alert_days = fields.Integer(string="تنبيه قبل الانتهاء (يوم)", default=30)
    active = fields.Boolean(default=True)
