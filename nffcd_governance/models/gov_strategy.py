"""Strategic plan «الخطة الاستراتيجية» and strategic decisions «مقترح استراتيجي» (atlas p.02).

Strategic plan = a policy of type «خطة استراتيجية» (same register / approval / board flow) +:
* SP1 when it becomes «سارية» every department manager (company + subsidiaries) gets a «اطلاع» activity;
  «تم الاطلاع» (button or marking the activity done) is listed on the plan.
* SP2 «من سنة / إلى سنة» (5 years, default effective year + 4); KPIs carry «الخطة الاستراتيجية».
* SP3 smart buttons «المؤشرات» / «القرارات», «نسبة التنفيذ %» (average achievement of the plan's KPIs in its
  years) and one card on «لوحة المدير التنفيذي».
Strategic decisions = memo type «مقترح استراتيجي» (برنامج / مشروع / توسع), normal memo flow; the ED's
«رفع للمجلس» approves the memo and puts it on the board of trustees' next draft meeting (carried to the next
meeting if undecided) with a pre-filled resolution; the board's result closes the memo, then the resolution's
owner executes it (existing resolution follow-up + late cron).
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

PLAN_YEARS = 5
PROPOSAL_KINDS = [("program", "برنامج"), ("project", "مشروع"), ("expansion", "توسع")]
BOARD_STATES = [("board", "على جدول المجلس"), ("issued", "وافق المجلس"), ("rejected", "رفض المجلس")]
ACTIVE_PLAN_DOMAIN = [("policy_type", "=", "strategy"), ("state", "=", "active")]


class NffcdGovPolicyAck(models.Model):
    _name = "nffcd.gov.policy.ack"
    _description = "اطلاع على الخطة الاستراتيجية"
    _order = "date_ack desc, department_id"

    policy_id = fields.Many2one("nffcd.gov.policy", string="الخطة", required=True, ondelete="cascade", index=True)
    department_id = fields.Many2one("hr.department", string="الإدارة", readonly=True)
    company_id = fields.Many2one(related="department_id.company_id", string="الجهة")
    user_id = fields.Many2one("res.users", string="المدير", required=True, readonly=True, index=True)
    date_ack = fields.Datetime(string="تم الاطلاع", readonly=True)
    activity_id = fields.Integer(readonly=True)


class NffcdGovPolicyStrategy(models.Model):
    _inherit = "nffcd.gov.policy"

    year_from = fields.Integer(string="من سنة", compute="_compute_years", store=True, readonly=False, copy=True)
    year_to = fields.Integer(string="إلى سنة", compute="_compute_years", store=True, readonly=False, copy=True,
                             help="الخطة 5 سنين: من سنة السريان لحد 4 سنين بعدها.")
    ack_ids = fields.One2many("nffcd.gov.policy.ack", "policy_id", string="الاطلاع")
    ack_done = fields.Integer(string="اطلعوا", compute="_compute_ack")
    ack_total = fields.Integer(string="المطلوب", compute="_compute_ack")
    can_ack = fields.Boolean(compute="_compute_ack")
    strategy_kpi_ids = fields.One2many("nffcd.gov.kpi", "strategy_id", string="المؤشرات")
    kpi_count = fields.Integer(string="المؤشرات", compute="_compute_strategy_progress")
    decision_count = fields.Integer(string="القرارات", compute="_compute_strategy_progress")
    execution_rate = fields.Integer(string="نسبة التنفيذ %", compute="_compute_strategy_progress")

    @api.depends("policy_type", "date_effective")
    def _compute_years(self):
        for policy in self:
            if policy.policy_type != "strategy":
                policy.year_from = policy.year_to = 0
                continue
            start = (policy.date_effective or fields.Date.context_today(policy)).year
            policy.year_from = start
            policy.year_to = start + PLAN_YEARS - 1

    @api.constrains("year_from", "year_to")
    def _check_years(self):
        for policy in self.filtered(lambda p: p.policy_type == "strategy"):
            if policy.year_to < policy.year_from:
                raise UserError(_("المشكلة: «إلى سنة» قبل «من سنة».\nالحل: الخطة 5 سنين، مثلاً من %(a)s إلى %(b)s.",
                                  a=policy.year_from, b=policy.year_from + PLAN_YEARS - 1))

    @api.depends_context("uid")
    @api.depends("ack_ids.date_ack")
    def _compute_ack(self):
        for policy in self:
            acks = policy.sudo().ack_ids
            policy.ack_total = len(acks)
            policy.ack_done = len(acks.filtered("date_ack"))
            policy.can_ack = bool(acks.filtered(lambda a: a.user_id == self.env.user and not a.date_ack))

    def _nffcd_gov_strategy_kpis(self):
        self.ensure_one()
        return self.env["nffcd.gov.kpi"].sudo().search([
            ("strategy_id", "=", self.id), ("year", ">=", self.year_from), ("year", "<=", self.year_to)])

    def _nffcd_gov_strategy_resolutions(self):
        self.ensure_one()
        return self.env["nffcd.gov.resolution"].sudo().search(
            ["|", ("policy_id", "=", self.id), ("agenda_id.memo_id.strategy_id", "=", self.id)])

    def _compute_strategy_progress(self):
        for policy in self:
            if policy.policy_type != "strategy" or not policy.id:
                policy.kpi_count = policy.decision_count = policy.execution_rate = 0
                continue
            kpis = policy._nffcd_gov_strategy_kpis()
            measured = kpis.filtered(lambda k: k.status != "none")
            policy.kpi_count = len(kpis)
            policy.decision_count = len(policy._nffcd_gov_strategy_resolutions())
            policy.execution_rate = round(sum(measured.mapped("achievement")) / len(measured)) if measured else 0

    # ------------------------------------------------------------------ SP1 distribution
    def _nffcd_gov_board_decided(self, resolution):
        res = super()._nffcd_gov_board_decided(resolution)
        self.sudo().filtered(lambda p: p.policy_type == "strategy" and p.state == "active"
                             and not p.ack_ids)._nffcd_gov_distribute()
        return res

    def _nffcd_gov_distribute(self):
        """«اطلاع» activity for every department manager of the plan's company and its subsidiaries."""
        Ack = self.env["nffcd.gov.policy.ack"].sudo()
        for policy in self:
            departments = self.env["hr.department"].sudo().search(
                [("company_id", "child_of", policy.company_id.id), ("manager_id.user_id", "!=", False)])
            done_users = self.env["res.users"]
            for department in departments:
                user = department.manager_id.user_id
                if user in done_users or user.share:
                    continue
                done_users |= user
                activity = policy.activity_schedule(
                    "mail.mail_activity_data_todo", user_id=user.id,
                    summary=_("اطلاع على الخطة الاستراتيجية"),
                    note=_("الخطة «%(name)s» (%(a)s - %(b)s) بقت سارية. اقرأها واضغط «تم الاطلاع»، "
                           "واربط مؤشرات إدارتك بالخطة.", name=policy.name, a=policy.year_from, b=policy.year_to))
                Ack.create({"policy_id": policy.id, "department_id": department.id, "user_id": user.id,
                            "activity_id": activity.id})
            if done_users:
                policy.message_post(body=_("اتبعتت لـ %s مدير إدارة للاطلاع.", len(done_users)),
                                    message_type="comment", subtype_xmlid="mail.mt_note")

    def action_acknowledge(self):
        """«تم الاطلاع» by the department manager."""
        for policy in self:
            acks = policy.sudo().ack_ids.filtered(lambda a: a.user_id == self.env.user and not a.date_ack)
            if not acks:
                raise UserError(_("المشكلة: الخطة مش منتظرة اطلاعك.\nالحل: الاطلاع لمديري الإدارات اللي جالهم نشاط «اطلاع»."))
            acks._nffcd_gov_mark_done()
        return True

    # ------------------------------------------------------------------ SP3 buttons
    def action_open_strategy_kpis(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": _("مؤشرات %s", self.name), "res_model": "nffcd.gov.kpi",
                "view_mode": "list,form,pivot", "domain": [("id", "in", self._nffcd_gov_strategy_kpis().ids)],
                "context": {"default_strategy_id": self.id}}

    def action_open_strategy_decisions(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": _("قرارات %s", self.name),
                "res_model": "nffcd.gov.resolution", "view_mode": "list,form",
                "domain": [("id", "in", self._nffcd_gov_strategy_resolutions().ids)], "context": {"create": False}}

    @api.model
    def _nffcd_gov_current_strategy(self, company, year=None):
        """The «سارية» strategic plan of the company (else of its nearest parent) covering the year."""
        year = year or fields.Date.context_today(self).year
        while company:
            plan = self.sudo().search(ACTIVE_PLAN_DOMAIN + [
                ("company_id", "=", company.id), ("year_from", "<=", year), ("year_to", ">=", year)],
                order="date_effective desc, id desc", limit=1)
            if plan:
                return plan
            company = company.parent_id
        return self.browse()


