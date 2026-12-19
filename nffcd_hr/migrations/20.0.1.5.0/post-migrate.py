"""S10: job positions that existed before the job-request approval are treated as approved."""


def migrate(cr, version):
    cr.execute("UPDATE hr_job SET nffcd_request_approved = TRUE WHERE nffcd_request_approved IS NOT TRUE")
