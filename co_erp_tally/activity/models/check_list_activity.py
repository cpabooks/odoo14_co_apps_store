from odoo import api, fields, models


class MailActivityCheckList(models.Model):
    _name = 'mail.activity.check.list'
    _description = 'Mail Activity Check List'
    _order = 'sr_no, id'

    activity_id = fields.Many2one('mail.activity', string='Activity', required=True, ondelete='cascade')
    sr_no = fields.Integer(string='Sr No')
    check_list = fields.Char(string='Check List', required=True)
    is_done = fields.Boolean(string='Received / Done')
    time_minutes = fields.Integer(string='TiM')
    ticket_subtask = fields.Many2one('project.task', string='Ticket Subtask')
    deadline = fields.Date(string='Deadline')
    stage = fields.Selection([
        ('draft', 'Draft'),
        ('in_progress', 'In Progress'),
        ('done', 'Done'),
        ('cancel', 'Cancelled'),
    ], string='Stage', default='draft')
    note_1 = fields.Text(string='Note-1')
    note_2 = fields.Text(string='Note-2')
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'mail_activity_check_list_attachment_rel',
        'check_list_id',
        'attachment_id',
        string='Attachments',
    )
    timesheet_line_id = fields.Many2one(
        'activity.timesheet.line', string='Timesheet Line', readonly=True, copy=False
    )

    def _prepare_timesheet_vals(self):
        self.ensure_one()
        activity = self.activity_id
        user = activity.user_id or self.env.user
        employee = user.employee_id or self.env.user.employee_id
        if not employee:
            return False
        return {
            'activity_id': activity.id,
            'user_id': user.id,
            'employee_id': employee.id,
            'date': self.deadline or fields.Date.today(),
            'name': self.check_list,
            'unit_amount': 0.0,
            'company_id': activity.company_id.id or self.env.company.id,
            'check_list_id': self.id,
        }

    def _sync_timesheet_line(self):
        if self.env.context.get('skip_activity_checklist_timesheet_sync'):
            return
        for rec in self:
            vals = rec._prepare_timesheet_vals()
            if not vals:
                continue
            if rec.timesheet_line_id:
                rec.timesheet_line_id.sudo().write(vals)
            else:
                rec.timesheet_line_id = self.env['activity.timesheet.line'].sudo().create(vals)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('is_done') and not vals.get('stage'):
                vals['stage'] = 'done'
        records = super().create(vals_list)
        records._sync_timesheet_line()
        return records

    def write(self, vals):
        if vals.get('is_done') and 'stage' not in vals:
            vals['stage'] = 'done'
        res = super().write(vals)
        tracked_fields = {'activity_id', 'check_list', 'deadline', 'note_1'}
        if tracked_fields.intersection(vals.keys()):
            self._sync_timesheet_line()
        return res

    def unlink(self):
        timesheets = self.mapped('timesheet_line_id')
        res = super().unlink()
        if timesheets:
            timesheets.sudo().unlink()
        return res


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    check_list_ids = fields.One2many(
        'mail.activity.check.list', 'activity_id', string='Check List'
    )
    registration_progress = fields.Float(
        string='Registration Progress', compute='_compute_registration_progress'
    )

    @api.depends('check_list_ids.is_done', 'check_list_ids.stage', 'check_list_ids.time_minutes')
    def _compute_registration_progress(self):
        for activity in self:
            lines = activity.check_list_ids
            total_minutes = sum(max(line.time_minutes or 0, 0) for line in lines)
            if total_minutes:
                done_minutes = sum(max(line.time_minutes or 0, 0) for line in lines if line.is_done or line.stage == 'done')
                activity.registration_progress = 100.0 * done_minutes / total_minutes
            else:
                total = len(lines)
                done = len(lines.filtered(lambda line: line.is_done or line.stage == 'done'))
                activity.registration_progress = 100.0 * done / total if total else 0.0

    def _ensure_default_checklist_lines(self):
        for activity in self:
            if activity.check_list_ids:
                continue
            task = activity.task_id
            if not task and activity.res_model == 'project.task' and activity.res_id:
                task = self.env['project.task'].browse(activity.res_id).exists()
            lines = []
            if task and hasattr(task, 'registration_document_line_ids'):
                if hasattr(task, '_ensure_registration_document_lines'):
                    task._ensure_registration_document_lines()
                lines = [{
                    'sr_no': line.sequence,
                    'check_list': line.name,
                    'is_done': line.is_received,
                    'stage': 'done' if line.is_received else 'draft',
                    'time_minutes': getattr(line, 'time_minutes', 0) or 0,
                    'note_1': line.note or '',
                } for line in task.registration_document_line_ids.sorted(lambda rec: (rec.sequence, rec.id)) if line.name]
            if not lines:
                template_activity = self.search([
                    ('id', '!=', activity.id),
                    ('check_list_ids', '!=', False),
                ], order='write_date desc, id desc', limit=1)
                if template_activity:
                    lines = [{
                        'sr_no': line.sr_no,
                        'check_list': line.check_list,
                        'time_minutes': line.time_minutes or 0,
                    } for line in template_activity.check_list_ids.sorted(lambda rec: (rec.sr_no, rec.id)) if line.check_list]
            if not lines:
                default_names = [
                    'Final Submission',
                    'Follow Up',
                    'License copy',
                    'MOA',
                    'Account Creation',
                    'FTA Portal update',
                    'Submittal share to client',
                    'Complete - Certificate Share',
                    'Share Bank Details',
                    'Emirates ID',
                    'Passport',
                    'Email',
                    'Mobile No.',
                ]
                lines = [{'sr_no': (index + 1) * 10, 'check_list': name, 'time_minutes': 0} for index, name in enumerate(default_names)]
            if not lines:
                continue
            activity.write({
                'check_list_ids': [(0, 0, vals) for vals in lines]
            })

    def _registration_checklist_vals(self):
        self.ensure_one()
        task = self.task_id
        if not task and self.res_model == 'project.task' and self.res_id:
            task = self.env['project.task'].browse(self.res_id).exists()
        if task and hasattr(task, 'registration_document_line_ids'):
            if hasattr(task, '_ensure_registration_document_lines'):
                task._ensure_registration_document_lines()
            lines = task.registration_document_line_ids.sorted(lambda rec: (rec.sequence, rec.id))
            vals = [{
                'activity_id': self.id,
                'sr_no': line.sequence,
                'check_list': line.name,
                'is_done': line.is_received,
                'stage': 'done' if line.is_received else 'draft',
                'time_minutes': getattr(line, 'time_minutes', 0) or 0,
                'note_1': line.note or '',
            } for line in lines if line.name]
            if vals:
                return vals
        template_activity = self.search([
            ('id', '!=', self.id),
            ('check_list_ids', '!=', False),
        ], order='write_date desc, id desc', limit=1)
        if template_activity:
            vals = [{
                'activity_id': self.id,
                'sr_no': line.sr_no,
                'check_list': line.check_list,
                'time_minutes': line.time_minutes or 0,
            } for line in template_activity.check_list_ids.sorted(lambda rec: (rec.sr_no, rec.id)) if line.check_list]
            if vals:
                return vals
        default_names = [
            'Final Submission',
            'Follow Up',
            'License copy',
            'MOA',
            'Account Creation',
            'FTA Portal update',
            'Submittal share to client',
            'Complete - Certificate Share',
            'Share Bank Details',
            'Emirates ID',
            'Passport',
            'Email',
            'Mobile No.',
        ]
        return [{
            'activity_id': self.id,
            'sr_no': (index + 1) * 10,
            'check_list': name,
            'time_minutes': 0,
        } for index, name in enumerate(default_names)]

    @api.model
    def action_backfill_registration_checklists(self):
        activities = self.with_context(active_test=False).search([])
        CheckList = self.env['mail.activity.check.list'].with_context(
            skip_activity_checklist_timesheet_sync=True
        ).sudo()
        for activity in activities:
            if activity.check_list_ids:
                continue
            vals_list = activity._registration_checklist_vals()
            if vals_list:
                CheckList.create(vals_list)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        activities = super().create(vals_list)
        activities._ensure_default_checklist_lines()
        return activities