class NffcdGovPolicyAckDone(models.Model):
    _inherit = "nffcd.gov.policy.ack"

    def _nffcd_gov_mark_done(self):
        """Stamp «تم الاطلاع»; also closes the «اطلاع» activity unless it is being closed already."""
        now = fields.Datetime.now()
        for ack in self.sudo():
            ack.date_ack = now
            activity = self.env["mail.activity"].sudo().browse(ack.activity_id).exists()
            if activity:
                activity.with_context(nffcd_gov_ack_done=True).action_feedback(feedback=_("تم الاطلاع"))
            ack.policy_id.message_post(body=_("%(u)s (%(d)s): تم الاطلاع.", u=ack.user_id.name,
                                              d=ack.department_id.name or ""),
                                       message_type="comment", subtype_xmlid="mail.mt_note")


class MailActivityStrategyAck(models.Model):
    _inherit = "mail.activity"

    def _action_done(self, feedback=False, attachment_ids=None):
        """Marking the «اطلاع» activity done from the chatter also counts as «تم الاطلاع»."""
        if not self.env.context.get("nffcd_gov_ack_done"):
            acks = self.env["nffcd.gov.policy.ack"].sudo().search(
                [("activity_id", "in", self.ids), ("date_ack", "=", False)])
            if acks:
                acks.write({"activity_id": 0})
                acks._nffcd_gov_mark_done()
        return super()._action_done(feedback=feedback, attachment_ids=attachment_ids)


