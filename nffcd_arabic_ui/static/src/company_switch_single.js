/** @odoo-module **/
// Ahmed 2026-12-10: clicking a company name in the top-right switcher opens THAT
// company only (standard Odoo also ticks all its branches/«الأنشطة»). The checkbox
// next to each name still ticks a company with its branches, to view several together.
import { patch } from "@web/core/utils/patch";
import { CompanySelector } from "@web/webclient/switch_company_menu/switch_company_menu";

patch(CompanySelector.prototype, {
    switchCompany(mode, companyId) {
        if (mode === "loginto") {
            this.selectedCompaniesIds.splice(0, this.selectedCompaniesIds.length, companyId);
            this.apply();
            this.dropdownState.close?.();
            return;
        }
        return super.switchCompany(...arguments);
    },
});
