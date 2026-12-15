# -*- coding: utf-8 -*-
"""L4 Manual Budgeting (Abdus 2026-11-22).

Hand-kept budget with no link to contracts, customers, expenses or invoices: only names and
amounts. Income lines are grouped by scope, expense lines by expense type, shown like L2
(Monthly Expenses Table) for 6 months (default: from the first day of last month).

- Fetch from Actual: copies the L1 Monthly Master Table (income, scope-wise) and the L2 Monthly
  Expenses Table (expense-type-wise) as they are, 12 months from Period Start, replacing the
  manual data. No frequency logic.
- Edit Lines: add / change / delete lines and month amounts, then Save.
- Frequency on a line (with Amount and Start Month) fills the next months automatically, up to
  12 months: Monthly, Quarterly (every 3), Half-yearly (every 6), Yearly / One time (once).
"""
import base64
import io
import re
from datetime import date
from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import html_escape

_FREQ_STEP = {'monthly': 1, 'quarterly': 3, 'half_yearly': 6, 'yearly': 12, 'one_time': 12,
              'stagger_1': 3, 'stagger_2': 3, 'stagger_3': 3}
_MONTH_FIELDS = ['m%d' % i for i in range(1, 13)]


def _first_day(value):
    value = fields.Date.to_date(value) if value else fields.Date.today()
    return value.replace(day=1)


class ErpServiceManualBudgetGroup(models.Model):
    """Scope (income) / Expense Type (expense) names for the Manual Budgeting dropdown.
    Own list: seeded from the scope and expense type names, no link to them."""
    _name = 'erp.service.manual.budget.group'
    _description = 'Manual Budget Scope / Expense Type'
    _order = 'section desc, name'

    name = fields.Char(required=True)
    section = fields.Selection([('income', 'Income'), ('expense', 'Expense')], required=True, default='income')

    _sql_constraints = [('section_name_uniq', 'unique(section, name)', 'This name already exists.')]

    @api.model
    def _cpa_get(self, section, name):
        name = (name or '').strip() or _('No Scope')
        group = self.search([('section', '=', section), ('name', '=', name)], limit=1)
        return group or self.create({'section': section, 'name': name})

    @api.model
    def _cpa_seed(self):
        """Groups for every scope / expense type name and every existing manual line."""
        names = set()
        if 'erp.service.contract.scope' in self.env:
            names |= {('income', n) for n in self.env['erp.service.contract.scope'].sudo().with_context(
                active_test=False).search([]).mapped('name') if n}
        if 'erp.service.expense.type' in self.env:
            names |= {('expense', n) for n in self.env['erp.service.expense.type'].sudo().with_context(
                active_test=False).search([]).mapped('name') if n}
        Line = self.env['erp.service.manual.budget.line'].sudo()
        for line in Line.search([]):
            names.add((line.section, line.group_name))
        for section, name in names:
            self._cpa_get(section, name)
        for line in Line.search([('group_id', '=', False)]):
            line.group_id = self._cpa_get(line.section, line.group_name)
        return True


class ErpServiceManualBudgetLine(models.Model):
    _name = 'erp.service.manual.budget.line'
    _description = 'Manual Budget Line'
    _order = 'section desc, group_name, sequence, name, id'

    section = fields.Selection([('income', 'Income'), ('expense', 'Expense')], string='Income / Expense',
                               required=True, default='income')
    group_id = fields.Many2one('erp.service.manual.budget.group', string='Scope / Expense Type',
                               ondelete='restrict', help='Pick from the list or type a new name to add it.')
    group_name = fields.Char(string='Scope / Expense Type (text)', required=True,
                             help='Income: scope (e.g. AMC, VAT Filing). Expense: expense type (e.g. GT Abu Dhabi Expenses).')
    name = fields.Char(string='Customer / Expense Name', required=True)
    # Edit Lines column: the ERP dark list stretch sets any 'name' column to width auto, which
    # collapses it to 0 when the list has many month columns. Same value under another name.
    line_label = fields.Char(string='Customer / Expense Name', related='name', readonly=False)
    task_name = fields.Char(string='Task / Expense Name', help='Income: task / order name. Expense: expense name.')
    partner_name = fields.Char(string='Customer / Vendor')
    source = fields.Char(string='Fetched From', readonly=True,
                         help='Where Fetch from Actual found this line (no link is kept).')
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    amount_ids = fields.One2many('erp.service.manual.budget.amount', 'line_id', string='Month Amounts')
    frequency = fields.Selection([
        ('monthly', 'Monthly'), ('quarterly', 'Quarterly'), ('half_yearly', 'Half Yearly'),
        ('yearly', 'Yearly'), ('one_time', 'One Time'),
        ('stagger_1', 'Stagger 1'), ('stagger_2', 'Stagger 2'), ('stagger_3', 'Stagger 3'),
    ], string='Frequency', help='With Amount and Start Month: fills the months automatically, up to 12 months.')
    freq_amount = fields.Float(string='Amount')
    freq_start = fields.Date(string='Start Month')
    note = fields.Text(string='Note', help='Note for the whole line (Task / Expense Name).')
    amount_total = fields.Float(string='Total (all months)', compute='_compute_amount_total')

    @api.depends('amount_ids.amount')
    def _compute_amount_total(self):
        for line in self:
            line.amount_total = sum(line.amount_ids.mapped('amount'))

    # month cells for the Edit Lines list: m1 = Period Start month (context cpa_budget_start)
    m1 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m2 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m3 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m4 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m5 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m6 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m7 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m8 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m9 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m10 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m11 = fields.Float(compute='_compute_months', inverse='_inverse_months')
    m12 = fields.Float(compute='_compute_months', inverse='_inverse_months')

    @api.model
    def read_group(self, domain, fields, groupby, offset=0, limit=None, orderby=False, lazy=True):
        """Edit Lines grouped: month sums on the group rows (month cells are computed per Period
        Start, so the database cannot add them) and Income shown before Expense."""
        names = [f.split(':')[0] for f in fields]
        base = [f for f in fields if f.split(':')[0] not in _MONTH_FIELDS]
        res = super().read_group(domain, base, groupby, offset=offset, limit=limit, orderby=orderby, lazy=lazy)
        wanted = [f for f in _MONTH_FIELDS if f in names]
        if wanted:
            for group in res:
                lines = self.search(group.get('__domain', domain))
                for fname in wanted:
                    group[fname] = sum(lines.mapped(fname))
        first = groupby[0] if isinstance(groupby, (list, tuple)) and groupby else groupby
        if first == 'section':
            res.sort(key=lambda g: 0 if g.get('section') == 'income' else 1)
        return res

    @api.model
    def _cpa_budget_start(self):
        start = self.env.context.get('cpa_budget_start')
        if start:
            return _first_day(start)
        return (fields.Date.context_today(self) + relativedelta(months=-1)).replace(day=1)

    @api.depends('amount_ids.amount', 'amount_ids.month')
    @api.depends_context('cpa_budget_start')
    def _compute_months(self):
        start = self._cpa_budget_start()
        months = [start + relativedelta(months=i) for i in range(12)]
        for line in self:
            by_month = defaultdict(float)
            for amount in line.amount_ids:
                by_month[_first_day(amount.month)] += amount.amount
            for index, fname in enumerate(_MONTH_FIELDS):
                line[fname] = by_month.get(months[index], 0.0)

    def _inverse_months(self):
        start = self._cpa_budget_start()
        for line in self:
            for index, fname in enumerate(_MONTH_FIELDS):
                line._cpa_set_month(start + relativedelta(months=index), line[fname])

    def _cpa_set_month(self, month, value):
        self.ensure_one()
        month = _first_day(month)
        existing = self.amount_ids.filtered(lambda a: _first_day(a.month) == month)
        noted = existing.filtered('note')[:1]
        if existing:
            if value:
                keep = noted or existing[0]
                keep.amount = value
                (existing - keep).unlink()
            elif noted:  # amount cleared: the month note stays
                noted.amount = 0.0
                (existing - noted).unlink()
            else:
                existing.unlink()
        elif value:
            self.env['erp.service.manual.budget.amount'].create({'line_id': self.id, 'month': month, 'amount': value})

    def _cpa_set_note(self, month, note):
        """Note of one month cell (kept on the month amount; a note alone keeps an empty month)."""
        self.ensure_one()
        month = _first_day(month)
        note = (note or '').strip()
        existing = self.amount_ids.filtered(lambda a: _first_day(a.month) == month)
        if existing:
            keep = existing.filtered('amount')[:1] or existing[0]
            keep.note = note or False
            (existing - keep).filtered(lambda a: not a.amount).unlink()
            if not note and not keep.amount:
                keep.unlink()
        elif note:
            self.env['erp.service.manual.budget.amount'].create(
                {'line_id': self.id, 'month': month, 'amount': 0.0, 'note': note})

    # ---- called from the Manual Budgeting table (type in the cells) ----
    @api.model
    def cpa_set_month_amount(self, line_id, month, amount):
        line = self.browse(int(line_id)).exists()
        if not line:
            return False
        try:
            value = float(str(amount).replace(',', '').strip() or 0.0)
        except ValueError:
            value = 0.0
        line._cpa_set_month(fields.Date.to_date(month), value)
        return True

    @api.model
    def cpa_set_frequency(self, line_id, frequency, period_start):
        """Frequency from the table: repeat the first amount of the period (up to 12 months)."""
        line = self.browse(int(line_id)).exists()
        if not line:
            return False
        if not frequency:
            line.with_context(cpa_no_freq_apply=True).write({'frequency': False})
            return True
        start = _first_day(period_start)
        first = line.amount_ids.filtered(lambda a: a.amount and _first_day(a.month) >= start).sorted('month')[:1]
        line.write({'frequency': frequency, 'freq_amount': first.amount if first else line.freq_amount or 0.0,
                    'freq_start': _first_day(first.month) if first else start})
        return True

    @api.model
    def cpa_save_changes(self, changes, period_start):
        """Save button of the table. An amount repeats forward as per the row frequency (up to 12 months)."""
        start = _first_day(fields.Date.to_date(period_start) or fields.Date.context_today(self))
        end = start + relativedelta(months=12)
        for change in changes or []:
            kind, line_id = change.get('type'), int(change.get('line') or 0)
            if kind == 'amount':
                line = self.browse(line_id).exists()
                if not line:
                    continue
                try:
                    value = float(str(change.get('value') or 0).replace(',', '').strip() or 0.0)
                except ValueError:
                    value = 0.0
                month = _first_day(fields.Date.to_date(change.get('month')))
                line._cpa_set_month(month, value)
                step = _FREQ_STEP.get(change.get('freq') or '')
                if value and step and step < 12:
                    nxt = month + relativedelta(months=step)
                    while nxt < end:
                        line._cpa_set_month(nxt, value)
                        nxt += relativedelta(months=step)
            elif kind == 'freq':
                # the screen already sends every month spread as per the new frequency (amount changes)
                line = self.browse(line_id).exists()
                if line:
                    line.with_context(cpa_no_freq_apply=True).write({'frequency': change.get('value') or False})
            elif kind == 'field':
                self.cpa_set_line_field(line_id, change.get('field'), change.get('value'))
            elif kind == 'note':
                line = self.browse(line_id).exists()
                if line and change.get('month'):
                    line._cpa_set_note(fields.Date.to_date(change.get('month')), change.get('value'))
        return True

    @api.model
    def _cpa_is_group_name(self, section, value):
        """True when the text is an expense type / scope (e.g. 'GT Office Expenses'), not a task / expense name."""
        text = (value or '').strip().lower()
        if not text or text == '-':
            return False
        if section == 'expense' and re.match(r'^gt(\s|$)', text):
            return True
        key = lambda v: re.sub(r'^gt\s+', '', (v or '').strip().lower())
        names = self.env['erp.service.manual.budget.group'].sudo().search([('section', '=', section)]).mapped('name')
        return key(text) in {key(n) for n in names}

    @api.model
    def _cpa_clean_task(self, section, task, fallback):
        """Task / expense name, never the type: a type falls back to the customer / vendor name."""
        return (fallback or '-') if self._cpa_is_group_name(section, task) else task

    def _cpa_check_task(self, section, value):
        if self._cpa_is_group_name(section, value):
            raise UserError(_('"%s" is %s, not a name. Put it in the %s column.') % (
                value, _('an expense type') if section == 'expense' else _('a scope'),
                _('Expense Type') if section == 'expense' else _('Scope')))

    @api.model
    def cpa_set_line_field(self, line_id, field, value):
        """Task / Expense Name, Customer / Vendor or Scope / Expense Type typed or picked in the table."""
        line = self.browse(int(line_id)).exists()
        if not line:
            return False
        value = (value or '').strip()
        if field == 'task_name':
            self._cpa_check_task(line.section, value)
            line.write({'task_name': value or '-'})
        elif field == 'partner_name':
            line.write({'partner_name': value or '-', 'name': value or line.name})
        elif field == 'group':
            group = self.env['erp.service.manual.budget.group']._cpa_get(line.section, value)
            line.write({'group_id': group.id})
        else:
            return False
        return True

    @api.model
    def cpa_add_line(self, section, group, name, task=False):
        section = section if section in ('income', 'expense') else 'income'
        name, task = (name or '').strip(), (task or '').strip()
        if not name and not task:
            return False
        self._cpa_check_task(section, task)
        return self.create({'section': section, 'group_name': (group or '').strip() or _('No Scope'),
                            'name': name or task, 'partner_name': name, 'task_name': task}).id

    def _cpa_apply_frequency(self):
        """Fill up to 12 months from Start Month as per Frequency (months between are cleared)."""
        for line in self:
            if not line.frequency or not line.freq_start:
                continue
            step = _FREQ_STEP[line.frequency]
            start = _first_day(line.freq_start)
            for index in range(12):
                value = line.freq_amount if index % step == 0 else 0.0
                if line.frequency in ('yearly', 'one_time') and index:
                    value = 0.0
                line._cpa_set_month(start + relativedelta(months=index), value)

    @api.onchange('group_id')
    def _onchange_group_id(self):
        for line in self:
            if line.group_id:
                line.group_name = line.group_id.name
                line.section = line.group_id.section

    @api.model
    def _cpa_group_vals(self, vals):
        Group = self.env['erp.service.manual.budget.group']
        if vals.get('group_id'):
            vals['group_name'] = Group.browse(vals['group_id']).name
        elif vals.get('group_name') and 'group_id' not in vals:
            vals['group_id'] = Group._cpa_get(vals.get('section') or 'income', vals['group_name']).id
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._cpa_group_vals(dict(vals)) for vals in vals_list]
        lines = super().create(vals_list)
        lines.filtered(lambda l: l.frequency and l.freq_start)._cpa_apply_frequency()
        return lines

    def write(self, vals):
        if 'group_id' in vals and vals.get('group_id'):
            vals = dict(vals, group_name=self.env['erp.service.manual.budget.group'].browse(vals['group_id']).name)
        res = super().write(vals)
        if {'frequency', 'freq_amount', 'freq_start'} & set(vals) and not self.env.context.get('cpa_no_freq_apply'):
            self._cpa_apply_frequency()
        return res

    def name_get(self):
        return [(line.id, '%s (%s)' % (line.name or '-', line.group_name or '-')) for line in self]

    @api.model
    def fields_view_get(self, view_id=None, view_type='form', toolbar=False, submenu=False):
        """Edit Lines list: month columns titled with the real months of the Period Start."""
        res = super().fields_view_get(view_id=view_id, view_type=view_type, toolbar=toolbar, submenu=submenu)
        if view_type == 'tree':
            start = self._cpa_budget_start()
            for index, fname in enumerate(_MONTH_FIELDS):
                if fname in res.get('fields', {}):
                    res['fields'][fname]['string'] = (start + relativedelta(months=index)).strftime('%b %y')
        return res