# ---------------------------------------------------------------------- SP2 KPI link
class NffcdGovKpiStrategy(models.Model):
    _inherit = "nffcd.gov.kpi"

    strategy_id = fields.Many2one(
        "nffcd.gov.policy", string="الخطة الاستراتيجية", index=True, tracking=True,
        domain=ACTIVE_PLAN_DOMAIN, default=lambda self: self._nffcd_gov_default_strategy(),
        help="المؤشر بيقيس الخطة دي. «نسبة التنفيذ %» في الخطة = متوسط إنجاز مؤشراتها في سنينها.")

    @api.model
    def _nffcd_gov_default_strategy(self):
        return self.env["nffcd.gov.policy"]._nffcd_gov_current_strategy(self.env.company).id or False

    @api.constrains("strategy_id")
    def _check_strategy(self):
        for kpi in self.sudo().filtered("strategy_id"):
            if kpi.strategy_id.policy_type != "strategy":
                raise UserError(_("المشكلة: «%s» مش خطة استراتيجية.\nالحل: اختار خطة استراتيجية سارية أو سيبها فاضية.",
                                  kpi.strategy_id.display_name))


# ---------------------------------------------------------------------- SD strategic proposal memo
class NffcdGovMemoStrategy(models.Model):
    _inherit = "nffcd.gov.memo"

    memo_type = fields.Selection(selection_add=[("strategic", "مقترح استراتيجي")],
                                 ondelete={"strategic": lambda recs: recs.write({"memo_type": "programs"})})
    proposal_kind = fields.Selection(PROPOSAL_KINDS, string="نوع المقترح", tracking=True)
    strategy_id = fields.Many2one("nffcd.gov.policy", string="الخطة الاستراتيجية", index=True, tracking=True,
                                  domain=ACTIVE_PLAN_DOMAIN, help="الخطة اللي المقترح بيخدمها (اختياري).")
    board_state = fields.Selection(BOARD_STATES, string="قرار المجلس", readonly=True, copy=False, tracking=True)
    board_resolution_id = fields.Many2one("nffcd.gov.resolution", string="قرار المجلس رقم", readonly=True, copy=False)
    can_send_board = fields.Boolean(compute="_compute_permissions")

    @api.onchange("memo_type")
    def _onchange_memo_type_strategy(self):
        if self.memo_type == "strategic" and not self.strategy_id:
            self.strategy_id = self.env["nffcd.gov.policy"]._nffcd_gov_current_strategy(self.company_id)
        if self.memo_type == "strategic" and not self.proposal_kind:
            self.proposal_kind = "program"

    def _compute_permissions(self):
        super()._compute_permissions()
        for memo in self:
            strategic = memo.memo_type == "strategic"
            memo.can_send_board = strategic and memo.can_decide
            if not strategic:
                continue
            if memo.can_record:
                memo.next_step = _("مقترح استراتيجي: اطبع حافظة العرض، وبعد توقيع المدير سجّل القرار («قبول» = رفع لمجلس الأمناء).")
            elif memo.board_state == "board":
                memo.can_close = False
                memo.next_step = _("المقترح على جدول أعمال مجلس الأمناء. لما المجلس يقرر المذكرة بتتقفل لوحدها.")

    def write(self, vals):
        if "proposal_kind" in vals and not self.env.context.get("nffcd_gov_unlock") \
                and self.filtered(lambda m: m.state != "draft"):
            raise UserError(_("المشكلة: المذكرة اتبعتت وبياناتها مقفولة.\n"
                              "الحل: لو محتاج تعديل، المكتب الفني أو المدير يضغط «استيضاح» فترجع لك."))
        return super().write(vals)

    def action_submit(self):
        for memo in self.filtered(lambda m: m.memo_type == "strategic"):
            if not memo.proposal_kind:
                raise UserError(_("المشكلة: ناقص «نوع المقترح».\nالحل: اختار برنامج أو مشروع أو توسع."))
        return super().action_submit()

    def _nffcd_gov_check_not_strategic(self):
        if self.filtered(lambda m: m.memo_type == "strategic"):
            raise UserError(_("المشكلة: المقترح الاستراتيجي قراره لمجلس الأمناء.\nالحل: اضغط «رفع للمجلس»."))

    def action_decide_approve(self):
        if not self.env.context.get("nffcd_gov_to_board"):
            self._nffcd_gov_check_not_strategic()
        return super().action_decide_approve()

    def action_decide_route(self):
        self._nffcd_gov_check_not_strategic()
        return super().action_decide_route()

    def action_send_board(self):
        """«رفع للمجلس»: the ED approves the proposal and it goes on the board of trustees' agenda."""
        for memo in self:
            if not memo.can_send_board:
                raise UserError(_("المشكلة: «رفع للمجلس» للمدير التنفيذي على مقترح استراتيجي «قيد القرار».\n"
                                  "الحل: استنى دورك في الاعتماد، أو المكتب الفني يضغط «عرض على المدير»."))
            if not self.env["nffcd.gov.policy"]._nffcd_gov_policy_board(memo.company_id):
                raise UserError(_("المشكلة: مفيش «مجلس أمناء» للجهة دي أو الجهة الأم.\n"
                                  "الحل: مدير الحوكمة يعمل المجلس من «الإعدادات ← المجالس واللجان»."))
        return self.with_context(nffcd_gov_to_board=True).action_decide_approve()

    def _citadel_authority_on_final_approval(self):
        strategic = self.filtered(lambda m: m.memo_type == "strategic" and m.state in ("registered", "decision", "paper"))
        res = super()._citadel_authority_on_final_approval()
        strategic.filtered(lambda m: m.state == "in_progress")._nffcd_gov_strategy_to_board()
        return res

    def _nffcd_gov_strategy_to_board(self):
        Meeting = self.env["nffcd.gov.meeting"].sudo()
        for memo in self.sudo():
            board = self.env["nffcd.gov.policy"]._nffcd_gov_policy_board(memo.company_id)
            # the board decides now: no 14-day memo follow-up while it waits
            memo.activity_ids.filtered(lambda a: a.summary == _("تنفيذ مذكرة %s", memo.name)).unlink()
            memo.with_context(nffcd_gov_unlock=True).write({"board_state": "board", "date_due": False,
                                                            "owner_id": memo.user_id.id})
            if not board:
                memo.message_post(body=_("مفيش مجلس أمناء متسجل للجهة، اعرض المقترح يدويًا."))
                continue
            meeting = Meeting.search([("board_id", "=", board.id), ("state", "=", "draft"),
                                      ("date_start", ">=", fields.Datetime.now())], order="date_start", limit=1) \
                or Meeting.create({"board_id": board.id})
            agenda = self.env["nffcd.gov.agenda"].sudo().create({
                "meeting_id": meeting.id, "presenter_id": memo.user_id.id, "memo_id": memo.id, "sequence": 90,
                "name": _("مقترح استراتيجي (%(kind)s): %(s)s", kind=memo._nffcd_gov_label("proposal_kind"),
                          s=memo.subject)})
            files = memo.attachment_ids.sudo()
            if files:
                agenda.attachment_ids = [fields.Command.set(
                    [f.copy({"res_model": "nffcd.gov.agenda", "res_id": agenda.id}).id for f in files])]
            if board.secretary_id:
                meeting.activity_schedule(
                    "mail.mail_activity_data_todo", user_id=board.secretary_id.id,
                    summary=_("مقترح استراتيجي للمجلس"),
                    note=_("«%s» اتضاف لجدول الأعمال. ابعت الدعوة وضيف القرار من البند.", memo.subject))
            memo.message_post(
                body=_("المدير التنفيذي رفع المقترح لـ «%(board)s» في «%(meeting)s».",
                       board=board.name, meeting=meeting.name or meeting.display_name),
                partner_ids=memo.user_id.partner_id.ids, message_type="comment", subtype_xmlid="mail.mt_comment")

    def _nffcd_gov_strategy_decided(self, resolution):
        today = fields.Date.context_today(self)
        issued = resolution.state == "issued"
        for memo in self.sudo().filtered(lambda m: m.board_state == "board"):
            result = (_("وافق مجلس الأمناء بالقرار %(num)s. التنفيذ عند %(o)s حتى %(d)s.",
                        num=resolution.name, o=resolution.owner_id.name or "", d=resolution.date_due or "")
                      if issued else
                      _("رفض مجلس الأمناء المقترح (القرار %(num)s). %(note)s",
                        num=resolution.name, note=resolution.result_note or ""))
            memo.with_context(nffcd_gov_unlock=True).write({
                "board_state": "issued" if issued else "rejected", "board_resolution_id": resolution.id,
                "state": "closed", "closed_date": today, "close_note": result})
            memo.activity_unlink(["mail.mail_activity_data_todo"])
            memo.message_post(body=result, partner_ids=memo.user_id.partner_id.ids,
                              message_type="comment", subtype_xmlid="mail.mt_comment")

    def action_open_board_resolution(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "nffcd.gov.resolution", "view_mode": "form",
                "res_id": self.board_resolution_id.id}


