"""Funding alerts «التنبيهات» (P4a, plan box «Alerts»).

The daily cron opens one ``mail.activity`` per (record, alert kind) for the responsible user
(«المسؤول» on the contract / request) and closes it by itself once the cause is gone, so running
it every day never duplicates anything. Kinds (each one is its own activity type):

* late instalment  – active contract with an unpaid instalment past its due date;
* late visit       – a planned visit (study / follow-up / closing) past its date;
* document         – required association document missing, expired or expiring within 30 days
                     (open request in study, or active contract);
* defaulted        – contract became «متعثر»: an alert for every «مدير التمويل» of the company;
* bounced      – a guarantee cheque came back «مرتد» (funding_cheque.py);
* deadline         – P4a-2 C3, programme contracts/requests only (days from the programme, 0 = off):
                     file study past «آخر يوم لدراسة الملفات»; first cheque not issued within
                     ``cheque_days`` of the committee; a paid cheque without «الجمعية صرفت» after
                     ``spend_days`` or without «استلمنا الكشوف» after ``lists_days``.
* breach           – default until the real forms arrive: the latest follow-up visit ended
                     with «إيقاف».
"""

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.tools import format_date, html2plaintext

ALERT_TYPES = {
    "late_line": "nffcd_funding.activity_alert_late_line",
    "late_visit": "nffcd_funding.activity_alert_late_visit",
    "document": "nffcd_funding.activity_alert_document",
    "breach": "nffcd_funding.activity_alert_breach",
    "defaulted": "nffcd_funding.activity_alert_defaulted",
    "bounced": "nffcd_funding.activity_alert_bounced",
    "idle": "nffcd_funding.activity_alert_idle",
    "deadline": "nffcd_funding.activity_alert_deadline",
}
STUDY_STATES = ("review", "visit", "scoring")
PRE_ACTIVE_STATES = ("draft", "pending")
DOC_LABELS = {"missing": "ناقص", "expired": "منتهي", "expiring": "ينتهي قريباً"}


def doc_problems(partner):
    """Required association documents that are missing, expired or expiring: ['name (state)', ...]."""
    problems = []
    for doc_type in partner.env["nffcd.funding.document.type"].search([("required", "=", True)]):
        doc = partner._nffcd_valid_document(doc_type)
        state = "missing" if not doc else doc.state
        if state in DOC_LABELS:
            problems.append("%s (%s)" % (doc_type.name, DOC_LABELS[state]))
    return problems
OPEN_REQUEST_STATES = ("review", "visit", "scoring", "committee")


class NffcdFundingAlertMixin(models.AbstractModel):
    _name = "nffcd.funding.alert.mixin"
    _description = "تنبيهات التمويل"

    nffcd_has_alert = fields.Boolean(string="عليه تنبيه", compute="_compute_nffcd_has_alert",
                                     search="_search_nffcd_has_alert")

    @api.model
    def _nffcd_alert_type_ids(self):
        Data = self.env["ir.model.data"].sudo()
        return [i for i in (Data._xmlid_to_res_id(x, raise_if_not_found=False) for x in ALERT_TYPES.values()) if i]

    def _compute_nffcd_has_alert(self):
        type_ids = self._nffcd_alert_type_ids()
        for record in self:
            record.nffcd_has_alert = any(a.activity_type_id.id in type_ids for a in record.activity_ids)

    def _search_nffcd_has_alert(self, operator, value):
        if operator not in ("=", "!=") or not isinstance(value, bool):
            return NotImplemented
        positive = (operator == "=") == value
        domain = [("activity_ids.activity_type_id", "in", self._nffcd_alert_type_ids())]
        return domain if positive else ["!"] + domain

    def _nffcd_set_alert(self, kind, active, summary="", note="", users=None):
        """Open the alert once per user while ``active``; close it automatically when the cause is gone.

        ``users`` defaults to the record's «المسؤول» (else its creator)."""
        xmlid = ALERT_TYPES[kind]
        for record in self:
            existing = record.activity_search([xmlid])
            if not active:
                if existing:
                    existing.action_feedback(feedback=_("اتحلت تلقائياً: السبب انتهى."))
                continue
            for user in users if users is not None else (record.user_id or record.create_uid):
                mine = existing.filtered(lambda a: a.user_id == user)
                if not mine:
                    record.activity_schedule(xmlid, date_deadline=fields.Date.context_today(record),
                                             summary=summary, note=note, user_id=user.id)
                elif note and html2plaintext(mine[:1].note or "").strip() != note:
                    mine.write({"note": note})

    def _nffcd_clear_alerts(self):
        for kind in ALERT_TYPES:
            self._nffcd_set_alert(kind, False)


