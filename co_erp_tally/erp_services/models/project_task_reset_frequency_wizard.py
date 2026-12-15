# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .erp_service_unified_shell_common import _CPABOOKS_SHELL_INVOICE_FREQ


class ProjectTaskResetFrequencyWizard(models.TransientModel):
    _name = "project.task.reset.frequency.wizard"
    _description = "Reset Task Invoice Frequency"

    task_ids = fields.Many2many("project.task", string="Selected Tasks", required=True)
    task_count = fields.Integer(string="Selected", compute="_compute_task_count")
    frequency = fields.Selection(
        selection=_CPABOOKS_SHELL_INVOICE_FREQ,
        string="Change to",
        default="yearly",
        required=True,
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
        if "frequency" in fields_list and not res.get("frequency"):
            res["frequency"] = (
                self.env.context.get("default_reset_frequency") or "yearly"
            )
        return res

    def action_confirm(self):
        self.ensure_one()
        if not self.task_ids:
            raise UserError(_("Select at least one task."))
        if not self.frequency:
            raise UserError(_("Select a frequency (Change to)."))
        return self.task_ids._erp_apply_reset_frequency(self.frequency)
