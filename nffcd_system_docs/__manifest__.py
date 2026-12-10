{
    "name": "NFFCD System Guide",
    "version": "20.0.1.97.0",
    "category": "Productivity",
    "summary": "دليل النظام: مقالات بالعربي تشرح كل أجزاء نظام NFFCD للمستخدمين والإدارة",
    "author": "NFFCD",
    "license": "LGPL-3",
    "depends": ["base", "web", "mail", "html_editor"],
    "data": [
        "security/security.xml",
        "security/ir.access.csv",
        "views/doc_article_views.xml",
        "views/doc_feedback_views.xml",
        "data/doc_articles.xml",
    ],
    "post_init_hook": "post_init_hook",
    "assets": {
        "web.assets_backend": [
            "nffcd_system_docs/static/src/js/doc_anchor.js",
            "nffcd_system_docs/static/src/scss/doc_links.scss",
            "nffcd_system_docs/static/src/js/tours/accounting_tours.js",
            "nffcd_system_docs/static/src/js/try_tour.js",
            "nffcd_system_docs/static/src/scss/try_tour.scss",
        ],
    },
    "application": True,
    "installable": True,
}