class NffcdFundingContractAlert(models.Model):
    _name = "nffcd.funding.contract"
    _inherit = ["nffcd.funding.contract", "nffcd.funding.alert.mixin"]

    def _nffcd_late_visits(self, today):
        visits = self.env["nffcd.funding.visit"].sudo().search([
            ("contract_id", "in", self.ids), ("state", "=", "planned"), ("date", "<", today)])
        return visits

    def _nffcd_refresh_alerts(self, today=None):
        today = today or fields.Date.context_today(self)
        contracts = self.sudo()
        late_visits = contracts._nffcd_late_visits(today)
        for contract in contracts:
            name = contract.partner_id.name
            if contract.state != "active":
                if contract.state in PRE_ACTIVE_STATES:
                    for kind in ALERT_TYPES:
                        if kind != "deadline":
                            contract._nffcd_set_alert(kind, False)
                    contract._nffcd_refresh_deadline(today)
                else:
                    contract._nffcd_clear_alerts()
                continue
            contract._nffcd_refresh_deadline(today)
            days = contract.nffcd_late_days
            contract._nffcd_set_alert(
                "late_line", days > 0, _("قسط متأخر: %s", name),
                _("أقدم قسط متأخر %(days)s يوم%(defaulted)s. تابع الجمعية للسداد أو اعمل «إعادة جدولة».",
                  days=days, defaulted=_(" (العقد متعثر)") if contract.nffcd_is_defaulted else ""))
            visits = late_visits.filtered(lambda v: v.contract_id == contract)
            contract._nffcd_set_alert(
                "late_visit", bool(visits), _("زيارة متأخرة: %s", name),
                _("الزيارة %(visits)s عدّى ميعادها. اعملها واضغط «إنهاء الزيارة».",
                  visits="، ".join(visits.mapped("name"))))
            problems = doc_problems(contract.partner_id)
            contract._nffcd_set_alert(
                "document", bool(problems), _("مستندات ناقصة أو منتهية: %s", name),
                _("ارفع من «ملف الجمعية»: %s", "، ".join(problems)))
            contract._nffcd_set_alert(
                "defaulted", contract.nffcd_is_defaulted, _("عقد متعثر: %s", name),
                _("أقدم قسط متأخر %s يوم. راجع مع المسؤول: تحصيل أو «إعادة جدولة» أو الشئون القانونية.", days),
                users=contract._nffcd_funding_managers())
            contract._nffcd_set_alert(
                "breach", contract.followup_state == "stopped", _("مخالفة تنفيذ: %s", name),
                _("آخر زيارة متابعة توصيتها «إيقاف»، والصرف موقوف. حل المشكلة مع الجمعية واعمل زيارة جديدة."))
        return True

    def _nffcd_deadline_problems(self, today):
        """Missed programme deadlines (plain Arabic lines); none without a programme."""
        self.ensure_one()
        terms = self._terms()
        if not terms:
            return []
        problems = []
        tranches = self.tranche_ids.sorted(lambda t: (t.date, t.id))
        if terms.cheque_days > 0 and tranches and not tranches.filtered("payment_id") and self.state != "closed":
            request = self.env["nffcd.funding.request"].sudo().search([("contract_id", "=", self.id)], limit=1)
            start = request.committee_date or self.date
            if start and today > start + timedelta(days=terms.cheque_days):
                problems.append(_("شيك التمويل لسه ما اتصرفش، والمهلة %(days)s يوم من اللجنة (%(date)s) خلصت. "
                                  "كمّل اعتماد العقد واضغط «صرف دفعة».", days=terms.cheque_days, date=format_date(self.env, start)))
        for tranche in tranches.filtered(lambda t: t.state == "paid" and t.cheque_date):
            for days, done, text in (
                    (terms.spend_days, tranche.spent_date,
                     _("%(tranche)s: الجمعية لسه ما صرفتش للمستفيدين، والمهلة %(days)s يوم من الشيك (%(date)s) خلصت. "
                       "لما تصرف اضغط «الجمعية صرفت».")),
                    (terms.lists_days, tranche.lists_date,
                     _("%(tranche)s: كشوف التنفيذ لسه ما وصلتش، والمهلة %(days)s يوم من الشيك (%(date)s) خلصت. "
                       "لما توصل اضغط «استلمنا الكشوف»."))):
                if days > 0 and not done and today > tranche.cheque_date + timedelta(days=days):
                    problems.append(text % {"tranche": tranche.display_name, "days": days,
                                            "date": format_date(self.env, tranche.cheque_date)})
        return problems

    def _nffcd_refresh_deadline(self, today):
        for contract in self:
            problems = contract._nffcd_deadline_problems(today)
            contract._nffcd_set_alert("deadline", bool(problems), _("موعد فات: %s", contract.partner_id.name),
                                      " • ".join(problems))

    def _nffcd_funding_managers(self):
        group = self.env.ref("nffcd_funding.group_funding_manager")
        return group.sudo().all_user_ids.filtered(
            lambda u: u.active and not u.share and self.company_id in u.company_ids)

    def _on_followup_done(self, visit):
        result = super()._on_followup_done(visit)
        self._nffcd_refresh_alerts()
        return result


