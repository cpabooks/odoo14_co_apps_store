from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ForecastLineAllocation(models.Model):
    _name = 'forecast.line.allocation'
    _description = 'Financial Forecast Allocation'
    _order = 'income_line_id, expense_line_id, id'

    mis_id = fields.Many2one('mis.budget', string='Financial Forecast', required=True, ondelete='cascade')
    income_line_id = fields.Many2one(
        'forecast.line.income',
        string='Income Line',
        required=True,
        ondelete='cascade',
        domain="[('mis_id', '=', mis_id)]",
    )
    expense_line_id = fields.Many2one(
        'forecast.line.expense',
        string='Expense Line',
        required=True,
        ondelete='cascade',
        domain="[('mis_id', '=', mis_id)]",
    )
    amount = fields.Float('Allocated Amount', required=True, default=0.0)
    note = fields.Char('Notes')
    income_month_amount = fields.Float('Income Month Amount', related='income_line_id.income_cy', readonly=True)
    expense_month_amount = fields.Float('Expense Month Amount', related='expense_line_id.expense_cy', readonly=True)

    _sql_constraints = [
        (
            'forecast_line_allocation_unique_pair',
            'unique(mis_id, income_line_id, expense_line_id)',
            'Each income and expense combination can only be allocated once.'
        ),
    ]

    @api.constrains('mis_id', 'income_line_id', 'expense_line_id', 'amount')
    def _check_allocation_integrity(self):
        for rec in self:
            if rec.amount < 0:
                raise ValidationError(_('Allocated amount must be zero or greater.'))
            if rec.income_line_id.mis_id != rec.mis_id or rec.expense_line_id.mis_id != rec.mis_id:
                raise ValidationError(_('Income and expense lines must belong to the same financial forecast.'))

