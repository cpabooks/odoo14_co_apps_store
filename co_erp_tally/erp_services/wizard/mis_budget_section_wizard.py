# -*- coding: utf-8 -*-
from odoo import api, fields, models, _

# Keep in sync with mis_budget.DEFAULT_*_SECTIONS
DEFAULT_INCOME_SECTIONS = [
    'GT Monthly Retainers',
    'GT Stagger 1Q',
    'GT Stagger 2Q',
    'GT Stagger 3Q',
    'GT ERP AMC',
    'GT LEADS',
    'GT Varitation Taxes Services',
    'GT ERP Sales / Data Migration',
    'GT Quick Add (New Jobs)',
    'GT LOANS / REFUNDS',
]
DEFAULT_EXPENSE_SECTIONS = [
    'GT Family Expenses',
    'GT Abu Dhabi Expenses',
    'GT Auralee Expenses',
    'GT Sajid Expenses',
    'GT Visa / Insurance Expense',
    'GT Vaction Expenses',
    'GT Vehicle Expenses',
    'GT Server Expenses',
    'GT CARD PAY',
    'GT Salaries',
    'GT House Rent & Utilities',
    'GT Backlog Payments',
    'GT Loan and Interest Payments',
]


class MisBudgetSectionWizard(models.TransientModel):
    _name = 'mis.budget.section.wizard'
    _description = 'Select Budget Sections to Load'

    mis_id = fields.Many2one('mis.budget', string='Budget', required=True, ondelete='cascade')
    # Two One2many on same inverse + domain = Income / Expense divisions in the form.
    income_line_ids = fields.One2many(
        'mis.budget.section.wizard.line',
        'wizard_id',
        string='Income Sections',
        domain=[('section_kind', '=', 'income')],
        context={'default_section_kind': 'income'},
    )
    expense_line_ids = fields.One2many(
        'mis.budget.section.wizard.line',
        'wizard_id',
        string='Expense Sections',
        domain=[('section_kind', '=', 'expense')],
        context={'default_section_kind': 'expense'},
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        mis_id = values.get('mis_id') or self.env.context.get('default_mis_id')
        if mis_id:
            income_cmds, expense_cmds = self._prepare_line_commands(mis_id)
            if 'income_line_ids' in fields_list or not fields_list:
                values['income_line_ids'] = income_cmds
            if 'expense_line_ids' in fields_list or not fields_list:
                values['expense_line_ids'] = expense_cmds
        return values

    @api.model
    def _prepare_line_commands(self, mis_id):
        budget = self.env['mis.budget'].browse(mis_id)
        existing_income = {
            budget._section_name_key(line.name or line.line_name)
            for line in budget.income_budget_line_ids
            if line.display_type == 'line_section'
        }
        existing_expense = {
            budget._section_name_key(line.name or line.line_name)
            for line in budget.expense_budget_line_ids
            if line.display_type == 'line_section'
        }
        income_cmds = []
        expense_cmds = []
        seq = 10
        for name in DEFAULT_INCOME_SECTIONS:
            key = budget._section_name_key(name)
            already = key in existing_income
            income_cmds.append((0, 0, {
                'sequence': seq,
                'section_kind': 'income',
                'name': name,
                'selected': not already,
                'already_loaded': already,
            }))
            seq += 10
        for name in DEFAULT_EXPENSE_SECTIONS:
            key = budget._section_name_key(name)
            already = key in existing_expense
            expense_cmds.append((0, 0, {
                'sequence': seq,
                'section_kind': 'expense',
                'name': name,
                'selected': not already,
                'already_loaded': already,
            }))
            seq += 10
        return income_cmds, expense_cmds

    def _all_lines(self):
        self.ensure_one()
        return self.income_line_ids | self.expense_line_ids

    def action_select_all_income(self):
        self.ensure_one()
        self.income_line_ids.filtered(lambda l: not l.already_loaded).write({'selected': True})
        return self._reopen()

    def action_select_none_income(self):
        self.ensure_one()
        self.income_line_ids.write({'selected': False})
        return self._reopen()

    def action_select_all_expense(self):
        self.ensure_one()
        self.expense_line_ids.filtered(lambda l: not l.already_loaded).write({'selected': True})
        return self._reopen()

    def action_select_none_expense(self):
        self.ensure_one()
        self.expense_line_ids.write({'selected': False})
        return self._reopen()

    def _reopen(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mis.budget.section.wizard',
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
            'context': dict(self.env.context),
        }

    def action_load_sections(self):
        self.ensure_one()
        budget = self.mis_id
        Income = self.env['income.mis.budget.line'].with_context(skip_section_refresh=True)
        Expense = self.env['expense.mis.budget.line'].with_context(skip_section_refresh=True)

        existing_income = {
            budget._section_name_key(line.name or line.line_name)
            for line in budget.income_budget_line_ids
            if line.display_type == 'line_section'
        }
        existing_expense = {
            budget._section_name_key(line.name or line.line_name)
            for line in budget.expense_budget_line_ids
            if line.display_type == 'line_section'
        }

        income_seq = max(budget.income_budget_line_ids.mapped('sequence') or [0]) + 10
        expense_seq = max(budget.expense_budget_line_ids.mapped('sequence') or [0]) + 10

        for line in self._all_lines().filtered(lambda l: l.selected and not l.already_loaded):
            name = (line.name or '').strip()
            if not name:
                continue
            key = budget._section_name_key(name)
            if line.section_kind == 'income':
                if key in existing_income:
                    continue
                Income.create({
                    'mis_id': budget.id,
                    'sequence': income_seq,
                    'display_type': 'line_section',
                    'name': name,
                    'line_name': name,
                })
                existing_income.add(key)
                income_seq += 10
            else:
                if key in existing_expense:
                    continue
                Expense.create({
                    'mis_id': budget.id,
                    'sequence': expense_seq,
                    'display_type': 'line_section',
                    'name': name,
                    'line_name': name,
                })
                existing_expense.add(key)
                expense_seq += 10

        budget.income_budget_line_ids._refresh_section_lines()
        budget.expense_budget_line_ids._refresh_section_lines()
        return {'type': 'ir.actions.act_window_close'}


class MisBudgetSectionWizardLine(models.TransientModel):
    _name = 'mis.budget.section.wizard.line'
    _description = 'Budget Section Wizard Line'
    _order = 'sequence, id'

    wizard_id = fields.Many2one('mis.budget.section.wizard', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    section_kind = fields.Selection(
        [('income', 'Income'), ('expense', 'Expense')],
        string='Type',
        required=True,
    )
    name = fields.Char(string='Section', required=True)
    selected = fields.Boolean(string='Load', default=True)
    already_loaded = fields.Boolean(string='Already on Budget', readonly=True)

