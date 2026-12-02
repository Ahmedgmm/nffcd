from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "nffcd_governance")
class TestGovernanceArchive(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env["res.company"].create({"name": "جهة اختبار الأرشيف"})
        Users = cls.env["res.users"].with_context(no_reset_password=True)

        def user(login, *xmlids):
            return Users.create({
                "name": login, "login": login, "company_id": cls.company.id,
                "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([cls.env.ref(x).id for x in ("base.group_user",) + xmlids])],
            })

        cls.office = user("qa.arc.office.t", "nffcd_governance.group_gov_office")
        cls.executive = user("qa.arc.ed.t", "nffcd_governance.group_gov_executive")
        cls.clerk = user("qa.arc.clerk.t")
        cls.dept = cls.env["hr.department"].create({"name": "الأرشيف (اختبار)", "company_id": cls.company.id})

    def _as(self, record, user):
        return record.with_user(user).with_company(self.company)

    def _new(self, **vals):
        vals = dict({"title": "ملف اختبار", "doc_type": "letter", "department_id": self.dept.id}, **vals)
        return self._as(self.env["nffcd.gov.archive"], self.office).create(vals)

    def test_keep_years_and_number(self):
        rec = self._new(doc_date=date(2020, 1, 15))
        self.assertTrue(rec.name.startswith("ARC/"))
        self.assertEqual(rec.keep_years, 7)
        self.assertEqual(rec.keep_until, date(2027, 1, 15))
        cheque = self._new(doc_type="cheque", doc_date=date(2020, 1, 15))
        self.assertEqual(cheque.keep_until, date(2025, 1, 15))
        board = self._new(doc_type="board")
        self.assertFalse(board.keep_until)
        self.assertIn("حفظ دائم", board.next_step)
        with self.assertRaises(UserError):
            board.unlink()

    def test_destroy_flow(self):
        fresh = self._new()
        with self.assertRaises(UserError):
            fresh.action_request_destroy()          # keep_until not reached
        old = self._new(doc_date=date(2010, 1, 1))
        self.assertTrue(old.is_expired)
        with self.assertRaises(UserError):
            old.action_request_destroy()            # no reason
        old.destroy_note = "انتهت مدة الحفظ - محضر 1"
        with self.assertRaises(UserError):
            self._as(old, self.clerk).action_request_destroy()
        old.action_request_destroy()
        self.assertEqual(old.state, "to_destroy")
        self.assertIn(self.executive, old.sudo().activity_ids.user_id)
        with self.assertRaises(UserError):
            old.action_approve_destroy()            # office cannot approve
        self._as(old, self.executive).action_reject_destroy()
        self.assertEqual(old.state, "archived")
        old.action_request_destroy()
        self._as(old, self.executive).action_approve_destroy()
        self.assertEqual(old.state, "destroyed")
        self.assertEqual(old.destroy_by_id, self.executive)
        self.assertFalse(old.sudo().activity_ids)
        with self.assertRaises(UserError):
            old.title = "تعديل"

    def test_clerk_cannot_read(self):
        rec = self._new()
        with self.assertRaises(AccessError):
            self._as(rec, self.clerk).read(["title"])

    def test_one_click_letter(self):
        Letter = self._as(self.env["nffcd.gov.letter"], self.office)
        att = self._as(self.env["ir.attachment"], self.office).create({"name": "scan.txt", "raw": b"scan"})
        letter = Letter.create({"direction": "in", "party": "وزارة", "subject": "خطاب للأرشفة",
                                "attachment_ids": [Command.link(att.id)]})
        letter.action_register()
        self.assertEqual(letter.archive_count, 0)
        action = letter.action_gov_archive()
        archive = self.env["nffcd.gov.archive"].browse(action["res_id"])
        self.assertEqual(archive.doc_type, "letter")
        self.assertEqual(archive.source_ref, letter)
        self.assertEqual(archive.doc_date, letter.date)
        self.assertEqual(len(archive.attachment_ids), 1)
        self.assertEqual(archive.attachment_ids.res_model, "nffcd.gov.archive")
        letter.invalidate_recordset(["archive_count"])
        self.assertEqual(letter.archive_count, 1)
        self.assertEqual(letter.action_gov_archive()["res_id"], archive.id)   # no duplicate
        with self.assertRaises(UserError):
            self._as(letter, self.clerk).sudo(False).action_gov_archive()
