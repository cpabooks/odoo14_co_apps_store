import re

from dateutil.relativedelta import relativedelta

from odoo import api, models, fields, _
from odoo.tools.sql import column_exists, create_column


class Project(models.Model):
    _inherit = 'project.project'

    def _auto_init(self):
        res = super()._auto_init()
        if not column_exists(self._cr, self._table, 'is_group'):
            create_column(self._cr, self._table, 'is_group', 'boolean', 'Group')
            self._cr.execute(
                'UPDATE %s SET is_group = FALSE WHERE is_group IS NULL' % self._table
            )
        for column, sql_type in (
            ('project_pid', 'varchar'),
            ('project_initiation_date', 'date'),
            ('project_start_date', 'date'),
            ('project_end_date', 'date'),
            ('location_id', 'int4'),
            ('project_group_id', 'int4'),
            ('crm_id', 'int4'),
            ('amount_paid', 'float8'),
        ):
            if not column_exists(self._cr, self._table, column):
                create_column(self._cr, self._table, column, sql_type)
        return res


    def _compute_invoices(self):
        Move = self.env['account.move']
        for rec in self:
            rec.invoices_count = Move.search_count(rec._project_invoice_domain())

    def _compute_bills(self):
        Move = self.env['account.move']
        for rec in self:
            rec.bills_count = Move.search_count(rec._project_bill_domain())

    def _project_invoice_domain(self):
        """Smart-button count and opened list must use the same domain."""
        self.ensure_one()
        return [
            ('project_id', '=', self.id),
            ('move_type', '=', 'out_invoice'),
            ('state', '!=', 'cancel'),
        ]

    def _project_bill_domain(self):
        self.ensure_one()
        return [
            ('project_id', '=', self.id),
            ('move_type', '=', 'in_invoice'),
            ('state', '!=', 'cancel'),
        ]

    def _get_invoices(self):
        for rec in self:
            rec.invoice_ids = [(6, 0, self.env['account.move'].search(
                [('project_id', '=', rec.id), ('move_type', '=', 'out_invoice')]).ids)]

    count_analytic_amount = fields.Float('Profit', compute='_compute_analytic')
    expenses = fields.Float('Expenses', compute='_compute_expenses') #compute='_compute_expenses'
    sales = fields.Float('Sales', compute='_compute_sales') #compute='_compute_sales'
    invoices_count = fields.Integer('Invoices', compute=_compute_invoices)
    bills_count = fields.Integer('Invoices', compute=_compute_bills)
    invoice_ids = fields.Many2many(
        'account.move',
        string='Invoices', compute=_get_invoices
    )
    location_id = fields.Many2one('project.location', 'Location')
    project_list_serial = fields.Integer(string='Sr.', compute='_compute_project_list_serial')
    project_pid = fields.Char('PID')
    is_group = fields.Boolean('Group', default=0)
    project_group_id = fields.Many2one('project.project', 'Project Group', domain="[('is_group', '=', True)]", context="{'is_group': True}")
    contract_amount = fields.Float('Contract Amount', compute="_compute_contract_amount", store=True)
    amount_monthly_value = fields.Float('Monthly Value', compute="_compute_contract_amount", store=True)
    amount_quarterly_value = fields.Float('Quarterly Value', compute="_compute_contract_amount", store=True)
    amount_per_year = fields.Float('Yearly Value', compute='_compute_contract_amount', store=True)
    invoice_value = fields.Float('Invoice Value', compute="_compute_contract_amount", store=True)
    amount_paid = fields.Float('Total Paid Amount')
    amount_due = fields.Float('Total Due Amount', compute="_compute_amount_due")
    crm_id = fields.Many2one('crm.lead', 'CRM', search=True)
    project_initiation_date = fields.Date(string='Project Initiation Date')
    project_start_date = fields.Date(string='Start Date')
    project_end_date = fields.Date(string='End Date')
    total_task_count = fields.Integer('Tasks', compute='_compute_total_task_count')

    @api.model
    def _prepare_default_project_dates(self, initiation_date=None):
        """Initiation = create day; start matches initiation; end = initiation + 1 year."""
        if not initiation_date:
            initiation_date = fields.Date.context_today(self)
        elif isinstance(initiation_date, str):
            initiation_date = fields.Date.from_string(initiation_date)
        return {
            'project_initiation_date': initiation_date,
            'project_start_date': initiation_date,
            'project_end_date': initiation_date + relativedelta(years=1),
        }

    def _initiation_date_from_create_date(self):
        self.ensure_one()
        if self.create_date:
            return fields.Date.to_date(self.create_date)
        return fields.Date.context_today(self)

    @api.depends('create_date', 'name')
    def _compute_project_list_serial(self):
        if not self:
            return
        ordered = self.sorted(
            lambda project: (project.create_date or fields.Datetime.from_string('1970-01-01'), project.name or '')
        )
        serial_by_id = {project.id: index for index, project in enumerate(ordered, 1)}
        for project in self:
            project.project_list_serial = serial_by_id.get(project.id, 0)

    @api.model
    def _is_legacy_or_missing_project_pid(self, pid_value):
        pid_value = (pid_value or '').strip()
        if not pid_value:
            return True
        return not re.match(r'^PID-\d{1,2}/\d{3}$', pid_value)

    def _reassign_all_project_pids(self):
        projects = self.search([], order='create_date, id')
        year_projects = {}
        for project in projects:
            sequence_date = project._initiation_date_from_create_date()
            year_projects.setdefault(sequence_date.year, []).append(project)
        year_counters = {}
        for year, grouped_projects in sorted(year_projects.items()):
            for index, project in enumerate(grouped_projects, start=1):
                project.project_pid = self._format_project_pid(
                    project._initiation_date_from_create_date(),
                    index,
                )
            year_counters[year] = len(grouped_projects)
        self._sync_project_pid_sequence_ranges(year_counters)
        return len(projects)

    @api.model
    def _format_project_pid(self, sequence_date, sequence_number):
        if isinstance(sequence_date, str):
            sequence_date = fields.Date.from_string(sequence_date)
        elif sequence_date:
            sequence_date = fields.Date.to_date(sequence_date)
        else:
            sequence_date = fields.Date.context_today(self)
        year_suffix = sequence_date.year % 100
        return 'PID-%d/%03d' % (year_suffix, sequence_number)

    @api.model
    def _next_project_pid(self, sequence_date=None):
        if not sequence_date:
            sequence_date = fields.Date.context_today(self)
        elif isinstance(sequence_date, str):
            sequence_date = fields.Date.from_string(sequence_date)
        else:
            sequence_date = fields.Date.to_date(sequence_date)
        return self.env['ir.sequence'].sudo().with_context(
            ir_sequence_date=sequence_date,
        ).next_by_code('project.sequence')

    def _sync_project_pid_sequence_ranges(self, year_counters):
        sequence = self.env['ir.sequence'].sudo().search([
            ('code', '=', 'project.sequence'),
        ], limit=1)
        if not sequence:
            return
        DateRange = self.env['ir.sequence.date_range'].sudo()
        for year, last_number in sorted(year_counters.items()):
            date_from = '%04d-01-01' % year
            date_to = '%04d-12-31' % year
            date_range = DateRange.search([
                ('sequence_id', '=', sequence.id),
                ('date_from', '<=', date_from),
                ('date_to', '>=', date_to),
            ], limit=1)
            next_number = (last_number or 0) + 1
            if date_range:
                date_range.number_next = next_number
            else:
                DateRange.create({
                    'sequence_id': sequence.id,
                    'date_from': date_from,
                    'date_to': date_to,
                    'number_next': next_number,
                })

    def _compute_total_task_count(self):
        task_data = self.env['project.task'].read_group(
            [('project_id', 'in', self.ids)],
            ['project_id'],
            ['project_id'],
        )
        result = dict((data['project_id'][0], data['project_id_count']) for data in task_data)
        for project in self:
            project.total_task_count = result.get(project.id, 0)

    def action_show_task_extend(self):
        self.ensure_one()

        return {
            'name': f'Tasks - {self.name}',
            'type': 'ir.actions.act_window',
            'res_model': 'project.task',
            'view_mode': 'tree,kanban,form,pivot',
            'domain': [
                ('project_id', '=', self.id),
            ],
            'context': {
                'default_project_id': self.id,
                'search_default_group_by_user': 1,
                'search_default_project_id': self.id,
                'pivot_row_groupby': ['user_id'],
                'force_update_context': True,  # Force context update
            },
            'target': 'current',
        }

    # def action_show_task_extend(self):
    #     self.ensure_one()  # Ensure single record
    #
    #     # Get tasks with your criteria
    #     tasks = self.env['project.task'].search([
    #         ('project_id', 'in', self.ids),
    #         '|',
    #         '&', ('stage_id.is_closed', '=', False),
    #         ('stage_id.fold', '=', False),
    #         ('stage_id', '=', False)
    #     ])
    #
    #     # Prepare view IDs explicitly to ensure proper context application
    #     kanban_view = self.env.ref('project.view_task_kanban').id
    #     tree_view = self.env.ref('project.view_task_tree2').id
    #     form_view = self.env.ref('project.view_task_form2').id
    #     # pivot_view = self.env.ref('project.view_task_pivot').id
    #
    #     action = {
    #         'name': f'Tasks - {self.name}',
    #         'type': 'ir.actions.act_window',
    #         'model': 'ir.actions.act_window',
    #         'res_model': 'project.task',
    #         'view_mode': 'kanban,tree,form,pivot',
    #         # 'views': [
    #         #     (kanban_view, 'kanban'),
    #         #     (tree_view, 'tree'),
    #         #     (form_view, 'form'),
    #         #     # (pivot_view, 'pivot')
    #         # ],
    #         'domain': [('id', 'in', tasks.ids)],
    #         'context': {
    #             'default_project_id': self.id,
    #             'search_default_group_by_user': 1,
    #             'search_default_project_id': self.id,
    #             # Force context update
    #             'force_update_context': True,
    #             # Clear any possible conflicting context
    #             'group_by': None,
    #             'pivot_row_groupby': ['user_id'],
    #         },
    #         'target': 'current',
    #     }
    #     print(action)
    #     return action

        # return {
        #     'name': f'Tasks - {self.name}',
        #     'type': 'ir.actions.act_window',
        #     'model': 'ir.actions.act_window',
        #     'res_model': 'project.task',
        #     'view_mode': 'kanban,tree,form,pivot',
        #     'views': [
        #         (kanban_view, 'kanban'),
        #         (tree_view, 'tree'),
        #         (form_view, 'form'),
        #         # (pivot_view, 'pivot')
        #     ],
        #     'domain': [('id', 'in', tasks.ids)],
        #     'context': {
        #         'default_project_id': self.ids[0],
        #         'search_default_group_by_user': 1,
        #         'search_default_project_id': self.id,
        #         # Force context update
        #         'force_update_context': True,
        #         # Clear any possible conflicting context
        #         'group_by': None,
        #         'pivot_row_groupby': ['user_id'],
        #     },
        #     'target': 'current',
        # }


    def action_reset_pid(self):
        self._reassign_all_project_pids()

    @api.depends('task_ids.amount', 'task_ids.period', 'task_ids.active')
    def _compute_contract_amount(self):
        Task = self.env['project.task'].with_context(prefetch_fields=False)
        for rec in self:
            task_ids = Task.search([
                ('project_id', '=', rec.id)
            ])
            amount = 0
            amount_monthly = 0.0
            amount_quarterly = 0.0
            amount_year = 0.0
            invoice_value = 0.0
            for task_id in task_ids:
                amount += task_id.amount or 0.0
                amount_monthly += getattr(task_id, 'amount_monthly_value', 0.0) or 0.0
                amount_quarterly += getattr(task_id, 'amount_quarterly_value', 0.0) or 0.0
                amount_year += task_id.amount_per_year or 0.0
                invoice_value += getattr(task_id, 'invoice_value', 0.0) or 0.0
            rec.contract_amount = amount
            rec.amount_monthly_value = amount_monthly
            rec.amount_quarterly_value = amount_quarterly
            rec.amount_per_year = amount_year
            rec.invoice_value = invoice_value

    @api.depends('invoice_value', 'amount_paid')
    def _compute_amount_due(self):
        for rec in self:
            rec.amount_due = max((rec.invoice_value or 0.0) - (rec.amount_paid or 0.0), 0.0)

    @api.model_create_multi
    def create(self, vals_list):
        records = super(Project, self).create(vals_list)
        for rec in records:
            if rec._is_legacy_or_missing_project_pid(rec.project_pid):
                sequence_date = rec._initiation_date_from_create_date()
                pid = rec._next_project_pid(sequence_date)
                if not pid:
                    year = sequence_date.year
                    year_suffix = year % 100
                    existing_count = self.search_count([
                        ('id', '!=', rec.id),
                        ('project_pid', '=like', 'PID-%d/%%' % year_suffix),
                    ])
                    pid = self._format_project_pid(sequence_date, existing_count + 1)
                rec.project_pid = pid
            updates = {}
            initiation = rec.project_initiation_date or rec._initiation_date_from_create_date()
            if not rec.project_initiation_date:
                updates['project_initiation_date'] = initiation
            if not rec.project_start_date:
                updates['project_start_date'] = initiation
            if not rec.project_end_date:
                updates['project_end_date'] = initiation + relativedelta(years=1)
            if updates:
                rec.write(updates)
        return records

    def _compute_expenses(self):
        Move = self.env['account.move']
        AnalyticLine = self.env['account.analytic.line']
        for rec in self:
            bill_total = sum(Move.search([
                ('project_id', '=', rec.id),
                ('move_type', '=', 'in_invoice'),
                ('state', 'in', ('posted', 'draft')),
            ]).mapped('amount_untaxed'))
            if bill_total:
                rec.expenses = bill_total
            elif rec.analytic_account_id:
                lines = AnalyticLine.search([('account_id', '=', rec.analytic_account_id.id)])
                rec.expenses = abs(sum(line.amount for line in lines if line.amount < 0))
            else:
                rec.expenses = 0.0

    def _compute_sales(self):
        Move = self.env['account.move']
        AnalyticLine = self.env['account.analytic.line']
        for rec in self:
            invoice_total = sum(Move.search([
                ('project_id', '=', rec.id),
                ('move_type', '=', 'out_invoice'),
                ('state', 'in', ('posted', 'draft')),
            ]).mapped('amount_untaxed'))
            if invoice_total:
                rec.sales = invoice_total
            elif rec.analytic_account_id:
                lines = AnalyticLine.search([('account_id', '=', rec.analytic_account_id.id)])
                rec.sales = sum(line.amount for line in lines if line.amount > 0)
            else:
                rec.sales = 0.0

    def _compute_analytic(self):
        for rec in self:
            if rec.sales or rec.expenses:
                rec.count_analytic_amount = (rec.sales or 0.0) - (rec.expenses or 0.0)
                continue
            if not rec.analytic_account_id:
                rec.count_analytic_amount = 0.0
                continue
            lines = self.env['account.analytic.line'].search([
                ('account_id', '=', rec.analytic_account_id.id),
            ])
            rec.count_analytic_amount = sum(line.amount for line in lines)


    def action_analytic(self):
        domain = [('account_id', '=', self.analytic_account_id.id)]
        return {
            'name': "Cost Center/Analytics",
            'type': 'ir.actions.act_window',
            'view_mode': 'tree',
            'res_model': 'account.analytic.line',
            'view_id': self.env.ref('analytic.view_account_analytic_line_tree').id,
            'domain': domain,
            'context': {'group_by': 'general_account_id'},
        }

    def action_invoices(self):
        self.ensure_one()
        moves = self.env['account.move'].search(self._project_invoice_domain())
        return {
            'name': _("Invoices"),
            'type': 'ir.actions.act_window',
            'view_mode': 'tree,form',
            'res_model': 'account.move',
            'domain': [('id', 'in', moves.ids)],
            'context': {
                'default_move_type': 'out_invoice',
                'default_project_id': self.id,
                'create': False,
            },
            'target': 'current',
        }

    def action_bills(self):
        self.ensure_one()
        moves = self.env['account.move'].search(self._project_bill_domain())
        return {
            'name': _("Bills"),
            'type': 'ir.actions.act_window',
            'view_mode': 'tree,form',
            'res_model': 'account.move',
            'domain': [('id', 'in', moves.ids)],
            'context': {
                'default_move_type': 'in_invoice',
                'default_project_id': self.id,
                'create': False,
            },
            'target': 'current',
        }

    @api.model
    def default_get(self, fields):
        vals = super(Project, self).default_get(fields)
        if 'allow_billable' in self._fields and ('allow_billable' in fields or not fields):
            vals['allow_billable'] = True
        return vals
