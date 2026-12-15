# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceCorrectScopeMixin(models.AbstractModel):
    _name = "erp.service.correct.scope.mixin"
    _description = "Task / project scope correction helpers for registers"

    scope_task_current_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Current Scope (Task)",
        compute="_compute_scope_correction_fields",
    )
    correct_scope_task_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Correct Scope for Task",
        compute="_compute_scope_correction_fields",
        inverse="_inverse_correct_scope_task_id",
        readonly=False,
    )
    scope_project_current_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Current Scope (Project)",
        compute="_compute_scope_correction_fields",
    )
    correct_scope_project_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Correct Scope for Project",
        compute="_compute_scope_correction_fields",
        inverse="_inverse_correct_scope_project_id",
        readonly=False,
    )
    scope_correction_task_name = fields.Char(
        string="Linked Task",
        compute="_compute_scope_correction_fields",
    )
    scope_correction_project_name = fields.Char(
        string="Linked Project",
        compute="_compute_scope_correction_fields",
    )

    @api.model
    def _scope_catalog(self):
        scopes = self.env["erp.service.contract.scope"].search([])
        return sorted(scopes, key=lambda scope: len(scope.name or ""), reverse=True)

    @api.model
    def infer_scope_from_text(self, text):
        haystack = (text or "").lower()
        if not haystack:
            return self.env["erp.service.contract.scope"]
        for scope in self._scope_catalog():
            needle = (scope.name or "").strip().lower()
            if needle and needle in haystack:
                return scope
        return self.env["erp.service.contract.scope"]

    @api.model
    def _task_scope(self, task):
        if not task:
            return self.env["erp.service.contract.scope"]
        if task.contract_scope_id:
            return task.contract_scope_id
        if "cpabooks_shell_scope_id" in task._fields and task.cpabooks_shell_scope_id:
            return task.cpabooks_shell_scope_id
        return self.env["erp.service.contract.scope"]

    @api.model
    def _project_scope(self, project):
        if not project:
            return self.env["erp.service.contract.scope"]
        if project.service_contract_id and project.service_contract_id.contract_scope_id:
            return project.service_contract_id.contract_scope_id
        if "cpabooks_shell_scope_id" in project._fields and project.cpabooks_shell_scope_id:
            return project.cpabooks_shell_scope_id
        if project.crm_lead_id and "erp_service_scope_id" in project.crm_lead_id._fields:
            lead_scope = project.crm_lead_id.erp_service_scope_id
            if lead_scope:
                return lead_scope
        return self.env["erp.service.contract.scope"]

    def _scope_correction_task(self):
        self.ensure_one()
        return self.env["project.task"]

    def _scope_correction_project(self):
        self.ensure_one()
        return self.env["project.project"]

    @api.depends()
    def _compute_scope_correction_fields(self):
        for record in self:
            task = record._scope_correction_task()
            project = record._scope_correction_project()
            record.scope_correction_task_name = task.display_name if task else False
            record.scope_correction_project_name = project.display_name if project else False
            record.scope_task_current_id = record._task_scope(task)
            record.scope_project_current_id = record._project_scope(project)
            suggested_task = record.infer_scope_from_text(task.display_name if task else False)
            if not suggested_task and "contract_scope_id" in record._fields and record.contract_scope_id:
                suggested_task = record.contract_scope_id
            parent_contract = record
            if record._name == "erp.service.contract.line" and record.contract_id:
                parent_contract = record.contract_id
            elif record._name == "erp.service.spt.line" and record.spt_id:
                parent_contract = record.spt_id
            if (
                not suggested_task
                and parent_contract
                and "contract_scope_id" in parent_contract._fields
                and parent_contract.contract_scope_id
            ):
                suggested_task = parent_contract.contract_scope_id
            if (
                not suggested_task
                and record._name == "erp.service.spt.line"
                and record.spt_id
                and record.spt_id.expense_type_id
            ):
                suggested_task = record.infer_scope_from_text(record.spt_id.expense_type_id.name)
            record.correct_scope_task_id = suggested_task or record.scope_task_current_id
            suggested_project = record.infer_scope_from_text(project.display_name if project else False)
            if not suggested_project and "contract_scope_id" in record._fields and record.contract_scope_id:
                suggested_project = record.contract_scope_id
            if (
                not suggested_project
                and parent_contract
                and "contract_scope_id" in parent_contract._fields
                and parent_contract.contract_scope_id
            ):
                suggested_project = parent_contract.contract_scope_id
            record.correct_scope_project_id = suggested_project or record.scope_project_current_id

    def _inverse_correct_scope_task_id(self):
        return True

    def _inverse_correct_scope_project_id(self):
        return True

    def _scope_tasks_to_update(self, scope):
        self.ensure_one()
        task = self._scope_correction_task()
        if not task or not scope:
            return self.env["project.task"]
        return task

    def _scope_projects_to_update(self, scope):
        self.ensure_one()
        project = self._scope_correction_project()
        if not project or not scope:
            return self.env["project.project"]
        return project

    def action_apply_correct_scope_task(self):
        updated = 0
        for record in self:
            scope = record.correct_scope_task_id
            if not scope:
                raise UserError(_("Select a correct scope for the task first."))
            task = record._scope_correction_task()
            if not task:
                raise UserError(_("No linked task found on this record."))
            task.write({"contract_scope_id": scope.id})
            updated += 1
        return record._scope_correction_notification(_("Task scope updated."), updated)

    def action_apply_correct_scope_project(self):
        updated = 0
        for record in self:
            scope = record.correct_scope_project_id
            if not scope:
                raise UserError(_("Select a correct scope for the project first."))
            project = record._scope_correction_project()
            if not project:
                raise UserError(_("No linked project found on this record."))
            if project.service_contract_id:
                project.service_contract_id.write({"contract_scope_id": scope.id})
            if record._name == "erp.service.contract" and record.source_project_id == project:
                record.write({"contract_scope_id": scope.id})
            tasks = project.task_ids.filtered(lambda t: t.active)
            if tasks:
                tasks.write({"contract_scope_id": scope.id})
            updated += 1
        return record._scope_correction_notification(_("Project scope updated."), updated)

    def action_open_backlog_correct_scope(self):
        self.ensure_one()
        ctx = {
            "default_show_mode": "mismatches",
        }
        if self._name == "erp.service.contract" and self.contract_scope_id:
            ctx["default_filter_current_scope_id"] = self.contract_scope_id.id
        elif self.scope_task_current_id:
            ctx["default_filter_current_scope_id"] = self.scope_task_current_id.id
        if self._name == "erp.service.contract":
            ctx["default_correct_scope_for"] = "all_cpt_register"
        elif self._name == "erp.service.contract.line":
            ctx["default_correct_scope_for"] = "cpt_cont_order"
        else:
            ctx["default_correct_scope_for"] = "all_tasks"
        task = self._scope_correction_task()
        project = self._scope_correction_project()
        if task:
            ctx["default_scope_register_task_id"] = task.id
        if project:
            ctx["default_scope_register_project_id"] = project.id
        return {
            "type": "ir.actions.act_window",
            "name": _("Backlog - Correct Scope"),
            "res_model": "erp.service.backlog.correct.scope.wizard",
            "view_mode": "form",
            "target": "new",
            "context": ctx,
        }

    def _scope_correction_notification(self, message, count):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Scope Correction"),
                "message": "%s (%s)" % (message, count),
                "type": "success",
                "sticky": False,
            },
        }


class ErpServiceContractCorrectScope(models.Model):
    _name = "erp.service.contract"
    _inherit = ["erp.service.contract", "erp.service.correct.scope.mixin"]

    def _scope_correction_task(self):
        self.ensure_one()
        return self.primary_task_id or self.all_task_ids[:1]

    def _scope_correction_project(self):
        self.ensure_one()
        return self.source_project_id or self.primary_project_id or self.all_project_ids[:1]


class ErpServiceContractLineCorrectScope(models.Model):
    _name = "erp.service.contract.line"
    _inherit = ["erp.service.contract.line", "erp.service.correct.scope.mixin"]

    def _scope_correction_task(self):
        self.ensure_one()
        contract = self.contract_id
        if not contract:
            return self.env["project.task"]
        return contract.primary_task_id or contract.all_task_ids[:1]

    def _scope_correction_project(self):
        self.ensure_one()
        if self.project_id:
            return self.project_id
        contract = self.contract_id
        if not contract:
            return self.env["project.project"]
        return contract.source_project_id or contract.primary_project_id
