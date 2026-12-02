"""Board / committee «مجلس / لجنة»: members, chairman, secretary, quorum and voting options.

People are chosen on the board form only: the system gives them the right group
(members → «عضو مجلس», secretary → «أمين سر المجلس») so the admin never edits groups by hand.
"""

import math

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

QUORUM_RULES = [
    ("half", "أكثر من نصف الأعضاء"),
    ("two_thirds", "ثلثي الأعضاء"),
    ("all", "كل الأعضاء"),
]
MAJORITY_RULES = [
    ("simple", "أغلبية الحاضرين"),
    ("two_thirds", "ثلثي الحاضرين"),
    ("absolute", "أغلبية كل الأعضاء"),
    ("unanimous", "بالإجماع"),
]


def quorum_needed(rule, members):
    if not members:
        return 0
    if rule == "two_thirds":
        return math.ceil(members * 2 / 3)
    if rule == "all":
        return members
    return members // 2 + 1


def special_needed(percent, members):
    """Members' «موافق» votes needed for a statute «قرار خاص» (rounded up)."""
    return math.ceil(members * (percent or 0) / 100.0) if members else 0


class NffcdGovBoard(models.Model):
    _name = "nffcd.gov.board"
    _description = "مجلس / لجنة"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "board_type, sequence, name"
    _check_company_auto = True

    name = fields.Char(string="الاسم", required=True, tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    board_type = fields.Selection([("board", "مجلس أمناء"), ("committee", "لجنة")], string="النوع",
                                  required=True, default="board", tracking=True)
    parent_id = fields.Many2one("nffcd.gov.board", string="تابعة لـ", domain=[("board_type", "=", "board")],
                                check_company=True)
    company_id = fields.Many2one("res.company", string="الجهة", required=True, default=lambda self: self.env.company)
    chairman_id = fields.Many2one("res.users", string="الرئيس", required=True, tracking=True,
                                  domain=[("share", "=", False)])
    secretary_id = fields.Many2one("res.users", string="أمين السر", required=True, tracking=True,
                                   domain=[("share", "=", False)],
                                   help="يجهز الاجتماعات والمحاضر. ممكن يكون من غير الأعضاء.")
    member_ids = fields.Many2many("res.users", "nffcd_gov_board_member_rel", "board_id", "user_id",
                                  string="الأعضاء", domain=[("share", "=", False)],
                                  help="الرئيس بيتضاف للأعضاء لوحده.")
    member_count = fields.Integer(string="عدد الأعضاء", compute="_compute_member_count")
    quorum_rule = fields.Selection(QUORUM_RULES, string="النصاب", required=True, default="half")
    quorum_needed = fields.Integer(string="الحضور المطلوب", compute="_compute_member_count")
    majority_rule = fields.Selection(MAJORITY_RULES, string="قاعدة التصويت", required=True, default="simple")
    abstain_as_against = fields.Boolean(string="الممتنع يُحسب رافض", default=False)
    chairman_casting = fields.Boolean(string="صوت الرئيس مرجح عند التعادل", default=True)
    meeting_ids = fields.One2many("nffcd.gov.meeting", "board_id", string="الاجتماعات")
    meeting_count = fields.Integer(compute="_compute_meeting_count")

    @api.depends("member_ids", "quorum_rule")
    def _compute_member_count(self):
        for board in self:
            board.member_count = len(board.member_ids)
            board.quorum_needed = quorum_needed(board.quorum_rule, board.member_count)

    def _compute_meeting_count(self):
        data = self.env["nffcd.gov.meeting"]._read_group([("board_id", "in", self.ids)], ["board_id"], ["__count"])
        counts = {board.id: count for board, count in data}
        for board in self:
            board.meeting_count = counts.get(board.id, 0)

    @api.constrains("parent_id")
    def _check_parent(self):
        if self._has_cycle():
            raise ValidationError(_("المشكلة: اللجنة لا تتبع نفسها.\nالحل: اختار مجلس آخر في «تابعة لـ»."))

    @api.model_create_multi
    def create(self, vals_list):
        boards = super().create(vals_list)
        boards._nffcd_gov_sync_people()
        return boards

    def write(self, vals):
        res = super().write(vals)
        if {"chairman_id", "secretary_id", "member_ids"} & set(vals):
            self._nffcd_gov_sync_people()
        return res

    def _nffcd_gov_sync_people(self):
        """Chairman is always a member; members/secretary get their group automatically."""
        member_group = self.env.ref("nffcd_governance.group_gov_member")
        secretary_group = self.env.ref("nffcd_governance.group_gov_secretary")
        for board in self:
            if board.chairman_id and board.chairman_id not in board.member_ids:
                super(NffcdGovBoard, board).write({"member_ids": [fields.Command.link(board.chairman_id.id)]})
            new_members = board.member_ids.filtered(lambda u: member_group not in u.all_group_ids)
            if new_members:
                member_group.sudo().write({"user_ids": [fields.Command.link(u.id) for u in new_members]})
            if board.secretary_id and secretary_group not in board.secretary_id.all_group_ids:
                secretary_group.sudo().write({"user_ids": [fields.Command.link(board.secretary_id.id)]})

    def action_open_meetings(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("nffcd_governance.action_gov_meeting")
        action.update({
            "domain": [("board_id", "=", self.id)],
            "context": {"default_board_id": self.id},
        })
        return action
