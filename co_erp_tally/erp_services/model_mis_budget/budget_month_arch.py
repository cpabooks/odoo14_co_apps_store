# -*- coding: utf-8 -*-
"""Reorder budget month columns in list arches from Start Month."""
import logging
import re

from lxml import etree

from odoo import _, api, fields, models
from odoo.tools.sql import column_exists, create_column, table_exists

_logger = logging.getLogger(__name__)

MONTH_KEYS = [
    'jan', 'feb', 'mar', 'apr', 'may', 'jun',
    'jul', 'aug', 'sep', 'oct', 'nov', 'dec',
]
MONTH_RE = re.compile(
    r'^(?P<prefix>.+)_(?P<month>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)$'
)


def month_order_from_start(start):
    start = start if start in MONTH_KEYS else 'jan'
    idx = MONTH_KEYS.index(start)
    return MONTH_KEYS[idx:] + MONTH_KEYS[:idx]


def _reorder_tree_months(tree, order):
    children = list(tree)
    rebuilt = []
    i = 0
    while i < len(children):
        node = children[i]
        if node.tag != 'field':
            rebuilt.append(node)
            i += 1
            continue
        match = MONTH_RE.match(node.get('name') or '')
        if not match:
            rebuilt.append(node)
            i += 1
            continue
        prefix = match.group('prefix')
        month_nodes = {}
        j = i
        while j < len(children):
            cand = children[j]
            if cand.tag != 'field':
                break
            cm = MONTH_RE.match(cand.get('name') or '')
            if not cm or cm.group('prefix') != prefix:
                break
            month_nodes[cm.group('month')] = cand
            j += 1
        if len(month_nodes) != 12:
            rebuilt.append(node)
            i += 1
            continue
        for key in order:
            mnode = month_nodes[key]
            mnode.set('string', key.upper())
            rebuilt.append(mnode)
        i = j
    # Replace tree children
    for child in list(tree):
        tree.remove(child)
    for child in rebuilt:
        tree.append(child)


def reorder_month_fields_in_arch(arch, start_month):
    """Return arch XML with each contiguous 12-month field block rotated."""
    if not arch:
        return arch
    order = month_order_from_start(start_month)
    try:
        root = etree.fromstring(arch if isinstance(arch, bytes) else arch.encode('utf-8'))
    except etree.XMLSyntaxError:
        return arch

    if root.tag == 'tree':
        trees = [root]
    else:
        trees = root.xpath('.//tree')

    for tree in trees:
        _reorder_tree_months(tree, order)

    return etree.tostring(root, encoding='unicode')


def inject_month_cell_notes_field(arch):
    """Ensure invisible month_cell_notes is present on cpa_budget_tree lists."""
    if not arch:
        return arch
    try:
        root = etree.fromstring(arch if isinstance(arch, bytes) else arch.encode('utf-8'))
    except etree.XMLSyntaxError:
        return arch

    if root.tag == 'tree':
        trees = [root]
    else:
        trees = root.xpath('.//tree')

    changed = False
    for tree in trees:
        cls = tree.get('class') or ''
        if 'cpa_budget_tree' not in cls:
            continue
        if 'cpa_budget_tree_dues' in cls:
            continue
        if tree.xpath("./field[@name='month_cell_notes']"):
            continue
        note_node = etree.Element('field', {
            'name': 'month_cell_notes',
            'invisible': '1',
        })
        display = tree.xpath("./field[@name='display_type']")
        if display:
            display[0].addnext(note_node)
        else:
            # After <control> if any, else at start
            control = tree.xpath('./control')
            if control:
                control[0].addnext(note_node)
            else:
                tree.insert(0, note_node)
        changed = True

    if not changed:
        return arch
    return etree.tostring(root, encoding='unicode')


