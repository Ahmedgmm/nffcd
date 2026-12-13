"""G6: give REF numbers to referrals already sent and REP numbers to replies already done (customer design)."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Seq = env["ir.sequence"]
    lines = env["nffcd.gov.memo.assignment"].search(
        [("ref_name", "=", False), ("memo_id.state", "not in", ("draft", "assign"))], order="id")
    for line in lines:
        vals = {"ref_name": Seq.with_company(line.company_id).next_by_code("nffcd.gov.memo.ref")}
        if line.state == "done":
            vals["reply_name"] = Seq.with_company(line.company_id).next_by_code("nffcd.gov.memo.reply")
        line.write(vals)
