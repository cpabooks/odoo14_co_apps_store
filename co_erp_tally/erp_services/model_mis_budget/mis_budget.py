import base64
import calendar
import io
import json
import logging
import re
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape
from odoo.tools.sql import column_exists, create_column, table_exists

_logger = logging.getLogger(__name__)

MONTHS = [
    ('jan', 'January'),
    ('feb', 'February'),
    ('mar', 'March'),
    ('apr', 'April'),
    ('may', 'May'),
    ('jun', 'June'),
    ('jul', 'July'),
    ('aug', 'August'),
    ('sep', 'September'),
    ('oct', 'October'),
    ('nov', 'November'),
    ('dec', 'December'),
]
MONTH_KEYS = [month for month, _label in MONTHS]

# Default GT section headers (user may keep, edit, or delete as needed)
DEFAULT_INCOME_SECTIONS = [
    'GT Monthly Retainers',
    'GT Stagger 1Q',
    'GT Stagger 2Q',
    'GT Stagger 3Q',
    'GT ERP AMC',
    'GT LEADS',
    'GT Varitation Taxes Services',
    'GT ERP Sales / Data Migration',
    'GT Quick Add (New Jobs)',
    'GT LOANS / REFUNDS',
]
DEFAULT_EXPENSE_SECTIONS = [
    'GT Family Expenses',
    'GT Abu Dhabi Expenses',
    'GT Auralee Expenses',
    'GT Sajid Expenses',
    'GT Visa / Insurance Expense',
    'GT Vaction Expenses',
    'GT Vehicle Expenses',
    'GT Server Expenses',
    'GT CARD PAY',
    'GT Salaries',
    'GT House Rent & Utilities',
    'GT Backlog Payments',
    'GT Loan and Interest Payments',
]


def _budget_first_of_month(d, month_delta=0):
    """First day of ``d``'s month, shifted by ``month_delta`` months."""
    if not d:
        d = date.today()
    if not isinstance(d, date):
        d = fields.Date.from_string(d)
    year = d.year
    month = d.month + int(month_delta or 0)
    while month > 12:
        month -= 12
        year += 1
    while month < 1:
        month += 12
        year -= 1
    return date(year, month, 1)


def _budget_last_of_month(d):
    first = _budget_first_of_month(d, 0)
    last_day = calendar.monthrange(first.year, first.month)[1]
    return date(first.year, first.month, last_day)


def _budget_default_period_dates(env_or_record):
    """Last month 1st → next month last (e.g. 15 Aug 2026 → 1 Jul – 30 Sep)."""
    today = fields.Date.context_today(env_or_record)
    start = _budget_first_of_month(today, -1)
    end = _budget_last_of_month(_budget_first_of_month(today, 1))
    return start, end


def _budget_period_dates_for_span(env_or_record, span):
    """N months starting at last calendar month."""
    today = fields.Date.context_today(env_or_record)
    start = _budget_first_of_month(today, -1)
    try:
        n = int(span or 3)
    except (TypeError, ValueError):
        n = 3
    if n not in (3, 6, 12):
        n = 3
    end = _budget_last_of_month(_budget_first_of_month(start, n - 1))
    return start, end


def _default_budget_start_month(self):
    """Default = previous calendar month (one month forward history)."""
    today = fields.Date.context_today(self)
    if today.month == 1:
        return 'dec'
    return MONTH_KEYS[today.month - 2]


def _default_budget_period_from(self):
    return _budget_default_period_dates(self)[0]


def _default_budget_period_to(self):
    return _budget_default_period_dates(self)[1]


