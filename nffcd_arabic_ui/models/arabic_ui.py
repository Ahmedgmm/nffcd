import logging

from odoo import api, models
from odoo.tools.misc import file_path
from odoo.tools.translate import TranslationImporter

_logger = logging.getLogger(__name__)

# Non-translatable data whose stored name is English (or a wrong Arabic term).
STOCK_LOCATION_NAMES = {
    "stock.stock_location_suppliers": "الموردون",
    "stock.stock_location_customers": "العملاء",
}
PAYMENT_METHOD_LINE_NAMES = {
    "Manual Payment": "الدفع اليدوي",
    "Manual": "الدفع اليدوي",
    "Checks": "الشيكات",
    "الفحوصات": "الشيكات",
    "Visa": "فيزا",
}


# Home-screen layout (Ahmed 2026-12-06): main business apps first, then programs → HR →
# daily → admin. Re-applied on every upgrade and server start, because the owning
# modules rewrite their root menus when they are upgraded.
HOME_SEQUENCE = [
    # main business
    "account.menu_finance", "purchase.menu_purchase_root", "stock.menu_stock_root",
    "nffcd_warehouse_Plus.menu_nffcd_issue_root", "mrp.menu_mrp_root", "sale.sale_menu_root",
    "point_of_sale.menu_point_root", "citadel_authority.menu_citadel_authority_root",
    # programs
    "nffcd_funding.menu_funding_root", "nffcd_social_care.menu_care_root", "nffcd_governance.menu_gov_root",
    "nffcd_governance.menu_gov_office_root", "nffcd_legal.menu_legal_root", "project.menu_main_pm",
    # HR
    "hr.menu_hr_root", "hr_attendance.menu_hr_attendance_root", "hr_holidays.menu_hr_holidays_root",
    "om_hr_payroll.menu_hr_payroll_root", "hr_recruitment.menu_hr_recruitment_root",
    "hr_expense.menu_hr_expense_root", "fleet.menu_root",
    "maintenance.menu_maintenance_title", "repair.menu_repair_order",
    # daily
    "om_hr_base.menu_my_hr", "mail.menu_root_discuss", "project_todo.menu_todo_todos",
    "contacts.menu_contacts", "nffcd_system_docs.menu_doc_root",
    # hidden (admin only)
    "calendar.mail_menu_calendar", "spreadsheet_dashboard.spreadsheet_dashboard_menu_root",
    "hr_timesheet.timesheet_menu_root",
]
HOME_SEQUENCE_START = 2
# Unused apps: kept installed, shown to the system administrator only. Surveys live in
# «الرعاية الاجتماعية ← الإعدادات ← نماذج التقييم»; recruitment exams open from the job;
# volunteer hours from «الموظفون ← المتطوعين»; meetings from «الحوكمة» (Ahmed 2026-12-06).
HOME_ADMIN_ONLY = [
    "crm.crm_menu_root", "om_approval.menu_om_approval_root", "survey.menu_surveys",
    "base.menu_tests", "calendar.mail_menu_calendar", "hr_timesheet.timesheet_menu_root",
    "spreadsheet_dashboard.spreadsheet_dashboard_menu_root",
]
# Technical only: shown in developer mode, never on the normal home screen.
HOME_GROUPS = {
    "utm.menu_link_tracker_root": ["base.group_no_one"],
}
HOME_ICONS = {
    "citadel_authority.menu_citadel_authority_root": "nffcd_arabic_ui,static/description/authority_icon.png",
    "om_hr_base.menu_my_hr": "nffcd_arabic_ui,static/description/my_hr_icon.png",
    "om_hr_payroll.menu_hr_payroll_root": "nffcd_arabic_ui,static/description/payroll_icon.png",
}


class NffcdArabicUi(models.AbstractModel):
    _name = "nffcd.arabic.ui"
    _description = "واجهة عربية"

    @api.model
    def _apply(self):
        """Force the Arabic overrides over empty/English core translations."""
        if self.env["res.lang"].search_count([("code", "=", "ar_001")]):
            importer = TranslationImporter(self.env.cr, verbose=False)
            importer.load_file(file_path("nffcd_arabic_ui/i18n/ar_001.po"), "ar_001")
            importer.save(overwrite=True, force_overwrite=True)
        for xmlid, name in STOCK_LOCATION_NAMES.items():
            location = self.env.ref(xmlid, raise_if_not_found=False)
            if location and location.name != name:
                location.sudo().name = name
        lines = self.env["account.payment.method.line"].sudo().with_context(active_test=False).search(
            [("name", "in", list(PAYMENT_METHOD_LINE_NAMES))])
        for line in lines:
            line.name = PAYMENT_METHOD_LINE_NAMES[line.name]
        self._apply_home_menus()
        return True

    @api.model
    def _apply_home_menus(self):
        """Order, icons and visibility of the home-screen apps; writes only what differs."""
        menus = self.env["ir.ui.menu"].sudo().with_context(active_test=False)

        def menu(xmlid):
            record = self.env.ref(xmlid, raise_if_not_found=False)
            return record if record and record._name == "ir.ui.menu" else menus

        def groups(xmlids):
            return self.env["res.groups"].browse(
                [g.id for g in map(lambda x: self.env.ref(x, raise_if_not_found=False), xmlids) if g])

        for index, xmlid in enumerate(HOME_SEQUENCE):
            record, sequence = menu(xmlid), HOME_SEQUENCE_START + index
            if record and record.sequence != sequence:
                record.sequence = sequence
        admin = groups(["base.group_system"])
        for xmlid in HOME_ADMIN_ONLY:
            record = menu(xmlid)
            if record and admin and record.group_ids != admin:
                record.group_ids = admin
        for xmlid, group_xmlids in HOME_GROUPS.items():
            record, wanted = menu(xmlid), groups(group_xmlids)
            if record and wanted and record.group_ids != wanted:
                record.group_ids = wanted
        for xmlid, icon in HOME_ICONS.items():
            record = menu(xmlid)
            if record and record.web_icon != icon:
                record.web_icon = icon
        return True

    def _register_hook(self):
        super()._register_hook()
        try:
            with self.env.cr.savepoint():
                self._apply_home_menus()
        except Exception:  # never block the server start for a cosmetic layout
            _logger.warning("NFFCD home-screen layout not applied", exc_info=True)
