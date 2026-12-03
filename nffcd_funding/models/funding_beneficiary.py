"""P4a-2 C4: execution lists (كشوف التنفيذ) of a paid tranche.

Customer rule (microfinance timelines item 11): within the programme's ``lists_days`` from the
cheque the association sends the names of the beneficiaries, the amount each one got and the
project classification: new/existing, female/male, agri/craft/trade/service. Beneficiaries must
be aged between the programme's ``beneficiary_min_age`` and ``beneficiary_max_age`` (21–60).
Age and gender are read from the Egyptian national ID when it is typed. The follow-up visit
can draw its random sample from these lists.
"""

import random
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .funding_visit import SECTORS

KINDS = [("new", "جديد"), ("existing", "قائم")]
GENDERS = [("female", "أنثى"), ("male", "ذكر")]


def national_id_info(national_id, on_date):
    """Return (age, gender) from a 14-digit Egyptian national ID, or (None, None)."""
    nid = (national_id or "").strip()
    if len(nid) != 14 or not nid.isdigit() or nid[0] not in "23":
        return None, None
    try:
        birth = date(1900 + 100 * (int(nid[0]) - 2) + int(nid[1:3]), int(nid[3:5]), int(nid[5:7]))
    except ValueError:
        return None, None
    age = on_date.year - birth.year - ((on_date.month, on_date.day) < (birth.month, birth.day))
    return age, "male" if int(nid[12]) % 2 else "female"


