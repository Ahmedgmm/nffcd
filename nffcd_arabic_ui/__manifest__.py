{
    "name": "NFFCD Arabic UI",
    "summary": "Arabic (ar_001) overrides and the grouped home-screen app layout",
    "version": "20.0.1.5.0",
    "category": "Hidden",
    "author": "NFFCD",
    "license": "LGPL-3",
    "depends": ["purchase_stock", "stock_account", "account", "web_enterprise_community_responsive_theme"],
    "data": ["data/apply_translations.xml"],
    "assets": {
        "web.assets_backend": [
            "nffcd_arabic_ui/static/src/home_menu_order.js",
            "nffcd_arabic_ui/static/src/company_switch_single.js",
        ],
    },
    "installable": True,
}