class NffcdGovResolutionStrategy(models.Model):
    _inherit = "nffcd.gov.resolution"

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        agenda_id = res.get("agenda_id") or self.env.context.get("default_agenda_id")
        memo = self.env["nffcd.gov.agenda"].sudo().browse(agenda_id).memo_id if agenda_id else False
        if memo and memo.memo_type == "strategic" and memo.board_state == "board":
            if "text" in fields_list and not res.get("text"):
                res["text"] = _("الموافقة على المقترح الاستراتيجي (%(kind)s) «%(s)s» المقدم من %(dep)s "
                                "بالمذكرة %(num)s",
                                kind=memo._nffcd_gov_label("proposal_kind"), s=memo.subject,
                                dep=memo.department_id.name or "", num=memo.name)
            if "owner_id" in fields_list and not res.get("owner_id"):
                res["owner_id"] = (memo.department_id.manager_id.user_id or memo.user_id).id
        return res

    def action_close_voting(self):
        res = super().action_close_voting()
        for resolution in self.sudo().filtered(lambda r: r.state in ("issued", "rejected")):
            memo = resolution.agenda_id.memo_id
            if memo.memo_type == "strategic" and memo.board_state == "board":
                memo._nffcd_gov_strategy_decided(resolution)
        return res


class NffcdGovMeetingStrategy(models.Model):
    _inherit = "nffcd.gov.meeting"

    def _nffcd_gov_carry_over(self):
        """Undecided strategic proposals also move by themselves to the board's next draft meeting."""
        res = super()._nffcd_gov_carry_over()
        Meeting = self.env["nffcd.gov.meeting"].sudo()
        for meeting in self:
            lines = meeting.sudo().agenda_ids.filtered(
                lambda l: l.memo_id.memo_type == "strategic" and l.memo_id.board_state == "board"
                and l.status != "postponed"
                and not l.resolution_ids.filtered(lambda r: r.state in ("issued", "rejected")))
            if not lines:
                continue
            target = Meeting.search([("board_id", "=", meeting.board_id.id), ("state", "=", "draft"),
                                     ("id", "!=", meeting.id), ("date_start", ">=", fields.Datetime.now())],
                                    order="date_start", limit=1) or Meeting.create({"board_id": meeting.board_id.id})
            for line in lines:
                line.with_context(nffcd_gov_unlock=True).copy(
                    {"name": line.name, "meeting_id": target.id, "status": "pending", "discussion": False})
                line.with_context(nffcd_gov_unlock=True).write({"status": "postponed"})
                line.memo_id.sudo().message_post(
                    body=_("ما اتقررش في «%(m)s» واتنقل لوحده لـ «%(t)s».", m=meeting.name, t=target.name),
                    message_type="comment", subtype_xmlid="mail.mt_note")
        return res


