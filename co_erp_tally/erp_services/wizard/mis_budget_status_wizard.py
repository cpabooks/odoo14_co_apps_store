# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class MisBudgetStatusWizard(models.TransientModel):
    _name = 'mis.budget.status.wizard'
    _description = 'Change Status on selected budget tasks'

    mis_id = fields.Many2one(
        'mis.budget',
        string='Budget',
        required=True,
        ondelete='cascade',
    )
    status = fields.Selection(
        selection=[
            ('Undefined', 'Undefined'),
            ('To Do', 'To Do'),
            ('In Progress', 'In Progress'),
            ('Done', 'Done'),
            ('Hold', 'Hold'),
            ('Cancelled', 'Cancelled'),
        ],
        string='Status',
        required=True,
    )
    task_count = fields.Integer(string='Tasks', readonly=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        mis_id = values.get('mis_id') or self.env.context.get('default_mis_id')
        if mis_id:
            budget = self.env['mis.budget'].browse(mis_id)
            tasks = budget._budget_selected_tasks()
            if 'task_count' in fields_list or not fields_list:
                values['task_count'] = len(tasks)
            stages = tasks.mapped('stage_id')
            if len(stages) == 1 and ('status' in fields_list or not fields_list):
                values['status'] = budget._budget_normalize_status_label(stages.name)
        return values

    def action_apply(self):
        self.ensure_one()
        budget = self.mis_id
        tasks = budget._budget_selected_tasks()
        if not tasks:
            raise UserError(_('Tick one or more task rows first.'))
        Project = self.env['project.project']
        if 'cpabooks_is_internal' in Project._fields:
            tasks = tasks.filtered(lambda t: not t.project_id.cpabooks_is_internal)
            if not tasks:
                raise UserError(_('Training/Meeting tasks on the CPABooks internal project cannot be changed.'))
        stage = budget._budget_resolve_status_stage(self.status)
        if not stage:
            raise UserError(_('Task stage "%s" was not found.') % self.status)
        status_key = {
            'Undefined': 'undefined',
            'To Do': 'todo',
            'In Progress': 'in_progress',
            'Done': 'done',
            'Hold': 'hold',
            'Cancelled': 'cancelled',
        }.get(self.status)
        write_ctx = dict(
            skip_erp_activity_stage_sync=True,
            skip_activity_task_status=True,
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_erp_tid_dedupe=True,
            cpa_skip_in_progress_rebuild=True,
        )
        if status_key and 'erp_task_status' in tasks._fields:
            tasks.with_context(**write_ctx).write({'erp_task_status': status_key})
        else:
            tasks.with_context(**write_ctx).write({'stage_id': stage.id})
        income, expense = budget._budget_selected_data_lines()
        budget._budget_clear_line_selection(income, expense)
        if (budget.budget_line_group_by or 'task') == 'status':
            budget.with_context(
                skip_income_freq_reorg=True,
            )._reorganize_budget_lines_by_group()
        budget._rebuild_in_progress_notebook_lines()
        page = budget._budget_open_page() or 'budget_in_progress'
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mis.budget',
            'res_id': budget.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': {
                'cpa_budget_open_page': page,
                'cpa_budget_force_open_page': page,
            },
        }

