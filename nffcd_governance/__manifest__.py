{
    "name": "NFFCD Governance",
    "version": "20.0.1.0.0",
    "category": "Productivity",
    "summary": "الحوكمة: مجلس الأمناء واللجان، الاجتماعات وجدول الأعمال، الحضور والنصاب، المحاضر",
    "author": "NFFCD",
    "license": "LGPL-3",
    "depends": ["mail", "calendar", "hr", "citadel_authority"],
    "data": [
        "security/security.xml",
        "security/ir.access.csv",
        "views/gov_board_views.xml",
        "views/gov_meeting_views.xml",
        "views/menus.xml",
        "report/meeting_report.xml",
    ],
    "application": True,
    "installable": True,
}
