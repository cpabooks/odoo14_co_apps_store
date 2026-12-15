import signal

from odoo import api, models, fields, _
from odoo.osv import expression


class ProjectTask(models.Model):
    _inherit = 'project.task'
    _rec_name = 'name'

    @api.model
    def _mail_activity_task_search_args(self, args):
        """Restrict task lookup on activity forms to the selected project."""
        if not self.env.context.get('mail_activity_limit_task_by_project'):
            return list(args or [])
        args = list(args or [])
        project_id = (
            self.env.context.get('activity_filter_project_id')
            or self.env.context.get('default_project_id')
        )
        if isinstance(project_id, models.BaseModel):
            project_id = project_id.id
        try:
            project_id = int(project_id) if project_id else False
        except (TypeError, ValueError):
            project_id = False
        if project_id:
            return expression.AND([[('project_id', '=', project_id)], args])
        return expression.AND([[('id', '=', False)], args])

    @api.model
    def name_search(self, name='', args=None, operator='ilike', limit=100):
        args = self._mail_activity_task_search_args(args)
        return super().name_search(name=name, args=args, operator=operator, limit=limit)

    def name_get(self):
        if self.env.context.get('show_task_seq') or self.env.context.get('show_crn_number'):
            result = []
            for record in self:
                seq = record.task_seq if record.task_seq and record.task_seq != '/' else False
                # Never fall back to complaint title on CRN pickers.
                result.append((record.id, seq or _('CRN')))
            return result
        return [(record.id, record.name or record.task_seq or '') for record in self]

    def action_launch_activity_create_wizard(self):
        for rec in self:
            return {
                'name': _('Create Activity'),
                'type': 'ir.actions.act_window',
                'res_model': 'activity.create.wizard',
                'view_mode': 'form',
                'target': 'new',
                'context': {
                    'default_task_id': rec.id
                }
            }

    def _compute_activity_count(self):
        for rec in self:
            activity_ids_count = self.env['mail.activity'].search_count([
                ('res_id', '=', rec.id),
                ('res_model_id.model', '=', 'project.task')
            ])
            rec.activity_count = activity_ids_count if activity_ids_count >= 1 else 0

    activity_count = fields.Integer('Total Activities', compute=_compute_activity_count, default=0)
    activity_planned_hours = fields.Float('Total Activity Planned Hours', compute='_compute_total_planned_hours')
    scope_group_id = fields.Many2one('activity.project.scope.group', string='Scope Group',
                                     domain="[('project_id', '=', project_id)]")
    activity_category_id = fields.Many2one(related='project_id.activity_category_id', string='Project Category', store=True, readonly=True)
    activity_actual_hours = fields.Float('Actual Activity Hours', compute='_compute_activity_hour_metrics')
    activity_forecast_hours = fields.Float('Forecast Activity Hours', compute='_compute_activity_hour_metrics')
    activity_variance_hours = fields.Float('Variance Hours', compute='_compute_activity_hour_metrics')

    def _compute_total_planned_hours(self):
        for rec in self:
            all_activities = self.env['mail.activity'].search([('task_id', '=', rec.id)])
            total_time = sum([act.initial_planned_hour for act in all_activities])
            rec.activity_planned_hours = total_time

    def _compute_activity_hour_metrics(self):
        for rec in self:
            activities = self.env['mail.activity'].search([('task_id', '=', rec.id)])
            rec.activity_forecast_hours = sum(activities.mapped('initial_planned_hour'))
            rec.activity_actual_hours = sum(activities.mapped('actual_timesheet_hours'))
            rec.activity_variance_hours = rec.activity_forecast_hours - rec.activity_actual_hours

    def action_activity(self):
        return {
            'name': f'Activities of {self.name}',
            'type': 'ir.actions.act_window',
            'res_model': 'mail.activity',
            'view_mode': 'tree,form',
            'domain': [('res_id', '=', self.id), ('res_model_id.model', '=', 'project.task')],
            # Ensures only relevant activities are shown
        }

    description_lines = fields.One2many(
        comodel_name='project.task.description.line',
        inverse_name='task_id',
        string='Check List'
    )


class ProjectTaskDescriptionLine(models.Model):
    _name = 'project.task.description.line'
    _description = 'Task Description Line'

    task_id = fields.Many2one('project.task', string='Task')
    sr_no = fields.Integer('Sr. No.')
    description_line = fields.Text('Description')
    is_create_task = fields.Boolean('Create Task')
    ticket_subtask_id = fields.Many2one('project.task', string='Subtask')
    deadline = fields.Date('Deadline')
    stage_id = fields.Many2one('project.task.type', string='Stage')
    description_line_2 = fields.Text('Description 2')
    description_line_3 = fields.Text('Description 3')


class ProjectTaskAccountAnalyticLine(models.Model):
    _inherit = 'account.analytic.line'

    activity_id = fields.Many2one('mail.activity', 'Activity')
    activity_timesheet_id = fields.Many2one('activity.timesheet.line', 'Activity Timesheet')

    def write(self, vals):
        res = super(ProjectTaskAccountAnalyticLine, self).write(vals)
        if any(field in vals for field in
               ['name', 'date', 'employee_id', 'unit_amount']) and self.activity_id and self.activity_timesheet_id:
            analytic_vals = {
                'date': vals.get('date', self.date),
                'name': vals.get('name', self.name),
                'employee_id': vals.get('employee_id', self.employee_id),
                'unit_amount': vals.get('unit_amount', self.unit_amount)
            }
            activity_timesheet = self.env['activity.timesheet.line'].search([
                ('id', '=', self.activity_timesheet_id.id),
                ('company_id', '=', self.company_id.id)
            ], limit=1)
            if activity_timesheet:
                activity_timesheet.write(analytic_vals)
        return res

    def unlink(self):
        """Delete the related project task timesheet if the activity timesheet is deleted."""

        # If the skip_sync flag is present, avoid syncing to prevent recursion.
        # if self.env.context.get('skip_sync'):
        #     return super(ProjectTaskAccountAnalyticLine, self).unlink()

        for rec in self:
            if rec.activity_timesheet_id:
                activity_timesheet = self.env['activity.timesheet.line'].sudo().search([
                    ('id', '=', rec.activity_timesheet_id.id),
                    ('company_id', '=', rec.company_id.id)
                ], limit=1)

                # Ensure the record still exists before trying to unlink it
                if activity_timesheet.exists():
                    activity_timesheet.unlink()

        # Ensure the record still exists before unlinking
        existing_records = self.filtered(lambda r: r.exists())
        return super(ProjectTaskAccountAnalyticLine, existing_records).unlink()
