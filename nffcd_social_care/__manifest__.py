{
    "name": "NFFCD Social Care",
    "version": "20.0.1.0.0",
    "category": "Services",
    "summary": "الرعاية الاجتماعية: ملف المؤسسة، التراخيص، الاعتماد، زيارات الإشراف ونماذج التقييم، التوصيات، المستفيدين، التقارير",
    "author": "NFFCD",
    "license": "LGPL-3",
    "depends": ["mail", "analytic", "survey", "hr", "citadel_authority"],
    "data": [
        "security/security.xml",
        "security/ir.access.csv",
        "data/care_data.xml",
        "data/care_survey.xml",
        "report/institution_report.xml",
        "views/institution_views.xml",
        "views/visit_views.xml",
        "views/beneficiary_views.xml",
        "views/config_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "nffcd_social_care/static/src/gps/*",
        ],
    },
    "application": True,
    "installable": True,
}
