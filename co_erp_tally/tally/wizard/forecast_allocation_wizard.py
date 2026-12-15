from odoo import api, fields, models


class ForecastAllocationWizard(models.TransientModel):
    _name = 'forecast.allocation.wizard'
    _description = 'Forecast Allocation Wizard'

    mis_id = fields.Many2one('mis.budget', string='MIS', required=True)
    source_type = fields.Selection([('income', 'Income'), ('expense', 'Expense')], required=True)
    income_line_id = fields.Many2one('forecast.line.income', string='Income Line')
    expense_line_id = fields.Many2one('forecast.line.expense', string='Expense Line')
    line_ids = fields.One2many('forecast.allocation.wizard.line', 'wizard_id', string='Allocation Lines')
    source_description = fields.Char('Selected Description', compute='_compute_source_summary')
    source_balance_label = fields.Char('Source Balance Label', compute='_compute_source_summary')
    source_balance_amount = fields.Float('Available / Pending', compute='_compute_source_summary', digits=(16, 0))

    @api.depends(
        'source_type',
        'income_line_id',
        'income_line_id.income_pending_amount',
        'expense_line_id',
        'expense_line_id.expense_pending_amount',
        'line_ids.allocated_amount',
    )
    def _compute_source_summary(self):
        for rec in self:
            if rec.source_type == 'income' and rec.income_line_id:
                rec.source_description = rec.income_line_id.line_name or rec.income_line_id.name or ''
                rec.source_balance_label = 'Available'
                rec.source_balance_amount = rec.income_line_id.income_pending_amount
            elif rec.source_type == 'expense' and rec.expense_line_id:
                rec.source_description = rec.expense_line_id.line_name or rec.expense_line_id.name or ''
                rec.source_balance_label = 'Pending'
                rec.source_balance_amount = rec.expense_line_id.expense_pending_amount
            else:
                rec.source_description = ''
                rec.source_balance_label = ''
                rec.source_balance_amount = 0.0

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        mis_id = values.get('mis_id') or self.env.context.get('default_mis_id')
        source_type = values.get('source_type') or self.env.context.get('default_source_type')
        income_line_id = values.get('income_line_id') or self.env.context.get('default_income_line_id')
        expense_line_id = values.get('expense_line_id') or self.env.context.get('default_expense_line_id')
        values.update({
            'mis_id': mis_id,
            'source_type': source_type,
            'income_line_id': income_line_id,
            'expense_line_id': expense_line_id,
            'line_ids': self._prepare_line_commands(mis_id, source_type, income_line_id, expense_line_id),
        })
        return values

    @api.model
    def _prepare_line_commands(self, mis_id, source_type, income_line_id=False, expense_line_id=False):
        lines = []
        mis = self.env['mis.budget'].browse(mis_id)
        income_line = self.env['forecast.line.income'].browse(income_line_id)
        expense_line = self.env['forecast.line.expense'].browse(expense_line_id)
        if source_type == 'income' and income_line:
            existing = {
                allocation.expense_line_id.id: allocation
                for allocation in mis.allocation_line_ids.filtered(
                    lambda allocation: allocation.income_line_id == income_line
                )
            }
            available_expenses = mis.forecast_line_expense.filtered(
                lambda line: abs(line.expense_pending_amount) > 0.0001 or line.id in existing
            )
            for expense_line in available_expenses:
                allocation = existing.get(expense_line.id)
                base_balance = expense_line.expense_pending_amount + (allocation.amount if allocation else 0.0)
                lines.append((0, 0, {
                    'income_line_id': income_line.id,
                    'expense_line_id': expense_line.id,
                    'target_balance_amount': expense_line.expense_pending_amount,
                    'base_target_pending_amount': base_balance,
                    'previous_allocated_amount': allocation.amount if allocation else 0.0,
                    'allocated_amount': allocation.amount if allocation else 0.0,
                    'target_pending_amount': expense_line.expense_pending_amount,
                    'note': allocation.note if allocation else False,
                    'allocation_id': allocation.id if allocation else False,
                }))
        elif source_type == 'expense' and expense_line:
            existing = {
                allocation.income_line_id.id: allocation
                for allocation in mis.allocation_line_ids.filtered(
                    lambda allocation: allocation.expense_line_id == expense_line
                )
            }
            available_incomes = mis.forecast_line.filtered(
                lambda line: abs(line.income_pending_amount) > 0.0001 or line.id in existing
            )
            for income_line in available_incomes:
                allocation = existing.get(income_line.id)
                base_balance = income_line.income_pending_amount + (allocation.amount if allocation else 0.0)
                lines.append((0, 0, {
                    'income_line_id': income_line.id,
                    'expense_line_id': expense_line.id,
                    'target_balance_amount': income_line.income_pending_amount,
                    'base_target_pending_amount': base_balance,
                    'previous_allocated_amount': allocation.amount if allocation else 0.0,
                    'allocated_amount': allocation.amount if allocation else 0.0,
                    'target_pending_amount': income_line.income_pending_amount,
                    'note': allocation.note if allocation else False,
                    'allocation_id': allocation.id if allocation else False,
                }))
        return lines

    def action_save_allocations(self):
        self.ensure_one()
        self.line_ids.flush()
        allocation_model = self.env['forecast.line.allocation']
        for line in self.line_ids:
            if not line.income_line_id or not line.expense_line_id:
                continue
            existing_allocation = line.allocation_id or allocation_model.search([
                ('mis_id', '=', self.mis_id.id),
                ('income_line_id', '=', line.income_line_id.id),
                ('expense_line_id', '=', line.expense_line_id.id),
            ], limit=1)
            if existing_allocation and abs(line.allocated_amount) <= 0.0001:
                existing_allocation.unlink()
                continue
            if existing_allocation:
                existing_allocation.write({
                    'amount': line.allocated_amount,
                    'note': line.note or False,
                })
                continue
            if abs(line.allocated_amount) <= 0.0001:
                continue
            allocation_model.create({
                'mis_id': self.mis_id.id,
                'income_line_id': line.income_line_id.id,
                'expense_line_id': line.expense_line_id.id,
                'amount': line.allocated_amount,
                'note': line.note or False,
            })
        self.mis_id.invalidate_cache()
        self.mis_id.forecast_line.invalidate_cache()
        self.mis_id.forecast_line_expense.invalidate_cache()
        self.mis_id.allocation_line_ids.invalidate_cache()
        return {'type': 'ir.actions.act_window_close'}


