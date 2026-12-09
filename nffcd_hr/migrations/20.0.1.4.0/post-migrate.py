def migrate(cr, version):
    """Sitting fees now read members/secretary from a committee; drop the old wizard tables."""
    cr.execute("DROP TABLE IF EXISTS nffcd_pay_wiz_member_rel, nffcd_pay_wiz_secretary_rel CASCADE")
