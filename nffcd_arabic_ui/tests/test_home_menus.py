from odoo.tests import HttpCase, TransactionCase, tagged

from ..models.arabic_ui import HOME_HIDDEN, HOME_ICONS, HOME_SEQUENCE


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
        hidden = self.env["ir.ui.menu"].union(*filter(None, map(self._menu, HOME_HIDDEN)))
        hidden.write({"active": True})  # what a module upgrade does
        self.env["nffcd.arabic.ui"]._apply_home_menus()
        self.env["nffcd.arabic.ui"]._apply_home_menus()  # idempotent
        self.assertTrue(hidden)
        self.assertFalse(any(hidden.mapped("active")))
        for xmlid, icon in HOME_ICONS.items():
            menu = self._menu(xmlid)
            if menu:
                self.assertEqual(menu.web_icon, icon)

    def test_hidden_apps_not_shown_even_to_admin(self):
        self.env["nffcd.arabic.ui"]._apply_home_menus()
        admin = self.env.ref("base.user_admin")
        for debug in (False, True):
            visible = self.env["ir.ui.menu"].with_user(admin)._visible_menu_ids(debug=debug)
            for menu in filter(None, map(self._menu, HOME_HIDDEN)):
                self.assertNotIn(menu.id, visible, menu.complete_name)
        roots = self.env["ir.ui.menu"].with_user(admin).load_menus(False)["root"]["children"]
        hidden_ids = {m.id for m in filter(None, map(self._menu, HOME_HIDDEN))}
        self.assertFalse(hidden_ids & set(roots))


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
