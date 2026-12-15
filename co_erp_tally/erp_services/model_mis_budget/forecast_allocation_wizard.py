from odoo import api, fields, models


class ForecastAllocationWizard(models.TransientModel):
    _name = 'forecast.allocation.wizard'
    _description = 'Forecast Allocation Wizard'

    mis_id = fields.Many2one('mis.budget', string='MIS', required=True)
    source_type = fields.Selection([('income', 'Income'), ('expense', 'Expense')], required=True)
    income_line_id = fields.Many2one('forecast.line.income', string='Income Line')
    expense_line_id = fields.Many2one('forecast.line.expense', string='Expense Line')
    line_ids = fields.One2many('forecast.allocation.wizard.line', 'wizard_id', string='Allocation Lines')
    source_description = fields.Char('Selected Description', readonly=True)
    source_balance_label = fields.Char('Balance Label', readonly=True)
    source_original_amount = fields.Float('Original Amount', readonly=True, digits=(16, 0))
    source_allocated_amount = fields.Float('Allocated Amount', readonly=True, digits=(16, 0))
    source_remaining_amount = fields.Float('Available / Pending', readonly=True, digits=(16, 0))

    @api.model
    def _get_source_line(self, source_type, income_line_id=False, expense_line_id=False):
        if source_type == 'income' and income_line_id:
            return self.env['forecast.line.income'].browse(income_line_id)
        if source_type == 'expense' and expense_line_id:
            return self.env['forecast.line.expense'].browse(expense_line_id)
        return False

    @api.model
    def _get_existing_allocations(self, mis, source_type, income_line=False, expense_line=False):
        if source_type == 'income' and income_line:
            return mis.allocation_line_ids.filtered(lambda rec: rec.income_line_id == income_line)
        if source_type == 'expense' and expense_line:
            return mis.allocation_line_ids.filtered(lambda rec: rec.expense_line_id == expense_line)
        return self.env['forecast.line.allocation']

    @api.model
    def _build_source_summary(self, source_type, income_line=False, expense_line=False):
        if source_type == 'income' and income_line:
            original_amount = income_line.income_net_bln
            allocated_amount = income_line.income_allocated_amount
            return {
                'source_description': income_line.line_name or income_line.name or '',
                'source_balance_label': 'Available',
                'source_original_amount': original_amount,
                'source_allocated_amount': allocated_amount,
                'source_remaining_amount': max(original_amount - allocated_amount, 0.0),
            }
        if source_type == 'expense' and expense_line:
            original_amount = expense_line.expense_net_bln
            allocated_amount = expense_line.expense_allocated_amount
            return {
                'source_description': expense_line.line_name or expense_line.name or '',
                'source_balance_label': 'Pending',
                'source_original_amount': original_amount,
                'source_allocated_amount': allocated_amount,
                'source_remaining_amount': max(original_amount - allocated_amount, 0.0),
            }
        return {
            'source_description': '',
            'source_balance_label': '',
            'source_original_amount': 0.0,
            'source_allocated_amount': 0.0,
            'source_remaining_amount': 0.0,
        }

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        mis_id = values.get('mis_id') or self.env.context.get('default_mis_id')
        source_type = values.get('source_type') or self.env.context.get('default_source_type')
        income_line_id = values.get('income_line_id') or self.env.context.get('default_income_line_id')
        expense_line_id = values.get('expense_line_id') or self.env.context.get('default_expense_line_id')
        income_line = self.env['forecast.line.income'].browse(income_line_id)
        expense_line = self.env['forecast.line.expense'].browse(expense_line_id)
        values.update({
            'mis_id': mis_id,
            'source_type': source_type,
            'income_line_id': income_line_id,
            'expense_line_id': expense_line_id,
            'line_ids': self._prepare_allocated_line_commands(mis_id, source_type, income_line_id, expense_line_id),
        })
        values.update(self._build_source_summary(source_type, income_line, expense_line))
        return values

    @api.model
    def _prepare_allocated_line_commands(self, mis_id, source_type, income_line_id=False, expense_line_id=False):
        mis = self.env['mis.budget'].browse(mis_id)
        income_line = self.env['forecast.line.income'].browse(income_line_id)
        expense_line = self.env['forecast.line.expense'].browse(expense_line_id)
        commands = []
        allocations = self._get_existing_allocations(mis, source_type, income_line, expense_line)
        allocation_map = {
            (allocation.income_line_id.id, allocation.expense_line_id.id): allocation
            for allocation in allocations
        }
        if source_type == 'income' and income_line:
            candidate_lines = mis.forecast_line_expense.filtered(lambda line: not line.display_type)
            for counterparty in candidate_lines.sorted('sequence'):
                allocation = allocation_map.get((income_line.id, counterparty.id))
                original_amount = counterparty.expense_net_bln
                amount = allocation.amount if allocation else 0.0
                commands.append((0, 0, {
                    'allocation_id': allocation.id if allocation else False,
                    'income_line_id': income_line.id,
                    'expense_line_id': counterparty.id,
                    'target_original_amount': original_amount,
                    'allocated_amount': amount,
                    'target_pending_amount': original_amount - amount,
                    'note': allocation.note if allocation else False,
                }))
        elif source_type == 'expense' and expense_line:
            candidate_lines = mis.forecast_line.filtered(lambda line: not line.display_type)
            for counterparty in candidate_lines.sorted('sequence'):
                allocation = allocation_map.get((counterparty.id, expense_line.id))
                original_amount = counterparty.income_net_bln
                amount = allocation.amount if allocation else 0.0
                commands.append((0, 0, {
                    'allocation_id': allocation.id if allocation else False,
                    'income_line_id': counterparty.id,
                    'expense_line_id': expense_line.id,
                    'target_original_amount': original_amount,
                    'allocated_amount': amount,
                    'target_pending_amount': original_amount - amount,
                    'note': allocation.note if allocation else False,
                }))
        return commands

    def action_open_add_allocation_line(self):
        self.ensure_one()
        return {
            'name': 'Add Allocation Lines',
            'type': 'ir.actions.act_window',
            'res_model': 'forecast.allocation.add.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_parent_wizard_id': self.id,
                'default_mis_id': self.mis_id.id,
                'default_source_type': self.source_type,
                'default_income_line_id': self.income_line_id.id,
                'default_expense_line_id': self.expense_line_id.id,
            },
        }

    def _save_current_allocations(self):
        self.ensure_one()
        allocation_model = self.env['forecast.line.allocation']
        existing_allocations = self._get_existing_allocations(
            self.mis_id, self.source_type, self.income_line_id, self.expense_line_id
        )
        existing_allocations.unlink()

        line_map = {}
        for line in self.line_ids:
            if not line.income_line_id or not line.expense_line_id:
                continue
            key = (line.income_line_id.id, line.expense_line_id.id)
            line_map[key] = line

        for (_income_id, _expense_id), line in line_map.items():
            allocation_model.create({
                'mis_id': self.mis_id.id,
                'income_line_id': line.income_line_id.id,
                'expense_line_id': line.expense_line_id.id,
                'amount': line.allocated_amount or 0.0,
                'note': line.note or False,
            })

    def action_save_allocations(self):
        self.ensure_one()
        self._save_current_allocations()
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
    target_original_amount = fields.Float('Original Amount', readonly=True, digits=(16, 0))
    target_pending_amount = fields.Float('Net Pending', readonly=True, digits=(16, 0))
    allocated_amount = fields.Float('Allocation', digits=(16, 0))
    note = fields.Char('Note')
    target_description = fields.Char('Counterparty Description', compute='_compute_target_description')

    @api.depends(
        'wizard_id.source_type',
        'income_line_id.line_name',
        'income_line_id.name',
        'expense_line_id.line_name',
        'expense_line_id.name',
    )
    def _compute_target_description(self):
        for rec in self:
            if rec.wizard_id.source_type == 'income':
                rec.target_description = rec.expense_line_id.line_name or rec.expense_line_id.name or ''
            else:
                rec.target_description = rec.income_line_id.line_name or rec.income_line_id.name or ''

    @api.onchange('allocated_amount')
    def _onchange_allocated_amount(self):
        for rec in self:
            amount = rec.allocated_amount or 0.0
            rec.allocated_amount = amount
            rec.target_pending_amount = rec.target_original_amount - amount

    def _sync_allocation_record(self):
        allocation_model = self.env['forecast.line.allocation']
        for rec in self:
            if not rec.wizard_id or not rec.wizard_id.mis_id or not rec.income_line_id or not rec.expense_line_id:
                continue
            amount = rec.allocated_amount or 0.0
            rec.allocated_amount = amount
            rec.target_pending_amount = rec.target_original_amount - amount
            existing_allocation = rec.allocation_id or allocation_model.search([
                ('mis_id', '=', rec.wizard_id.mis_id.id),
                ('income_line_id', '=', rec.income_line_id.id),
                ('expense_line_id', '=', rec.expense_line_id.id),
            ], limit=1)
            vals = {
                'mis_id': rec.wizard_id.mis_id.id,
                'income_line_id': rec.income_line_id.id,
                'expense_line_id': rec.expense_line_id.id,
                'amount': amount,
                'note': rec.note or False,
            }
            if existing_allocation:
                existing_allocation.write(vals)
                rec.allocation_id = existing_allocation
            else:
                rec.allocation_id = allocation_model.create(vals)


