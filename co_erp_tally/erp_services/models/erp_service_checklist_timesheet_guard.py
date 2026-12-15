# -*- coding: utf-8 -*-
"""Keep task Timesheets clean: activity checklists must not auto-create timesheet rows."""

from odoo import models


class MailActivityCheckList(models.Model):
    _inherit = "mail.activity.check.list"

    def _sync_timesheet_line(self):
        # Doc / registration checklist items belong on Doc Status (score tables),
        # not as zero-hour rows in Timesheets.
        return


class MailActivity(models.Model):
    _inherit = "mail.activity"

    def _ensure_default_checklist_lines(self):
        """Only seed activity checklists for VAT/CT Registration tasks.

        Filing / AMC / other scopes use their own score tables on Doc Status.
        """
        registration = self.browse()
        for activity in self:
            if activity.check_list_ids:
                continue
            task = activity.task_id
            if not task and activity.res_model == "project.task" and activity.res_id:
                task = self.env["project.task"].browse(activity.res_id).exists()
            if task and getattr(task, "is_registration_scope", False):
                registration |= activity
        if registration:
            return super(MailActivity, registration)._ensure_default_checklist_lines()
        return
