from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestEngProject(TransactionCase):
    """P3b engineering projects: BOQ + cost rule, technical approval, contractor PO, acceptance, draft asset."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.env["citadel.authority.policy"].search(
            [("company_id", "=", cls.company.id), ("document_type", "=", "eng_project")]).active = False
        cls.contractor = cls.env["res.partner"].create({"name": "مقاول اختبار"})
        cls.dept = cls.env["hr.department"].create({"name": "فرع اختبار", "company_id": cls.company.id})
        cls.employee = cls.env["hr.employee"].create({"name": "عضو لجنة", "company_id": cls.company.id})
        Account = cls.env["account.account"].with_company(cls.company)
        acc = Account.search([("account_type", "=", "asset_fixed")], limit=1) or Account.search([], limit=1)
        exp = Account.search([("account_type", "=", "expense_depreciation")], limit=1) or acc
        journal = cls.env["account.journal"].search([("company_id", "=", cls.company.id), ("type", "=", "general")], limit=1)
        cls.category = cls.env["account.asset.category"].create({
            "name": "مباني اختبار", "company_id": cls.company.id, "journal_id": journal.id,
            "account_asset_id": acc.id, "account_depreciation_id": acc.id,
            "account_depreciation_expense_id": exp.id})
        cls.approver = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "معتمد فني", "login": "nffcd.eng.approver",
            "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
            "group_ids": [Command.set([cls.env.ref("base.group_user").id,
                                       cls.env.ref("citadel_authority.group_citadel_authority_user").id,
                                       cls.env.ref("project.group_project_user").id])]})

    def _project(self):
        project = self.env["project.project"].create({
            "name": "ترميم سور", "nffcd_is_engineering": True, "company_id": self.company.id,
            "nffcd_eng_department_id": self.dept.id, "nffcd_eng_contractor_id": self.contractor.id})
        with self.assertRaises(UserError):
            project.action_nffcd_eng_start_study()  # need memo first
        project.nffcd_eng_need = "السور واقع ومحتاج ترميم"
        project.action_nffcd_eng_start_study()
        self.assertEqual(project.nffcd_eng_stage, "study")
        self.assertTrue(project.account_id)
        project.nffcd_boq_line_ids = [
            Command.create({"kind": "material", "name": "طوب", "quantity": 1000, "price_unit": 2}),
            Command.create({"kind": "external", "name": "مصنعية بناء", "quantity": 1, "price_unit": 1000}),
        ]
        return project

    def test_cost_rule_and_no_policy(self):
        project = self._project()
        # materials 2000 + external 1000 + supervision 10% ext 100 + overhead 20% mat 400 + return 5% mat 100
        self.assertAlmostEqual(project.nffcd_eng_estimate, 3600.0)
        project.action_nffcd_eng_request_approval()
        self.assertEqual(project.nffcd_eng_stage, "execution", "no policy: straight to execution")
        with self.assertRaises(UserError):
            project.nffcd_boq_line_ids[0].quantity = 5  # BOQ locked after approval
        action = project.action_nffcd_eng_contractor_po()
        po = self.env["purchase.order"].browse(action["res_id"])
        self.assertEqual(po.project_id, project)
        self.assertEqual(po.partner_id, self.contractor)
        self.assertAlmostEqual(po.amount_untaxed, 3000.0)
        po.button_confirm()
        project.invalidate_recordset()
        self.assertAlmostEqual(project.nffcd_eng_retention, 150.0)
        with self.assertRaises(UserError):
            project.action_nffcd_eng_initial()  # committee missing
        committee = self.env["citadel.committee"].create({
            "name": "لجنة استلام المبنى", "committee_type": "eng_receipt", "scope": "document",
            "company_id": project.company_id.id or self.env.company.id,
            "member_ids": [Command.set((self.employee | self.env["hr.employee"].create([
                {"name": "مهندس استلام %s" % i, "company_id": project.company_id.id or self.env.company.id}
                for i in (1, 2)])).ids)],
        })
        project.citadel_committee_id = committee
        project.action_nffcd_eng_initial()
        self.assertEqual(project.nffcd_eng_stage, "initial")
        frozen = project.citadel_committee_decision_id
        self.assertEqual(frozen._citadel_members(), committee.member_ids)
        self.assertEqual(committee.state, "active", "used committee is formed and locked")
        project.nffcd_eng_initial_notes = "تشطيب الزاوية"
        with self.assertRaises(UserError):
            project.action_nffcd_eng_final()  # notes not fixed
        project.nffcd_eng_notes_fixed = True
        project.action_nffcd_eng_final()
        with self.assertRaises(UserError):
            project.action_nffcd_eng_deliver_asset()  # category missing
        project.write({"nffcd_eng_asset_category_id": self.category.id, "nffcd_eng_receiving_department_id": self.dept.id})
        project.action_nffcd_eng_deliver_asset()
        self.assertEqual(project.nffcd_eng_stage, "delivered")
        asset = project.nffcd_eng_asset_id
        self.assertEqual(asset.state, "draft")
        self.assertAlmostEqual(asset.value, 3600.0, msg="nothing posted yet: estimate value")
        self.assertEqual(asset.category_id, self.category)
        for report in ("report_eng_study", "report_eng_initial", "report_eng_final"):
            html, _t = self.env["ir.actions.report"]._render_qweb_html(f"nffcd_manufacturing_Plus.{report}", project.ids)
            self.assertIn(project.name, html.decode())

    def test_technical_approval_policy(self):
        role = self.env["citadel.authority.role"].create({
            "name": "معتمد فني", "code": "ENG_TECH", "company_id": self.company.id,
            "user_ids": [Command.set(self.approver.ids)]})
        policy = self.env["citadel.authority.policy"].create({
            "name": "اعتماد فني للمشروعات الهندسية", "company_id": self.company.id, "document_type": "eng_project",
            "step_ids": [Command.create({"sequence": 10, "role_id": role.id})]})
        self.assertEqual(policy.res_model, "project.project")
        project = self._project()
        project.action_nffcd_eng_request_approval()
        self.assertEqual(project.nffcd_eng_stage, "approval")
        self.assertEqual(project.citadel_authority_state, "pending")
        project.citadel_authority_request_id.with_user(self.approver)._citadel_reject("السعر عالي")
        project.action_nffcd_eng_back_to_study()
        self.assertEqual(project.nffcd_eng_stage, "study")
        project.nffcd_boq_line_ids[0].price_unit = 1.5
        project.action_nffcd_eng_request_approval()
        project.citadel_authority_request_id.with_user(self.approver).action_approve()
        self.assertEqual(project.nffcd_eng_stage, "execution")