class ForecastAllocationWizardLine(models.TransientModel):
    _name = 'forecast.allocation.wizard.line'
    _description = 'Forecast Allocation Wizard Line'

    wizard_id = fields.Many2one('forecast.allocation.wizard', required=True, ondelete='cascade')
    allocation_id = fields.Many2one('forecast.line.allocation', string='Existing Allocation')
    income_line_id = fields.Many2one('forecast.line.income', string='Income Line')
    expense_line_id = fields.Many2one('forecast.line.expense', string='Expense Line')
    target_balance_amount = fields.Float('Available / Pending', readonly=True, digits=(16, 0))
    base_target_pending_amount = fields.Float('Base Pending', digits=(16, 0))
    previous_allocated_amount = fields.Float('Previous Allocate', digits=(16, 0))
    target_pending_amount = fields.Float('Pending', readonly=True, digits=(16, 0))
    allocated_amount = fields.Float('Allocate', digits=(16, 0))
    note = fields.Char('Note')
    income_description = fields.Char('Income Description', compute='_compute_labels')
    expense_description = fields.Char('Expense Description', compute='_compute_labels')
    target_description = fields.Char('Counterparty Description', compute='_compute_labels')

    @api.depends(
        'wizard_id.source_type',
        'income_line_id.line_name',
        'income_line_id.name',
        'expense_line_id.line_name',
        'expense_line_id.name',
    )
    def _compute_labels(self):
        for rec in self:
            rec.income_description = rec.income_line_id.line_name or rec.income_line_id.name or ''
            rec.expense_description = rec.expense_line_id.line_name or rec.expense_line_id.name or ''
            rec.target_description = rec.expense_description if rec.wizard_id.source_type == 'income' else rec.income_description

    @api.onchange('allocated_amount')
    def _onchange_allocated_amount(self):
        for rec in self:
            previous_amount = rec.previous_allocated_amount or 0.0
            max_amount = rec.base_target_pending_amount or 0.0
            new_amount = rec.allocated_amount or 0.0
            if new_amount < 0.0:
                new_amount = 0.0
            if max_amount >= 0.0 and new_amount > max_amount:
                new_amount = max_amount
            rec.allocated_amount = new_amount
            rec.target_pending_amount = (rec.base_target_pending_amount or 0.0) - new_amount

    def _sync_allocation_record(self):
        allocation_model = self.env['forecast.line.allocation']
        for rec in self:
            if not rec.wizard_id or not rec.wizard_id.mis_id or not rec.income_line_id or not rec.expense_line_id:
                continue
            existing_allocation = rec.allocation_id or allocation_model.search([
                ('mis_id', '=', rec.wizard_id.mis_id.id),
                ('income_line_id', '=', rec.income_line_id.id),
                ('expense_line_id', '=', rec.expense_line_id.id),
            ], limit=1)
            if abs(rec.allocated_amount or 0.0) <= 0.0001:
                if existing_allocation:
                    existing_allocation.unlink()
                rec.allocation_id = False
                continue
            vals = {
                'mis_id': rec.wizard_id.mis_id.id,
                'income_line_id': rec.income_line_id.id,
                'expense_line_id': rec.expense_line_id.id,
                'amount': rec.allocated_amount or 0.0,
                'note': rec.note or False,
            }
            if existing_allocation:
                existing_allocation.write(vals)
                rec.allocation_id = existing_allocation
            else:
                rec.allocation_id = allocation_model.create(vals)

    @api.model
    def create(self, vals):
        record = super().create(vals)
        if 'allocated_amount' in vals or 'note' in vals:
            record._sync_allocation_record()
        return record

    def write(self, vals):
        result = super().write(vals)
        if 'allocated_amount' in vals or 'note' in vals:
            self._sync_allocation_record()
        return result
