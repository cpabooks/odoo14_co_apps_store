# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class BudgetInProgressLine(models.Model):
    _name = 'budget.in.progress.line'
    _description = 'Budget In Progress Task Line'
    _order = 'sequence, id'

    _month_keys = [
        'jan', 'feb', 'mar', 'apr', 'may', 'jun',
        'jul', 'aug', 'sep', 'oct', 'nov', 'dec',
    ]

    mis_id = fields.Many2one('mis.budget', 'MIS Budget', ondelete='cascade')
    sequence = fields.Integer(string='Sequence', default=10)
    display_type = fields.Selection(
        [('line_section', 'Section')],
        default=False,
        string='Display Type',
    )
    name = fields.Char(string='Section / Task')
    line_selected = fields.Boolean(string='Select', default=False)
    user_id = fields.Many2one('res.users', string='Assigned To')
    task_id = fields.Many2one(
        'project.task',
        string='Task',
        ondelete='cascade',
        index=True,
    )
    task_status = fields.Char(string='Status', index=True)
    scope_name = fields.Char(string='Scope')
    task_contract_amount = fields.Float(string='Cont. Amount', digits=(16, 0))
    date_start = fields.Date(string='Start Date')
    date_end = fields.Date(string='End Date')
    date_deadline = fields.Date(string='Due Date')

    budget_cy_jan = fields.Float('JAN', digits=(16, 0))
    budget_cy_feb = fields.Float('FEB', digits=(16, 0))
    budget_cy_mar = fields.Float('MAR', digits=(16, 0))
    budget_cy_apr = fields.Float('APR', digits=(16, 0))
    budget_cy_may = fields.Float('MAY', digits=(16, 0))
    budget_cy_jun = fields.Float('JUN', digits=(16, 0))
    budget_cy_jul = fields.Float('JUL', digits=(16, 0))
    budget_cy_aug = fields.Float('AUG', digits=(16, 0))
    budget_cy_sep = fields.Float('SEP', digits=(16, 0))
    budget_cy_oct = fields.Float('OCT', digits=(16, 0))
    budget_cy_nov = fields.Float('NOV', digits=(16, 0))
    budget_cy_dec = fields.Float('DEC', digits=(16, 0))
    budget_cy_total = fields.Float(
        'Total',
        compute='_compute_totals',
        store=True,
        compute_sudo=True,
        digits=(16, 0),
    )
    activity_count = fields.Integer(
        string='Acts',
        compute='_compute_activity_count',
        help='Number of mail.activity records under this task. Click to open them.',
    )

    @api.depends(
        'budget_cy_jan', 'budget_cy_feb', 'budget_cy_mar', 'budget_cy_apr',
        'budget_cy_may', 'budget_cy_jun', 'budget_cy_jul', 'budget_cy_aug',
        'budget_cy_sep', 'budget_cy_oct', 'budget_cy_nov', 'budget_cy_dec',
    )
    def _compute_totals(self):
        for rec in self:
            rec.budget_cy_total = sum(
                getattr(rec, 'budget_cy_%s' % month) or 0.0
                for month in self._month_keys
            )

    @api.model
    def _activity_domain_for_tasks(self, task_ids):
        if not task_ids:
            return [('id', '=', False)]
        Activity = self.env['mail.activity']
        if 'task_id' in Activity._fields:
            return [
                '|',
                '&', ('res_model', '=', 'project.task'), ('res_id', 'in', task_ids),
                ('task_id', 'in', task_ids),
            ]
        return [('res_model', '=', 'project.task'), ('res_id', 'in', task_ids)]

    def _activity_task_ids(self):
        self.ensure_one()
        if not self.display_type:
            return self.task_id.ids
        task_ids = []
        start = False
        lines = self.mis_id.in_progress_line_ids.sorted(
            lambda l: (l.sequence or 0, l.id or 0)
        )
        for line in lines:
            if line == self:
                start = True
                continue
            if start and line.display_type:
                break
            if start and line.task_id:
                task_ids.append(line.task_id.id)
        return task_ids

    @api.depends('task_id', 'display_type', 'mis_id', 'sequence')
    def _compute_activity_count(self):
        Activity = self.env['mail.activity'].with_context(active_test=False)
        budgets = self.mapped('mis_id')
        all_lines = budgets.mapped('in_progress_line_ids') | self
        data = all_lines.filtered(lambda l: not l.display_type and l.task_id)
        task_ids = data.mapped('task_id').ids
        counts = {tid: 0 for tid in task_ids}
        if task_ids:
            seen_acts = set()
            for act in Activity.search(self._activity_domain_for_tasks(task_ids)):
                if act.id in seen_acts:
                    continue
                seen_acts.add(act.id)
                tids = set()
                if act.res_model == 'project.task' and act.res_id:
                    tids.add(act.res_id)
                if 'task_id' in act._fields and act.task_id:
                    tids.add(act.task_id.id)
                for tid in tids:
                    if tid in counts:
                        counts[tid] += 1
        for rec in self:
            if not rec.display_type:
                rec.activity_count = (
                    counts.get(rec.task_id.id, 0) if rec.task_id else 0
                )
                continue
            total = 0
            start = False
            lines = rec.mis_id.in_progress_line_ids.sorted(
                lambda l: (l.sequence or 0, l.id or 0)
            ) if rec.mis_id else rec.browse()
            for line in lines:
                if line == rec:
                    start = True
                    continue
                if start and line.display_type:
                    break
                if start and line.task_id:
                    total += counts.get(line.task_id.id, 0)
            rec.activity_count = total

    def write(self, vals):
        records = self.exists()
        if not records:
            return True
        return super(BudgetInProgressLine, records).write(vals)

    def action_open_task_activities(self):
        """Drill down from Acts count to all activities of the task (or group)."""
        self.ensure_one()
        task_ids = self._activity_task_ids()
        if not task_ids:
            return False
        domain = self._activity_domain_for_tasks(task_ids)
        if self.task_id:
            name = _('Activities — %s') % (
                self.task_id.display_name or self.task_id.name or ''
            )
        else:
            name = _('Activities — %s') % (self.name or _('Group'))
        ctx = {
            'active_test': False,
            'default_res_model': 'project.task',
        }
        if self.task_id:
            ctx['default_task_id'] = self.task_id.id
            ctx['default_res_id'] = self.task_id.id
        action = {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': 'mail.activity',
            'view_mode': 'tree,form',
            'views': [(False, 'tree'), (False, 'form')],
            'domain': domain,
            'target': 'current',
            'context': ctx,
        }
        xml_action = self.env.ref(
            'co_erp_tally.mail_activity_all_action',
            raise_if_not_found=False,
        )
        if xml_action:
            result = xml_action.read()[0]
            result['name'] = name
            result['domain'] = domain
            result['context'] = ctx
            result['target'] = 'current'
            return result
        return action

    @api.model
    def _scope_name_from_task(self, task):
        """L3 Task Scope name (no hard depend on erp.service.contract.scope)."""
        if not task:
            return ''
        scope = False
        if 'contract_scope_id' in task._fields:
            scope = task.contract_scope_id
        elif 'scope_id' in task._fields:
            scope = task.scope_id
        if scope:
            return (scope.display_name or scope.name or '').strip()
        return ''

    @api.model
    def _cont_amount_from_task(self, task, income_line=None):
        """Per-invoice Cont. Amount, not the 12-month yearly total."""
        if task:
            amount = (
                getattr(task, 'service_amount', 0.0)
                or getattr(task, 'amount', 0.0)
                or getattr(task, 'service_monthly_amount', 0.0)
                or 0.0
            )
            if amount:
                return amount
        if income_line:
            return getattr(income_line, 'task_contract_amount', 0.0) or 0.0
        return 0.0

    @api.model
    def _dates_from_task(self, task):
        """Start / End / Due from the task (optional extra date fields allowed)."""
        start = False
        end = False
        due = False
        if not task:
            return start, end, due
        due = task.date_deadline or False
        for fname in ('start_date', 'date_start', 'planned_date_begin'):
            if fname in task._fields and task[fname]:
                start = fields.Date.to_date(task[fname])
                break
        if not start and task.create_date:
            start = fields.Date.to_date(task.create_date)
        for fname in ('end_date', 'date_end', 'planned_date_end'):
            if fname in task._fields and task[fname]:
                end = fields.Date.to_date(task[fname])
                break
        if not end:
            end = due
        return start, end, due

