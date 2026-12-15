# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceGenerateCptWizard(models.TransientModel):
    _name = "erp.service.generate.cpt.wizard"
    _description = "Generate CPT from Tasks"

    generation_mode = fields.Selection(
        [("all", "All Tasks"), ("project", "Selected Project"), ("task", "Selected Task")],
        string="Generate From",
        default="all",
        required=True,
    )
    project_id = fields.Many2one("project.project", string="Project")
    scope_id = fields.Many2one("project.task.scope", string="Scope")
    task_id = fields.Many2one("project.task", string="Task")

    @api.onchange("generation_mode")
    def _onchange_generation_mode(self):
        if self.generation_mode != "project":
            self.project_id = False
        if self.generation_mode != "task":
            self.task_id = False
        if self.generation_mode == "task":
            self.scope_id = False

    @api.onchange("scope_id", "project_id")
    def _onchange_scope_id(self):
        if self.task_id:
            if self.scope_id and self.task_id.scope_id != self.scope_id:
                self.task_id = False
            elif self.project_id and self.task_id.project_id != self.project_id:
                self.task_id = False

    def _task_domain(self):
        self.ensure_one()
        domain = []
        if self.generation_mode == "project" and self.project_id:
            domain.append(("project_id", "=", self.project_id.id))
        if self.scope_id and "scope_id" in self.env["project.task"]._fields:
            domain.append(("scope_id", "=", self.scope_id.id))
        return domain

    def _task_amount_domain(self):
        """SQL filter so Generate CPT does not ORM-load every task (worker timeout)."""
        Task = self.env["project.task"]
        domain = [("service_amount", ">", 0)]
        if "amount" in Task._fields:
            domain = ["|", ("service_amount", ">", 0), ("amount", ">", 0)]
        return domain

    def _get_selected_tasks(self):
        self.ensure_one()
        Task = self.env["project.task"].with_context(active_test=False)
        if self.generation_mode == "task":
            if not self.task_id:
                raise UserError(_("Select a task to generate CPT."))
            return self.task_id
        if self.generation_mode == "project":
            if not self.project_id:
                raise UserError(_("Select a project to generate CPT."))
        return Task.search(self._task_domain() + self._task_amount_domain())

    def action_generate_cpt(self):
        self.ensure_one()
        tasks = self._get_selected_tasks()
        if not tasks:
            total = self.env["project.task"].with_context(active_test=False).search_count(
                self._task_domain()
            )
            raise UserError(_(
                "No tasks with Cont. Amount found (%s task(s) in this selection).\n"
                "Set Cont. Amount on the task, then Generate CPT."
            ) % total)
        contract_model = self.env["erp.service.contract"]
        _created_count, _linked_existing_count, _touched_contracts, summary = contract_model._sync_contracts_from_tasks(
            tasks,
            match_existing=self.generation_mode != "task",
        )
        action = contract_model.action_open_contract_register()
        action["display_notification"] = {
            "title": _("Generate CPT"),
            "message": summary,
            "type": "success",
            "sticky": False,
        }
        return action