class NffcdFundingRequestAlert(models.Model):
    _name = "nffcd.funding.request"
    _inherit = ["nffcd.funding.request", "nffcd.funding.alert.mixin"]

    def _nffcd_refresh_alerts(self, today=None):
        today = today or fields.Date.context_today(self)
        requests = self.sudo()
        late_visits = self.env["nffcd.funding.visit"].sudo().search([
            ("request_id", "in", requests.ids), ("visit_type", "=", "request"),
            ("state", "=", "planned"), ("date", "<", today)])
        for request in requests:
            if request.state not in OPEN_REQUEST_STATES:
                request._nffcd_clear_alerts()
                continue
            name = request.partner_id.name
            bad = request.document_line_ids.filtered(lambda l: l.required and l.state in DOC_LABELS)
            request._nffcd_set_alert(
                "document", bool(bad), _("مستندات ناقصة أو منتهية: %s", name),
                _("ارفع من «ملف الجمعية» ثم اضغط «تحديث المستندات»: %s", "، ".join(
                    "%s (%s)" % (l.type_id.name, DOC_LABELS[l.state]) for l in bad)))
            end = request.programme_id.review_end_date
            late_study = bool(end and request.state in STUDY_STATES and request.programme_id.review_days > 0
                              and today > end)
            request._nffcd_set_alert(
                "deadline", late_study, _("موعد فات: %s", name),
                late_study and _("دراسة الملف عدّت آخر يوم (%(date)s): %(days)s يوم بعد نهاية الإعلان. "
                                 "خلّص الزيارة والتقييم واضغط «إرسال للجنة».",
                                 date=format_date(self.env, end), days=request.programme_id.review_days) or "")
            visits = late_visits.filtered(lambda v: v.request_id == request)
            request._nffcd_set_alert(
                "late_visit", bool(visits), _("زيارة متأخرة: %s", name),
                _("الزيارة %(visits)s عدّى ميعادها. اعملها واضغط «إنهاء الزيارة».",
                  visits="، ".join(visits.mapped("name"))))
        return True


class NffcdFundingContractCron(models.Model):
    _inherit = "nffcd.funding.contract"

    @api.model
    def _cron_nffcd_funding_daily(self):
        result = super()._cron_nffcd_funding_daily()
        today = fields.Date.context_today(self)
        Contract = self.sudo()
        Request = self.env["nffcd.funding.request"].sudo()
        (Contract.search([("state", "=", "active")]) |
         Contract.search([("state", "in", PRE_ACTIVE_STATES), ("programme_id", "!=", False)]) | Contract.search([("nffcd_has_alert", "=", True)])
         )._nffcd_refresh_alerts(today)
        (Request.search([("state", "in", OPEN_REQUEST_STATES)]) | Request.search([("nffcd_has_alert", "=", True)])
         )._nffcd_refresh_alerts(today)
        return result

    @api.model
    def action_open_alerts(self):
        """«التنبيهات»: every open funding alert; a click opens the contract / request."""
        return {
            "type": "ir.actions.act_window",
            "name": _("التنبيهات"),
            "res_model": "mail.activity",
            "view_mode": "list",
            "views": [(self.env.ref("mail.mail_activity_view_tree_open_target").id, "list")],
            "domain": [("activity_type_id", "in", self._nffcd_alert_type_ids())],
            "context": {"create": False},
        }
