# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class MisBudgetAssignWizard(models.TransientModel):
    _name = 'mis.budget.assign.wizard'
    _description = 'Change Assigned To on selected budget tasks'

    mis_id = fields.Many2one(
        'mis.budget',
        string='Budget',
        required=True,
        ondelete='cascade',
    )
    user_id = fields.Many2one(
        'res.users',
        string='Assigned To',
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
            users = tasks.mapped('user_id')
            if len(users) == 1 and ('user_id' in fields_list or not fields_list):
                values['user_id'] = users.id
        return values

    def action_apply(self):
        self.ensure_one()
        budget = self.mis_id
        tasks = budget._budget_selected_tasks()
        if not tasks:
            raise UserError(_('Tick one or more task rows first.'))
        tasks.write({'user_id': self.user_id.id})
        income, expense = budget._budget_selected_data_lines()
        budget._budget_clear_line_selection(income, expense)
        if (budget.budget_line_group_by or 'task') == 'assignee':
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

