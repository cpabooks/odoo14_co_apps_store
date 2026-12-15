# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ProjectTaskChangeStageWizard(models.TransientModel):
    _name = "project.task.change.stage.wizard"
    _description = "Change Task Status"

    task_ids = fields.Many2many("project.task", string="Selected Tasks", required=True)
    task_count = fields.Integer(string="Selected", compute="_compute_task_count")
    stage_id = fields.Many2one(
        "project.task.type",
        string="Status",
        required=True,
        domain="[]",
    )
    # Legacy selection kept for old views / RPC; not shown in form.
    status = fields.Char(string="Status (legacy)", readonly=True)

    @api.depends("task_ids")
    def _compute_task_count(self):
        for wizard in self:
            wizard.task_count = len(wizard.task_ids)

    @api.model
    def _erp_default_done_stage(self):
        if hasattr(self.env["project.task"], "_erp_service_stage_by_name"):
            stage = self.env["project.task"]._erp_service_stage_by_name("Done")
            if stage:
                return stage
        return self.env["project.task.type"].search([("name", "=", "Done")], limit=1)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        task_ids = []
        if self.env.context.get("active_model") == "project.task":
            task_ids = list(self.env.context.get("active_ids") or [])
            if not task_ids and self.env.context.get("active_id"):
                task_ids = [self.env.context["active_id"]]
        if "task_ids" in fields_list and not res.get("task_ids") and task_ids:
            res["task_ids"] = [(6, 0, task_ids)]
        if "stage_id" in fields_list and not res.get("stage_id"):
            done = self._erp_default_done_stage()
            if done:
                res["stage_id"] = done.id
        if "task_count" in fields_list:
            if res.get("task_ids") and isinstance(res["task_ids"], (list, tuple)):
                for cmd in res["task_ids"]:
                    if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == 6:
                        res["task_count"] = len(cmd[2] or [])
                        break
            elif task_ids:
                res["task_count"] = len(task_ids)
        return res

    def action_apply(self):
        self.ensure_one()
        if not self.task_ids:
            raise UserError(_("No tasks selected."))
        stage = self.stage_id
        if not stage:
            raise UserError(_("Select a status first."))
        status_name = (stage.name or "").strip()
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
            ).write({"stage_id": stage.id})

        message = _("Status of %(count)s task(s) updated to %(status)s.") % {
            "count": len(non_internal),
            "status": status_name,
        }
        if internal_tasks:
            message += _(" %(skipped)s Training/Meeting task(s) were skipped.") % {
                "skipped": len(internal_tasks),
            }

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Status Updated"),
                "message": message,
                "type": "warning" if internal_tasks else "success",
                "sticky": bool(internal_tasks),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
