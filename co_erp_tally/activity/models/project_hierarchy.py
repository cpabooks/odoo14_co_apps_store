from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models


class ActivityProjectCategory(models.Model):
    _name = 'activity.project.category'
    _description = 'Activity Project Category'
    _order = 'sequence, name'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    color = fields.Integer(default=1)
    active = fields.Boolean(default=True)
    project_ids = fields.One2many('project.project', 'activity_category_id', string='Projects')
    project_count = fields.Integer(compute='_compute_counts')
    task_count = fields.Integer(compute='_compute_counts')
    activity_count = fields.Integer(compute='_compute_counts')

    def _compute_counts(self):
        for rec in self:
            rec.project_count = len(rec.project_ids)
            rec.task_count = len(rec.project_ids.mapped('task_ids'))
            rec.activity_count = len(rec.project_ids.mapped('task_ids').mapped('activity_ids'))


class ActivityProjectScopeGroup(models.Model):
    _name = 'activity.project.scope.group'
    _description = 'Activity Project Scope Group'
    _order = 'project_id, sequence, name'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    color = fields.Integer(default=2)
    active = fields.Boolean(default=True)
    project_id = fields.Many2one('project.project', required=True, ondelete='cascade')
    task_ids = fields.One2many('project.task', 'scope_group_id', string='Tasks')
    task_count = fields.Integer(compute='_compute_metrics')
    activity_count = fields.Integer(compute='_compute_metrics')
    forecast_hours = fields.Float(compute='_compute_metrics')
    actual_hours = fields.Float(compute='_compute_metrics')

    def _compute_metrics(self):
        for rec in self:
            rec.task_count = len(rec.task_ids)
            rec.activity_count = len(rec.task_ids.mapped('activity_ids'))
            rec.forecast_hours = sum(rec.task_ids.mapped('activity_forecast_hours'))
            rec.actual_hours = sum(rec.task_ids.mapped('activity_actual_hours'))


