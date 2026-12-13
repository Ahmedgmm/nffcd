"""G6: memos decided before the paper cycle count as round 1; old lines are «تنفيذ».
State values are unchanged (only labels), so every existing memo stays valid."""


def migrate(cr, version):
    cr.execute("UPDATE nffcd_gov_memo SET decision_round = 1 "
               "WHERE decision IN ('approve', 'route', 'reject') AND COALESCE(decision_round, 0) = 0")
    cr.execute("UPDATE nffcd_gov_memo_assignment SET line_type = 'execute' WHERE line_type IS NULL")
