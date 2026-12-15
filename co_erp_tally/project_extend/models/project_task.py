from odoo import api, models, fields, _
from odoo.exceptions import ValidationError
from odoo.tools.sql import column_exists, create_column
from datetime import date

STATE = [
    ('todo', 'To Do'),
    ('pending', 'Pending'),
    ('done', 'Done'),
    ('hold', 'Hold'),
    ('cancelled', 'Cancelled'),
]


class ProjectTask(models.Model):
    _inherit = 'project.task'

    def _auto_init(self):
        res = super()._auto_init()
        if not column_exists(self._cr, self._table, 'is_group'):
            create_column(self._cr, self._table, 'is_group', 'boolean', 'Is Group')
            self._cr.execute(
                'UPDATE %s SET is_group = FALSE WHERE is_group IS NULL' % self._table
            )
        if not column_exists(self._cr, self._table, 'fsm_creator_uid'):
            create_column(self._cr, self._table, 'fsm_creator_uid', 'integer', 'CRN Created By')
            self._cr.execute(
                """
                UPDATE project_task
                   SET fsm_creator_uid = create_uid
                 WHERE fsm_creator_uid IS NULL
                   AND create_uid IS NOT NULL
                """
            )
            self._cr.execute(
                "CREATE INDEX IF NOT EXISTS project_task_fsm_creator_uid_index "
                "ON project_task (fsm_creator_uid)"
            )
        return res

    state = fields.Selection(STATE, 'State', default='todo')
    scope_id = fields.Many2one('project.task.scope', 'Scope Group')
    remarks = fields.Text('Remarks', tracking=True)
    last_action = fields.Text('Last Action', tracking=True)
    date_start = fields.Date('Start Date', default=fields.Date.today)
    date_end = fields.Date('End Date')
    priority_id = fields.Many2one('project.task.priority', 'Priority')
    frequency_id = fields.Many2one('project.task.frequency', 'Freq')
    task_seq = fields.Char('TID')
    is_group = fields.Boolean('Is Group', default=0)
    task_group_id = fields.Many2one('project.task', 'Task Group', domain=[('is_group', '=', True)],
                                    context={'is_group': True})
    amount = fields.Float('Contract Amount')
    period = fields.Selection([
        ('month', 'Monthly'),
        ('quarter', 'Quarterly'),
        ('year', 'Yearly'),
        ('once', 'One Time')
    ], 'Invoice Freq')
    amount_monthly_value = fields.Float('Monthly Value', compute='_compute_contract_amount_values')
    amount_quarterly_value = fields.Float('Quarterly Value', compute='_compute_contract_amount_values')
    amount_per_year = fields.Float('Yearly Value', compute='_compute_contract_amount_values')
    invoice_value = fields.Float('Invoice Value', compute='_compute_contract_amount_values')
    amount_paid = fields.Float('Paid Amount')
    amount_due = fields.Float('Due Amount', compute="_compute_due_amount")
    crm_id = fields.Many2one('crm.lead', 'CRM', compute='_get_crm_id', store=True)
    aging_days = fields.Integer('Aging Days', compute="_compute_aging_days")
    check_fsm = fields.Boolean('Check FSM')
    fsm_creator_uid = fields.Many2one(
        'res.users',
        string='CRN Created By',
        copy=False,
        readonly=True,
        index=True,
    )
    # project_id = fields.Many2one(
    #     'project.project',
    #     string='Project',
    #     default=lambda self: self.env.context.get('default_project_id')
    # )

    @api.model
    def _normalize_task_seq(self, sequence):
        if not sequence:
            return sequence
        sequence = str(sequence).strip()
        if sequence.startswith('CRN'):
            return sequence
        if sequence.startswith('TID/') or sequence.startswith('TID-'):
            return sequence
        if sequence.startswith('CRN-TID-'):
            sequence = sequence.replace('CRN-TID-', 'TID-', 1)
        elif sequence.startswith('CRN-'):
            sequence = sequence.replace('CRN-', 'TID-', 1)
        if sequence.startswith('TID-'):
            return sequence
        return f'TID-{sequence}'

    @api.onchange('state')
    def add_date_end(self):
        self.ensure_one()
        if self.date_end:
            return
        if self.state == 'done':
            self.date_end = date.today()

    def action_reset_name(self):
        """Launch task update wizard to update selected tasks name"""
        return {
            'name': 'Update Tasks Name',
            'type': 'ir.actions.act_window',
            'model': 'ir.actions.act_window',
            'res_model': 'task.update.wizard',
            'context': {
                'active_ids': self.ids
            },
            'view_mode': 'form',
            'target': 'new'
        }

    @api.depends('date_start')
    def _compute_aging_days(self):
        for rec in self:
            today = date.today()  # Note: date.today() is a method, not datetime.date()
            if rec.date_start:
                delta = today - rec.date_start
                rec.aging_days = delta.days
            else:
                rec.aging_days = 0

    # task_sr_id = fields.Integer('Task ID', compute='_compute_task_sr_id')
    #
    # @api.depends('project_id')
    # def _compute_task_sr_id(self):
    #     for rec in self:
    #         if rec.project_id:
    #             prev_tasks = self.env['project.task'].search([
    #                 ('project_id', '=', rec.project_id.id),
    #                 ('company_id', '=', self.env.company.id)
    #             ],order='id asc')
    #             print(prev_tasks)
    #             rec.task_sr_id = 1

    def action_reset_tid(self):
        all_tasks = self.search([], order="create_date")
        seq = 1
        for task in all_tasks:
            create_date = fields.Datetime.from_string(task.create_date)
            year = create_date.year
            sequence = f'TID-{year}-{seq:04d}'
            task.task_seq = sequence
            seq += 1
        ir_seq = self.env['ir.sequence'].sudo().search([
            ('code', '=', 'sequence_for_task')
        ], limit=1)
        if ir_seq:
            ir_seq.number_next_actual = seq

    @api.depends('project_id')
    def _get_crm_id(self):
        for rec in self:
            if rec.project_id:
                rec.crm_id = rec.project_id.crm_id
            else:
                rec.crm_id = False

    @api.depends('amount', 'period', 'amount_paid')
    def _compute_due_amount(self):
        for rec in self:
            invoice_value = rec.invoice_value or rec._get_invoice_value_from_amounts()
            rec.amount_due = max(invoice_value - (rec.amount_paid or 0.0), 0.0)

    def _get_invoice_value_from_amounts(self):
        """Contract amount is already the per-invoice amount for the selected frequency."""
        self.ensure_one()
        return self.amount or 0.0

    @api.depends('amount', 'period')
    def _compute_contract_amount_values(self):
        for rec in self:
            period_amount = rec.amount or 0.0
            rec.invoice_value = period_amount
            if rec.period == 'month':
                rec.amount_monthly_value = period_amount
                rec.amount_quarterly_value = period_amount * 3.0
                rec.amount_per_year = period_amount * 12.0
            elif rec.period == 'quarter':
                rec.amount_monthly_value = period_amount / 3.0 if period_amount else 0.0
                rec.amount_quarterly_value = period_amount
                rec.amount_per_year = period_amount * 4.0
            elif rec.period == 'year':
                rec.amount_monthly_value = period_amount / 12.0 if period_amount else 0.0
                rec.amount_quarterly_value = period_amount / 4.0 if period_amount else 0.0
                rec.amount_per_year = period_amount
            else:
                rec.amount_monthly_value = period_amount
                rec.amount_quarterly_value = period_amount
                rec.amount_per_year = period_amount

    def _update_name(self):
        name_lst = self.name or ''
        if ' - ' in name_lst:
            name_lst = name_lst.split(' - ', 1)[1]
        name_lst = (name_lst or '').strip()
        if self.project_id:
            self.name = f'{self.project_id.name} - {name_lst}' if name_lst else self.project_id.name
        else:
            self.name = name_lst

    def action_update_name(self):
        self._update_name()

    def action_open_project_from_task(self):
        self.ensure_one()
        if not self.project_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Project'),
            'res_model': 'project.project',
            'view_mode': 'form',
            'res_id': self.project_id.id,
            'target': 'current',
        }

    @api.model
    def _next_project_task_tid(self, sequence_date=False):
        sequence_model = self.env['ir.sequence'].sudo()
        try:
            if hasattr(sequence_model, 'next_by_sequence_for'):
                sequence = sequence_model.next_by_sequence_for(
                    'project_task', sequence_date=sequence_date
                )
                if not sequence and hasattr(sequence_model, 'action_create_sequence'):
                    sequence_model.action_create_sequence()
                    sequence = sequence_model.next_by_sequence_for(
                        'project_task', sequence_date=sequence_date
                    )
                if sequence:
                    return sequence
            return sequence_model.next_by_code('sequence_for_task')
        except ValidationError:
            # Locked sequences / incomplete CPABooks sequence setup must not
            # block module install (e.g. project_timesheet_holidays leave task).
            return False

    def _is_crn_task_record(self):
        self.ensure_one()
        if getattr(self, 'is_fsm', False):
            return True
        if self.task_seq and str(self.task_seq).startswith('CRN'):
            return True
        return False

    @api.model
    def create(self, vals):
        res = super(ProjectTask, self).create(vals)
        res._update_name()
        is_crn = res._is_crn_task_record()
        if not is_crn and (not res.task_seq or res.task_seq == '/'):
            sequence_date = res.date_start or fields.Date.context_today(res)
            next_seq = self._next_project_task_tid(sequence_date=sequence_date)
            if next_seq:
                res.task_seq = next_seq
        if res.task_seq and res.task_seq != '/':
            res.task_seq = self._normalize_task_seq(res.task_seq)
        return res

    def write(self, vals):
        if vals.get('task_seq'):
            vals['task_seq'] = self._normalize_task_seq(vals['task_seq'])
        res = super(ProjectTask, self).write(vals)
        if vals.get('project_id'):
            self._update_name()
        return res


class ProjectTaskFrequency(models.Model):
    _name = 'project.task.frequency'
    _description = 'Project Task Frequency'
    _rec_name = 'name'

    name = fields.Char('Name')

    @api.model
    def action_create_default_frequency(self):
        freq_lst = [
            'Daily',
            'Monthly',
            'Quarterly',
            'Yearly'
        ]
        for lst in freq_lst:
            exists = self.search([
                ('name', '=ilike', lst)
            ], limit=1)
            if not exists:
                self.create({'name': lst})