class ForecastAllocationAddWizard(models.TransientModel):
    _name = 'forecast.allocation.add.wizard'
    _description = 'Forecast Allocation Add Wizard'

    parent_wizard_id = fields.Many2one('forecast.allocation.wizard', required=True, ondelete='cascade')
    mis_id = fields.Many2one('mis.budget', string='MIS', required=True)
    source_type = fields.Selection([('income', 'Income'), ('expense', 'Expense')], required=True)
    income_line_id = fields.Many2one('forecast.line.income', string='Income Line')
    expense_line_id = fields.Many2one('forecast.line.expense', string='Expense Line')
    line_ids = fields.One2many('forecast.allocation.add.wizard.line', 'wizard_id', string='Available Lines')

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        parent_wizard_id = values.get('parent_wizard_id') or self.env.context.get('default_parent_wizard_id')
        mis_id = values.get('mis_id') or self.env.context.get('default_mis_id')
        source_type = values.get('source_type') or self.env.context.get('default_source_type')
        income_line_id = values.get('income_line_id') or self.env.context.get('default_income_line_id')
        expense_line_id = values.get('expense_line_id') or self.env.context.get('default_expense_line_id')
        values.update({
            'parent_wizard_id': parent_wizard_id,
            'mis_id': mis_id,
            'source_type': source_type,
            'income_line_id': income_line_id,
            'expense_line_id': expense_line_id,
            'line_ids': self._prepare_available_line_commands(mis_id, source_type, income_line_id, expense_line_id),
        })
        return values

    @api.model
    def _prepare_available_line_commands(self, mis_id, source_type, income_line_id=False, expense_line_id=False):
        mis = self.env['mis.budget'].browse(mis_id)
        income_line = self.env['forecast.line.income'].browse(income_line_id)
        expense_line = self.env['forecast.line.expense'].browse(expense_line_id)
        existing_allocations = self.env['forecast.allocation.wizard']._get_existing_allocations(
            mis, source_type, income_line, expense_line
        )
        existing_counterparty_ids = existing_allocations.mapped('expense_line_id').ids if source_type == 'income' else existing_allocations.mapped('income_line_id').ids
        commands = []
        if source_type == 'income':
            candidate_lines = mis.forecast_line_expense.filtered(
                lambda line: not line.display_type and line.id not in existing_counterparty_ids
            )
            for line in candidate_lines.sorted('sequence'):
                commands.append((0, 0, {
                    'income_line_id': income_line.id,
                    'expense_line_id': line.id,
                    'target_original_amount': line.expense_net_bln,
                    'target_pending_amount': line.expense_net_bln,
                }))
        else:
            candidate_lines = mis.forecast_line.filtered(
                lambda line: not line.display_type and line.id not in existing_counterparty_ids
            )
            for line in candidate_lines.sorted('sequence'):
                commands.append((0, 0, {
                    'income_line_id': line.id,
                    'expense_line_id': expense_line.id,
                    'target_original_amount': line.income_net_bln,
                    'target_pending_amount': line.income_net_bln,
                }))
        return commands

    def action_add_selected_lines(self):
        self.ensure_one()
        commands = []
        for line in self.line_ids:
            commands.append((0, 0, {
                'income_line_id': line.income_line_id.id,
                'expense_line_id': line.expense_line_id.id,
                'target_original_amount': line.target_original_amount,
                'allocated_amount': line.allocated_amount,
                'target_pending_amount': line.target_original_amount - (line.allocated_amount or 0.0),
                'note': line.note or False,
            }))
        if commands:
            self.parent_wizard_id.write({'line_ids': commands})
            self.parent_wizard_id._save_current_allocations()
            summary = self.env['forecast.allocation.wizard']._build_source_summary(
                self.source_type,
                self.parent_wizard_id.income_line_id,
                self.parent_wizard_id.expense_line_id,
            )
            allocated_total = sum(self.parent_wizard_id.line_ids.mapped('allocated_amount'))
            summary['source_allocated_amount'] = allocated_total
            summary['source_remaining_amount'] = max(summary['source_original_amount'] - allocated_total, 0.0)
            self.parent_wizard_id.write(summary)
        return {
            'name': 'Allocate Forecast',
            'type': 'ir.actions.act_window',
            'res_model': 'forecast.allocation.wizard',
            'res_id': self.parent_wizard_id.id,
            'view_mode': 'form',
            'target': 'new',
        }


