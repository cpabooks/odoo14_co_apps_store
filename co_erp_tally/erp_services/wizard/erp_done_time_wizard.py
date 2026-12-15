# -*- coding: utf-8 -*-
"""Done -> "how much time did it take?" popup.

Every Done of an activity or a task (My Activity Dashboard, chatter Mark Done)
opens this wizard first. Time Spent is required per row; a row without a
project asks for one. Confirm writes one timesheet line per row (it shows in
the Timesheet tab), then marks the activity / task done.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpDoneTimeWizard(models.TransientModel):
    _name = "erp.done.time.wizard"
    _description = "Done: Time Spent"

    line_ids = fields.One2many("erp.done.time.wizard.line", "wizard_id", string="Items")
    feedback = fields.Text(string="Feedback")
    schedule_next = fields.Boolean(string="Schedule next activity")
    select_all = fields.Boolean(string="Select all")

    @api.onchange("select_all")
    def _onchange_select_all(self):
        for line in self.line_ids:
            line.selected = self.select_all

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        ctx = self.env.context
        lines = []
        Activity = self.env["mail.activity"].sudo().with_context(active_test=False)
        Task = self.env["project.task"].sudo()
        for activity in Activity.browse(ctx.get("erp_done_activity_ids") or []).exists():
            task = self._activity_task(activity)
            project = self._activity_project(activity, task)
            lines.append((0, 0, {
                "res_model": "mail.activity",
                "res_id": activity.id,
                "name": activity.summary or activity.activity_type_id.name or activity.res_name or _("Activity"),
                "est_hours": (activity.initial_planned_hour or 0.0) if "initial_planned_hour" in activity._fields
                else ((activity.x_estimated_hours or 0.0) if "x_estimated_hours" in activity._fields else 0.0),
                "project_id": project.id if project else False,
                "task_id": task.id if task else False,
            }))
        for task in Task.browse(ctx.get("erp_done_task_ids") or []).exists():
            lines.append((0, 0, {
                "res_model": "project.task",
                "res_id": task.id,
                "name": task.name or task.display_name,
                "est_hours": (task.planned_hours or 0.0) if "planned_hours" in task._fields else 0.0,
                "project_id": task.project_id.id or False,
                "task_id": task.id,
            }))
        if "helpdesk.ticket" in self.env:
            Ticket = self.env["helpdesk.ticket"].sudo()
            for ticket in Ticket.browse(ctx.get("erp_done_ticket_ids") or []).exists():
                lines.append((0, 0, {
                    "res_model": "helpdesk.ticket",
                    "res_id": ticket.id,
                    "name": "%s %s" % ((ticket.sequence_no if "sequence_no" in ticket._fields else "") or "", ticket.name or ""),
                    "est_hours": (ticket.est_hours or 0.0) if "est_hours" in ticket._fields else 0.0,
                    "project_id": ticket.project_id.id if "project_id" in ticket._fields and ticket.project_id else False,
                    "task_id": ticket.task_id.id if "task_id" in ticket._fields and ticket.task_id else False,
                }))
        if "line_ids" in fields_list:
            res["line_ids"] = lines
        if "feedback" in fields_list and ctx.get("erp_done_feedback"):
            res["feedback"] = ctx["erp_done_feedback"]
        if "schedule_next" in fields_list:
            res["schedule_next"] = bool(ctx.get("erp_done_schedule_next"))
        return res

    # ------------------------------------------------------------------
    @api.model
    def _activity_task(self, activity):
        Task = self.env["project.task"].sudo()
        if "erp_task_id" in activity._fields and activity.erp_task_id:
            return activity.erp_task_id
        if activity.res_model == "project.task" and activity.res_id:
            return Task.browse(activity.res_id).exists()
        if "task_id" in activity._fields and activity.task_id:
            return activity.task_id
        linked = self._linked(activity)
        if linked is not None and "task_id" in linked._fields and linked.task_id:
            return linked.task_id
        return Task.browse()

    @api.model
    def _activity_project(self, activity, task):
        if task and task.project_id:
            return task.project_id
        if "project_id" in activity._fields and activity.project_id:
            return activity.project_id
        if activity.res_model == "project.project" and activity.res_id:
            return self.env["project.project"].sudo().browse(activity.res_id).exists()
        linked = self._linked(activity)
        if linked is not None and "project_id" in linked._fields and linked.project_id:
            return linked.project_id
        return self.env["project.project"]

    @api.model
    def _linked(self, activity):
        if activity.res_model and activity.res_id and activity.res_model in self.env:
            return self.env[activity.res_model].sudo().browse(activity.res_id).exists()
        return None

    @api.model
    def action_open(self, activity_ids=None, task_ids=None, feedback=False, schedule_next=False, ticket_ids=None):
        """RPC entry used by the dashboard and the chatter Mark Done."""
        return {
            "type": "ir.actions.act_window",
            "name": _("Done: Time Spent"),
            "res_model": self._name,
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_done_time_wizard_view_form").id, "form")],
            "target": "new",
            "context": {
                "erp_done_activity_ids": [int(i) for i in (activity_ids or []) if i],
                "erp_done_task_ids": [int(i) for i in (task_ids or []) if i],
                "erp_done_ticket_ids": [int(i) for i in (ticket_ids or []) if i],
                "erp_done_feedback": feedback or False,
                "erp_done_schedule_next": bool(schedule_next),
            },
        }

    # ------------------------------------------------------------------
    def _employee(self):
        employee = self.env.user.employee_id
        if not employee:
            employee = self.env["hr.employee"].sudo().search([("user_id", "=", self.env.uid)], limit=1)
        if not employee:
            raise UserError(_("Your user (%s) has no Employee. Link an employee to your user to log time.") % self.env.user.name)
        return employee

    def _log_time(self, line, employee):
        today = fields.Date.context_today(self)
        name = line.name or "/"
        if line.res_model == "mail.activity" and "activity.timesheet.line" in self.env:
            activity = self.env["mail.activity"].sudo().with_context(active_test=False).browse(line.res_id)
            ts = self.env["activity.timesheet.line"].sudo().create({
                "activity_id": activity.id,
                "user_id": self.env.uid,
                "employee_id": employee.id,
                "date": today,
                "unit_amount": line.hours,
                "company_id": self.env.company.id,
            })
            Analytic = self.env["account.analytic.line"].sudo()
            existing = Analytic.search([("activity_timesheet_id", "=", ts.id)], limit=1) if "activity_timesheet_id" in Analytic._fields else Analytic
            if existing:
                existing.with_context(skip_sync=True).write({"project_id": line.project_id.id, "task_id": line.task_id.id or False, "name": name})
                return existing
            vals = {"activity_id": activity.id}
            if "activity_timesheet_id" in Analytic._fields:
                vals["activity_timesheet_id"] = ts.id
            return self._create_analytic(line, employee, today, name, vals)
        if line.res_model == "helpdesk.ticket":
            # Ticket: the line goes on the ticket's Timesheets tab (EST 0, Total EST unchanged).
            return self._create_analytic(line, employee, today, name, {"helpdesk_ticket_id": line.res_id, "plan_time": 0.0})
        return self._create_analytic(line, employee, today, name, {})

    def _create_analytic(self, line, employee, today, name, extra):
        project = line.project_id
        vals = {
            "date": today,
            "employee_id": employee.id,
            "user_id": self.env.uid,
            "name": name,
            "unit_amount": line.hours,
            "project_id": project.id,
            "task_id": line.task_id.id if line.task_id and line.task_id.project_id == project else False,
            "company_id": (project.company_id or self.env.company).id,
        }
        if project.analytic_account_id:
            vals["account_id"] = project.analytic_account_id.id
        vals.update(extra)
        return self.env["account.analytic.line"].sudo().with_context(skip_sync=True).create(vals)

    def action_confirm(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_("Nothing to mark done."))
        missing_time = self.line_ids.filtered(lambda l: l.hours <= 0)
        if missing_time:
            raise UserError(_("Enter Time Spent for: %s") % ", ".join(missing_time.mapped("name")))
        missing_project = self.line_ids.filtered(lambda l: not l.project_id)
        if missing_project:
            raise UserError(_("Select a Project for: %s") % ", ".join(missing_project.mapped("name")))
        employee = self._employee()
        next_action = False
        for line in self.line_ids:
            self._log_time(line, employee)
            next_action = self._mark_line_done(line) or next_action
        return next_action or {"type": "ir.actions.act_window_close"}

    def _save_line_note(self, line):
        """Row Note -> activity Note (added below any existing text) or task / ticket Last Action."""
        note = (line.note or "").strip()
        if not note or not line.res_model or line.res_model not in self.env:
            return
        record = self.env[line.res_model].sudo().with_context(active_test=False).browse(line.res_id).exists()
        if not record:
            return
        if line.res_model == "mail.activity":
            from odoo.tools import html_escape, html2plaintext
            old = record.note or ""
            new = "<p>%s</p>" % html_escape(note)
            record.write({"note": (old + new) if html2plaintext(old).strip() else new})
        elif "last_action" in record._fields:
            record.write({"last_action": note})

    def _mark_line_done(self, line):
        """Mark the activity / task of one row done (no timesheet here)."""
        self._save_line_note(line)
        from odoo.addons.co_erp_tally.erp_services.controllers.erp_service_planning_actions import ErpServicePlanningActions
        ctrl = ErpServicePlanningActions()
        if line.res_model == "mail.activity":
            activity = self.env["mail.activity"].sudo().browse(line.res_id).exists()
            if not activity or getattr(activity, "state", False) == "done":
                return False
            if self.schedule_next and len(self.line_ids) == 1:
                return activity.action_feedback_schedule_next(feedback=self.feedback or False)
            if self.feedback:
                activity.action_feedback(feedback=self.feedback)
            else:
                ctrl._activity_action(activity, "done")
        elif line.res_model == "helpdesk.ticket":
            ticket = self.env["helpdesk.ticket"].sudo().browse(line.res_id).exists()
            if ticket:
                if hasattr(ticket, "_set_ticket_state"):
                    ticket._set_ticket_state("done")
                elif hasattr(ticket, "action_set_published"):
                    ticket.action_set_published()
        else:
            task = self.env["project.task"].sudo().browse(line.res_id).exists()
            if task:
                ctrl._mark_task_done(task)
        return False

    def _done_without_ts(self, lines):
        """Not sent to TS: mark these rows done without a timesheet line, keep the rest in the popup."""
        self.ensure_one()
        next_action = False
        for line in lines:
            next_action = self._mark_line_done(line) or next_action
        lines.unlink()
        if next_action:
            return next_action
        if not self.line_ids:
            return {"type": "ir.actions.act_window_close"}
        return {
            "type": "ir.actions.act_window",
            "name": _("Done: Time Spent"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_done_time_wizard_view_form").id, "form")],
            "target": "new",
        }

    def action_done_selected_without_ts(self):
        self.ensure_one()
        # Nothing selected = every row is done without timesheet.
        lines = self.line_ids.filtered("selected") or self.line_ids
        if not lines:
            raise UserError(_("Nothing to mark done."))
        return self._done_without_ts(lines)


class ErpDoneTimeWizardLine(models.TransientModel):
    _name = "erp.done.time.wizard.line"
    _description = "Done: Time Spent line"

    wizard_id = fields.Many2one("erp.done.time.wizard", required=True, ondelete="cascade")
    selected = fields.Boolean(string="Select")
    res_model = fields.Selection([("mail.activity", "Activity"), ("project.task", "Task"), ("helpdesk.ticket", "Ticket")],
                                 string="Type", readonly=True)
    res_id = fields.Integer(readonly=True)
    name = fields.Char(string="Activity / Task", readonly=True)
    task_id = fields.Many2one("project.task", string="Task")
    project_id = fields.Many2one("project.project", string="Project")
    est_hours = fields.Float(string="EST Time", readonly=True, help="Estimated time of the item (same as EST on the print).")
    hours = fields.Float(string="Time Spent (HH:MM)")
    note = fields.Char(string="Note", help="What was done. Saved on the item and shown in the Note column of the print.")

    def action_done_without_ts(self):
        """Row button Not sent to TS."""
        self.ensure_one()
        return self.wizard_id._done_without_ts(self)
