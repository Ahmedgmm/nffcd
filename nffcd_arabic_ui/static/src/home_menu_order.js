/** @odoo-module **/
// NFFCD (Ahmed 2026-12-07): the home screen shows apps in the order set by the
// system (menu sequence, see models/arabic_ui.py HOME_SEQUENCE) for every user.
// The theme's default is alphabetical plus a per-browser drag order; both hid
// the central layout, so drag-to-reorder is switched off and old saved orders
// are cleared.
import { useService } from "@web/core/utils/hooks";
import { browser } from "@web/core/browser/browser";
import { patch } from "@web/core/utils/patch";
import { onMounted, onWillUnmount, proxy } from "@odoo/owl";
import { BadirraHomeMenu } from "@web_enterprise_community_responsive_theme/webclient/home_menu/home_menu";

patch(BadirraHomeMenu.prototype, {
    // Same as the theme's setup() minus useSortable (no drag reordering).
    setup() {
        this.menuService = useService("menu");
        this.homeMenu = useService("badirra_home_menu");
        browser.localStorage.removeItem("badirra_homemenu_order");
        this.state = proxy({ order: [] });
        this.onKeydown = this.onKeydown.bind(this);
        onMounted(() => {
            document.addEventListener("keydown", this.onKeydown);
            this.searchRef()?.focus();
        });
        onWillUnmount(() => document.removeEventListener("keydown", this.onKeydown));
    },
    loadOrder() {
        return [];
    },
    saveOrder() {},
    onAppDrop() {},
    // Server order = menu sequence (load_menus already returns apps sorted).
    applyOrder(apps) {
        return [...apps];
    },
});
