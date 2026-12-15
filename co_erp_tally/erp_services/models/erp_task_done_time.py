# -*- coding: utf-8 -*-
"""Task form: Status -> Done asks Time Spent (required), saved to the Timesheet."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ProjectTaskDoneTime(models.Model):
    _inherit = "project.task"

    erp_done_needs_time = fields.Boolean(compute="_compute_erp_done_needs_time")
    erp_done_hours = fields.Float(
        string="Time Spent",
        compute="_compute_erp_done_hours",
        inverse="_inverse_erp_done_hours",
        help="How much time did it take? Saved as a timesheet line when the task is set to Done.",
    )

    @api.model
    def _erp_is_done_stage(self, stage):
        return bool(stage) and (stage.name or "").strip().lower() == "done"

    @api.depends("stage_id")
    def _compute_erp_done_needs_time(self):
        for task in self:
            origin_stage = task._origin.stage_id if task._origin else task.stage_id
            task.erp_done_needs_time = (
                self._erp_is_done_stage(task.stage_id)
                and not self._erp_is_done_stage(origin_stage)
                and bool(task._origin.id if task._origin else False)
            )

    def _compute_erp_done_hours(self):
        for task in self:
            task.erp_done_hours = 0.0

    def _inverse_erp_done_hours(self):
        for task in self:
            if (task.erp_done_hours or 0.0) <= 0:
                continue
            if not task.project_id:
                raise UserError(_("Set a Project on task %s to log the time.") % task.display_name)
            employee = self.env.user.employee_id or self.env["hr.employee"].sudo().search(
                [("user_id", "=", self.env.uid)], limit=1)
            if not employee:
                raise UserError(_("Your user (%s) has no Employee. Link an employee to your user to log time.") % self.env.user.name)
            vals = {
                "date": fields.Date.context_today(self),
                "employee_id": employee.id,
                "user_id": self.env.uid,
                "name": task.name or "/",
                "unit_amount": task.erp_done_hours,
                "project_id": task.project_id.id,
                "task_id": task.id,
                "company_id": (task.project_id.company_id or self.env.company).id,
            }
            if task.project_id.analytic_account_id:
                vals["account_id"] = task.project_id.analytic_account_id.id
            self.env["account.analytic.line"].sudo().with_context(skip_sync=True).create(vals)