class BudgetMonthArchMixin(models.AbstractModel):
    _name = 'cpabooks.budget.month.arch.mixin'
    _description = 'Budget month column arch reorder'

    month_cell_notes = fields.Text(
        string='Month Cell Notes',
        help='JSON map of month field → Excel-style cell comment '
             '(e.g. {"budget_cy_jul": "Half month"}).',
        copy=False,
    )
    task_id = fields.Many2one(
        'project.task',
        string='Task',
        ondelete='set null',
        index=True,
        help='Linked project task for this budget line.',
    )
    task_name = fields.Char(
        related='task_id.name',
        string='Task Name',
        readonly=False,
        store=True,
        help='Rename the linked task in place. Does not create a new budget row.',
    )
    task_user_id = fields.Many2one(
        related='task_id.user_id',
        string='Assigned To',
        store=True,
        readonly=True,
        help='Task assignee (project.task user_id).',
    )
    task_inv_frequency = fields.Char(
        string='Inv. Frequency',
        compute='_compute_task_inv_frequency',
        help='Readonly from Task Invoice Frequency (Forecast load). '
             'CPT Cont. Regi keeps order amounts separately.',
    )
    task_contract_amount = fields.Float(
        string='Cont. Amount',
        digits=(16, 0),
        readonly=True,
        help='Period Cont. Amount from the Task form only — not editable on the budget grid.',
    )
    task_scope_name = fields.Char(
        string='Scope',
        compute='_compute_task_scope_status',
        help='L3 Task Scope.',
    )
    task_status_label = fields.Char(
        string='Status',
        compute='_compute_task_scope_status',
        help='L3 Task Status.',
    )
    line_selected = fields.Boolean(
        string='Select',
        default=False,
        help='Multi-select this budget line for Archive / Delete / Hold / Inactive.',
    )
    sr_no = fields.Integer(
        string='Sr.',
        compute='_compute_sr_no',
        help='1, 2, 3… numbering within each section (sorted by sequence).',
    )
    dues_paid = fields.Float(
        string='Paid',
        digits=(16, 0),
        copy=False,
        help='Amount already received for the current calendar month.',
    )
    dues_month_amount = fields.Float(
        string='Month',
        compute='_compute_dues_fields',
        digits=(16, 0),
        help='Budget CY amount for the current calendar month.',
    )
    dues_balance = fields.Float(
        string='Dues',
        compute='_compute_dues_fields',
        digits=(16, 0),
        help='Current month Budget CY minus Paid.',
    )
    is_amc_scope = fields.Boolean(
        string='AMC Scope',
        compute='_compute_is_amc_scope',
        store=True,
        index=True,
        help='True when this line belongs to a contract scope whose name contains AMC '
             '(or the section title itself is AMC-related).',
    )
    is_dues_club_section = fields.Boolean(
        string='Dues Client Section',
        default=False,
        copy=True,
        help='Section header used only on the Dues tab (customer-wise). Hidden on Budget CY.',
    )
    is_nested_client_section = fields.Boolean(
        string='Nested Client Section',
        default=False,
        copy=False,
        help='Customer sub-header under a Frequency section on Budget CY.',
    )

    @api.model
    def _budget_text_is_amc(self, text):
        return 'amc' in (text or '').lower()

    @api.model
    def _budget_task_is_amc_scope(self, task):
        """Match task Scope (contract_scope_id / scope_id) containing AMC."""
        if not task:
            return False
        if 'erp_amc_has_scope' in task._fields and task.erp_amc_has_scope:
            return True
        scope = False
        if 'contract_scope_id' in task._fields and task.contract_scope_id:
            scope = task.contract_scope_id
        elif 'scope_id' in task._fields and task.scope_id:
            scope = task.scope_id
        if scope and self._budget_text_is_amc(scope.display_name or scope.name):
            return True
        return self._budget_text_is_amc(task.name)

    @api.depends('display_type', 'name', 'section_name', 'task_id', 'task_id.name')
    def _compute_is_amc_scope(self):
        for rec in self:
            if rec.display_type == 'line_section':
                rec.is_amc_scope = rec._budget_text_is_amc(
                    rec.name or rec.section_name
                )
            else:
                rec.is_amc_scope = rec._budget_task_is_amc_scope(rec.task_id)

    def _auto_init(self):
        result = super()._auto_init()
        table = getattr(self, '_table', None)
        cr = self.env.cr
        if table and self._auto and table_exists(cr, table):
            if not column_exists(cr, table, 'is_amc_scope'):
                create_column(cr, table, 'is_amc_scope', 'bool')
            if not column_exists(cr, table, 'is_dues_club_section'):
                create_column(cr, table, 'is_dues_club_section', 'bool')
            if not column_exists(cr, table, 'is_nested_client_section'):
                create_column(cr, table, 'is_nested_client_section', 'bool')
        return result

    @api.model
    def _dues_month_key(self):
        today = fields.Date.context_today(self)
        return MONTH_KEYS[today.month - 1]

    @api.depends(
        'dues_paid',
        'budget_cy_jan', 'budget_cy_feb', 'budget_cy_mar', 'budget_cy_apr',
        'budget_cy_may', 'budget_cy_jun', 'budget_cy_jul', 'budget_cy_aug',
        'budget_cy_sep', 'budget_cy_oct', 'budget_cy_nov', 'budget_cy_dec',
    )
    def _compute_dues_fields(self):
        month_key = self._dues_month_key()
        fname = 'budget_cy_%s' % month_key
        for rec in self:
            amount = (getattr(rec, fname, 0.0) or 0.0) if fname in rec._fields else 0.0
            rec.dues_month_amount = amount
            rec.dues_balance = amount - (rec.dues_paid or 0.0)

    @api.depends('task_id', 'task_id.name', 'task_id.stage_id', 'display_type')
    def _compute_task_scope_status(self):
        ProgressLine = self.env['budget.in.progress.line'] if 'budget.in.progress.line' in self.env else False
        Budget = self.env['mis.budget']
        for rec in self:
            rec.task_scope_name = False
            rec.task_status_label = False
            if rec.display_type or not rec.task_id:
                continue
            if ProgressLine:
                rec.task_scope_name = ProgressLine._scope_name_from_task(rec.task_id) or False
            rec.task_status_label = Budget._budget_task_status_label(rec.task_id) or False

    @api.depends('sequence', 'display_type', 'mis_id')
    def _section_rollup_values(self, member_lines):
        """Month + Cont. Amount + dues totals for a section header."""
        values = {
            'actual_cy_account': False,
            'partner_id': False,
            'section_name': False,
        }
        if getattr(self, 'is_nested_client_section', False):
            values.pop('section_name', None)
            partners = member_lines.mapped('partner_id')
            if len(partners) == 1:
                values['partner_id'] = partners.id
        prefixes = getattr(
            self, '_amount_prefixes',
            ['actual_cy', 'actual_ly', 'payment_cyp', 'budget_cy', 'budget_ly'],
        )
        months = getattr(self, '_month_keys', MONTH_KEYS)
        for prefix in prefixes:
            for month in months:
                total = sum(
                    getattr(member, '%s_%s' % (prefix, month)) or 0.0
                    for member in member_lines
                )
                values['%s_%s' % (prefix, month)] = (
                    total if abs(total) > 0.0001 else False
                )
        paid_total = sum(
            getattr(member, 'dues_paid', 0.0) or 0.0 for member in member_lines
        )
        values['dues_paid'] = paid_total
        if 'task_contract_amount' in self._fields:
            cont_total = sum(
                getattr(member, 'task_contract_amount', 0.0) or 0.0
                for member in member_lines
            )
            values['task_contract_amount'] = (
                cont_total if abs(cont_total) > 0.0001 else False
            )
        return values

    def _compute_sr_no(self):
        """Group-wise serial: restart at 1 after each section header."""
        for rec in self:
            rec.sr_no = 0
        by_mis = {}
        for rec in self:
            if rec.mis_id:
                by_mis.setdefault(rec.mis_id, self.browse())
                by_mis[rec.mis_id] |= rec
        parent_field = (
            'income_budget_line_ids'
            if self._name == 'income.mis.budget.line'
            else 'expense_budget_line_ids'
        )
        for mis, recs in by_mis.items():
            all_lines = getattr(mis, parent_field, recs) or recs
            n = 0
            for line in all_lines.sorted(lambda l: (l.sequence or 0, l.id or 0)):
                if line.display_type:
                    n = 0
                    if line in recs:
                        line.sr_no = 0
                else:
                    n += 1
                    if line in recs:
                        line.sr_no = n

    def _resolve_task_inv_frequency_label(self, task=None):
        """Inv. Frequency label: same as Task form Invoice Frequency (shell), then scope / period.

        Task shell is what the user edits on the form — Forecast grouping must match that.
        Scope is only a fallback when shell is empty.
        """
        task = task if task is not None else self.task_id
        if not task:
            return False
        label = False
        # 1) Task form "Invoice Frequency" (cpabooks_shell_invoice_frequency)
        if 'cpabooks_shell_invoice_frequency' in task._fields:
            val = task.cpabooks_shell_invoice_frequency
            if val:
                field = task._fields['cpabooks_shell_invoice_frequency']
                sel = field._description_selection(task.env)
                label = dict(sel).get(val, val)
                if label:
                    return label
        # 2) Contract Scope policy (when shell empty)
        scope = getattr(task, 'contract_scope_id', False)
        if scope:
            period = getattr(scope, 'default_task_period', False)
            period_labels = {
                'month': 'Monthly',
                'quarter': 'Quarterly',
                'year': 'Yearly',
                'once': 'One Time',
            }
            if period and period in period_labels:
                return period_labels[period]
            inv = getattr(scope, 'default_invoice_frequency', False)
            if inv and 'default_invoice_frequency' in scope._fields:
                field = scope._fields['default_invoice_frequency']
                sel = field._description_selection(scope.env)
                label = dict(sel).get(inv, inv)
                if label:
                    return label
        # 3) Legacy task.period
        if 'period' in task._fields and task.period:
            field = task._fields['period']
            sel = field._description_selection(task.env)
            label = dict(sel).get(task.period, task.period)
        return label

    @api.depends(
        'task_id',
        'task_id.cpabooks_shell_invoice_frequency',
        'task_id.period',
        'task_id.contract_scope_id',
        'task_id.contract_scope_id.default_task_period',
        'task_id.contract_scope_id.default_invoice_frequency',
    )
    def _compute_task_inv_frequency(self):
        for line in self:
            line.task_inv_frequency = line._resolve_task_inv_frequency_label()

    @api.onchange('task_id')
    def _onchange_task_id_contract_amount(self):
        for line in self:
            if line.task_id:
                line.task_contract_amount = line._resolve_task_contract_amount(line.task_id)

    def _resolve_task_contract_amount(self, task):
        """Task Cont. Amount: service_amount, else Task amount, else monthly."""
        if not task:
            return 0.0
        return (
            getattr(task, 'service_amount', 0.0)
            or getattr(task, 'amount', 0.0)
            or getattr(task, 'service_monthly_amount', 0.0)
            or 0.0
        )

    def action_rename_linked_task(self, new_name):
        """Rename the linked task in place (keeps the same task_id / search list)."""
        self.ensure_one()
        new_name = (new_name or '').strip()
        if not self.task_id or not new_name:
            return False
        self.task_id.with_context(skip_budget_income_sync=True).write({
            'name': new_name,
        })
        self.with_context(
            skip_section_refresh=True,
            skip_income_freq_reorg=True,
            skip_budget_income_sync=True,
        ).write({
            'name': new_name,
            'line_name': new_name,
        })
        return True

    def action_open_budget_task(self):
        """Open the linked task form (same modal as Task Name many2one)."""
        self.ensure_one()
        if not self.task_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Task Name'),
            'res_model': 'project.task',
            'res_id': self.task_id.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': dict(self.env.context, form_view_initial_mode='edit'),
        }


    @api.model
    def fields_view_get(self, view_id=None, view_type='form', toolbar=False, submenu=False):
        res = super(BudgetMonthArchMixin, self).fields_view_get(
            view_id=view_id, view_type=view_type, toolbar=toolbar, submenu=submenu
        )
        if view_type != 'tree':
            return res
        try:
            res['arch'] = inject_month_cell_notes_field(res['arch'])
            if 'month_cell_notes' not in res.get('fields', {}):
                res.setdefault('fields', {})['month_cell_notes'] = self.fields_get(
                    ['month_cell_notes']
                )['month_cell_notes']
        except Exception:
            _logger.exception('Failed to inject month_cell_notes on budget tree')
        start = self.env.context.get('cpa_budget_start_month')
        if not start:
            budget_id = self.env.context.get('default_mis_id') or self.env.context.get('active_id')
            if budget_id:
                bud = self.env['mis.budget'].browse(budget_id)
                if bud.exists():
                    start = bud.forecast_mon_cy
        if not start:
            return res
        try:
            res['arch'] = reorder_month_fields_in_arch(res['arch'], start)
        except Exception:
            _logger.exception('Failed to reorder budget month columns')
        return res

    def read(self, fields=None, load='_classic_read'):
        """Always return many2one as False or [id, name] — never omit the key."""
        rows = super(BudgetMonthArchMixin, self).read(fields=fields, load=load)
        if load != '_classic_read':
            return rows
        names = fields or [name for name in self._fields]
        m2o_names = [
            name for name in names
            if name in self._fields and self._fields[name].type == 'many2one'
        ]
        for row in rows:
            for name in m2o_names:
                val = row.get(name, False)
                if val is None or val is False:
                    row[name] = False
                elif isinstance(val, (list, tuple)):
                    if not val:
                        row[name] = False
                    elif len(val) < 2:
                        row[name] = [val[0], '']
        return rows

