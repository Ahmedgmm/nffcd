{
    "name": "NFFCD Warehouse Plus",
    "version": "20.0.1.1.0",
    "category": "Inventory/Inventory",
    "summary": "كل تخصيصات المخازن في NFFCD: قصر المستخدمين على مخازنهم، ومسؤول المخزن يرى مخزنه",
    "author": "NFFCD",
    "license": "LGPL-3",
    "depends": ["stock", "citadel_authority"],
    "data": [
        "security/security.xml",
        "security/ir.access.csv",
        "views/res_users_views.xml",
        "views/stock_warehouse_views.xml",
    ],
    "installable": True,
}
