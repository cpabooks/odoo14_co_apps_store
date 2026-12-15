# -*- coding: utf-8 -*-
"""Keep project.task stage aligned with linked mail.activity open state.

Rules:
- Any open activity (not done / cancel / hold) → task stage In Progress
- User Change Status updates task only — never marks activities Done/Cancel
- No auto Done when activities close; user sets Done/Hold/Cancelled manually
- No activities → leave stage as user set
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


_ACTIVITY_CLOSED_STATES = frozenset((
    "done",
    "cancel",
    "cancelled",
    "closed",
    "hold",
    "on_hold",
))
_STAGE_XMLIDS = {
    "To Do": "co_erp_tally.erp_service_stage_todo",
    "In Progress": "co_erp_tally.erp_service_stage_in_progress",
    "Done": "co_erp_tally.erp_service_stage_done",
    "Hold": "co_erp_tally.erp_service_stage_hold",
    "Follow Up": "co_erp_tally.erp_service_stage_follow_up",
    "Cancelled": "co_erp_tally.erp_service_stage_cancelled",
}
_STAGE_TO_TASK_STATE = {
    "To Do": "todo",
    "In Progress": "pending",
    "Done": "done",
    "Hold": "hold",
    "Follow Up": "pending",
    "Cancelled": "cancelled",
}


class ProjectTask(models.Model):
    _inherit = "project.task"

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        """Hide legacy selection State from Group By — use stage_id (Status) only."""
        res = super().fields_get(allfields, attributes=attributes)
        state_meta = res.get("state")
        if state_meta:
            # Keep field for code/compat; remove from custom Group By / Filters UI.
            state_meta["groupable"] = False
            state_meta["sortable"] = False
            state_meta["searchable"] = False
        return res

    @api.model
    def _erp_activity_is_closed(self, activity):
        state = (getattr(activity, "state", False) or "").strip().lower()
        if state in _ACTIVITY_CLOSED_STATES:
            return True
        # Done/cancel rows are often archived (active=False).
        if state and state not in _ACTIVITY_CLOSED_STATES:
            return False
        return not getattr(activity, "active", True)

    def _erp_get_open_service_activities(self):
        self.ensure_one()
        activities = self._get_service_activities().get(self.id, self.env["mail.activity"])
        return activities.filtered(lambda act: not self._erp_activity_is_closed(act))

    @api.model
    def _erp_service_stage_by_name(self, name):
        xmlid = _STAGE_XMLIDS.get(name)
        if xmlid:
            stage = self.env.ref(xmlid, raise_if_not_found=False)
            if stage and stage.exists():
                return stage
        Stage = self.env["project.task.type"]
        if hasattr(Stage, "_erp_service_ensure_default_stages"):
            Stage._erp_service_ensure_default_stages()
        return Stage.search([("name", "=", name)], order="sequence,id", limit=1)

    def _erp_apply_service_stage(self, stage_name):
        """Write stage (+ optional state) without re-entering activity sync."""
        stage = self._erp_service_stage_by_name(stage_name)
        if not stage:
            return
        for task in self:
            vals = {}
            if task.stage_id != stage:
                vals["stage_id"] = stage.id
            state_key = _STAGE_TO_TASK_STATE.get(stage_name)
            if (
                state_key
                and "state" in task._fields
                and state_key in dict(task._fields["state"].selection)
                and task.state != state_key
            ):
                vals["state"] = state_key
            if vals:
                task.with_context(
                    skip_erp_activity_stage_sync=True,
                    skip_activity_task_status=True,
                ).write(vals)

    def _erp_sync_stage_from_activities(self):
        """If any open activities exist, force task In Progress. Never touch activities."""
        if self.env.context.get("skip_erp_activity_stage_sync"):
            return
        if self.env.context.get("erp_syncing_activity_stage"):
            return
        tasks = self.exists()
        if not tasks:
            return
        tasks = tasks.with_context(erp_syncing_activity_stage=True)
        # One activity search for the whole batch (avoid N+1).
        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        task_ids = tasks.ids
        if "task_id" in Activity._fields:
            domain = [
                "|",
                ("task_id", "in", task_ids),
                "&",
                ("res_model", "=", "project.task"),
                ("res_id", "in", task_ids),
            ]
        else:
            domain = [("res_model", "=", "project.task"), ("res_id", "in", task_ids)]
        all_activities = Activity.search(domain)
        by_task = {task_id: Activity.browse() for task_id in task_ids}
        for activity in all_activities:
            linked_id = False
            if "task_id" in activity._fields and activity.task_id:
                linked_id = activity.task_id.id
            elif activity.res_model == "project.task" and activity.res_id:
                linked_id = activity.res_id
            if linked_id in by_task:
                by_task[linked_id] |= activity

        to_progress = tasks.browse()
        for task in tasks:
            activities = by_task.get(task.id, Activity)
            if not activities:
                continue
            open_acts = activities.filtered(lambda act: not task._erp_activity_is_closed(act))
            if not open_acts:
                continue
            current = (task.stage_id.name or "").strip()
            current_lower = current.lower()
            in_progress_names = ("in progress", "progress", "ongoing", "pending")
            if current_lower in in_progress_names:
                state_key = _STAGE_TO_TASK_STATE.get("In Progress") or _STAGE_TO_TASK_STATE.get("Pending")
                if (
                    state_key
                    and "state" in task._fields
                    and state_key in dict(task._fields["state"].selection)
                    and task.state != state_key
                ):
                    task.with_context(
                        skip_erp_activity_stage_sync=True,
                        skip_activity_task_status=True,
                    ).write({"state": state_key})
                continue
            # Only auto-promote from open buckets — never override Hold / Follow Up / custom statuses.
            auto_from = ("", "to do", "todo", "to-do", "undefined")
            if current_lower not in auto_from:
                continue
            to_progress |= task
        if to_progress:
            to_progress._erp_apply_service_stage("In Progress")


class MailActivity(models.Model):
    _inherit = "mail.activity"

    def _erp_tasks_for_stage_sync(self):
        tasks = self.env["project.task"]
        if hasattr(self, "_get_service_tasks"):
            tasks |= self._get_service_tasks()
        if "erp_task_id" in self._fields:
            tasks |= self.mapped("erp_task_id")
        if "task_id" in self._fields:
            tasks |= self.mapped("task_id")
        return tasks.exists()

    @api.model_create_multi
    def create(self, vals_list):
        activities = super().create(vals_list)
        if not self.env.context.get("skip_erp_activity_stage_sync"):
            activities._erp_tasks_for_stage_sync()._erp_sync_stage_from_activities()
        return activities

    def write(self, vals):
        tasks_before = self._erp_tasks_for_stage_sync()
        result = super().write(vals)
        watch = {"state", "active", "task_id", "erp_task_id", "res_model", "res_id"}
        if watch.intersection(vals) and not self.env.context.get("skip_erp_activity_stage_sync"):
            (tasks_before | self._erp_tasks_for_stage_sync())._erp_sync_stage_from_activities()
        return result

    def unlink(self):
        tasks = self._erp_tasks_for_stage_sync()
        result = super().unlink()
        if tasks and not self.env.context.get("skip_erp_activity_stage_sync"):
            tasks._erp_sync_stage_from_activities()
        return result


class ProjectTaskCloseOpenActivitiesWizard(models.TransientModel):
    _name = "project.task.close.open.activities.wizard"
    _description = "Close Task With Open Activities"

    task_ids = fields.Many2many("project.task", string="Tasks", required=True)
    stage_id = fields.Many2one(
        "project.task.type",
        string="Target Stage",
        required=True,
        domain="[('name', 'in', ['Done', 'Cancelled'])]",
    )
    open_activity_count = fields.Integer(string="Open Activities", readonly=True)
    warning_message = fields.Text(string="Message", compute="_compute_warning_message")

    @api.depends("task_ids", "open_activity_count", "stage_id")
    def _compute_warning_message(self):
        for wizard in self:
            count = wizard.open_activity_count
            if not count and wizard.task_ids:
                count = sum(len(t._erp_get_open_service_activities()) for t in wizard.task_ids)
            stage_name = wizard.stage_id.name or _("Done")
            task_count = len(wizard.task_ids)
            if count == 1:
                activity_bit = _("1 open activity is still open")
            else:
                activity_bit = _("%s open activities are still open") % count
            if task_count <= 1:
                task_bit = _("this task")
            else:
                task_bit = _("%s selected tasks") % task_count
            wizard.warning_message = _(
                "%(activities)s on %(tasks)s.\n\n"
                "Set %(tasks)s to %(stage)s? Activities will stay unchanged."
            ) % {
                "activities": activity_bit,
                "tasks": task_bit,
                "stage": stage_name,
            }

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        task_ids = res.get("task_ids")
        tasks = self.env["project.task"]
        if task_ids and isinstance(task_ids, (list, tuple)):
            ids = []
            for cmd in task_ids:
                if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == 6:
                    ids = list(cmd[2] or [])
                elif isinstance(cmd, int):
                    ids.append(cmd)
            tasks = self.env["project.task"].browse(ids)
        elif self.env.context.get("active_model") == "project.task" and self.env.context.get("active_ids"):
            tasks = self.env["project.task"].browse(self.env.context["active_ids"])
            res["task_ids"] = [(6, 0, tasks.ids)]
        if tasks and "open_activity_count" in fields_list and not res.get("open_activity_count"):
            res["open_activity_count"] = sum(len(t._erp_get_open_service_activities()) for t in tasks)
        if "stage_id" in fields_list and not res.get("stage_id"):
            done = self.env["project.task"]._erp_service_stage_by_name("Done")
            if done:
                res["stage_id"] = done.id
        return res

    def action_confirm_close(self):
        """Apply target stage on tasks only — never change activity status."""
        self.ensure_one()
        if not self.task_ids:
            raise UserError(_("No tasks selected."))
        if not self.stage_id:
            raise UserError(_("Select a target stage."))
        internal_tasks = self.task_ids.filtered(lambda t: t.project_id.cpabooks_is_internal)
        non_internal = self.task_ids - internal_tasks
        if internal_tasks and not non_internal:
            raise UserError(_("Training/Meeting tasks on the CPABooks internal project cannot be changed."))

        if non_internal:
            non_internal.with_context(
                skip_erp_activity_stage_sync=True,
                skip_activity_task_status=True,
                skip_erp_service_rollup=True,
                skip_registration_documents=True,
                skip_erp_tid_dedupe=True,
            ).write({"stage_id": self.stage_id.id})
            state_key = _STAGE_TO_TASK_STATE.get((self.stage_id.name or "").strip())
            if state_key:
                for task in non_internal:
                    if "state" in task._fields and state_key in dict(task._fields["state"].selection):
                        task.with_context(
                            skip_erp_activity_stage_sync=True,
                            skip_activity_task_status=True,
                            skip_erp_service_rollup=True,
                            skip_registration_documents=True,
                            skip_erp_tid_dedupe=True,
                        ).write({"state": state_key})
        message = _("Task set to %s. Activities were left unchanged.") % (self.stage_id.name,)
        if internal_tasks:
            message += _(" %(skipped)s Training/Meeting task(s) were skipped.") % {
                "skipped": len(internal_tasks),
            }
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Status updated"),
                "message": message,
                "type": "warning" if internal_tasks else "success",
                "sticky": bool(internal_tasks),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def action_keep_open(self):
        """Cancel: leave task and activities unchanged."""
        return {"type": "ir.actions.act_window_close"}