class MisBudget(models.Model):
    # ERP Services owns the mis.budget stub. Extend that model — do not
    # re-declare _name or Odoo replaces the registry class and drops ERP
    # methods (action_feed_erp_orders).
    _inherit = 'mis.budget'
    _description = 'Budgets'
    _rec_name = 'name'

    _budget_tab_line_fields = (
        'income_budget_line_ids',
        'income_actual_cy_line_ids',
        'income_actual_ly_line_ids',
        'income_payment_cyp_line_ids',
        'income_budget_cy_line_ids',
        'income_dues_line_ids',
        'income_amc_line_ids',
        'expense_budget_line_ids',
        'expense_actual_cy_line_ids',
        'expense_actual_ly_line_ids',
        'expense_payment_cyp_line_ids',
        'expense_budget_cy_line_ids',
        'expense_dues_line_ids',
        'expense_amc_line_ids',
    )

    @api.model
    def fields_view_get(self, view_id=None, view_type='form', toolbar=False, submenu=False):
        res = super(MisBudget, self).fields_view_get(
            view_id=view_id, view_type=view_type, toolbar=toolbar, submenu=submenu
        )
        if view_type != 'form':
            return res
        from .budget_month_arch import (
            inject_month_cell_notes_field,
            reorder_month_fields_in_arch,
        )
        start = self.env.context.get('cpa_budget_start_month')
        if not start:
            budget_id = self.env.context.get('active_id') or (
                self.ids[0] if self.ids else False
            )
            if budget_id:
                # SQL only — ORM browse SELECTs every stored column and crashes
                # when Python has a new field but DB upgrade has not run yet.
                try:
                    self.env.cr.execute(
                        """SELECT budget_period_from, forecast_mon_cy
                             FROM mis_budget WHERE id = %s LIMIT 1""",
                        (int(budget_id),),
                    )
                    row = self.env.cr.fetchone()
                    start = False
                    if row:
                        period_from, forecast = row[0], row[1]
                        if period_from:
                            try:
                                start = MONTH_KEYS[period_from.month - 1]
                            except Exception:
                                start = False
                        if not start:
                            start = forecast
                except Exception:
                    _logger.exception(
                        'mis.budget fields_view_get: failed reading period/start month id=%s',
                        budget_id,
                    )
                    start = False
        try:
            res['arch'] = inject_month_cell_notes_field(res['arch'])
            if start:
                res['arch'] = reorder_month_fields_in_arch(res['arch'], start)
            for fname in self._budget_tab_line_fields:
                field_info = res.get('fields', {}).get(fname) or {}
                tree = (field_info.get('views') or {}).get('tree') or {}
                if not tree.get('arch'):
                    continue
                tree['arch'] = inject_month_cell_notes_field(tree['arch'])
                if start:
                    tree['arch'] = reorder_month_fields_in_arch(tree['arch'], start)
                tree_fields = tree.setdefault('fields', {})
                if 'month_cell_notes' not in tree_fields:
                    comodel = self._fields[fname].comodel_name
                    if comodel and 'month_cell_notes' in self.env[comodel]._fields:
                        tree_fields['month_cell_notes'] = self.env[comodel].fields_get(
                            ['month_cell_notes']
                        )['month_cell_notes']
        except Exception:
            _logger.exception('Failed to inject cell notes / reorder budget form months')
        return res

    name = fields.Char('Name', required=True)
    is_ledger_loaded = fields.Boolean('Ledger loaded', compute='_check_ledger_loaded')

    income_budget_line_ids = fields.One2many('income.mis.budget.line', 'mis_id', 'L4 CPT Cont. Regi')
    # Related aliases: same lines, separate field names so each notebook tab keeps its own tree
    # (Odoo fields_view_get last-wins if the same One2many is repeated with different trees).
    income_actual_cy_line_ids = fields.One2many(
        related='income_budget_line_ids', readonly=False, string='CPT Actual CY')
    income_actual_ly_line_ids = fields.One2many(
        related='income_budget_line_ids', readonly=False, string='CPT Actual LY')
    income_payment_cyp_line_ids = fields.One2many(
        related='income_budget_line_ids', readonly=False, string='CPT Payment CYP')
    income_budget_cy_line_ids = fields.One2many(
        related='income_budget_line_ids', readonly=False, string='L4 CPT Cont. Regi')
    income_dues_line_ids = fields.One2many(
        'income.mis.budget.line',
        string='Income Dues',
        compute='_compute_income_dues_line_ids',
        inverse='_inverse_income_dues_line_ids',
        readonly=False,
    )
    income_amc_line_ids = fields.One2many(
        'income.mis.budget.line',
        string='Income AMC Sch',
        compute='_compute_income_amc_line_ids',
        inverse='_inverse_income_amc_line_ids',
        readonly=False,
    )
    is_repeat_income = fields.Boolean('Repeat Lines (Income)')
    expense_budget_line_ids = fields.One2many('expense.mis.budget.line', 'mis_id', 'Expense Budget Line')
    expense_actual_cy_line_ids = fields.One2many(
        related='expense_budget_line_ids', readonly=False, string='Expense Actual CY')
    expense_actual_ly_line_ids = fields.One2many(
        related='expense_budget_line_ids', readonly=False, string='Expense Actual LY')
    expense_payment_cyp_line_ids = fields.One2many(
        related='expense_budget_line_ids', readonly=False, string='Expense Payment CYP')
    expense_budget_cy_line_ids = fields.One2many(
        related='expense_budget_line_ids', readonly=False, string='Expense Budget CY')
    expense_dues_line_ids = fields.One2many(
        'expense.mis.budget.line',
        string='Expense Dues',
        compute='_compute_expense_dues_line_ids',
        inverse='_inverse_expense_dues_line_ids',
        readonly=False,
    )
    expense_amc_line_ids = fields.One2many(
        'expense.mis.budget.line',
        string='Expense AMC Sch',
        compute='_compute_expense_amc_line_ids',
        inverse='_inverse_expense_amc_line_ids',
        readonly=False,
    )
    is_repeat_expense = fields.Boolean('Repeat Lines (Expense)')
    customer_line_ids = fields.One2many('budget.customer.line', 'mis_id', 'Customers')
    in_progress_line_ids = fields.One2many(
        'budget.in.progress.line', 'mis_id', 'In Progress',
        domain=['|', ('display_type', '=', 'line_section'), ('task_status', '=', 'In Progress')],
    )
    is_repeat_customer = fields.Boolean('Repeat Lines (Customer)')
    vendor_line_ids = fields.One2many('budget.vendor.line', 'mis_id', 'Vendors')
    is_repeat_vendor = fields.Boolean('Repeat Lines (Vendor)')

    forecast_line = fields.One2many('forecast.line.income', 'mis_id', 'Forecast Income')
    forecast_line_expense = fields.One2many('forecast.line.expense', 'mis_id', 'Forecast Expense')
    forecast_line_vendor = fields.One2many('forecast.line.vendor', 'mis_id', 'Forecast Vendor')
    forecast_line_customer = fields.One2many('forecast.line.customer', 'mis_id', 'Forecast Customer')
    allocation_line_ids = fields.One2many('forecast.line.allocation', 'mis_id', 'Forecast Allocations')
    forecast_mon_cy = fields.Selection(
        MONTHS,
        string='Start Month',
        help='Budget year begins on this month and runs 12 months '
             '(e.g. June → Jun…May). Default is last month. '
             'Change and use Feed Data / Orders again to rebuild amounts.',
        default=_default_budget_start_month,
    )
    show_complex_ui = fields.Boolean(
        string='Show Complex UI',
        default=False,
        help='Simple mode hides advanced tabs/buttons. Toggle Show Complex to reveal them.',
    )
    show_budget_sections = fields.Boolean(
        string='Show Sections',
        default=True,
        help='When enabled, section header rows are visible (clubbed totals).',
    )
    show_budget_detail_lines = fields.Boolean(
        string='Show Lines',
        default=True,
        help='When enabled, task lines are visible under each section. '
             'Collapse hides them; Hide Zero hides only zero-amount rows.',
    )
    budget_panel_focus = fields.Selection(
        [
            ('both', 'Show Both'),
            ('income', 'Income Full'),
            ('expense', 'Expense Full'),
        ],
        string='Budget Panel Focus',
        default='both',
        help='Focus Income or Expense table full window (hides the other).',
    )
    budget_ui_notebook_page = fields.Char(
        string='Last Budget Tab',
        help='Last notebook page name (e.g. budget_income). Restored after toolbar reloads.',
        default='budget_income',
    )
    budget_page_ui_state = fields.Text(
        string='Per-notebook toolbar state',
        default='{}',
        help='JSON: each notebook keeps its own fold / months / grouping / Hide Zero / panel.',
    )
    dues_month_label = fields.Char(
        string='Dues Month',
        compute='_compute_dues_month_label',
        help='Current calendar month label for the Dues tab (e.g. AUG).',
    )
    budget_keyword_search = fields.Char(
        string='Keyword',
        help='Client-side filter for the open Budget notebook tab (not stored as form dirty).',
    )
    budget_hide_past = fields.Boolean(
        string='Hide Zero',
        default=False,
        help='When set, hide Budget CY / AMC Sch task lines whose visible month '
             'columns are all zero. Cont. Amount and Total are ignored. '
             'Button label: Hide Zero.',
    )
    budget_text_size = fields.Selection(
        [
            ('5', '5 px'),
            ('6', '6 px'),
            ('7', '7 px'),
            ('8', '8 px'),
            ('9', '9 px'),
            ('10', '10 px'),
            ('11', '11 px'),
            ('12', '12 px'),
            ('13', '13 px'),
            ('14', '14 px'),
            ('15', '15 px'),
            ('16', '16 px'),
            ('17', '17 px'),
            ('18', '18 px'),
            ('19', '19 px'),
            ('20', '20 px'),
        ],
        string='Text Size',
        default='8',
        help='Font size for budget line tables (5–20 px). Saved per budget.',
    )
    budget_month_span = fields.Selection(
        [
            ('3', 'Show 3 Months'),
            ('6', 'Show 6 Months'),
            ('12', 'Show 12 Months'),
        ],
        string='Month Columns',
        default='3',
        help='How many month columns to show (3 / 6 / 12). '
             'Follows Period From / To (3 if ≤3 months, 6 if ≤6, else 12).',
    )
    budget_period_from = fields.Date(
        string='Period From',
        default=_default_budget_period_from,
        help='First day of the displayed month columns. Default = 1st of last month.',
    )
    budget_period_to = fields.Date(
        string='Period To',
        default=_default_budget_period_to,
        help='Last day of the displayed month columns. Default = last day of next month.',
    )
    budget_tree_col_widths = fields.Char(
        string='Budget tree column widths',
        help='JSON of column data-name → pixel width; saved when the user drags column edges.',
    )
    budget_line_group_by = fields.Selection(
        [
            ('task', 'Task Wise'),
            ('scope', 'Scope Wise'),
            ('status', 'Status Wise'),
            ('client', 'Client Wise'),
            ('project', 'Project Wise'),
            ('frequency', 'Frequency Wise'),
            ('assignee', 'Assigned To'),
            ('none', 'No Grouping'),
        ],
        string='Line Grouping',
        default='client',
        help='Club budget lines under section headers by this dimension.',
    )
    budget_fold = fields.Boolean(
        string='Expand / Collapse',
        default=False,
        help='When collapsed, only clubbed group headers are shown '
             '(Frequency, Scope, Client, …). Default is expanded so every task shows. '
             'Hide Zero is the only filter that drops zero-amount task rows.',
    )
    budget_ui_theme = fields.Selection(
        [('default', 'Default'), ('dark', 'Dark')],
        string='Budget UI Theme',
        default='default',
        help='Default or Dark appearance for this budget form.',
    )

    def action_set_budget_ui_theme(self, theme):
        """Persist Default/Dark without regrouping budget lines."""
        self.ensure_one()
        theme = 'dark' if theme == 'dark' else 'default'
        self.with_context(skip_income_freq_reorg=True).write({
            'budget_ui_theme': theme,
        })
        return theme

    def _auto_init(self):
        result = super()._auto_init()
        # Selection stored as varchar; ensure column exists even if upgrade was skipped.
        cr = self.env.cr
        if not table_exists(cr, self._table):
            return result
        if not column_exists(cr, self._table, 'budget_text_size'):
            create_column(cr, self._table, 'budget_text_size', 'varchar')
        if not column_exists(cr, self._table, 'budget_month_span'):
            create_column(cr, self._table, 'budget_month_span', 'varchar')
        if not column_exists(cr, self._table, 'budget_period_from'):
            create_column(cr, self._table, 'budget_period_from', 'date')
        if not column_exists(cr, self._table, 'budget_period_to'):
            create_column(cr, self._table, 'budget_period_to', 'date')
        if not column_exists(cr, self._table, 'budget_line_group_by'):
            create_column(cr, self._table, 'budget_line_group_by', 'varchar')
        if not column_exists(cr, self._table, 'budget_fold'):
            create_column(cr, self._table, 'budget_fold', 'boolean')
        if not column_exists(cr, self._table, 'budget_ui_theme'):
            create_column(cr, self._table, 'budget_ui_theme', 'varchar')
        if not column_exists(cr, self._table, 'budget_page_ui_state'):
            create_column(cr, self._table, 'budget_page_ui_state', 'text')
        return result

    forecast_mon_cyp = fields.Selection(MONTHS, 'Payment Month',
                                        default=_default_budget_start_month)
    forecast_view_mode = fields.Selection([
        ('detail', 'Default View'),
        ('summary', 'Fold Tables'),
        ('allocation', 'Unfold Allocations'),
    ], string='Forecast View', default='detail')
    forecast_view_selector_html = fields.Html('Forecast View Selector', compute='_compute_forecast_view_selector_html',
                                              sanitize=False)

    summary_actual_cy_ytd = fields.Float('Actual CY YTD', compute='_compute_summary_ytd')
    summary_actual_ly_ytd = fields.Float('Actual LY YTD', compute='_compute_summary_ytd')
    summary_payment_cyp_ytd = fields.Float('Payment CYP YTD', compute='_compute_summary_ytd')
    summary_budget_cy_ytd = fields.Float('Budget CY YTD', compute='_compute_summary_ytd')
    summary_budget_ly_ytd = fields.Float('Budget LY YTD', compute='_compute_summary_ytd')
    summary_html = fields.Html('Summary', compute='_compute_summary_html', sanitize=False)
    forecast_section_html = fields.Html('Forecast Section Summary', compute='_compute_forecast_section_html',
                                        sanitize=False)
    forecast_dashboard_html = fields.Html('Forecast Dashboard', compute='_compute_forecast_dashboard_html',
                                          sanitize=False)
    forecast_allocation_html = fields.Html('Forecast Allocation View', compute='_compute_forecast_allocation_html',
                                           sanitize=False)

    forecast_income_opening_total = fields.Float('Income Opening', compute='_compute_forecast_summary')
    forecast_income_cm_total = fields.Float('Income CM', compute='_compute_forecast_summary')
    forecast_income_nm_total = fields.Float('Income NM', compute='_compute_forecast_summary')
    forecast_income_pm_total = fields.Float('Income PM', compute='_compute_forecast_summary')
    forecast_income_net_bln_total = fields.Float('Income Net Due', compute='_compute_forecast_summary')
    forecast_income_allocated_total = fields.Float('Income Allocated', compute='_compute_forecast_summary')
    forecast_income_pending_total = fields.Float('Income Pending', compute='_compute_forecast_summary')
    forecast_expense_opening_total = fields.Float('Expense Opening', compute='_compute_forecast_summary')
    forecast_expense_cm_total = fields.Float('Expense CM', compute='_compute_forecast_summary')
    forecast_expense_nm_total = fields.Float('Expense NM', compute='_compute_forecast_summary')
    forecast_expense_pm_total = fields.Float('Expense PM', compute='_compute_forecast_summary')
    forecast_expense_net_bln_total = fields.Float('Expense Net Due', compute='_compute_forecast_summary')
    forecast_expense_allocated_total = fields.Float('Expense Allocated', compute='_compute_forecast_summary')
    forecast_expense_pending_total = fields.Float('Expense Pending', compute='_compute_forecast_summary')
    last_forecast_income_name = fields.Char(compute='_compute_forecast_defaults')
    last_forecast_income_line_name = fields.Char(compute='_compute_forecast_defaults')
    last_forecast_income_account_id = fields.Many2one('account.account', compute='_compute_forecast_defaults')
    last_forecast_income_partner_id = fields.Many2one('res.partner', compute='_compute_forecast_defaults')
    last_forecast_expense_name = fields.Char(compute='_compute_forecast_defaults')
    last_forecast_expense_line_name = fields.Char(compute='_compute_forecast_defaults')
    last_forecast_expense_account_id = fields.Many2one('account.account', compute='_compute_forecast_defaults')
    last_forecast_expense_partner_id = fields.Many2one('res.partner', compute='_compute_forecast_defaults')

    def _budget_start_month_key(self):
        self.ensure_one()
        if self.budget_period_from:
            return MONTH_KEYS[self.budget_period_from.month - 1]
        return self.forecast_mon_cy or _default_budget_start_month(self)

    def _budget_month_order(self):
        """12 month keys starting from Start Month (e.g. jun…may)."""
        self.ensure_one()
        start = self._budget_start_month_key()
        idx = MONTH_KEYS.index(start) if start in MONTH_KEYS else 0
        return MONTH_KEYS[idx:] + MONTH_KEYS[:idx]

    def _budget_visible_month_order(self):
        """Month keys for UI tables — respects 3/6/12 month span toggle."""
        self.ensure_one()
        order = self._budget_month_order()
        try:
            span = int(self.budget_month_span or 12)
        except (TypeError, ValueError):
            span = 12
        if span in (3, 6):
            return order[:span]
        return order

    def _fiscal_period_bounds(self, today=None):
        """Return (cy_start, cy_end, ly_start, ly_end) for Start Month fiscal year."""
        self.ensure_one()
        today = today or fields.Date.context_today(self)
        start_key = self._budget_start_month_key()
        start_month = MONTH_KEYS.index(start_key) + 1
        if today.month >= start_month:
            cy_start_year = today.year
        else:
            cy_start_year = today.year - 1
        from datetime import date as _date, timedelta
        cy_start = _date(cy_start_year, start_month, 1)
        cy_end = _date(cy_start_year + 1, start_month, 1) - timedelta(days=1)
        ly_start = _date(cy_start_year - 1, start_month, 1)
        ly_end = cy_start - timedelta(days=1)
        return cy_start, cy_end, ly_start, ly_end

    def _fiscal_ytd_month_keys(self, today=None):
        """Months from Start Month through today within the current fiscal year."""
        self.ensure_one()
        today = today or fields.Date.context_today(self)
        cy_start, cy_end, _ly_start, _ly_end = self._fiscal_period_bounds(today=today)
        order = self._budget_month_order()
        if today < cy_start:
            return []
        end_date = today if today <= cy_end else cy_end
        # Count months from cy_start through end_date (inclusive)
        months_count = (end_date.year - cy_start.year) * 12 + (end_date.month - cy_start.month) + 1
        months_count = max(0, min(12, months_count))
        return order[:months_count]

    @api.depends('forecast_view_mode')
    def _compute_forecast_view_selector_html(self):
        options = [
            ('detail', 'Default View'),
            ('summary', 'Fold Tables'),
            ('allocation', 'Unfold Allocations'),
        ]
        for rec in self:
            option_html = []
            for value, label in options:
                selected = ' selected="selected"' if rec.forecast_view_mode == value else ''
                option_html.append('<option value="%s"%s>%s</option>' % (
                    html_escape(value),
                    selected,
                    html_escape(label),
                ))
            rec.forecast_view_selector_html = """
                <div class="cpa_forecast_selector_wrap">
                    <label class="cpa_forecast_selector_label">Forecast View</label>
                    <select class="cpa_forecast_view_select" data-record-id="%s">
                        %s
                    </select>
                </div>
            """ % (rec.id or 0, ''.join(option_html))

    @api.model
    def create(self, vals):
        pending_income = set()
        pending_expense = set()
        self = self.with_context(
            cpa_pending_income_section=pending_income,
            cpa_pending_expense_section=pending_expense,
        )
        vals = self._normalize_budget_line_o2m_vals(vals)
        res = super(MisBudget, self).create(vals)
        res._seed_default_lines()
        self._flush_pending_section_refreshes(pending_income, pending_expense)
        return res

    def write(self, vals):
        # Batch section rollups once after all o2m line writes (was N refreshes).
        pending_income = self.env.context.get('cpa_pending_income_section')
        pending_expense = self.env.context.get('cpa_pending_expense_section')
        own_batch = pending_income is None
        if own_batch:
            pending_income = set()
            pending_expense = set()
            self = self.with_context(
                cpa_pending_income_section=pending_income,
                cpa_pending_expense_section=pending_expense,
            )
        vals = self._normalize_budget_line_o2m_vals(vals)
        # Change Assigned To / Change Status save the form first. Drop stale
        # In Progress o2m ids so Missing Record cannot block the wizard.
        if self.env.context.get('cpa_drop_in_progress_o2m'):
            vals.pop('in_progress_line_ids', None)
        result = super(MisBudget, self).write(vals)
        if own_batch:
            self._flush_pending_section_refreshes(pending_income, pending_expense)
            # Re-club ONLY when grouping changed or an explicit button asked for it.
            # Autosave (click Task Name → open task) used to unlink leftover
            # section rows → Missing Record income.mis.budget.line(id,).
            group_changed = 'budget_line_group_by' in vals
            force_reorg = self.env.context.get('cpa_force_income_reorg')
            if (
                not self.env.context.get('skip_income_freq_reorg')
                and (group_changed or force_reorg)
            ):
                for rec in self:
                    mode = rec.budget_line_group_by or 'task'
                    if mode in ('task', 'frequency'):
                        rec._reorganize_income_lines_by_inv_frequency()
                    elif mode in ('scope', 'status', 'client', 'project'):
                        rec.with_context(
                            skip_income_freq_reorg=True,
                        )._reorganize_budget_lines_by_group()
        return result

    @api.model
    def _normalize_budget_line_o2m_vals(self, vals):
        """Keep newly added section/lines when saving Budget form.

        Budget CY / Actual / Payment tabs use *related* One2many aliases of the
        same income/expense lines. On Save the web client can send REPLACE (6)
        / CLEAR (5) on one alias without the virtual CREATE (0) rows from the
        active tab — wiping "Add a section" rows. Collapse aliases onto the
        real fields and drop destructive REPLACE/CLEAR when CREATE is present.
        """
        if not vals:
            return vals
        vals = dict(vals)
        groups = (
            (
                'income_budget_line_ids',
                (
                    'income_actual_cy_line_ids',
                    'income_actual_ly_line_ids',
                    'income_payment_cyp_line_ids',
                    'income_budget_cy_line_ids',
                    'income_dues_line_ids',
                    'income_amc_line_ids',
                ),
            ),
            (
                'expense_budget_line_ids',
                (
                    'expense_actual_cy_line_ids',
                    'expense_actual_ly_line_ids',
                    'expense_payment_cyp_line_ids',
                    'expense_budget_cy_line_ids',
                    'expense_dues_line_ids',
                    'expense_amc_line_ids',
                ),
            ),
        )
        for real_fname, aliases in groups:
            present = [f for f in ((real_fname,) + aliases) if f in vals]
            if not present:
                continue
            creates, updates, deletes, others = [], [], [], []
            seen_update_ids = set()
            for fname in present:
                for cmd in (vals.pop(fname) or []):
                    if not isinstance(cmd, (list, tuple)) or not cmd:
                        continue
                    op = cmd[0]
                    if op == 0:
                        creates.append(self._ensure_section_display_type_cmd(cmd))
                    elif op == 1:
                        row_id = cmd[1]
                        if row_id in seen_update_ids:
                            continue
                        seen_update_ids.add(row_id)
                        updates.append(cmd)
                    elif op in (2, 3):
                        deletes.append(cmd)
                    elif op == 4:
                        others.append(cmd)
                    # Drop 5 (CLEAR) and 6 (REPLACE): they wipe sibling creates.
            vals[real_fname] = creates + updates + deletes + others
        for fname, model_name in (
            ('in_progress_line_ids', 'budget.in.progress.line'),
            ('customer_line_ids', 'budget.customer.line'),
        ):
            if fname in vals:
                vals[fname] = self._drop_missing_o2m_commands(model_name, vals.get(fname))
        return vals

    @api.model
    def _drop_missing_o2m_commands(self, model_name, commands):
        """Skip UPDATE/DELETE/LINK of rows the form still holds after a rebuild unlink."""
        if not commands:
            return commands
        ids = [
            cmd[1]
            for cmd in commands
            if isinstance(cmd, (list, tuple)) and len(cmd) >= 2 and cmd[0] in (1, 2, 3, 4) and cmd[1]
        ]
        existing = set(self.env[model_name].browse(ids).exists().ids) if ids else set()
        cleaned = []
        for cmd in commands:
            if isinstance(cmd, (list, tuple)) and len(cmd) >= 2 and cmd[0] in (1, 2, 3, 4):
                if cmd[1] and cmd[1] not in existing:
                    continue
            cleaned.append(cmd)
        return cleaned

    @api.model
    def _ensure_section_display_type_cmd(self, cmd):
        """Guarantee CREATE commands for sections keep display_type=line_section."""
        if not isinstance(cmd, (list, tuple)) or len(cmd) < 3 or cmd[0] != 0:
            return cmd
        data = dict(cmd[2] or {})
        if not data.get('display_type') and self.env.context.get('default_display_type'):
            data['display_type'] = self.env.context.get('default_display_type')
        # Heuristic: control "Add a section" always sets default_display_type;
        # if still missing but name set and no ledger, treat as section.
        if not data.get('display_type'):
            has_ledger = data.get('actual_cy_account')
            if (data.get('name') or data.get('line_name')) and not has_ledger:
                # Only force when explicitly marked via empty account + section UX
                pass
        return (0, cmd[1], data)

    def _flush_pending_section_refreshes(self, pending_income, pending_expense):
        if pending_income:
            for mis in self.env['mis.budget'].browse(list(pending_income)):
                mis.income_budget_line_ids._refresh_section_lines()
        if pending_expense:
            for mis in self.env['mis.budget'].browse(list(pending_expense)):
                mis.expense_budget_line_ids._refresh_section_lines()

    def _section_name_key(self, name):
        return (name or '').strip().lower()

    def _ensure_default_gt_sections(self):
        """Add missing GT default sections; never duplicates by name. Safe to re-run."""
        Income = self.env['income.mis.budget.line'].with_context(skip_section_refresh=True)
        Expense = self.env['expense.mis.budget.line'].with_context(skip_section_refresh=True)
        for rec in self:
            existing_income = {
                self._section_name_key(line.name or line.line_name)
                for line in rec.income_budget_line_ids
                if line.display_type == 'line_section'
            }
            seq = min(rec.income_budget_line_ids.mapped('sequence') or [100]) - 10
            if seq >= 10:
                seq = 10
            elif seq < 1:
                seq = 1
            for name in DEFAULT_INCOME_SECTIONS:
                if self._section_name_key(name) in existing_income:
                    continue
                Income.create({
                    'mis_id': rec.id,
                    'sequence': seq,
                    'display_type': 'line_section',
                    'name': name,
                    'line_name': name,
                })
                existing_income.add(self._section_name_key(name))
                seq += 1

            existing_expense = {
                self._section_name_key(line.name or line.line_name)
                for line in rec.expense_budget_line_ids
                if line.display_type == 'line_section'
            }
            seq = min(rec.expense_budget_line_ids.mapped('sequence') or [100]) - 10
            if seq >= 10:
                seq = 10
            elif seq < 1:
                seq = 1
            for name in DEFAULT_EXPENSE_SECTIONS:
                if self._section_name_key(name) in existing_expense:
                    continue
                Expense.create({
                    'mis_id': rec.id,
                    'sequence': seq,
                    'display_type': 'line_section',
                    'name': name,
                    'line_name': name,
                })
                existing_expense.add(self._section_name_key(name))
                seq += 1

    def action_load_default_gt_sections(self):
        """Open section picker popup (mark & load)."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Sections'),
            'res_model': 'mis.budget.section.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_mis_id': self.id,
                'dialog_size': 'medium',
            },
        }

    def action_toggle_budget_lines_view(self):
        """Single toggle: clubbed sections ↔ expanded detail lines (open notebook only)."""
        for rec in self:
            page = rec._budget_open_page()
            st = rec._budget_page_ui_get(page)
            st['show_lines'] = not st['show_lines']
            st['fold'] = not st['show_lines']
            rec._budget_page_ui_put(page, st)
            rec._budget_apply_page_ui_to_header(page)
        # No form reload — Fold/Unfold is applied in the browser on the table only.
        return False

    def action_toggle_budget_fold(self):
        """Expand/Collapse clubbed group rows (Frequency, Client, …) on the open notebook."""
        for rec in self:
            page = rec._budget_open_page()
            st = rec._budget_page_ui_get(page)
            st['fold'] = not st['fold']
            st['show_lines'] = not st['fold']
            rec._budget_page_ui_put(page, st)
            rec._budget_apply_page_ui_to_header(page)
        return False

    def action_toggle_budget_month_span(self):
        """Cycle Budget CY month columns: 3 → 6 → 12 → 3."""
        cycle = {'3': '6', '6': '12', '12': '3'}
        span = '3'
        for rec in self[:1]:
            cur = (rec.budget_month_span or '3').strip()
            span = cycle.get(cur, '3')
        return self._action_set_budget_month_span(span)

    def action_budget_month_span_3(self):
        return self._action_set_budget_month_span('3')

    def action_budget_month_span_6(self):
        return self._action_set_budget_month_span('6')

    def action_budget_month_span_12(self):
        return self._action_set_budget_month_span('12')

    def action_reset_budget_period(self):
        """Legacy RPC; Period now follows Edit + Period From/To (no Reset button)."""
        return False

    def _budget_span_from_period(self):
        self.ensure_one()
        start, end = self.budget_period_from, self.budget_period_to
        if not start or not end:
            return (self.budget_month_span or '3').strip() or '3'
        if end < start:
            start, end = end, start
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        if months <= 3:
            return '3'
        if months <= 6:
            return '6'
        return '12'

    def _action_set_budget_month_span(self, span):
        """Set 3 / 6 / 12 month columns and matching Period From / To."""
        span = str(span or '3')
        if span not in ('3', '6', '12'):
            span = '3'
        for rec in self:
            start, end = _budget_period_dates_for_span(rec, span)
            st = rec._budget_page_ui_get('budget_income')
            st['month_span'] = span
            rec._budget_page_ui_put('budget_income', st)
            rec.with_context(skip_income_freq_reorg=True).write({
                'budget_month_span': span,
                'budget_period_from': start,
                'budget_period_to': end,
            })
        return False

    @api.onchange('budget_period_from', 'budget_period_to')
    def _onchange_budget_period(self):
        for rec in self:
            if rec.budget_period_from and rec.budget_period_to:
                if rec.budget_period_from > rec.budget_period_to:
                    rec.budget_period_from, rec.budget_period_to = (
                        rec.budget_period_to, rec.budget_period_from,
                    )
                rec.budget_month_span = rec._budget_span_from_period()

    def action_budget_group_task(self):
        return self._action_set_budget_group_by('task')

    def action_budget_group_scope(self):
        return self._action_set_budget_group_by('scope')

    def action_budget_group_status(self):
        return self._action_set_budget_group_by('status')

    def action_budget_group_client(self):
        return self._action_set_budget_group_by('client')

    def action_budget_group_project(self):
        return self._action_set_budget_group_by('project')

    def action_budget_group_frequency(self):
        return self._action_set_budget_group_by('frequency')

    def action_budget_group_assignee(self):
        return self._action_set_budget_group_by('assignee')

    def action_budget_ungroup(self):
        """Hide current grouping — flat task list, no clubbed sections."""
        return self._action_set_budget_group_by('none')

    def _budget_normalize_page(self, page):
        page = (page or '').strip()
        if page in ('budget_cy', 'cy', 'income'):
            return 'budget_income'
        if page in ('expense', 'expenses', 'budget_expenses'):
            return 'budget_expense'
        if page == 'customers':
            return 'budget_income'
        if page in ('in_progress', 'inprogress'):
            return 'budget_in_progress'
        if page in ('dues', 'budget_dues'):
            return 'budget_dues'
        if page in ('amc', 'amc_sch', 'budget_amc'):
            return 'budget_amc'
        return page

    _BUDGET_SHARE_GROUP_PAGES = (
        'budget_income',
        'budget_expense',
    )

    def _budget_toolbar_ui_page(self, page=None):
        """Income + Expenses share one toolbar UI state blob."""
        self.ensure_one()
        page = self._budget_normalize_page(page or self.budget_ui_notebook_page) or 'budget_income'
        if page in self._BUDGET_SHARE_GROUP_PAGES or page == 'budget_cy':
            return 'budget_income'
        return page

    def _budget_page_ui_defaults(self):
        self.ensure_one()
        return {
            'fold': bool(self.budget_fold),
            'month_span': (self.budget_month_span or '3').strip() or '3',
            'group_by': (self.budget_line_group_by or 'frequency'),
            'hide_zero': bool(self.budget_hide_past),
            'panel_focus': (self.budget_panel_focus or 'both'),
            'show_lines': True if self.show_budget_detail_lines is None else bool(self.show_budget_detail_lines),
        }

    def _budget_page_ui_all(self):
        self.ensure_one()
        raw = self.budget_page_ui_state or '{}'
        try:
            data = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        if 'budget_cy' in data and 'budget_income' not in data:
            data['budget_income'] = data.pop('budget_cy')
        return data

    def _budget_page_ui_get(self, page):
        self.ensure_one()
        page = self._budget_toolbar_ui_page(page)
        blob = self._budget_page_ui_all()
        st = dict(self._budget_page_ui_defaults())
        saved = blob.get(page) if isinstance(blob.get(page), dict) else {}
        st.update(saved or {})
        if st.get('month_span') not in ('3', '6', '12'):
            st['month_span'] = '3'
        if not st.get('group_by'):
            st['group_by'] = 'frequency'
        if st.get('panel_focus') not in ('income', 'expense', 'both'):
            st['panel_focus'] = 'both'
        st['fold'] = bool(st.get('fold'))
        st['hide_zero'] = bool(st.get('hide_zero'))
        st['show_lines'] = True if st.get('show_lines') is None else bool(st.get('show_lines'))
        return st

    def _budget_page_ui_put(self, page, st):
        self.ensure_one()
        page = self._budget_toolbar_ui_page(page)
        blob = self._budget_page_ui_all()
        payload = {
            'fold': bool(st.get('fold')),
            'month_span': (st.get('month_span') or '3'),
            'group_by': st.get('group_by') or 'frequency',
            'hide_zero': bool(st.get('hide_zero')),
            'panel_focus': st.get('panel_focus') or 'both',
            'show_lines': bool(st.get('show_lines')),
        }
        blob[page] = payload
        if page == 'budget_income':
            blob['budget_expense'] = dict(payload)
        self.with_context(skip_income_freq_reorg=True).write({
            'budget_page_ui_state': json.dumps(blob),
        })

    def _budget_apply_page_ui_to_header(self, page):
        """Header button attrs follow the OPEN notebook's last state."""
        self.ensure_one()
        open_page = self._budget_normalize_page(page) or 'budget_income'
        st = self._budget_page_ui_get(open_page)
        self.with_context(skip_income_freq_reorg=True).write({
            'budget_fold': st['fold'],
            'show_budget_detail_lines': st['show_lines'],
            'show_budget_sections': True,
            'budget_month_span': st['month_span'],
            'budget_line_group_by': st['group_by'],
            'budget_hide_past': st['hide_zero'],
            'budget_panel_focus': 'both',
            'budget_ui_notebook_page': open_page,
        })

    def action_open_budget_notebook_page(self, page):
        """JS tab switch: persist open page; rebuild side-tab data when needed."""
        self.ensure_one()
        page = self._budget_normalize_page(page) or 'budget_income'
        self.with_context(skip_income_freq_reorg=True).write({
            'budget_ui_notebook_page': page,
        })
        if page == 'budget_in_progress':
            self._rebuild_in_progress_notebook_lines()
        return True

    def _compute_dues_month_label(self):
        label = MONTH_KEYS[fields.Date.context_today(self).month - 1].upper()
        for rec in self:
            rec.dues_month_label = label

    def _dues_visible_lines(self, lines):
        """Current-month data rows clubbed under customer (Dues-only) sections."""
        from collections import defaultdict

        if not lines:
            return lines
        month_key = MONTH_KEYS[fields.Date.context_today(self).month - 1]
        fname = 'budget_cy_%s' % month_key
        clubs = {
            (s.name or s.line_name or '').strip(): s
            for s in lines.filtered(lambda l: getattr(l, 'is_dues_club_section', False))
        }
        groups = defaultdict(list)
        for line in lines.filtered(lambda l: not l.display_type):
            amount = (getattr(line, fname, 0.0) or 0.0) if fname in line._fields else 0.0
            if abs(amount) <= 0.0001:
                continue
            label = self._budget_line_group_label(line, 'client') or _('Without Client')
            groups[label].append(line)
        result = lines.browse()
        for label in sorted(groups, key=lambda x: (x or '').lower()):
            section = clubs.get(label)
            if section:
                result |= section
            for line in sorted(groups[label], key=self._income_task_number_sort_key):
                result |= line
        return result

    def _ensure_dues_client_sections(self):
        """Create/drop Dues-only client section rows without changing Budget CY grouping."""
        month_key = MONTH_KEYS[fields.Date.context_today(self).month - 1]
        fname = 'budget_cy_%s' % month_key
        for rec in self:
            rec._ensure_dues_client_sections_for(
                rec.income_budget_line_ids, 'income.mis.budget.line', fname)
            rec._ensure_dues_client_sections_for(
                rec.expense_budget_line_ids, 'expense.mis.budget.line', fname)
            rec.invalidate_cache([
                'income_budget_line_ids',
                'expense_budget_line_ids',
                'income_dues_line_ids',
                'expense_dues_line_ids',
            ])

    def _ensure_dues_client_sections_for(self, lines, model_name, fname):
        self.ensure_one()
        Line = self.env[model_name]
        wanted = set()
        for line in lines.filtered(lambda l: not l.display_type):
            amount = (getattr(line, fname, 0.0) or 0.0) if fname in line._fields else 0.0
            if abs(amount) > 0.0001:
                wanted.add(
                    self._budget_line_group_label(line, 'client') or _('Without Client')
                )
        clubs = lines.filtered(lambda l: getattr(l, 'is_dues_club_section', False))
        have = {}
        extras = Line.browse()
        for club in clubs:
            key = (club.name or club.line_name or '').strip()
            if not key or key in have or key not in wanted:
                extras |= club
                continue
            have[key] = club
        if extras:
            extras.with_context(
                skip_income_freq_reorg=True,
                skip_section_refresh=True,
            ).unlink()
        seq = 90010
        ctx = {
            'skip_income_freq_reorg': True,
            'skip_section_refresh': True,
        }
        for label in sorted(wanted, key=lambda x: (x or '').lower()):
            if label in have:
                continue
            Line.with_context(**ctx).create({
                'mis_id': self.id,
                'sequence': seq,
                'display_type': 'line_section',
                'is_dues_club_section': True,
                'name': label,
                'line_name': label,
                'partner_id': False,
                'task_id': False,
            })
            seq += 10

    @api.depends(
        'income_budget_line_ids',
        'income_budget_line_ids.display_type',
        'income_budget_line_ids.budget_cy_jan',
        'income_budget_line_ids.budget_cy_feb',
        'income_budget_line_ids.budget_cy_mar',
        'income_budget_line_ids.budget_cy_apr',
        'income_budget_line_ids.budget_cy_may',
        'income_budget_line_ids.budget_cy_jun',
        'income_budget_line_ids.budget_cy_jul',
        'income_budget_line_ids.budget_cy_aug',
        'income_budget_line_ids.budget_cy_sep',
        'income_budget_line_ids.budget_cy_oct',
        'income_budget_line_ids.budget_cy_nov',
        'income_budget_line_ids.budget_cy_dec',
    )
    def _compute_income_dues_line_ids(self):
        for rec in self:
            rec.income_dues_line_ids = rec._dues_visible_lines(rec.income_budget_line_ids)

    def _inverse_income_dues_line_ids(self):
        return

    @api.depends(
        'expense_budget_line_ids',
        'expense_budget_line_ids.display_type',
        'expense_budget_line_ids.budget_cy_jan',
        'expense_budget_line_ids.budget_cy_feb',
        'expense_budget_line_ids.budget_cy_mar',
        'expense_budget_line_ids.budget_cy_apr',
        'expense_budget_line_ids.budget_cy_may',
        'expense_budget_line_ids.budget_cy_jun',
        'expense_budget_line_ids.budget_cy_jul',
        'expense_budget_line_ids.budget_cy_aug',
        'expense_budget_line_ids.budget_cy_sep',
        'expense_budget_line_ids.budget_cy_oct',
        'expense_budget_line_ids.budget_cy_nov',
        'expense_budget_line_ids.budget_cy_dec',
    )
    def _compute_expense_dues_line_ids(self):
        for rec in self:
            rec.expense_dues_line_ids = rec._dues_visible_lines(rec.expense_budget_line_ids)

    def _inverse_expense_dues_line_ids(self):
        return

    def action_ensure_dues_client_group(self):
        """Legacy RPC from old Dues JS. Grouping is independent now — do not regroup Budget CY."""
        return False

    def _line_is_amc_now(self, line):
        """Live AMC check (do not rely on stale stored is_amc_scope)."""
        if not line or getattr(line, 'is_dues_club_section', False):
            return False
        if line.display_type == 'line_section':
            return line._budget_text_is_amc(line.name or line.section_name)
        if line.display_type:
            return False
        return line._budget_task_is_amc_scope(line.task_id)

    def _amc_visible_lines(self, lines):
        """AMC Sch: all AMC-scope task rows, any status; keep grouping parents."""
        if not lines:
            return lines
        ordered = lines.sorted(lambda l: (l.sequence or 0, l.id or 0))
        result = lines.browse()
        section = lines.browse()
        members = []

        def flush():
            nonlocal result, section, members
            if not members:
                return
            if section:
                result |= section
            for member in members:
                result |= member

        for line in ordered:
            if getattr(line, 'is_dues_club_section', False):
                continue
            if line.display_type == 'line_section':
                flush()
                section = line
                members = []
                continue
            if line.display_type:
                continue
            if self._line_is_amc_now(line):
                members.append(line)
        flush()
        return result

    def _search_amc_scope_tasks(self):
        """Active L3 tasks whose Scope is AMC-related (any status)."""
        Task = self.env['project.task']
        domain = [('active', '=', True)]
        if 'company_id' in Task._fields:
            domain.append(('company_id', 'in', [False, self.env.company.id]))
        clauses = []
        if 'erp_amc_has_scope' in Task._fields:
            clauses.append(('erp_amc_has_scope', '=', True))
        if 'contract_scope_id' in Task._fields:
            clauses.append(('contract_scope_id.name', 'ilike', 'amc'))
        if not clauses:
            return Task.browse()
        if len(clauses) > 1:
            domain = domain + ['|'] + clauses
        else:
            domain = domain + clauses
        return Task.search(domain)

    def _ensure_amc_income_lines(self):
        """Put missing AMC-scope tasks onto Income so AMC Sch can list them."""
        tasks = self._search_amc_scope_tasks()
        if not tasks:
            return
        for rec in self:
            have = rec.income_budget_line_ids.filtered(
                lambda l: not l.display_type and l.task_id
            ).mapped('task_id')
            missing = tasks - have
            if not missing:
                continue
            ctx = {
                'skip_income_freq_reorg': True,
                'skip_section_refresh': True,
                'skip_budget_income_sync': True,
                'skip_income_partner_inherit': True,
                'cpa_skip_amc_ensure': True,
            }
            Line = self.env['income.mis.budget.line']
            seq = max(rec.income_budget_line_ids.mapped('sequence') or [0])
            ledger = False
            ensure_ledger = getattr(rec, '_erp_ensure_budget_ledger', False)
            if ensure_ledger:
                try:
                    ledger = rec._erp_ensure_budget_ledger('Budgeted Income', 'income')
                except Exception:
                    ledger = False
            for task in missing.sorted(lambda t: (t.name or '', t.id)):
                seq += 10
                partner = task.partner_id if 'partner_id' in task._fields else False
                vals = {
                    'mis_id': rec.id,
                    'sequence': seq,
                    'task_id': task.id,
                    'name': task.name,
                    'line_name': task.name,
                    'partner_id': partner.id if partner else False,
                }
                if ledger:
                    vals['actual_cy_account'] = ledger.id
                place = getattr(rec, '_erp_budget_cy_vals_from_task', False)
                if place:
                    try:
                        vals.update(place(task) or {})
                    except Exception:
                        _logger.exception(
                            'AMC Sch: month spread failed for task %s', task.id)
                cont = getattr(rec, '_erp_cont_amount_from_task', False)
                if cont:
                    try:
                        vals['task_contract_amount'] = cont(task) or 0.0
                    except Exception:
                        pass
                try:
                    Line.with_context(**ctx).create(vals)
                except Exception:
                    _logger.exception(
                        'AMC Sch: could not add task %s to budget %s',
                        task.id, rec.id,
                    )
            rec.invalidate_cache([
                'income_budget_line_ids',
                'income_amc_line_ids',
                'income_budget_cy_line_ids',
            ])

    @api.depends(
        'income_budget_line_ids',
        'income_budget_line_ids.is_amc_scope',
        'income_budget_line_ids.display_type',
        'income_budget_line_ids.task_id',
        'income_budget_line_ids.sequence',
        'income_budget_line_ids.name',
    )
    def _compute_income_amc_line_ids(self):
        for rec in self:
            rec.income_amc_line_ids = rec._amc_visible_lines(rec.income_budget_line_ids)

    def _inverse_income_amc_line_ids(self):
        """Month edits on AMC Sch write the same income.mis.budget.line rows."""
        return

    @api.depends(
        'expense_budget_line_ids',
        'expense_budget_line_ids.is_amc_scope',
        'expense_budget_line_ids.display_type',
        'expense_budget_line_ids.task_id',
        'expense_budget_line_ids.sequence',
        'expense_budget_line_ids.name',
    )
    def _compute_expense_amc_line_ids(self):
        for rec in self:
            rec.expense_amc_line_ids = rec._amc_visible_lines(rec.expense_budget_line_ids)

    def _inverse_expense_amc_line_ids(self):
        """Month edits on AMC Sch write the same expense.mis.budget.line rows."""
        return

    def _budget_open_page(self):
        """Active notebook page (Income, Expenses, In Progress, …)."""
        self.ensure_one()
        return self._budget_normalize_page(self.budget_ui_notebook_page) or 'budget_income'

    def _apply_toolbar_to_open_page(self):
        """Apply grouping only to the open notebook. Do not touch closed tabs."""
        self.ensure_one()
        page = self._budget_open_page()
        st = self._budget_page_ui_get(page)
        st['group_by'] = self.budget_line_group_by or st.get('group_by') or 'frequency'
        self._budget_page_ui_put(page, st)
        if page in self._BUDGET_SHARE_GROUP_PAGES:
            self.with_context(skip_income_freq_reorg=True)._reorganize_budget_lines_by_group()
        elif page == 'budget_in_progress':
            self._rebuild_in_progress_notebook_lines()
        return page

    def _rebuild_notebook_side_tabs(self):
        """Keep In Progress in sync when that tab is open."""
        page = self._budget_open_page()
        if page == 'budget_in_progress':
            self._rebuild_in_progress_notebook_lines()

    def _action_set_budget_group_by(self, mode):
        mode = mode if mode in (
            'task', 'scope', 'status', 'client', 'project', 'frequency', 'assignee', 'none',
        ) else 'task'
        page = 'budget_income'
        for rec in self:
            page = rec._budget_open_page()
            st = rec._budget_page_ui_get(page)
            st['group_by'] = mode
            rec._budget_page_ui_put(page, st)
            rec._budget_apply_page_ui_to_header(page)
            rec._apply_toolbar_to_open_page()
        # Full form replace: regroup unlinks section rows; in-place reload
        # still holds those ids → Missing Record income.mis.budget.line(id,).
        return self.with_context(
            cpa_budget_keep_notebook=1,
            cpa_budget_force_open_page=page,
        )._action_reload_budget_form(force_full=True)

    def _budget_all_scope_labels(self):
        """All Task-form Scope options (erp.service.contract.scope)."""
        if 'erp.service.contract.scope' not in self.env:
            return []
        labels = []
        for scope in self.env['erp.service.contract.scope'].search([]):
            label = (scope.display_name or scope.name or '').strip()
            if label:
                labels.append(label)
        return labels

    # Task form Status dropdown (erp_service_project_task_stages) — always show these
    _BUDGET_STATUS_SECTIONS = (
        'Undefined',
        'To Do',
        'In Progress',
        'Done',
        'Hold',
        'Follow Up',
        'Cancelled',
    )
    _BUDGET_STATUS_ALIASES = {
        'undefined': 'Undefined',
        'to do': 'To Do',
        'todo': 'To Do',
        'to-do': 'To Do',
        'in progress': 'In Progress',
        'inprogress': 'In Progress',
        'done': 'Done',
        'completed': 'Done',
        'complete': 'Done',
        'finished': 'Done',
        'closed': 'Done',
        'hold': 'Hold',
        'on hold': 'Hold',
        'follow up': 'Follow Up',
        'follow-up': 'Follow Up',
        'followup': 'Follow Up',
        'cancelled': 'Cancelled',
        'canceled': 'Cancelled',
        'cancel': 'Cancelled',
    }

    def _budget_normalize_status_label(self, raw_name):
        """Map task.stage_id.name → canonical Status Wise section label."""
        name = (raw_name or '').strip()
        if not name:
            return 'Undefined'
        key = ' '.join(name.lower().split())
        return self._BUDGET_STATUS_ALIASES.get(key) or name

    def _budget_task_status_label(self, task):
        """Same label as L3 Task form Status."""
        if not task:
            return ''
        if 'erp_task_status' in task._fields and task.erp_task_status:
            return {
                'todo': 'To Do',
                'in_progress': 'In Progress',
                'done': 'Done',
                'hold': 'Hold',
                'follow_up': 'Follow Up',
                'cancelled': 'Cancelled',
                'undefined': 'Undefined',
                'other': 'Other',
            }.get(task.erp_task_status) or (task.erp_task_status or '')
        if task.stage_id:
            return self._budget_normalize_status_label(task.stage_id.name)
        return ''

    def _budget_task_is_in_progress(self, task):
        """True only when L3 Task form Status is In Progress."""
        return self._budget_task_status_label(task) == 'In Progress'

    def _budget_line_group_label(self, line, mode):
        """Section label for a data line under the chosen grouping."""
        task = line.task_id
        if mode == 'scope':
            scope = False
            if task:
                if 'contract_scope_id' in task._fields and task.contract_scope_id:
                    scope = task.contract_scope_id
                elif 'scope_id' in task._fields and task.scope_id:
                    scope = task.scope_id
            if scope:
                return (scope.display_name or scope.name or '').strip() or _('Without Scope')
            return _('Without Scope')
        if mode == 'status':
            # Same label as L3 Task form Status (erp_task_status, else stage)
            label = self._budget_task_status_label(task)
            return label or 'Undefined'
        if mode == 'client':
            partner = line.partner_id
            if partner:
                return (getattr(line, 'partner_display', None) or partner.display_name or partner.name or '').strip()
            if task and task.partner_id:
                return (task.partner_id.display_name or task.partner_id.name or '').strip()
            return _('Without Client')
        if mode == 'project':
            if task and task.project_id:
                return (task.project_id.display_name or task.project_id.name or '').strip() or _('Without Project')
            return _('Without Project')
        if mode == 'frequency':
            return (
                line._resolve_task_inv_frequency_label() or ''
            ).strip() or _('Without Frequency')
        if mode == 'assignee':
            user = task.user_id if task else False
            if user:
                return (user.name or user.display_name or '').strip() or _('Unassigned')
            return _('Unassigned')
        # task wise — keep frequency sections (legacy)
        return (
            line._resolve_task_inv_frequency_label() or ''
        ).strip() or _('Without Frequency')

    def _budget_reorg_sections(self, lines):
        """Budget CY grouping sections (exclude Dues-only client headers)."""
        return lines.filtered(
            lambda l: l.display_type == 'line_section'
            and not getattr(l, 'is_dues_club_section', False)
        )

    def _reorganize_budget_lines_by_group(self):
        """Club Income (and Expense when possible) under budget_line_group_by sections."""
        from collections import defaultdict

        for mis in self:
            mode = mis.budget_line_group_by or 'task'
            if mode == 'none':
                Line = self.env['income.mis.budget.line']
                lines = mis.income_budget_line_ids
                sections = mis._budget_reorg_sections(lines)
                if sections:
                    sections.with_context(
                        skip_income_freq_reorg=True,
                        skip_section_refresh=True,
                    ).unlink()
                seq = 10
                for line in lines.filtered(lambda l: not l.display_type).sorted(
                        key=mis._income_task_number_sort_key):
                    line.with_context(
                        skip_income_freq_reorg=True,
                        skip_section_refresh=True,
                    ).write({'sequence': seq, 'section_name': False})
                    seq += 10
                continue
            if mode == 'frequency' or mode == 'task':
                # Task / Frequency: existing Inv. Frequency clubbing
                mis.with_context(skip_income_freq_reorg=False)._reorganize_income_lines_by_inv_frequency()
                continue

            Line = self.env['income.mis.budget.line']
            lines = mis.income_budget_line_ids
            nested = mis._budget_reorg_sections(lines).filtered(
                lambda l: getattr(l, 'is_nested_client_section', False)
            )
            if nested:
                nested.with_context(
                    skip_income_freq_reorg=True,
                    skip_section_refresh=True,
                ).unlink()
                lines = mis.income_budget_line_ids
            data_lines = lines.filtered(lambda l: not l.display_type)
            if not data_lines:
                continue

            groups = defaultdict(list)
            for line in data_lines:
                label = mis._budget_line_group_label(line, mode)
                groups[label].append(line)

            # Status / Scope / Client / … : only sections that have lines.
            # Empty Status placeholders looked like blank sum-rows.

            # Drop old auto sections that are not in the new group set
            # (keep only sections we will rewrite)
            sections = {}
            for s in mis._budget_reorg_sections(lines):
                key = (s.name or s.line_name or '').strip()
                sections[key] = s

            for label in list(groups.keys()):
                if label not in sections:
                    max_seq = max(lines.mapped('sequence') or [0])
                    section = Line.with_context(
                        skip_income_freq_reorg=True,
                        skip_section_refresh=True,
                    ).create({
                        'mis_id': mis.id,
                        'sequence': max_seq + 10,
                        'display_type': 'line_section',
                        'name': label,
                        'line_name': label,
                        'partner_id': False,
                        'task_id': False,
                        'is_nested_client_section': False,
                    })
                    sections[label] = section
                    lines |= section

            if mode == 'status':
                extras = sorted(
                    (k for k in groups.keys() if k not in self._BUDGET_STATUS_SECTIONS),
                    key=lambda x: (x or '').lower(),
                )
                ordered = [
                    s for s in self._BUDGET_STATUS_SECTIONS if s in groups
                ] + extras
            elif mode == 'scope':
                master = mis._budget_all_scope_labels()
                extras = sorted(
                    (k for k in groups.keys() if k not in master),
                    key=lambda x: (x or '').lower(),
                )
                ordered = (
                    sorted((k for k in groups if k in master), key=lambda x: (x or '').lower())
                    + extras
                )
            else:
                ordered = sorted(groups.keys(), key=lambda x: (x or '').lower())
            seq = 10
            writes = []
            used_section_ids = set()
            for label in ordered:
                section = sections.get(label)
                if section:
                    writes.append((section, {
                        'sequence': seq,
                        'name': label,
                        'line_name': label,
                        'partner_id': False,
                        'task_id': False,
                        'is_nested_client_section': False,
                    }))
                    used_section_ids.add(section.id)
                    seq += 10
                peers = sorted(groups[label], key=mis._income_task_number_sort_key)
                for line in peers:
                    writes.append((line, {
                        'sequence': seq,
                        'section_name': label,
                    }))
                    seq += 10

            leftover = mis._budget_reorg_sections(lines).filtered(
                lambda l: l.id not in used_section_ids
            )
            if leftover:
                leftover.with_context(
                    skip_income_freq_reorg=True,
                    skip_section_refresh=True,
                ).unlink()

            for record, vals in writes:
                if not record.exists():
                    continue
                cur = {
                    'sequence': record.sequence,
                    'section_name': record.section_name,
                    'name': record.name,
                    'line_name': record.line_name,
                    'partner_id': record.partner_id.id if record.partner_id else False,
                    'task_id': record.task_id.id if record.task_id else False,
                    'is_nested_client_section': bool(
                        getattr(record, 'is_nested_client_section', False)
                    ),
                }
                diff = {k: v for k, v in vals.items() if cur.get(k) != v}
                if diff:
                    record.with_context(
                        skip_income_freq_reorg=True,
                        skip_section_refresh=True,
                    ).write(diff)

            data_lines._refresh_section_lines()
            # Expense: mirror grouping when expense lines exist with task/partner
            mis._reorganize_expense_lines_by_group(mode)

    def _reorganize_expense_lines_by_group(self, mode):
        """Club Expense lines under the same grouping dimension as Income."""
        from collections import defaultdict

        self.ensure_one()
        if mode in ('task', 'frequency'):
            return
        Line = self.env['expense.mis.budget.line']
        lines = self.expense_budget_line_ids
        data_lines = lines.filtered(lambda l: not l.display_type)
        if not data_lines:
            return

        groups = defaultdict(list)
        for line in data_lines:
            label = self._budget_line_group_label(line, mode)
            groups[label].append(line)

        sections = {
            (s.name or s.line_name or '').strip(): s
            for s in self._budget_reorg_sections(lines)
        }
        for label in list(groups.keys()):
            if label not in sections:
                max_seq = max(lines.mapped('sequence') or [0])
                section = Line.with_context(skip_section_refresh=True).create({
                    'mis_id': self.id,
                    'sequence': max_seq + 10,
                    'display_type': 'line_section',
                    'name': label,
                    'line_name': label,
                    'partner_id': False,
                    'task_id': False,
                })
                sections[label] = section
                lines |= section

        if mode == 'status':
            extras = sorted(
                (k for k in groups.keys() if k not in self._BUDGET_STATUS_SECTIONS),
                key=lambda x: (x or '').lower(),
            )
            ordered = [
                s for s in self._BUDGET_STATUS_SECTIONS if s in groups
            ] + extras
        elif mode == 'scope':
            master = self._budget_all_scope_labels()
            extras = sorted(
                (k for k in groups.keys() if k not in master),
                key=lambda x: (x or '').lower(),
            )
            ordered = (
                sorted((k for k in groups if k in master), key=lambda x: (x or '').lower())
                + extras
            )
        else:
            ordered = sorted(groups.keys(), key=lambda x: (x or '').lower())
        seq = 10
        writes = []
        used_section_ids = set()
        for label in ordered:
            section = sections.get(label)
            if section:
                writes.append((section, {
                    'sequence': seq,
                    'name': label,
                    'line_name': label,
                    'partner_id': False,
                    'task_id': False,
                }))
                used_section_ids.add(section.id)
                seq += 10
            for line in sorted(groups[label], key=lambda l: (l.sequence, l.id or 0)):
                writes.append((line, {
                    'sequence': seq,
                    'section_name': label,
                }))
                seq += 10
        leftover = self._budget_reorg_sections(lines).filtered(
            lambda l: l.id not in used_section_ids
        )
        if leftover:
            leftover.with_context(skip_section_refresh=True).unlink()
        for record, vals in writes:
            if not record.exists():
                continue
            cur = {
                'sequence': record.sequence,
                'section_name': getattr(record, 'section_name', False),
                'name': record.name,
                'line_name': getattr(record, 'line_name', False),
                'partner_id': record.partner_id.id if record.partner_id else False,
                'task_id': record.task_id.id if getattr(record, 'task_id', False) else False,
            }
            diff = {k: v for k, v in vals.items() if cur.get(k) != v}
            if diff:
                record.with_context(skip_section_refresh=True).write(diff)
        if hasattr(data_lines, '_refresh_section_lines'):
            data_lines._refresh_section_lines()

    def action_toggle_budget_hide_past(self):
        """Hide Zero ↔ Show All on the open notebook only."""
        for rec in self:
            page = rec._budget_open_page()
            st = rec._budget_page_ui_get(page)
            st['hide_zero'] = not st['hide_zero']
            rec._budget_page_ui_put(page, st)
            rec._budget_apply_page_ui_to_header(page)
        return self.with_context(cpa_budget_keep_notebook=1)._action_reload_budget_form()

    def action_budget_focus_income(self):
        """Push Expense down/hide — Income uses full window (open notebook)."""
        for rec in self:
            page = rec._budget_open_page()
            st = rec._budget_page_ui_get(page)
            st['panel_focus'] = 'income'
            rec._budget_page_ui_put(page, st)
            rec._budget_apply_page_ui_to_header(page)
        return self.with_context(cpa_budget_keep_notebook=1)._action_reload_budget_form()

    def action_budget_focus_expense(self):
        """Move Income up/hide — Expense uses full window (open notebook)."""
        for rec in self:
            page = rec._budget_open_page()
            st = rec._budget_page_ui_get(page)
            st['panel_focus'] = 'expense'
            rec._budget_page_ui_put(page, st)
            rec._budget_apply_page_ui_to_header(page)
        return self.with_context(cpa_budget_keep_notebook=1)._action_reload_budget_form()

    def action_budget_focus_both(self):
        """Show Income and Expense panels together again (open notebook)."""
        for rec in self:
            page = rec._budget_open_page()
            st = rec._budget_page_ui_get(page)
            st['panel_focus'] = 'both'
            rec._budget_page_ui_put(page, st)
            rec._budget_apply_page_ui_to_header(page)
        return self.with_context(cpa_budget_keep_notebook=1)._action_reload_budget_form()

    def _income_task_number_sort_key(self, line):
        """Sort key: numeric P-##### from task name, then display name."""
        name = ''
        if line.task_id:
            name = line.task_id.display_name or line.task_id.name or ''
        name = name or line.name or line.line_name or ''
        match = re.search(r'P[-\s]?(\d+)', name, flags=re.IGNORECASE)
        if match:
            return (0, int(match.group(1)), name.lower(), line.id or 0)
        return (1, 0, name.lower(), line.id or 0)

    def _reorganize_income_lines_by_inv_frequency(self):
        """Move Income data lines under matching Inv. Frequency section.

        Within each frequency section, order by task number (P-00475, P-00498, …).
        Customer names stay on the Partner column of each task — Frequency Wise
        does not add extra customer headers. Creates missing frequency sections.
        Leaves task-less data lines at the end.
        """
        from collections import defaultdict

        Preferred = [
            'Monthly', 'Quarterly', '4 months',
            'Stagger 1', 'Stagger 2', 'Stagger 3',
            'Half Yearly', 'Yearly', 'One Time',
        ]

        def section_order_key(label):
            try:
                return (0, Preferred.index(label))
            except ValueError:
                return (1, (label or '').lower())

        for mis in self:
            if self.env.context.get('skip_income_freq_reorg'):
                continue
            Line = self.env['income.mis.budget.line']
            lines = mis.income_budget_line_ids
            data_with_task = lines.filtered(
                lambda l: not l.display_type and l.task_id
            )
            data_no_task = lines.filtered(
                lambda l: not l.display_type and not l.task_id
            )
            if not data_with_task and not data_no_task:
                continue

            groups = defaultdict(list)
            for line in data_with_task:
                # Fresh from task (not stale compute cache)
                freq = (
                    line._resolve_task_inv_frequency_label() or ''
                ).strip() or _('Without Frequency')
                groups[freq].append(line)

            nested = mis._budget_reorg_sections(lines).filtered(
                lambda l: getattr(l, 'is_nested_client_section', False)
            )
            if nested:
                nested.with_context(
                    skip_income_freq_reorg=True,
                    skip_section_refresh=True,
                ).unlink()
                lines = mis.income_budget_line_ids
            freq_sections = {
                (s.name or s.line_name or '').strip(): s
                for s in mis._budget_reorg_sections(lines)
            }

            # Ensure a section row exists for each frequency in use
            for freq in list(groups.keys()):
                if freq not in freq_sections:
                    max_seq = max(lines.mapped('sequence') or [0])
                    section = Line.with_context(
                        skip_income_freq_reorg=True,
                        skip_section_refresh=True,
                    ).create({
                        'mis_id': mis.id,
                        'sequence': max_seq + 10,
                        'display_type': 'line_section',
                        'name': freq,
                        'line_name': freq,
                        'is_nested_client_section': False,
                    })
                    freq_sections[freq] = section
                    lines |= section

            ordered_freqs = sorted(groups.keys(), key=section_order_key)
            seq = 10
            writes = []
            used_section_ids = set()

            for freq in ordered_freqs:
                section = freq_sections.get(freq)
                if section:
                    writes.append((section, {
                        'sequence': seq,
                        'name': freq,
                        'line_name': freq,
                        'is_nested_client_section': False,
                        'partner_id': False,
                    }))
                    used_section_ids.add(section.id)
                    seq += 10
                peers = sorted(groups[freq], key=mis._income_task_number_sort_key)
                for line in peers:
                    writes.append((line, {
                        'sequence': seq,
                        'section_name': freq,
                    }))
                    seq += 10

            # Task-less data lines keep relative order at the end
            for line in data_no_task.sorted(lambda l: (l.sequence, l.id or 0)):
                writes.append((line, {'sequence': seq}))
                seq += 10

            leftover = mis._budget_reorg_sections(lines).filtered(
                lambda l: l.id not in used_section_ids
            )
            if leftover:
                leftover.with_context(
                    skip_income_freq_reorg=True,
                    skip_section_refresh=True,
                ).unlink()

            for record, vals in writes:
                if not record.exists():
                    continue
                cur = {
                    'sequence': record.sequence,
                    'section_name': record.section_name,
                    'name': record.name,
                    'line_name': record.line_name,
                    'is_nested_client_section': bool(
                        getattr(record, 'is_nested_client_section', False)
                    ),
                    'partner_id': record.partner_id.id if record.partner_id else False,
                }
                diff = {k: v for k, v in vals.items() if cur.get(k) != v}
                if diff:
                    record.with_context(
                        skip_income_freq_reorg=True,
                        skip_section_refresh=True,
                    ).write(diff)

            # Refresh section month totals once at the end
            if not self.env.context.get('skip_section_refresh'):
                data_with_task._refresh_section_lines()

    def _seed_default_lines(self):
        self._ensure_default_gt_sections()
        for rec in self:
            rec._rebuild_notebook_side_tabs()

            if not rec.vendor_line_ids:
                vendors = self.env['res.partner'].search([
                    ('supplier_rank', '>', 0),
                    ('company_id', '=', self.env.company.id),
                ], limit=2)
                for vendor in vendors:
                    self.env['budget.vendor.line'].create({
                        'actual_cy_partner': vendor.id,
                        'mis_id': rec.id,
                    })

    @api.depends(
        'forecast_line.sequence', 'forecast_line.display_type', 'forecast_line.name', 'forecast_line.line_name',
        'forecast_line.income_account_id', 'forecast_line.partner_id',
        'forecast_line_expense.sequence', 'forecast_line_expense.display_type', 'forecast_line_expense.name',
        'forecast_line_expense.line_name', 'forecast_line_expense.expense_account_id',
        'forecast_line_expense.partner_id',
    )
    def _compute_forecast_defaults(self):
        for rec in self:
            last_income = rec.forecast_line.filtered(lambda line: not line.display_type).sorted('sequence')[-1:]
            last_expense = rec.forecast_line_expense.filtered(lambda line: not line.display_type).sorted('sequence')[
                -1:]
            rec.last_forecast_income_name = last_income.name or last_income.line_name or ''
            rec.last_forecast_income_line_name = last_income.line_name or last_income.name or ''
            rec.last_forecast_income_account_id = last_income.income_account_id
            rec.last_forecast_income_partner_id = last_income.partner_id
            rec.last_forecast_expense_name = last_expense.name or last_expense.line_name or ''
            rec.last_forecast_expense_line_name = last_expense.line_name or last_expense.name or ''
            rec.last_forecast_expense_account_id = last_expense.expense_account_id
            rec.last_forecast_expense_partner_id = last_expense.partner_id

    def _seed_forecast_sample_lines(self):
        income_model = self.env['forecast.line.income']
        expense_model = self.env['forecast.line.expense']
        for rec in self:
            rec.allocation_line_ids.unlink()
            rec.forecast_line.unlink()
            rec.forecast_line_expense.unlink()
            income_accounts = self.env['account.account'].search([
                ('user_type_id.name', 'ilike', 'income'),
                ('company_id', '=', self.env.company.id),
            ], limit=2)
            expense_accounts = self.env['account.account'].search([
                ('user_type_id.name', 'ilike', 'expense'),
                ('company_id', '=', self.env.company.id),
            ], limit=2)
            partners = self.env['res.partner'].search([
                ('company_id', 'in', [False, self.env.company.id]),
            ], limit=2)
            income_lines = income_model.browse()
            expense_lines = expense_model.browse()
            income_model.create({
                'mis_id': rec.id,
                'sequence': 5,
                'display_type': 'line_section',
                'name': 'SECT1 - INCOME',
            })
            expense_model.create({
                'mis_id': rec.id,
                'sequence': 5,
                'display_type': 'line_section',
                'name': 'SECT1 - EXPENSE',
            })
            for index, account in enumerate(income_accounts, start=1):
                income_lines |= income_model.create({
                    'mis_id': rec.id,
                    'sequence': index * 10,
                    'name': account.display_name,
                    'line_name': account.display_name,
                    'income_account_id': account.id,
                    'partner_id': partners[index - 1].id if len(partners) >= index else False,
                    'income_opening': float(index * 500),
                    'income_cy': float(index * 1000),
                    'income_nm': float(index * 1100),
                    'income_cyp': float(index * 350),
                })
            for index, account in enumerate(expense_accounts, start=1):
                expense_lines |= expense_model.create({
                    'mis_id': rec.id,
                    'sequence': index * 10,
                    'name': account.display_name,
                    'line_name': account.display_name,
                    'expense_account_id': account.id,
                    'partner_id': partners[index - 1].id if len(partners) >= index else False,
                    'expense_opening': float(index * 400),
                    'expense_cy': float(index * 800),
                    'expense_nm': float(index * 900),
                    'expense_cyp': float(index * 250),
                })
            income_model.create({
                'mis_id': rec.id,
                'sequence': 20,
                'display_type': 'line_section',
                'name': 'SECT2 - INCOME',
            })
            expense_model.create({
                'mis_id': rec.id,
                'sequence': 20,
                'display_type': 'line_section',
                'name': 'SECT2 - EXPENSE',
            })
            if income_accounts:
                income_model.create({
                    'mis_id': rec.id,
                    'sequence': 30,
                    'name': 'Other Income',
                    'line_name': 'Other Income',
                    'income_account_id': income_accounts[0].id,
                    'partner_id': partners[:1].id or False,
                    'income_opening': 0.0,
                    'income_cy': 1500.0,
                    'income_nm': 1600.0,
                    'income_cyp': 500.0,
                })
            if expense_accounts:
                expense_model.create({
                    'mis_id': rec.id,
                    'sequence': 30,
                    'name': 'Other Expense',
                    'line_name': 'Other Expense',
                    'expense_account_id': expense_accounts[0].id,
                    'partner_id': partners[:1].id or False,
                    'expense_opening': 0.0,
                    'expense_cy': 600.0,
                    'expense_nm': 650.0,
                    'expense_cyp': 200.0,
                })

    def action_load_sample_data(self):
        for rec in self:
            rec.income_budget_line_ids.filtered(
                lambda line: line.display_type and not getattr(line, 'is_dues_club_section', False)
            ).unlink()
            rec.expense_budget_line_ids.filtered(
                lambda line: line.display_type and not getattr(line, 'is_dues_club_section', False)
            ).unlink()
            if len(rec.income_budget_line_ids.filtered(lambda line: not line.display_type)) < 2:
                income_accounts = self.env['account.account'].search([
                    ('user_type_id.name', 'ilike', 'income'),
                    ('company_id', '=', self.env.company.id),
                ], limit=2)
                for account in income_accounts:
                    if account not in rec.income_budget_line_ids.mapped('actual_cy_account'):
                        self.env['income.mis.budget.line'].create({
                            'sequence': (len(rec.income_budget_line_ids) + 1) * 10,
                            'actual_cy_account': account.id,
                            'mis_id': rec.id,
                        })
            if len(rec.expense_budget_line_ids.filtered(lambda line: not line.display_type)) < 2:
                expense_accounts = self.env['account.account'].search([
                    ('user_type_id.name', 'ilike', 'expense'),
                    ('company_id', '=', self.env.company.id),
                ], limit=2)
                for account in expense_accounts:
                    if account not in rec.expense_budget_line_ids.mapped('actual_cy_account'):
                        self.env['expense.mis.budget.line'].create({
                            'sequence': (len(rec.expense_budget_line_ids) + 1) * 10,
                            'actual_cy_account': account.id,
                            'mis_id': rec.id,
                        })
            income_lines = rec.income_budget_line_ids.filtered(lambda line: not line.display_type).sorted('sequence')[
                :2]
            expense_lines = rec.expense_budget_line_ids.filtered(lambda line: not line.display_type).sorted('sequence')[
                :2]
            if income_lines:
                rec.env['income.mis.budget.line'].create({
                    'mis_id': rec.id,
                    'sequence': 5,
                    'display_type': 'line_section',
                    'name': 'SECT1 - INCOME',
                })
            if len(income_lines) > 1:
                income_lines[1].sequence = 25
                rec.env['income.mis.budget.line'].create({
                    'mis_id': rec.id,
                    'sequence': 20,
                    'display_type': 'line_section',
                    'name': 'SECT2 - INCOME',
                })
            if expense_lines:
                rec.env['expense.mis.budget.line'].create({
                    'mis_id': rec.id,
                    'sequence': 5,
                    'display_type': 'line_section',
                    'name': 'SECT1 - EXPENSE',
                })
            if len(expense_lines) > 1:
                expense_lines[1].sequence = 25
                rec.env['expense.mis.budget.line'].create({
                    'mis_id': rec.id,
                    'sequence': 20,
                    'display_type': 'line_section',
                    'name': 'SECT2 - EXPENSE',
                })
            for index, line in enumerate(income_lines, start=1):
                monthly_amount = float(index * 1000)
                vals = {'sequence': index * 10}
                for month in MONTH_KEYS:
                    vals['budget_cy_%s' % month] = monthly_amount
                    vals['actual_cy_%s' % month] = monthly_amount
                    vals['actual_ly_%s' % month] = monthly_amount * 0.9
                    vals['budget_ly_%s' % month] = monthly_amount * 0.9
                    vals['payment_cyp_%s' % month] = monthly_amount * 0.65
                line.write(vals)
            for index, line in enumerate(expense_lines, start=1):
                monthly_amount = float(index * 800)
                vals = {'sequence': index * 10}
                for month in MONTH_KEYS:
                    vals['budget_cy_%s' % month] = monthly_amount
                    vals['actual_cy_%s' % month] = monthly_amount
                    vals['actual_ly_%s' % month] = monthly_amount * 0.9
                    vals['budget_ly_%s' % month] = monthly_amount * 0.9
                    vals['payment_cyp_%s' % month] = monthly_amount * 0.5
                line.write(vals)
            rec.income_budget_line_ids.filtered(
                lambda line: not line.display_type and line not in income_lines and not line.has_values
            ).unlink()
            rec.expense_budget_line_ids.filtered(
                lambda line: not line.display_type and line not in expense_lines and not line.has_values
            ).unlink()
            rec._seed_forecast_sample_lines()
            income_forecasts = rec.forecast_line.filtered(lambda line: not line.display_type).sorted('sequence')[:2]
            expense_forecasts = rec.forecast_line_expense.filtered(lambda line: not line.display_type).sorted(
                'sequence')[:2]
            rec.allocation_line_ids.unlink()
            for income_line, expense_line in zip(income_forecasts, expense_forecasts):
                partial_amount = min(income_line.income_pending_amount, expense_line.expense_pending_amount) * 0.5
                rec.env['forecast.line.allocation'].create({
                    'mis_id': rec.id,
                    'income_line_id': income_line.id,
                    'expense_line_id': expense_line.id,
                    'amount': partial_amount,
                    'note': 'Sample allocation',
                })
        return True

    def action_clear_sample_data(self):
        for rec in self:
            rec.allocation_line_ids.unlink()
            rec.forecast_line.unlink()
            rec.forecast_line_expense.unlink()
            rec.clean_ledgers()
        return True

    def unlink(self):
        for rec in self:
            rec.allocation_line_ids.unlink()
        return super().unlink()

    def action_open_import_wizard(self):
        self.ensure_one()
        return {
            'name': 'Import Forecast Excel',
            'type': 'ir.actions.act_window',
            'res_model': 'mis.budget.import.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_mis_id': self.id},
        }

    def action_export_excel(self):
        self.ensure_one()
        return {
            'name': 'Export Budget Excel',
            'type': 'ir.actions.act_window',
            'res_model': 'mis.budget.export.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_mis_id': self.id, 'default_sheet_name': 'all'},
        }

    def action_apply_budget_cy_to_actual_cy(self):
        for rec in self:
            for line in rec.income_budget_line_ids:
                line.write({'actual_cy_%s' % month: getattr(line, 'budget_cy_%s' % month) for month in MONTH_KEYS})
            for line in rec.expense_budget_line_ids:
                line.write({'actual_cy_%s' % month: getattr(line, 'budget_cy_%s' % month) for month in MONTH_KEYS})
        return True

    def _sum_line_field(self, lines, field_name):
        return sum(lines.mapped(field_name))

    @api.depends(
        'income_budget_line_ids.actual_cy_ytd',
        'income_budget_line_ids.actual_ly_ytd',
        'income_budget_line_ids.payment_cyp_ytd',
        'income_budget_line_ids.budget_cy_ytd',
        'income_budget_line_ids.budget_ly_ytd',
        'expense_budget_line_ids.actual_cy_ytd',
        'expense_budget_line_ids.actual_ly_ytd',
        'expense_budget_line_ids.payment_cyp_ytd',
        'expense_budget_line_ids.budget_cy_ytd',
        'expense_budget_line_ids.budget_ly_ytd',
        'customer_line_ids.actual_cy_ytd',
        'customer_line_ids.actual_ly_ytd',
        'customer_line_ids.payment_cyp_ytd',
        'customer_line_ids.budget_cy_ytd',
        'customer_line_ids.budget_ly_ytd',
        'vendor_line_ids.actual_cy_ytd',
        'vendor_line_ids.actual_ly_ytd',
        'vendor_line_ids.payment_cyp_ytd',
        'vendor_line_ids.budget_cy_ytd',
        'vendor_line_ids.budget_ly_ytd',
    )
    def _compute_summary_ytd(self):
        for rec in self:
            rec.summary_actual_cy_ytd = (
                    self._sum_line_field(rec.income_budget_line_ids, 'actual_cy_ytd')
                    + self._sum_line_field(rec.expense_budget_line_ids, 'actual_cy_ytd')
                    + self._sum_line_field(rec.customer_line_ids, 'actual_cy_ytd')
                    + self._sum_line_field(rec.vendor_line_ids, 'actual_cy_ytd')
            )
            rec.summary_actual_ly_ytd = (
                    self._sum_line_field(rec.income_budget_line_ids, 'actual_ly_ytd')
                    + self._sum_line_field(rec.expense_budget_line_ids, 'actual_ly_ytd')
                    + self._sum_line_field(rec.customer_line_ids, 'actual_ly_ytd')
                    + self._sum_line_field(rec.vendor_line_ids, 'actual_ly_ytd')
            )
            rec.summary_payment_cyp_ytd = (
                    self._sum_line_field(rec.income_budget_line_ids, 'payment_cyp_ytd')
                    + self._sum_line_field(rec.expense_budget_line_ids, 'payment_cyp_ytd')
                    + self._sum_line_field(rec.customer_line_ids, 'payment_cyp_ytd')
                    + self._sum_line_field(rec.vendor_line_ids, 'payment_cyp_ytd')
            )
            rec.summary_budget_cy_ytd = (
                    self._sum_line_field(rec.income_budget_line_ids, 'budget_cy_ytd')
                    + self._sum_line_field(rec.expense_budget_line_ids, 'budget_cy_ytd')
                    + self._sum_line_field(rec.customer_line_ids, 'budget_cy_ytd')
                    + self._sum_line_field(rec.vendor_line_ids, 'budget_cy_ytd')
            )
            rec.summary_budget_ly_ytd = (
                    self._sum_line_field(rec.income_budget_line_ids, 'budget_ly_ytd')
                    + self._sum_line_field(rec.expense_budget_line_ids, 'budget_ly_ytd')
                    + self._sum_line_field(rec.customer_line_ids, 'budget_ly_ytd')
                    + self._sum_line_field(rec.vendor_line_ids, 'budget_ly_ytd')
            )

    @api.depends(
        'forecast_line.income_opening',
        'forecast_line.income_cy',
        'forecast_line.income_nm',
        'forecast_line.income_cyp',
        'forecast_line.income_net_bln',
        'forecast_line.income_allocated_amount',
        'forecast_line.income_pending_amount',
        'forecast_line_expense.expense_opening',
        'forecast_line_expense.expense_cy',
        'forecast_line_expense.expense_nm',
        'forecast_line_expense.expense_cyp',
        'forecast_line_expense.expense_net_bln',
        'forecast_line_expense.expense_allocated_amount',
        'forecast_line_expense.expense_pending_amount',
    )
    def _compute_forecast_summary(self):
        for rec in self:
            rec.forecast_income_opening_total = self._sum_line_field(rec.forecast_line, 'income_opening')
            rec.forecast_income_cm_total = self._sum_line_field(rec.forecast_line, 'income_cy')
            rec.forecast_income_nm_total = self._sum_line_field(rec.forecast_line, 'income_nm')
            rec.forecast_income_pm_total = self._sum_line_field(rec.forecast_line, 'income_cyp')
            rec.forecast_income_net_bln_total = self._sum_line_field(rec.forecast_line, 'income_net_bln')
            rec.forecast_income_allocated_total = self._sum_line_field(rec.forecast_line, 'income_allocated_amount')
            rec.forecast_income_pending_total = self._sum_line_field(rec.forecast_line, 'income_pending_amount')
            rec.forecast_expense_opening_total = self._sum_line_field(rec.forecast_line_expense, 'expense_opening')
            rec.forecast_expense_cm_total = self._sum_line_field(rec.forecast_line_expense, 'expense_cy')
            rec.forecast_expense_nm_total = self._sum_line_field(rec.forecast_line_expense, 'expense_nm')
            rec.forecast_expense_pm_total = self._sum_line_field(rec.forecast_line_expense, 'expense_cyp')
            rec.forecast_expense_net_bln_total = self._sum_line_field(rec.forecast_line_expense, 'expense_net_bln')
            rec.forecast_expense_allocated_total = self._sum_line_field(rec.forecast_line_expense,
                                                                        'expense_allocated_amount')
            rec.forecast_expense_pending_total = self._sum_line_field(rec.forecast_line_expense,
                                                                      'expense_pending_amount')

    @api.depends(
        'forecast_mon_cy',
        'budget_month_span',
        'income_budget_line_ids.sequence',
        'income_budget_line_ids.display_type',
        'income_budget_line_ids.name',
        'income_budget_line_ids.line_name',
        'income_budget_line_ids.partner_id',
        'income_budget_line_ids.partner_display',
        'income_budget_line_ids.task_contract_amount',
        'income_budget_line_ids.budget_cy_jan',
        'income_budget_line_ids.budget_cy_feb',
        'income_budget_line_ids.budget_cy_mar',
        'income_budget_line_ids.budget_cy_apr',
        'income_budget_line_ids.budget_cy_may',
        'income_budget_line_ids.budget_cy_jun',
        'income_budget_line_ids.budget_cy_jul',
        'income_budget_line_ids.budget_cy_aug',
        'income_budget_line_ids.budget_cy_sep',
        'income_budget_line_ids.budget_cy_oct',
        'income_budget_line_ids.budget_cy_nov',
        'income_budget_line_ids.budget_cy_dec',
        'expense_budget_line_ids.sequence',
        'expense_budget_line_ids.display_type',
        'expense_budget_line_ids.name',
        'expense_budget_line_ids.line_name',
        'expense_budget_line_ids.partner_id',
        'expense_budget_line_ids.partner_display',
        'expense_budget_line_ids.task_contract_amount',
        'expense_budget_line_ids.budget_cy_jan',
        'expense_budget_line_ids.budget_cy_feb',
        'expense_budget_line_ids.budget_cy_mar',
        'expense_budget_line_ids.budget_cy_apr',
        'expense_budget_line_ids.budget_cy_may',
        'expense_budget_line_ids.budget_cy_jun',
        'expense_budget_line_ids.budget_cy_jul',
        'expense_budget_line_ids.budget_cy_aug',
        'expense_budget_line_ids.budget_cy_sep',
        'expense_budget_line_ids.budget_cy_oct',
        'expense_budget_line_ids.budget_cy_nov',
        'expense_budget_line_ids.budget_cy_dec',
    )
    def _compute_summary_html(self):
        for rec in self:
            rec.summary_html = rec._build_summary_html()

    def _build_summary_html(self):
        """Budget Summary tables: client (partner) wise Budget CY months."""
        self.ensure_one()
        month_order = self._budget_visible_month_order()

        def _fmt_amt(amount):
            """Always show a figure so Summary is not a blank table."""
            if amount is False or amount is None:
                amount = 0.0
            return '%.0f' % (amount or 0.0)

        def _client_month_totals(lines):
            """Sum Budget CY by partner across data lines (skip section headers)."""
            buckets = {}
            month_totals = {month: 0.0 for month in month_order}
            for line in lines.filtered(lambda l: not l.display_type):
                partner = line.partner_id
                partner_id = partner.id if partner else 0
                label = (
                    (getattr(line, 'partner_display', None) or '').strip()
                    or (partner.display_name if partner else '')
                    or (partner.name if partner else '')
                    or _('No Client')
                )
                if partner_id not in buckets:
                    buckets[partner_id] = {
                        'label': label,
                        'months': {month: 0.0 for month in month_order},
                        'has_value': {month: False for month in month_order},
                        'cont': 0.0,
                    }
                bucket = buckets[partner_id]
                # Prefer non-empty display label if later lines have one
                if label and label != _('No Client'):
                    bucket['label'] = label
                bucket['cont'] += abs(getattr(line, 'task_contract_amount', 0.0) or 0.0)
                for month in month_order:
                    raw = getattr(line, 'budget_cy_%s' % month)
                    if raw is False or raw is None:
                        continue
                    amount = raw or 0.0
                    bucket['months'][month] += amount
                    bucket['has_value'][month] = True
                    month_totals[month] += amount
            # Sort clients A→Z; No Client last
            ordered = sorted(
                buckets.items(),
                key=lambda item: (
                    1 if item[0] == 0 else 0,
                    (item[1]['label'] or '').lower(),
                    item[0],
                ),
            )
            return ordered, month_totals

        def render_table(title, lines, leading_rows=None, first_col_label='Client', kind='income'):
            ordered, _month_totals = _client_month_totals(lines)
            header_months = ''.join(
                '<th>%s</th>' % month.upper() for month in month_order
            )
            rows = list(leading_rows or [])
            col_totals = {month: 0.0 for month in month_order}
            grand_total = 0.0
            for partner_id, bucket in ordered:
                cells = []
                row_total = 0.0
                for month in month_order:
                    amount = bucket['months'][month]
                    has_value = bucket['has_value'][month]
                    col_totals[month] += amount
                    row_total += amount
                    cells.append(
                        '<td class="text-right">%s</td>' % _fmt_amt(amount)
                    )
                if abs(row_total) < 0.0001:
                    row_total = bucket.get('cont') or 0.0
                cells.append(
                    '<td class="text-right"><strong>%s</strong></td>' % _fmt_amt(row_total)
                )
                grand_total += row_total
                rows.append(
                    """
                    <tr class="cpa_summary_drill" data-cpa-partner-id="%s" data-cpa-kind="%s" title="%s">
                        <td>%s</td>
                        %s
                    </tr>
                    """ % (
                        partner_id,
                        kind,
                        html_escape(_('Click to open Budget CY for this client')),
                        html_escape(bucket['label'] or ''),
                        ''.join(cells),
                    )
                )
            if not ordered and not leading_rows:
                colspan = 2 + len(month_order)
                rows.append(
                    '<tr><td colspan="%s">%s</td></tr>' % (
                        colspan,
                        html_escape(_('No clients found.')),
                    )
                )
            else:
                total_cells = ''.join(
                    '<td class="text-right"><strong>%s</strong></td>' % _fmt_amt(
                        col_totals[m] if abs(col_totals[m]) > 0.0001 else False
                    )
                    for m in month_order
                )
                total_cells += (
                    '<td class="text-right"><strong>%s</strong></td>' % _fmt_amt(
                        grand_total if abs(grand_total) > 0.0001 else False
                    )
                )
                rows.append(
                    """
                    <tr class="cpa_summary_total">
                        <td><strong>Total</strong></td>
                        %s
                    </tr>
                    """ % total_cells
                )
            return """
                <div class="cpa_summary_block">
                    <h3>%s — Budget CY</h3>
                    <div class="table-responsive">
                    <table class="table table-sm table-bordered cpa_summary_table">
                        <thead>
                            <tr>
                                <th>%s</th>
                                %s
                                <th>Total</th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                    </div>
                </div>
            """ % (
                title,
                html_escape(first_col_label),
                header_months,
                ''.join(rows),
            )

        _income_ordered, income_totals = _client_month_totals(self.income_budget_line_ids)
        _expense_ordered, expense_totals = _client_month_totals(self.expense_budget_line_ids)
        excess_cells = []
        excess_grand = 0.0
        for month in month_order:
            diff = (income_totals.get(month) or 0.0) - (expense_totals.get(month) or 0.0)
            excess_grand += diff
            excess_cells.append(
                '<td class="text-right"><strong>%s</strong></td>' % _fmt_amt(
                    diff if abs(diff) > 0.0001 else False
                )
            )
        excess_cells.append(
            '<td class="text-right"><strong>%s</strong></td>' % _fmt_amt(
                excess_grand if abs(excess_grand) > 0.0001 else False
            )
        )
        short_excess_row = """
            <tr class="cpa_summary_short_excess">
                <td><strong>Short / Excess (Income − Expenses)</strong></td>
                %s
            </tr>
        """ % ''.join(excess_cells)

        return '<div class="cpa_summary_wrapper">%s%s</div>' % (
            render_table(
                'Income Summary',
                self.income_budget_line_ids,
                leading_rows=[short_excess_row],
                first_col_label=_('Client'),
                kind='income',
            ),
            render_table(
                'Expense Summary',
                self.expense_budget_line_ids,
                first_col_label=_('Pay To'),
                kind='expense',
            ),
        )

    @api.depends(
        'forecast_line.sequence',
        'forecast_line.display_type',
        'forecast_line.line_name',
        'forecast_line.section_name',
        'forecast_line.income_opening',
        'forecast_line.income_cy',
        'forecast_line.income_nm',
        'forecast_line.income_net_bln',
        'forecast_line.income_allocated_amount',
        'forecast_line.income_pending_amount',
        'forecast_line.allocation_note',
        'forecast_line_expense.sequence',
        'forecast_line_expense.display_type',
        'forecast_line_expense.line_name',
        'forecast_line_expense.section_name',
        'forecast_line_expense.expense_opening',
        'forecast_line_expense.expense_cy',
        'forecast_line_expense.expense_nm',
        'forecast_line_expense.expense_net_bln',
        'forecast_line_expense.expense_allocated_amount',
        'forecast_line_expense.expense_pending_amount',
        'forecast_line_expense.allocation_note',
    )
    def _compute_forecast_section_html(self):
        for rec in self:
            rec.forecast_section_html = rec._build_forecast_section_html()

    @api.depends(
        'forecast_mon_cy',
        'forecast_line.sequence',
        'forecast_line.display_type',
        'forecast_line.name',
        'forecast_line.line_name',
        'forecast_line.partner_id',
        'forecast_line.income_opening',
        'forecast_line.income_cy',
        'forecast_line.income_nm',
        'forecast_line.income_cyp',
        'forecast_line.income_net_bln',
        'forecast_line.income_pending_amount',
        'forecast_line_expense.sequence',
        'forecast_line_expense.display_type',
        'forecast_line_expense.name',
        'forecast_line_expense.line_name',
        'forecast_line_expense.partner_id',
        'forecast_line_expense.expense_opening',
        'forecast_line_expense.expense_cy',
        'forecast_line_expense.expense_nm',
        'forecast_line_expense.expense_cyp',
        'forecast_line_expense.expense_net_bln',
        'forecast_line_expense.expense_pending_amount',
    )
    def _compute_forecast_dashboard_html(self):
        for rec in self:
            rec.forecast_dashboard_html = rec._build_forecast_dashboard_html()

    @api.depends(
        'forecast_line.sequence',
        'forecast_line.display_type',
        'forecast_line.name',
        'forecast_line.line_name',
        'forecast_line.income_account_id',
        'forecast_line.partner_id',
        'forecast_line.income_opening',
        'forecast_line.income_cy',
        'forecast_line.income_nm',
        'forecast_line.income_cyp',
        'forecast_line.income_net_bln',
        'forecast_line.income_allocated_amount',
        'forecast_line.income_pending_amount',
        'forecast_line_expense.sequence',
        'forecast_line_expense.display_type',
        'forecast_line_expense.name',
        'forecast_line_expense.line_name',
        'forecast_line_expense.expense_account_id',
        'forecast_line_expense.partner_id',
        'forecast_line_expense.expense_opening',
        'forecast_line_expense.expense_cy',
        'forecast_line_expense.expense_nm',
        'forecast_line_expense.expense_cyp',
        'forecast_line_expense.expense_net_bln',
        'forecast_line_expense.expense_allocated_amount',
        'forecast_line_expense.expense_pending_amount',
        'allocation_line_ids.amount',
        'allocation_line_ids.note',
        'allocation_line_ids.income_line_id',
        'allocation_line_ids.expense_line_id',
    )
    def _compute_forecast_allocation_html(self):
        for rec in self:
            rec.forecast_allocation_html = rec._build_forecast_allocation_html()

    def action_open_forecast_income_ledger_wizard(self):
        self.ensure_one()
        return self._action_open_forecast_ledger_wizard('income')

    def action_open_forecast_expense_ledger_wizard(self):
        self.ensure_one()
        return self._action_open_forecast_ledger_wizard('expense')

    def _action_open_forecast_ledger_wizard(self, ledger_kind):
        self.ensure_one()
        title = _('Select Income Ledgers') if ledger_kind == 'income' else _('Select Expense Ledgers')
        return {
            'name': title,
            'type': 'ir.actions.act_window',
            'res_model': 'forecast.ledger.pick.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_mis_id': self.id,
                'default_ledger_kind': ledger_kind,
            },
        }

    def action_toggle_budget_ui_mode(self):
        """Flip Simple ↔ Complex UI (tabs/buttons/Start Month)."""
        for rec in self:
            rec.show_complex_ui = not rec.show_complex_ui
        action = {
            'type': 'ir.actions.act_window',
            'res_model': 'mis.budget',
            'res_id': self[:1].id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': dict(self.env.context),
        }
        if self[:1] and not self[:1].show_complex_ui:
            action['context'] = dict(
                self.env.context,
                cpa_budget_open_page='budget_income',
            )
        return action

    def _action_reload_budget_form(self, force_full=False):
        """Reload the same form. Header buttons return True so Odoo reloads
        in place (same notebook). act_window is for tab-switch, Feed Data,
        and regroup (unlink section rows — in-place reload Missing Records).
        """
        rec = self[:1]
        ctx = dict(self.env.context)
        force = self._budget_normalize_page(ctx.get('cpa_budget_force_open_page'))
        page = force or (self._budget_normalize_page(rec.budget_ui_notebook_page) if rec else '') or 'budget_income'
        if rec and page and rec.budget_ui_notebook_page != page:
            rec.with_context(skip_income_freq_reorg=True).write({
                'budget_ui_notebook_page': page,
            })
        keep = ctx.get('cpa_budget_keep_notebook')
        notice = ctx.get('cpa_budget_feed_notice')
        force_full = force_full or bool(ctx.get('cpa_budget_full_reload'))
        # Same-tab toolbar: do not replace the action (that always opens Budget CY).
        if keep and not notice and not force_full:
            return True
        ctx['cpa_budget_open_page'] = page
        if force:
            ctx['cpa_budget_force_open_page'] = force
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mis.budget',
            'res_id': rec.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': ctx,
        }

    def _budget_tasks_from_lines(self, income, expense):
        """Map income + expense lines to project.task (cannot union the two line models)."""
        return income.mapped('task_id') | expense.mapped('task_id')

    def _budget_selected_tasks(self):
        """Tasks ticked on In Progress and/or Budget CY trees."""
        self.ensure_one()
        progress = self.in_progress_line_ids.exists().filtered(
            lambda l: l.line_selected and not l.display_type
        ).mapped('task_id')
        income, expense = self._budget_selected_data_lines()
        return progress | self._budget_tasks_from_lines(income, expense)

    def action_open_assign_wizard(self):
        """Popup to set Assigned To on all ticked task rows."""
        self.ensure_one()
        tasks = self._budget_selected_tasks()
        if not tasks:
            raise UserError(_('Tick one or more task rows first.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Change Assigned To'),
            'res_model': 'mis.budget.assign.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_mis_id': self.id,
                'dialog_size': 'medium',
                'cpa_budget_force_open_page': self._budget_open_page(),
                'cpa_budget_keep_notebook': 1,
            },
        }

    def _budget_selected_data_lines(self):
        """Selected data lines for the open notebook (maps In Progress ticks to Income)."""
        self.ensure_one()
        page = self._budget_open_page()
        if page == 'budget_in_progress':
            tasks = self.in_progress_line_ids.exists().filtered(
                lambda l: l.line_selected and not l.display_type
            ).mapped('task_id')
            income = self.income_budget_line_ids.filtered(
                lambda l: not l.display_type and l.task_id and l.task_id in tasks
            )
            expense = self.expense_budget_line_ids.filtered(
                lambda l: not l.display_type and l.task_id and l.task_id in tasks
            )
            return income, expense
        income = self.income_budget_line_ids.filtered(
            lambda l: l.line_selected and not l.display_type
        )
        expense = self.expense_budget_line_ids.filtered(
            lambda l: l.line_selected and not l.display_type
        )
        return income, expense

    def _budget_clear_line_selection(self, income, expense):
        ctx = {
            'skip_section_refresh': True,
            'skip_income_freq_reorg': True,
        }
        for lines in (income, expense):
            to_clear = lines.filtered('line_selected')
            if to_clear:
                to_clear.with_context(**ctx).write({'line_selected': False})
        progress = self.in_progress_line_ids.exists().filtered('line_selected')
        if progress:
            progress.write({'line_selected': False})

    def _budget_task_stage_by_name(self, name):
        Stage = self.env['project.task.type']
        stage = Stage.search([('name', '=', name)], limit=1)
        if not stage:
            stage = Stage.search([('name', 'ilike', name)], limit=1)
        return stage

    def _budget_resolve_status_stage(self, status_name):
        """Canonical ERP status name → project.task.type."""
        name = (status_name or '').strip()
        if not name:
            return self.env['project.task.type']
        Task = self.env['project.task']
        if hasattr(Task, '_erp_service_stage_by_name'):
            stage = Task._erp_service_stage_by_name(name)
            if stage:
                return stage
        return self._budget_task_stage_by_name(name)

    def action_open_status_wizard(self):
        """Popup to set Status on all ticked task rows."""
        self.ensure_one()
        tasks = self._budget_selected_tasks()
        if not tasks:
            raise UserError(_('Tick one or more task rows first.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Change Status'),
            'res_model': 'mis.budget.status.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_mis_id': self.id,
                'dialog_size': 'medium',
                'cpa_budget_force_open_page': self._budget_open_page(),
                'cpa_budget_keep_notebook': 1,
            },
        }

    def action_budget_lines_archive(self):
        """Archive selected tasks and remove those lines from this budget."""
        self.ensure_one()
        income, expense = self._budget_selected_data_lines()
        if not income and not expense:
            raise UserError(_('Tick one or more task rows first.'))
        tasks = self._budget_tasks_from_lines(income, expense).filtered(lambda t: t.active)
        if tasks:
            tasks.write({'active': False})
        for lines in (income, expense):
            if lines:
                lines.with_context(skip_income_freq_reorg=True).unlink()
        self._rebuild_notebook_side_tabs()
        return self._action_reload_budget_form()

    def action_budget_lines_delete(self):
        """Delete selected budget lines (tasks stay in Project)."""
        self.ensure_one()
        income, expense = self._budget_selected_data_lines()
        if not income and not expense:
            raise UserError(_('Tick one or more task rows first.'))
        for lines in (income, expense):
            if lines:
                lines.with_context(skip_income_freq_reorg=True).unlink()
        self._rebuild_notebook_side_tabs()
        return self._action_reload_budget_form()

    def action_budget_lines_hold(self):
        """Set selected tasks to Hold stage."""
        self.ensure_one()
        income, expense = self._budget_selected_data_lines()
        tasks = self._budget_tasks_from_lines(income, expense)
        if not tasks:
            raise UserError(_('Tick one or more task rows first.'))
        stage = self._budget_resolve_status_stage('Hold')
        if not stage:
            raise UserError(_('Task stage "Hold" was not found.'))
        tasks.write({'stage_id': stage.id})
        self._budget_clear_line_selection(income, expense)
        if (self.budget_line_group_by or 'task') == 'status':
            self._apply_toolbar_to_open_page()
        return self._action_reload_budget_form()

    def action_budget_lines_inactive(self):
        """Mark selected tasks inactive (active=False); keep budget lines."""
        self.ensure_one()
        income, expense = self._budget_selected_data_lines()
        tasks = self._budget_tasks_from_lines(income, expense)
        if not tasks:
            raise UserError(_('Tick one or more task rows first.'))
        tasks.write({'active': False})
        self._budget_clear_line_selection(income, expense)
        return self._action_reload_budget_form()

    def _rebuild_customer_notebook_lines(self):
        """Customers tab = one row per partner (customer-wise). No grouping sections."""
        CustomerLine = self.env['budget.customer.line']
        months = self.env['income.mis.budget.line']._month_keys
        for rec in self:
            buckets = {}
            for line in rec.income_budget_line_ids.filtered(lambda l: not l.display_type):
                partner = line.partner_id
                if not partner and line.task_id:
                    partner = line.task_id.partner_id
                    if not partner and line.task_id.project_id:
                        partner = line.task_id.project_id.partner_id
                if partner:
                    partner = partner.commercial_partner_id or partner
                pid = partner.id if partner else 0
                if not pid:
                    continue
                if pid not in buckets:
                    buckets[pid] = {m: 0.0 for m in months}
                for month in months:
                    buckets[pid][month] += getattr(line, 'budget_cy_%s' % month) or 0.0
            rec.customer_line_ids.unlink()
            seq = 10
            ordered_pids = sorted(
                buckets.keys(),
                key=lambda pid: (rec.env['res.partner'].browse(pid).display_name or '').lower(),
            )
            for pid in ordered_pids:
                vals = {
                    'mis_id': rec.id,
                    'sequence': seq,
                    'display_type': False,
                    'name': False,
                    'actual_cy_partner': pid,
                }
                for month in months:
                    vals['budget_cy_%s' % month] = buckets[pid][month]
                CustomerLine.create(vals)
                seq += 10
            rec.invalidate_cache(['customer_line_ids'])

    def _rebuild_in_progress_notebook_lines(self):
        """In Progress tab = one row per Income task; always club by Scope."""
        from collections import defaultdict

        ProgressLine = self.env['budget.in.progress.line']
        months = self.env['income.mis.budget.line']._month_keys
        for rec in self:
            if hasattr(rec, '_erp_seed_income_from_related_open_tasks'):
                rec.with_context(cpa_skip_income_seed_reentry=True)._erp_seed_income_from_related_open_tasks()
            mode = 'scope'
            buckets = {}
            task_map = {}
            income_data = rec.income_budget_line_ids.filtered(
                lambda l: not l.display_type and l.task_id)
            tasks = income_data.mapped('task_id')
            if 'erp_task_status' in tasks._fields:
                tasks.mapped('erp_task_status')
            tasks.mapped('stage_id.name')
            ok_ids = set(
                task.id for task in tasks
                if rec._budget_task_is_in_progress(task)
            )
            for line in income_data:
                if line.task_id.id not in ok_ids:
                    continue
                tid = line.task_id.id
                if tid not in buckets:
                    buckets[tid] = {m: 0.0 for m in months}
                    task_map[tid] = line
                for month in months:
                    buckets[tid][month] += getattr(line, 'budget_cy_%s' % month) or 0.0
            existing = ProgressLine.search([('mis_id', '=', rec.id)])
            existing_data = {}
            existing_sections = {}
            extras = ProgressLine.browse()
            for line in existing:
                if line.display_type:
                    key = line.name or ''
                    if key in existing_sections:
                        extras |= line
                    else:
                        existing_sections[key] = line
                    continue
                tid = line.task_id.id if line.task_id else False
                if not tid or tid in existing_data:
                    extras |= line
                    continue
                existing_data[tid] = line
            extras.unlink()
            stale = ProgressLine.browse()
            for tid, line in list(existing_data.items()):
                if tid not in ok_ids:
                    stale |= line
                    existing_data.pop(tid, None)
            if stale:
                stale.unlink()
            seq = 10
            # Always club In Progress by Scope (task rows under each scope)
            use_sections = True
            groups = defaultdict(list)
            ordered_tids = sorted(buckets.keys())
            for tid in ordered_tids:
                src = task_map.get(tid)
                label = rec._budget_line_group_label(src, mode) if src else _('Unassigned')
                groups[label].append(tid)
            for label in list(groups.keys()):
                groups[label].sort(
                    key=lambda tid: rec._income_task_number_sort_key(task_map[tid])
                )
            labels = sorted(groups.keys(), key=lambda x: (x or '').lower())
            used_section_ids = set()
            for label in labels:
                if use_sections:
                    month_sum = {m: 0.0 for m in months}
                    for tid in groups[label]:
                        for month in months:
                            month_sum[month] += buckets[tid][month]
                    section_vals = {
                        'mis_id': rec.id,
                        'sequence': seq,
                        'display_type': 'line_section',
                        'name': label,
                        'task_id': False,
                        'user_id': False,
                        'scope_name': False,
                        'task_contract_amount': sum(
                            ProgressLine._cont_amount_from_task(
                                (task_map[tid].task_id if task_map.get(tid) else False),
                                task_map.get(tid),
                            )
                            for tid in groups[label]
                        ),
                    }
                    for month in months:
                        section_vals['budget_cy_%s' % month] = month_sum[month]
                    section = existing_sections.get(label)
                    if section:
                        section.write(section_vals)
                        used_section_ids.add(section.id)
                    else:
                        ProgressLine.create(section_vals)
                    seq += 10
                for tid in groups[label]:
                    src = task_map.get(tid)
                    task = src.task_id if src else False
                    start, end, due = ProgressLine._dates_from_task(task)
                    vals = {
                        'mis_id': rec.id,
                        'sequence': seq,
                        'display_type': False,
                        'name': task.name if task else False,
                        'task_id': tid,
                        'scope_name': ProgressLine._scope_name_from_task(task),
                        'task_status': rec._budget_task_status_label(task) if task else '',
                        'user_id': task.user_id.id if task and task.user_id else False,
                        'date_start': start,
                        'date_end': end,
                        'date_deadline': due,
                        'task_contract_amount': ProgressLine._cont_amount_from_task(task, src),
                    }
                    for month in months:
                        vals['budget_cy_%s' % month] = buckets[tid][month]
                    current = existing_data.get(tid)
                    if current:
                        current.write(vals)
                    else:
                        ProgressLine.create(vals)
                    seq += 10
            unused_sections = ProgressLine.browse()
            for name, line in existing_sections.items():
                if line.id not in used_section_ids:
                    unused_sections |= line
            if unused_sections:
                unused_sections.unlink()
            rec._refresh_in_progress_section_amounts()
            rec.invalidate_cache(['in_progress_line_ids'])

    def read(self, fields=None, load='_classic_read'):
        income_seed_fields = (
            'income_budget_line_ids',
            'income_actual_cy_line_ids',
            'income_actual_ly_line_ids',
            'income_payment_cyp_line_ids',
            'income_budget_cy_line_ids',
            'in_progress_line_ids',
            'customer_line_ids',
        )
        if (
            self
            and not self.env.context.get('cpa_skip_income_seed_reentry')
            and fields
            and any(name in fields for name in income_seed_fields)
            and hasattr(self, '_erp_seed_income_from_related_open_tasks')
        ):
            self.with_context(cpa_skip_income_seed_reentry=True)._erp_seed_income_from_related_open_tasks()
            if hasattr(self, '_erp_unhide_budget_task_rows'):
                self.with_context(cpa_skip_income_seed_reentry=True)._erp_unhide_budget_task_rows()
        if (
            self
            and not self.env.context.get('cpa_skip_in_progress_rebuild')
            and fields
            and 'in_progress_line_ids' in fields
        ):
            self.with_context(
                cpa_skip_in_progress_rebuild=True,
            )._rebuild_in_progress_notebook_lines()
        dues_fields = ('income_dues_line_ids', 'expense_dues_line_ids')
        if (
            self
            and not self.env.context.get('cpa_skip_dues_club')
            and (not fields or any(name in fields for name in dues_fields))
        ):
            self.with_context(cpa_skip_dues_club=True)._ensure_dues_client_sections()
        if (
            self
            and not self.env.context.get('cpa_skip_customer_rebuild')
            and fields
            and 'customer_line_ids' in fields
        ):
            stale = self.filtered(
                lambda rec: any(line.display_type for line in rec.customer_line_ids)
            )
            if stale:
                stale.with_context(
                    cpa_skip_customer_rebuild=True,
                )._rebuild_customer_notebook_lines()
        amc_fields = ('income_amc_line_ids', 'expense_amc_line_ids')
        if (
            self
            and not self.env.context.get('cpa_skip_amc_ensure')
            and (not fields or any(name in fields for name in amc_fields))
        ):
            self.with_context(cpa_skip_amc_ensure=True)._ensure_amc_income_lines()
        return super().read(fields, load=load)

    def _refresh_in_progress_section_amounts(self):
        """Section row months = sum of the task rows under it."""
        ProgressLine = self.env['budget.in.progress.line']
        months = ProgressLine._month_keys
        for rec in self:
            current = False
            members = ProgressLine.browse()
            lines = rec.in_progress_line_ids.sorted(lambda l: (l.sequence or 0, l.id or 0))

            def flush():
                if not current:
                    return
                vals = {}
                for month in months:
                    total = sum(
                        getattr(member, 'budget_cy_%s' % month) or 0.0
                        for member in members
                    )
                    vals['budget_cy_%s' % month] = total
                vals['task_contract_amount'] = sum(
                    member.task_contract_amount or 0.0
                    for member in members
                )
                current.write(vals)

            for line in lines:
                if line.display_type:
                    flush()
                    current = line
                    members = ProgressLine.browse()
                    continue
                members |= line
            flush()

    def action_ensure_in_progress_notebook(self):
        """Fill In Progress tab from Income task lines when empty or stale."""
        self.ensure_one()
        old = (
            tuple(sorted(
                (line.task_id.id, line.date_start, line.date_end, line.date_deadline,
                 round(line.budget_cy_total or 0.0, 0))
                for line in self.in_progress_line_ids if line.task_id
            )),
            tuple(
                (line.name or '', round(line.budget_cy_total or 0.0, 0))
                for line in self.in_progress_line_ids if line.display_type
            ),
            self.budget_line_group_by or '',
        )
        self._rebuild_in_progress_notebook_lines()
        new = (
            tuple(sorted(
                (line.task_id.id, line.date_start, line.date_end, line.date_deadline,
                 round(line.budget_cy_total or 0.0, 0))
                for line in self.in_progress_line_ids if line.task_id
            )),
            tuple(
                (line.name or '', round(line.budget_cy_total or 0.0, 0))
                for line in self.in_progress_line_ids if line.display_type
            ),
            self.budget_line_group_by or '',
        )
        if old == new:
            return False
        return self.with_context(
            cpa_budget_force_open_page='budget_in_progress',
            cpa_budget_keep_notebook=1,
        )._action_reload_budget_form()

    def action_ensure_customer_notebook(self):
        """Fill Customers tab from Income lines when it is empty or stale."""
        self.ensure_one()
        old = (
            tuple(sorted(
                (line.actual_cy_partner.id, round(line.budget_cy_total or 0.0, 0))
                for line in self.customer_line_ids if line.actual_cy_partner
            )),
            tuple(
                (line.name or '', round(line.budget_cy_total or 0.0, 0))
                for line in self.customer_line_ids if line.display_type
            ),
        )
        self._rebuild_customer_notebook_lines()
        new = (
            tuple(sorted(
                (line.actual_cy_partner.id, round(line.budget_cy_total or 0.0, 0))
                for line in self.customer_line_ids if line.actual_cy_partner
            )),
            tuple(
                (line.name or '', round(line.budget_cy_total or 0.0, 0))
                for line in self.customer_line_ids if line.display_type
            ),
        )
        if old == new:
            return False
        return self.with_context(
            cpa_budget_force_open_page='budget_customers',
            cpa_budget_keep_notebook=1,
        )._action_reload_budget_form()

    def action_summary_drill_to_client(self, partner_id, kind='income'):
        """Summary row click → Income tab grouped by client, that client expanded."""
        self.ensure_one()
        partner_id = int(partner_id or 0)
        partner = self.env['res.partner'].browse(partner_id) if partner_id else False
        label = (
            (partner.display_name or partner.name)
            if partner else _('No Client')
        )
        target_page = 'budget_expense' if kind == 'expense' else 'budget_income'
        self.with_context(skip_income_freq_reorg=True).write({
            'budget_line_group_by': 'client',
            'budget_fold': True,
            'show_budget_detail_lines': False,
            'show_budget_sections': True,
            'budget_keyword_search': False,
            'budget_ui_notebook_page': target_page,
            'budget_panel_focus': 'both',
        })
        self.with_context(skip_income_freq_reorg=True)._reorganize_budget_lines_by_group()
        return self.with_context(
            cpa_budget_force_open_page=target_page,
            cpa_budget_expand_section=label,
        )._action_reload_budget_form()

    def action_toggle_budget_sections(self):
        """Show / hide section header rows."""
        for rec in self:
            rec.show_budget_sections = not rec.show_budget_sections
            # Always keep at least one visible layer.
            if not rec.show_budget_sections and not rec.show_budget_detail_lines:
                rec.show_budget_detail_lines = True
        return self._action_reload_budget_form()

    def action_toggle_budget_detail_lines(self):
        """Expand / collapse detail lines under sections (default = clubbed sections only)."""
        for rec in self:
            rec.show_budget_detail_lines = not rec.show_budget_detail_lines
            if rec.show_budget_detail_lines and not rec.show_budget_sections:
                rec.show_budget_sections = True
        return self._action_reload_budget_form()

    def load_ledgers(self):
        Account = self.env['account.account']
        for rec in self:
            if rec.is_ledger_loaded:
                continue

            income_accounts = Account.search(Account._forecast_ledger_domain('income'))
            existing_income_accounts = rec.income_budget_line_ids.mapped('actual_cy_account.id')
            for account in income_accounts:
                if account.id not in existing_income_accounts:
                    self.env['income.mis.budget.line'].create({
                        'sequence': (len(rec.income_budget_line_ids) + 1) * 10,
                        'actual_cy_account': account.id,
                        'mis_id': rec.id,
                    })

            expense_accounts = Account.search(Account._forecast_ledger_domain('expense'))
            existing_expense_accounts = rec.expense_budget_line_ids.mapped('actual_cy_account.id')
            for account in expense_accounts:
                if account.id not in existing_expense_accounts:
                    self.env['expense.mis.budget.line'].create({
                        'sequence': (len(rec.expense_budget_line_ids) + 1) * 10,
                        'actual_cy_account': account.id,
                        'mis_id': rec.id,
                    })

    def clean_ledgers(self):
        for rec in self:
            rec.allocation_line_ids.unlink()
            rec.forecast_line.unlink()
            rec.forecast_line_expense.unlink()
            rec.income_budget_line_ids.unlink()
            rec.expense_budget_line_ids.unlink()
            rec.customer_line_ids.unlink()
            rec.vendor_line_ids.unlink()

    def _check_ledger_loaded(self):
        Account = self.env['account.account']
        for rec in self:
            income_accounts = Account.search_count(Account._forecast_ledger_domain('income'))
            expense_accounts = Account.search_count(Account._forecast_ledger_domain('expense'))
            rec.is_ledger_loaded = (
                    len(rec.income_budget_line_ids) >= income_accounts
                    and len(rec.expense_budget_line_ids) >= expense_accounts
            )

    def _get_col_name(self, period_type, month_key):
        if period_type == 'cy':
            return 'actual_%s_%s' % (period_type, month_key)
        if period_type == 'cyp':
            return 'payment_%s_%s' % (period_type, month_key)
        return False

    def _get_budget_month_pair(self):
        self.ensure_one()
        current_month = self.forecast_mon_cy or MONTH_KEYS[fields.Date.context_today(self).month - 1]
        current_index = MONTH_KEYS.index(current_month)
        next_month = MONTH_KEYS[current_index + 1] if current_index < len(MONTH_KEYS) - 1 else False
        return current_month, next_month

    def _load_forecast_budget_values(self):
        for rec in self:
            current_month, next_month = rec._get_budget_month_pair()
            for line in rec.income_budget_line_ids.filtered(lambda l: not l.display_type and l.actual_cy_account):
                forecast_income = rec.forecast_line.filtered(
                    lambda l: not l.display_type and l.income_account_id == line.actual_cy_account)[:1]
                if forecast_income:
                    forecast_income.write({
                        'income_cy': getattr(line, 'budget_cy_%s' % current_month, 0.0),
                        'income_nm': getattr(line, 'budget_cy_%s' % next_month, 0.0) if next_month else 0.0,
                    })
            for line in rec.expense_budget_line_ids.filtered(lambda l: not l.display_type and l.actual_cy_account):
                forecast_expense = rec.forecast_line_expense.filtered(
                    lambda l: not l.display_type and l.expense_account_id == line.actual_cy_account)[:1]
                if forecast_expense:
                    forecast_expense.write({
                        'expense_cy': getattr(line, 'budget_cy_%s' % current_month, 0.0),
                        'expense_nm': getattr(line, 'budget_cy_%s' % next_month, 0.0) if next_month else 0.0,
                    })

    def _set_forecast_income(self, col_name):
        for rec in self:
            for line in rec.income_budget_line_ids:
                amount = getattr(line, col_name, 0.0)
                forecast_income = rec.forecast_line.filtered(lambda l: l.income_account_id == line.actual_cy_account)[
                    :1]
                if forecast_income:
                    if 'payment_cyp' in col_name:
                        forecast_income.income_cyp = amount
                    elif 'actual_cy' in col_name:
                        forecast_income.income_cy = amount

    def _set_forecast_expense(self, col_name):
        for rec in self:
            for line in rec.expense_budget_line_ids:
                amount = getattr(line, col_name, 0.0)
                forecast_expense = rec.forecast_line_expense.filtered(
                    lambda l: l.expense_account_id == line.actual_cy_account)[:1]
                if forecast_expense:
                    if 'payment_cyp' in col_name:
                        forecast_expense.expense_cyp = amount
                    elif 'actual_cy' in col_name:
                        forecast_expense.expense_cy = amount

    def _set_forecast_partner(self, col_name, forecast_type):
        for rec in self:
            budget_lines = rec.customer_line_ids if forecast_type == 'customer' else rec.vendor_line_ids
            forecast_lines = rec.forecast_line_customer if forecast_type == 'customer' else rec.forecast_line_vendor
            for line in budget_lines:
                amount = getattr(line, col_name, 0.0)
                partner_id = line.actual_cy_partner
                forecast_line = forecast_lines.filtered(lambda l: l.partner_id == partner_id)[:1]
                if forecast_line:
                    if 'actual_cy' in col_name:
                        forecast_line.cy = amount
                    elif 'payment_cyp' in col_name:
                        forecast_line.cyp = amount

    @api.onchange('forecast_mon_cy')
    def get_month_cy(self):
        for rec in self:
            rec.forecast_mon_cyp = rec.forecast_mon_cy
            rec.forecast_line._refresh_section_lines()
            rec.forecast_line_expense._refresh_section_lines()

    @api.onchange('forecast_mon_cyp')
    def get_month_cyp(self):
        for rec in self:
            rec.forecast_line._refresh_section_lines()
            rec.forecast_line_expense._refresh_section_lines()

    def action_load_forecast_line(self):
        self.ensure_one()
        if not self.forecast_line and not self.forecast_line_expense:
            self._seed_forecast_sample_lines()
        self.forecast_line._refresh_section_lines()
        self.forecast_line_expense._refresh_section_lines()
        return True

    def action_open_forecast_allocations(self):
        self.ensure_one()
        return {
            'name': 'Forecast Allocations',
            'type': 'ir.actions.act_window',
            'res_model': 'forecast.line.allocation',
            'view_mode': 'tree,form',
            'target': 'current',
            'domain': [('mis_id', '=', self.id)],
            'context': {'default_mis_id': self.id},
        }

    def _visible_lines(self, lines):
        return lines.filtered(
            lambda line: getattr(line, 'display_type', False) == 'line_section' or getattr(line, 'has_values',
                                                                                           False)).sorted('sequence')

    def _build_forecast_section_html(self):
        self.ensure_one()

        def collect_sections(lines, opening_field, cm_field, nm_field, net_field):
            sections = []
            current = None
            allocated_field = 'income_allocated_amount' if lines._name == 'forecast.line.income' else 'expense_allocated_amount'
            pending_field = 'income_pending_amount' if lines._name == 'forecast.line.income' else 'expense_pending_amount'
            grand = {'opening': 0.0, 'cm': 0.0, 'nm': 0.0, 'pm': 0.0, 'net': 0.0, 'allocated': 0.0, 'pending': 0.0}
            for line in lines.sorted('sequence'):
                if line.display_type == 'line_section':
                    if current:
                        sections.append(current)
                    current = {
                        'code': (line.name or '').split('-')[0].strip() or 'SECT',
                        'name': line.line_name or line.name or 'Section',
                        'opening': 0.0,
                        'cm': 0.0,
                        'nm': 0.0,
                        'pm': 0.0,
                        'net': 0.0,
                        'allocated': 0.0,
                        'pending': 0.0,
                    }
                    continue
                if not line.has_values:
                    continue
                if not current:
                    current = {
                        'code': 'SECT',
                        'name': line.section_name or 'Unsectioned',
                        'opening': 0.0,
                        'cm': 0.0,
                        'nm': 0.0,
                        'pm': 0.0,
                        'net': 0.0,
                        'allocated': 0.0,
                        'pending': 0.0,
                    }
                current['opening'] += getattr(line, opening_field)
                current['cm'] += getattr(line, cm_field)
                current['nm'] += getattr(line, nm_field)
                current['pm'] += getattr(line, 'income_cyp' if lines._name == 'forecast.line.income' else 'expense_cyp')
                current['net'] += getattr(line, net_field)
                current['allocated'] += getattr(line, allocated_field)
                current['pending'] += getattr(line, pending_field)
                grand['opening'] += getattr(line, opening_field)
                grand['cm'] += getattr(line, cm_field)
                grand['nm'] += getattr(line, nm_field)
                grand['pm'] += getattr(line, 'income_cyp' if lines._name == 'forecast.line.income' else 'expense_cyp')
                grand['net'] += getattr(line, net_field)
                grand['allocated'] += getattr(line, allocated_field)
                grand['pending'] += getattr(line, pending_field)
            if current:
                sections.append(current)
            return grand, sections

        def render_block(title, grand, sections):
            rows = []
            for index, section in enumerate(sections, start=1):
                rows.append(
                    """
                    <tr class="cpa_forecast_section_total">
                        <td>%s</td>
                        <td>%s</td>
                        <td></td>
                        <td></td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td></td>
                    </tr>
                    """ % (
                        index,
                        html_escape(section['name']),
                        section['opening'],
                        section['cm'],
                        section['nm'],
                        section['pm'],
                        section['net'],
                        section['allocated'],
                        section['pending'],
                    )
                )
            rows.append(
                """
                <tr class="cpa_forecast_grand">
                    <td>0</td>
                    <td>TOTAL</td>
                    <td></td>
                    <td></td>
                    <td class="text-right">%.0f</td>
                    <td class="text-right">%.0f</td>
                    <td class="text-right">%.0f</td>
                    <td class="text-right">%.0f</td>
                    <td class="text-right">%.0f</td>
                    <td class="text-right">%.0f</td>
                    <td class="text-right">%.0f</td>
                    <td></td>
                </tr>
                """ % (grand['opening'], grand['cm'], grand['nm'], grand['pm'], grand['net'], grand['allocated'],
                       grand['pending'])
            )
            return """
            <div class="cpa_summary_block">
                <h3>%s</h3>
                <table class="table table-sm table-bordered cpa_summary_table">
                    <colgroup>
                        <col class="cpa_col_sr"/>
                        <col class="cpa_col_name"/>
                        <col class="cpa_col_ledger"/>
                        <col class="cpa_col_partner"/>
                        <col class="cpa_col_amt"/>
                        <col class="cpa_col_amt"/>
                        <col class="cpa_col_amt"/>
                        <col class="cpa_col_amt"/>
                        <col class="cpa_col_amt"/>
                        <col class="cpa_col_amt"/>
                        <col class="cpa_col_amt"/>
                        <col class="cpa_col_note"/>
                    </colgroup>
                    <thead>
                        <tr>
                            <th>Sr.</th>
                            <th>Name</th>
                            <th>Ledger</th>
                            <th>Partner</th>
                            <th>Opening</th>
                            <th>CM</th>
                            <th>NM</th>
                            <th>PM</th>
                            <th>Net Due</th>
                            <th>Allocated</th>
                            <th>Pending</th>
                            <th>Note</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
            """ % (title, ''.join(rows))

        income_grand, income_sections = collect_sections(
            self.forecast_line, 'income_opening', 'income_cy', 'income_nm', 'income_net_bln'
        )
        expense_grand, expense_sections = collect_sections(
            self.forecast_line_expense, 'expense_opening', 'expense_cy', 'expense_nm', 'expense_net_bln'
        )
        return '<div class="cpa_summary_wrapper">%s%s</div>' % (
            render_block('Forecast Income Summary', income_grand, income_sections),
            render_block('Forecast Expense Summary', expense_grand, expense_sections),
        )

    def _collect_forecast_sections(self, lines, field_map):
        sections = []
        current = None
        grand = {
            'opening': 0.0,
            'cm': 0.0,
            'nm': 0.0,
            'pm': 0.0,
            'net': 0.0,
            'allocated': 0.0,
            'pending': 0.0,
        }
        allocated_field = field_map['allocated']
        for line in lines.sorted('sequence'):
            if line.display_type == 'line_section':
                if current:
                    sections.append(current)
                current = {
                    'code': (line.name or '').split('-')[0].strip() or 'SECT',
                    'name': line.line_name or line.name or 'Section',
                    'opening': 0.0,
                    'cm': 0.0,
                    'nm': 0.0,
                    'pm': 0.0,
                    'net': 0.0,
                    'allocated': 0.0,
                    'pending': 0.0,
                    'rows': [],
                }
                continue
            if not line.has_values:
                continue
            if not current:
                current = {
                    'code': 'SECT',
                    'name': line.section_name or 'Unsectioned',
                    'opening': 0.0,
                    'cm': 0.0,
                    'nm': 0.0,
                    'pm': 0.0,
                    'net': 0.0,
                    'allocated': 0.0,
                    'pending': 0.0,
                    'rows': [],
                }
            account = line.income_account_id if lines._name == 'forecast.line.income' else line.expense_account_id
            row = {
                'sr': line.sequence,
                'name': line.line_name or line.name or '',
                'ledger': account.display_name or '',
                'partner': line.partner_id.display_name or '',
                'opening': getattr(line, field_map['opening']),
                'cm': getattr(line, field_map['cm']),
                'nm': getattr(line, field_map['nm']),
                'pm': getattr(line, field_map['pm']),
                'net': getattr(line, field_map['net']),
                'allocated': getattr(line, allocated_field),
                'pending': getattr(line, field_map['pending']),
                'note': line.allocation_note or '',
            }
            current['rows'].append(row)
            for key in ('opening', 'cm', 'nm', 'pm', 'net', 'allocated', 'pending'):
                current[key] += row[key]
                grand[key] += row[key]
        if current:
            sections.append(current)
        return grand, sections

    def _build_forecast_dashboard_html(self):
        self.ensure_one()

        income_grand, income_sections = self._collect_forecast_sections(self.forecast_line, {
            'opening': 'income_opening',
            'cm': 'income_cy',
            'nm': 'income_nm',
            'pm': 'income_cyp',
            'net': 'income_net_bln',
            'allocated': 'income_allocated_amount',
            'pending': 'income_pending_amount',
        })
        expense_grand, expense_sections = self._collect_forecast_sections(self.forecast_line_expense, {
            'opening': 'expense_opening',
            'cm': 'expense_cy',
            'nm': 'expense_nm',
            'pm': 'expense_cyp',
            'net': 'expense_net_bln',
            'allocated': 'expense_allocated_amount',
            'pending': 'expense_pending_amount',
        })

        def card(label, value, tone):
            return """
            <div class="cpa_fd_card cpa_fd_%s">
                <div class="cpa_fd_card_label">%s</div>
                <div class="cpa_fd_card_value">%.0f</div>
            </div>
            """ % (tone, html_escape(label), value)

        def summary_table(title, grand, sections):
            rows = [
                """
                <tr class="cpa_fd_grand">
                    <td>0</td>
                    <td>GRAND TOTAL</td>
                    <td></td>
                    <td></td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td></td>
                </tr>
                """ % (grand['opening'], grand['cm'], grand['nm'], grand['pm'], grand['net'], grand['allocated'],
                       grand['pending'])
            ]
            rows.extend(
                """
                <tr class="cpa_fd_section_row">
                    <td>%s</td>
                    <td>%s</td>
                    <td></td>
                    <td></td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td class="cpa_fd_num">%.0f</td>
                    <td></td>
                </tr>
                """ % (
                    index,
                    html_escape(section['name']),
                    section['opening'],
                    section['cm'],
                    section['nm'],
                    section['pm'],
                    section['net'],
                    section['allocated'],
                    section['pending'],
                )
                for index, section in enumerate(sections, start=1)
            )
            return """
            <div class="cpa_fd_panel">
                <div class="cpa_fd_panel_head">%s</div>
                <table class="cpa_fd_table cpa_fd_summary_table">
                    <thead>
                        <tr>
                            <th>Sr.</th>
                            <th>Name</th>
                            <th>Ledger</th>
                            <th>Partner</th>
                            <th class="cpa_fd_num">Opening</th>
                            <th class="cpa_fd_num">CM</th>
                            <th class="cpa_fd_num">NM</th>
                            <th class="cpa_fd_num">PM</th>
                            <th class="cpa_fd_num">Net Due</th>
                            <th class="cpa_fd_num">Allocated</th>
                            <th class="cpa_fd_num">Pending</th>
                            <th>Note</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
            """ % (html_escape(title), ''.join(rows))

        def detail_block(title, sections):
            details = []
            max_net = max([abs(section['net']) for section in sections] + [1.0])
            for index, section in enumerate(sections, start=1):
                rows = ''.join(
                    """
                    <tr>
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td class="cpa_fd_num">%.0f</td>
                        <td class="cpa_fd_num">%.0f</td>
                        <td class="cpa_fd_num">%.0f</td>
                        <td class="cpa_fd_num">%.0f</td>
                        <td class="cpa_fd_num">%.0f</td>
                        <td class="cpa_fd_num">%.0f</td>
                        <td class="cpa_fd_num">%.0f</td>
                        <td>%s</td>
                    </tr>
                    """ % (
                        row['sr'],
                        html_escape(row['name']),
                        html_escape(row['ledger']),
                        html_escape(row['partner']),
                        row['opening'],
                        row['cm'],
                        row['nm'],
                        row['pm'],
                        row['net'],
                        row['allocated'],
                        row['pending'],
                        html_escape(row['note']),
                    )
                    for row in section['rows']
                ) or '<tr><td colspan="12">No rows</td></tr>'
                bar_width = min(100, max(8, int((abs(section['net']) / max_net) * 100)))
                details.append(
                    """
                    <details class="cpa_fd_group" %s>
                        <summary class="cpa_fd_group_head">
                            <span class="cpa_fd_group_code">%s</span>
                            <span class="cpa_fd_group_title">%s</span>
                            <span class="cpa_fd_group_bar"><span style="width:%s%%"></span></span>
                            <span class="cpa_fd_group_value">Opening %.0f</span>
                            <span class="cpa_fd_group_value">CM %.0f</span>
                            <span class="cpa_fd_group_value">NM %.0f</span>
                            <span class="cpa_fd_group_value">Net %.0f</span>
                        </summary>
                        <div class="cpa_fd_group_body">
                            <table class="cpa_fd_table">
                                <thead>
                                    <tr>
                                        <th>Sr.</th>
                                        <th>Description</th>
                                        <th>Ledger</th>
                                        <th>Partner</th>
                                        <th class="cpa_fd_num">Opening</th>
                                        <th class="cpa_fd_num">CM</th>
                                        <th class="cpa_fd_num">NM</th>
                                        <th class="cpa_fd_num">PM</th>
                                        <th class="cpa_fd_num">Net Due</th>
                                        <th class="cpa_fd_num">Allocated</th>
                                        <th class="cpa_fd_num">Pending</th>
                                        <th>Note</th>
                                    </tr>
                                </thead>
                                <tbody>%s</tbody>
                                <tfoot>
                                    <tr class="cpa_fd_group_total">
                                        <td colspan="4">Total Amount</td>
                                        <td class="cpa_fd_num">%.0f</td>
                                        <td class="cpa_fd_num">%.0f</td>
                                        <td class="cpa_fd_num">%.0f</td>
                                        <td class="cpa_fd_num">%.0f</td>
                                        <td class="cpa_fd_num">%.0f</td>
                                        <td class="cpa_fd_num">%.0f</td>
                                        <td class="cpa_fd_num">%.0f</td>
                                        <td></td>
                                    </tr>
                                </tfoot>
                            </table>
                        </div>
                    </details>
                    """ % (
                        'open="open"' if index == 1 else '',
                        html_escape(section['code']),
                        html_escape(section['name']),
                        bar_width,
                        section['opening'],
                        section['cm'],
                        section['nm'],
                        section['net'],
                        rows,
                        section['opening'],
                        section['cm'],
                        section['nm'],
                        section['pm'],
                        section['net'],
                        section['allocated'],
                        section['pending'],
                    )
                )
            return """
            <div class="cpa_fd_panel">
                <div class="cpa_fd_panel_head">%s</div>
                <div class="cpa_fd_groups">%s</div>
            </div>
            """ % (html_escape(title), ''.join(details) or '<div class="cpa_fd_empty">No section data.</div>')

        return """
        <div class="cpa_fd_root">
            <div class="cpa_fd_hero">
                <div>
                    <div class="cpa_fd_eyebrow">Forecast Dashboard</div>
                    <h2 class="cpa_fd_title">%s</h2>
                    <div class="cpa_fd_subtitle">Month: %s</div>
                </div>
            </div>
            <div class="cpa_fd_card_grid">
                %s
                %s
                %s
                %s
            </div>
            %s
            %s
            %s
            %s
        </div>
        """ % (
            html_escape(self.name or 'Forecast'),
            html_escape(dict(MONTHS).get(self.forecast_mon_cy, '')),
            card('Income Net Due', income_grand['net'], 'warm'),
            card('Income Pending', income_grand['pending'], 'cool'),
            card('Expense Net Due', expense_grand['net'], 'warm'),
            card('Expense Pending', expense_grand['pending'], 'cool'),
            summary_table('Forecast Income Summary', income_grand, income_sections),
            summary_table('Forecast Expense Summary', expense_grand, expense_sections),
            detail_block('Forecast Income Details', income_sections),
            detail_block('Forecast Expense Details', expense_sections),
        )

    def _build_forecast_allocation_html(self):
        self.ensure_one()

        def render_block(title, lines, line_type):
            rows = []
            for index, line in enumerate(lines.sorted('sequence'), start=1):
                if line.display_type:
                    continue
                account = line.income_account_id if line_type == 'income' else line.expense_account_id
                allocated = line.income_allocated_amount if line_type == 'income' else line.expense_allocated_amount
                pending = line.income_pending_amount if line_type == 'income' else line.expense_pending_amount
                net_due = line.income_net_bln if line_type == 'income' else line.expense_net_bln
                opening = line.income_opening if line_type == 'income' else line.expense_opening
                cm_value = line.income_cy if line_type == 'income' else line.expense_cy
                nm_value = line.income_nm if line_type == 'income' else line.expense_nm
                pm_value = line.income_cyp if line_type == 'income' else line.expense_cyp
                rows.append(
                    """
                    <tr class="cpa_forecast_base_row">
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td class="text-right">%.0f</td>
                        <td>%s</td>
                    </tr>
                    """ % (
                        index,
                        html_escape(line.line_name or line.name or ''),
                        html_escape(account.display_name or ''),
                        html_escape(line.partner_id.display_name or ''),
                        opening,
                        cm_value,
                        nm_value,
                        pm_value,
                        net_due,
                        allocated,
                        pending,
                        html_escape(line.allocation_note or ''),
                    )
                )
                allocations = line.income_allocation_ids if line_type == 'income' else line.expense_allocation_ids
                running_pending = net_due
                for allocation in allocations.sorted('id'):
                    counterparty = allocation.expense_line_id if line_type == 'income' else allocation.income_line_id
                    running_pending = max(running_pending - allocation.amount, 0.0)
                    rows.append(
                        """
                        <tr class="cpa_forecast_allocation_subrow">
                            <td></td>
                            <td class="cpa_forecast_allocation_name">Allocation - %s</td>
                            <td></td>
                            <td></td>
                            <td></td>
                            <td></td>
                            <td></td>
                            <td></td>
                            <td class="text-right">%.0f</td>
                            <td class="text-right">%.0f</td>
                            <td class="text-right">%.0f</td>
                            <td>%s</td>
                        </tr>
                        """ % (
                            html_escape(counterparty.line_name or counterparty.name or ''),
                            net_due,
                            allocation.amount,
                            running_pending,
                            html_escape(allocation.note or ''),
                        )
                    )
            if not rows:
                rows.append('<tr><td colspan="12">No forecast rows found.</td></tr>')
            return """
            <div class="cpa_summary_block">
                <h3>%s</h3>
                <table class="table table-sm table-bordered cpa_summary_table">
                    <thead>
                        <tr>
                            <th>Sr.</th>
                            <th>Name</th>
                            <th>Ledger</th>
                            <th>Partner</th>
                            <th>Opening</th>
                            <th>CM</th>
                            <th>NM</th>
                            <th>PM</th>
                            <th>Net Due</th>
                            <th>Allocated</th>
                            <th>Pending</th>
                            <th>Note</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
            """ % (html_escape(title), ''.join(rows))

        return '<div class="cpa_summary_wrapper">%s%s</div>' % (
            render_block('Forecast Income Allocations', self.forecast_line, 'income'),
            render_block('Forecast Expense Allocations', self.forecast_line_expense, 'expense'),
        )

    def _build_export_workbook(self, sheet_mode=None):
        self.ensure_one()
        try:
            import xlsxwriter
        except ImportError as exc:
            raise UserError('xlsxwriter is required to export Excel files.') from exc

        # Match form palette (cpabooks_erp_services.css section / title greens)
        color_section_bg = '#1E3A2F'
        color_section_fg = '#E8F5E9'
        color_title_bg = '#1E3A2F'
        color_title_fg = '#FFFFFF'
        color_header_bg = '#2E7D4F'
        color_header_fg = '#FFFFFF'
        color_row_bg = '#FFFFFF'
        color_row_alt = '#F4F7F5'
        color_border = '#B0BEC5'

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        title_fmt = workbook.add_format({
            'bold': True,
            'font_color': color_title_fg,
            'bg_color': color_title_bg,
            'font_size': 14,
        })
        header_fmt = workbook.add_format({
            'bold': True,
            'font_color': color_header_fg,
            'bg_color': color_header_bg,
            'border': 1,
            'border_color': color_border,
            'align': 'center',
            'valign': 'vcenter',
        })
        text_fmt = workbook.add_format({
            'border': 1,
            'border_color': color_border,
            'bg_color': color_row_bg,
        })
        text_alt_fmt = workbook.add_format({
            'border': 1,
            'border_color': color_border,
            'bg_color': color_row_alt,
        })
        amount_fmt = workbook.add_format({
            'border': 1,
            'border_color': color_border,
            'bg_color': color_row_bg,
            'num_format': '#,##0',
            'align': 'right',
        })
        amount_alt_fmt = workbook.add_format({
            'border': 1,
            'border_color': color_border,
            'bg_color': color_row_alt,
            'num_format': '#,##0',
            'align': 'right',
        })
        section_fmt = workbook.add_format({
            'bold': True,
            'font_color': color_section_fg,
            'bg_color': color_section_bg,
            'border': 1,
            'border_color': '#2E7D4F',
        })
        section_amount_fmt = workbook.add_format({
            'bold': True,
            'font_color': color_section_fg,
            'bg_color': color_section_bg,
            'border': 1,
            'border_color': '#2E7D4F',
            'num_format': '#,##0',
            'align': 'right',
        })

        month_order = self._budget_month_order()

        def _cell_amount(value):
            if value is False or value is None or value == '':
                return None
            try:
                return float(value)
            except (TypeError, ValueError):
                return None

        def write_sheet(sheet_name, headers, rows, amount_start=6):
            """rows: list of dicts {values: [...], is_section: bool}."""
            sheet = workbook.add_worksheet(sheet_name[:31])
            title = self.name or 'MIS Budget'
            if len(headers) > 1:
                sheet.merge_range(0, 0, 0, len(headers) - 1, title, title_fmt)
            else:
                sheet.write(0, 0, title, title_fmt)
            for col, header in enumerate(headers):
                sheet.write(2, col, header, header_fmt)
            for row_idx, row in enumerate(rows, start=3):
                values = row.get('values') if isinstance(row, dict) else row
                is_section = bool(isinstance(row, dict) and row.get('is_section'))
                alt = (row_idx % 2) == 0
                for col_idx, value in enumerate(values):
                    is_amount = col_idx >= amount_start
                    if is_section:
                        fmt = section_amount_fmt if is_amount else section_fmt
                    elif is_amount:
                        fmt = amount_alt_fmt if alt else amount_fmt
                    else:
                        fmt = text_alt_fmt if alt else text_fmt
                    if is_amount:
                        amount = _cell_amount(value)
                        if amount is None:
                            sheet.write_blank(row_idx, col_idx, None, fmt)
                        else:
                            sheet.write_number(row_idx, col_idx, amount, fmt)
                    else:
                        sheet.write(row_idx, col_idx, value if value not in (False, None) else '', fmt)
            sheet.set_column(0, 0, 6)
            sheet.set_column(1, max(1, min(5, len(headers) - 1)), 18)
            if len(headers) > 6:
                sheet.set_column(6, len(headers) - 1, 10)
            sheet.freeze_panes(3, 2)

        def budget_rows(lines, account_field, prefix):
            rows = []
            for line in lines.sorted('sequence'):
                if getattr(line, 'is_dues_club_section', False):
                    continue
                if line.display_type == 'line_section':
                    values = [
                        line.sequence,
                        '',
                        '',
                        '',
                        '',
                        line.name or line.line_name or '',
                        '',
                    ]
                    for month in month_order:
                        values.append(getattr(line, '%s_%s' % (prefix, month)))
                    values.append(getattr(line, '%s_ytd' % prefix))
                    values.append(getattr(line, '%s_total' % prefix))
                    rows.append({'values': values, 'is_section': True})
                    continue
                if not line.has_values:
                    continue
                account = getattr(line, account_field)
                values = [
                    line.sequence,
                    account.display_name if account else (line.ledger_name_display or ''),
                    line.task_id.display_name if line.task_id else '',
                    line.task_inv_frequency or '',
                    line.task_contract_amount or '',
                    line.name or line.line_name or '',
                    line.partner_id.display_name or '',
                ]
                for month in month_order:
                    values.append(getattr(line, '%s_%s' % (prefix, month)))
                values.append(getattr(line, '%s_ytd' % prefix))
                values.append(getattr(line, '%s_total' % prefix))
                rows.append({'values': values, 'is_section': False})
            return rows

        month_headers = [m.upper() for m in month_order] + ['YTD', 'Total']
        budget_headers = [
            'Sr.', 'Ledger', 'Task Name', 'Inv. Frequency', 'Cont. Amount',
            'Description', 'Partner',
        ] + month_headers
        forecast_headers = [
            'Sr.', 'Name', 'Ledger', 'Partner', 'Opening', 'CM', 'NM', 'PM', 'Net Due', 'Pending',
        ]

        if sheet_mode in (None, 'all', 'actual_cy'):
            write_sheet(
                'Actual CY Income', budget_headers,
                budget_rows(self.income_budget_line_ids, 'actual_cy_account', 'actual_cy'))
            write_sheet(
                'Actual CY Expense', budget_headers,
                budget_rows(self.expense_budget_line_ids, 'actual_cy_account', 'actual_cy'))
        if sheet_mode in (None, 'all', 'actual_ly'):
            write_sheet(
                'Actual LY Income', budget_headers,
                budget_rows(self.income_budget_line_ids, 'actual_ly_account_id', 'actual_ly'))
            write_sheet(
                'Actual LY Expense', budget_headers,
                budget_rows(self.expense_budget_line_ids, 'actual_ly_account_id', 'actual_ly'))
        if sheet_mode in (None, 'all', 'payment_cyp'):
            write_sheet(
                'Payment CYP Income', budget_headers,
                budget_rows(self.income_budget_line_ids, 'payment_cyp_account', 'payment_cyp'))
            write_sheet(
                'Payment CYP Expense', budget_headers,
                budget_rows(self.expense_budget_line_ids, 'payment_cyp_account', 'payment_cyp'))
        if sheet_mode in (None, 'all', 'budget_cy'):
            write_sheet(
                'Budget CY Income', budget_headers,
                budget_rows(self.income_budget_line_ids, 'budget_cy_account', 'budget_cy'))
            write_sheet(
                'Budget CY Expense', budget_headers,
                budget_rows(self.expense_budget_line_ids, 'budget_cy_account', 'budget_cy'))
        if sheet_mode in (None, 'all', 'budget_ly'):
            write_sheet(
                'Budget LY Income', budget_headers,
                budget_rows(self.income_budget_line_ids, 'budget_ly_account', 'budget_ly'))
            write_sheet(
                'Budget LY Expense', budget_headers,
                budget_rows(self.expense_budget_line_ids, 'budget_ly_account', 'budget_ly'))

        if sheet_mode in (None, 'all', 'forecast_income'):
            write_sheet('Forecast Income', forecast_headers, [
                {'values': [
                    line.sequence, line.line_name or line.name or '',
                    line.income_account_id.display_name or '',
                    line.partner_id.display_name or '',
                    line.income_opening, line.income_cy, line.income_nm, line.income_cyp,
                    line.income_net_bln, line.income_pending_amount,
                ], 'is_section': False}
                for line in self.forecast_line.filtered(
                    lambda rec: not rec.display_type).sorted('sequence')
            ], amount_start=4)
        if sheet_mode in (None, 'all', 'forecast_expense'):
            write_sheet('Forecast Expense', forecast_headers, [
                {'values': [
                    line.sequence, line.line_name or line.name or '',
                    line.expense_account_id.display_name or '',
                    line.partner_id.display_name or '',
                    line.expense_opening, line.expense_cy, line.expense_nm, line.expense_cyp,
                    line.expense_net_bln, line.expense_pending_amount,
                ], 'is_section': False}
                for line in self.forecast_line_expense.filtered(
                    lambda rec: not rec.display_type).sorted('sequence')
            ], amount_start=4)
        if sheet_mode in (None, 'all', 'forecast_summary'):
            def summary_rows(lines, opening_field, cm_field, nm_field, net_field):
                data = []
                current = None
                totals = [0.0, 0.0, 0.0, 0.0]
                for line in lines.sorted('sequence'):
                    if line.display_type == 'line_section':
                        if current:
                            data.append(current)
                        current = [line.name or '', 0.0, 0.0, 0.0, 0.0]
                        continue
                    if not getattr(line, 'has_values', True):
                        continue
                    if not current:
                        current = [line.section_name or 'Section', 0.0, 0.0, 0.0, 0.0]
                    current[1] += getattr(line, opening_field) or 0.0
                    current[2] += getattr(line, cm_field) or 0.0
                    current[3] += getattr(line, nm_field) or 0.0
                    current[4] += getattr(line, net_field) or 0.0
                    totals[0] += getattr(line, opening_field) or 0.0
                    totals[1] += getattr(line, cm_field) or 0.0
                    totals[2] += getattr(line, nm_field) or 0.0
                    totals[3] += getattr(line, net_field) or 0.0
                if current:
                    data.append(current)
                return [[0, 'GRAND TOTAL', totals[0], totals[1], totals[2], totals[3]]] + [
                    [index, row[0], row[1], row[2], row[3], row[4]]
                    for index, row in enumerate(data, start=1)
                ]

            write_sheet(
                'Forecast Summary Income',
                ['Sr.', 'Section', 'Opening', 'CM', 'NM', 'Net Due'],
                [{'values': r, 'is_section': False} for r in summary_rows(
                    self.forecast_line, 'income_opening', 'income_cy', 'income_nm', 'income_net_bln'
                )],
                amount_start=2,
            )
            write_sheet(
                'Forecast Summary Expense',
                ['Sr.', 'Section', 'Opening', 'CM', 'NM', 'Net Due'],
                [{'values': r, 'is_section': False} for r in summary_rows(
                    self.forecast_line_expense, 'expense_opening', 'expense_cy',
                    'expense_nm', 'expense_net_bln'
                )],
                amount_start=2,
            )
        if sheet_mode in (None, 'all', 'allocations'):
            write_sheet('Allocations', ['Income', 'Expense', 'Amount', 'Note'], [
                {'values': [
                    line.income_line_id.name or '',
                    line.expense_line_id.name or '',
                    line.amount,
                    line.note or '',
                ], 'is_section': False}
                for line in self.allocation_line_ids.sorted('id')
            ], amount_start=2)

        workbook.close()
        return output.getvalue()

