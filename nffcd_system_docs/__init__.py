from . import models


def post_init_hook(env):
    env["nffcd.doc.article"]._nffcd_apply_section_groups()
