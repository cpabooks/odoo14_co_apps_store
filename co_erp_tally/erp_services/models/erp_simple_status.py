# -*- coding: utf-8 -*-
"""One short status list for activities, tasks and DT-Logs:

Pending -> In Progress -> Done / Cancelled

Hold and Follow Up are no longer offered; they count as In Progress.
Done / Cancelled rows leave the dashboard lists.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

SIMPLE_STATUS = [
    ("pending", "Pending"),
    ("in_progress", "In Progress"),
    ("done", "Done"),
    ("cancelled", "Cancelled"),
]
_SIMPLE_TO_STAGE = {
    "pending": "To Do",
    "in_progress": "In Progress",
    "done": "Done",
    "cancelled": "Cancelled",
}


def simple_from_stage_name(name):
    key = (name or "").strip().lower()
    if key in ("done", "completed", "complete", "closed"):
        return "done"
    if key in ("cancelled", "canceled", "cancel"):
        return "cancelled"
    if key in ("in progress", "progress", "ongoing", "hold", "on hold", "follow up", "follow-up", "followup"):
        return "in_progress"
    return "pending"


class MailActivitySimpleStatus(models.Model):
    _inherit = "mail.activity"

    erp_progress = fields.Selection(
        [("pending", "Pending"), ("in_progress", "In Progress")],
        string="Progress",
        default="pending",
        help="Pending or In Progress while the activity is open. Done / Cancelled close it.",
    )

    # Activity form header: quick summary buttons (replace Send to processor / checker / approver).
    erp_quick_summary = fields.Selection(
        [
            ("create_ft_account", "Create FT account"),
            ("submit_ft_application", "Submit FT Application"),
            ("follow_up", "Follow Up"),
        ],
        string="Quick summary",
        help="Click to fill the activity Summary.",
    )

    @api.onchange("erp_quick_summary")
    def _onchange_erp_quick_summary(self):
        if self.erp_quick_summary:
            self.summary = dict(self._fields["erp_quick_summary"].selection)[self.erp_quick_summary]

    # Activity type -> Summary (Abdus 2026-12-03): picking a type writes its name into Summary.
    def _erp_summary_from_type(self, activity_type):
        size = self._fields["summary"].size or 0
        name = (activity_type.name or "").strip()
        return name[:size] if size else name

    @api.onchange("activity_type_id")
    def _onchange_activity_type_id(self):
        res = super()._onchange_activity_type_id()
        if self.activity_type_id:
            self.summary = self._erp_summary_from_type(self.activity_type_id)
        return res

    @api.model_create_multi
    def create(self, vals_list):
        Type = self.env["mail.activity.type"]
        for vals in vals_list:
            if not vals.get("summary") and vals.get("activity_type_id"):
                vals["summary"] = self._erp_summary_from_type(Type.browse(vals["activity_type_id"]))
        return super().create(vals_list)

    def add_timesheet_ids(self):
        """No automatic 0.5 h timesheet line when an activity is created (Abdus 2026-12-03).
        Time is logged only at Done (Time Spent popup), so it is not counted twice."""
        return False

    def erp_set_progress(self, value):
        """Dashboard row menu: Pending / In Progress."""
        if value not in ("pending", "in_progress"):
            return False
        self.sudo().write({"erp_progress": value})
        return True


class ProjectTaskSimpleStatus(models.Model):
    _inherit = "project.task"

    erp_task_status = fields.Selection(selection_add=[("todo", "Pending")])
    erp_simple_status = fields.Selection(
        SIMPLE_STATUS,
        string="Status",
        compute="_compute_erp_simple_status",
        inverse="_inverse_erp_simple_status",
    )

    def action_cpabooks_send_back(self):
        """Send Back (Abdus 2026-12-12): task back to To Do, logged with the user."""
        from odoo.tools import html_escape
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime("%d/%m/%Y %H:%M")
        for task in self:
            old = task.stage_id.name or ""
            task._erp_apply_service_stage(_SIMPLE_TO_STAGE["pending"])
            task.message_post(
                body=_("<b>Sent back to To Do</b> by %s on %s (was %s)") % (
                    html_escape(self.env.user.name), now, html_escape(old)),
                message_type="comment", subtype_xmlid="mail.mt_note")
        return True

    @api.depends("stage_id")
    def _compute_erp_simple_status(self):
        for task in self:
            task.erp_simple_status = simple_from_stage_name(task.stage_id.name) if task.stage_id else "pending"

    def _inverse_erp_simple_status(self):
        for task in self:
            target = task.erp_simple_status
            if not target or simple_from_stage_name(task.stage_id.name) == target:
                continue
            task._erp_apply_service_stage(_SIMPLE_TO_STAGE[target])

    @api.depends("stage_id", "erp_simple_status")
    def _compute_erp_done_needs_time(self):
        for task in self:
            origin = task._origin if task._origin else task
            new_done = task.erp_simple_status == "done" or self._erp_is_done_stage(task.stage_id)
            task.erp_done_needs_time = (
                bool(origin.id)
                and new_done
                and not self._erp_is_done_stage(origin.stage_id)
            )

    # ------------------------------------------------------------------
    # A task with an open activity cannot be Done (In Progress at most).
    # ------------------------------------------------------------------
    def _erp_open_activity_task_ids(self):
        """Ids of these tasks that still have an open (not done / cancelled) activity, anyone's."""
        if not self.ids:
            return set()
        Activity = self.env["mail.activity"].sudo()
        open_domain = [("state", "not in", ("done", "cancel"))]
        ids = set(Activity.search(open_domain + [
            ("res_model", "=", "project.task"), ("res_id", "in", self.ids),
        ]).mapped("res_id"))
        if "erp_task_id" in Activity._fields:
            ids |= set(Activity.search(open_domain + [("erp_task_id", "in", self.ids)]).mapped("erp_task_id").ids)
        return ids & set(self.ids)

    def _erp_vals_make_done(self, vals):
        if vals.get("state") == "done" or vals.get("erp_simple_status") == "done" or vals.get("erp_task_status") == "done":
            return True
        if vals.get("stage_id"):
            return self._erp_is_done_stage(self.env["project.task.type"].browse(vals["stage_id"]))
        return False

    def _erp_check_no_open_activity_for_done(self, vals):
        # CPT status push (contract -> tasks) keeps working; every user Done is checked.
        if self.env.context.get("skip_task_cpt_stage_sync") or not self._erp_vals_make_done(vals):
            return
        tasks = self.filtered(lambda task: not self._erp_is_done_stage(task.stage_id))
        blocked = tasks.browse(sorted(tasks._erp_open_activity_task_ids()))
        if blocked:
            raise UserError(_(
                "This task still has an open activity, so it cannot be Done (In Progress at most). "
                "Finish or cancel its activities first:\n%s"
            ) % "\n".join("- %s" % (task.display_name or task.name) for task in blocked))

    def write(self, vals):
        self._erp_check_no_open_activity_for_done(vals)
        return super().write(vals)
