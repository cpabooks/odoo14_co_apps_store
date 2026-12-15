from odoo import api, fields, models


class ProjectTaskContractualDashboard(models.Model):
    _inherit = 'project.task'

    period = fields.Selection(selection_add=[('half_year', '6 Months')])
    dashboard_project_group_id = fields.Many2one(
        'project.project',
        related='project_id.project_group_id',
        string='Project Group',
        readonly=True,
        store=True,
    )
    pending_activity_count = fields.Integer(
        string='Pending Acti.',
        compute='_compute_pending_activity_count',
    )
    monthly_amount = fields.Float(
        string='Monthly',
        compute='_compute_contractual_amount_columns',
    )
    quarterly_amount = fields.Float(
        string='Quarterly',
        compute='_compute_contractual_amount_columns',
    )
    half_year_amount = fields.Float(
        string='6 Months',
        compute='_compute_contractual_amount_columns',
    )
    yearly_amount = fields.Float(
        string='1 Year',
        compute='_compute_contractual_amount_columns',
    )
    once_amount = fields.Float(
        string='Once',
        compute='_compute_contractual_amount_columns',
    )
    contractual_total_amount = fields.Float(
        string='Total Amount',
        compute='_compute_contractual_amount_columns',
    )

    @api.depends('amount', 'period')
    def _compute_contractual_amount_columns(self):
        for task in self:
            amount = float(task.amount or 0.0)
            task.monthly_amount = amount if task.period == 'month' else 0.0
            task.quarterly_amount = amount if task.period == 'quarter' else 0.0
            task.half_year_amount = amount if task.period == 'half_year' else 0.0
            task.yearly_amount = amount if task.period == 'year' else 0.0
            task.once_amount = amount if task.period == 'once' else 0.0
            if task.period == 'month':
                task.contractual_total_amount = amount * 12.0
            elif task.period == 'quarter':
                task.contractual_total_amount = amount * 4.0
            elif task.period == 'half_year':
                task.contractual_total_amount = amount * 2.0
            else:
                task.contractual_total_amount = amount

    def _compute_pending_activity_count(self):
        activity_model = self.env['mail.activity']
        for task in self:
            task.pending_activity_count = activity_model.search_count([
                ('res_model', '=', 'project.task'),
                ('res_id', '=', task.id),
                ('state', 'not in', ['done', 'cancel']),
            ])
