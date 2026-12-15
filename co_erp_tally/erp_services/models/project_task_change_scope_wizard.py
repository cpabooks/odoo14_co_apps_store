# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ProjectTaskChangeScopeWizard(models.TransientModel):
    _name = "project.task.change.scope.wizard"
    _description = "Change Task Scope"

    task_ids = fields.Many2many("project.task", string="Selected Tasks", required=True)
    task_count = fields.Integer(string="Selected", compute="_compute_task_count")
    scope_id = fields.Many2one(
        "erp.service.contract.scope",
        string="New Scope",
        # Not ORM-required: wizard is created on open before user picks a scope.
        # View marks required; action_apply still validates.
    )
    update_linked_contracts = fields.Boolean(
        string="Update linked CPT scope / frequency",
        default=True,
        help="Also update linked CPT Cont. Register scope and invoice frequency from the new scope.",
    )

    @api.depends("task_ids")
    def _compute_task_count(self):
        for wizard in self:
            wizard.task_count = len(wizard.task_ids)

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
        if not self.scope_id:
            raise UserError(_("Select a scope first."))
        # Bulk-friendly context: skip per-task rollup / progress / CT seed / double CPT sync / dedupe.
        # CPT sync runs once below when checkbox is on; light post-hooks once at end.
        tasks = self.task_ids.with_context(
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_task_progress_refresh=True,
            skip_ct_checklist_seed=True,
            skip_scope_frequency_sync=True,
            skip_erp_tid_dedupe=True,
        )
        tasks.write({"contract_scope_id": self.scope_id.id})
        if self.update_linked_contracts and hasattr(tasks, "_sync_invoice_frequency_from_scope"):
            tasks._sync_invoice_frequency_from_scope()
        # One-shot post work for the batch (not per-row during write).
        if hasattr(tasks, "_ensure_ct_checklist_lines"):
            tasks.with_context(skip_ct_checklist_seed=False)._ensure_ct_checklist_lines()
        if hasattr(tasks, "_erp_refresh_task_progress"):
            tasks.with_context(skip_task_progress_refresh=False)._erp_refresh_task_progress()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Scope updated"),
                "message": _("%(count)s task(s) set to scope %(scope)s.")
                % {"count": len(self.task_ids), "scope": self.scope_id.display_name},
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
