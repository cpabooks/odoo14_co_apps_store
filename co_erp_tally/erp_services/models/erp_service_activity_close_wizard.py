# -*- coding: utf-8 -*-
from odoo import _, fields, models


class ErpServiceActivityCloseWizard(models.TransientModel):
    _name = "erp.service.activity.close.wizard"
    _description = "Close Service Activities"

    close_until_date = fields.Date(string="Date Until", required=True, default=lambda self: fields.Date.context_today(self))
    planning_id = fields.Many2one("erp.service.planning")
    project_id = fields.Many2one("project.project")
    task_id = fields.Many2one("project.task")

    def action_confirm(self):
        self.ensure_one()
        activities = self._get_activities_to_close()
        self._close_activities(activities)
        if self.planning_id:
            self.planning_id._compute_html_content()
            return self.planning_id._planning_action()
        return {"type": "ir.actions.client", "tag": "reload"}

    def _get_activities_to_close(self):
        self.ensure_one()
        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        domain = [("date_deadline", "<=", self.close_until_date)]
        if "state" in Activity._fields:
            domain.append(("state", "not in", ("done", "cancel")))
        if self.planning_id:
            return self.planning_id._get_linked_activities().filtered(
                lambda activity: activity.date_deadline
                and activity.date_deadline <= self.close_until_date
                and getattr(activity, "state", False) not in ("done", "cancel")
            )
        if self.task_id:
            domain += self._task_activity_domain([self.task_id.id])
            return Activity.search(domain)
        if self.project_id:
            task_ids = self.project_id.task_ids.ids
            if not task_ids:
                return Activity
            domain += self._task_activity_domain(task_ids)
            return Activity.search(domain)
        return Activity.search(domain)

    def _task_activity_domain(self, task_ids):
        Activity = self.env["mail.activity"].sudo()
        if "task_id" in Activity._fields:
            return [
                "|",
                "&", ("res_model", "=", "project.task"), ("res_id", "in", task_ids),
                ("task_id", "in", task_ids),
            ]
        return [("res_model", "=", "project.task"), ("res_id", "in", task_ids)]

    def _close_activities(self, activities):
        for activity in activities.exists():
            if hasattr(activity, "activity_cancel"):
                activity.activity_cancel()
            elif hasattr(activity, "action_cancel"):
                activity.action_cancel()
            elif "state" in activity._fields:
                activity.write({"state": "cancel"})
            else:
                activity.write({"active": False})
