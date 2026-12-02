{
    "name": "NFFCD Manufacturing Plus",
    "version": "20.0.2.2.0",
    "category": "Manufacturing/Manufacturing",
    "summary": "كل تخصيصات التصنيع في NFFCD: تفعيل التصنيع للجهة بزرار واحد (3 مخازن)، بنود تكلفة بنسبة مئوية في قائمة المواد، وسعر البيع من هامش الربح، والمقايسات من أمر البيع",
    "description": "Merged 2026-11-29 from nffcd_mrp_percentage_cost (20.0.1.1.0) and nffcd_product_profit_margin (20.0.1.0.0).",
    "depends": ["mrp_account", "sale_mrp", "citadel_authority", "hr"],
    "data": [
        "security/ir.access.csv",
        "data/estimate_data.xml",
        "report/estimate_reports.xml",
        "views/mfg_enable_views.xml",
        "views/product_template_views.xml",
        "views/mrp_bom_views.xml",
        "views/product_profit_margin_views.xml",
        "views/sale_order_views.xml",
        "report/mrp_report_mo_overview.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "nffcd_manufacturing_Plus/static/src/xml/mrp_mo_overview.xml",
        ],
    },
    "author": "NFFCD",
    "license": "LGPL-3",
    "installable": True,
}