class ErpServiceManualBudgetAmount(models.Model):
    _name = 'erp.service.manual.budget.amount'
    _description = 'Manual Budget Month Amount'
    _order = 'month, id'

    line_id = fields.Many2one('erp.service.manual.budget.line', required=True, ondelete='cascade', index=True)
    month = fields.Date(string='Month', required=True, index=True)
    amount = fields.Float(string='Amount')
    note = fields.Text(string='Note')
    month_label = fields.Char(string='Month Name', compute='_compute_month_label')

    @api.depends('month')
    def _compute_month_label(self):
        for rec in self:
            rec.month_label = rec.month.strftime('%b %Y') if rec.month else ''


class ErpServiceManualBudgetWizard(models.TransientModel):
    """Same screen and table look as L2 (Monthly Expenses Table), on the manual budget data."""
    _name = 'erp.service.manual.budget.wizard'
    _inherit = 'erp.service.monthly.billing.wizard'
    _description = 'Manual Budgeting'

    _CPA_BUDGET_MONTHS = 6  # default span: Period Start (first day of last month) + 6 months
    _CPA_MAX_MONTHS = 24

    def _cpa_default_period_end(self):
        start = (fields.Date.context_today(self) + relativedelta(months=-1)).replace(day=1)
        return start + relativedelta(months=self._CPA_BUDGET_MONTHS, days=-1)

    period_end = fields.Date(string='Period End', default=_cpa_default_period_end,
                             help='Last month shown in the tables (default: 6 months from Period Start). Max 24 months.')

    def _cpa_nmonths(self):
        wiz = self[:1]
        if not wiz or not wiz.period_start or not wiz.period_end:
            return self._CPA_BUDGET_MONTHS
        start, end = _first_day(wiz.period_start), _first_day(wiz.period_end)
        count = (end.year - start.year) * 12 + end.month - start.month + 1
        return max(1, min(count, self._CPA_MAX_MONTHS))

    @api.onchange('period_start')
    def _onchange_cpa_period_start(self):
        for wiz in self:
            if wiz.period_start and (not wiz.period_end or wiz.period_end < wiz.period_start):
                wiz.period_end = _first_day(wiz.period_start) + relativedelta(months=self._CPA_BUDGET_MONTHS, days=-1)

    @api.constrains('period_start', 'period_end')
    def _check_cpa_period_end(self):
        for wiz in self:
            if wiz.period_start and wiz.period_end and wiz.period_end < wiz.period_start:
                raise ValidationError(_('Period End must be on or after Period Start.'))

    def action_reset_period(self):
        self.write({'period_end': self._cpa_default_period_end()})
        return super().action_reset_period()

    def _cpa_set_period(self, start, end):
        self.ensure_one()
        self.write({'period_start': start, 'period_end': end})
        return self.action_apply()

    def action_period_last_12(self):
        """12 months up to last month (e.g. Nov 2025 - Oct 2026)."""
        this_month = fields.Date.context_today(self).replace(day=1)
        return self._cpa_set_period(this_month - relativedelta(months=12), this_month - relativedelta(days=1))

    def action_period_next_12(self):
        """12 months from next month (e.g. Dec 2026 - Nov 2027)."""
        start = fields.Date.context_today(self).replace(day=1) + relativedelta(months=1)
        return self._cpa_set_period(start, start + relativedelta(months=12, days=-1))

    def action_period_last_year(self):
        """Last calendar year, Jan - Dec (e.g. 2025)."""
        year = fields.Date.context_today(self).year - 1
        return self._cpa_set_period(date(year, 1, 1), date(year, 12, 31))

    def action_period_next_year(self):
        """Next calendar year, Jan - Dec (e.g. 2027)."""
        year = fields.Date.context_today(self).year + 1
        return self._cpa_set_period(date(year, 1, 1), date(year, 12, 31))

    def action_export_xlsx(self):
        """Excel of what the screen shows: Income, Expenses and Net for Period Start - End (filters kept)."""
        self.ensure_one()
        try:
            import xlsxwriter
        except ImportError as exc:
            raise UserError(_('xlsxwriter is required to export Excel files.')) from exc
        months = self._month_slots()
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {'in_memory': True})
        f_title = book.add_format({'bold': True, 'font_size': 14})
        f_head = book.add_format({'bold': True, 'bg_color': '#1F2937', 'font_color': '#FFFFFF', 'border': 1})
        f_head_num = book.add_format({'bold': True, 'bg_color': '#1F2937', 'font_color': '#FFFFFF', 'border': 1, 'align': 'right'})
        f_group = book.add_format({'bold': True, 'bg_color': '#FEF3C7', 'border': 1})
        f_group_num = book.add_format({'bold': True, 'bg_color': '#FEF3C7', 'border': 1, 'num_format': '#,##0.00'})
        f_cell = book.add_format({'border': 1})
        f_num = book.add_format({'border': 1, 'num_format': '#,##0.00'})
        f_total = book.add_format({'bold': True, 'bg_color': '#D1FAE5', 'border': 1})
        f_total_num = book.add_format({'bold': True, 'bg_color': '#D1FAE5', 'border': 1, 'num_format': '#,##0.00'})
        period = '%s - %s' % (months[0]['start'].strftime('%d/%m/%Y'), months[-1]['end'].strftime('%d/%m/%Y'))
        month_heads = [m['start'].strftime('%b %Y') for m in months]
        totals = {}

        def num(value):
            return round(value, 2) or ''

        for section, sheet_name in (('income', _('Income')), ('expense', _('Expenses'))):
            labels = self._CPA_LABELS[section]
            ws = book.add_worksheet(sheet_name)
            ws.write(0, 0, '%s - %s (%s)' % (_('Manual Budgeting'), sheet_name, period), f_title)
            heads = [_('Sr.'), _(labels[0]), _(labels[1]), _(labels[2]), _(labels[3])]
            for col, text in enumerate(heads):
                ws.write(2, col, text, f_head)
            for i, text in enumerate(month_heads + [_('Total')]):
                ws.write(2, 5 + i, text, f_head_num)
            ws.set_column(0, 0, 5)
            ws.set_column(1, 2, 38)
            ws.set_column(3, 3, 26)
            ws.set_column(4, 4, 12)
            ws.set_column(5, 5 + len(months), 13)
            ws.freeze_panes(3, 2)
            row_no, serial, grand = 3, 0, self._empty_months()
            for scope, grows in self._cpa_group_rows(self._budget_rows(section)):
                grows = [r for r in grows if any(round(v, 2) for v in r['months']) or any(r.get('notes') or [])]
                if not grows:
                    continue
                sub = self._empty_months()
                for r in grows:
                    for i, v in enumerate(r['months']):
                        sub[i] += v
                        grand[i] += v
                ws.write(row_no, 0, '', f_group)
                ws.merge_range(row_no, 1, row_no, 4, scope, f_group)
                for i, v in enumerate(sub + [sum(sub)]):
                    ws.write(row_no, 5 + i, num(v), f_group_num)
                row_no += 1
                for r in grows:
                    serial += 1
                    freq = r.get('task') if r.get('task') != '-' else ''
                    for col, text in enumerate([serial, r.get('task_name') or '', r.get('partner_name') or '',
                                                r.get('group_plain') or '', freq or '']):
                        ws.write(row_no, col, text, f_cell)
                    for i, v in enumerate(list(r['months']) + [sum(r['months'])]):
                        ws.write(row_no, 5 + i, num(v), f_num)
                    if r.get('line_note'):
                        ws.write_comment(row_no, 1, r['line_note'])
                    for i, note in enumerate(r.get('notes') or []):
                        if note:
                            ws.write_comment(row_no, 5 + i, note)
                    row_no += 1
            ws.write(row_no, 0, '', f_total)
            ws.merge_range(row_no, 1, row_no, 4, _('Grand Total'), f_total)
            for i, v in enumerate(grand + [sum(grand)]):
                ws.write(row_no, 5 + i, num(v), f_total_num)
            totals[section] = grand

        ws = book.add_worksheet(_('Net'))
        ws.write(0, 0, '%s - %s (%s)' % (_('Manual Budgeting'), _('Net'), period), f_title)
        ws.write(2, 0, '', f_head)
        for i, text in enumerate(month_heads + [_('Total')]):
            ws.write(2, 1 + i, text, f_head_num)
        ws.set_column(0, 0, 28)
        ws.set_column(1, 1 + len(months), 13)
        ws.freeze_panes(3, 1)
        net = [totals['income'][i] - totals['expense'][i] for i in range(len(months))]
        for n, (label, values, fl, fn) in enumerate((
                (_('Total Income'), totals['income'], f_group, f_group_num),
                (_('Total Expenses'), totals['expense'], f_group, f_group_num),
                (_('Net (Income - Expenses)'), net, f_total, f_total_num))):
            ws.write(3 + n, 0, label, fl)
            for i, v in enumerate(values + [sum(values)]):
                ws.write(3 + n, 1 + i, num(v), fn)
        book.close()
        name = 'Manual_Budgeting_%s_%s.xlsx' % (months[0]['start'].strftime('%Y%m'), months[-1]['start'].strftime('%Y%m'))
        attachment = self.env['ir.attachment'].create({
            'name': name, 'type': 'binary', 'datas': base64.b64encode(output.getvalue()),
            'res_model': self._name, 'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {'type': 'ir.actions.act_url', 'url': '/web/content/%s?download=true' % attachment.id, 'target': 'self'}

    search_income_ids = fields.Many2many(
        'erp.service.manual.budget.line', 'erp_manual_budget_wiz_income_rel', 'wizard_id', 'line_id',
        string='Customer Name', domain=[('section', '=', 'income')],
        help='Pick customers to show only them (empty = all).')
    search_expense_ids = fields.Many2many(
        'erp.service.manual.budget.line', 'erp_manual_budget_wiz_expense_rel', 'wizard_id', 'line_id',
        string='Expense Name', domain=[('section', '=', 'expense')],
        help='Pick expense names to show only them (empty = all).')

    def _month_slots(self):
        self.ensure_one()
        start = _first_day(self.period_start)
        return [
            {
                'start': start + relativedelta(months=index),
                'end': start + relativedelta(months=index + 1, days=-1),
                'label': (start + relativedelta(months=index)).strftime('%b'),
            }
            for index in range(self._cpa_nmonths())
        ]

    def _empty_months(self):
        return [0.0 for _index in range(self._cpa_nmonths())]

    def _empty_details(self):
        return [[] for _index in range(self._cpa_nmonths())]

    def _report_title(self):
        return _('Manual Budgeting')

    def action_apply(self):
        action = super().action_apply()
        action['target'] = 'main'  # replace the screen: no growing breadcrumb on every save / Apply
        return action

    def _budget_rows(self, section):
        self.ensure_one()
        months = self._month_slots()
        Line = self.env['erp.service.manual.budget.line']
        lines = Line.search([('section', '=', section), ('company_id', 'in', [self.env.company.id, False])],
                            order='group_name, sequence, name, id')
        picked = self.search_income_ids if section == 'income' else self.search_expense_ids
        if picked:
            lines = lines & picked
        amounts = self.env['erp.service.manual.budget.amount'].search([
            ('line_id', 'in', lines.ids), ('month', '>=', months[0]['start']), ('month', '<=', months[-1]['end'])])
        per_line = defaultdict(lambda: self._empty_months())
        per_note = defaultdict(lambda: [''] * len(months))
        for amount in amounts:
            index = self._month_index(amount.month, months)
            if index is not False:
                per_line[amount.line_id.id][index] += amount.amount
                if amount.note:
                    old = per_note[amount.line_id.id][index]
                    per_note[amount.line_id.id][index] = (old + ' / ' if old else '') + amount.note.strip()
        rows = []
        freq_label = dict(Line._fields['frequency'].selection)
        rule_freq = self._cpa_rule_frequencies(section)
        task_freq = self._cpa_task_frequencies(lines) if section == 'income' else {}
        for line in lines:
            scope = line.group_name or _('No Scope')
            if section == 'income' and not scope.upper().startswith('GT '):
                scope = 'GT %s' % scope  # same look as the expense types (GT ...)
            rows.append({
                'scope': scope,
                'customer': line.name or '',
                'task_name': line.task_name or '',
                'partner_name': line.partner_name or line.name or '',
                'group_plain': line.group_name or '',
                'task': freq_label.get(line.frequency)
                        or task_freq.get(line.id)
                        or rule_freq.get((self._cpa_key(line.group_name), self._cpa_key(line.name)))
                        or rule_freq.get((self._cpa_key(line.group_name), None)) or '-',
                'project': line.source or '',
                'contract_id': False,
                'contract_url': '',
                'contract_line_ids': [],
                'forecast_line_ids': [],
                'months': list(per_line[line.id]),
                'notes': list(per_note[line.id]),
                'line_note': (line.note or '').strip(),
                # marker so the L2 grid keeps lines that are still all zero (amounts typed in the table)
                'details': [[{'amount': 1.0, 'cpa_keep': True}]] + [[] for _i in range(self._cpa_nmonths() - 1)],
                'line_id': line.id,
                'freq_code': line.frequency or '',
            })
        return rows

    def _cpa_task_frequencies(self, lines):
        """Income: Inv. Frequency of the task itself (VAT Filing = Stagger 1 / 2 / 3), matched by task name.
        Wins over the scope rule (the scope says One Time for VAT Filing)."""
        if 'project.task' not in self.env or 'stagger_type' not in self.env['project.task']._fields:
            return {}
        Task = self.env['project.task'].sudo().with_context(active_test=False)
        names_per_line = {line.id: [n.strip() for n in (line.task_name or '').split(';') if n.strip() not in ('', '-')]
                          for line in lines}
        names = {n for ns in names_per_line.values() for n in ns}
        if not names:
            return {}
        labels = dict(Task._fields['stagger_type']._description_selection(self.env))
        per_name = {}
        for task in Task.search([('name', 'in', list(names)), ('stagger_type', '!=', False)], order='id desc'):
            per_name.setdefault(task.name.strip(), labels.get(task.stagger_type))
        result = {}
        for line_id, ns in names_per_line.items():
            for n in ns:
                if per_name.get(n):
                    result[line_id] = per_name[n]
                    break
        return result

    @staticmethod
    def _cpa_key(value):
        name = (value or '').strip()
        parts = name.split('_', 1)
        if len(parts) == 2 and parts[0].isdigit():
            name = parts[1]
        return name.strip().lower()

    def _cpa_rule_frequencies(self, section):
        """Frequency shown per line: income = the scope rule (Inv. Frequency of the scope);
        expense = the SPT expense item of that expense type / name. A frequency set on the
        manual line itself wins."""
        result = {}
        if section == 'income' and 'erp.service.contract.scope' in self.env:
            Scope = self.env['erp.service.contract.scope'].sudo()
            labels = dict(Scope._fields['default_invoice_frequency']._description_selection(self.env))
            for scope in Scope.with_context(active_test=False).search([]):
                if scope.default_invoice_frequency:
                    result[(self._cpa_key(scope.name), None)] = labels.get(scope.default_invoice_frequency)
        elif section == 'expense' and 'erp.service.spt.line' in self.env:
            SptLine = self.env['erp.service.spt.line'].sudo()
            months = self._month_slots()
            lines = SptLine.search([('item_id', '!=', False), ('service_date', '>=', months[0]['start'] - relativedelta(months=12)),
                                    ('service_date', '<=', months[-1]['end'])])
            labels = dict(self.env['erp.service.spt.item']._fields['frequency']._description_selection(self.env))
            for sl in lines:
                if not sl.item_id.frequency:
                    continue
                group = self._cpa_key(sl.expense_type_id.name if sl.expense_type_id else '')
                label = labels.get(sl.item_id.frequency)
                result.setdefault((group, self._cpa_key(sl.partner_id.display_name)), label)
                result.setdefault((group, self._cpa_key(sl.name)), label)
                result.setdefault((group, None), label)
        return result

    _CPA_FREQ_OPTIONS = [('monthly', 'Monthly'), ('quarterly', 'Quarterly'), ('half_yearly', 'Half Yearly'),
                         ('yearly', 'Yearly'), ('one_time', 'One Time'),
                         ('stagger_1', 'Stagger 1'), ('stagger_2', 'Stagger 2'), ('stagger_3', 'Stagger 3')]

    def _render_detail_row(self, serial, row, extra_class="", extra_attrs="", pfx="o_mbt"):
        """Editable row: type amounts in the month cells, pick the frequency."""
        line_id = row.get('line_id')
        if not line_id:
            return super()._render_detail_row(serial, row, extra_class=extra_class, extra_attrs=extra_attrs, pfx=pfx)
        months = self._month_slots()
        cells = ''.join(
            "<td class='%s_amount o_mbb_cell' data-line='%d' data-month='%s' title='Click to type the amount'>%s</td>"
            % (pfx, int(line_id), fields.Date.to_string(months[i]['start']), self._format_amount(a) if a else '')
            for i, a in enumerate(row['months']))
        code = row.get('freq_code') or ''
        rule = row.get('task') if row.get('task') and row.get('task') != '-' else ''
        options = "<option value=''%s>%s</option>" % (' selected' if not code else '', html_escape(rule or '-'))
        options += ''.join("<option value='%s'%s>%s</option>" % (k, ' selected' if k == code else '', html_escape(v))
                           for k, v in self._CPA_FREQ_OPTIONS)
        freq = "<select class='o_mbb_freq' data-line='%d' onclick='event.stopPropagation();'>%s</select>" % (int(line_id), options)
        box = ("<input type='checkbox' class='o_mbb_sel' data-line='%d' title='Select to remove from Manual Budgeting' "
               "onclick='event.stopPropagation();'/> " % int(line_id))
        return (
            "<tr class='%(pfx)s_detail_row %(extra_class)s' %(extra_attrs)s><td class='%(pfx)s_sr'>%(box)s%(serial)s</td>"
            "<td><span class='%(pfx)s_customer_text'>%(name)s</span></td>"
            "<td class='%(pfx)s_optional %(pfx)s_col_task'>%(freq)s</td>"
            "<td class='%(pfx)s_optional %(pfx)s_col_project'>%(project)s</td>%(cells)s%(total)s</tr>"
        ) % {
            'pfx': pfx, 'extra_class': html_escape(extra_class or ''), 'extra_attrs': extra_attrs or '',
            'box': box, 'serial': serial, 'name': html_escape(row.get('customer') or '-'), 'freq': freq,
            'project': html_escape(row.get('project') or '-'), 'cells': cells,
            'total': self._render_total_cell(sum(row['months']), pfx=pfx),
        }

    def _render_add_line_html(self):
        Group = self.env['erp.service.manual.budget.group']
        Line = self.env['erp.service.manual.budget.line'].sudo()
        lists = ''

        def datalist(list_id, names):
            names = sorted({(n or '').strip() for n in names} - {'', '-'}, key=lambda n: n.lower())
            return "<datalist id='%s'>%s</datalist>" % (
                list_id, ''.join("<option value='%s'></option>" % html_escape(n) for n in names))

        for section in ('income', 'expense'):
            lists += datalist('o_mbb_groups_%s' % section, Group.search([('section', '=', section)]).mapped('name'))
        tasks = Line.search([('section', '=', 'income')]).mapped('task_name')
        if 'project.task' in self.env:
            tasks += self.env['project.task'].sudo().search([]).mapped('name')
        # name lists never offer a type / scope (those belong to the Expense Type / Scope column)
        lists += datalist('o_mbb_tasks_income', [t for t in tasks if not Line._cpa_is_group_name('income', t)])
        lists += datalist('o_mbb_tasks_expense', [t for t in Line.search([('section', '=', 'expense')]).mapped('task_name')
                                                  if not Line._cpa_is_group_name('expense', t)])
        partners = Line.search([]).mapped('partner_name') + self.env['res.partner'].sudo().search(
            ['|', '|', ('customer_rank', '>', 0), ('supplier_rank', '>', 0), ('is_company', '=', True)]).mapped('name')
        lists += datalist('o_mbb_partners', partners)
        return (
            "%s<div class='o_mbb_add o_mbb_edit_only'><b>Add line:</b>"
            "<select class='o_mbb_add_section' onchange=\"document.querySelector('.o_mbb_add_group').setAttribute('list','o_mbb_groups_'+this.value);document.querySelector('.o_mbb_add_task').setAttribute('list','o_mbb_tasks_'+this.value)\">"
            "<option value='income'>Income</option><option value='expense'>Expense</option></select>"
            "<input class='o_mbb_add_group' list='o_mbb_groups_income' placeholder='Scope / Expense Type (pick or type)'/>"
            "<input class='o_mbb_add_task' list='o_mbb_tasks_income' placeholder='Task / Expense Name'/>"
            "<input class='o_mbb_add_name' list='o_mbb_partners' placeholder='Customer / Vendor Name'/>"
            "<button type='button' class='o_mbb_btn o_mbb_btn_add' onclick='o_mbb_add_line(this)'>Add</button>"
            "<span class='o_mbb_note'>Click a month cell to type the amount (repeats as per Frequency); right-click a month cell to add a note (red dot); click Task, Customer or Scope to pick another one. Then click Save Changes (the table becomes read only again).</span></div>"
        ) % lists

    _CPA_LABELS = {
        'income': ('Task Name', 'Customer Name', 'Scope', 'Frequency'),
        'expense': ('Expense Name', 'Vendor Name', 'Expense Type', 'Frequency'),
    }

    def _cpa_grid_assets(self):
        """Style + fold script of the L2 grid (same look), taken from one dummy render."""
        dummy = [{'scope': 'x', 'customer': 'x', 'task': '', 'project': '', 'contract_id': False, 'contract_url': '',
                  'contract_line_ids': [], 'forecast_line_ids': [], 'months': [1.0] + [0.0] * (self._cpa_nmonths() - 1),
                  'details': self._empty_details()}]
        html = super(ErpServiceManualBudgetWizard, self)._render_grid_html(dummy, 'x', 'x', 'o_mbt')
        style = re.search(r'<style.*?</style>', html, re.S)
        script = re.search(r'<script.*?</script>', html, re.S)
        return (style.group(0) if style else '') + (script.group(0) if script else '')

    def _cpa_colgroup5(self):
        # 6 months fit the window: 4 + 15 + 12 + 9 + 7 + 6 x 7.5 + 8 = 100 %; more months = wider table (scrolls)
        count = self._cpa_nmonths()
        unit = 100.0 / (55.0 + 7.5 * count) if count > 6 else 0.01
        width = lambda w: "<col style='width:%.3f%%'/>" % (w * unit * 100 if count > 6 else w)
        return "<colgroup>%s%s%s%s%s%s%s</colgroup>" % (
            width(4), width(15), width(12), width(9), width(7), ''.join(width(7.5) for _m in range(count)), width(8))

    def _cpa_table_attrs(self):
        count = self._cpa_nmonths()
        return " style='min-width:%dpx!important'" % (550 + 85 * count) if count > 6 else ''

    def _cpa_freq_select(self, row):
        code = row.get('freq_code') or ''
        rule = row.get('task') if row.get('task') and row.get('task') != '-' else ''
        options = "<option value=''%s>%s</option>" % (' selected' if not code else '', html_escape(rule or '-'))
        options += ''.join("<option value='%s'%s>%s</option>" % (k, ' selected' if k == code else '', html_escape(v))
                           for k, v in self._CPA_FREQ_OPTIONS)
        return "<select class='o_mbb_freq' data-line='%d' data-rule='%s' disabled='disabled'>%s</select>" % (
            int(row['line_id']), self._cpa_freq_code(rule), options)

    @staticmethod
    def _cpa_freq_code(label):
        label = (label or '').lower()
        for word, code in (('stagger 1', 'stagger_1'), ('stagger 2', 'stagger_2'), ('stagger 3', 'stagger_3'),('month', 'monthly'), ('quarter', 'quarterly'), ('half', 'half_yearly'),
                           ('one', 'one_time'), ('once', 'one_time'), ('year', 'yearly'), ('annual', 'yearly')):
            if word in label:
                return code
        return ''

    def _cpa_render_table(self, rows, section, title, empty):
        months = self._month_slots()
        labels = self._CPA_LABELS[section]
        prefix = 'inc' if section == 'income' else 'exp'
        unfold = not self.lines_folded
        head = ("<tr><th class='o_mbt_sr'>Sr.</th>%s%s<th class='o_mbt_amount'>Total</th></tr>") % (
            ''.join('<th>%s</th>' % html_escape(_(l)) for l in labels),
            ''.join("<th class='o_mbt_amount'>%s</th>" % html_escape(m['label']) for m in months))
        body, grand = [], self._empty_months()
        groups = self._cpa_group_rows(rows)
        serial = view_serial = 0
        has = lambda values: any(round(v, 2) for v in values)
        for gi, (scope, grows) in enumerate(groups, 1):
            gkey = '%s_%d' % (prefix, gi)
            totals = self._empty_months()
            child = []
            for row in grows:
                serial += 1
                # no amount in the selected period: hidden in the read only view, shown in Edit Tables
                notes = row.get('notes') or [''] * len(months)
                zero = not has(row['months']) and not any(notes)
                if not zero:
                    view_serial += 1
                sr = ("<span class='o_mbb_edit_only'>%d</span>" % serial if zero else
                      "<span class='o_mbb_view_only'>%d</span><span class='o_mbb_edit_only'>%d</span>" % (view_serial, serial))
                for i, v in enumerate(row['months']):
                    totals[i] += v
                    grand[i] += v
                lid = int(row['line_id'])
                cells = ''.join(
                    "<td class='o_mbt_amount o_mbb_cell%s' data-line='%d' data-month='%s'%s title='%s'>%s</td>"
                    % (' o_mbb_has_note' if notes[i] else '', lid, fields.Date.to_string(months[i]['start']),
                       " data-note='%s'" % html_escape(notes[i]) if notes[i] else '',
                       html_escape(notes[i]) if notes[i] else 'Click to type the amount', self._format_amount(a) if a else '')
                    for i, a in enumerate(row['months']))
                line_note = row.get('line_note') or ''
                child.append(
                    "<tr class='o_mbt_detail_row o_mbt_scope_child%s o_mbt_scope_child_%s' data-scope='%s'>"
                    "<td class='o_mbt_sr'><input type='checkbox' class='o_mbb_sel' data-line='%d' "
                    "title='Select to remove from Manual Budgeting' onclick='event.stopPropagation();'/> %s</td>"
                    "<td class='o_mbb_txt o_mbb_edit o_mbb_open_line%s' data-line='%d' data-field='task_name' data-list='o_mbb_tasks_%s' title='%s'>%s</td>"
                    "<td class='o_mbb_txt o_mbb_edit' data-line='%d' data-field='partner_name' data-list='o_mbb_partners' title='%s'>%s</td>"
                    "<td class='o_mbb_txt o_mbb_edit' data-line='%d' data-field='group' data-list='o_mbb_groups_%s' title='%s'>%s</td><td>%s</td>%s"
                    "<td class='o_mbt_amount o_mbt_row_total'>%s</td></tr>" % (
                        (' o_mbt_scope_child_open' if unfold else '') + (' o_mbb_zero' if zero else ''), gkey, gkey, lid, sr,
                        ' o_mbb_has_note' if line_note else '', lid, section,
                        html_escape((row.get('task_name') or '-') + ('  |  Note: ' + line_note if line_note else '')),
                        html_escape(row.get('task_name') or '-'),
                        lid, html_escape(row.get('partner_name') or '-'), html_escape(row.get('partner_name') or '-'),
                        lid, section, html_escape(row.get('group_plain') or '-'), html_escape(row.get('group_plain') or '-'),
                        self._cpa_freq_select(row), cells,
                        self._format_amount(sum(row['months'])) if round(sum(row['months']), 2) else ''))
            child.append(self._cpa_add_row_html(section, gkey, unfold, grows[0].get('group_plain') or scope, len(months), labels))
            body.append(
                "<tr class='o_mbt_scope_total o_mbt_folded_scope%s' onclick=\"o_mbt_toggle_scope(this, '%s')\">"
                "<td colspan='2'><span class='o_mbt_folded_label'>%s</span></td><td colspan='3'></td>%s<td class='o_mbt_amount'>%s</td></tr>%s" % (
                    (' o_mbt_scope_open' if unfold else '') + ('' if has(totals) or any(any(r.get('notes') or []) for r in grows) else ' o_mbb_zero'), gkey, html_escape(scope),
                    ''.join("<td class='o_mbt_amount o_mbt_subtotal'>%s</td>" % (self._format_amount(v) if round(v, 2) else '') for v in totals),
                    self._format_amount(sum(totals)), ''.join(child)))
        if not rows:
            body.append("<tr><td colspan='%d' class='o_mbt_empty'>%s</td></tr>" % (6 + len(months), html_escape(empty)))
        else:
            if not has(grand):
                body.append("<tr class='o_mbb_view_only'><td colspan='%d' class='o_mbt_empty'>%s</td></tr>" % (
                    6 + len(months), html_escape(_('No amounts in the selected period. Click Edit Tables to enter amounts.'))))
            body.append("<tr class='o_mbt_grand'><td colspan='2'>Grand Total</td><td colspan='3'></td>%s<td class='o_mbt_amount'>%s</td></tr>" % (
                ''.join("<td class='o_mbt_amount'>%s</td>" % (self._format_amount(v) if round(v, 2) else '') for v in grand),
                self._format_amount(sum(grand))))
        return ("<div class='o_mbt_wrap'><div class='o_mbt_title'><h2>%s</h2></div><div class='o_mbt_scroll'>"
                "<table class='o_mbt_table o_mbb_table'%s>%s<thead>%s</thead><tbody>%s</tbody></table></div></div>") % (
            html_escape(title), self._cpa_table_attrs(), self._cpa_colgroup5(), head, ''.join(body))

    def _cpa_add_row_html(self, section, gkey, unfold, group, nmonths, labels):
        """Edit Tables: 'Add line' under the last line of a scope / expense type (no scrolling up to Add line)."""
        return (
            "<tr class='o_mbt_scope_child%s o_mbt_scope_child_%s o_mbb_add_row o_mbb_edit_only' data-section='%s' data-group='%s'>"
            "<td class='o_mbt_sr'>+</td>"
            "<td><input class='o_mbb_row_task' list='o_mbb_tasks_%s' placeholder='%s'/></td>"
            "<td><input class='o_mbb_row_name' list='o_mbb_partners' placeholder='%s'/></td>"
            "<td colspan='2'><button type='button' class='o_mbb_btn o_mbb_btn_add o_mbb_row_btn' onclick='o_mbb_add_row_line(this)' "
            "title='Add a line to %s'>Add line</button></td><td colspan='%d'></td></tr>"
        ) % (' o_mbt_scope_child_open' if unfold else '', gkey, section, html_escape(group), section,
             html_escape(_('New %s') % _(labels[0])), html_escape(_(labels[1])), html_escape(group), nmonths + 1)

    def _cpa_group_rows(self, rows):
        """[(scope, rows)] in screen order. VAT: Stagger 1, 2, 3 together at the top of the scope."""
        groups = []
        for row in rows:
            if not groups or groups[-1][0] != row['scope']:
                groups.append((row['scope'], []))
            groups[-1][1].append(row)
        order = {'stagger_1': 0, 'stagger_2': 1, 'stagger_3': 2}
        for _scope, grows in groups:
            grows.sort(key=lambda r: order.get(r.get('freq_code') or self._cpa_freq_code(r.get('task')), 3))
        return groups

    def _render_report_html(self):
        self.ensure_one()
        income_rows = self._budget_rows('income')
        expense_rows = self._budget_rows('expense')
        inc_total = sum(sum(r['months']) for r in income_rows)
        exp_total = sum(sum(r['months']) for r in expense_rows)
        income = self._cpa_render_table(income_rows, 'income', _('Manual Budgeting - Income (scope wise)'),
                                        _('No income lines. Use Fetch from Actual or Add line.'))
        expense = self._cpa_render_table(expense_rows, 'expense', _('Manual Budgeting - Expenses (expense type wise)'),
                                         _('No expense lines. Use Fetch from Actual or Add line.'))
        return (
            "<div class='o_mbb_root'>"
            + self._cpa_grid_assets()
            + self._render_budget_tools()
            + self._render_add_line_html()
            + self._render_budget_section(_('Income (scope wise)'), len(income_rows), inc_total, income)
            + self._render_budget_section(_('Expenses (expense type wise)'), len(expense_rows), exp_total, expense)
            + self._render_net_html(income_rows, expense_rows)
            + "</div>"
        )

    def _cpa_old_render_report_html(self):
        self.ensure_one()
        income_rows = self._budget_rows('income')
        expense_rows = self._budget_rows('expense')
        income = self._render_grid_html(
            income_rows, _('Manual Budgeting - Income (scope wise)'),
            _('No income lines. Use Fetch from Actual or Edit Lines.'), 'o_mbt',
            party_column_label=_('Customer Name'))
        expense = self._render_grid_html(
            expense_rows, _('Manual Budgeting - Expenses (expense type wise)'),
            _('No expense lines. Use Fetch from Actual or Edit Lines.'), 'o_mbt',
            party_column_label=_('Expense Name'))
        expense = re.sub(r'scope_(\d+)', r'exps_\1', expense)
        # L2 grid writes 12 month <col>s; use the same 6-month colgroup in all three tables
        colgroup = self._cpa_colgroup()
        income = re.sub(r'<colgroup>.*?</colgroup>', lambda _m: colgroup, income, flags=re.S)
        expense = re.sub(r'<colgroup>.*?</colgroup>', lambda _m: colgroup, expense, flags=re.S)
        inc_total = sum(sum(r['months']) for r in income_rows)
        exp_total = sum(sum(r['months']) for r in expense_rows)
        if not self.lines_folded:
            # Lines Unfold: every scope open (the L2 grid itself always starts folded)
            for name in ('income', 'expense'):
                html = income if name == 'income' else expense
                html = html.replace("o_mbt_scope_total o_mbt_folded_scope'", "o_mbt_scope_total o_mbt_folded_scope o_mbt_scope_open'")
                html = html.replace("o_mbt_scope_child o_mbt_scope_child_", "o_mbt_scope_child o_mbt_scope_child_open o_mbt_scope_child_")
                if name == 'income':
                    income = html
                else:
                    expense = html
        # "GT Audit Support" is enough: drop the "Sub Total" words of the L2 grid
        income = income.replace(' Sub Total</span>', '</span>')
        expense = expense.replace(' Sub Total</span>', '</span>')
        # Task column of the L2 grid shows the line Frequency here
        income = income.replace('>Task</th>', '>%s</th>' % html_escape(_('Frequency')))
        expense = expense.replace('>Task</th>', '>%s</th>' % html_escape(_('Frequency')))
        return (
            "<div class='o_mbb_root'>"
            + self._render_budget_tools()
            + self._render_add_line_html()
            + self._render_budget_section(_('Income (scope wise)'), len(income_rows), inc_total, income)
            + self._render_budget_section(_('Expenses (expense type wise)'), len(expense_rows), exp_total, expense)
            + self._render_net_html(income_rows, expense_rows)
            + "</div>"
        )

    def _cpa_colgroup(self):
        return ("<colgroup><col class='o_mbt_col_sr'/><col class='o_mbt_col_customer'/>"
                "<col class='o_mbt_optional o_mbt_col_task'/><col class='o_mbt_optional o_mbt_col_project'/>%s"
                "<col class='o_mbt_col_total'/></colgroup>") % ''.join(
            "<col class='o_mbt_col_month'/>" for _m in range(self._cpa_nmonths()))

    def _render_budget_section(self, label, count, total, inner):
        """Whole table folded by default; click the bar to open / close it."""
        return (
            "<details class='o_mbb_section'%s><summary class='o_mbb_summary'>"
            "<span class='o_mbb_arrow'></span>%s <span class='o_mbb_meta'>(%s lines, total %s)</span>"
            "</summary>%s</details>"
        ) % ('' if self.lines_folded else ' open', html_escape(label), count, self._format_amount(total), inner)

    def _render_budget_tools(self):
        return """
<style>
.o_mbb_tools{display:flex;gap:10px;align-items:center;margin:6px 0 10px;}
.o_mbb_btn{background:#dc2626;color:#fff;border:0;border-radius:4px;padding:5px 12px;font-weight:700;cursor:pointer;}
.o_mbb_btn.o_mbb_arm{background:#991b1b;}
.o_mbb_btn_light{background:#e2e8f0;color:#111827;}
.o_mbb_msg{font-weight:700;color:#b91c1c;}
.o_mbb_section{margin:8px 0 14px;}
.o_mbb_summary{cursor:pointer;list-style:none;background:#1f2937;color:#fff;padding:9px 12px;border-radius:6px;font-size:16px;font-weight:800;}
.o_mbb_summary::-webkit-details-marker{display:none;}
.o_mbb_arrow:before{content:"+";display:inline-block;width:18px;}
.o_mbb_section[open] .o_mbb_arrow:before{content:"-";}
.o_mbb_meta{font-weight:400;font-size:12px;color:#cbd5e1;}
.o_mbb_sel{cursor:pointer;margin-right:4px;vertical-align:middle;}
.o_mbb_root td.o_mbt_col_task,.o_mbb_root th.o_mbt_col_task{display:table-cell!important;text-align:center;}
.o_mbb_root col.o_mbt_col_task{display:table-column!important;width:110px;}
.o_mbb_root .o_mbt_columns{display:none;}
.o_mbb_note{color:#64748b;font-size:12px;}
.o_mbb_editing .o_mbb_cell{cursor:text;}
.o_mbb_editing .o_mbb_cell:hover{outline:1px dashed #94a3b8;}
.o_mbb_root:not(.o_mbb_editing) .o_mbb_edit_only,.o_mbb_root:not(.o_mbb_editing) .o_mbb_sel{display:none!important;}
.o_mbb_root.o_mbb_editing .o_mbb_view_only{display:none!important;}
.o_mbb_root:not(.o_mbb_editing) tr.o_mbb_zero{display:none!important;}
.o_mbb_btn_editmode{background:#0f766e;font-size:14px;padding:7px 18px;}
.o_mbb_btn_cancel{background:#e2e8f0;color:#111827;}
.o_mbb_saved{font-size:12px;color:#16a34a;font-weight:700;}
.o_mbb_root:not(.o_mbb_editing) .o_mbb_freq{appearance:none;-webkit-appearance:none;border:0;background:transparent!important;color:inherit;text-align:center;cursor:default;opacity:1;}
.o_mbb_editing .o_mbb_table{outline:2px solid #0f766e;}
.o_mbb_cell input{width:100%;text-align:right;color:#111827;background:#fff;border:1px solid #2563eb;padding:1px 3px;}
.o_mbb_freq{width:100%;color:#111827;background:#fff;border:1px solid #cbd5e1;border-radius:3px;font-size:12px;}
.o_mbb_add{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:0 0 10px;}
.o_mbb_add select,.o_mbb_add input{color:#111827;background:#fff;border:1px solid #cbd5e1;border-radius:4px;padding:3px 6px;}
.o_mbb_add select{width:120px!important;flex:0 0 auto;}
.o_mbb_add .o_mbb_add_group,.o_mbb_add .o_mbb_add_name,.o_mbb_add .o_mbb_add_task{width:230px!important;flex:0 0 auto;}
.o_mbb_table{table-layout:fixed;width:100%!important;min-width:0!important;font-size:12px;}
.o_mbb_root .o_mbb_table th,.o_mbb_root .o_mbb_table td{font-size:12px!important;padding:6px 4px!important;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
.o_mbb_root .o_mbb_table td.o_mbt_amount,.o_mbb_root .o_mbb_table th.o_mbt_amount{text-overflow:clip;letter-spacing:-0.2px;}
.o_mbb_editing .o_mbb_edit{cursor:pointer;}
.o_mbb_editing .o_mbb_edit:hover{outline:1px dashed #94a3b8;}
.o_mbb_edit input{width:100%;color:#111827!important;background:#fff!important;border:1px solid #2563eb;padding:1px 3px;font-weight:400;}
.o_mbb_table .o_mbb_freq{width:100%;font-size:11px;padding:1px;}
.o_mbb_table .o_mbt_folded_label{overflow:hidden;text-overflow:ellipsis;}
.o_mbb_root .o_mbt_scroll{overflow:visible!important;}
.o_mbb_root .o_mbb_table thead th{position:sticky!important;top:0;z-index:3;background:#1f2937!important;color:#fff!important;box-shadow:0 2px 0 #0f766e;}
.o_mbb_root .o_mbb_table td.o_mbb_fz1,.o_mbb_root .o_mbb_table td.o_mbb_fz2{position:sticky!important;z-index:2;}
.o_mbb_root .o_mbb_table .o_mbb_fz1{left:0;}
.o_mbb_root .o_mbb_table .o_mbb_fz2{left:calc(var(--o_mbb_fz,40px) - 1px);box-shadow:2px 0 0 #0f766e;}
.o_mbb_root .o_mbb_table thead th.o_mbb_fz1,.o_mbb_root .o_mbb_table thead th.o_mbb_fz2{z-index:5;}
.o_mbb_root .o_mbb_table th.o_mbb_fz1[colspan='2']{z-index:5;}
.o_mbb_table td.o_mbb_txt{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600;}
.o_mbb_table td.o_mbt_sr{white-space:nowrap;}
.o_mbb_root .o_mbb_table td.o_mbt_sr,.o_mbb_root .o_mbb_table th.o_mbt_sr{text-overflow:clip!important;padding-left:2px!important;padding-right:2px!important;}
.o_mbb_table td.o_mbt_sr .o_mbb_sel{margin:0 2px 0 0;width:12px;height:12px;}
.o_mbb_root .o_mbb_table tr.o_mbb_add_row td{background:#ecfdf5!important;padding:3px 4px!important;}
.o_mbb_add_row input{width:100%;color:#111827!important;background:#fff!important;border:1px dashed #0f766e;border-radius:3px;padding:2px 4px;font-weight:400;font-size:12px;}
.o_mbb_add_row td.o_mbt_sr{color:#0f766e!important;font-weight:800;text-align:center;}
.o_mbb_add_row .o_mbb_row_btn{padding:3px 10px;font-size:12px;}
.o_mbb_table td.o_mbb_cell{position:relative;}
.o_mbb_table td.o_mbb_has_note::after{content:'';position:absolute;top:3px;right:3px;width:7px;height:7px;border-radius:50%;background:#dc2626;box-shadow:0 0 0 1px #fff;pointer-events:none;}
.o_mbb_root:not(.o_mbb_editing) .o_mbb_table td.o_mbb_open_line{cursor:pointer;}
.o_mbb_root:not(.o_mbb_editing) .o_mbb_table td.o_mbb_open_line:hover{text-decoration:underline;color:#2563eb!important;}
.o_mbb_note_pop{position:fixed;z-index:10050;width:290px;background:#fff;color:#111827;border:1px solid #0f766e;border-radius:6px;box-shadow:0 10px 24px rgba(0,0,0,.35);padding:8px;font-size:12px;}
.o_mbb_note_pop .o_mbb_note_head{font-weight:700;margin-bottom:6px;color:#0f766e;}
.o_mbb_note_pop textarea{width:100%;box-sizing:border-box;color:#111827;background:#fff;border:1px solid #cbd5e1;border-radius:4px;padding:4px;font-size:12px;resize:vertical;}
.o_mbb_note_pop .o_mbb_note_bar{display:flex;gap:6px;margin-top:6px;}
.o_mbb_note_pop .o_mbb_btn{padding:4px 10px;font-size:12px;}
.o_mbb_btn_add{background:#0f766e;}
.o_mbb_savebar{display:inline-flex;gap:8px;align-items:center;padding-right:12px;border-right:1px solid #cbd5e1;margin-right:4px;}
.o_mbb_btn_save{background:#64748b;}
.o_mbb_savebar.o_mbb_has .o_mbb_btn_save{background:#16a34a;}
.o_mbb_count{font-size:12px;color:#64748b;}
.o_mbb_savebar.o_mbb_has .o_mbb_count{color:#d97706;font-weight:700;}
.o_mbb_root .o_mbb_table td.o_mbb_dirty{background:#fde68a!important;color:#111827!important;}
.o_mbb_freq.o_mbb_dirty{background:#fde68a!important;}
.o_mbb_searchbox{display:inline-flex;align-items:center;gap:4px;position:relative;}
.o_mbb_searchbox input.o_mbb_search{width:320px;color:#111827;background:#fff;border:2px solid #0f766e;border-radius:18px;padding:5px 30px 5px 12px;font-size:13px;}
.o_mbb_searchbox .o_mbb_search_x{position:absolute;right:8px;top:50%;transform:translateY(-50%);border:0;background:transparent;color:#64748b;font-size:16px;font-weight:700;cursor:pointer;line-height:1;padding:0;}
.o_mbb_search_info{font-size:12px;font-weight:700;color:#0f766e;}
.o_mbb_search_info.o_mbb_none{color:#b91c1c;}
.o_mbb_root.o_mbb_searching .o_mbb_table tr.o_mbb_srch_hide{display:none!important;}
.o_mbb_root.o_mbb_searching .o_mbb_table tr.o_mbb_srch_hit{display:table-row!important;}
.o_mbb_root.o_mbb_searching .o_mbb_table tr:not(.o_mbt_grand) td.o_mbb_srch_sum{color:#0f766e!important;}
</style>
<script type="text/javascript">
function o_mbb_call(method, args){
    return fetch('/web/dataset/call_kw/erp.service.manual.budget.line/' + method, {
        method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({jsonrpc: '2.0', method: 'call', params: {
            model: 'erp.service.manual.budget.line', method: method, args: args, kwargs: {}}})
    }).then(function (r) { return r.json(); }).then(function (res) {
        if (res.error) { throw new Error((res.error.data && res.error.data.message) || res.error.message); }
        return res.result;
    });
}
function o_mbb_msg(text){ var m = document.querySelector('.o_mbb_msg'); if (m) { m.textContent = text || ''; } }
function o_mbb_period(){
    var c = document.querySelector('.o_mbb_cell'); return c ? c.getAttribute('data-month') : '';
}
function o_mbb_editing(){
    var r = document.querySelector('.o_mbb_root'); return !!(r && r.classList.contains('o_mbb_editing'));
}
function o_mbb_set_edit(on){
    var r = document.querySelector('.o_mbb_root'); if (!r) { return; }
    r.classList.toggle('o_mbb_editing', !!on);
    document.querySelectorAll('.o_mbb_freq').forEach(function (s) { s.disabled = !on; });
    if (!on) { document.querySelectorAll('.o_mbb_sel').forEach(function (b) { b.checked = false; }); }
    o_mbb_msg('');
    if (typeof o_mbb_search === 'function' && window.o_mbb_q) { o_mbb_search(); }
}
function o_mbb_edit_table(){
    o_mbb_set_edit(true);
    var s = document.querySelector('.o_mbb_saved'); if (s) { s.textContent = ''; }
    var d = document.querySelector('details.o_mbb_section'); if (d && !document.querySelector('details.o_mbb_section[open]')) { d.open = true; }
}
function o_mbb_refresh(keepEdit, saved){
    try {
        var open = [], scopes = [];
        document.querySelectorAll('details.o_mbb_section').forEach(function (d, i) { if (d.open) { open.push(i); } });
        document.querySelectorAll('.o_mbt_folded_scope.o_mbt_scope_open').forEach(function (r) {
            var m = (r.getAttribute('onclick') || '').match(/'([^']+)'\)/); if (m) { scopes.push(m[1]); }
        });
        var sc = o_mbb_scroller();
        sessionStorage.setItem('o_mbb_state', JSON.stringify({open: open, scopes: scopes,
            y: sc ? sc.scrollTop : window.scrollY, edit: !!keepEdit, saved: !!saved, q: window.o_mbb_q || ''}));
    } catch (e) {}
    var btn = document.querySelector('.o_form_view button[name="action_apply"]');
    if (btn) { btn.click(); } else { window.location.reload(); }
}
function o_mbb_restore(){
    var st = null;
    try { st = JSON.parse(sessionStorage.getItem('o_mbb_state') || 'null'); sessionStorage.removeItem('o_mbb_state'); } catch (e) {}
    window.o_mbb_q = '';
    if (!st) { return; }
    if (st.q) {
        // keyword search kept after Save / Add line / Remove (tables drawn again)
        [0, 300, 1000].forEach(function (ms) { setTimeout(function () {
            var box = document.querySelector('.o_mbb_search'); if (box) { box.value = st.q; } o_mbb_search(st.q);
        }, ms); });
    }
    if (st.edit) {
        // again once the tables below are loaded (the dropdowns may not exist yet)
        [0, 300, 1000].forEach(function (ms) { setTimeout(function () { o_mbb_set_edit(true); }, ms); });
    }
    if (st.saved) { var sv = document.querySelector('.o_mbb_saved'); if (sv) { sv.textContent = 'Saved.'; } }
    var secs = document.querySelectorAll('details.o_mbb_section');
    if (st.y) {
        [0, 120, 350, 800, 1500].forEach(function (ms) {
            setTimeout(function () { var sc = o_mbb_scroller(); if (sc) { sc.scrollTop = st.y; } else { window.scrollTo(0, st.y); } }, ms);
        });
    }
    (st.open || []).forEach(function (i) { if (secs[i]) { secs[i].open = true; } });
    (st.scopes || []).forEach(function (key) {
        document.querySelectorAll('.o_mbt_folded_scope').forEach(function (r) {
            if ((r.getAttribute('onclick') || '').indexOf("'" + key + "')") !== -1 && !r.classList.contains('o_mbt_scope_open')
                    && typeof o_mbt_toggle_scope === 'function') { o_mbt_toggle_scope(r, key); }
        });
    });
}
window.o_mbb_changes = [];
function o_mbb_fmt(v){
    var n = Number(String(v).replace(/,/g, ''));
    return (v === '' || !n) ? '' : n.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}
function o_mbb_freq_of(line){
    var sel = document.querySelector(".o_mbb_freq[data-line='" + line + "']");
    return sel ? (sel.value || sel.getAttribute('data-rule') || '') : '';
}
var O_MBB_STEP = {monthly: 1, quarterly: 3, half_yearly: 6, yearly: 12, stagger_1: 3, stagger_2: 3, stagger_3: 3};
function o_mbb_pending(change){
    var list = window.o_mbb_changes;
    for (var i = list.length - 1; i >= 0; i--) {
        var c = list[i];
        if (c.type === change.type && c.line === change.line && c.month === change.month && c.field === change.field) { list.splice(i, 1); }
    }
    list.push(change);
    var bar = document.querySelector('.o_mbb_savebar'), cnt = document.querySelector('.o_mbb_count');
    if (bar) { bar.classList.add('o_mbb_has'); }
    if (cnt) { cnt.textContent = list.length + ' unsaved change(s)'; }
}
function o_mbb_num(v){ return Number(String(v || '').replace(/,/g, '').trim()) || 0; }
function o_mbb_fill(td, value, force, old){
    // Months to the right of the cell, as per the row frequency NOW selected (saved cell by cell on Save).
    // Typed amount: months filled from it before (or still showing its old amount) are done again and
    // empty months filled, up to the next different amount. force (frequency changed): the whole row
    // after the first amount is spread again, months between the steps cleared.
    var line = td.getAttribute('data-line'), step = O_MBB_STEP[o_mbb_freq_of(line)] || 0;
    if (!step && !force) { return; }
    var num = o_mbb_num(value), oldNum = o_mbb_num(old);
    var cells = Array.prototype.slice.call(document.querySelectorAll(".o_mbb_cell[data-line='" + line + "']"));
    for (var j = cells.indexOf(td) + 1, k = 1; j < cells.length; j++, k++) {
        var c = cells[j], cur = o_mbb_num(c.textContent);
        var follows = c.classList.contains('o_mbb_auto') || (oldNum && cur === oldNum);
        if (!force && cur && !follows) { break; }
        var v = (num && step && k % step === 0) ? num : 0;
        if (v === cur && !(v && !c.classList.contains('o_mbb_auto'))) { continue; }
        c.textContent = o_mbb_fmt(v); c.classList.toggle('o_mbb_auto', !!v); c.classList.add('o_mbb_dirty');
        o_mbb_pending({type: 'amount', line: parseInt(line, 10), month: c.getAttribute('data-month'), value: v, freq: ''});
    }
}
function o_mbb_nav(td, key, shift){
    // Enter / arrows up-down: same column, next / previous line. Tab / arrows left-right: next / previous column.
    var next = null, tr = td.parentElement, table = td.closest('table');
    var month = td.getAttribute('data-month'), field = td.getAttribute('data-field');
    if (key === 'Tab' || key === 'ArrowRight' || key === 'ArrowLeft') {
        var back = key === 'ArrowLeft' || (key === 'Tab' && shift);
        var cells = Array.prototype.slice.call(tr.querySelectorAll(key === 'Tab' ? '.o_mbb_edit, .o_mbb_cell' : '.o_mbb_cell'));
        next = cells[cells.indexOf(td) + (back ? -1 : 1)] || null;
    } else if (table) {
        var up = key === 'ArrowUp' || (key === 'Enter' && shift);
        var rows = Array.prototype.slice.call(table.rows), i = rows.indexOf(tr);
        var sel = month ? ".o_mbb_cell[data-month='" + month + "']" : ".o_mbb_edit[data-field='" + field + "']";
        for (i += up ? -1 : 1; i >= 0 && i < rows.length; i += up ? -1 : 1) {
            if (rows[i].offsetParent === null) { continue; }
            next = rows[i].querySelector(sel); if (next) { break; }
        }
    }
    if (!next) { return; }
    next.scrollIntoView({block: 'nearest', inline: 'nearest'});
    next.click();
}
function o_mbb_scroller(){
    var el = document.querySelector('.o_mbb_root');
    while (el && el !== document.body) {
        var st = window.getComputedStyle(el);
        if (/(auto|scroll)/.test(st.overflowY) && el.scrollHeight > el.clientHeight) { return el; }
        el = el.parentElement;
    }
    return null;
}
function o_mbb_save(btn){
    if (!window.o_mbb_changes.length) { o_mbb_set_edit(false); return; }
    btn.disabled = true; btn.textContent = 'Saving...';
    o_mbb_call('cpa_save_changes', [window.o_mbb_changes, o_mbb_period()]).then(function () {
        window.o_mbb_changes = []; o_mbb_refresh(false, true);
    }).catch(function (e) { btn.disabled = false; btn.textContent = 'Save Changes'; o_mbb_msg(String(e.message || e)); });
}
function o_mbb_discard(){
    if (!window.o_mbb_changes.length) { o_mbb_set_edit(false); return; }
    window.o_mbb_changes = []; o_mbb_refresh(false);
}
if (!window.__o_mbb_bound_v6) {
window.__o_mbb_bound_v6 = true;
document.addEventListener('click', function (ev) {
    var td = ev.target.closest && ev.target.closest('.o_mbb_cell');
    if (!td || td.querySelector('input') || !o_mbb_editing()) { return; }
    ev.stopPropagation(); ev.preventDefault();
    var old = (td.textContent || '').replace(/,/g, '').trim();
    var inp = document.createElement('input'); inp.type = 'text'; inp.value = old; td.textContent = ''; td.appendChild(inp);
    inp.focus({preventScroll: true}); inp.select();
    var done = false;
    function save(){
        if (done) { return; } done = true;
        var val = inp.value.replace(/,/g, '').trim();
        td.textContent = o_mbb_fmt(val);
        if (val === old) { return; }
        td.classList.add('o_mbb_dirty'); td.classList.remove('o_mbb_auto');
        var line = parseInt(td.getAttribute('data-line'), 10);
        o_mbb_pending({type: 'amount', line: line, month: td.getAttribute('data-month'), value: val || 0, freq: ''});
        o_mbb_fill(td, val, false, old);
    }
    inp.addEventListener('keydown', function (k) {
        if (['Enter', 'Tab', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].indexOf(k.key) !== -1) {
            k.preventDefault(); k.stopPropagation(); save(); o_mbb_nav(td, k.key, k.shiftKey);
        }
        if (k.key === 'Escape') { done = true; td.textContent = o_mbb_fmt(old); }
    });
    inp.addEventListener('blur', save);
}, true);
document.addEventListener('change', function (ev) {
    var sel = ev.target;
    if (!sel.classList || !sel.classList.contains('o_mbb_freq') || !o_mbb_editing()) { return; }
    sel.classList.add('o_mbb_dirty');
    var line = parseInt(sel.getAttribute('data-line'), 10);
    o_mbb_pending({type: 'freq', line: line, value: sel.value});
    // spread the first amount of the row again as per the new frequency ('-' without a rule: amounts kept)
    if (!o_mbb_freq_of(line)) { return; }
    var cells = document.querySelectorAll(".o_mbb_cell[data-line='" + line + "']");
    for (var i = 0; i < cells.length; i++) {
        if (o_mbb_num(cells[i].textContent)) { o_mbb_fill(cells[i], cells[i].textContent, true); break; }
    }
}, true);
document.addEventListener('click', function (ev) {
    var td = ev.target.closest && ev.target.closest('.o_mbb_edit');
    if (!td || td.querySelector('input') || !o_mbb_editing()) { return; }
    ev.stopPropagation(); ev.preventDefault();
    var old = (td.textContent || '').trim(); if (old === '-') { old = ''; }
    var inp = document.createElement('input'); inp.type = 'text'; inp.value = old;
    inp.setAttribute('list', td.getAttribute('data-list') || ''); inp.placeholder = 'type to search, or type a new name';
    td.textContent = ''; td.appendChild(inp); inp.focus({preventScroll: true}); inp.select();
    var done = false;
    function save(){
        if (done) { return; } done = true;
        var val = inp.value.trim();
        var listId = td.getAttribute('data-list') || '';
        if (td.getAttribute('data-field') === 'task_name' && val && o_mbb_is_type(listId.replace('o_mbb_tasks_', ''), val)) {
            td.textContent = old || '-';
            o_mbb_msg('"' + val + '" is a type / scope, not a name. Put it in the ' +
                (listId.indexOf('expense') !== -1 ? 'Expense Type' : 'Scope') + ' column.');
            return;
        }
        td.textContent = val || '-'; td.title = val;
        if (val === old) { return; }
        td.classList.add('o_mbb_dirty');
        o_mbb_pending({type: 'field', line: parseInt(td.getAttribute('data-line'), 10), field: td.getAttribute('data-field'), value: val});
    }
    inp.addEventListener('keydown', function (k) {
        if (k.key === 'Enter' || k.key === 'Tab') { k.preventDefault(); k.stopPropagation(); save(); o_mbb_nav(td, k.key, k.shiftKey); }
        if (k.key === 'Escape') { done = true; td.textContent = old || '-'; }
    });
    inp.addEventListener('change', save);
    inp.addEventListener('blur', save);
}, true);
}
function o_mbb_is_type(section, val){
    var v = (val || '').trim().toLowerCase(), key = function (x) { return (x || '').trim().toLowerCase().replace(/^gt\s+/, ''); };
    if (section === 'expense' && /^gt(\s|$)/.test(v)) { return true; }
    var opts = document.querySelectorAll('#o_mbb_groups_' + section + ' option');
    for (var i = 0; i < opts.length; i++) { if (key(opts[i].value) === key(v)) { return true; } }
    return false;
}
function o_mbb_add_line(btn){
    var sec = document.querySelector('.o_mbb_add_section').value;
    var grp = document.querySelector('.o_mbb_add_group').value;
    var name = document.querySelector('.o_mbb_add_name').value;
    var task = (document.querySelector('.o_mbb_add_task') || {value: ''}).value;
    if (!name.trim() && !task.trim()) { o_mbb_msg('Type the task / expense name or the customer / vendor first.'); return; }
    btn.disabled = true;
    o_mbb_call('cpa_add_line', [sec, grp, name, task]).then(function () {
        o_mbb_refresh(true);
    }).catch(function (e) { btn.disabled = false; o_mbb_msg(String(e.message || e)); });
}
function o_mbb_add_row_line(btn){
    var tr = btn.closest('tr'), task = tr.querySelector('.o_mbb_row_task').value, name = tr.querySelector('.o_mbb_row_name').value;
    if (!name.trim() && !task.trim()) { o_mbb_msg('Type the task / expense name or the customer / vendor first.'); tr.querySelector('.o_mbb_row_task').focus(); return; }
    var sec = tr.getAttribute('data-section');
    if (task.trim() && o_mbb_is_type(sec, task)) {
        o_mbb_msg('"' + task + '" is a type / scope, not a name.'); return;
    }
    if (window.o_mbb_changes.length) {
        // unsaved amounts are saved first, the new line comes in the same refresh
        btn.disabled = true; btn.textContent = 'Saving...';
        o_mbb_call('cpa_save_changes', [window.o_mbb_changes, o_mbb_period()]).then(function () {
            window.o_mbb_changes = []; o_mbb_add_row_go(btn, sec, tr.getAttribute('data-group'), name, task);
        }).catch(function (e) { btn.disabled = false; btn.textContent = 'Add line'; o_mbb_msg(String(e.message || e)); });
        return;
    }
    o_mbb_add_row_go(btn, sec, tr.getAttribute('data-group'), name, task);
}
function o_mbb_add_row_go(btn, sec, grp, name, task){
    btn.disabled = true; btn.textContent = 'Adding...';
    o_mbb_call('cpa_add_line', [sec, grp, name, task]).then(function () {
        o_mbb_refresh(true);
    }).catch(function (e) { btn.disabled = false; btn.textContent = 'Add line'; o_mbb_msg(String(e.message || e)); });
}
if (!window.__o_mbb_addrow_v1) { window.__o_mbb_addrow_v1 = true;
document.addEventListener('keydown', function (k) {
    var inp = k.target;
    if (k.key !== 'Enter' || !inp.closest || !inp.closest('.o_mbb_add_row')) { return; }
    k.preventDefault(); k.stopPropagation();
    var tr = inp.closest('.o_mbb_add_row');
    if (inp.classList.contains('o_mbb_row_task') && !tr.querySelector('.o_mbb_row_name').value.trim()) { tr.querySelector('.o_mbb_row_name').focus(); return; }
    o_mbb_add_row_line(tr.querySelector('.o_mbb_row_btn'));
}, true);
}
function o_mbb_note_close(){ var p = document.querySelector('.o_mbb_note_pop'); if (p) { p.remove(); } }
function o_mbb_note_open(td){
    // note of one month cell, saved with Save Changes
    o_mbb_note_close();
    var tr = td.parentElement, table = td.closest('table'), th = table ? table.querySelectorAll('thead th')[td.cellIndex] : null;
    var name = tr.querySelector(".o_mbb_edit[data-field='task_name']");
    var old = td.getAttribute('data-note') || '';
    var pop = document.createElement('div'); pop.className = 'o_mbb_note_pop';
    var head = document.createElement('div'); head.className = 'o_mbb_note_head';
    head.textContent = 'Note - ' + (name ? name.textContent.trim() : '') + (th ? ' / ' + th.textContent.trim() : '');
    var ta = document.createElement('textarea'); ta.rows = 4; ta.value = old; ta.placeholder = 'Type the note for this month';
    var bar = document.createElement('div'); bar.className = 'o_mbb_note_bar';
    function apply(val){
        val = (val || '').trim();
        o_mbb_note_close();
        if (val === old) { return; }
        if (val) { td.setAttribute('data-note', val); } else { td.removeAttribute('data-note'); }
        td.classList.toggle('o_mbb_has_note', !!val); td.title = val || 'Click to type the amount';
        td.classList.add('o_mbb_dirty');
        o_mbb_pending({type: 'note', line: parseInt(td.getAttribute('data-line'), 10), month: td.getAttribute('data-month'), value: val});
    }
    function button(text, cls, fn){
        var b = document.createElement('button'); b.type = 'button'; b.className = 'o_mbb_btn ' + cls; b.textContent = text;
        b.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); fn(); }); bar.appendChild(b);
    }
    button('Save Note', 'o_mbb_btn_add o_mbb_note_save', function () { apply(ta.value); });
    if (old) { button('Remove', 'o_mbb_note_remove', function () { apply(''); }); }
    button('Cancel', 'o_mbb_btn_light o_mbb_note_cancel', o_mbb_note_close);
    pop.appendChild(head); pop.appendChild(ta); pop.appendChild(bar);
    document.body.appendChild(pop);
    var r = td.getBoundingClientRect(), top = r.bottom + 4;
    if (top + 175 > window.innerHeight) { top = Math.max(8, r.top - 179); }
    pop.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 300)) + 'px'; pop.style.top = top + 'px';
    ta.focus();
    ta.addEventListener('keydown', function (k) {
        k.stopPropagation();
        if (k.key === 'Escape') { o_mbb_note_close(); }
        if (k.key === 'Enter' && (k.ctrlKey || k.metaKey)) { k.preventDefault(); apply(ta.value); }
    });
}
if (!window.__o_mbb_note_v1) { window.__o_mbb_note_v1 = true;
document.addEventListener('contextmenu', function (ev) {
    var td = ev.target.closest && ev.target.closest('.o_mbb_cell');
    if (!td || !o_mbb_editing()) { return; }
    ev.preventDefault(); ev.stopPropagation();
    var inp = td.querySelector('input'); if (inp) { inp.blur(); }  // a typed amount is kept first
    o_mbb_note_open(td);
}, true);
document.addEventListener('mousedown', function (ev) {
    var p = document.querySelector('.o_mbb_note_pop');
    if (p && !(ev.target.closest && ev.target.closest('.o_mbb_note_pop')) && ev.button === 0) { o_mbb_note_close(); }
}, true);
}
setTimeout(o_mbb_restore, 0);
function o_mbb_bg(el){
    // first non transparent background up the tree (sticky cells must cover what scrolls under them)
    while (el && el !== document.documentElement) {
        var c = window.getComputedStyle(el).backgroundColor;
        if (c && c !== 'transparent' && !/rgba\\(.*,\\s*0\\)$/.test(c)) { return c; }
        el = el.parentElement;
    }
    return '#fff';
}
function o_mbb_freeze(){
    // Sr. + Task Name stay on the left when the table scrolls sideways
    document.querySelectorAll('.o_mbb_table').forEach(function (t) {
        var th = t.querySelector('thead th');
        if (!th) { return; }
        t.style.setProperty('--o_mbb_fz', th.getBoundingClientRect().width + 'px');
        t.querySelectorAll('tr').forEach(function (tr) {
            var a = tr.children[0], b = tr.children[1], head = tr.parentElement.tagName === 'THEAD';
            if (!a) { return; }
            if (tr.matches(':hover') && !head) { return; }  // hover colour must not stick: next run takes it
            if (a.colSpan === 2) {  // scope / total rows: name cell covers Sr. + Task
                a.classList.add('o_mbb_fz1');
                if (!head) { a.style.background = o_mbb_bg(a); }
                return;
            }
            if (!b || a.colSpan > 1) { return; }
            a.classList.add('o_mbb_fz1'); b.classList.add('o_mbb_fz2');
            if (!head) { var bg = o_mbb_bg(b); a.style.background = bg; b.style.background = bg; }
        });
    });
}
[0, 300, 1000].forEach(function (ms) { setTimeout(o_mbb_freeze, ms); });
window.addEventListener('resize', function () { setTimeout(o_mbb_freeze, 100); });
document.addEventListener('mouseout', function (ev) {
    var tr = ev.target.closest && ev.target.closest('.o_mbb_table tr');
    if (tr && !tr.querySelector('.o_mbb_fz1')) { setTimeout(o_mbb_freeze, 50); }
});
function o_mbb_selected(){
    var boxes = document.querySelectorAll('.o_mbb_sel:checked'), ids = [];
    for (var i = 0; i < boxes.length; i++) { ids.push(parseInt(boxes[i].getAttribute('data-line'), 10)); }
    return ids;
}
function o_mbb_select_all(btn, on){
    var boxes = document.querySelectorAll('.o_mbb_section[open] .o_mbb_sel');
    for (var i = 0; i < boxes.length; i++) { boxes[i].checked = on; }
    o_mbb_reset();
}
function o_mbb_reset(){
    var b = document.querySelector('.o_mbb_delete'); var m = document.querySelector('.o_mbb_msg');
    if (b) { b.classList.remove('o_mbb_arm'); b.textContent = 'Remove Selected'; }
    if (m) { m.textContent = ''; }
}
function o_mbb_delete(btn){
    var ids = o_mbb_selected(), msg = document.querySelector('.o_mbb_msg');
    if (!ids.length) { msg.textContent = 'Tick the lines to remove first.'; return; }
    if (!btn.classList.contains('o_mbb_arm')) {
        btn.classList.add('o_mbb_arm'); btn.textContent = 'Click again to remove ' + ids.length + ' line(s)';
        msg.textContent = ''; return;
    }
    btn.disabled = true; btn.textContent = 'Removing...';
    fetch('/web/dataset/call_kw/erp.service.manual.budget.line/unlink', {
        method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({jsonrpc: '2.0', method: 'call', params: {
            model: 'erp.service.manual.budget.line', method: 'unlink', args: [ids], kwargs: {}}})
    }).then(function (r) { return r.json(); }).then(function (res) {
        if (res.error) { btn.disabled = false; o_mbb_reset(); msg.textContent = (res.error.data && res.error.data.message) || res.error.message; return; }
        o_mbb_refresh(true);
    }).catch(function (e) { btn.disabled = false; o_mbb_reset(); msg.textContent = String(e); });
}
function o_mbb_row_text(tr){
    // everything shown on a line: names, customer / vendor, scope / type, frequency, amounts, notes
    var t = [];
    Array.prototype.forEach.call(tr.children, function (td) {
        if (td.classList.contains('o_mbt_sr')) { return; }
        var sel = td.querySelector('select');
        if (sel) { var o = sel.options[sel.selectedIndex]; t.push(o ? o.text : ''); return; }
        var inp = td.querySelector("input[type='text'], input:not([type])");
        t.push(inp ? inp.value : td.textContent);
        if (td.getAttribute('data-note')) { t.push(td.getAttribute('data-note')); }
        if (td.classList.contains('o_mbb_open_line')) { t.push(td.title || ''); }
    });
    var s = t.join(' | ').toLowerCase();
    return s + ' | ' + s.split(',').join('');
}
function o_mbb_total_fmt(v){ return v.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2}); }
function o_mbb_set_sum(td, v, on, always){
    if (!td) { return; }
    if (!td.hasAttribute('data-o')) { td.setAttribute('data-o', td.textContent); }
    td.textContent = on ? ((v || always) ? o_mbb_total_fmt(v) : '') : td.getAttribute('data-o');
    td.classList.toggle('o_mbb_srch_sum', !!on);
}
function o_mbb_search(q){
    // Global keyword search: Income + Expenses lines filtered, scope / type and grand totals of the lines found
    if (q === undefined) { var box = document.querySelector('.o_mbb_search'); q = box ? box.value : (window.o_mbb_q || ''); }
    q = (q || '').trim(); window.o_mbb_q = q;
    var root = document.querySelector('.o_mbb_root'); if (!root) { return; }
    var words = q.toLowerCase().split(' ').filter(function (w) { return w; });
    var on = words.length > 0, edit = o_mbb_editing(), found = 0, grands = [];
    root.classList.toggle('o_mbb_searching', on);
    document.querySelectorAll('.o_mbb_table').forEach(function (t) {
        if (!t.querySelector('tr.o_mbt_folded_scope')) { return; }  // Net table: done below
        var nm = t.querySelectorAll('thead th.o_mbt_amount').length - 1, grand = [], g, sums = null, head = null, label = '', hits = 0, adds = [];
        for (g = 0; g <= nm; g++) { grand.push(0); }
        function close(){
            if (!head) { return; }
            head.classList.toggle('o_mbb_srch_hit', on && hits > 0); head.classList.toggle('o_mbb_srch_hide', on && !hits);
            adds.forEach(function (a) { a.classList.toggle('o_mbb_srch_hit', on && hits > 0 && edit); a.classList.toggle('o_mbb_srch_hide', on && !(hits > 0 && edit)); });
            var tds = head.querySelectorAll('td.o_mbt_subtotal');
            for (var i = 0; i < tds.length; i++) { o_mbb_set_sum(tds[i], sums[i], on, false); }
            o_mbb_set_sum(head.lastElementChild, sums[nm], on, true);
        }
        Array.prototype.forEach.call(t.tBodies[0] ? t.tBodies[0].rows : [], function (tr) {
            if (tr.classList.contains('o_mbt_folded_scope')) {
                close(); head = tr; hits = 0; adds = []; sums = grand.map(function () { return 0; });
                var lb = tr.querySelector('.o_mbt_folded_label'); label = (lb ? lb.textContent : '').toLowerCase();
                return;
            }
            if (tr.classList.contains('o_mbb_add_row')) { adds.push(tr); return; }
            if (!tr.classList.contains('o_mbt_scope_child') || !head) { return; }
            var text = label + ' | ' + o_mbb_row_text(tr);
            var hit = on && (edit || !tr.classList.contains('o_mbb_zero')) && words.every(function (w) { return text.indexOf(w) !== -1; });
            tr.classList.toggle('o_mbb_srch_hit', hit); tr.classList.toggle('o_mbb_srch_hide', on && !hit);
            if (!hit) { return; }
            hits++; found++;
            var cells = tr.querySelectorAll('.o_mbb_cell');
            for (var i = 0; i < cells.length; i++) {
                var inp = cells[i].querySelector('input'), v = o_mbb_num(inp ? inp.value : cells[i].textContent);
                sums[i] += v; sums[nm] += v; grand[i] += v; grand[nm] += v;
            }
        });
        close();
        var gr = t.querySelector('tr.o_mbt_grand');
        if (gr) {
            var gtd = gr.querySelectorAll('td.o_mbt_amount');
            for (g = 0; g < gtd.length; g++) { o_mbb_set_sum(gtd[g], grand[g], on, g === gtd.length - 1); }
        }
        if (on && found) { var d = t.closest('details.o_mbb_section'); if (d && t.querySelector('tr.o_mbb_srch_hit')) { d.open = true; } }
        grands.push(grand);
    });
    // Net table: Total Income / Total Expenses / Net of the lines found
    var tables = document.querySelectorAll('.o_mbb_table'), net = tables[tables.length - 1];
    if (net && !net.querySelector('tr.o_mbt_folded_scope') && grands.length === 2) {
        var nrows = net.tBodies[0] ? net.tBodies[0].rows : [];
        [grands[0], grands[1], grands[0].map(function (v, i) { return v - grands[1][i]; })].forEach(function (vals, r) {
            if (!nrows[r]) { return; }
            var tds = nrows[r].querySelectorAll('td.o_mbt_amount');
            for (var i = 0; i < tds.length; i++) { o_mbb_set_sum(tds[i], vals[i], on, i === tds.length - 1); }
        });
    }
    var info = document.querySelector('.o_mbb_search_info'), x = document.querySelector('.o_mbb_search_x');
    if (info) {
        info.textContent = on ? (found ? found + ' line(s) found - totals are of these lines' : 'No lines match "' + q + '"') : '';
        info.classList.toggle('o_mbb_none', on && !found);
    }
    if (x) { x.style.display = on ? '' : 'none'; }
    setTimeout(o_mbb_freeze, 0);
}
function o_mbb_search_clear(){
    var box = document.querySelector('.o_mbb_search'); if (box) { box.value = ''; box.focus(); }
    o_mbb_search('');
}
if (!window.__o_mbb_search_v1) { window.__o_mbb_search_v1 = true;
document.addEventListener('input', function (ev) {
    if (!ev.target.classList || !ev.target.classList.contains('o_mbb_search')) { return; }
    clearTimeout(window.__o_mbb_search_t);
    window.__o_mbb_search_t = setTimeout(function () { o_mbb_search(ev.target.value); }, 150);
}, true);
document.addEventListener('keydown', function (k) {
    if (!k.target.classList || !k.target.classList.contains('o_mbb_search')) { return; }
    k.stopPropagation();
    if (k.key === 'Enter') { k.preventDefault(); clearTimeout(window.__o_mbb_search_t); o_mbb_search(k.target.value); }
    if (k.key === 'Escape') { k.preventDefault(); o_mbb_search_clear(); }
}, true);
}
</script>
<div class='o_mbb_tools'>
  <span class='o_mbb_searchbox'>
    <input type='text' class='o_mbb_search' autocomplete='off'
           placeholder='Search Income + Expenses: name, customer, scope, type, note, amount...'
           title='Filters both tables. Several words = all must match. Esc clears.'/>
    <button type='button' class='o_mbb_search_x' style='display:none' title='Clear search' onclick='o_mbb_search_clear()'>&#215;</button>
  </span>
  <span class='o_mbb_search_info'></span>
</div>
<div class='o_mbb_tools'>
  <span class='o_mbb_view_only'>
    <button type='button' class='o_mbb_btn o_mbb_btn_editmode' onclick='o_mbb_edit_table()'>Edit Tables</button>
  </span>
  <span class='o_mbb_view_only o_mbb_note'>Read only. Click a name to open the line (all months + notes); red dot = note (hover to read). Click Edit Tables to change amounts, names, frequency, notes or lines.</span>
  <span class='o_mbb_view_only o_mbb_saved'></span>
  <span class='o_mbb_savebar o_mbb_edit_only'>
    <button type='button' class='o_mbb_btn o_mbb_btn_save' onclick='o_mbb_save(this)'>Save Changes</button>
    <button type='button' class='o_mbb_btn o_mbb_btn_cancel' onclick='o_mbb_discard()'>Cancel</button>
    <span class='o_mbb_count'>No changes</span>
  </span>
  <button type='button' class='o_mbb_btn o_mbb_delete o_mbb_edit_only' onclick='o_mbb_delete(this)'>Remove Selected</button>
  <button type='button' class='o_mbb_btn o_mbb_btn_light o_mbb_edit_only' onclick='o_mbb_select_all(this, true)'>Select All (open tables)</button>
  <button type='button' class='o_mbb_btn o_mbb_btn_light o_mbb_edit_only' onclick='o_mbb_select_all(this, false)'>Clear</button>
  <span class='o_mbb_note o_mbb_edit_only'>Removes the lines from Manual Budgeting only. L1 / L2 and their documents are not changed.</span>
  <span class='o_mbb_msg'></span>
</div>"""

    def _render_net_html(self, income_rows, expense_rows):
        """Same columns as the Income / Expenses grids so the months line up."""
        months = self._month_slots()
        inc, exp = self._empty_months(), self._empty_months()
        for row in income_rows:
            for i, value in enumerate(row['months']):
                inc[i] += value
        for row in expense_rows:
            for i, value in enumerate(row['months']):
                exp[i] += value
        net = [inc[i] - exp[i] for i in range(len(months))]
        colgroup = self._cpa_colgroup5()
        head = ''.join("<th class='o_mbt_amount'>%s</th>" % html_escape(m['label']) for m in months)

        def line(label, values, cls='o_mbt_scope_total'):
            cells = ''.join("<td class='o_mbt_amount'>%s</td>" % (self._format_amount(v) if round(v, 2) else '') for v in values)
            return ("<tr class='%s'><td colspan='2'>%s</td><td colspan='3'></td>%s<td class='o_mbt_amount'>%s</td></tr>") % (
                cls, html_escape(label), cells, self._format_amount(sum(values)))

        return (
            "<div class='o_mbt_wrap'><div class='o_mbt_title'><h2>%s</h2></div><div class='o_mbt_scroll'>"
            "<table class='o_mbt_table o_mbb_table'%s>%s<thead><tr><th colspan='2'>%s</th><th colspan='3'></th>%s"
            "<th class='o_mbt_amount'>%s</th></tr></thead><tbody>%s%s%s</tbody></table></div></div>"
        ) % (
            html_escape(_('Manual Budgeting - Net')), self._cpa_table_attrs(), colgroup, html_escape(_('Total')), head,
            html_escape(_('Total')), line(_('Total Income'), inc), line(_('Total Expenses'), exp),
            line(_('Net (Income - Expenses)'), net, 'o_mbt_grand'),
        )

    # ---------------- buttons ----------------
    def action_edit_budget_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Manual Budgeting - Edit Lines'),
            'res_model': 'erp.service.manual.budget.line',
            'view_mode': 'tree',
            'views': [(self.env.ref('co_erp_tally.erp_service_manual_budget_line_tree').id, 'tree')],
            'context': {'cpa_budget_start': fields.Date.to_string(_first_day(self.period_start)),
                        'search_default_group_section': 1},
            'target': 'current',
        }

    def action_fetch_from_actual(self):
        """Replace the manual data with L1 (income, scope wise) and L2 (expenses, type wise) as is."""
        self.ensure_one()
        start = _first_day(self.period_start)
        months = [start + relativedelta(months=i) for i in range(12)]
        Line = self.env['erp.service.manual.budget.line'].sudo()
        Amount = self.env['erp.service.manual.budget.amount'].sudo()
        Line.search([('company_id', 'in', [self.env.company.id, False])]).unlink()

        def store(section, group, name, source, values, task='', partner=''):
            if not any(values):
                return
            line = Line.create({'section': section, 'group_name': group or _('No Scope'),
                                'name': name or '-', 'source': source,
                                'task_name': Line._cpa_clean_task(section, task or '', partner or name),
                                'partner_name': partner or ''})
            Amount.create([{'line_id': line.id, 'month': months[i], 'amount': value}
                           for i, value in enumerate(values[:12]) if value])

        # income: every section of L1 Monthly Master Table
        master = self.env['erp.service.monthly.master.wizard'].create({'period_start': start})
        for section in master._collect_sections():
            title = section.get('title') or ''
            for row in section.get('rows') or []:
                store('income', row.get('scope'), row.get('customer') or row.get('task'), title,
                      list(row.get('months') or []), self._cpa_task_name(row, section.get('section_id')),
                      row.get('customer') or '')
        # expenses: L2 Monthly Expenses Table
        billing = self.env['erp.service.monthly.billing.wizard'].create(
            {'period_start': start, 'table_type': 'expense', 'view_mode': 'all'})
        for row in billing._collect_expense_rows():
            store('expense', row.get('scope'), row.get('customer') or row.get('task'), _('L2 Monthly Expenses Table'),
                  list(row.get('months') or []), row.get('task') or '', row.get('customer') or '')
        return self.action_apply()

    @staticmethod
    def _cpa_row_task(row):
        """Task / order name of an L1 / L2 row; Cont. Order rows keep it on their children."""
        task = (row.get('task') or '').strip()
        if task:
            return task
        names = []
        for child in row.get('children') or []:
            name = (child.get('task') or '').strip()
            if name and name not in names:
                names.append(name)
        return '; '.join(names)

    def _cpa_task_name(self, row, section_id=None):
        """Project task name of an L1 row (not the CPT / quotation / invoice number)."""
        if section_id == 'l2':
            return (row.get('task') or '').strip()
        names = []

        def add(task):
            task = task[:1] if task else task
            if task and task.name and task.name not in names:
                names.append(task.name)

        Contract = self.env['erp.service.contract'].sudo() if 'erp.service.contract' in self.env else None
        CLine = self.env['erp.service.contract.line'].sudo() if 'erp.service.contract.line' in self.env else None

        def to_int(value):
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0

        for item in (row.get('children') or []) + [row]:
            if CLine is not None:
                line_ids = [to_int(item.get('line_id'))] + [to_int(i) for i in (item.get('contract_line_ids') or [])]
                for line in CLine.browse([i for i in line_ids if i]).exists():
                    for fname in ('embed_task_id', 'cpabooks_shell_cont_order_task_id'):
                        if fname in line._fields and line[fname]:
                            add(line[fname])
                            break
            cid = to_int(item.get('contract_id'))
            if Contract is not None and cid:
                contract = Contract.browse(cid).exists()
                if contract and not names:
                    for fname in ('primary_task_id', 'shell_link_task_id', 'task_ids'):
                        if fname in contract._fields and contract[fname]:
                            add(contract[fname])
                            break
        if not names and section_id == 'l5sq' and 'sale.order' in self.env:
            order = self.env['sale.order'].sudo().search([('name', '=', (row.get('task') or '').strip())], limit=1)
            if order and 'tasks_ids' in order._fields:
                add(order.tasks_ids)
        if not names and section_id == 'l1':
            return (row.get('task') or '').strip()  # CRM: the opportunity title
        return '; '.join(names)

    @api.model
    def _cpa_backfill_names(self, force_income=False):
        """Fill Task / Expense Name and Customer / Vendor of existing lines from L1 / L2, matching
        scope + name + month amounts. Amounts are not changed."""
        Line = self.env['erp.service.manual.budget.line'].sudo()
        todo = Line.search(['|', ('task_name', '=', False), ('task_name', '=', '-')])
        if force_income:
            todo |= Line.search([('section', '=', 'income')])
        if not todo:
            return 0
        Amount = self.env['erp.service.manual.budget.amount'].sudo()
        first = Amount.search([('line_id', 'in', todo.ids)], order='month', limit=1)
        start = _first_day(first.month) if first else (fields.Date.today() + relativedelta(months=-1)).replace(day=1)
        months = [start + relativedelta(months=i) for i in range(12)]
        key = ErpServiceManualBudgetWizard._cpa_key
        actual = {'income': [], 'expense': []}
        master = self.env['erp.service.monthly.master.wizard'].create({'period_start': start})
        for section in master._collect_sections():
            for row in section.get('rows') or []:
                row = dict(row, cpa_section=section.get('section_id'))
                actual['income'].append(row)
        billing = self.env['erp.service.monthly.billing.wizard'].create(
            {'period_start': start, 'table_type': 'expense', 'view_mode': 'all'})
        actual['expense'] += billing._collect_expense_rows()
        used, done = set(), 0
        for line in todo:
            vec = [0.0] * 12
            for a in line.amount_ids:
                d = _first_day(a.month)
                if d in months:
                    vec[months.index(d)] += a.amount
            cands = [(i, r) for i, r in enumerate(actual[line.section])
                     if (line.section, i) not in used and key(r.get('scope')) == key(line.group_name)
                     and key(r.get('customer') or r.get('task')) == key(line.name)]
            exact = [c for c in cands if [round(x, 2) for x in (list(c[1].get('months') or []) + [0.0] * 12)[:12]] == [round(x, 2) for x in vec]]
            pick = (exact or cands or [None])[0]
            if pick:
                used.add((line.section, pick[0]))
                task = (self._cpa_task_name(pick[1], pick[1].get('cpa_section')) if line.section == 'income'
                        else (pick[1].get('task') or ''))
                partner = pick[1].get('customer') or line.name
                line.write({'task_name': Line._cpa_clean_task(line.section, task or '-', partner), 'partner_name': partner})
            else:
                line.write({'task_name': '-', 'partner_name': line.name})
            done += 1
        return done

    @api.model
    def action_open_manual_budgeting(self):
        wizard = self.create({'table_type': 'contract', 'unpaid_only': False})
        return wizard.action_apply()