# ---------------------------------------------------------------------- SP3 dashboard card
class NffcdGovDashboardStrategy(models.TransientModel):
    _inherit = "nffcd.gov.dashboard"

    strategy_plan_id = fields.Many2one("nffcd.gov.policy", string="الخطة الاستراتيجية",
                                       compute="_compute_strategy_card")
    strategy_rate = fields.Integer(string="تنفيذ الخطة الاستراتيجية %", compute="_compute_strategy_card")

    @api.depends("year", "company_id")
    def _compute_strategy_card(self):
        for board in self:
            plan = self.env["nffcd.gov.policy"]._nffcd_gov_current_strategy(
                board.company_id or self.env.company, board.year or None)
            board.strategy_plan_id = plan
            board.strategy_rate = plan.execution_rate if plan else 0

    def action_open_strategy(self):
        self.ensure_one()
        if not self.strategy_plan_id:
            raise UserError(_("المشكلة: مفيش خطة استراتيجية سارية للسنة دي.\n"
                              "الحل: مكتب المدير التنفيذي يضيفها من «السياسات واللوائح» بنوع «خطة استراتيجية»."))
        return {"type": "ir.actions.act_window", "res_model": "nffcd.gov.policy", "view_mode": "form",
                "res_id": self.strategy_plan_id.id}