class ProjectProject(models.Model):
    _inherit = 'project.project'

    activity_category_id = fields.Many2one('activity.project.category', string='Project Category', tracking=True)
    scope_group_ids = fields.One2many('activity.project.scope.group', 'project_id', string='Scope Groups')
    activity_count_total = fields.Integer(compute='_compute_activity_dashboard_metrics')
    task_count_total = fields.Integer(compute='_compute_activity_dashboard_metrics')
    forecast_activity_hours = fields.Float(compute='_compute_activity_dashboard_metrics')
    actual_activity_hours = fields.Float(compute='_compute_activity_dashboard_metrics')

    @api.depends('task_ids', 'task_ids.activity_ids', 'task_ids.activity_forecast_hours', 'task_ids.activity_actual_hours')
    def _compute_activity_dashboard_metrics(self):
        for rec in self:
            rec.task_count_total = len(rec.task_ids)
            rec.activity_count_total = len(rec.task_ids.mapped('activity_ids'))
            rec.forecast_activity_hours = sum(rec.task_ids.mapped('activity_forecast_hours'))
            rec.actual_activity_hours = sum(rec.task_ids.mapped('activity_actual_hours'))

    def write(self, vals):
        res = super().write(vals)
        if 'active' in vals:
            self.mapped('task_ids').write({'active': vals['active']})
        return res

    @api.model
    def _active_domain(self, show_inactive='active'):
        if show_inactive == 'inactive':
            return [('active', '=', False)]
        if show_inactive == 'all':
            return []
        return [('active', '=', True)]

    @api.model
    def get_activity_dashboard_new_data(self, show_inactive='active'):
        today = fields.Date.today()
        project_domain = self._active_domain(show_inactive)
        task_domain = self._active_domain(show_inactive)
        projects = self.search(project_domain, order='activity_category_id, name')
        tasks = self.env['project.task'].search(task_domain + [('project_id', 'in', projects.ids)], order='project_id, scope_group_id, priority desc, sequence, id')
        activities = self.env['mail.activity'].search([('task_id', 'in', tasks.ids)], order='date_deadline, id')
        activities_by_task = defaultdict(lambda: self.env['mail.activity'])
        for activity in activities:
            activities_by_task[activity.task_id.id] |= activity

        task_data = {}
        for task in tasks:
            task_activities = activities_by_task.get(task.id, self.env['mail.activity'])
            task_data[task.id] = {
                'id': task.id,
                'name': task.display_name,
                'active': task.active,
                'user': task.user_id.display_name or '',
                'stage': task.stage_id.display_name or '',
                'forecast_hours': task.activity_forecast_hours,
                'actual_hours': task.activity_actual_hours,
                'variance_hours': task.activity_variance_hours,
                'activity_count': len(task_activities),
                'overdue_count': len(task_activities.filtered(lambda a: a.state == 'overdue')),
                'today_count': len(task_activities.filtered(lambda a: a.state == 'today')),
                'done_count': len(task_activities.filtered(lambda a: a.state == 'done')),
            }

        projects_by_category = defaultdict(list)
        for project in projects:
            project_tasks = tasks.filtered(lambda task: task.project_id == project)
            grouped_tasks = defaultdict(list)
            for task in project_tasks:
                grouped_tasks[task.scope_group_id.id or 0].append(task_data[task.id])

            scope_groups = []
            visible_scope_groups = project.scope_group_ids
            if show_inactive == 'active':
                visible_scope_groups = visible_scope_groups.filtered('active')
            elif show_inactive == 'inactive':
                visible_scope_groups = visible_scope_groups.filtered(lambda sg: not sg.active)

            for scope_group in visible_scope_groups.sorted(lambda sg: (sg.sequence, sg.name)):
                scope_task_rows = grouped_tasks.pop(scope_group.id, [])
                scope_groups.append({
                    'id': scope_group.id,
                    'name': scope_group.name,
                    'active': scope_group.active,
                    'forecast_hours': sum(row['forecast_hours'] for row in scope_task_rows),
                    'actual_hours': sum(row['actual_hours'] for row in scope_task_rows),
                    'task_count': len(scope_task_rows),
                    'activity_count': sum(row['activity_count'] for row in scope_task_rows),
                    'tasks': scope_task_rows,
                })
            if grouped_tasks.get(0):
                scope_groups.append({
                    'id': 0,
                    'name': 'No Scope Group',
                    'active': True,
                    'forecast_hours': sum(row['forecast_hours'] for row in grouped_tasks[0]),
                    'actual_hours': sum(row['actual_hours'] for row in grouped_tasks[0]),
                    'task_count': len(grouped_tasks[0]),
                    'activity_count': sum(row['activity_count'] for row in grouped_tasks[0]),
                    'tasks': grouped_tasks[0],
                })

            category_name = project.activity_category_id.name or 'Uncategorized'
            projects_by_category[category_name].append({
                'id': project.id,
                'name': project.display_name,
                'active': project.active,
                'manager': project.user_id.display_name or '',
                'forecast_hours': project.forecast_activity_hours,
                'actual_hours': project.actual_activity_hours,
                'task_count': len(project_tasks),
                'activity_count': sum(group['activity_count'] for group in scope_groups),
                'scope_groups': scope_groups,
            })

        categories = []
        for category_name, project_rows in sorted(projects_by_category.items(), key=lambda item: item[0]):
            categories.append({
                'name': category_name,
                'project_count': len(project_rows),
                'task_count': sum(row['task_count'] for row in project_rows),
                'activity_count': sum(row['activity_count'] for row in project_rows),
                'forecast_hours': sum(row['forecast_hours'] for row in project_rows),
                'actual_hours': sum(row['actual_hours'] for row in project_rows),
                'projects': project_rows,
            })

        daily_rows = []
        for offset in range(7):
            bucket_date = today + timedelta(days=offset)
            bucket_activities = activities.filtered(lambda a: a.date_deadline == bucket_date)
            daily_rows.append({
                'date': fields.Date.to_string(bucket_date),
                'count': len(bucket_activities),
                'forecast_hours': sum(bucket_activities.mapped('initial_planned_hour')),
                'actual_hours': sum(bucket_activities.mapped('actual_timesheet_hours')),
            })

        status_rows = [
            {'key': 'planned', 'label': 'Planned', 'value': len(activities.filtered(lambda a: a.state == 'planned'))},
            {'key': 'today', 'label': 'Today', 'value': len(activities.filtered(lambda a: a.state == 'today'))},
            {'key': 'overdue', 'label': 'Overdue', 'value': len(activities.filtered(lambda a: a.state == 'overdue'))},
            {'key': 'done', 'label': 'Done', 'value': len(activities.filtered(lambda a: a.state == 'done'))},
            {'key': 'cancel', 'label': 'Cancelled', 'value': len(activities.filtered(lambda a: a.state == 'cancel'))},
        ]

        category_chart = []
        for category in categories:
            category_chart.append({
                'name': category['name'],
                'projects': category['project_count'],
                'tasks': category['task_count'],
                'activities': category['activity_count'],
                'forecast_hours': category['forecast_hours'],
                'actual_hours': category['actual_hours'],
            })

        project_chart = []
        for category in categories:
            for project in category['projects']:
                project_chart.append({
                    'id': project['id'],
                    'name': project['name'],
                    'activities': project['activity_count'],
                    'tasks': project['task_count'],
                    'forecast_hours': project['forecast_hours'],
                    'actual_hours': project['actual_hours'],
                    'variance_hours': project['forecast_hours'] - project['actual_hours'],
                    'active': project['active'],
                })
        project_chart = sorted(
            project_chart,
            key=lambda item: (item['activities'], item['forecast_hours'], item['name']),
            reverse=True,
        )[:10]

        task_rows = []
        for task in tasks:
            task_row = task_data.get(task.id)
            if task_row:
                task_rows.append({
                    'id': task.id,
                    'name': task_row['name'],
                    'project': task.project_id.display_name or '',
                    'scope_group': task.scope_group_id.display_name or 'No Scope Group',
                    'user': task_row['user'],
                    'stage': task_row['stage'],
                    'active': task_row['active'],
                    'activity_count': task_row['activity_count'],
                    'forecast_hours': task_row['forecast_hours'],
                    'actual_hours': task_row['actual_hours'],
                    'variance_hours': task_row['variance_hours'],
                })
        task_rows = sorted(
            task_rows,
            key=lambda item: (item['activity_count'], item['forecast_hours'], item['name']),
            reverse=True,
        )[:15]

        return {
            'show_inactive': show_inactive,
            'summary': {
                'category_count': len(categories),
                'project_count': len(projects),
                'scope_group_count': len(projects.mapped('scope_group_ids')),
                'task_count': len(tasks),
                'activity_count': len(activities),
                'forecast_hours': sum(activities.mapped('initial_planned_hour')),
                'actual_hours': sum(activities.mapped('actual_timesheet_hours')),
                'overdue_count': len(activities.filtered(lambda a: a.state == 'overdue')),
                'today_count': len(activities.filtered(lambda a: a.state == 'today')),
                'planned_count': len(activities.filtered(lambda a: a.state == 'planned')),
                'done_count': len(activities.filtered(lambda a: a.state == 'done')),
            },
            'charts': {
                'daily_rows': daily_rows,
                'status_rows': status_rows,
                'category_rows': category_chart,
                'project_rows': project_chart,
            },
            'task_rows': task_rows,
            'categories': categories,
            'daily_rows': daily_rows,
        }
