import json

from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

# module -> {top management level: its approval groups}
TOP = {
    "group_top_executive": [
        "nffcd_legal.group_legal_executive", "nffcd_funding.group_funding_executive", "nffcd_hr.group_hr_executive",
        "nffcd_warehouse_Plus.group_exhibition_executive", "nffcd_governance.group_gov_executive"],
    "group_top_committee": ["nffcd_funding.group_funding_committee"],
    "group_top_board": ["nffcd_funding.group_funding_board", "nffcd_warehouse_Plus.group_exhibition_board"],
}
# Loose on purpose: given through «الإدارة العليا», or to every employee.
HIDDEN = {xmlid for groups in TOP.values() for xmlid in groups} | {"nffcd_warehouse_Plus.group_issue_requester"}


@tagged("post_install", "-at_install")
class TestPermissionLevels(TransactionCase):

    def test_no_loose_checkbox(self):
        data = self.env["ir.model.data"].search([("model", "=", "res.groups"), ("module", "=like", "nffcd%")])
        for record in data:
            group = self.env["res.groups"].browse(record.res_id)
            if record.complete_name not in HIDDEN:
                self.assertTrue(group.privilege_id.category_id, record.complete_name)

    def test_top_management_reaches_every_app(self):
        for index, (level, xmlids) in enumerate(TOP.items()):
            user = new_test_user(self.env, "top_level_%s" % index, groups="citadel_authority.%s" % level)
            for xmlid in xmlids:
                group = self.env.ref(xmlid, raise_if_not_found=False)
                if group:
                    self.assertTrue(user.has_group(xmlid), xmlid)
                    self.assertIn(user, group.all_user_ids, xmlid)

    def test_required_group_accepts_top_management(self):
        """A role limited to an app group also accepts users who get that group from a higher level."""
        user = new_test_user(self.env, "top_required", groups="citadel_authority.group_top_executive")
        role = self.env["citadel.authority.role"].create({
            "name": "Top", "code": "TOP_TEST", "company_id": self.env.company.id, "user_ids": [(6, 0, user.ids)],
            "required_group_id": self.env.ref("citadel_authority.group_citadel_authority_user").id,
        })
        document = self.env["purchase.order"].new({"company_id": self.env.company.id})
        self.assertEqual(role._citadel_resolve_users(document), user)


@tagged("post_install", "-at_install")
class TestPermissionScreen(HttpCase):

    def test_lists_show_without_developer_mode(self):
        """The user form lists every app of ours as a dropdown, with no loose checkbox."""
        user = new_test_user(self.env, "screen_levels", groups="base.group_user")
        names = self.env["res.groups.privilege"].with_context(lang=self.env.ref("base.user_admin").lang).search(
            [("category_id", "in", [
                self.env.ref("citadel_authority.module_category_nffcd_programs").id,
                self.env.ref("citadel_authority.module_category_citadel_authority").id])]).filtered("group_ids").mapped("name")
        self.browser_js("/odoo/action-base.action_res_users/%s" % user.id, """
            (async () => {
                const names = %s;
                const wait = (ms) => new Promise((r) => setTimeout(r, ms));
                const field = () => document.querySelector(".o_field_res_user_group_ids");
                for (let i = 0; i < 100 && !field(); i++) { await wait(100); }
                const el = field();
                if (!el) { console.error("permissions not on screen"); return; }
                await wait(300);
                const missing = names.filter((n) => !el.textContent.includes(n));
                const boxes = el.querySelectorAll("input[type=checkbox]").length;
                if (missing.length || boxes) { console.error("missing: " + missing + " checkboxes: " + boxes); return; }
                console.log("test successful");
            })()""" % json.dumps(names), ready="!!document.querySelector('.o_form_view')", login="admin")
