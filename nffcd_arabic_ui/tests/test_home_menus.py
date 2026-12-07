from odoo.tests import HttpCase, TransactionCase, tagged

from ..models.arabic_ui import HOME_ADMIN_ONLY, HOME_ICONS, HOME_SEQUENCE


@tagged("post_install", "-at_install")
class TestHomeMenus(TransactionCase):
    def _menu(self, xmlid):
        return self.env.ref(xmlid, raise_if_not_found=False)

    def test_layout_reapplied(self):
        docs = self._menu(HOME_SEQUENCE[0])
        if docs:
            docs.sequence = 999
        self.env["nffcd.arabic.ui"]._apply_home_menus()
        present = [m for m in map(self._menu, HOME_SEQUENCE) if m]
        self.assertEqual([m.sequence for m in present], sorted(m.sequence for m in present))
        admin = self.env.ref("base.group_system")
        for menu in filter(None, map(self._menu, HOME_ADMIN_ONLY)):
            self.assertEqual(menu.group_ids, admin, menu.complete_name)
        for xmlid, icon in HOME_ICONS.items():
            menu = self._menu(xmlid)
            if menu:
                self.assertEqual(menu.web_icon, icon)

    def test_hidden_apps_not_shown_to_employee(self):
        user = self.env["res.users"].create({
            "name": "Home menu employee", "login": "home_menu_employee",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])]})
        visible = self.env["ir.ui.menu"].with_user(user)._visible_menu_ids()
        for menu in filter(None, map(self._menu, HOME_ADMIN_ONLY)):
            self.assertNotIn(menu.id, visible, menu.complete_name)


@tagged("post_install", "-at_install")
class TestHomeMenuOrderUi(HttpCase):
    def test_home_screen_follows_system_order(self):
        # A stale per-browser drag order must be ignored; tiles = load_menus order.
        code = """
            (async () => {
                localStorage.setItem("badirra_homemenu_order", JSON.stringify(["base.menu_administration"]));
                const menus = await (await fetch("/web/webclient/load_menus")).json();
                const want = menus.root.children.map((id) => menus[id].name);
                for (let i = 0; i < 100; i++) {
                    const got = [...document.querySelectorAll(".o_badirra_app_icon_label")].map((e) => e.textContent.trim());
                    if (got.length) {
                        if (JSON.stringify(got) === JSON.stringify(want)) {
                            console.log("test successful");
                        } else {
                            console.error("home order mismatch: " + got.join(",") + " != " + want.join(","));
                        }
                        return;
                    }
                    await new Promise((r) => setTimeout(r, 100));
                }
                console.error("home menu tiles not found");
            })();
        """
        self.browser_js("/odoo/action-menu", code, login="admin", timeout=90)
