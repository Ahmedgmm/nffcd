"""P4a-2 B3: the seeded revolving programmes (Upper Egypt / Giza loans) split their return.

Seed data is noupdate, so switch it on here for databases that already have the module.
Contract copies (``is_copy``) keep their frozen numbers: live contracts are not changed.
"""


def migrate(cr, version):
    cr.execute("""
        UPDATE nffcd_funding_programme p SET return_split = TRUE
          FROM ir_model_data d
         WHERE d.module = 'nffcd_funding' AND d.model = 'nffcd.funding.programme'
           AND d.name IN ('programme_upper_egypt', 'programme_giza') AND d.res_id = p.id
           AND COALESCE(p.conditional_grant, FALSE) = FALSE
    """)