class ForecastAllocationAddWizardLine(models.TransientModel):
    _name = 'forecast.allocation.add.wizard.line'
    _description = 'Forecast Allocation Add Wizard Line'

    wizard_id = fields.Many2one('forecast.allocation.add.wizard', required=True, ondelete='cascade')
    income_line_id = fields.Many2one('forecast.line.income', string='Income Line')
    expense_line_id = fields.Many2one('forecast.line.expense', string='Expense Line')
    target_original_amount = fields.Float('Original Amount', readonly=True, digits=(16, 0))
    target_pending_amount = fields.Float('Net Pending', readonly=True, digits=(16, 0))
    allocated_amount = fields.Float('Allocation', digits=(16, 0))
    note = fields.Char('Note')
    target_description = fields.Char('Counterparty Description', compute='_compute_target_description')

    @api.depends(
        'wizard_id.source_type',
        'income_line_id.line_name',
        'income_line_id.name',
        'expense_line_id.line_name',
        'expense_line_id.name',
    )
    def _compute_target_description(self):
        for rec in self:
            if rec.wizard_id.source_type == 'income':
                rec.target_description = rec.expense_line_id.line_name or rec.expense_line_id.name or ''
            else:
                rec.target_description = rec.income_line_id.line_name or rec.income_line_id.name or ''

    @api.onchange('allocated_amount')
    def _onchange_allocated_amount(self):
        for rec in self:
            amount = rec.allocated_amount or 0.0
            rec.allocated_amount = amount
            rec.target_pending_amount = rec.target_original_amount - amount