class NffcdFundingBeneficiary(models.Model):
    _name = "nffcd.funding.beneficiary"
    _description = "مستفيد في كشف التنفيذ"
    _order = "tranche_id, id"

    tranche_id = fields.Many2one("nffcd.funding.tranche", string="الدفعة", required=True, ondelete="cascade",
                                 index=True)
    contract_id = fields.Many2one(related="tranche_id.contract_id", store=True, index=True, string="العقد")
    partner_id = fields.Many2one(related="contract_id.partner_id", store=True, string="الجمعية")
    programme_id = fields.Many2one(related="contract_id.programme_id", store=True, string="البرنامج")
    company_id = fields.Many2one(related="tranche_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="tranche_id.currency_id")
    name = fields.Char(string="اسم المستفيد", required=True)
    national_id = fields.Char(string="الرقم القومي", help="14 رقم. السن والنوع بيتملوا منه لوحدهم.")
    address = fields.Char(string="العنوان")
    age = fields.Integer(string="السن", compute="_compute_from_national_id", store=True, readonly=False)
    gender = fields.Selection(GENDERS, string="النوع", compute="_compute_from_national_id", store=True,
                              readonly=False)
    kind = fields.Selection(KINDS, string="المشروع", default="new", required=True)
    sector = fields.Selection(SECTORS, string="القطاع", required=True, default="trade")
    amount = fields.Monetary(string="قيمة التمويل", currency_field="currency_id")
    age_ok = fields.Boolean(string="السن مقبول", compute="_compute_age_ok", store=True)

    @api.depends("national_id", "tranche_id.cheque_date")
    def _compute_from_national_id(self):
        for line in self:
            age, gender = national_id_info(line.national_id, line.tranche_id.cheque_date or fields.Date.today())
            if age is not None:
                line.age, line.gender = age, gender

    @api.depends("age", "programme_id.beneficiary_min_age", "programme_id.beneficiary_max_age")
    def _compute_age_ok(self):
        for line in self:
            low, high = line.programme_id.beneficiary_min_age, line.programme_id.beneficiary_max_age
            line.age_ok = bool(line.age) and (not low or line.age >= low) and (not high or line.age <= high)

    @api.constrains("national_id")
    def _check_national_id(self):
        for line in self.filtered("national_id"):
            if national_id_info(line.national_id, fields.Date.today())[0] is None:
                raise ValidationError(_("المشكلة: الرقم القومي «%(nid)s» (%(name)s) مش صحيح.\n"
                                        "الحل: اكتب الـ 14 رقم زي ما هم في البطاقة، أو سيبه فاضي واكتب السن والنوع.",
                                        nid=line.national_id, name=line.name))


class NffcdFundingTrancheLists(models.Model):
    _inherit = "nffcd.funding.tranche"

    lists_form = fields.Boolean(related="contract_id.programme_id.lists_form")
    beneficiary_ids = fields.One2many("nffcd.funding.beneficiary", "tranche_id", string="كشف التنفيذ")
    list_count = fields.Integer(string="عدد المستفيدين", compute="_compute_list_summary")
    list_total = fields.Monetary(string="إجمالي التمويل للمستفيدين", compute="_compute_list_summary")
    list_new = fields.Integer(string="جديد", compute="_compute_list_summary")
    list_existing = fields.Integer(string="قائم", compute="_compute_list_summary")
    list_female = fields.Integer(string="إناث", compute="_compute_list_summary")
    list_male = fields.Integer(string="ذكور", compute="_compute_list_summary")
    list_agri = fields.Integer(string="زراعي", compute="_compute_list_summary")
    list_craft = fields.Integer(string="حرفي", compute="_compute_list_summary")
    list_trade = fields.Integer(string="تجاري", compute="_compute_list_summary")
    list_service = fields.Integer(string="خدمي", compute="_compute_list_summary")
    list_bad_age = fields.Integer(string="سن خارج الحدود", compute="_compute_list_summary")

    @api.depends("beneficiary_ids.kind", "beneficiary_ids.gender", "beneficiary_ids.sector",
                 "beneficiary_ids.amount", "beneficiary_ids.age_ok")
    def _compute_list_summary(self):
        for tranche in self:
            lines = tranche.beneficiary_ids
            count = lambda field, value: len(lines.filtered(lambda b: b[field] == value))  # noqa: E731
            tranche.list_count = len(lines)
            tranche.list_total = sum(lines.mapped("amount"))
            tranche.list_new, tranche.list_existing = count("kind", "new"), count("kind", "existing")
            tranche.list_female, tranche.list_male = count("gender", "female"), count("gender", "male")
            tranche.list_agri, tranche.list_craft = count("sector", "agri"), count("sector", "craft")
            tranche.list_trade, tranche.list_service = count("sector", "trade"), count("sector", "service")
            tranche.list_bad_age = len(lines.filtered(lambda b: not b.age_ok))

    def action_open_lists(self):
        """«كشوف التنفيذ»: the list of this cheque in a pop-up."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("كشوف التنفيذ - %s", self.display_name),
            "res_model": "nffcd.funding.tranche",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(self.env.ref("nffcd_funding.view_funding_tranche_lists_form").id, "form")],
            "target": "new",
        }

    def action_mark_lists(self):
        """Programmes with named lists open the list first; the rest keep the one-click button."""
        if len(self) == 1 and self.lists_form and self.state == "paid" and not self.lists_date \
                and not self.env.context.get("nffcd_lists_confirm"):
            return self.action_open_lists()
        return super().action_mark_lists()

    def action_confirm_lists(self):
        """«استلمنا الكشوف» inside the list: checks names, sectors and ages, then closes the alert."""
        for tranche in self:
            programme = tranche.contract_id.programme_id
            lines = tranche.beneficiary_ids
            if not lines:
                raise UserError(_("المشكلة: كشف التنفيذ فاضي.\nالحل: اكتب المستفيدين اللي في كشف الجمعية "
                                  "(الاسم، الرقم القومي، المشروع، القطاع، قيمة التمويل)."))
            missing = lines.filtered(lambda b: not b.age or not b.gender)
            if missing:
                raise UserError(_("المشكلة: السن أو النوع ناقص لـ: %(names)s.\n"
                                  "الحل: اكتب الرقم القومي (بيملاهم لوحده) أو اكتب السن والنوع.",
                                  names="، ".join(missing.mapped("name"))))
            bad = lines.filtered(lambda b: not b.age_ok)
            if bad:
                raise UserError(_("المشكلة: سن المستفيد لازم من %(low)s لـ %(high)s سنة، والمخالفين: %(names)s.\n"
                                  "الحل: صحّح السن أو احذف المستفيد من الكشف وبلّغ الجمعية.",
                                  low=programme.beneficiary_min_age, high=programme.beneficiary_max_age,
                                  names="، ".join("%s (%s)" % (b.name, b.age) for b in bad)))
            tranche.contract_id.message_post(body=_(
                "استلمنا كشوف التنفيذ لـ %(tranche)s: %(count)s مستفيد بإجمالي %(total)s "
                "(جديد %(new)s / قائم %(existing)s، إناث %(female)s / ذكور %(male)s، "
                "زراعي %(agri)s / حرفي %(craft)s / تجاري %(trade)s / خدمي %(service)s).",
                tranche=tranche.display_name, count=tranche.list_count, total="{:,.2f}".format(tranche.list_total),
                new=tranche.list_new, existing=tranche.list_existing, female=tranche.list_female,
                male=tranche.list_male, agri=tranche.list_agri, craft=tranche.list_craft,
                trade=tranche.list_trade, service=tranche.list_service))
        self.with_context(nffcd_lists_confirm=True).action_mark_lists()
        return {"type": "ir.actions.act_window_close"}


class NffcdFundingContractLists(models.Model):
    _inherit = "nffcd.funding.contract"

    beneficiary_ids = fields.One2many("nffcd.funding.beneficiary", "contract_id", string="المستفيدين")


class NffcdFundingVisitLists(models.Model):
    _inherit = "nffcd.funding.visit"

    lists_count = fields.Integer(string="مستفيدين في الكشوف", compute="_compute_lists_count")

    @api.depends("contract_id")
    def _compute_lists_count(self):
        for visit in self:
            visit.lists_count = len(visit.contract_id.beneficiary_ids)

    def action_sample_from_lists(self):
        """«اختار العينة من الكشوف»: random beneficiaries from the execution lists into the sample."""
        for visit in self.filtered(lambda v: v.is_followup_form and v.state == "planned"):
            taken = set(visit.sample_ids.mapped("name"))
            pool = visit.contract_id.beneficiary_ids.filtered(lambda b: b.name not in taken)
            need = max(visit.sample_size - len(visit.sample_ids), 0)
            if not pool:
                raise UserError(_("المشكلة: مفيش مستفيدين في كشوف التنفيذ للعقد ده.\n"
                                  "الحل: سجّل الكشوف من «دفعات الصرف» ← «كشوف التنفيذ»، أو اكتب العينة بإيدك."))
            picked = random.sample(list(pool), min(need, len(pool)))
            visit.sample_ids = [(0, 0, {"name": b.name, "address": b.address, "sector": b.sector,
                                        "amount": b.amount}) for b in picked]
            visit._fill_from_lists()
            if visit.disbursed_total and not visit.use_percent:
                visit.use_percent = visit._use_percent_from_total()
        return True
