# -*- coding: utf-8 -*-
from collections import Counter, defaultdict
from datetime import date
import base64
import io
import logging
import re

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape
from odoo.tools.sql import column_exists, table_exists

from .erp_document_payment_plan import FORECAST_PLAN_MAX_YEAR
from .project_task_stagger_type import STAGGER_BUDGET_INVOICE_MONTHS

_logger = logging.getLogger(__name__)


FORECAST_MONTH_KEYS = ["jul", "aug", "sep", "oct", "nov", "dec", "jan", "feb", "mar", "apr", "may", "jun"]
FORECAST_MONTH_NUM = {
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
}
FREQ_STEP_MONTHS = {
    "monthly": 1,
    "daily": 1,
    "quarterly": 3,
    "quarterly_4m": 4,
    "half_yearly": 6,
    "yearly": 12,
    "one_time": 12,
}

FREQ_RANK = {
    "monthly": 1,
    "quarterly": 2,
    "quarterly_4m": 3,
    "half_yearly": 4,
    "yearly": 5,
    "one_time": 6,
    "stagger_1": 7,
    "stagger_2": 8,
    "stagger_3": 9,
    "daily": 10,
}

TASK_STATUS_RANK = {
    "todo": 1,
    "in_progress": 2,
    "hold": 3,
    "done": 4,
    "undefined": 5,
    "other": 6,
    "cancelled": 7,
}


class ErpForecast(models.Model):
    _name = "erp.forecast"
    _description = "ERP Forecast"
    _order = "id desc"

    def init(self):
        cr = self.env.cr
        if table_exists(cr, "erp_forecast") and not column_exists(cr, "erp_forecast", "income_table_mode"):
            cr.execute(
                "ALTER TABLE erp_forecast ADD COLUMN IF NOT EXISTS income_table_mode varchar DEFAULT 'cpt'"
            )
            cr.execute(
                "UPDATE erp_forecast SET income_table_mode = 'cpt' WHERE income_table_mode IS NULL"
            )

    def _read(self, fields):
        fields = list(fields or [])
        skip_mode = (
            "income_table_mode" in fields
            and not column_exists(self.env.cr, "erp_forecast", "income_table_mode")
        )
        if skip_mode:
            self.init()
            skip_mode = not column_exists(self.env.cr, "erp_forecast", "income_table_mode")
        read_fields = [f for f in fields if not (skip_mode and f == "income_table_mode")]
        super()._read(read_fields)
        if skip_mode:
            field = self._fields["income_table_mode"]
            for rec in self:
                self.env.cache.set(rec, field, "cpt")

    name = fields.Char(required=True, default="New")
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related="company_id.currency_id", store=True, readonly=True)
    period_from = fields.Date(required=True, default=lambda self: self._default_period_from())
    period_to = fields.Date(required=True, default=lambda self: self._default_period_to())
    month_span = fields.Selection(
        [
            ("3", "3 Months"),
            ("6", "6 Months"),
            ("12", "12 Months"),
            ("dues", "Dues"),
            ("income_alloc", "Income Allocations"),
            ("expense_alloc", "Exp Allocations"),
        ],
        default="12",
        required=True,
    )
    frequency_view_mode = fields.Selection(
        [
            ("none", "None"),
            ("frequency", "Frequency"),
            ("status", "Status"),
            ("in_progress", "In Progress"),
            ("scope", "Scope"),
            ("expense_type", "Expenses Type"),
            ("client", "Clients"),
            ("project", "Projects"),
        ],
        default="none",
        required=True,
    )
    income_group_folded = fields.Boolean(default=False)
    income_hide_zero = fields.Boolean(default=False)
    income_table_mode = fields.Selection(
        [("cpt", "Income / CPT"), ("task", "Income / Task")],
        default="cpt",
        required=True,
    )
    income_tab_label = fields.Char(compute="_compute_income_tab_label")
    income_show_inactive_tasks = fields.Boolean(default=False)
    income_show_inactive_projects = fields.Boolean(default=False)
    income_show_excluded_projects = fields.Boolean(default=False)
    income_excluded_project_ids = fields.Many2many(
        "project.project",
        "erp_forecast_excluded_project_rel",
        "forecast_id",
        "project_id",
        string="Excluded Income Projects",
    )
    expense_show_excluded_projects = fields.Boolean(default=False)
    expense_excluded_project_ids = fields.Many2many(
        "project.project",
        "erp_forecast_excluded_expense_project_rel",
        "forecast_id",
        "project_id",
        string="Excluded Expense Projects",
    )
    expense_omitted_spt_ids = fields.Many2many(
        "erp.service.spt",
        "erp_forecast_omitted_spt_rel",
        "forecast_id",
        "spt_id",
        string="Omitted SPT Registers",
        help="SPT rows removed from this forecast; Load SPT will not bring them back.",
    )
    income_omitted_contract_ids = fields.Many2many(
        "erp.service.contract",
        "erp_forecast_omitted_contract_rel",
        "forecast_id",
        "contract_id",
        string="Omitted CPT Registers",
        help="CPT rows removed from this forecast; Load CPT/Task will not bring them back.",
    )
    income_omitted_task_ids = fields.Many2many(
        "project.task",
        "erp_forecast_omitted_task_rel",
        "forecast_id",
        "task_id",
        string="Omitted Tasks",
        help="Tasks removed from this forecast; Load Task will not bring them back.",
    )
    forecast_active_tab = fields.Selection(
        [("income", "Income"), ("expense", "Expenses")],
        default="income",
        required=True,
    )
    income_line_ids = fields.One2many(
        "erp.forecast.line",
        "forecast_id",
        string="Income Lines",
        domain=[("line_side", "=", "income"), ("line_visible", "=", True)],
        context={"default_line_side": "income"},
    )
    income_line_ids_3 = fields.One2many(related="income_line_ids", readonly=False)
    income_line_ids_6 = fields.One2many(related="income_line_ids", readonly=False)
    income_line_ids_12 = fields.One2many(related="income_line_ids", readonly=False)
    income_line_ids_dues = fields.One2many(related="income_line_ids", readonly=False)
    income_line_ids_alloc = fields.One2many(related="income_line_ids", readonly=False)
    expense_line_ids = fields.One2many(
        "erp.forecast.line",
        "forecast_id",
        string="Expense Lines",
        domain=[("line_side", "=", "expense"), ("line_visible", "=", True)],
        context={"default_line_side": "expense"},
    )
    expense_line_ids_3 = fields.One2many(related="expense_line_ids", readonly=False)
    expense_line_ids_6 = fields.One2many(related="expense_line_ids", readonly=False)
    expense_line_ids_12 = fields.One2many(related="expense_line_ids", readonly=False)
    expense_line_ids_dues = fields.One2many(related="expense_line_ids", readonly=False)
    expense_line_ids_alloc = fields.One2many(related="expense_line_ids", readonly=False)
    payment_plan_board_html = fields.Html(
        string="Payment Plan Board",
        compute="_compute_payment_plan_board_html",
        sanitize=False,
    )
    alloc_income_partner_ids = fields.Many2many(
        "res.partner",
        compute="_compute_alloc_partner_pools",
        string="Income Partners",
    )
    alloc_expense_partner_ids = fields.Many2many(
        "res.partner",
        compute="_compute_alloc_partner_pools",
        string="Expense Partners",
    )
    dues_month_key = fields.Char(compute="_compute_dues_month_fields")
    dues_month_label = fields.Char(compute="_compute_dues_month_fields")

    @api.model
    def _default_period_from(self):
        today = fields.Date.context_today(self)
        year = today.year if today.month >= 7 else today.year - 1
        return date(year, 7, 1)

    @api.model
    def _default_period_to(self):
        start = self._default_period_from()
        return date(start.year + 1, 6, 30)

    _SCOPE_PERIOD_TO_FREQ = {
        "month": "monthly",
        "quarter": "quarterly",
        "year": "yearly",
        "once": "one_time",
    }

    @api.model
    def _freq_from_scope_master(self, scope_invoice_freq, scope_period):
        """Inv. Frequency on Contract Scope (screenshot master), then default_invoice_frequency."""
        mapped = self._SCOPE_PERIOD_TO_FREQ.get(scope_period or "")
        if mapped:
            return mapped
        if scope_invoice_freq:
            return scope_invoice_freq
        return False

    @api.model
    def _forecast_freq_from_parts(self, task_freq, scope_invoice_freq, scope_period, contract_freq):
        """Forecast Inv. Frequency follows CPT when linked (not task period / task Inv. Freq.)."""
        if contract_freq:
            return contract_freq
        if task_freq:
            return task_freq
        scope_freq = self._freq_from_scope_master(scope_invoice_freq, scope_period)
        if scope_freq:
            return scope_freq
        return "monthly"

    @api.model
    def _forecast_freq(self, task, contract):
        task_freq = False
        if "cpabooks_shell_invoice_frequency" in task._fields:
            task_freq = task.cpabooks_shell_invoice_frequency
        scope = False
        if "contract_scope_id" in task._fields:
            scope = task.contract_scope_id
        scope_invoice = scope.default_invoice_frequency if scope else False
        scope_period = scope.default_task_period if scope else False
        contract_freq = False
        if contract and "invoice_frequency" in contract._fields:
            contract_freq = contract.invoice_frequency
        return self._forecast_freq_from_parts(task_freq, scope_invoice, scope_period, contract_freq)

    @api.model
    def _is_other_budget_type(self, task=None, task_type=None, project_type=None):
        """Others is not Income/Expense — keep it out of budget forecast tables."""
        if task is not None:
            task_type = task_type or getattr(task, "erp_task_type", False)
            project = task.project_id
            if project and not project_type:
                project_type = getattr(project, "erp_project_type", False)
        return task_type == "other" or project_type == "other"

    def _forecast_side(self):
        self.ensure_one()
        return self.forecast_active_tab or "income"

    @api.depends("income_table_mode")
    def _compute_income_tab_label(self):
        has_col = column_exists(self.env.cr, "erp_forecast", "income_table_mode")
        for forecast in self:
            mode = "cpt"
            if has_col:
                mode = forecast.income_table_mode or "cpt"
            if mode == "task":
                forecast.income_tab_label = _("Income / Task")
            else:
                forecast.income_tab_label = _("Income / CPT")

    def _side_line_records(self, data_only=False, side=None):
        self.ensure_one()
        side = side or self._forecast_side()
        recs = self.env["erp.forecast.line"].search(
            [("forecast_id", "=", self.id), ("line_side", "=", side)],
            order="sequence, id",
        )
        if data_only:
            recs = recs.filtered(lambda line: not line.display_type)
        return recs

    def _excluded_projects(self, side=None):
        self.ensure_one()
        side = side or self._forecast_side()
        if side == "expense":
            return self.expense_excluded_project_ids
        return self.income_excluded_project_ids

    def _show_excluded(self, side=None):
        self.ensure_one()
        side = side or self._forecast_side()
        if side == "expense":
            return bool(self.expense_show_excluded_projects)
        return bool(self.income_show_excluded_projects)

    @api.model
    def _month_key_from_date(self, invoice_date):
        for key, month_num in FORECAST_MONTH_NUM.items():
            if invoice_date.month == month_num:
                return key
        return False

    def _current_dues_month_key(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        if self.period_from and today < self.period_from:
            today = self.period_from
        elif self.period_to and today > self.period_to:
            today = self.period_to
        return self._month_key_from_date(today) or "jul"

    @api.depends("period_from", "period_to")
    def _compute_dues_month_fields(self):
        labels = {key: key.upper() for key in FORECAST_MONTH_KEYS}
        for rec in self:
            key = rec._current_dues_month_key() if rec.period_from else "jul"
            rec.dues_month_key = key
            rec.dues_month_label = labels.get(key, _("Current"))

    def _alloc_month_amount_by_partner(self, side):
        """Partner id → current-month amount on income or expense forecast lines."""
        self.ensure_one()
        amounts = {}
        if not self.id:
            return amounts
        key = self._current_dues_month_key()
        for line in self._side_line_records(data_only=True, side=side):
            if not line.partner_id:
                continue
            amount = getattr(line, "amount_%s" % key, 0.0) or 0.0
            if not amount:
                continue
            partner_id = line.partner_id.id
            amounts[partner_id] = amounts.get(partner_id, 0.0) + amount
        return amounts

    @api.depends(
        "income_line_ids.partner_id",
        "income_line_ids.display_type",
        "expense_line_ids.partner_id",
        "expense_line_ids.display_type",
        "period_from",
        "period_to",
    )
    def _compute_alloc_partner_pools(self):
        Partner = self.env["res.partner"]
        for rec in self:
            income_map = rec._alloc_month_amount_by_partner("income") if rec.id else {}
            expense_map = rec._alloc_month_amount_by_partner("expense") if rec.id else {}
            rec.alloc_income_partner_ids = Partner.browse(list(income_map.keys()))
            rec.alloc_expense_partner_ids = Partner.browse(list(expense_map.keys()))

    def _is_dues_like_span(self):
        self.ensure_one()
        return (self.month_span or "") in ("dues", "income_alloc", "expense_alloc")

    @api.model
    def _invoice_amount_for_frequency(self, contract, frequency):
        """Per-invoice amount for the selected frequency (not always Cont. Amount)."""
        if not contract:
            return 0.0
        freq = frequency or "monthly"
        if freq in ("monthly", "daily"):
            return contract.monthly_amount or contract.contract_amount or 0.0
        if freq in ("quarterly", "quarterly_4m") or freq in STAGGER_BUDGET_INVOICE_MONTHS:
            return contract.quarterly_amount or contract.contract_amount or 0.0
        if freq == "half_yearly":
            return contract.half_yearly_amount or contract.contract_amount or 0.0
        if freq in ("yearly", "one_time"):
            return contract.yearly_amount or contract.contract_amount or 0.0
        return contract.contract_amount or 0.0

    @api.model
    def _forecast_db_id(self, rec):
        """Integer DB id, including onchange NewId.origin. Never pass NewId to SQL."""
        if not rec:
            return False
        rid = rec.id
        if isinstance(rid, int):
            return rid
        origin = getattr(rid, "origin", False)
        return origin if isinstance(origin, int) else False

    @api.model
    def _task_is_sole_forecast_task_on_contract(self, task, contract):
        """True when no other active non-cancelled task shares this CPT."""
        task_id = self._forecast_db_id(task)
        contract_id = self._forecast_db_id(contract)
        if not task_id or not contract_id:
            return False
        self.env.cr.execute(
            """
            SELECT 1
              FROM project_task
             WHERE service_contract_id = %s
               AND id != %s
               AND active IS TRUE
               AND COALESCE(erp_task_status, '') <> 'cancelled'
             LIMIT 1
            """,
            [contract_id, task_id],
        )
        return not self.env.cr.fetchone()

    @api.model
    def _invoice_amount_from_task(self, task, frequency, contract=None):
        """Task is source. CPT is used only when this is the sole billed task."""
        amount = getattr(task, "service_amount", 0.0) or 0.0
        if amount:
            return amount
        freq = frequency or "monthly"
        if freq in ("monthly", "daily"):
            amount = getattr(task, "service_monthly_amount", 0.0) or 0.0
        elif freq in ("quarterly", "quarterly_4m") or freq in STAGGER_BUDGET_INVOICE_MONTHS:
            amount = getattr(task, "service_quarterly_amount", 0.0) or 0.0
        elif freq == "half_yearly":
            monthly = getattr(task, "service_monthly_amount", 0.0) or 0.0
            amount = monthly * 6.0 if monthly else 0.0
        elif freq in ("yearly", "one_time"):
            amount = getattr(task, "service_yearly_amount", 0.0) or 0.0
        sole = contract and self._task_is_sole_forecast_task_on_contract(task, contract)
        if amount:
            return amount if sole else 0.0
        if sole:
            return self._invoice_amount_for_frequency(contract, freq)
        return 0.0

    @api.model
    def _invoice_amount_from_row(self, row, frequency):
        if not row:
            return 0.0
        freq = frequency or "monthly"
        if freq in ("monthly", "daily"):
            return row.get("contract_amount") or row.get("monthly_amount") or 0.0
        if freq in ("quarterly", "quarterly_4m") or freq in STAGGER_BUDGET_INVOICE_MONTHS:
            return row.get("quarterly_amount") or row.get("contract_amount") or 0.0
        if freq == "half_yearly":
            return row.get("half_yearly_amount") or row.get("contract_amount") or 0.0
        if freq in ("yearly", "one_time"):
            return row.get("yearly_amount") or row.get("contract_amount") or 0.0
        return row.get("contract_amount") or 0.0

    @api.model
    def _invoice_amount_from_task_sql(
        self, freq, service_amount, monthly, quarterly, yearly, crow, allow_contract=True
    ):
        if service_amount:
            return service_amount
        freq = freq or "monthly"
        if freq in ("monthly", "daily") and monthly:
            return monthly
        if (freq in ("quarterly", "quarterly_4m") or freq in STAGGER_BUDGET_INVOICE_MONTHS) and quarterly:
            return quarterly
        if freq == "half_yearly" and monthly:
            return monthly * 6.0
        if freq in ("yearly", "one_time") and yearly:
            return yearly
        if allow_contract:
            return self._invoice_amount_from_row(crow, freq)
        return 0.0

    @api.model
    def _date_on_year(self, source, year):
        try:
            return source.replace(year=year)
        except ValueError:
            return date(year, source.month, 28)

    @api.model
    def _reset_expired_contract_to_current_year(self, contract):
        """Expired contracts only: keep month/day, move to current year, term = 1 year."""
        if not contract:
            return False
        today = fields.Date.context_today(self)
        expiry = contract.contract_expiry_date
        start = contract.contract_start_date
        if expiry and expiry >= today:
            return False
        if not expiry and start and start.year >= today.year:
            return False
        start = start or today
        new_start = self._date_on_year(start, today.year)
        new_end = new_start + relativedelta(years=1) - relativedelta(days=1)
        if new_end < today:
            new_start = new_start + relativedelta(years=1)
            new_end = new_start + relativedelta(years=1) - relativedelta(days=1)
        contract.with_context(skip_forecast_line_sync=True).write({
            "contract_start_date": new_start,
            "contract_expiry_date": new_end,
        })
        return True

    @api.model
    def _normalized_term_end(self, start, end=None):
        Contract = self.env["erp.service.contract"]
        if not start:
            return False
        start = fields.Date.to_date(start)
        if not end:
            return Contract._one_year_end(start)
        return Contract._normalize_term_end(start, fields.Date.to_date(end))

    @api.model
    def _iter_invoice_dates(self, frequency, start, end):
        """Yield invoice dates from start through an inclusive 1-year term."""
        if not start:
            return
        start = fields.Date.to_date(start)
        end = self._normalized_term_end(start, end)
        if frequency in STAGGER_BUDGET_INVOICE_MONTHS:
            return
        step = FREQ_STEP_MONTHS.get(frequency or "monthly", 1)
        cursor = start
        guard = 0
        while cursor <= end and guard < 24:
            # Yearly invoices on the start month (inside the FY). Coverage+1 month
            # pushed yearly after contract end, so the Income row looked deleted.
            if frequency in ("yearly", "one_time", "half_yearly") or step <= 1:
                invoice_date = cursor
            else:
                coverage_end = cursor + relativedelta(months=step) - relativedelta(days=1)
                invoice_date = coverage_end.replace(day=1) + relativedelta(months=1)
            yield invoice_date
            cursor = cursor + relativedelta(months=step)
            guard += 1

    @api.model
    def _calendar_year_month_vals(self, amount, frequency, start, end):
        """Month amounts keyed by calendar year (2026 Jul–Dec, 2027 Jan–Jun, …)."""
        year_map = defaultdict(lambda: {month: 0.0 for month in FORECAST_MONTH_KEYS})
        if not amount or not start:
            return year_map
        start = fields.Date.to_date(start)
        end = self._normalized_term_end(start, end)
        for year in range(start.year, end.year + 1):
            year_map[year]
        if frequency in STAGGER_BUDGET_INVOICE_MONTHS:
            for month in STAGGER_BUDGET_INVOICE_MONTHS[frequency]:
                month_num = FORECAST_MONTH_NUM.get(month) or 1
                year = start.year if month_num >= start.month else start.year + 1
                if date(year, month_num, 1) <= end:
                    year_map[year][month] = amount
            return year_map
        for invoice_date in self._iter_invoice_dates(frequency, start, end):
            key = self._month_key_from_date(invoice_date)
            if key:
                year_map[invoice_date.year][key] = amount
        return year_map

    @api.model
    def _month_vals_from_frequency(self, amount, frequency, start=None, end=None, period_from=None, period_to=None):
        """Place per-invoice amount on invoice months inside the forecast year.

        Monthly: 12 months from contract start.
        Quarterly: 4 invoices, each in the month after a 3-month coverage
        (e.g. start 18 Mar → Jul, Oct, Jan, Apr).
        Half yearly: 2 months. Yearly: 1 month.
        """
        vals = {"amount_%s" % month: 0.0 for month in FORECAST_MONTH_KEYS}
        if not amount:
            return vals
        if frequency == "one_time":
            invoice_date = start or period_from
            if invoice_date:
                invoice_date = fields.Date.to_date(invoice_date)
            if period_from and invoice_date and invoice_date < fields.Date.to_date(period_from):
                invoice_date = fields.Date.to_date(period_from)
            if period_to and invoice_date and invoice_date > fields.Date.to_date(period_to):
                return vals
            if invoice_date:
                key = self._month_key_from_date(invoice_date)
                if key:
                    vals["amount_%s" % key] = amount
            else:
                vals["amount_%s" % FORECAST_MONTH_KEYS[0]] = amount
            return vals
        if frequency in STAGGER_BUDGET_INVOICE_MONTHS:
            for month in STAGGER_BUDGET_INVOICE_MONTHS[frequency]:
                key = "amount_%s" % month
                if key in vals:
                    vals[key] = amount
            return vals
        step = FREQ_STEP_MONTHS.get(frequency or "monthly", 1)
        if not start:
            for idx, month in enumerate(FORECAST_MONTH_KEYS):
                if idx % step == 0:
                    vals["amount_%s" % month] = amount
            return vals
        placed = False
        for invoice_date in self._iter_invoice_dates(frequency, start, end):
            in_period = (not period_from or invoice_date >= period_from) and (
                not period_to or invoice_date <= period_to
            )
            if in_period:
                key = self._month_key_from_date(invoice_date)
                if key:
                    vals["amount_%s" % key] = amount
                    placed = True
        if not placed and amount:
            fallback = start or period_from
            if period_from and fallback and fallback < fields.Date.to_date(period_from):
                fallback = period_from
            if period_to and fallback and fallback > fields.Date.to_date(period_to):
                fallback = period_from or fallback
            key = self._month_key_from_date(fallback) if fallback else FORECAST_MONTH_KEYS[0]
            if key:
                vals["amount_%s" % key] = amount
        return vals

    @api.model
    def _forecast_line_vals_from_task(self, task, contract, forecast=None):
        contract = contract or self.env["erp.service.contract"]
        freq = self._forecast_freq(task, contract)
        amount = self._invoice_amount_from_task(task, freq, contract)
        start = False
        end = False
        if "cpabooks_shell_contract_start" in task._fields:
            start = task.cpabooks_shell_contract_start
        if "cpabooks_shell_contract_expiry" in task._fields:
            end = task.cpabooks_shell_contract_expiry
        if not start and contract:
            start = contract.contract_start_date
        if not end and contract:
            end = contract.contract_expiry_date
        period_from = forecast.period_from if forecast else False
        period_to = forecast.period_to if forecast else False
        vals = {
            "task_id": task.id,
            "partner_id": (
                (task.erp_vendor_partner_id.id if task.erp_vendor_partner_id else False)
                if getattr(task, "erp_task_type", "income") == "expense"
                else (task.partner_id.id if "partner_id" in task._fields and task.partner_id else False)
            ),
            "invoice_frequency": freq,
            "contract_amount": amount or 0.0,
            "est_hours_freq": (
                (getattr(task, "planned_hours", 0.0) or 0.0)
                or (
                    task.contract_scope_id.est_hours_freq
                    if "contract_scope_id" in task._fields and task.contract_scope_id
                    else 0.0
                )
                or 0.0
            ),
            "avl_time_monthly": 0.0,
            "assigned_user_id": task.user_id.id if task.user_id else False,
            "line_side": "expense" if getattr(task, "erp_task_type", "income") == "expense" else "income",
            "task_status": getattr(task, "erp_task_status", False) or "other",
        }
        vals.update(self._month_vals_from_frequency(
            amount or 0.0,
            freq,
            start=start,
            end=end,
            period_from=period_from,
            period_to=period_to,
        ))
        return vals

    def _forecast_sql_contract_map(self, contract_ids):
        """CPT amount/date rows; expired terms roll to the current year (Reload Task / Load CPT)."""
        contract_map = {}
        if not contract_ids:
            return contract_map
        today = fields.Date.context_today(self)
        cr = self.env.cr
        cr.execute(
            """
            SELECT id, invoice_frequency, monthly_amount, quarterly_amount,
                   half_yearly_amount, yearly_amount, contract_amount,
                   contract_start_date, contract_expiry_date
            FROM erp_service_contract
            WHERE id IN %s
            """,
            [tuple(contract_ids)],
        )
        for row in cr.fetchall():
            contract_map[row[0]] = {
                "invoice_frequency": row[1],
                "monthly_amount": row[2] or 0.0,
                "quarterly_amount": row[3] or 0.0,
                "half_yearly_amount": row[4] or 0.0,
                "yearly_amount": row[5] or 0.0,
                "contract_amount": row[6] or 0.0,
                "contract_start_date": row[7],
                "contract_expiry_date": row[8],
            }
        date_groups = {}
        for cid, crow in contract_map.items():
            expiry = crow["contract_expiry_date"]
            start = crow["contract_start_date"]
            if expiry and expiry >= today:
                continue
            if not expiry and start and start.year >= today.year:
                continue
            start = start or today
            new_start = self._date_on_year(start, today.year)
            new_end = new_start + relativedelta(years=1) - relativedelta(days=1)
            if new_end < today:
                new_start = new_start + relativedelta(years=1)
                new_end = new_start + relativedelta(years=1) - relativedelta(days=1)
            date_groups.setdefault((new_start, new_end), []).append(cid)
            crow["contract_start_date"] = new_start
            crow["contract_expiry_date"] = new_end
        uid = self.env.uid
        for (new_start, new_end), ids in date_groups.items():
            cr.execute(
                """
                UPDATE erp_service_contract
                   SET contract_start_date = %s,
                       contract_expiry_date = %s,
                       write_uid = %s,
                       write_date = (now() AT TIME ZONE 'UTC')
                 WHERE id IN %s
                """,
                [new_start, new_end, uid, tuple(ids)],
            )
        return contract_map

    def action_load_task(self):
        """Load every income task; group by Scope. Amounts/freq from the task, not CPT."""
        self.ensure_one()
        cr = self.env.cr
        sql = """
            SELECT t.id,
                   CASE WHEN COALESCE(t.erp_task_type, 'income') = 'expense'
                        THEN COALESCE(t.erp_vendor_partner_id, t.partner_id)
                        ELSE t.partner_id END,
                   t.service_contract_id,
                   t.cpabooks_shell_invoice_frequency, t.service_amount,
                   t.service_monthly_amount, t.service_quarterly_amount, t.service_yearly_amount,
                   s.default_invoice_frequency, s.default_task_period,
                   COALESCE(t.erp_task_type, 'income'), t.project_id,
                   COALESCE(p.erp_project_type, 'income'),
                   COALESCE(t.erp_task_status, 'other'),
                   COALESCE(t.planned_hours, 0),
                   COALESCE(s.est_hours_freq, 0),
                   t.user_id
            FROM project_task t
            LEFT JOIN project_project p ON p.id = t.project_id
            LEFT JOIN erp_service_contract_scope s ON s.id = t.contract_scope_id
            WHERE (t.company_id IS NULL OR t.company_id = %s)
              AND COALESCE(t.erp_task_status, '') <> 'cancelled'
              AND CASE
                    WHEN t.project_id IS NULL OR COALESCE(p.active, true) THEN
                        (%s OR COALESCE(t.active, true))
                    ELSE %s
                  END
        """
        excluded_income = set(self.income_excluded_project_ids.ids)
        excluded_expense = set(self.expense_excluded_project_ids.ids)
        show_excl_income = bool(self.income_show_excluded_projects)
        show_excl_expense = bool(self.expense_show_excluded_projects)
        params = [
            self.company_id.id,
            bool(self.income_show_inactive_tasks),
            bool(self.income_show_inactive_projects),
        ]
        sql += " ORDER BY t.id"
        cr.execute(sql, params)
        task_rows = cr.fetchall()
        contract_ids = tuple({row[2] for row in task_rows if row[2]})
        contract_map = self._forecast_sql_contract_map(contract_ids)
        paid_by_task = {
            line.task_id.id: line.amount_paid
            for line in self.env["erp.forecast.line"].search([
                ("forecast_id", "=", self.id),
                ("display_type", "=", False),
                ("amount_paid", "!=", 0),
            ])
            if line.task_id
        }
        alloc_by_task = {
            line.task_id.id: {
                "alloc_partner_id": line.alloc_partner_id.id if line.alloc_partner_id else False,
                "amount_allocated": line.amount_allocated or 0.0,
            }
            for line in self.env["erp.forecast.line"].search([
                ("forecast_id", "=", self.id),
                ("display_type", "=", False),
            ])
            if line.task_id and (line.alloc_partner_id or line.amount_allocated)
        }
        saved_links = []
        for link in self.env["erp.forecast.alloc.link"].search([("forecast_id", "=", self.id)]):
            income_task = link.income_line_id.task_id.id if link.income_line_id.task_id else False
            expense_task = link.expense_line_id.task_id.id if link.expense_line_id.task_id else False
            if income_task and expense_task:
                saved_links.append({
                    "income_task_id": income_task,
                    "expense_task_id": expense_task,
                    "amount": link.amount or 0.0,
                })
        vals_list = []
        empty_contract = {}
        fill_freq_ids = {}
        fill_hours_ids = defaultdict(list)
        seq_by_side = {"income": 10, "expense": 10}
        sr_by_side = {"income": 1, "expense": 1}
        omitted_tasks = set(self.income_omitted_task_ids.ids)
        for (
            task_id,
            partner_id,
            contract_id,
            task_freq,
            service_amount,
            monthly_amount,
            quarterly_amount,
            yearly_amount,
            scope_invoice_freq,
            scope_period,
            task_type,
            project_id,
            project_type,
            task_status,
            planned_hours,
            scope_est_hours,
            assigned_user_id,
        ) in task_rows:
            if task_id in omitted_tasks:
                continue
            task_type = task_type or "income"
            project_type = project_type or "income"
            if self._is_other_budget_type(task_type=task_type, project_type=project_type):
                continue
            if task_type == "expense":
                continue
            line_side = "income"
            if project_id:
                if line_side == "income" and not show_excl_income and project_id in excluded_income:
                    continue
                if line_side == "expense" and not show_excl_expense and project_id in excluded_expense:
                    continue
            crow = contract_map.get(contract_id) if contract_id else empty_contract
            freq = self._forecast_freq_from_parts(
                task_freq, scope_invoice_freq, scope_period, False
            )
            amount = self._invoice_amount_from_task_sql(
                freq,
                service_amount or 0.0,
                monthly_amount or 0.0,
                quarterly_amount or 0.0,
                yearly_amount or 0.0,
                crow,
                allow_contract=False,
            )
            row_vals = {
                "forecast_id": self.id,
                "task_id": task_id,
                "contract_id": contract_id or False,
                "partner_id": partner_id or False,
                "invoice_frequency": freq,
                "contract_amount": amount or 0.0,
                "line_side": line_side,
                "sequence": seq_by_side[line_side],
                "line_sr": sr_by_side[line_side],
                "line_selected": False,
                "task_status": task_status or "other",
                "est_hours_freq": (planned_hours or 0.0) or (scope_est_hours or 0.0),
                "assigned_user_id": assigned_user_id or False,
                "avl_time_monthly": 0.0,
            }
            est_hours = row_vals["est_hours_freq"]
            if est_hours and not (planned_hours or 0.0):
                fill_hours_ids[est_hours].append(task_id)
            seq_by_side[line_side] += 10
            sr_by_side[line_side] += 1
            row_vals.update(self._month_vals_from_frequency(
                amount or 0.0,
                freq,
                start=crow.get("contract_start_date") if crow else False,
                end=crow.get("contract_expiry_date") if crow else False,
                period_from=self.period_from,
                period_to=self.period_to,
            ))
            paid = paid_by_task.get(task_id)
            if paid:
                row_vals["amount_paid"] = paid
            saved_alloc = alloc_by_task.get(task_id)
            if saved_alloc:
                if saved_alloc.get("alloc_partner_id"):
                    row_vals["alloc_partner_id"] = saved_alloc["alloc_partner_id"]
                if saved_alloc.get("amount_allocated"):
                    row_vals["amount_allocated"] = saved_alloc["amount_allocated"]
            vals_list.append(row_vals)
        if fill_freq_ids:
            uid = self.env.uid
            for freq_key, ids in fill_freq_ids.items():
                if not ids:
                    continue
                cr.execute(
                    """
                    UPDATE project_task
                       SET cpabooks_shell_invoice_frequency = %s,
                           write_uid = %s,
                           write_date = (now() AT TIME ZONE 'UTC')
                     WHERE id IN %s
                    """,
                    [freq_key, uid, tuple(ids)],
                )
        if fill_hours_ids:
            uid = self.env.uid
            for hours, ids in fill_hours_ids.items():
                if not ids:
                    continue
                cr.execute(
                    """
                    UPDATE project_task
                       SET planned_hours = %s,
                           write_uid = %s,
                           write_date = (now() AT TIME ZONE 'UTC')
                     WHERE id IN %s
                       AND COALESCE(planned_hours, 0) = 0
                    """,
                    [hours, uid, tuple(ids)],
                )
        self.env["erp.forecast.line"].search([
            ("forecast_id", "=", self.id),
            ("line_side", "=", "income"),
        ]).unlink()
        if vals_list:
            self.env["erp.forecast.line"].create(vals_list)
        if saved_links:
            self._restore_alloc_links(saved_links)
        else:
            self._backfill_alloc_links()
        self.income_table_mode = "task"
        self._reorganize_by_scope(side="income")
        self.frequency_view_mode = "scope"
        self.income_group_folded = False
        self._sync_line_visibility()
        return self._forecast_stay_on_form()

    def action_load_cpt(self):
        """Clone L4 CPT Cont. Regi into Income: one row per CPT. Never create CPT from tasks."""
        self.ensure_one()
        cr = self.env.cr
        cr.execute(
            """
            SELECT c.id,
                   c.customer_id,
                   COALESCE(c.cpabooks_shell_label, c.name),
                   c.source_project_id,
                   c.assigned_user_id
            FROM erp_service_contract c
            WHERE (c.company_id IS NULL OR c.company_id = %s)
              AND COALESCE(c.active, true)
              AND COALESCE(c.contract_status, '') <> 'cancelled'
            ORDER BY c.id
            """,
            [self.company_id.id],
        )
        cpt_rows = cr.fetchall()
        if not cpt_rows:
            raise UserError(_(
                "No CPT Cont. Regi found for this company.\n"
                "Create L4 CPT Cont. Regi (AMC) first, then try Load CPT again."
            ))
        contract_ids = tuple(row[0] for row in cpt_rows)
        contract_map = self._forecast_sql_contract_map(contract_ids)
        cr.execute(
            """
            SELECT t.service_contract_id, t.id,
                   CASE WHEN COALESCE(t.erp_task_type, 'income') = 'expense'
                        THEN COALESCE(t.erp_vendor_partner_id, t.partner_id)
                        ELSE t.partner_id END,
                   COALESCE(t.erp_task_type, 'income'), t.project_id,
                   COALESCE(p.erp_project_type, 'income'),
                   COALESCE(t.erp_task_status, 'other'),
                   COALESCE(t.planned_hours, 0),
                   t.user_id
            FROM project_task t
            LEFT JOIN project_project p ON p.id = t.project_id
            WHERE t.service_contract_id IN %s
              AND COALESCE(t.active, true)
              AND COALESCE(t.erp_task_status, '') <> 'cancelled'
            ORDER BY t.service_contract_id, t.id
            """,
            [contract_ids],
        )
        tasks_by_contract = defaultdict(list)
        for row in cr.fetchall():
            tasks_by_contract[row[0]].append({
                "task_id": row[1],
                "partner_id": row[2],
                "task_type": row[3] or "income",
                "project_type": row[5] or "income",
                "project_id": row[4],
                "task_status": row[6] or "other",
                "planned_hours": row[7] or 0.0,
                "assigned_user_id": row[8],
            })
        excluded_income = set(self.income_excluded_project_ids.ids)
        show_excl_income = bool(self.income_show_excluded_projects)
        paid_by_task = {
            line.task_id.id: line.amount_paid
            for line in self.env["erp.forecast.line"].search([
                ("forecast_id", "=", self.id),
                ("display_type", "=", False),
                ("amount_paid", "!=", 0),
            ])
            if line.task_id
        }
        alloc_by_task = {
            line.task_id.id: {
                "alloc_partner_id": line.alloc_partner_id.id if line.alloc_partner_id else False,
                "amount_allocated": line.amount_allocated or 0.0,
            }
            for line in self.env["erp.forecast.line"].search([
                ("forecast_id", "=", self.id),
                ("display_type", "=", False),
            ])
            if line.task_id and (line.alloc_partner_id or line.amount_allocated)
        }
        saved_links = []
        for link in self.env["erp.forecast.alloc.link"].search([("forecast_id", "=", self.id)]):
            income_task = link.income_line_id.task_id.id if link.income_line_id.task_id else False
            expense_task = link.expense_line_id.task_id.id if link.expense_line_id.task_id else False
            if income_task and expense_task:
                saved_links.append({
                    "income_task_id": income_task,
                    "expense_task_id": expense_task,
                    "amount": link.amount or 0.0,
                })
        omitted_cpt = set(self.income_omitted_contract_ids.ids)
        vals_list = []
        seq = 10
        sr = 1
        for (
            contract_id,
            customer_id,
            cpt_label,
            source_project_id,
            assigned_user_id,
        ) in cpt_rows:
            if contract_id in omitted_cpt:
                continue
            crow = contract_map.get(contract_id) or {}
            freq = crow.get("invoice_frequency") or "monthly"
            amount = self._invoice_amount_from_row(crow, freq)
            candidates = [
                row for row in tasks_by_contract.get(contract_id, [])
                if (row.get("task_type") or "income") != "expense"
                and not self._is_other_budget_type(
                    task_type=row.get("task_type") or "income",
                    project_type=row.get("project_type") or "income",
                )
            ]
            task_row = candidates[0] if candidates else {}
            project_id = task_row.get("project_id") or source_project_id
            if project_id and not show_excl_income and project_id in excluded_income:
                continue
            task_id = task_row.get("task_id") or False
            partner_id = task_row.get("partner_id") or customer_id or False
            row_vals = {
                "forecast_id": self.id,
                "task_id": task_id,
                "contract_id": contract_id,
                "name": (cpt_label or "").strip() or False,
                "partner_id": partner_id,
                "invoice_frequency": freq,
                "contract_amount": amount or 0.0,
                "line_side": "income",
                "sequence": seq,
                "line_sr": sr,
                "line_selected": False,
                "task_status": task_row.get("task_status") or "other",
                "est_hours_freq": task_row.get("planned_hours") or 0.0,
                "assigned_user_id": task_row.get("assigned_user_id") or assigned_user_id or False,
                "avl_time_monthly": 0.0,
                "line_visible": True,
            }
            seq += 10
            sr += 1
            row_vals.update(self._month_vals_from_frequency(
                amount or 0.0,
                freq,
                start=crow.get("contract_start_date") if crow else False,
                end=crow.get("contract_expiry_date") if crow else False,
                period_from=self.period_from,
                period_to=self.period_to,
            ))
            if task_id:
                paid = paid_by_task.get(task_id)
                if paid:
                    row_vals["amount_paid"] = paid
                saved_alloc = alloc_by_task.get(task_id)
                if saved_alloc:
                    if saved_alloc.get("alloc_partner_id"):
                        row_vals["alloc_partner_id"] = saved_alloc["alloc_partner_id"]
                    if saved_alloc.get("amount_allocated"):
                        row_vals["amount_allocated"] = saved_alloc["amount_allocated"]
            vals_list.append(row_vals)
        if not vals_list:
            raise UserError(_(
                "No CPT Cont. Regi could be loaded.\n"
                "They may be excluded projects or Other budget type."
            ))
        switching = self.income_table_mode != "cpt"
        if switching:
            self.env["erp.forecast.line"].search([
                ("forecast_id", "=", self.id),
                ("line_side", "=", "income"),
            ]).unlink()
            self.env["erp.forecast.line"].create(vals_list)
        else:
            self._upsert_forecast_income_cpt_lines(vals_list)
        if saved_links:
            self._restore_alloc_links(saved_links)
        else:
            self._backfill_alloc_links()
        self.income_table_mode = "cpt"
        self._reorganize_by_frequency(side="income")
        self.frequency_view_mode = "frequency"
        self.income_group_folded = False
        self._sync_line_visibility()
        return self._forecast_stay_on_form()

    def _forecast_stay_on_form(self):
        """Keep the Forecast form after Load CPT/Task (do not jump to the list)."""
        self.ensure_one()
        form = self.env.ref("co_erp_tally.view_erp_forecast_form", raise_if_not_found=False)
        views = [(form.id, "form")] if form else [(False, "form")]
        return {
            "type": "ir.actions.act_window",
            "name": self.display_name or _("Forecast"),
            "res_model": "erp.forecast",
            "res_id": self.id,
            "view_mode": "form",
            "views": views,
            "target": "current",
            "context": {
                "forecast_active_tab": "income",
            },
        }

    def _upsert_forecast_income_cpt_lines(self, vals_list):
        """One Income row per L4 CPT. Update existing CPT; add new CPT; drop extra task rows."""
        self.ensure_one()
        Line = self.env["erp.forecast.line"]
        existing = Line.search([
            ("forecast_id", "=", self.id),
            ("line_side", "=", "income"),
            ("display_type", "=", False),
        ])
        by_cpt = {}
        for line in existing:
            cid = line.contract_id.id if line.contract_id else 0
            if cid and cid not in by_cpt:
                by_cpt[cid] = line
        keep_ids = set()
        to_create = []
        for vals in vals_list:
            cid = vals.get("contract_id") or 0
            rec = by_cpt.get(cid)
            if rec:
                rec.with_context(
                    skip_forecast_line_sync=True,
                    skip_forecast_visibility=True,
                ).write({k: v for k, v in vals.items() if k != "forecast_id"})
                keep_ids.add(rec.id)
            else:
                to_create.append(vals)
        drop = existing.filtered(lambda l: l.id not in keep_ids)
        if drop:
            drop.unlink()
        if to_create:
            Line.create(to_create)

    def _upsert_forecast_income_lines(self, vals_list):
        """Update matching CPT/task rows; add new CPT or extra tasks. Do not wipe Income."""
        return self._upsert_forecast_income_cpt_lines(vals_list)

    def action_load_spt(self):
        """Load L1 SPT Register (Fixed Exp) into the Expenses tab — no tasks."""
        self.ensure_one()
        cr = self.env.cr
        cr.execute(
            """
            SELECT s.id,
                   s.partner_id,
                   s.name,
                   s.expense_name,
                   COALESCE(s.frequency, 'monthly'),
                   COALESCE(s.total_amount, 0),
                   COALESCE(s.monthly_amount, 0),
                   COALESCE(s.quarterly_amount, 0),
                   COALESCE(s.yearly_amount, 0),
                   s.start_date,
                   s.end_date,
                   s.responsible_user_id,
                   COALESCE(s.status, 'draft'),
                   COALESCE(et.name, '')
            FROM erp_service_spt s
            LEFT JOIN erp_service_expense_type et ON et.id = s.expense_type_id
            WHERE (s.company_id IS NULL OR s.company_id = %s)
              AND COALESCE(s.status, '') <> 'cancelled'
            ORDER BY s.id
            """,
            [self.company_id.id],
        )
        spt_rows = cr.fetchall()
        if not spt_rows:
            raise UserError(_(
                "No L1 SPT Register (Fixed Exp) found for this company.\n"
                "Create SPT registers first, then try Load SPT again."
            ))
        paid_by_spt = {
            line.spt_id.id: line.amount_paid
            for line in self.env["erp.forecast.line"].search([
                ("forecast_id", "=", self.id),
                ("line_side", "=", "expense"),
                ("display_type", "=", False),
                ("amount_paid", "!=", 0),
            ])
            if line.spt_id
        }
        vals_list = []
        seq = 10
        sr = 1
        for (
            spt_id,
            partner_id,
            spt_name,
            expense_name,
            freq,
            total_amount,
            monthly_amount,
            quarterly_amount,
            yearly_amount,
            start_date,
            end_date,
            user_id,
            status,
            expense_type_name,
        ) in spt_rows:
            freq = freq or "monthly"
            amount = self._invoice_amount_from_row(
                {
                    "invoice_frequency": freq,
                    "monthly_amount": monthly_amount or 0.0,
                    "quarterly_amount": quarterly_amount or 0.0,
                    "half_yearly_amount": 0.0,
                    "yearly_amount": yearly_amount or 0.0,
                    "contract_amount": total_amount or 0.0,
                },
                freq,
            )
            label = (
                (expense_name or "").strip()
                or (spt_name or "").strip()
                or (expense_type_name or "").strip()
                or _("SPT")
            )
            status_map = {
                "draft": "todo",
                "active": "in_progress",
                "on_hold": "hold",
                "done": "done",
                "cancelled": "cancelled",
            }
            row_vals = {
                "forecast_id": self.id,
                "task_id": False,
                "spt_id": spt_id,
                "contract_id": False,
                "name": label,
                "partner_id": partner_id or False,
                "invoice_frequency": freq,
                "contract_amount": amount or 0.0,
                "line_side": "expense",
                "sequence": seq,
                "line_sr": sr,
                "line_selected": False,
                "task_status": status_map.get(status, "other"),
                "est_hours_freq": 0.0,
                "assigned_user_id": user_id or False,
                "avl_time_monthly": 0.0,
            }
            seq += 10
            sr += 1
            row_vals.update(self._month_vals_from_frequency(
                amount or 0.0,
                freq,
                start=start_date,
                end=end_date,
                period_from=self.period_from,
                period_to=self.period_to,
            ))
            paid = paid_by_spt.get(spt_id)
            if paid:
                row_vals["amount_paid"] = paid
            vals_list.append(row_vals)
        omitted = set(self.expense_omitted_spt_ids.ids)
        Line = self.env["erp.forecast.line"]
        existing = {
            line.spt_id.id: line
            for line in Line.search([
                ("forecast_id", "=", self.id),
                ("line_side", "=", "expense"),
                ("display_type", "=", False),
                ("spt_id", "!=", False),
            ])
        }
        to_create = []
        for row_vals in vals_list:
            spt_id = row_vals.get("spt_id")
            if spt_id in omitted:
                continue
            current = existing.get(spt_id)
            if current:
                update = {key: val for key, val in row_vals.items() if key != "forecast_id"}
                current.write(update)
            else:
                to_create.append(row_vals)
        if to_create:
            Line.create(to_create)
        self._reorganize_by_frequency()
        self.frequency_view_mode = "frequency"
        self._sync_line_visibility()
        return True

    def _frequency_label(self, freq_key):
        selection = self.env["erp.forecast.line"]._fields["invoice_frequency"].selection or []
        return dict(selection).get(freq_key or "monthly", freq_key or _("Monthly"))

    def _client_label(self, line):
        partner = line._resolved_partner() if hasattr(line, "_resolved_partner") else line.partner_id
        if partner:
            return partner.display_name or partner.name
        if (line.line_side or self._forecast_side()) == "expense":
            return _("No Vendor Partner")
        return _("No Customer Partner")

    def _status_label(self, line):
        key = line.task_status or "other"
        selection = dict(self.env["erp.forecast.line"]._fields["task_status"].selection or [])
        return selection.get(key, key or _("Other"))

    def _project_label(self, line):
        task = line.task_id
        if task and task.project_id:
            return task.project_id.display_name or task.project_id.name
        return _("No Project")

    def _assignee_label(self, line):
        task = line.task_id
        user = task.user_id if task else False
        if user:
            return user.display_name or user.name
        return _("Unassigned")

    def _scope_label(self, line):
        task = line.task_id
        if task and "contract_scope_id" in task._fields and task.contract_scope_id:
            return task.contract_scope_id.display_name or task.contract_scope_id.name
        cpt = line.contract_id
        if cpt and "contract_scope_id" in cpt._fields and cpt.contract_scope_id:
            return cpt.contract_scope_id.display_name or cpt.contract_scope_id.name
        return _("No Scope")

    def _expense_type_label(self, line):
        if line.spt_id and line.spt_id.expense_type_id:
            return line.spt_id.expense_type_id.display_name or line.spt_id.expense_type_id.name
        task = line.task_id
        key = False
        if task and "erp_task_expense_type" in task._fields:
            key = task.erp_task_expense_type
        if key:
            selection = dict(task._fields["erp_task_expense_type"].selection or [])
            return selection.get(key, key)
        return _("No Expenses Type")

    def _section_rollup_vals(self, member_lines):
        vals = {
            "contract_amount": sum(line.contract_amount or 0.0 for line in member_lines),
            "est_hours_freq": sum(line.est_hours_freq or 0.0 for line in member_lines),
            "amount_paid": sum(line.amount_paid or 0.0 for line in member_lines),
            "amount_allocated": sum(line.amount_allocated or 0.0 for line in member_lines),
        }
        for month in FORECAST_MONTH_KEYS:
            vals["amount_%s" % month] = sum(getattr(line, "amount_%s" % month) or 0.0 for line in member_lines)
        return vals

    def _shown_group_members(self, members):
        """Keep every CPT/task row in the Income table; No Zero does not drop lines."""
        return list(members)

    def _remove_grouping_sections(self):
        self.ensure_one()
        self._side_line_records().filtered(lambda l: l.display_type == "line_section").unlink()
        data_lines = self._side_line_records(data_only=True)
        seq = 10
        for line in data_lines.sorted(
            key=lambda l: (
                FREQ_RANK.get(l.invoice_frequency or "monthly", 99),
                (l.task_id.name or "").lower(),
                l.id,
            )
        ):
            line.write({"sequence": seq, "section_name": False})
            seq += 10
        self._renumber_line_sr()
        return True

    def _reorganize_by_frequency(self, side=None):
        self.ensure_one()
        Line = self.env["erp.forecast.line"]
        data_lines = self._side_line_records(data_only=True, side=side)
        self._side_line_records(side=side).filtered(lambda l: l.display_type == "line_section").unlink()
        if not data_lines:
            return True
        groups = defaultdict(list)
        for line in data_lines:
            groups[line.invoice_frequency or "monthly"].append(line)
        seq = 10
        side = side or self._forecast_side()
        for freq in sorted(groups.keys(), key=lambda f: FREQ_RANK.get(f, 99)):
            members = sorted(groups[freq], key=lambda l: ((l.task_id.name or "").lower(), l.id))
            shown = self._shown_group_members(members)
            label = self._frequency_label(freq)
            section_vals = {
                "forecast_id": self.id,
                "display_type": "line_section",
                "line_side": side,
                "name": "%s (%s)" % (label, len(shown)),
                "invoice_frequency": freq,
                "sequence": seq,
            }
            section_vals.update(self._section_rollup_vals(shown))
            Line.create(section_vals)
            seq += 10
            for line in members:
                line.write({"sequence": seq, "section_name": label})
                seq += 10
        self._renumber_line_sr()
        return True

    def _reorganize_by_status(self):
        self.ensure_one()
        Line = self.env["erp.forecast.line"]
        data_lines = self._side_line_records(data_only=True)
        self._side_line_records().filtered(lambda l: l.display_type == "line_section").unlink()
        if not data_lines:
            return True
        groups = defaultdict(list)
        for line in data_lines:
            groups[line.task_status or "other"].append(line)
        seq = 10
        side = self._forecast_side()
        for status in sorted(groups.keys(), key=lambda key: TASK_STATUS_RANK.get(key, 99)):
            members = sorted(groups[status], key=lambda l: ((l.task_id.name or "").lower(), l.id))
            shown = self._shown_group_members(members)
            label = self._status_label(members[0])
            section_vals = {
                "forecast_id": self.id,
                "display_type": "line_section",
                "line_side": side,
                "name": "%s (%s)" % (label, len(shown)),
                "task_status": status,
                "sequence": seq,
            }
            section_vals.update(self._section_rollup_vals(shown))
            Line.create(section_vals)
            seq += 10
            for line in members:
                line.write({"sequence": seq, "section_name": label})
                seq += 10
        self._renumber_line_sr()
        return True

    def _assignee_user_and_avl(self, lines):
        for line in lines:
            task = line.task_id
            user = task.user_id if task else False
            if user:
                hours = 0.0
                if user.partner_id:
                    hours = user.partner_id.available_est_time_monthly or 0.0
                return user, hours
        return self.env["res.users"], 0.0

    def _reorganize_by_in_progress(self):
        """Keep In Progress tasks only, grouped by Assigned To."""
        self.ensure_one()
        Line = self.env["erp.forecast.line"]
        all_data = self._side_line_records(data_only=True)
        self._side_line_records().filtered(lambda l: l.display_type == "line_section").unlink()
        data_lines = all_data.filtered(lambda l: (l.task_status or "") == "in_progress")
        other_lines = all_data - data_lines
        seq = 10
        side = self._forecast_side()
        if data_lines:
            groups = defaultdict(list)
            for line in data_lines:
                groups[self._assignee_label(line)].append(line)
            unassigned = _("Unassigned")
            for label in sorted(
                groups.keys(),
                key=lambda n: (1, "") if n == unassigned else (0, (n or "").lower()),
            ):
                members = sorted(groups[label], key=lambda l: ((l.task_id.name or "").lower(), l.id))
                shown = self._shown_group_members(members)
                section_vals = {
                    "forecast_id": self.id,
                    "display_type": "line_section",
                    "line_side": side,
                    "name": "%s (%s)" % (label, len(shown)),
                    "task_status": "in_progress",
                    "sequence": seq,
                }
                section_vals.update(self._section_rollup_vals(shown))
                user, hours = self._assignee_user_and_avl(members)
                section_vals["avl_time_monthly"] = hours
                if user:
                    section_vals["assigned_user_id"] = user.id
                Line.create(section_vals)
                seq += 10
                for line in members:
                    line.write({"sequence": seq, "section_name": label})
                    seq += 10
        for line in other_lines.sorted(key=lambda l: ((l.task_id.name or "").lower(), l.id)):
            line.write({"sequence": seq, "section_name": False})
            seq += 10
        self._renumber_line_sr()
        return True

    def _reorganize_by_scope(self, side=None):
        self.ensure_one()
        Line = self.env["erp.forecast.line"]
        data_lines = self._side_line_records(data_only=True, side=side)
        self._side_line_records(side=side).filtered(lambda l: l.display_type == "line_section").unlink()
        if not data_lines:
            return True
        groups = defaultdict(list)
        for line in data_lines:
            groups[self._scope_label(line)].append(line)
        seq = 10
        side = side or self._forecast_side()
        for label in sorted(groups.keys(), key=lambda n: (n or "").lower()):
            members = sorted(groups[label], key=lambda l: ((l.task_id.name or "").lower(), l.id))
            shown = self._shown_group_members(members)
            section_vals = {
                "forecast_id": self.id,
                "display_type": "line_section",
                "line_side": side,
                "name": "%s (%s)" % (label, len(shown)),
                "sequence": seq,
            }
            section_vals.update(self._section_rollup_vals(shown))
            Line.create(section_vals)
            seq += 10
            for line in members:
                line.write({"sequence": seq, "section_name": label})
                seq += 10
        self._renumber_line_sr()
        return True

    def _reorganize_by_client(self):
        return self._reorganize_by_named_groups(self._client_label)

    def _reorganize_by_project(self):
        return self._reorganize_by_named_groups(self._project_label)

    def _reorganize_by_named_groups(self, label_fn):
        self.ensure_one()
        Line = self.env["erp.forecast.line"]
        data_lines = self._side_line_records(data_only=True)
        self._side_line_records().filtered(lambda l: l.display_type == "line_section").unlink()
        if not data_lines:
            return True
        groups = defaultdict(list)
        for line in data_lines:
            groups[label_fn(line)].append(line)
        seq = 10
        side = self._forecast_side()
        for label in sorted(groups.keys(), key=lambda n: (n or "").lower()):
            members = sorted(groups[label], key=lambda l: ((l.task_id.name or "").lower(), l.id))
            shown = self._shown_group_members(members)
            section_vals = {
                "forecast_id": self.id,
                "display_type": "line_section",
                "line_side": side,
                "name": "%s (%s)" % (label, len(shown)),
                "sequence": seq,
            }
            section_vals.update(self._section_rollup_vals(shown))
            Line.create(section_vals)
            seq += 10
            for line in members:
                line.write({"sequence": seq, "section_name": label})
                seq += 10
        self._renumber_line_sr()
        return True

    def action_toggle_frequency_view(self):
        """Group Income rows by Inv. Frequency on this same list (same columns)."""
        self.ensure_one()
        if self.frequency_view_mode == "frequency":
            self._remove_grouping_sections()
            self.frequency_view_mode = "none"
            self.income_group_folded = False
        else:
            self._reorganize_by_frequency()
            self.frequency_view_mode = "frequency"
        return True

    def action_toggle_status_view(self):
        """Group Income/Expense rows by task Status on this same list."""
        self.ensure_one()
        if self.frequency_view_mode == "status":
            self._remove_grouping_sections()
            self.frequency_view_mode = "none"
            self.income_group_folded = False
        else:
            self._reorganize_by_status()
            self.frequency_view_mode = "status"
        return True

    def action_toggle_in_progress_view(self):
        """Show In Progress tasks only, grouped by Assigned To."""
        self.ensure_one()
        if self.frequency_view_mode == "in_progress":
            self._remove_grouping_sections()
            self.frequency_view_mode = "none"
            self.income_group_folded = False
        else:
            self._reorganize_by_in_progress()
            self.frequency_view_mode = "in_progress"
        return True

    def action_toggle_scope_view(self):
        """Group Income rows by Scope on this same list (same columns)."""
        self.ensure_one()
        if self.frequency_view_mode == "scope":
            self._remove_grouping_sections()
            self.frequency_view_mode = "none"
            self.income_group_folded = False
        else:
            self._reorganize_by_scope()
            self.frequency_view_mode = "scope"
        return True

    def action_toggle_expense_type_view(self):
        """Group Expenses rows by Expenses Type on this same list."""
        self.ensure_one()
        if self.frequency_view_mode == "expense_type":
            self._remove_grouping_sections()
            self.frequency_view_mode = "none"
            self.income_group_folded = False
        else:
            self._reorganize_by_named_groups(self._expense_type_label)
            self.frequency_view_mode = "expense_type"
        return True

    def action_toggle_client_view(self):
        """Group Income rows by Client/Partner on this same list."""
        self.ensure_one()
        if self.frequency_view_mode == "client":
            self._remove_grouping_sections()
            self.frequency_view_mode = "none"
            self.income_group_folded = False
        else:
            self._reorganize_by_client()
            self.frequency_view_mode = "client"
        return True

    def action_toggle_project_view(self):
        """Group Income rows by Project on this same list."""
        self.ensure_one()
        if self.frequency_view_mode == "project":
            self._remove_grouping_sections()
            self.frequency_view_mode = "none"
            self.income_group_folded = False
        else:
            self._reorganize_by_project()
            self.frequency_view_mode = "project"
        return True

    def action_toggle_income_fold(self):
        """Fold: section rows only. Unfold: sections + tasks. Same columns."""
        self.ensure_one()
        if self.frequency_view_mode == "none":
            return True
        self.env.cr.execute(
            """
            UPDATE erp_forecast
               SET income_group_folded = NOT COALESCE(income_group_folded, false)
             WHERE id = %s
         RETURNING income_group_folded
            """,
            [self.id],
        )
        self.invalidate_cache(["income_group_folded"])
        return True

    def action_toggle_hide_zero(self):
        """No Zero on: hide empty month rows. Toggle again: show zeros."""
        self.ensure_one()
        self.env.cr.execute(
            """
            UPDATE erp_forecast
               SET income_hide_zero = NOT COALESCE(income_hide_zero, false)
             WHERE id = %s
         RETURNING income_hide_zero
            """,
            [self.id],
        )
        self.invalidate_cache(["income_hide_zero"])
        self._sync_line_visibility()
        self._rollup_section_visible()
        return True

    def _visible_month_keys(self):
        self.ensure_one()
        span = self.month_span or "12"
        if span in ("dues", "income_alloc", "expense_alloc"):
            return [self._current_dues_month_key()]
        if span == "3":
            return FORECAST_MONTH_KEYS[:3]
        if span == "6":
            return FORECAST_MONTH_KEYS[:6]
        return FORECAST_MONTH_KEYS

    def _drop_hidden_inactive_lines(self):
        """Inactive/excluded tasks leave every Forecast span unless Show is on."""
        Task = self.env["project.task"].with_context(active_test=False)
        Project = self.env["project.project"].with_context(active_test=False)
        for forecast in self:
            drop = self.env["erp.forecast.line"]
            income_excl = set(forecast.income_excluded_project_ids.ids)
            expense_excl = set(forecast.expense_excluded_project_ids.ids)
            lines = self.env["erp.forecast.line"].search([
                ("forecast_id", "=", forecast.id),
                ("display_type", "=", False),
            ])
            for line in lines:
                if line.line_side == "income" and line.contract_id:
                    continue
                if not line.task_id:
                    continue
                task = Task.browse(line.task_id.id)
                if forecast._is_other_budget_type(task=task):
                    drop |= line
                    continue
                if not forecast.income_show_inactive_tasks and not task.active:
                    drop |= line
                    continue
                project = task.project_id
                if (
                    not forecast.income_show_inactive_projects
                    and project
                    and not Project.browse(project.id).active
                ):
                    drop |= line
                    continue
                if not project:
                    continue
                if line.line_side == "expense":
                    if not forecast.expense_show_excluded_projects and project.id in expense_excl:
                        drop |= line
                elif not forecast.income_show_excluded_projects and project.id in income_excl:
                    drop |= line
            if drop:
                drop.unlink()
        return True

    def _sync_line_visibility(self):
        """Income/Expense data rows stay visible. 3M/6M only hide month columns, not lines."""
        self._drop_hidden_inactive_lines()
        for forecast in self:
            lines = self.env["erp.forecast.line"].search([("forecast_id", "=", forecast.id)])
            hidden = lines.filtered(lambda line: not line.line_visible)
            if hidden:
                hidden.with_context(skip_forecast_visibility=True).write({"line_visible": True})
        return True

    @api.model
    def _purge_per_task_forecast_plan_slots(self):
        """Drop mass-generated per-task month slots that freeze Forecast."""
        cr = self.env.cr
        try:
            cr.execute(
                """
                DELETE FROM erp_document_payment_plan_line
                WHERE forecast_slot_key LIKE 'fc-%%'
                  AND forecast_slot_key NOT LIKE 'fc-year:%%'
                """
            )
        except Exception:
            self.env['erp.document.payment.plan.line'].search([
                ('forecast_slot_key', 'like', 'fc-%'),
                ('forecast_slot_key', 'not like', 'fc-year:%'),
            ]).unlink()
        return True

    def _forecast_year_amount_totals(self):
        """Sum income month columns, repeating the FY pattern through 2030."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        fy_start = self.period_from or today.replace(month=7, day=1)
        if fy_start.month < 7:
            fy_start = fy_start.replace(year=fy_start.year - 1, month=7, day=1)
        fy_year0 = fy_start.year
        totals = defaultdict(float)
        for line in self.income_line_ids:
            if line.display_type:
                continue
            for key in FORECAST_MONTH_KEYS:
                amount = getattr(line, 'amount_%s' % key, 0.0) or 0.0
                if amount <= 0:
                    continue
                month_num = FORECAST_MONTH_NUM[key]
                for fy_year in range(fy_year0, FORECAST_PLAN_MAX_YEAR + 1):
                    cal_year = fy_year if month_num >= 7 else fy_year + 1
                    if cal_year > FORECAST_PLAN_MAX_YEAR:
                        continue
                    totals[cal_year] += amount
        return totals

    def _ensure_forecast_year_total_plan_lines(self):
        """Five (or fewer) summary rows — not one line per CPT per month."""
        self.ensure_one()
        PlanLine = self.env['erp.document.payment.plan.line']
        totals = self._forecast_year_amount_totals()
        existing = PlanLine.search([
            ('forecast_id', '=', self.id),
            ('forecast_slot_key', 'like', 'fc-year:%s:%%' % self.id),
        ])
        by_slot = {rec.forecast_slot_key: rec for rec in existing}
        for year in range(fields.Date.context_today(self).year, FORECAST_PLAN_MAX_YEAR + 1):
            amount = totals.get(year) or 0.0
            slot = 'fc-year:%s:%s' % (self.id, year)
            due_date = PlanLine._date_with_due_day(year, 12, 15)
            rec = by_slot.pop(slot, False)
            if amount <= 0:
                if rec:
                    rec.unlink()
                continue
            vals = {
                'forecast_id': self.id,
                'forecast_slot_key': slot,
                'esd_payment_date': due_date,
                'plan_due_date': due_date,
                'esd_amount': amount,
                'notes': _('All CPT — Year %s') % year,
            }
            if rec:
                rec.write(vals)
            else:
                PlanLine.create(vals)
        leftover = PlanLine.browse([rec.id for rec in by_slot.values()])
        if leftover:
            leftover.unlink()
        return True

    def _forecast_expense_year_amount_totals(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        fy_start = self.period_from or today.replace(month=7, day=1)
        if fy_start.month < 7:
            fy_start = fy_start.replace(year=fy_start.year - 1, month=7, day=1)
        fy_year0 = fy_start.year
        totals = defaultdict(float)
        for line in self.expense_line_ids:
            if line.display_type:
                continue
            for key in FORECAST_MONTH_KEYS:
                amount = getattr(line, "amount_%s" % key, 0.0) or 0.0
                if amount <= 0:
                    continue
                month_num = FORECAST_MONTH_NUM[key]
                for fy_year in range(fy_year0, FORECAST_PLAN_MAX_YEAR + 1):
                    cal_year = fy_year if month_num >= 7 else fy_year + 1
                    if cal_year > FORECAST_PLAN_MAX_YEAR:
                        continue
                    totals[cal_year] += amount
        return totals

    def _forecast_plan_bucket_keys(self):
        """Overdue is added by the caller. Then 7 days, each remaining month, then 2027."""
        today = fields.Date.context_today(self)
        keys = ["7"]
        for month in range(today.month, 13):
            keys.append("m%04d-%02d" % (today.year, month))
        if today.year < 2027:
            keys.append("y2027")
        return keys

    def _forecast_plan_buckets_for_date(self, due, today=None):
        """One bucket only: overdue, else the next 7 days, else the month, else 2027.

        A payment due this week must not also appear in the calendar month.
        """
        today = fields.Date.to_date(today) if today else fields.Date.context_today(self)
        due = fields.Date.to_date(due) if due else False
        if not due or due.year > 2027:
            return []
        if due < today:
            return ["overdue"]
        if (due - today).days <= 7:
            return ["7"]
        if due.year == today.year:
            return ["m%04d-%02d" % (due.year, due.month)]
        if due.year == 2027 and today.year < 2027:
            return ["y2027"]
        return []

    def _forecast_plan_keep_bucket(self, bucket):
        if not bucket:
            return False
        text = str(bucket)
        if text.startswith("y") and text[1:].isdigit() and int(text[1:]) > 2027:
            return False
        return bucket

    def _forecast_plan_bucket_label(self, key, serial, kind):
        if key == "overdue":
            title = _("Overdues")
        elif key == "7":
            title = {
                "todo": _("Due by 7 days"),
                "receive": _("To receive by 7 days"),
                "pay": _("To pay by 7 days"),
            }.get(kind, _("Due by 7 days"))
        elif key.startswith("m") and len(key) >= 8 and key[1:5].isdigit():
            month_name = date(int(key[1:5]), int(key[6:8]), 1).strftime("%B")
            title = {
                "todo": month_name,
                "receive": _("To receive by %s") % month_name,
                "pay": _("To pay by %s") % month_name,
            }.get(kind, month_name)
        elif key.startswith("y") and key[1:].isdigit():
            title = key[1:]
        else:
            title = key
        return "%s. %s" % (serial, title)

    def _forecast_plan_todo_label(self, key, serial):
        return self._forecast_plan_bucket_label(key, serial, "todo")

    def _forecast_plan_task_cont_amount(self, task):
        line = self.income_line_ids.filtered(
            lambda rec: rec.task_id.id == task.id and not rec.display_type
        )[:1]
        if line:
            return line.contract_amount or 0.0
        return (
            getattr(task, "service_amount", 0.0)
            or getattr(task, "service_monthly_amount", 0.0)
            or 0.0
        )

    def _forecast_plan_record_company_ok(self, record):
        """Keep this forecast's company, and records that have no company."""
        company = self.company_id
        if not company or not record:
            return True
        if record._name == "erp.service.contract.line":
            contract = record.contract_id
            rc = contract.company_id if contract and "company_id" in contract._fields else False
            return (not rc) or rc.id == company.id
        if "company_id" not in record._fields:
            return True
        rc = record.company_id
        return (not rc) or rc.id == company.id

    def _forecast_plan_dashboard_all_users(self):
        """My Activity Dashboard with Change User = All, not the logged-in user."""
        return self.env["erp.service.dashboard"].sudo().new({
            "assigned_scope": "all",
            "assigned_user_ids": [(6, 0, [])],
        })

    def _forecast_plan_activity_task(self, activity):
        task = self.env["project.task"]
        if "erp_task_id" in activity._fields and activity.erp_task_id:
            task = activity.erp_task_id
        elif "task_id" in activity._fields and activity.task_id:
            task = activity.task_id
        elif activity.res_model == "project.task" and activity.res_id:
            task = self.env["project.task"].browse(activity.res_id).exists()
        return task

    def _forecast_plan_todo_bucket(self, due, today):
        buckets = self._forecast_plan_buckets_for_date(due, today)
        return buckets[0] if buckets else False

    def _forecast_plan_todo_groups(self):
        """Same Overdue/Today/This Week rows as My Activities and My Task, for every user."""
        self.ensure_one()
        dashboard = self._forecast_plan_dashboard_all_users()
        keys = [key for key, _label in dashboard._due_bucket_labels()]
        grouped = {key: [] for key in keys}
        seen_activities = set()
        for day in dashboard._get_activity_today_tomorrow_status_data():
            bucket = day.get("key")
            if bucket not in grouped:
                continue
            for item in day.get("activities") or []:
                activity = item.get("activity")
                if not activity or activity.id in seen_activities:
                    continue
                seen_activities.add(activity.id)
                task = self._forecast_plan_activity_task(activity)
                due = fields.Date.to_date(activity.date_deadline) if activity.date_deadline else False
                summary = (activity.summary or activity.display_name or "").strip()
                task_name = (task.display_name or task.name or "").strip() if task else ""
                if task_name and summary and summary not in task_name:
                    name = "%s — %s" % (task_name, summary)
                else:
                    name = task_name or summary or item.get("record_name") or ""
                grouped[bucket].append({
                    "name": name,
                    "date_sort": due or date.max,
                    "date": self._forecast_plan_format_date(due) if due else "",
                    "kind": "Act",
                    "res_id": activity.id,
                    "model": "mail.activity",
                    "date_iso": fields.Date.to_string(due) if due else "",
                })
        for day in dashboard._get_my_task_status_data():
            bucket = day.get("key")
            if bucket not in grouped:
                continue
            for task in day.get("tasks") or []:
                due = fields.Date.to_date(task.date_deadline) if task.date_deadline else False
                grouped[bucket].append({
                    "name": task.display_name or task.name or "",
                    "date_sort": due or date.max,
                    "date": self._forecast_plan_format_date(due) if due else "",
                    "kind": "Task",
                    "res_id": task.id,
                    "model": "project.task",
                    "date_iso": fields.Date.to_string(due) if due else "",
                })
        for rows in grouped.values():
            rows.sort(key=lambda rec: (rec.get("date_sort") or date.max, rec.get("kind") or "", rec.get("name") or ""))
        return keys, grouped

    def _forecast_plan_todo_rows_from_esd(self, bucket_key):
        """30-day Task To Do: payment-plan ESD date/amount only; skip if no ESD."""
        rows = []
        for line in self._forecast_plan_unpaid_receive_lines():
            if bucket_key not in self._forecast_plan_buckets_for_date(line.esd_payment_date):
                continue
            name, res_id = self._forecast_plan_receive_line_label(line)
            if not name or not (line.esd_amount or 0.0):
                continue
            rows.append({
                "name": name,
                "date": self._forecast_plan_format_date(line.esd_payment_date, bucket_key),
                "date_sort": fields.Date.to_date(line.esd_payment_date),
                "ca": 1,
                "amount": self._forecast_plan_format_amount(line.esd_amount),
                "amount_num": line.esd_amount or 0.0,
                "res_id": res_id,
            })
        rows.sort(key=lambda rec: rec.get("date_sort") or date.min)
        return rows

    def _forecast_plan_receive_label(self, key, serial):
        return self._forecast_plan_bucket_label(key, serial, "receive")

    def _forecast_plan_pay_label(self, key, serial):
        return self._forecast_plan_bucket_label(key, serial, "pay")

    def _forecast_plan_line_in_company(self, line):
        company = self.company_id
        if not company:
            return True
        cid = company.id
        task = line.project_task_id
        if task:
            tc = task.company_id
            return (not tc) or tc.id == cid
        spt = line.spt_id
        if not spt and line.spt_line_id:
            spt = line.spt_line_id.spt_id
        if spt:
            sc = spt.company_id
            return (not sc) or sc.id == cid
        project = line.project_id
        if project and "company_id" in project._fields:
            pc = project.company_id
            return (not pc) or pc.id == cid
        return True

    def _forecast_plan_unpaid_esd_ok(self, line):
        if not line.esd_payment_date:
            return False
        if (line.forecast_slot_key or "").startswith("fc-year:"):
            return False
        paid = getattr(line, "esd_paid_amount", None) or 0.0
        return (line.esd_amount or 0.0) > paid

    def _forecast_plan_unpaid_receive_lines(self):
        """Any task Payment Plan with an ESD date — not limited to Forecast Income."""
        self.ensure_one()
        PlanLine = self.env["erp.document.payment.plan.line"].sudo()
        lines = PlanLine.search([
            ("esd_payment_date", "!=", False),
            ("spt_id", "=", False),
            ("spt_line_id", "=", False),
            "|",
            ("project_task_id", "!=", False),
            ("project_id", "!=", False),
        ])
        return lines.filtered(
            lambda rec: self._forecast_plan_unpaid_esd_ok(rec)
            and self._forecast_plan_line_in_company(rec)
        )

    def _forecast_plan_task_id_for_line(self, line):
        _name, res_id = self._forecast_plan_receive_line_label(line)
        return res_id or False

    def _forecast_plan_drop_duplicate_task_lines(self, lines):
        """If the task Payment Plan has its own ESD, hide the older CPT-only copy."""
        task_ids = {
            line.project_task_id.id
            for line in lines
            if line.project_task_id
        }
        if not task_ids:
            return lines
        return lines.filtered(
            lambda rec: not (
                rec.service_contract_id
                and not rec.project_task_id
                and self._forecast_plan_task_id_for_line(rec) in task_ids
            )
        )

    def _forecast_plan_income_amount_for_task(self, task):
        income = self.income_line_ids.filtered(lambda rec: rec.task_id.id == task.id)[:1]
        if income and (income.contract_amount or 0.0):
            return income.contract_amount
        contract = income.contract_id if income else False
        if contract:
            return (
                contract.monthly_amount
                or contract.contract_amount
                or 0.0
            )
        return (
            getattr(task, "service_amount", 0.0)
            or getattr(task, "esd_amount", 0.0)
            or 0.0
        )

    def _forecast_plan_line_for_origin_task(self, task):
        return self.env["erp.document.payment.plan.line"].search([
            ("project_task_id", "=", task.id),
            ("esd_payment_date", "!=", False),
        ], order="esd_payment_date, id", limit=1)

    def _forecast_plan_sync_single_esd_amounts(self):
        """Do not overwrite ESD from Forecast income (AGC 1500 was reset to 500)."""
        return

    def _forecast_plan_unpaid_pay_lines(self):
        """Any SPT Payment Plan with an ESD date — not limited to Forecast Expense rows."""
        self.ensure_one()
        SptLine = self.env["erp.service.spt.line"].sudo()
        if "esd_payment_date" in SptLine._fields:
            missing = SptLine.search([
                ("status", "not in", ("cancelled", "paid")),
                ("amount", ">", 0),
                ("payment_plan_line_ids", "=", False),
            ], limit=800)
            if missing and hasattr(missing, "_sync_spt_pay_plan_from_due"):
                missing._sync_spt_pay_plan_from_due()
        PlanLine = self.env["erp.document.payment.plan.line"].sudo()
        lines = PlanLine.search([
            ("esd_payment_date", "!=", False),
            "|",
            ("spt_id", "!=", False),
            ("spt_line_id", "!=", False),
        ])
        lines = lines.filtered(
            lambda rec: self._forecast_plan_unpaid_esd_ok(rec)
            and self._forecast_plan_line_in_company(rec)
        )
        order_spt_ids = {
            rec.spt_line_id.spt_id.id
            for rec in lines
            if rec.spt_line_id and rec.spt_line_id.spt_id
        }
        if order_spt_ids:
            lines = lines.filtered(
                lambda rec: not (
                    rec.spt_id
                    and not rec.spt_line_id
                    and rec.spt_id.id in order_spt_ids
                    and (rec.forecast_slot_key or "") != "fc-quick-pay"
                )
            )
        return lines

    def _forecast_plan_parent_field_map(self):
        return {
            "project.task": "project_task_id",
            "crm.lead": "crm_lead_id",
            "erp.service.contract": "service_contract_id",
            "erp.service.contract.line": "service_contract_line_id",
            "sale.order": "sale_order_id",
            "account.move": "move_id",
            "mail.activity": "mail_activity_id",
            "project.project": "project_id",
            "erp.service.spt": "spt_id",
            "erp.service.spt.line": "spt_line_id",
        }

    def _forecast_plan_paid_cover(self):
        """Paid ESD amount by source record and date."""
        self.ensure_one()
        cover = defaultdict(float)
        parent_map = self._forecast_plan_parent_field_map()
        lines = self.env["erp.document.payment.plan.line"].sudo().search([
            ("esd_payment_date", "!=", False),
            ("esd_paid_amount", ">", 0),
        ])
        for line in lines:
            due = fields.Date.to_string(line.esd_payment_date)
            paid = line.esd_paid_amount or 0.0
            for model, field_name in parent_map.items():
                parent = line[field_name]
                if parent:
                    cover[(model, parent.id, due)] += paid
        return cover

    def _forecast_plan_board_settled_keys(self):
        """Rows removed by Payment done. Existing Paid amounts stay on the L1 board."""
        self.ensure_one()
        keys = set()
        parent_map = self._forecast_plan_parent_field_map()
        Plan = self.env["erp.document.payment.plan.line"].sudo()
        if "forecast_board_settled" not in Plan._fields:
            return keys
        lines = Plan.search([
            ("forecast_board_settled", "=", True),
            ("esd_payment_date", "!=", False),
        ])
        for line in lines:
            due = fields.Date.to_string(line.esd_payment_date)
            for _model, field_name in parent_map.items():
                parent = line[field_name]
                if parent:
                    keys.add((parent._name, parent.id, due))
        return keys

    def _forecast_plan_document_rank(self, model):
        return {
            "account.payment": 70,
            "account.move": 60,
            "sale.order": 50,
            "project.task": 40,
            "erp.service.contract.line": 30,
            "erp.service.contract": 20,
            "crm.lead": 10,
            "mail.activity": 5,
            "project.project": 4,
            "erp.service.spt.line": 45,
            "erp.service.spt": 35,
        }.get(model or "", 0)

    def _forecast_plan_parent_field_for_model(self, model):
        for field_name, comodel in (
            (name, self.env["erp.document.payment.plan.line"]._fields[name].comodel_name)
            for name in (
                "account_payment_id",
                "move_id",
                "sale_order_id",
                "project_task_id",
                "service_contract_line_id",
                "service_contract_id",
                "crm_lead_id",
                "mail_activity_id",
                "project_id",
                "spt_line_id",
                "spt_id",
            )
        ):
            if comodel == model:
                return field_name
        return False

    def _forecast_plan_chain_documents(self, lead):
        """Documents on one CRM chain, newest stage last."""
        docs = []
        if not lead:
            return docs
        docs.append(lead)
        orders = self.env["sale.order"].sudo().search([("opportunity_id", "=", lead.id)])
        docs.extend(orders)
        names = [name for name in orders.mapped("name") if name]
        if names and "account.move" in self.env:
            Move = self.env["account.move"].sudo()
            move_domain = [("invoice_origin", "in", names), ("state", "!=", "cancel")]
            if "move_type" in Move._fields:
                move_domain.append(("move_type", "in", ("out_invoice", "out_refund")))
            elif "type" in Move._fields:
                move_domain.append(("type", "in", ("out_invoice", "out_refund")))
            docs.extend(Move.search(move_domain))
        Task = self.env["project.task"].sudo()
        # project.task links the lead by crm_id and / or crm_lead_id (depends on the installed modules)
        task_leaves = [(name, "=", lead.id) for name in ("crm_lead_id", "crm_id") if name in Task._fields]
        if task_leaves:
            docs.extend(Task.search(["|"] * (len(task_leaves) - 1) + task_leaves))
        Contract = self.env["erp.service.contract"].sudo()
        if "crm_lead_id" in Contract._fields:
            docs.extend(Contract.search([("crm_lead_id", "=", lead.id)]))
        return [doc for doc in docs if doc]

    def _forecast_plan_latest_document(self, documents):
        best = False
        best_key = None
        for doc in documents:
            if not doc:
                continue
            key = (self._forecast_plan_document_rank(doc._name), doc.id)
            if best_key is None or key > best_key:
                best = doc
                best_key = key
        return best

    def _forecast_plan_keep_latest_document_rows(self, pending):
        """Drop earlier CRM/quotation/task copies when a later document has the payment."""
        PlanLine = self.env["erp.document.payment.plan.line"]
        latest_by_lead = {}
        resolved = []
        for due, name, amount, model, res_id in pending:
            lead = False
            if model and res_id and model in self.env:
                record = self.env[model].sudo().browse(res_id).exists()
                if record:
                    lead = PlanLine._crm_lead_from_parent(record)
            lead_id = lead.id if lead else False
            resolved.append((due, name, amount, model, res_id, lead_id))
            if not lead_id:
                continue
            key = (self._forecast_plan_document_rank(model), res_id or 0)
            current = latest_by_lead.get(lead_id)
            if current is None or key > current[0]:
                latest_by_lead[lead_id] = (key, model, res_id)
        kept = []
        for due, name, amount, model, res_id, lead_id in resolved:
            if lead_id:
                _key, keep_model, keep_id = latest_by_lead[lead_id]
                if model != keep_model or res_id != keep_id:
                    continue
            kept.append((due, name, amount, model, res_id))
        return kept

    def _forecast_plan_reparent_lines(self, lines, document):
        field_name = self._forecast_plan_parent_field_for_model(document._name)
        if not field_name or not lines:
            return
        PlanLine = self.env["erp.document.payment.plan.line"]
        parent_fields = [
            name for name in (
                "account_payment_id", "move_id", "sale_order_id", "project_task_id",
                "service_contract_line_id", "service_contract_id", "crm_lead_id",
                "mail_activity_id", "project_id", "spt_line_id", "spt_id", "forecast_id",
            ) if name in PlanLine._fields
        ]
        vals = {name: False for name in parent_fields}
        vals[field_name] = document.id
        lines.with_context(skip_forecast_plan_esd_sync=True).write(vals)

    def _forecast_plan_dedupe_same_parent_date(self, lines):
        """One ESD row per document and date."""
        grouped = defaultdict(list)
        for line in lines:
            parent = line._get_parent_record()
            if not parent or not line.esd_payment_date:
                continue
            due = fields.Date.to_string(line.esd_payment_date)
            grouped[(parent._name, parent.id, due)].append(line)
        drop_ids = []
        for bucket in grouped.values():
            if len(bucket) < 2:
                continue
            bucket.sort(key=lambda rec: rec.id)
            drop_ids.extend(rec.id for rec in bucket[:-1])
        if drop_ids:
            self.env["erp.document.payment.plan.line"].browse(drop_ids).unlink()

    def action_forecast_plan_update_board(self):
        """Keep one payment plan on the latest document, then refresh To receive and To pay."""
        self.ensure_one()
        PlanLine = self.env["erp.document.payment.plan.line"].sudo()
        receive_lines = self._forecast_plan_unpaid_receive_lines()
        chains = defaultdict(lambda: PlanLine.browse())
        loose = PlanLine.browse()
        for line in receive_lines:
            if (line.forecast_slot_key or "").startswith("fc-year:"):
                continue
            parent = line._get_parent_record()
            # Project Quick add stays on the project. Do not move it onto a task.
            if parent and parent._name == "project.project":
                loose |= line
                continue
            lead = PlanLine._crm_lead_from_parent(parent) if parent else False
            if lead:
                chains[lead.id] |= line
            else:
                loose |= line
        for lead_id, lines in chains.items():
            lead = self.env["crm.lead"].sudo().browse(lead_id).exists()
            documents = list(lines.mapped(lambda rec: rec._get_parent_record()))
            documents.extend(self._forecast_plan_chain_documents(lead))
            latest = self._forecast_plan_latest_document(documents)
            if not latest:
                continue
            self._forecast_plan_reparent_lines(lines, latest)
        if loose:
            self._forecast_plan_dedupe_same_parent_date(loose)
        moved = PlanLine.browse()
        for lines in chains.values():
            moved |= lines.exists()
        self._forecast_plan_dedupe_same_parent_date(moved)
        pay_lines = self._forecast_plan_unpaid_pay_lines()
        pay_groups = defaultdict(lambda: PlanLine.browse())
        for line in pay_lines:
            spt = line.spt_id or (line.spt_line_id.spt_id if line.spt_line_id else False)
            key = ("spt", spt.id) if spt else ("line", line.id)
            pay_groups[key] |= line
        for lines in pay_groups.values():
            parents = [line._get_parent_record() for line in lines if line._get_parent_record()]
            latest = self._forecast_plan_latest_document(parents)
            if latest:
                self._forecast_plan_reparent_lines(lines, latest)
            self._forecast_plan_dedupe_same_parent_date(lines.exists())
        self.invalidate_cache(["payment_plan_board_html"], self.ids)
        return True

    def action_plan_delete_selected(self, rows):
        """Delete selected To receive orders with no extra guards (user-confirmed)."""
        self.ensure_one()
        Plan = self.env["erp.document.payment.plan.line"].sudo()
        plan_ids = set()
        by_model = defaultdict(set)
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            plan_line_id = int(row.get("plan_line_id") or 0)
            if plan_line_id:
                plan_ids.add(plan_line_id)
            model = (row.get("model") or "").strip()
            res_id = int(row.get("res_id") or 0)
            if model and res_id and model in self.env and model not in ("project.project", "erp.service.spt"):
                by_model[model].add(res_id)
        if plan_ids:
            plans = Plan.browse(list(plan_ids)).exists()
            order_lines = plans.mapped("spt_line_id").exists()
            plans.unlink()
            if order_lines:
                try:
                    order_lines.with_context(skip_spt_pay_plan_sync=True).unlink()
                except Exception:
                    left = order_lines.exists()
                    if left and "status" in left._fields:
                        left.write({"status": "cancelled"})
        for model, ids in by_model.items():
            records = self.env[model].sudo().browse(list(ids)).exists()
            if not records:
                continue
            # Cont. Orders: wipe linked docs first so unlink does not block.
            if model == "erp.service.contract.line" and hasattr(
                records, "_unlink_linked_cont_order_documents"
            ):
                records._unlink_linked_cont_order_documents()
                records = records.exists()
            if not records:
                continue
            try:
                records.unlink()
            except Exception:
                if "active" in records._fields:
                    records.write({"active": False})
                else:
                    raise
        self.invalidate_cache(["payment_plan_board_html"], self.ids)
        return True

    def action_plan_mark_paid(self, rows):
        """Fill the same-date ESD with the row amount and drop it from To receive / To pay."""
        self.ensure_one()
        Plan = self.env["erp.document.payment.plan.line"].sudo()
        parent_map = self._forecast_plan_parent_field_map()
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            amount = float(row.get("amount") or 0.0)
            plan_line_id = int(row.get("plan_line_id") or 0)
            due = fields.Date.to_date(row.get("date")) if row.get("date") else False
            if plan_line_id:
                line = Plan.browse(plan_line_id).exists()
                if not line:
                    continue
                paid = amount or line.esd_amount or 0.0
                vals = {"esd_paid_amount": paid, "forecast_board_settled": True}
                if not line.esd_amount:
                    vals["esd_amount"] = paid
                line.write(vals)
                continue
            model = row.get("model")
            res_id = int(row.get("res_id") or 0)
            field_name = parent_map.get(model)
            if not field_name or not res_id or not due or amount <= 0:
                continue
            lines = Plan.search([
                (field_name, "=", res_id),
                ("esd_payment_date", "=", due),
            ])
            if lines:
                for line in lines:
                    paid = amount if len(lines) == 1 else (line.esd_amount or amount)
                    vals = {"esd_paid_amount": paid, "forecast_board_settled": True}
                    if not line.esd_amount:
                        vals["esd_amount"] = paid
                    line.write(vals)
                continue
            Plan.create({
                field_name: res_id,
                "esd_payment_date": due,
                "esd_amount": amount,
                "esd_paid_amount": amount,
                "forecast_board_settled": True,
            })
        self.invalidate_cache(["payment_plan_board_html"], self.ids)
        return True

    def _forecast_plan_backlog_skip_keys(self, skip_ids):
        keys = set()
        for item in skip_ids or []:
            text = str(item or "").strip()
            if not text:
                continue
            kind, _sep, num = text.partition(":")
            if not _sep:
                kind, num = "line", text
            try:
                keys.add((kind, int(num)))
            except (TypeError, ValueError):
                continue
        return keys

    def _forecast_plan_backlog_targets(self, paid_date, rows=None):
        """CPT lines and tasks still on To receive, due on or before the date."""
        self.ensure_one()
        paid_on = fields.Date.to_date(paid_date) if paid_date else False
        if not paid_on:
            return []
        wanted = set()
        if rows:
            for row in rows:
                if not isinstance(row, dict):
                    continue
                model = (row.get("model") or "").strip()
                kind = "line" if model == "erp.service.contract.line" else "task" if model == "project.task" else ""
                due = fields.Date.to_date(row.get("date") or "") if row.get("date") else False
                res_id = int(row.get("res_id") or 0)
                if kind and res_id and due and due <= paid_on:
                    wanted.add((kind, res_id))
            if not wanted:
                return []
        grouped = self._forecast_plan_cont_order_receive_by_bucket()
        targets = []
        seen = set()
        for bucket_rows in grouped.values():
            for row in bucket_rows:
                model = row.get("model")
                kind = "line" if model == "erp.service.contract.line" else "task" if model == "project.task" else ""
                res_id = int(row.get("res_id") or 0)
                due = fields.Date.to_date(row.get("date_iso") or "") if row.get("date_iso") else False
                if not kind or not res_id or not due or due > paid_on:
                    continue
                key = (kind, res_id)
                if key in seen or (wanted and key not in wanted):
                    continue
                seen.add(key)
                targets.append({
                    "kind": kind,
                    "id": res_id,
                    "due": due,
                    "amount": float(row.get("amount_num") or 0.0),
                })
        targets.sort(key=lambda item: (item["due"], 0 if item["kind"] == "line" else 1, item["id"]))
        return targets

    def _forecast_plan_backlog_pay_task(self, task, pay_on, amount, due=None):
        """Mark this task paid through the backlog date so it leaves To receive."""
        task = task.sudo().exists()
        pay_on = fields.Date.to_date(pay_on)
        board_due = fields.Date.to_date(due) if due else pay_on
        if not task or not pay_on or not board_due:
            return False
        Plan = self.env["erp.document.payment.plan.line"].sudo()
        plans = Plan.search([
            ("project_task_id", "=", task.id),
            ("esd_payment_date", "!=", False),
            ("esd_payment_date", "<=", pay_on),
        ])
        ctx = {"mail_notrack": True, "tracking_disable": True}
        covered = False
        for plan in plans:
            open_plan = (plan.esd_paid_amount or 0.0) + 0.004 < (plan.esd_amount or 0.0) or not (plan.esd_amount or 0.0)
            same_day = fields.Date.to_date(plan.esd_payment_date) == board_due
            if not open_plan and not same_day:
                continue
            paid = plan.esd_amount or amount or plan.esd_paid_amount or 0.0
            plan.with_context(**ctx).write({
                "esd_amount": plan.esd_amount or paid,
                "esd_paid_amount": paid,
                "forecast_board_settled": True,
            })
            if same_day:
                covered = True
        if not covered:
            Plan.with_context(**ctx).create({
                "project_task_id": task.id,
                "esd_payment_date": board_due,
                "esd_amount": amount,
                "esd_paid_amount": amount,
                "forecast_board_settled": True,
            })
        later = Plan.search([
            ("project_task_id", "=", task.id),
            ("esd_payment_date", ">", pay_on),
        ]).filtered(
            lambda plan: (plan.esd_paid_amount or 0.0) + 0.004 < (plan.esd_amount or 0.0)
        )
        if "service_amount_paid" in task._fields:
            if later:
                current = float(task.service_amount_paid or 0.0)
                cap = float(task.service_amount or 0.0)
                new_paid = current + float(amount or 0.0)
                if cap > 0:
                    new_paid = min(new_paid, cap)
            else:
                new_paid = float(task.service_amount or 0.0) or float(task.service_amount_paid or 0.0)
            if new_paid > float(task.service_amount_paid or 0.0) + 0.0001:
                task.with_context(**ctx).write({"service_amount_paid": new_paid})
        return True

    def _forecast_plan_backlog_lines(self, paid_date, rows=None):
        """Cont. Orders still on To receive, due on or before the chosen date.

        Later months are never included. Passing rows limits the set to those
        ticked lines that also fall on or before the date.
        """
        ids = [
            item["id"]
            for item in self._forecast_plan_backlog_targets(paid_date, rows=rows)
            if item["kind"] == "line"
        ]
        return self.env["erp.service.contract.line"].sudo().browse(ids).exists()

    def action_plan_reset_backlog_preview(self, paid_date, rows=None, section=None):
        self.ensure_one()
        if section == "pay":
            lines = self._forecast_plan_pay_backlog_lines(paid_date)
            return {"ok": True, "count": len(lines)}
        targets = self._forecast_plan_backlog_targets(paid_date, rows=rows)
        return {"ok": True, "count": len(targets)}

    def _forecast_plan_pay_backlog_lines(self, paid_date):
        """To pay plans due on or before the date. Later months stay."""
        paid_on = fields.Date.to_date(paid_date) if paid_date else False
        if not paid_on:
            return self.env["erp.document.payment.plan.line"]
        return self._forecast_plan_unpaid_pay_lines().filtered(
            lambda line: line.esd_payment_date and line.esd_payment_date <= paid_on
        )

    def _forecast_plan_reset_pay_backlog(self, paid_on, limit):
        lines = self._forecast_plan_pay_backlog_lines(paid_on)
        batch = lines[:limit]
        for line in batch:
            paid = line.esd_amount or line.esd_paid_amount or 0.0
            line.write({
                "esd_amount": line.esd_amount or paid,
                "esd_paid_amount": paid,
                "forecast_board_settled": True,
            })
        remaining = max(len(lines) - len(batch), 0)
        return {
            "ok": True,
            "count": len(batch),
            "remaining": remaining,
            "skip_ids": [],
            "message": "",
        }

    def action_plan_reset_due_date(self, rows, paid_date, limit=8, skip_ids=None, section=None):
        """Invoice CPT lines and mark tasks paid, in small batches, on or before the date.

        Each call commits on its own. A later batch can fail without undoing
        the batches already saved. Order due date and name stay as they are.
        """
        self.ensure_one()
        paid_on = fields.Date.to_date(paid_date) if paid_date else False
        if not paid_on:
            return {"ok": False, "count": 0, "remaining": 0, "message": "Choose a date."}
        try:
            limit = int(limit or 8)
        except (TypeError, ValueError):
            limit = 8
        limit = min(max(limit, 1), 8)
        if section == "pay":
            return self._forecast_plan_reset_pay_backlog(paid_on, limit)
        skip = self._forecast_plan_backlog_skip_keys(skip_ids)
        targets = [
            item for item in self._forecast_plan_backlog_targets(paid_on, rows=rows or None)
            if (item["kind"], item["id"]) not in skip
        ]
        batch = targets[:limit]
        done = 0
        failed = []
        Line = self.env["erp.service.contract.line"].sudo()
        Task = self.env["project.task"].sudo()
        for item in batch:
            key = "%s:%s" % (item["kind"], item["id"])
            try:
                with self.env.cr.savepoint():
                    if item["kind"] == "line":
                        line = Line.browse(item["id"]).exists()
                        if line:
                            line._backlog_invoice_and_pay(paid_on)
                    else:
                        task = Task.browse(item["id"]).exists()
                        if task:
                            self._forecast_plan_backlog_pay_task(
                                task, paid_on, item["amount"], item["due"]
                            )
                done += 1
            except Exception as err:
                _logger.exception("Reset Backlog skipped %s", key)
                failed.append(key)
                _logger.warning("Reset Backlog skip detail %s: %s", key, err)
        self.invalidate_cache(["payment_plan_board_html"], self.ids)
        remaining = max(len(targets) - done - len(failed), 0)
        message = ""
        if failed:
            message = "%s cleared in this batch. %s skipped." % (done, len(failed))
        return {
            "ok": True,
            "count": done,
            "remaining": remaining,
            "skip_ids": failed,
            "message": message,
        }

    def _forecast_plan_l1_detail_date(self, detail):
        raw = (detail or {}).get("date")
        if raw:
            return fields.Date.to_date(raw)
        model = (detail or {}).get("model")
        res_id = (detail or {}).get("res_id") or (detail or {}).get("line_id")
        if not model or not res_id or model not in self.env:
            return False
        record = self.env[model].sudo().browse(int(res_id)).exists()
        if not record:
            return False
        for fname in (
            "esd_payment_date",
            "invoice_due_date",
            "date_deadline",
            "next_billing_date",
            "invoice_date",
            "date_closed",
            "service_date",
        ):
            if fname in record._fields and record[fname]:
                return fields.Date.to_date(record[fname])
        return False

    def _forecast_plan_l1_receive_by_bucket(self):
        """To receive rows from the same documents as L1 Monthly Master Table."""
        self.ensure_one()
        Wizard = self.env["erp.service.monthly.master.wizard"]
        company = self.company_id
        ctx = {}
        if company:
            ctx = {
                "allowed_company_ids": [company.id],
                "force_company": company.id,
            }
        wizard = Wizard.with_context(**ctx).create({
            "period_start": Wizard._default_period_start(),
            "period_end": Wizard._default_period_end(),
        })
        grouped = defaultdict(list)
        try:
            sections = wizard._collect_sections()
            pending = []
            for section in sections:
                for row in section.get("rows") or []:
                    customer = (row.get("customer") or "").strip()
                    for month_details in row.get("details") or []:
                        if not isinstance(month_details, list):
                            continue
                        for detail in month_details:
                            amount = float((detail or {}).get("amount") or 0.0)
                            if abs(amount) < 0.0001:
                                continue
                            due = self._forecast_plan_l1_detail_date(detail)
                            if not due:
                                continue
                            model = detail.get("model") or False
                            res_id = detail.get("res_id") or detail.get("line_id") or False
                            try:
                                res_id = int(res_id) if res_id else False
                            except (TypeError, ValueError):
                                res_id = False
                            name = (detail.get("name") or row.get("task") or customer or "").strip()
                            if customer and customer.lower() not in name.lower():
                                name = "%s - %s" % (customer, name)
                            pending.append((due, name, amount, model, res_id))
            allowed = {}
            ids_by_model = defaultdict(set)
            for _due, _name, _amount, model, res_id in pending:
                if model and res_id and model in self.env:
                    ids_by_model[model].add(res_id)
            for model, ids in ids_by_model.items():
                allowed[model] = set()
                records = self.env[model].sudo().browse(list(ids)).exists()
                for record in records:
                    if self._forecast_plan_record_company_ok(record):
                        allowed[model].add(record.id)
            settled = self._forecast_plan_board_settled_keys()
            window_start = fields.Date.to_date(wizard.period_start) if wizard.period_start else False
            pending = self._forecast_plan_keep_latest_document_rows(pending)
            seen = set()
            for due, name, amount, model, res_id in pending:
                if model and res_id and res_id not in allowed.get(model, ()):
                    continue
                if window_start and due < window_start:
                    continue
                if due.year > 2027:
                    continue
                due_key = fields.Date.to_string(due)
                if model and res_id and (model, res_id, due_key) in settled:
                    continue
                buckets = self._forecast_plan_buckets_for_date(due)
                if not buckets:
                    continue
                for bucket in buckets:
                    marker = (bucket, model or "", res_id or 0, due_key, round(amount, 2))
                    if marker in seen:
                        continue
                    seen.add(marker)
                    grouped[bucket].append({
                        "date": self._forecast_plan_format_date(due, bucket),
                        "date_sort": due,
                        "date_iso": due_key,
                        "name": name,
                        "amount": self._forecast_plan_format_amount(amount),
                        "amount_num": amount,
                        "res_id": res_id or False,
                        "model": model or False,
                    })
        finally:
            wizard.unlink()
        return grouped

    _PLAN_CLIENT_CODE_RE = re.compile(
        r"^(?:P[-_]\d+|PPC/|CPT/)\s*[-–]?\s*",
        re.IGNORECASE,
    )

    def _forecast_plan_trim_words(self, name, word_count, limit):
        parts = [part for part in (name or "").split() if part]
        text = " ".join(parts[:word_count])
        if len(text) > limit:
            text = text[:limit].rsplit(" ", 1)[0] or text[:limit]
        return text.strip()

    def _forecast_plan_client_from_label(self, label):
        """Project/shell label → short client, e.g. P-4484 Mohin → Mohin."""
        text = (label or "").strip()
        if not text:
            return ""
        text = self._PLAN_CLIENT_CODE_RE.sub("", text).strip(" -/")
        paren = re.search(r"\(([^)]+)\)", text)
        if paren and paren.group(1).strip():
            text = paren.group(1).strip()
        else:
            text = re.split(r"\s+/\s+|\s+-\s+", text, maxsplit=1)[0].strip()
        return self._forecast_plan_trim_words(text, 4, 22)

    def _forecast_plan_client_short(self, contract):
        if not contract:
            return ""
        project = contract.source_project_id
        label = (project.name or "").strip() if project else ""
        if not label:
            label = (contract.cpabooks_shell_label or "").strip()
        client = self._forecast_plan_client_from_label(label)
        if client:
            return client
        customer = contract.customer_id
        if customer and (customer.name or "").strip():
            stop = {"llc", "l.l.c", "l.l.c.", "ltd", "ltd.", "fzc", "fze", "company"}
            parts = [
                part for part in customer.name.split()
                if part.lower().strip(".,") not in stop
            ]
            return self._forecast_plan_trim_words(" ".join(parts) or customer.name, 2, 20)
        return ""

    _FORECAST_DOC_RE = re.compile(
        r"(?:\s*/\s*|\s+)?(?:QT/CPT|QT)/\d{2}/\d{2}/\d+"
        r"|(?:\s*/\s*|\s+)?CPT\.\d{2}-\d+",
        re.IGNORECASE,
    )

    def _forecast_plan_strip_doc_numbers(self, text):
        cleaned = self._FORECAST_DOC_RE.sub(" ", text or "")
        cleaned = re.sub(r"(?:\s*/\s*)+", " / ", cleaned)
        cleaned = re.sub(r"(?:^\s*/\s*|\s*/\s*$)", "", cleaned)
        return " ".join(cleaned.split()).strip(" /")

    def _forecast_plan_words_from_name(self, name, word_count=2):
        stop = {"llc", "l.l.c", "l.l.c.", "ltd", "ltd.", "fzc", "fze", "company"}
        parts = [
            part for part in (name or "").split()
            if part.lower().strip(".,") not in stop
        ]
        return self._forecast_plan_trim_words(" ".join(parts) or (name or ""), word_count, 24)

    def _forecast_plan_customer_words(self, contract):
        """First one or two words of the customer, else the short project name."""
        if not contract:
            return ""
        customer = contract.customer_id
        if customer and (customer.name or "").strip():
            return self._forecast_plan_words_from_name(customer.name, 2)
        return self._forecast_plan_trim_words(self._forecast_plan_client_short(contract), 2, 24)

    def _forecast_plan_esd_kind(self, plan):
        if plan.move_id:
            return "inv"
        if plan.sale_order_id:
            return "qt"
        if plan.project_task_id and not plan.service_contract_id and not plan.service_contract_line_id:
            return "task"
        return "cpt"

    def _forecast_plan_open_esd(self, plans):
        dated = plans.filtered(lambda plan: plan.esd_payment_date)
        if not dated:
            return dated
        open_plans = dated.filtered(
            lambda plan: (plan.esd_paid_amount or 0.0) + 0.004 < (plan.esd_amount or 0.0)
            or not (plan.esd_amount or 0.0)
        )
        use = open_plans or dated
        return use.sorted(key=lambda plan: (plan.esd_payment_date, plan.id))[:1]

    def _forecast_plan_receive_focus(self, line):
        """ESD date wins. No ESD → the cont. order date. Kind drives the name prefix."""
        chosen = self._forecast_plan_open_esd(line.payment_plan_line_ids)
        if chosen and chosen.esd_payment_date:
            remaining = (chosen.esd_amount or 0.0) - (chosen.esd_paid_amount or 0.0)
            if (chosen.esd_amount or 0.0) <= 0.0001 or remaining > 0.0001:
                return fields.Date.to_date(chosen.esd_payment_date), self._forecast_plan_esd_kind(chosen), chosen
        return fields.Date.to_date(line.invoice_due_date), "cpt", self.env["erp.document.payment.plan.line"]

    def _forecast_plan_receive_display_name(self, line, kind="cpt"):
        """CPT-AGC, Task-AGC, QT-AGC, or Inv-AGC. Stored order name stays."""
        words = self._forecast_plan_customer_words(line.contract_id)
        prefix = {"task": "Task", "qt": "QT", "inv": "Inv"}.get(kind, "CPT")
        if words:
            return "%s-%s" % (prefix, words)
        raw = self._forecast_plan_strip_doc_numbers(line.name or "")
        return raw or (line.name or "")

    def _forecast_plan_cont_order_receive_by_bucket(self):
        """To receive = unpaid CPT Cont. Orders. Date is the ESD, else the order date."""
        self.ensure_one()
        Line = self.env["erp.service.contract.line"].sudo()
        company = self.company_id
        lines = Line.search([
            ("invoice_due_date", "!=", False),
            ("amount", ">", 0),
            ("invoice_status", "not in", ("paid", "cancelled")),
        ], order="invoice_due_date, id")
        settled = self._forecast_plan_board_settled_keys()
        grouped = defaultdict(list)
        seen = set()
        shown_contracts = set()
        shown_plans = set()
        for line in lines:
            contract = line.contract_id
            if not contract:
                continue
            if company and contract.company_id and contract.company_id.id != company.id:
                continue
            invoice = line.invoice_id
            if invoice and (invoice.payment_state or "") in ("paid", "in_payment"):
                continue
            due, kind, open_plan = self._forecast_plan_receive_focus(line)
            if not due or due.year > 2027:
                continue
            due_key = fields.Date.to_string(due)
            if (line._name, line.id, due_key) in settled:
                continue
            if open_plan and (open_plan.esd_amount or 0.0) > 0.0001:
                amount = float(open_plan.esd_amount or 0.0) - float(open_plan.esd_paid_amount or 0.0)
            else:
                amount = float(line.amount or 0.0)
                if invoice and float(invoice.amount_residual or 0.0) > 0.0001:
                    amount = float(invoice.amount_residual or 0.0)
            if amount <= 0.0001:
                continue
            name = self._forecast_plan_receive_display_name(line, kind)
            buckets = self._forecast_plan_buckets_for_date(due)
            if not buckets:
                continue
            for bucket in buckets:
                marker = (bucket, line.id, due_key)
                if marker in seen:
                    continue
                seen.add(marker)
                grouped[bucket].append({
                    "date": self._forecast_plan_format_date(due, bucket),
                    "date_sort": due,
                    "date_iso": due_key,
                    "name": name,
                    "amount": self._forecast_plan_format_amount(amount),
                    "amount_num": amount,
                    "res_id": line.id,
                    "model": "erp.service.contract.line",
                    "plan_line_id": open_plan.id if open_plan else False,
                })
            shown_contracts.add(contract.id)
            if open_plan:
                shown_plans.add(open_plan.id)
        self._forecast_plan_append_task_receive(grouped, settled, shown_contracts, shown_plans)
        self._forecast_plan_append_project_receive(grouped, settled, shown_plans)
        self._forecast_plan_drop_same_amount_earlier_docs(grouped)
        return grouped

    def _forecast_plan_receive_doc_rank(self, row):
        """Later document wins: invoice, then CPT, then quotation, then task."""
        prefix = ((row.get("name") or "").split("-", 1) or [""])[0]
        return {"Inv": 4, "CPT": 3, "QT": 2, "Task": 1}.get(prefix, 0)

    def _forecast_plan_receive_customer_key(self, row):
        name = (row.get("name") or "").strip()
        if "-" not in name:
            return ""
        return " ".join(name.split("-", 1)[1].split()).lower()

    def _forecast_plan_drop_same_amount_earlier_docs(self, grouped):
        """Same customer, amount, and month on two forms: keep the later document.

        November CPT-AGC 700 hides November Task-AGC 700. Another month stays.
        Several CPT installments of that amount in the month stay.
        """
        piles = defaultdict(list)
        for bucket, rows in grouped.items():
            for row in rows:
                customer = self._forecast_plan_receive_customer_key(row)
                amount = round(float(row.get("amount_num") or 0.0), 2)
                due = fields.Date.to_date(row.get("date_sort")) if row.get("date_sort") else False
                if not customer or amount <= 0 or not due:
                    continue
                piles[(customer, amount, due.year, due.month)].append(row)
        drop = set()
        for items in piles.values():
            ranks = {self._forecast_plan_receive_doc_rank(row) for row in items}
            if len(ranks) < 2:
                continue
            top = max(ranks)
            for row in items:
                if self._forecast_plan_receive_doc_rank(row) < top:
                    drop.add(id(row))
        if not drop:
            return
        for bucket, rows in grouped.items():
            grouped[bucket][:] = [row for row in rows if id(row) not in drop]

    def _forecast_plan_task_receive_name(self, task):
        partner = task.partner_id
        words = self._forecast_plan_words_from_name(partner.name, 2) if partner else ""
        if not words:
            words = self._forecast_plan_trim_words(
                self._forecast_plan_client_from_label(task.name or ""), 2, 24
            )
        return ("Task-%s" % words) if words else (task.name or "")

    def _forecast_plan_task_open_amount(self, task):
        due = float(getattr(task, "service_amount_due", 0.0) or 0.0)
        if due > 0.0001:
            return due
        return float(task.service_amount or 0.0) - float(getattr(task, "service_amount_paid", 0.0) or 0.0)

    def _forecast_plan_append_task_receive(self, grouped, settled, shown_contracts, shown_plans):
        """Task payment plans and task ESD amounts that are not already a CPT row."""
        Task = self.env["project.task"].sudo()
        company = self.company_id
        added_tasks = set()
        seen = set()

        def add_row(task, due, amount, plan):
            if not task or task.id in added_tasks or amount <= 0.0001:
                return
            if not due or due.year > 2027:
                return
            if not self._forecast_plan_record_company_ok(task):
                return
            due_key = fields.Date.to_string(due)
            if ("project.task", task.id, due_key) in settled:
                return
            buckets = self._forecast_plan_buckets_for_date(due)
            if not buckets:
                return
            name = self._forecast_plan_task_receive_name(task)
            added_tasks.add(task.id)
            for bucket in buckets:
                marker = (bucket, "task", task.id, due_key)
                if marker in seen:
                    continue
                seen.add(marker)
                grouped[bucket].append({
                    "date": self._forecast_plan_format_date(due, bucket),
                    "date_sort": due,
                    "date_iso": due_key,
                    "name": name,
                    "amount": self._forecast_plan_format_amount(amount),
                    "amount_num": amount,
                    "res_id": task.id,
                    "model": "project.task",
                    "plan_line_id": plan.id if plan else False,
                })

        for plan in self._forecast_plan_unpaid_receive_lines():
            if plan.id in shown_plans:
                continue
            task = plan.project_task_id
            if not task:
                continue
            due = fields.Date.to_date(plan.esd_payment_date)
            amount = float(plan.esd_amount or 0.0) - float(plan.esd_paid_amount or 0.0)
            add_row(task, due, amount, plan)
        domain = [("service_amount_due", ">", 0)]
        if company:
            domain = ["&"] + domain + ["|", ("company_id", "=", False), ("company_id", "=", company.id)]
        if "service_amount_due" not in Task._fields:
            return
        for task in Task.search(domain):
            if task.id in added_tasks:
                continue
            contract = task.service_contract_id if "service_contract_id" in task._fields else False
            own_plans = task.payment_plan_line_ids if "payment_plan_line_ids" in task._fields else Task.env["erp.document.payment.plan.line"]
            if contract and contract.id in shown_contracts and not own_plans.filtered(
                lambda plan: plan.id not in shown_plans and plan.esd_payment_date
            ):
                continue
            esd = fields.Date.to_date(task.esd_payment_date) if task.esd_payment_date else False
            open_amount = self._forecast_plan_task_open_amount(task)
            if esd:
                amount = float(task.esd_amount or 0.0) if (task.esd_amount or 0.0) > 0.0001 else open_amount
                add_row(task, esd, amount, self.env["erp.document.payment.plan.line"])
                continue
            deadline = fields.Date.to_date(task.date_deadline) if task.date_deadline else False
            add_row(task, deadline, open_amount, self.env["erp.document.payment.plan.line"])

    def _forecast_plan_append_project_receive(self, grouped, settled, shown_plans):
        """Quick add rows that sit on the project and have no task."""
        seen = set()
        for plan in self._forecast_plan_unpaid_receive_lines():
            if plan.project_task_id or plan.id in shown_plans:
                continue
            project = plan.project_id
            if not project or not self._forecast_plan_record_company_ok(project):
                continue
            due = fields.Date.to_date(plan.esd_payment_date)
            amount = float(plan.esd_amount or 0.0) - float(plan.esd_paid_amount or 0.0)
            if not due or amount <= 0.0001 or due.year > 2027:
                continue
            due_key = fields.Date.to_string(due)
            if ("project.project", project.id, due_key) in settled:
                continue
            buckets = self._forecast_plan_buckets_for_date(due)
            if not buckets:
                continue
            name = project.display_name or project.name or ""
            for bucket in buckets:
                marker = (bucket, "project", plan.id, due_key)
                if marker in seen:
                    continue
                seen.add(marker)
                grouped[bucket].append({
                    "date": self._forecast_plan_format_date(due, bucket),
                    "date_sort": due,
                    "date_iso": due_key,
                    "name": name,
                    "amount": self._forecast_plan_format_amount(amount),
                    "amount_num": amount,
                    "res_id": project.id,
                    "model": "project.project",
                    "plan_line_id": plan.id,
                })

    def _forecast_plan_esd_bucket(self, esd_date):
        today = fields.Date.context_today(self)
        esd_date = fields.Date.to_date(esd_date) if esd_date else False
        if not esd_date:
            return False
        if esd_date < today:
            return "overdue"
        return self._forecast_plan_keep_bucket(
            self.env["erp.document.payment.plan.line"]._receive_bucket_for_date(
                esd_date, today
            )
        )

    def _forecast_plan_format_amount(self, amount):
        return "{:,.2f}".format(amount or 0.0)

    def _forecast_plan_format_date(self, value, bucket=None):
        if not value:
            return ""
        day = fields.Date.to_date(value)
        if bucket in ("7", "15", "21", "30") or (bucket or "").startswith("m"):
            return day.strftime("%d %b")
        return day.strftime("%d/%m/%Y")

    def _forecast_plan_sort_rows(self, rows):
        rows.sort(key=lambda rec: rec.get("date_sort") or date.min)
        return rows

    def _forecast_plan_receive_line_label(self, line):
        """Name + optional task id for To receive rows (CPT plans often have no task)."""
        task = line.project_task_id
        if not task and line.service_contract_id:
            income = self.income_line_ids.filtered(
                lambda rec: rec.contract_id.id == line.service_contract_id.id and rec.task_id
            )[:1]
            if income:
                task = income.task_id
        if task:
            return (task.display_name or task.name or "").strip(), task.id
        cpt = line.service_contract_id
        if cpt:
            label = (cpt.cpabooks_shell_label or cpt.name or "").strip()
            return label, False
        note = (line.notes or line.task_name or "").strip()
        return note, False

    def _forecast_plan_clip_name(self, name):
        text = " ".join((name or "").split())
        if len(text) <= 45:
            return text, text
        return text[:45], text

    def _forecast_plan_open_name_html(self, name, res_id, model):
        short, full = self._forecast_plan_clip_name(name)
        name_html = html_escape(short)
        title = html_escape(full)
        if not res_id or not model:
            return "<span title='%s'>%s</span>" % (title, name_html)
        return (
            "<a href='#' class='o_erp_forecast_plan_open' title='%s' "
            "data-model='%s' data-id='%s'>%s</a>"
            % (title, html_escape(model), int(res_id), name_html)
        )

    def _forecast_plan_date_stripe_class(self, date_label, date_tone_map):
        """Same date keeps one tone; each new date flips odd/even (not per row)."""
        key = (date_label or "").strip() or "__empty__"
        if key not in date_tone_map:
            date_tone_map[key] = len(date_tone_map) % 2
        return "o_erp_plan_odd" if date_tone_map[key] == 0 else "o_erp_plan_even"

    def _forecast_plan_group_amount(self, rows):
        return sum((row.get("amount_num") or 0.0) for row in rows)

    def _forecast_plan_group_ca(self, rows):
        return sum((row.get("ca") or 0) for row in rows)

    def _forecast_plan_pick_html(self, row, section):
        res_id = int(row.get("res_id") or 0)
        plan_line = int(row.get("plan_line_id") or 0)
        if not res_id and not plan_line:
            return ""
        return (
            "<input type='checkbox' class='o_erp_plan_pick' data-section='%s' "
            "data-model='%s' data-id='%s' data-date='%s' data-amount='%s' data-plan-line='%s'/>"
            % (
                html_escape(section or ""),
                html_escape(row.get("model") or ""),
                res_id,
                html_escape(row.get("date_iso") or ""),
                row.get("amount_num") or 0.0,
                plan_line,
            )
        )

    def action_open_quick_add(self, section=None):
        """Popup for To receive (project) or To pay (expenses type and name)."""
        self.ensure_one()
        pay = section == "pay"
        xmlid = (
            "co_erp_tally.view_erp_forecast_quick_add_pay_form"
            if pay
            else "co_erp_tally.view_erp_forecast_quick_add_plan_form"
        )
        view = self.env.ref(xmlid)
        context = {
            "default_esd_payment_date": fields.Date.to_string(fields.Date.context_today(self)),
            "forecast_quick_add": True,
        }
        if pay:
            context["forecast_quick_add_pay"] = True
            if self.company_id:
                context["forecast_quick_add_company_id"] = self.company_id.id
        return {
            "type": "ir.actions.act_window",
            "name": _("Quick add"),
            "res_model": "erp.document.payment.plan.line",
            "view_mode": "form",
            "views": [(view.id, "form")],
            "target": "new",
            "context": context,
        }

    def _forecast_plan_action_bar(self, section):
        if section == "todo":
            buttons = (
                "<button type='button' class='o_erp_plan_done_selected'>Done</button>"
                "<button type='button' class='o_erp_plan_delete_selected'>Delete</button>"
            )
        else:
            buttons = (
                "<button type='button' class='o_erp_plan_update_all'>Update</button>"
                "<button type='button' class='o_erp_plan_payment_done'>Payment done</button>"
                "<button type='button' class='o_erp_plan_delete_selected'>Delete</button>"
                "<button type='button' class='o_erp_plan_reset_due'>Reset Backlog</button>"
                "<button type='button' class='o_erp_plan_quick_add'>Quick add</button>"
            )
        return "<div class='o_erp_plan_col_actions' data-section='%s'>%s</div>" % (
            html_escape(section),
            buttons,
        )

    def _forecast_plan_board_style(self):
        return (
            ".o_erp_plan_col_actions{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 6px;}"
            ".o_erp_plan_col_actions button{border:1px solid #385266;background:#0f1a22;color:#dbe7f0;"
            "padding:4px 10px;border-radius:4px;font-size:11px;font-weight:700;cursor:pointer;}"
            ".o_erp_plan_done_selected{background:#14532d;border-color:#166534;}"
            ".o_erp_plan_delete_selected{background:#4a1616;border-color:#7a2a2a;}"
            ".o_erp_plan_payment_done{background:#1e3a5f;border-color:#1d4ed8;}"
            ".o_erp_plan_update_all{background:#0f766e;border-color:#115e59;color:#fff;}"
            ".o_erp_plan_reset_due{background:#7c2d12;border-color:#c2410c;color:#fff;}"
            ".o_erp_plan_quick_add{background:#1d4ed8;border-color:#1e40af;color:#fff;}"
            ".o_erp_plan_col_pick{width:28px;max-width:28px;text-align:center;}"
            ".o_erp_plan_col_kind{width:42px;max-width:42px;font-weight:700;}"
            ".o_erp_forecast_plan_col_todo .o_erp_plan_col_kind{color:#0f172a;}"
            ".o_erp_forecast_plan_col{max-height:calc(100vh - 260px);overflow-y:auto;}"
        )

    def _forecast_plan_board_script(self):
        return ""

    def _render_forecast_plan_side_table(self, title, name_header, groups, open_model, section="receive"):
        group_style = (
            "background-color:#0f766e !important;color:#ffffff !important;"
            "font-weight:700;"
        )
        rows = [
            self._forecast_plan_action_bar(section),
            "<table class='table table-sm o_erp_forecast_plan_table'>",
            "<colgroup><col class='o_erp_plan_col_pick'/><col class='o_erp_plan_col_date'/>"
            "<col class='o_erp_plan_col_name'/><col class='o_erp_plan_col_amt'/></colgroup>",
            "<thead><tr><th colspan='4'>%s</th></tr>" % html_escape(title),
            "<tr><th class='o_erp_plan_col_pick'><input type='checkbox' class='o_erp_plan_pick_all'/></th>"
            "<th class='o_erp_plan_col_date'>%s</th>"
            "<th class='o_erp_plan_col_name'>%s</th>"
            "<th class='text-right o_erp_plan_col_amt'>%s</th></tr></thead><tbody>"
            % (html_escape(_("Date")), html_escape(name_header), html_escape(_("Amount"))),
        ]
        for group in groups:
            count = len(group["rows"])
            # To receive / To pay: only the 7-day group stays open.
            expanded = "1" if group.get("key") == "7" else "0"
            date_tone_map = {}
            rows.append(
                "<tr class='o_erp_forecast_plan_group' data-bucket='%s' data-expanded='%s' data-default-expanded='%s'>"
                "<td colspan='3' style='%s'><span class='o_erp_plan_fold_icon'></span> %s "
                "(<span class='o_erp_plan_count'>%s</span>)</td>"
                "<td class='text-right o_erp_plan_sum' style='%s'>%s</td></tr>"
                % (
                    html_escape(group.get("key") or ""),
                    expanded,
                    expanded,
                    group_style,
                    html_escape(group["label"]),
                    count,
                    group_style,
                    html_escape(self._forecast_plan_format_amount(
                        self._forecast_plan_group_amount(group["rows"])
                    )),
                )
            )
            for row in group["rows"]:
                stripe = self._forecast_plan_date_stripe_class(
                    row.get("date"), date_tone_map
                )
                name_html = self._forecast_plan_open_name_html(
                    row["name"], row.get("res_id"), row.get("model") or open_model
                )
                rows.append(
                    "<tr class='o_erp_forecast_plan_row %s o_erp_forecast_plan_bucket_%s'>"
                    "<td class='o_erp_plan_col_pick'>%s</td>"
                    "<td class='o_erp_plan_col_date'>%s</td>"
                    "<td class='o_erp_plan_col_name'>%s</td>"
                    "<td class='text-right o_erp_plan_col_amt'>%s</td></tr>"
                    % (
                        stripe,
                        html_escape(group.get("key") or ""),
                        self._forecast_plan_pick_html(row, section),
                        html_escape(row["date"]),
                        name_html,
                        html_escape(row["amount"]),
                    )
                )
        rows.append("</tbody></table>")
        return "".join(rows)

    def _render_forecast_plan_todo_table(self, groups):
        group_style = (
            "background-color:#0f766e !important;color:#ffffff !important;"
            "font-weight:700;"
        )
        rows = [
            self._forecast_plan_action_bar("todo"),
            "<table class='table table-sm o_erp_forecast_plan_table o_erp_forecast_plan_todo'>",
            "<colgroup><col class='o_erp_plan_col_pick'/><col class='o_erp_plan_col_date'/>"
            "<col class='o_erp_plan_col_kind'/><col class='o_erp_plan_col_name'/></colgroup>",
            "<thead><tr><th colspan='4'>%s</th></tr>" % html_escape(_("Task To Do")),
            "<tr><th class='o_erp_plan_col_pick'><input type='checkbox' class='o_erp_plan_pick_all'/></th>"
            "<th class='o_erp_plan_col_date'>%s</th>"
            "<th class='o_erp_plan_col_kind'></th>"
            "<th class='o_erp_plan_col_name'>%s</th></tr></thead><tbody>"
            % (html_escape(_("Date")), html_escape(_("Task Name"))),
        ]
        for group in groups:
            count = len(group["rows"])
            # Task To Do: only Today stays open.
            expanded = "1" if group.get("key") == "today" else "0"
            date_tone_map = {}
            rows.append(
                "<tr class='o_erp_forecast_plan_group' data-bucket='%s' data-expanded='%s' data-default-expanded='%s'>"
                "<td colspan='4' style='%s'><span class='o_erp_plan_fold_icon'></span> %s "
                "(<span class='o_erp_plan_count'>%s</span>)</td></tr>"
                % (
                    html_escape(group.get("key") or ""),
                    expanded,
                    expanded,
                    group_style,
                    html_escape(group["label"]),
                    count,
                )
            )
            for row in group["rows"]:
                stripe = self._forecast_plan_date_stripe_class(
                    row.get("date"), date_tone_map
                )
                name_html = self._forecast_plan_open_name_html(
                    row["name"], row.get("res_id"), row.get("model") or "project.task"
                )
                rows.append(
                    "<tr class='o_erp_forecast_plan_row %s o_erp_forecast_plan_bucket_%s'>"
                    "<td class='o_erp_plan_col_pick'>%s</td>"
                    "<td class='o_erp_plan_col_date'>%s</td>"
                    "<td class='o_erp_plan_col_kind'>%s</td>"
                    "<td class='o_erp_plan_col_name'>%s</td></tr>"
                    % (
                        stripe,
                        html_escape(group.get("key") or ""),
                        self._forecast_plan_pick_html(row, "todo"),
                        html_escape(row.get("date") or ""),
                        html_escape(row.get("kind") or ""),
                        name_html,
                    )
                )
        rows.append("</tbody></table>")
        return "".join(rows)

    @api.depends()
    def _compute_payment_plan_board_html(self):
        PlanLine = self.env["erp.document.payment.plan.line"]
        today = fields.Date.context_today(self)
        for forecast in self:
            if not self.env.context.get("skip_forecast_plan_esd_sync"):
                forecast._forecast_plan_sync_single_esd_amounts()
            keys = forecast._forecast_plan_bucket_keys()
            board_keys = ["overdue"] + keys
            pay = forecast._forecast_plan_unpaid_pay_lines()
            # Cont. Orders (L2 CPT Cont. Order) — same Nov/overdue totals as Cont. Order list
            receive_by = forecast._forecast_plan_cont_order_receive_by_bucket()
            pay_by = defaultdict(list)
            for line in pay:
                for bucket in forecast._forecast_plan_buckets_for_date(line.esd_payment_date):
                    pay_by[bucket].append(line)
            receive_groups = []
            pay_groups = []
            expense_years = forecast._forecast_expense_year_amount_totals()
            for board_key in board_keys:
                serial = 0 if board_key == "overdue" else keys.index(board_key) + 1
                rec_rows = list(receive_by.get(board_key) or [])
                forecast._forecast_plan_sort_rows(rec_rows)
                pay_rows = []
                for line in pay_by.get(board_key) or []:
                    if board_key == "30" and not (line.esd_amount or 0.0):
                        continue
                    spt = line.spt_id
                    if not spt and line.spt_line_id:
                        spt = line.spt_line_id.spt_id
                    name = ""
                    res_id = False
                    if spt:
                        name = (
                            spt.expense_name
                            or (spt.expense_name_id.name if spt.expense_name_id else "")
                            or spt.display_name
                            or spt.name
                            or ""
                        )
                        res_id = spt.id
                    if not name:
                        name = (line.notes or "").strip()
                    pay_rows.append({
                        "date": forecast._forecast_plan_format_date(
                            line.esd_payment_date, board_key
                        ),
                        "date_sort": fields.Date.to_date(line.esd_payment_date),
                        "date_iso": fields.Date.to_string(line.esd_payment_date),
                        "name": name,
                        "amount": forecast._forecast_plan_format_amount(line.esd_amount),
                        "amount_num": line.esd_amount or 0.0,
                        "res_id": res_id,
                        "model": "erp.service.spt" if spt else False,
                        "plan_line_id": line.id,
                    })
                if not pay_rows and (
                    board_key == "this_year"
                    or (board_key.startswith("y") and board_key[1:].isdigit())
                ):
                    year = today.year if board_key == "this_year" else int(board_key[1:])
                    amount = expense_years.get(year) or 0.0
                    if amount:
                        due = PlanLine._date_with_due_day(year, 12, 15)
                        pay_rows.append({
                            "date": forecast._forecast_plan_format_date(due, board_key),
                            "date_sort": due,
                            "name": _("All SPT — Year %s") % year,
                            "amount": forecast._forecast_plan_format_amount(amount),
                            "amount_num": amount,
                            "res_id": False,
                        })
                forecast._forecast_plan_sort_rows(pay_rows)
                receive_groups.append({
                    "key": board_key,
                    "label": forecast._forecast_plan_receive_label(board_key, serial),
                    "rows": rec_rows,
                })
                pay_groups.append({
                    "key": board_key,
                    "label": forecast._forecast_plan_pay_label(board_key, serial),
                    "rows": pay_rows,
                })
            forecast.payment_plan_board_html = (
                "<div class='o_erp_forecast_plan_board_wrap' data-forecast-id='%s'>"
                "<style>%s</style>"
                "<div class='o_erp_forecast_plan_toolbar'>"
                "<button type='button' class='btn btn-secondary o_erp_forecast_plan_expand_toggle'>"
                "%s</button>"
                "<div class='o_erp_forecast_plan_origin_hits' hidden='hidden'></div>"
                "</div>"
                "<div class='o_erp_forecast_plan_board'>"
                "<div class='o_erp_forecast_plan_col o_erp_forecast_plan_col_receive'>%s</div>"
                "<div class='o_erp_forecast_plan_col o_erp_forecast_plan_col_pay'>%s</div>"
                "</div>%s</div>"
            ) % (
                forecast.id,
                forecast._forecast_plan_board_style(),
                html_escape(_("Expand Toggle")),
                forecast._render_forecast_plan_side_table(
                    _("To receive"), _("Task Name"), receive_groups, "project.task", "receive"
                ),
                forecast._render_forecast_plan_side_table(
                    _("To pay"), _("Expenses Name"), pay_groups, "erp.service.spt", "pay"
                ),
                forecast._forecast_plan_board_script(),
            )

    @api.model
    def _unlink_forecast_plan_lines_after_horizon(self):
        self._purge_per_task_forecast_plan_slots()
        return True

    @api.model
    def _apply_current_month_esd_on_forecast_plan_lines(self):
        return True

    def search_origin_tasks_for_plan(self, keyword):
        """Clone Task List Search: name / project / partner / group / scope / CPT."""
        self.ensure_one()
        needle = (keyword or "").strip()
        if not needle:
            return []
        Task = self.env["project.task"].with_context(active_test=False)
        domain = [
            "|", "|", "|", "|", "|",
            ("name", "ilike", needle),
            ("project_id", "ilike", needle),
            ("partner_id", "ilike", needle),
            ("customer_group_id", "ilike", needle),
            ("contract_scope_id", "ilike", needle),
            ("service_contract_id", "ilike", needle),
        ]
        tasks = Task.search(domain, limit=40, order="name")
        hits = []
        for task in tasks:
            partner = ""
            if "partner_id" in task._fields and task.partner_id:
                partner = task.partner_id.display_name or task.partner_id.name or ""
            hits.append({
                "id": task.id,
                "name": task.display_name or task.name or "",
                "partner": partner,
            })
        return hits

    def action_open_origin_task_plan(self, task_id):
        """Open the task popup (Payment Plan tab). Close returns to this board."""
        self.ensure_one()
        task = self.env["project.task"].browse(int(task_id or 0))
        if not task.exists():
            return False
        self.invalidate_cache(["payment_plan_board_html"], self.ids)
        action = task.get_formview_action()
        action["target"] = "new"
        ctx = dict(action.get("context") or {})
        ctx["cpa_focus_payment_plan"] = 1
        action["context"] = ctx
        return action

    def action_open_payment_plan(self):
        self.ensure_one()
        self._purge_per_task_forecast_plan_slots()
        self._ensure_forecast_year_total_plan_lines()
        tasks = self.income_line_ids.mapped("task_id")
        if tasks:
            tasks._sync_esd_header_from_payment_plan_lines()
        self.invalidate_cache(["payment_plan_board_html"], self.ids)
        board = self.env.ref("co_erp_tally.view_erp_forecast_payment_plan_board_form")
        action = self.env.ref(
            "co_erp_tally.action_erp_forecast_payment_plan_board"
        ).read()[0]
        action["res_id"] = self.id
        action["view_id"] = board.id
        action["views"] = [(board.id, "form")]
        action["view_mode"] = "form"
        action["context"] = {
            "form_view_ref": "co_erp_tally.view_erp_forecast_payment_plan_board_form",
        }
        return action

    @api.model
    def action_open_company_payment_plan(self):
        """Sidebar Payment: open this company's Forecast payment-plan board."""
        forecast = self.search(
            [("company_id", "=", self.env.company.id)],
            limit=1,
            order="id desc",
        )
        if not forecast:
            forecast = self.search([], limit=1, order="id desc")
        if not forecast:
            raise UserError(_("Create a Forecast first, then open Payment."))
        return forecast.action_open_payment_plan()

    def action_span_3(self):
        self.write({"month_span": "3"})
        self._sync_line_visibility()
        self._rollup_section_visible()
        return True

    def action_span_6(self):
        self.write({"month_span": "6"})
        self._sync_line_visibility()
        self._rollup_section_visible()
        return True

    def action_span_12(self):
        self.write({"month_span": "12"})
        self._sync_line_visibility()
        self._rollup_section_visible()
        return True

    def action_span_dues(self):
        self.write({"month_span": "dues"})
        self._sync_line_visibility()
        self._rollup_section_visible()
        return True

    def action_span_income_alloc(self):
        self.write({"month_span": "income_alloc", "forecast_active_tab": "income"})
        self._backfill_alloc_links()
        self._sync_line_visibility()
        self._rollup_section_visible()
        return True

    def action_span_expense_alloc(self):
        self.write({"month_span": "expense_alloc", "forecast_active_tab": "expense"})
        self._backfill_alloc_links()
        self._sync_line_visibility()
        self._rollup_section_visible()
        return True

    def _upsert_alloc_link(self, income_line, expense_line, amount):
        self.ensure_one()
        if not income_line or not expense_line:
            return self.env["erp.forecast.alloc.link"]
        Link = self.env["erp.forecast.alloc.link"]
        link = Link.search([
            ("income_line_id", "=", income_line.id),
            ("expense_line_id", "=", expense_line.id),
        ], limit=1)
        vals = {
            "forecast_id": self.id,
            "income_line_id": income_line.id,
            "expense_line_id": expense_line.id,
            "amount": amount or 0.0,
        }
        if link:
            link.write({"amount": amount or 0.0})
            return link
        return Link.create(vals)

    def _clear_alloc_link(self, income_line, expense_line):
        self.ensure_one()
        if not income_line or not expense_line:
            return
        self.env["erp.forecast.alloc.link"].search([
            ("income_line_id", "=", income_line.id),
            ("expense_line_id", "=", expense_line.id),
        ]).unlink()

    def _restore_alloc_links(self, saved_links):
        self.ensure_one()
        lines = self.income_line_ids | self.expense_line_ids
        by_task = {
            (line.task_id.id, line.line_side): line
            for line in lines.filtered(lambda rec: rec.task_id and not rec.display_type)
        }
        for item in saved_links:
            income = by_task.get((item.get("income_task_id"), "income"))
            expense = by_task.get((item.get("expense_task_id"), "expense"))
            if income and expense:
                self._upsert_alloc_link(income, expense, item.get("amount") or 0.0)
        self._sync_alloc_fields_from_links()

    def _sync_alloc_fields_from_links(self, lines=None):
        self.ensure_one()
        Link = self.env["erp.forecast.alloc.link"]
        if lines is None:
            lines = (self.income_line_ids | self.expense_line_ids).filtered(lambda rec: not rec.display_type)
        else:
            lines = lines.filtered(lambda rec: rec and not rec.display_type)
        for line in lines:
            if not line.partner_id:
                partner = line._resolved_partner()
                if partner:
                    line.partner_id = partner.id
            if line.line_side == "income":
                recs = Link.search([("income_line_id", "=", line.id)])
                others = recs.mapped("expense_line_id")
            else:
                recs = Link.search([("expense_line_id", "=", line.id)])
                others = recs.mapped("income_line_id")
            if not recs:
                if line.amount_allocated or line.alloc_partner_id:
                    line.write({
                        "amount_allocated": 0.0,
                        "alloc_partner_id": False,
                    })
                continue
            partners = self.env["res.partner"]
            for other in others:
                if not other.partner_id:
                    other_partner = other._resolved_partner()
                    if other_partner:
                        other.partner_id = other_partner.id
                partners |= other._resolved_partner()
            line.write({
                "amount_allocated": sum(recs.mapped("amount")),
                "alloc_partner_id": partners[0].id if partners else False,
            })

    def _backfill_alloc_links(self):
        """Create missing links from stored alloc_partner_id so both tables show the pair."""
        for forecast in self:
            Link = forecast.env["erp.forecast.alloc.link"]
            income_lines = forecast._side_line_records(data_only=True, side="income")
            expense_lines = forecast._side_line_records(data_only=True, side="expense")
            for line, opposite, as_expense in (
                (expense_lines, income_lines, True),
                (income_lines, expense_lines, False),
            ):
                for rec in line:
                    if not rec.alloc_partner_id or not rec.amount_allocated:
                        continue
                    if as_expense and Link.search_count([("expense_line_id", "=", rec.id)]):
                        continue
                    if not as_expense and Link.search_count([("income_line_id", "=", rec.id)]):
                        continue
                    candidates = opposite.filtered(lambda row: row.partner_id == rec.alloc_partner_id)
                    if not candidates:
                        continue
                    matched = candidates.filtered(
                        lambda row: abs((row.amount_current or 0.0) - (rec.amount_allocated or 0.0)) < 0.51
                    )
                    chosen = matched[:1] or (candidates[:1] if len(candidates) == 1 else candidates[:1])
                    if as_expense:
                        forecast._upsert_alloc_link(chosen, rec, rec.amount_allocated or 0.0)
                    else:
                        forecast._upsert_alloc_link(rec, chosen, rec.amount_allocated or 0.0)
            forecast._sync_alloc_fields_from_links()

    def _clear_line_selections(self, keep_ids=None):
        """Clear forecast row checkboxes (optionally keep some ids)."""
        self.ensure_one()
        keep = set(keep_ids or [])
        lines = (self.income_line_ids | self.expense_line_ids).filtered(
            lambda line: line.line_selected and line.id not in keep
        )
        if lines:
            lines.with_context(skip_forecast_visibility=True).write({"line_selected": False})
        return True

    def action_clear_line_selections(self):
        """Public: clear all row ticks (form open / select-all reset)."""
        for rec in self:
            rec._clear_line_selections()
        return True

    def action_load_alloc_partner(self, line_ids=None):
        """Popup the opposite-side month tasks, grouped by partner, to fill allocation."""
        self.ensure_one()
        # Keep tab in sync with alloc span so stale opposite-side ticks are ignored
        span = self.month_span or ""
        if span == "income_alloc":
            self.forecast_active_tab = "income"
        elif span == "expense_alloc":
            self.forecast_active_tab = "expense"

        ui_ids = [int(i) for i in (line_ids or []) if i]
        if ui_ids:
            targets = self.env["erp.forecast.line"].browse(ui_ids).exists().filtered(
                lambda line: line.forecast_id.id == self.id and not line.display_type
            )
        else:
            targets = self._selected_data_lines()

        # Always collapse to the active Income/Expense side (stale ticks on the other tab)
        if len(targets) > 1:
            tab = self.forecast_active_tab or "income"
            side = "expense" if tab == "expense" else "income"
            side_targets = targets.filtered(lambda line: line.line_side == side)
            if side_targets:
                targets = side_targets

        if not targets:
            raise UserError(_("Select one task with the checkbox, then Load Partner Name."))
        if len(targets) != 1:
            names = ", ".join(
                (t.line_label or t.task_id.display_name or str(t.id)) for t in targets[:5]
            )
            raise UserError(_(
                "Select exactly one task with the checkbox, then Load Partner Name.\n"
                "Currently selected (%s): %s"
            ) % (len(targets), names))
        target = targets[0]
        # Drop all ticks now — wizard holds the target; avoids stale double-select later
        self._clear_line_selections()
        source_side = "income" if target.line_side == "expense" else "expense"
        wizard = self.env["erp.forecast.alloc.pick.wizard"].create({
            "forecast_id": self.id,
            "target_line_id": target.id,
            "source_side": source_side,
            "wizard_mode": "pick",
        })
        wizard._load_lines()
        title = _("Income tasks — %s") if source_side == "income" else _("Expense tasks — %s")
        return {
            "type": "ir.actions.act_window",
            "name": title % (self.dues_month_label or _("Current")),
            "res_model": "erp.forecast.alloc.pick.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
            "context": {"dialog_size": "extra-large"},
        }

    def action_open_alloc_links(self, line_ids=None):
        """Popup already-allocated partners so amounts can be changed."""
        self.ensure_one()
        lines = self._selected_data_lines(line_ids)
        if len(lines) != 1:
            raise UserError(_("Click the allocated partner names on one task row."))
        target = lines[0]
        Link = self.env["erp.forecast.alloc.link"]
        has_links = bool(
            Link.search_count([("income_line_id", "=", target.id)])
            if target.line_side == "income"
            else Link.search_count([("expense_line_id", "=", target.id)])
        )
        if not has_links:
            raise UserError(_("No allocations on this task yet. Use Load Partner Name."))
        source_side = "income" if target.line_side == "expense" else "expense"
        wizard = self.env["erp.forecast.alloc.pick.wizard"].create({
            "forecast_id": self.id,
            "target_line_id": target.id,
            "source_side": source_side,
            "wizard_mode": "edit",
        })
        wizard._load_lines()
        return {
            "type": "ir.actions.act_window",
            "name": _("Allocated partners — %s") % (self.dues_month_label or _("Current")),
            "res_model": "erp.forecast.alloc.pick.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
            "context": {"dialog_size": "extra-large"},
        }

    def _rollup_section_visible(self):
        """Section totals/count = currently shown task rows (No Zero / month span)."""
        for forecast in self:
            if forecast.frequency_view_mode == "none":
                continue
            for side in ("income", "expense"):
                lines = forecast._side_line_records(side=side)
                current = None
                members = []
                for line in list(lines) + [None]:
                    if line is None or line.display_type == "line_section":
                        if current is not None:
                            shown = forecast._shown_group_members(members)
                            vals = forecast._section_rollup_vals(shown)
                            label = current.section_name or (current.name or "").rsplit(" (", 1)[0]
                            vals["name"] = "%s (%s)" % (label, len(shown))
                            current.with_context(
                                skip_forecast_visibility=True,
                                skip_forecast_paid_rollup=True,
                            ).write(vals)
                        if line is None:
                            break
                        current = line
                        members = []
                    else:
                        members.append(line)
        return True

    def _rollup_section_paid(self):
        for forecast in self:
            for side in ("income", "expense"):
                lines = forecast._side_line_records(side=side)
                current = None
                members = []
                for line in list(lines) + [None]:
                    if line is None or line.display_type == "line_section":
                        if current is not None:
                            shown = forecast._shown_group_members(members)
                            paid = sum(member.amount_paid or 0.0 for member in shown)
                            if (current.amount_paid or 0.0) != paid:
                                current.with_context(skip_forecast_paid_rollup=True).write({"amount_paid": paid})
                        if line is None:
                            break
                        current = line
                        members = []
                    else:
                        members.append(line)
        return True

    def _renumber_line_sr(self):
        self.ensure_one()
        for side in ("income", "expense"):
            number = 0
            for line in self._side_line_records(side=side):
                if line.display_type:
                    if line.line_sr:
                        line.line_sr = 0
                    continue
                number += 1
                if line.line_sr != number:
                    line.line_sr = number
        return True

    def _refresh_income_grouping(self):
        self.ensure_one()
        self._drop_hidden_inactive_lines()
        if self.frequency_view_mode == "frequency":
            self._reorganize_by_frequency()
        elif self.frequency_view_mode == "status":
            self._reorganize_by_status()
        elif self.frequency_view_mode == "in_progress":
            self._reorganize_by_in_progress()
        elif self.frequency_view_mode == "scope":
            self._reorganize_by_scope()
        elif self.frequency_view_mode == "expense_type":
            self._reorganize_by_named_groups(self._expense_type_label)
        elif self.frequency_view_mode == "client":
            self._reorganize_by_client()
        elif self.frequency_view_mode == "project":
            self._reorganize_by_project()
        else:
            self._renumber_line_sr()
        self._sync_line_visibility()
        self._rollup_section_visible()
        return True

    def _selected_data_lines(self, line_ids=None):
        self.ensure_one()
        if line_ids:
            id_set = set(line_ids)
            return self.env["erp.forecast.line"].browse(list(id_set)).exists().filtered(
                lambda line: line.forecast_id.id == self.id and not line.display_type
            )
        return (self.income_line_ids | self.expense_line_ids).filtered(
            lambda line: not line.display_type and line.line_selected
        )

    def _require_selected_data_lines(self, line_ids=None):
        lines = self._selected_data_lines(line_ids)
        if not lines:
            raise UserError(_("Select one or more rows with the checkbox first."))
        return lines

    def action_forecast_remove(self, line_ids=None):
        """Drop selected rows from this forecast only. Reload Task brings them back."""
        lines = self._require_selected_data_lines(line_ids)
        lines.unlink()
        return self._refresh_income_grouping()

    @api.model
    def _unlink_forecast_lines_for_tasks(self, tasks):
        if not tasks:
            return
        self.env["erp.forecast.line"].search([
            ("task_id", "in", tasks.ids),
            ("display_type", "=", False),
        ]).unlink()

    def _archive_forecast_tasks(self, line_ids=None):
        """Mark selected tasks inactive and drop them from every Forecast span."""
        lines = self._require_selected_data_lines(line_ids)
        tasks = lines.mapped("task_id")
        if tasks:
            tasks.with_context(
                skip_forecast_line_sync=True,
                skip_erp_service_rollup=True,
                mail_notrack=True,
                tracking_disable=True,
            ).write({"active": False})
        self._unlink_forecast_lines_for_tasks(tasks)
        leftover = lines.exists()
        if leftover:
            leftover.unlink()
        return self._refresh_income_grouping()

    def action_forecast_archive(self, line_ids=None):
        return self._archive_forecast_tasks(line_ids)

    def action_forecast_cancel(self, line_ids=None):
        lines = self._require_selected_data_lines(line_ids)
        tasks = lines.mapped("task_id")
        if tasks and "erp_task_status" in tasks._fields:
            tasks.write({"erp_task_status": "cancelled"})
        lines.unlink()
        return self._refresh_income_grouping()

    def action_forecast_delete(self, line_ids=None):
        lines = self._require_selected_data_lines(line_ids)
        mode = "cpt"
        if column_exists(self.env.cr, "erp_forecast", "income_table_mode"):
            mode = self.income_table_mode or "cpt"
        if mode == "cpt":
            contracts = lines.mapped("contract_id")
            if not contracts:
                raise UserError(_(
                    "These rows have no CPT. On Income / CPT use Load CPT/Task first, "
                    "or switch to Load Task to delete tasks."
                ))
            wizard = self.env["erp.service.cpt.delete.wizard"].create({
                "contract_ids": [(6, 0, contracts.ids)],
                "forecast_id": self.id,
            })
            view = self.env.ref(
                "co_erp_tally.view_erp_service_cpt_delete_wizard_form",
                raise_if_not_found=False,
            )
            return {
                "type": "ir.actions.act_window",
                "name": _("Delete CPT"),
                "res_model": "erp.service.cpt.delete.wizard",
                "res_id": wizard.id,
                "view_mode": "form",
                "views": [(view.id, "form")] if view else [(False, "form")],
                "target": "new",
            }
        tasks = lines.mapped("task_id")
        omit = [(4, task.id) for task in tasks if task]
        if omit:
            self.write({"income_omitted_task_ids": omit})
        lines.with_context(skip_forecast_spt_omit=True).unlink()
        if tasks:
            tasks.with_context(skip_forecast_line_sync=True).unlink()
        return self._refresh_income_grouping()

    def action_forecast_set_active(self, line_ids=None):
        lines = self._require_selected_data_lines(line_ids)
        tasks = lines.mapped("task_id")
        if tasks:
            tasks.write({"active": True})
        lines.write({"line_selected": False})
        return True

    def action_forecast_set_inactive(self, line_ids=None):
        return self._archive_forecast_tasks(line_ids)

    def action_toggle_show_inactive_tasks(self, line_ids=None):
        self.ensure_one()
        self.income_show_inactive_tasks = not self.income_show_inactive_tasks
        return self.action_load_task()

    def action_toggle_show_inactive_projects(self, line_ids=None):
        self.ensure_one()
        self.income_show_inactive_projects = not self.income_show_inactive_projects
        return self.action_load_task()

    def action_forecast_exclude_project(self, line_ids=None):
        """Drop the selected task's project (and all its tasks) from this forecast only.

        Tasks and projects stay active elsewhere. Reload Task does not bring them back
        unless Show excluded projects is on. Click again on an already-excluded project
        while that toggle is on to put it back into the budget.
        """
        self.ensure_one()
        lines = self._require_selected_data_lines(line_ids)
        Task = self.env["project.task"].with_context(active_test=False)
        tasks = Task.browse(lines.mapped("task_id").ids)
        projects = tasks.mapped("project_id")
        if not projects:
            raise UserError(_("Selected tasks have no project to exclude."))
        side = (lines[:1].line_side if lines else False) or self._forecast_side()
        already = projects.filtered(lambda project: project in self._excluded_projects(side))
        if already and len(already) == len(projects) and self._show_excluded(side):
            if side == "expense":
                self.expense_excluded_project_ids = [(3, project.id) for project in projects]
            else:
                self.income_excluded_project_ids = [(3, project.id) for project in projects]
            return self.action_load_task()
        if side == "expense":
            self.expense_excluded_project_ids = [(4, project.id) for project in projects]
        else:
            self.income_excluded_project_ids = [(4, project.id) for project in projects]
        if not self._show_excluded(side):
            project_ids = set(projects.ids)
            drop = self._side_line_records(data_only=True, side=side).filtered(
                lambda line: line.task_id
                and line.task_id.project_id
                and line.task_id.project_id.id in project_ids
            )
            if drop:
                drop.unlink()
        return self._refresh_income_grouping()

    def action_toggle_show_excluded_projects(self, line_ids=None):
        self.ensure_one()
        if self._forecast_side() == "expense":
            self.expense_show_excluded_projects = not self.expense_show_excluded_projects
        else:
            self.income_show_excluded_projects = not self.income_show_excluded_projects
        return self.action_load_task()

    def action_set_forecast_tab(self, tab="income"):
        self.ensure_one()
        if tab not in ("income", "expense"):
            tab = "income"
        self.forecast_active_tab = tab
        return True

    def _line_has_displayed_amount(self, line, month_keys=None):
        if (line.contract_amount or 0.0):
            return True
        keys = month_keys or self._visible_month_keys()
        return any((getattr(line, "amount_%s" % key) or 0.0) for key in keys)

    def _income_visible_lines(self, hide_zero=None):
        """Task rows with no amount in the displayed months are dropped when hide_zero.

        Empty group headers (no remaining task rows) are dropped too.
        """
        self.ensure_one()
        lines = list(self._side_line_records())
        hide = self.income_hide_zero if hide_zero is None else hide_zero
        if not hide:
            return lines
        keys = self._visible_month_keys()
        kept = []
        idx = 0
        while idx < len(lines):
            line = lines[idx]
            if line.display_type == "line_section":
                members = []
                nxt = idx + 1
                while nxt < len(lines) and lines[nxt].display_type != "line_section":
                    members.append(lines[nxt])
                    nxt += 1
                visible = [member for member in members if self._line_has_displayed_amount(member, keys)]
                if visible:
                    kept.append(line)
                    kept.extend(visible)
                idx = nxt
            else:
                if self._line_has_displayed_amount(line, keys):
                    kept.append(line)
                idx += 1
        return kept

    def action_download_excel(self):
        """Download the Income table. Hidden zero-month tasks are omitted."""
        self.ensure_one()
        try:
            import xlsxwriter
        except ImportError as exc:
            raise UserError(_("xlsxwriter is required to export Excel files.")) from exc

        month_keys = self._visible_month_keys()
        month_labels = {
            "jul": "JUL", "aug": "AUG", "sep": "SEP", "oct": "OCT",
            "nov": "NOV", "dec": "DEC", "jan": "JAN", "feb": "FEB",
            "mar": "MAR", "apr": "APR", "may": "MAY", "jun": "JUN",
        }
        is_dues = self.month_span == "dues"
        is_alloc = (self.month_span or "") in ("income_alloc", "expense_alloc")
        headers = [_("Sr."), _("Task Name"), _("Inv. Frequency"), _("Contract Amount")]
        partner_header = _("Vendor Partner") if self._forecast_side() == "expense" else _("Customer Partner")
        headers.append(partner_header)
        if is_dues:
            headers += [self.dues_month_label or _("Current"), _("Paid"), _("Dues")]
        elif is_alloc:
            alloc_header = (
                _("Allocated from Customer")
                if self._forecast_side() == "expense"
                else _("Allocated from Vendors")
            )
            headers += [self.dues_month_label or _("Current"), alloc_header, _("Allocated Amount"), _("Pending")]
        else:
            headers += [month_labels[key] for key in month_keys]
            headers.append(_("Total"))
        ncols = len(headers)

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = workbook.add_worksheet("Expenses" if self._forecast_side() == "expense" else "Income")
        header_fmt = workbook.add_format({"bold": True, "bg_color": "#0F766E", "font_color": "#FFFFFF"})
        section_fmt = workbook.add_format({
            "bold": True, "bg_color": "#0F766E", "font_color": "#FFFFFF",
        })
        section_num_fmt = workbook.add_format({
            "bold": True, "bg_color": "#0F766E", "font_color": "#FFFFFF",
            "num_format": '#,##0;-#,##0;"-"',
        })
        number_fmt = workbook.add_format({"num_format": '#,##0;-#,##0;"-"'})
        for col, title in enumerate(headers):
            sheet.write(0, col, title, header_fmt)
        row_idx = 1
        sr = 0
        for line in self._income_visible_lines(hide_zero=True):
            if line.display_type == "line_section":
                for col in range(ncols):
                    sheet.write(row_idx, col, "", section_fmt)
                sheet.write(row_idx, 1, line.name or "", section_fmt)
                sheet.write_number(row_idx, 3, line.contract_amount or 0.0, section_num_fmt)
                if is_dues:
                    sheet.write_number(row_idx, 5, line.amount_current or 0.0, section_num_fmt)
                    sheet.write_number(row_idx, 6, line.amount_paid or 0.0, section_num_fmt)
                    sheet.write_number(row_idx, 7, line.amount_due or 0.0, section_num_fmt)
                elif is_alloc:
                    sheet.write_number(row_idx, 5, line.amount_current or 0.0, section_num_fmt)
                    sheet.write(row_idx, 6, "", section_fmt)
                    sheet.write_number(row_idx, 7, line.amount_allocated or 0.0, section_num_fmt)
                    sheet.write_number(row_idx, 8, line.amount_due or 0.0, section_num_fmt)
                else:
                    col = 5
                    span_total = 0.0
                    for key in month_keys:
                        month_val = getattr(line, "amount_%s" % key, 0.0) or 0.0
                        span_total += month_val
                        sheet.write_number(row_idx, col, month_val, section_num_fmt)
                        col += 1
                    sheet.write_number(row_idx, col, span_total, section_num_fmt)
                row_idx += 1
                continue
            sr += 1
            sheet.write_number(row_idx, 0, sr)
            sheet.write(row_idx, 1, line.task_id.display_name or "")
            sheet.write(row_idx, 2, dict(line._fields["invoice_frequency"].selection).get(line.invoice_frequency or "", ""))
            sheet.write_number(row_idx, 3, line.contract_amount or 0.0, number_fmt)
            sheet.write(row_idx, 4, line.partner_id.display_name or "")
            if is_dues:
                sheet.write_number(row_idx, 5, line.amount_current or 0.0, number_fmt)
                sheet.write_number(row_idx, 6, line.amount_paid or 0.0, number_fmt)
                sheet.write_number(row_idx, 7, line.amount_due or 0.0, number_fmt)
            elif is_alloc:
                sheet.write_number(row_idx, 5, line.amount_current or 0.0, number_fmt)
                sheet.write(row_idx, 6, line.alloc_partner_label or line.alloc_partner_id.display_name or "")
                sheet.write_number(row_idx, 7, line.amount_allocated or 0.0, number_fmt)
                sheet.write_number(row_idx, 8, line.amount_due or 0.0, number_fmt)
            else:
                col = 5
                span_total = 0.0
                for key in month_keys:
                    month_val = getattr(line, "amount_%s" % key, 0.0) or 0.0
                    span_total += month_val
                    sheet.write_number(row_idx, col, month_val, number_fmt)
                    col += 1
                sheet.write_number(row_idx, col, span_total, number_fmt)
            row_idx += 1
        workbook.close()
        filename = "%s.xlsx" % ((self.name or "Forecast").replace("/", "-"))
        attachment = self.env["ir.attachment"].create({
            "name": filename,
            "datas": base64.b64encode(output.getvalue()),
            "res_model": "erp.forecast",
            "res_id": self.id,
            "mimetype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "type": "binary",
        })
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % attachment.id,
            "target": "self",
        }


class ErpForecastLine(models.Model):
    _name = "erp.forecast.line"
    _description = "ERP Forecast Line"
    _order = "sequence asc, id asc"

    def _register_hook(self):
        res = super()._register_hook()
        try:
            if not table_exists(self.env.cr, self._table):
                if "erp.forecast" in self.env:
                    Forecast = self.env["erp.forecast"]
                    if not table_exists(self.env.cr, Forecast._table):
                        Forecast._auto_init()
                self._auto_init()
        except Exception:
            _logger.exception("erp.forecast.line table ensure failed")
        return res

    forecast_id = fields.Many2one("erp.forecast", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    line_sr = fields.Integer(string="Sr.", default=0)
    line_selected = fields.Boolean(string=" ", default=False)
    line_visible = fields.Boolean(default=True, index=True)
    display_type = fields.Selection(
        [("line_section", "Section")],
        default=False,
    )
    name = fields.Char(string="Section")
    section_name = fields.Char(string="Frequency Section")
    line_label = fields.Char(
        string="Task Name",
        compute="_compute_line_label",
        readonly=True,
    )
    currency_id = fields.Many2one(related="forecast_id.currency_id", store=True, readonly=True)
    task_id = fields.Many2one("project.task", string="Task Name")
    contract_id = fields.Many2one(
        "erp.service.contract",
        string="L4 CPT Cont. Regi",
        index=True,
        ondelete="set null",
    )
    spt_id = fields.Many2one(
        "erp.service.spt",
        string="L1 SPT Register",
        index=True,
        ondelete="set null",
    )
    partner_id = fields.Many2one("res.partner", string="Customer Partner")
    task_status = fields.Selection(
        [
            ("todo", "To Do"),
            ("in_progress", "In Progress"),
            ("done", "Done"),
            ("hold", "Hold"),
            ("follow_up", "Follow Up"),
            ("cancelled", "Cancelled"),
            ("undefined", "Undefined"),
            ("other", "Other"),
        ],
        string="Status",
        index=True,
    )
    line_side = fields.Selection(
        [("income", "Income"), ("expense", "Expenses")],
        default="income",
        required=True,
        index=True,
        string="Forecast Tab",
    )
    invoice_frequency = fields.Selection(
        selection=[
            ("monthly", "Monthly"),
            ("quarterly", "Quarterly"),
            ("quarterly_4m", "Quarterly (4 months)"),
            ("half_yearly", "Half Yearly"),
            ("yearly", "Yearly"),
            ("one_time", "One Time"),
            ("stagger_1", "Stagger 1"),
            ("stagger_2", "Stagger 2"),
            ("stagger_3", "Stagger 3"),
            ("daily", "Daily"),
        ],
        string="Inv. Frequency",
        index=True,
    )
    est_hours_freq = fields.Float(string="Est Hrs (Freq)", digits=(16, 1))
    assigned_user_id = fields.Many2one("res.users", string="Assigned To", index=True)
    avl_time_monthly = fields.Float(string="Avl Time", digits=(16, 1))
    contract_amount = fields.Float(digits=(16, 0))
    amount_jul = fields.Float(digits=(16, 0))
    amount_aug = fields.Float(digits=(16, 0))
    amount_sep = fields.Float(digits=(16, 0))
    amount_oct = fields.Float(digits=(16, 0))
    amount_nov = fields.Float(digits=(16, 0))
    amount_dec = fields.Float(digits=(16, 0))
    amount_jan = fields.Float(digits=(16, 0))
    amount_feb = fields.Float(digits=(16, 0))
    amount_mar = fields.Float(digits=(16, 0))
    amount_apr = fields.Float(digits=(16, 0))
    amount_may = fields.Float(digits=(16, 0))
    amount_jun = fields.Float(digits=(16, 0))
    amount_span_total = fields.Float(
        string="Total",
        compute="_compute_amount_span_total",
        digits=(16, 0),
    )
    amount_paid = fields.Float(string="Paid", digits=(16, 0))
    amount_current = fields.Float(
        string="Current",
        compute="_compute_dues_amounts",
        digits=(16, 0),
    )
    amount_due = fields.Float(
        string="Dues",
        compute="_compute_dues_amounts",
        digits=(16, 0),
    )
    alloc_partner_id = fields.Many2one(
        "res.partner",
        string="Alloc Partner",
        index=True,
    )
    alloc_partner_label = fields.Char(
        string="Allocated Partner",
        compute="_compute_alloc_partner_label",
    )
    amount_allocated = fields.Float(string="Allocated Amount", digits=(16, 0))
    alloc_link_as_income_ids = fields.One2many(
        "erp.forecast.alloc.link",
        "income_line_id",
        string="Alloc Links (Income)",
    )
    alloc_link_as_expense_ids = fields.One2many(
        "erp.forecast.alloc.link",
        "expense_line_id",
        string="Alloc Links (Expense)",
    )

    @api.model
    def _short_alloc_partner_name(self, name, max_letters=8):
        """Short brand label: 'AL MAAROOF GARAGE' -> 'al maroof', max 8 letters on the core word."""
        tokens = re.findall(r"[A-Za-z]+", name or "")
        skip = {
            "LLC", "LTD", "CO", "INC", "LLP", "FZE", "FZ", "FZCO", "PLC", "PJSC",
        }
        words = [token for token in tokens if token.upper() not in skip] or tokens
        if not words:
            return ""
        particles = {"AL", "EL", "THE", "DE", "DA"}
        if words[0].upper() in particles and len(words) > 1:
            return ("%s %s" % (words[0].lower(), words[1][:max_letters].lower())).strip()
        return words[0][:max_letters].lower()

    def _resolved_partner(self):
        """Partner on the line, or the task customer/vendor when the line field is empty."""
        self.ensure_one()
        if self.partner_id:
            return self.partner_id
        task = self.task_id
        if not task:
            return self.env["res.partner"]
        if (self.line_side or "") == "expense" and task.erp_vendor_partner_id:
            return task.erp_vendor_partner_id
        return task.partner_id

    def _alloc_display_partners(self):
        self.ensure_one()
        Partner = self.env["res.partner"]
        partners = Partner
        others = (
            self.alloc_link_as_income_ids.mapped("expense_line_id")
            if self.line_side == "income"
            else self.alloc_link_as_expense_ids.mapped("income_line_id")
        )
        for other in others:
            partners |= other._resolved_partner()
        if partners:
            return partners
        if self.alloc_partner_id:
            partners = self.alloc_partner_id
        forecast = self.forecast_id
        if forecast and self.partner_id:
            opposite = (
                forecast.expense_line_ids if self.line_side == "income" else forecast.income_line_ids
            )
            for rec in opposite.filtered(
                lambda row: not row.display_type
                and row.alloc_partner_id
                and row.alloc_partner_id == self.partner_id
                and (row.amount_allocated or 0.0)
            ):
                partners |= rec._resolved_partner()
        return partners

    @api.depends(
        "display_type",
        "alloc_partner_id",
        "alloc_partner_id.name",
        "amount_allocated",
        "partner_id",
        "line_side",
        "forecast_id",
        "task_id",
        "task_id.partner_id",
        "task_id.erp_vendor_partner_id",
        "alloc_link_as_income_ids.amount",
        "alloc_link_as_income_ids.expense_line_id.partner_id",
        "alloc_link_as_income_ids.expense_line_id.task_id",
        "alloc_link_as_income_ids.expense_line_id.task_id.partner_id",
        "alloc_link_as_income_ids.expense_line_id.task_id.erp_vendor_partner_id",
        "alloc_link_as_expense_ids.amount",
        "alloc_link_as_expense_ids.income_line_id.partner_id",
        "alloc_link_as_expense_ids.income_line_id.task_id",
        "alloc_link_as_expense_ids.income_line_id.task_id.partner_id",
        "forecast_id.income_line_ids.alloc_partner_id",
        "forecast_id.income_line_ids.amount_allocated",
        "forecast_id.expense_line_ids.alloc_partner_id",
        "forecast_id.expense_line_ids.amount_allocated",
    )
    def _compute_alloc_partner_label(self):
        for line in self:
            if line.display_type:
                line.alloc_partner_label = False
                continue
            partners = line._alloc_display_partners()
            if not partners:
                line.alloc_partner_label = False
                continue
            shorten = len(partners) >= 2
            names = []
            for partner in partners:
                full = partner.name or partner.display_name or ""
                names.append(line._short_alloc_partner_name(full) if shorten else full)
            line.alloc_partner_label = ", ".join(names)

    @api.depends(
        "amount_jul", "amount_aug", "amount_sep", "amount_oct", "amount_nov", "amount_dec",
        "amount_jan", "amount_feb", "amount_mar", "amount_apr", "amount_may", "amount_jun",
        "amount_paid",
        "amount_allocated",
        "forecast_id",
        "forecast_id.dues_month_key",
        "forecast_id.period_from",
        "forecast_id.period_to",
        "forecast_id.month_span",
    )
    def _compute_dues_amounts(self):
        for line in self:
            forecast = line.forecast_id
            key = forecast.dues_month_key if forecast else "jul"
            if not key and forecast:
                key = forecast._current_dues_month_key()
            current = getattr(line, "amount_%s" % (key or "jul"), 0.0) or 0.0
            paid = line.amount_paid or 0.0
            allocated = line.amount_allocated or 0.0
            line.amount_current = current
            span = (forecast.month_span or "") if forecast else ""
            if span in ("income_alloc", "expense_alloc"):
                line.amount_due = current - allocated
            else:
                line.amount_due = current - paid

    @api.depends(
        "display_type",
        "name",
        "section_name",
        "task_id",
        "task_id.name",
        "contract_id",
        "contract_id.cpabooks_shell_label",
        "contract_id.name",
        "spt_id",
        "spt_id.name",
        "spt_id.expense_name",
        "line_side",
    )
    def _compute_line_label(self):
        for line in self:
            if line.display_type == "line_section":
                line.line_label = line.name or line.section_name or _("No Scope")
                continue
            if (line.line_side or "") == "expense":
                spt = line.spt_id
                line.line_label = (
                    ((spt.expense_name or spt.display_name or spt.name) if spt else "")
                    or (line.name or "")
                )
                continue
            task = line.task_id
            cpt = line.contract_id
            cpt_label = ""
            if cpt:
                cpt_label = (cpt.cpabooks_shell_label or "").strip() or (cpt.name or "")
            task_label = (task.display_name or task.name) if task else ""
            mode = "cpt"
            forecast = line.forecast_id
            if (
                forecast
                and column_exists(self.env.cr, "erp_forecast", "income_table_mode")
            ):
                mode = forecast.income_table_mode or "cpt"
            if mode == "cpt":
                line.line_label = cpt_label or (line.name or "") or task_label
            else:
                line.line_label = task_label or (line.name or "")

    def _erp_resolve_cpt_contract(self):
        """L4 CPT Cont. Regi for this Forecast row (stored CPT, else task/project)."""
        self.ensure_one()
        Contract = self.env["erp.service.contract"]
        if self.contract_id:
            return self.contract_id
        task = self.task_id
        if not task:
            return Contract
        if "service_contract_id" in task._fields and task.service_contract_id:
            return task.service_contract_id
        if "linked_cpt_ids" in task._fields and task.linked_cpt_ids:
            return task.linked_cpt_ids[:1]
        project = task.project_id
        if project and "service_contract_id" in project._fields and project.service_contract_id:
            return project.service_contract_id
        return Contract

    def action_open_cpt_register(self):
        """Open CPT (income) or L1 SPT Register (expenses)."""
        self.ensure_one()
        if (self.line_side or "") == "expense" or self.spt_id:
            return self._action_open_spt_register()
        return self._action_open_cpt_register()

    def _action_open_spt_register(self):
        self.ensure_one()
        spt = self.spt_id
        view = self.env.ref(
            "co_erp_tally.erp_service_spt_view_form_register_extend",
            raise_if_not_found=False,
        )
        if not spt:
            raise UserError(_(
                "This expense line has no L1 SPT Register. Use Load SPT on Forecast."
            ))
        return {
            "type": "ir.actions.act_window",
            "name": _("SPT Cont. Register"),
            "res_model": "erp.service.spt",
            "res_id": spt.id,
            "view_mode": "form",
            "views": [(view.id, "form")] if view else [(False, "form")],
            "target": "current",
        }

    def _action_open_cpt_register(self):
        """Open L4 CPT Cont. Regi (AMC) instead of Income Line form."""
        self.ensure_one()
        cpt = self._erp_resolve_cpt_contract()
        view = self.env.ref(
            "co_erp_tally.erp_service_contract_form_view",
            raise_if_not_found=False,
        )
        tree = self.env.ref(
            "co_erp_tally.erp_service_contract_register_tree_view",
            raise_if_not_found=False,
        )
        if cpt:
            return {
                "type": "ir.actions.act_window",
                "name": _("L4 CPT Cont. Regi (AMC)"),
                "res_model": "erp.service.contract",
                "res_id": cpt.id,
                "view_mode": "form",
                "views": [(view.id, "form")] if view else [(False, "form")],
                "target": "new",
            }
        partner = self.partner_id
        if not partner and self.task_id:
            partner = self.task_id.partner_id or (
                self.task_id.project_id.partner_id if self.task_id.project_id else False
            )
        domain = [("customer_id", "=", partner.id)] if partner else []
        return {
            "type": "ir.actions.act_window",
            "name": _("L4 CPT Cont. Regi (AMC)"),
            "res_model": "erp.service.contract",
            "view_mode": "tree,form",
            "views": [
                (tree.id if tree else False, "tree"),
                (view.id if view else False, "form"),
            ],
            "domain": domain,
            "context": {
                "default_customer_id": partner.id if partner else False,
                "search_default_customer_id": partner.id if partner else False,
            },
            "target": "new",
        }

    def get_formview_action(self, access_uid=None):
        """Forecast click/open → L4 CPT Cont. Regi, not Income Line dialog."""
        return self.action_open_cpt_register()

    @api.depends(
        "amount_jul", "amount_aug", "amount_sep", "amount_oct", "amount_nov", "amount_dec",
        "amount_jan", "amount_feb", "amount_mar", "amount_apr", "amount_may", "amount_jun",
        "forecast_id.month_span",
        "forecast_id.period_from",
        "forecast_id.period_to",
    )
    def _compute_amount_span_total(self):
        for line in self:
            forecast = line.forecast_id
            if not forecast:
                line.amount_span_total = 0.0
                continue
            keys = forecast._visible_month_keys()
            line.amount_span_total = sum(
                (getattr(line, "amount_%s" % key) or 0.0) for key in keys
            )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.mapped("forecast_id")._sync_line_visibility()
        return lines

    def unlink(self):
        if not self.env.context.get("skip_forecast_spt_omit"):
            for line in self:
                if (
                    line.line_side == "expense"
                    and line.spt_id
                    and not line.display_type
                    and line.forecast_id
                ):
                    line.forecast_id.write({
                        "expense_omitted_spt_ids": [(4, line.spt_id.id)],
                    })
        return super().unlink()

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get("skip_forecast_visibility"):
            return res
        watch = {"sequence", "display_type", "amount_paid"} | {"amount_%s" % key for key in FORECAST_MONTH_KEYS}
        if watch & set(vals):
            self.mapped("forecast_id")._sync_line_visibility()
        if "amount_paid" in vals and not self.env.context.get("skip_forecast_paid_rollup"):
            self.mapped("forecast_id")._rollup_section_paid()
        if (
            not self.env.context.get("skip_forecast_line_sync")
            and {"contract_amount", "invoice_frequency"} & set(vals)
        ):
            self._push_forecast_amounts_to_cpt()
        return res

    def _push_forecast_amounts_to_cpt(self):
        """Income table edits write back to CPT (and task amount in Task mode)."""
        Contract = self.env["erp.service.contract"]
        for line in self:
            if line.display_type or (line.line_side or "") != "income":
                continue
            freq = line.invoice_frequency or "monthly"
            amount = line.contract_amount or 0.0
            amounts = Contract._financial_amounts_from_contract_amount(amount, freq)
            if line.contract_id:
                patch = {
                    "invoice_frequency": freq,
                    "contract_amount": amount,
                    "monthly_amount": amounts["monthly_amount"],
                    "quarterly_amount": amounts["quarterly_amount"],
                    "yearly_amount": amounts["yearly_amount"],
                    "invoice_value": amounts["invoice_value"],
                }
                if "half_yearly_amount" in line.contract_id._fields:
                    patch["half_yearly_amount"] = amounts.get("half_yearly_amount") or 0.0
                line.contract_id.with_context(skip_forecast_line_sync=True).write(patch)
            task = line.task_id
            if (
                task
                and column_exists(self.env.cr, "erp_forecast", "income_table_mode")
                and line.forecast_id.income_table_mode == "task"
                and "service_amount" in task._fields
            ):
                task.with_context(skip_forecast_line_sync=True).write({
                    "service_amount": amount,
                    "cpabooks_shell_invoice_frequency": freq,
                })

    def action_set_assignee_avl_time(self, hours):
        """Write Available Est Time. Monthly on Assigned To (user), not on the task."""
        self.ensure_one()
        user = self.assigned_user_id
        if not user and self.task_id:
            user = self.task_id.user_id
        if not user:
            raise UserError(_("Set Assigned To before entering Avl Time."))
        hours = hours or 0.0
        if user.partner_id:
            user.partner_id.sudo().write({"available_est_time_monthly": hours})
        self.avl_time_monthly = hours
        return True

    @api.model
    def _sync_from_tasks(self, tasks):
        if not tasks or self.env.context.get("skip_forecast_line_sync"):
            return True
        Forecast = self.env["erp.forecast"]
        lines = self.search([("task_id", "in", tasks.ids), ("display_type", "=", False)])
        drop = self.browse()
        for line in lines:
            task = line.task_id
            if Forecast._is_other_budget_type(task=task):
                drop |= line
                continue
            contract = (
                task.service_contract_id
                if "service_contract_id" in task._fields
                else self.env["erp.service.contract"]
            )
            vals = Forecast._forecast_line_vals_from_task(task, contract, forecast=line.forecast_id)
            vals.pop("task_id", None)
            super(ErpForecastLine, line).write(vals)
        forecasts = lines.mapped("forecast_id")
        if drop:
            forecasts |= drop.mapped("forecast_id")
            drop.unlink()
        forecasts._sync_line_visibility()
        return True


class ProjectTaskForecastSync(models.Model):
    _inherit = "project.task"

    def _erp_ensure_forecast_tables(self):
        """Restored DBs can have erp_services installed without forecast tables."""
        names = []
        for name in ("erp.forecast", "erp.forecast.line", "erp.forecast.alloc.link"):
            if name not in self.env:
                continue
            model = self.env[name]
            if not table_exists(self.env.cr, model._table):
                model._auto_init()
            names.append(name)
        if not names:
            return
        IrModel = self.env["ir.model"].sudo()
        missing = [
            name for name in names
            if not IrModel.search([("model", "=", name)], limit=1)
        ]
        if missing:
            IrModel._reflect_models(missing)
            self.env["ir.model.fields"].sudo()._reflect_fields(missing)
            self.env["ir.model.constraint"].sudo()._reflect_constraints(missing)

    def _auto_init(self):
        self._erp_ensure_forecast_tables()
        return super()._auto_init()

    erp_forecast_line_ids = fields.One2many(
        "erp.forecast.line",
        "task_id",
        string="Forecast",
        domain=[("display_type", "=", False)],
    )
    erp_task_open_state = fields.Selection(
        [("active", "Active"), ("inactive", "Inactive")],
        string="Task IA",
        compute="_compute_erp_task_open_state",
        inverse="_inverse_erp_task_open_state",
    )
    erp_task_type = fields.Selection(
        [("income", "Income"), ("expense", "Expenses"), ("other", "Others")],
        string="Task Type",
        default="income",
        required=True,
        index=True,
    )
    erp_vendor_partner_id = fields.Many2one(
        "res.partner",
        string="Vendor Partner",
        index=True,
    )
    erp_customer_partner_id = fields.Many2one(
        related="partner_id",
        string="Customer Partner",
        readonly=True,
    )
    erp_partners_partner_id = fields.Many2one(
        "res.partner",
        string="Partner's Partner",
        compute="_compute_erp_partners_partner_id",
        store=True,
        readonly=False,
        index=True,
        help="Partner's Partner of this task. Filled from the customer when the customer changes; "
             "can be changed per task (Task Information, under Customer name).",
    )

    @api.depends("partner_id")
    def _compute_erp_partners_partner_id(self):
        """Per task: default from the customer's Partner's Partner, then editable on the task."""
        for task in self:
            customer = task.partner_id
            if not customer:
                if not task.erp_partners_partner_id:
                    task.erp_partners_partner_id = False
                continue
            default = (
                customer.erp_partners_partner_id
                if "erp_partners_partner_id" in customer._fields
                else False
            ) or customer
            task.erp_partners_partner_id = default
    erp_is_expense_task = fields.Boolean(
        compute="_compute_erp_is_expense_task",
    )
    erp_task_expense_type = fields.Selection(
        [
            ("gt_family", "GT Family Expenses"),
            ("gt_abu_dhabi", "GT Abu Dhabi Expenses"),
            ("gt_auralee", "GT Auralee Expenses"),
            ("gt_sajid", "GT Sajid Expenses"),
            ("gt_visa_insurance", "GT Visa / Insurance Expense"),
            ("gt_vacation", "GT Vacation Expenses"),
            ("gt_vehicle", "GT Vehicle Expenses"),
            ("gt_server", "GT Server Expenses"),
            ("gt_card_pay", "GT CARD PAY"),
            ("gt_salaries", "GT Salaries"),
            ("gt_house_rent", "GT House Rent & Utilities"),
            ("gt_backlog", "GT Backlog Payments"),
            ("gt_loan_interest", "GT Loan and Interest Payment"),
        ],
        string="Expenses Type",
    )

    @api.depends("erp_task_type")
    def _compute_erp_is_expense_task(self):
        for task in self:
            task.erp_is_expense_task = task.erp_task_type == "expense"

    @api.onchange("erp_vendor_partner_id", "erp_task_type")
    def _onchange_erp_vendor_partner_id(self):
        for task in self:
            task.erp_is_expense_task = task.erp_task_type == "expense"
            if task.erp_task_type == "expense":
                task.partner_id = task.erp_vendor_partner_id

    @api.onchange("partner_id", "contract_scope_id", "erp_partners_partner_id")
    def _onchange_erp_partners_partner_refresh_task_name(self):
        """When Partner's Partner ≠ Customer → suffix first two words on Task Name."""
        Lead = self.env["crm.lead"]
        for task in self:
            customer = task.partner_id
            pp = task.erp_partners_partner_id
            if not customer or not pp:
                continue
            lead = False
            if "crm_id" in task._fields and task.crm_id:
                lead = task.crm_id
            elif task.project_id and getattr(task.project_id, "crm_lead_id", False):
                lead = task.project_id.crm_lead_id
            if not lead:
                # Fallback: only append/remove suffix on existing name
                suffix = Lead._cpabooks_partners_partner_suffix(customer=customer, partners_partner=pp)
                base = (task.name or "").strip()
                # strip old trailing (Something Something)
                base = re.sub(r"\s*\([^)]*\)\s*$", "", base).strip()
                task.name = "%s%s" % (base, suffix) if suffix else base
                continue
            short = lead._cpabooks_cpt_customer_label()
            task.name = lead._get_cpt_display_name(
                partner=customer,
                with_scope=True,
                scope=task.contract_scope_id,
                short_name=short,
                partners_partner=pp,
            )

    @api.model_create_multi
    def create(self, vals_list):
        Partner = self.env["res.partner"]
        partner_ids = set()
        for vals in vals_list:
            partner_id = vals.get("partner_id")
            if not partner_id and vals.get("project_id"):
                project = self.env["project.project"].browse(vals["project_id"])
                partner = project._erp_service_customer_partner() if project else False
                partner_id = partner.id if partner else False
            if partner_id:
                partner_ids.add(partner_id)
        if partner_ids and "erp_partners_partner_id" in Partner._fields:
            Partner.browse(list(partner_ids))._erp_ensure_partners_partner_default()
        return super().create(vals_list)

    erp_forecast_year_matrix_html = fields.Html(
        string="Forecast by Year",
        compute="_compute_erp_forecast_year_matrix_html",
        sanitize=False,
    )
    forecast_amount_paid = fields.Float(
        string="Forecast Paid",
        compute="_compute_forecast_amount_paid",
        store=True,
        digits=(16, 0),
    )

    @api.depends("erp_forecast_line_ids.amount_paid", "erp_forecast_line_ids.display_type")
    def _compute_forecast_amount_paid(self):
        if not table_exists(self.env.cr, "erp_forecast_line"):
            self._erp_ensure_forecast_tables()
        if not table_exists(self.env.cr, "erp_forecast_line"):
            for task in self:
                task.forecast_amount_paid = 0.0
            return
        for task in self:
            task.forecast_amount_paid = sum(
                (line.amount_paid or 0.0)
                for line in task.erp_forecast_line_ids
                if not line.display_type
            )

    @api.depends("active")
    def _compute_erp_task_open_state(self):
        for task in self:
            task.erp_task_open_state = "active" if task.active else "inactive"

    def _inverse_erp_task_open_state(self):
        for task in self:
            want_active = task.erp_task_open_state != "inactive"
            if task.active != want_active:
                task.active = want_active

    @api.depends(
        "erp_forecast_line_ids",
        "erp_forecast_line_ids.forecast_id",
        "erp_forecast_line_ids.forecast_id.name",
        "erp_forecast_line_ids.forecast_id.period_from",
        "erp_forecast_line_ids.contract_amount",
        "erp_forecast_line_ids.amount_jul",
        "erp_forecast_line_ids.amount_aug",
        "erp_forecast_line_ids.amount_sep",
        "erp_forecast_line_ids.amount_oct",
        "erp_forecast_line_ids.amount_nov",
        "erp_forecast_line_ids.amount_dec",
        "erp_forecast_line_ids.amount_jan",
        "erp_forecast_line_ids.amount_feb",
        "erp_forecast_line_ids.amount_mar",
        "erp_forecast_line_ids.amount_apr",
        "erp_forecast_line_ids.amount_may",
        "erp_forecast_line_ids.amount_jun",
        "erp_forecast_line_ids.amount_paid",
        "erp_forecast_line_ids.est_hours_freq",
        "forecast_amount_paid",
        "date_start",
        "cpabooks_shell_contract_start",
        "cpabooks_shell_contract_expiry",
        "cpabooks_shell_invoice_frequency",
        "service_amount",
        "planned_hours",
        "contract_scope_id",
        "contract_scope_id.est_hours_freq",
    )
    def _compute_erp_forecast_year_matrix_html(self):
        month_labels = [
            ("jul", "JUL"), ("aug", "AUG"), ("sep", "SEP"), ("oct", "OCT"),
            ("nov", "NOV"), ("dec", "DEC"), ("jan", "JAN"), ("feb", "FEB"),
            ("mar", "MAR"), ("apr", "APR"), ("may", "MAY"), ("jun", "JUN"),
        ]
        Forecast = self.env["erp.forecast"]

        def _fmt(amount):
            amount = amount or 0.0
            if not amount:
                return "-"
            return "{:,.0f}".format(amount)

        def _fmt_hrs(hours):
            hours = hours or 0.0
            if abs(hours) < 0.0005:
                return "-"
            if abs(hours - round(hours)) < 0.0005:
                return "{:,.0f}".format(hours)
            return "{:,.1f}".format(hours)

        def _task_est_hours(task):
            hours = getattr(task, "planned_hours", 0.0) or 0.0
            if hours:
                return hours
            line_hours = 0.0
            for line in task.erp_forecast_line_ids.filtered(lambda l: not l.display_type):
                line_hours = max(line_hours, line.est_hours_freq or 0.0)
            if line_hours:
                return line_hours
            scope = task.contract_scope_id if "contract_scope_id" in task._fields else False
            return (scope.est_hours_freq or 0.0) if scope else 0.0

        def _esc(text):
            return (
                (text or "")
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace('"', "&quot;")
            )

        def _year_map_for_task(task):
            start = False
            if "cpabooks_shell_contract_start" in task._fields:
                start = task.cpabooks_shell_contract_start
            start = start or task.date_start
            end = False
            if "cpabooks_shell_contract_expiry" in task._fields:
                end = task.cpabooks_shell_contract_expiry
            contract = (
                task.service_contract_id
                if "service_contract_id" in task._fields
                else self.env["erp.service.contract"]
            )
            freq = Forecast._forecast_freq(task, contract)
            amount = Forecast._invoice_amount_from_task(task, freq, contract)
            if start and amount:
                return Forecast._calendar_year_month_vals(amount, freq, start, end)
            year_map = defaultdict(lambda: {month: 0.0 for month in FORECAST_MONTH_KEYS})
            lines = task.erp_forecast_line_ids.filtered(lambda l: not l.display_type)
            for line in lines:
                fy_start = line.forecast_id.period_from if line.forecast_id else False
                fy_year = fy_start.year if fy_start else (start.year if start else date.today().year)
                for key, _label in month_labels:
                    val = getattr(line, "amount_%s" % key, 0.0) or 0.0
                    cal_year = fy_year if FORECAST_MONTH_NUM[key] >= 7 else fy_year + 1
                    year_map[cal_year][key] += val
            return year_map

        def _paid_by_year_for_task(task, fallback_year):
            paid_map = defaultdict(float)
            for line in task.erp_forecast_line_ids.filtered(lambda l: not l.display_type):
                fy_start = line.forecast_id.period_from if line.forecast_id else False
                fy_year = fy_start.year if fy_start else fallback_year
                paid_map[fy_year] += line.amount_paid or 0.0
            return paid_map

        for task in self:
            year_map = _year_map_for_task(task)
            fallback_year = date.today().year
            if "cpabooks_shell_contract_start" in task._fields and task.cpabooks_shell_contract_start:
                fallback_year = task.cpabooks_shell_contract_start.year
            elif task.date_start:
                fallback_year = task.date_start.year
            paid_map = _paid_by_year_for_task(task, fallback_year)
            start = False
            if "cpabooks_shell_contract_start" in task._fields:
                start = task.cpabooks_shell_contract_start
            start = start or task.date_start
            end = False
            if "cpabooks_shell_contract_expiry" in task._fields:
                end = task.cpabooks_shell_contract_expiry
            if start:
                end = Forecast._normalized_term_end(start, end)
                for year in range(start.year, (end or start).year + 1):
                    year_map[year]
                if start.month >= 7:
                    year_map[start.year + 1]
            for year in paid_map:
                year_map[year]
            years = sorted(year_map.keys())
            if years and years[-1] < years[0] + 1:
                year_map[years[0] + 1]
                years = sorted(year_map.keys())
            if not years:
                task.erp_forecast_year_matrix_html = (
                    "<div class='o_cpabooks_forecast_year_matrix o_cpabooks_forecast_year_empty'>"
                    "%s</div>"
                ) % _("No forecast lines yet. Use Forecast → Load Task.")
                continue
            est_hours = _task_est_hours(task)
            year_row = []
            col_row = []
            for year in years:
                year_row.append(
                    "<th class='o_year_group' colspan='4'>%s</th>" % _esc(str(year))
                )
                col_row.append("<th class='o_month_head'>%s</th>" % _("Month"))
                col_row.append("<th class='o_col_amt'>%s</th>" % _("Cont. Amount"))
                col_row.append("<th class='o_hrs'>%s</th>" % _("Est. hrs"))
                col_row.append("<th class='o_paid'>%s</th>" % _("Paid"))
            body_rows = []
            for key, label in month_labels:
                cells = []
                for year in years:
                    val = year_map[year].get(key, 0.0) or 0.0
                    cells.append("<td class='o_month'>%s</td>" % label)
                    css = "o_amt" if abs(val) >= 0.005 else "o_amt o_zero"
                    cells.append("<td class='%s'>%s</td>" % (css, _fmt(val)))
                    month_hours = est_hours if abs(val) >= 0.005 else 0.0
                    hrs_css = "o_amt o_hrs" if month_hours else "o_amt o_hrs o_zero"
                    cells.append("<td class='%s'>%s</td>" % (hrs_css, _fmt_hrs(month_hours)))
                    cells.append("<td class='o_amt o_paid o_zero'>-</td>")
                body_rows.append("<tr>%s</tr>" % "".join(cells))
            total_cells = []
            for year in years:
                total_cells.append("<td class='o_month o_total'>%s</td>" % _("Amount"))
                total = sum(year_map[year].get(key, 0.0) or 0.0 for key, _label in month_labels)
                total_cells.append("<td class='o_amt o_total'>%s</td>" % _fmt(total))
                hours_total = sum(
                    est_hours
                    for key, _label in month_labels
                    if abs(year_map[year].get(key, 0.0) or 0.0) >= 0.005
                )
                hrs_css = "o_amt o_total o_hrs" if hours_total else "o_amt o_total o_hrs o_zero"
                total_cells.append("<td class='%s'>%s</td>" % (hrs_css, _fmt_hrs(hours_total)))
                paid = paid_map.get(year, 0.0) or 0.0
                paid_css = "o_amt o_total o_paid" if abs(paid) >= 0.005 else "o_amt o_total o_paid o_zero"
                total_cells.append("<td class='%s'>%s</td>" % (paid_css, _fmt(paid)))
            body_rows.append("<tr class='o_total_row'>%s</tr>" % "".join(total_cells))
            task.erp_forecast_year_matrix_html = (
                "<div class='o_cpabooks_forecast_year_matrix'>"
                "<table class='table table-sm'>"
                "<thead><tr>%s</tr><tr>%s</tr></thead>"
                "<tbody>%s</tbody>"
                "</table></div>"
            ) % ("".join(year_row), "".join(col_row), "".join(body_rows))

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get("skip_forecast_line_sync"):
            return res
        watch = (
            "cpabooks_shell_invoice_frequency",
            "service_amount",
            "service_monthly_amount",
            "service_quarterly_amount",
            "service_yearly_amount",
            "cpabooks_shell_contract_start",
            "cpabooks_shell_contract_expiry",
        )
        if any(key in vals for key in watch):
            if (
                "cpabooks_shell_invoice_frequency" in vals
                or "service_amount" in vals
            ) and hasattr(self, "_inverse_cpabooks_shell_invoice_frequency"):
                self._inverse_cpabooks_shell_invoice_frequency()
            self.env["erp.forecast.line"]._sync_from_tasks(self)
        if "active" in vals:
            dead = self.filtered(lambda task: not task.active)
            if dead:
                self.env["erp.forecast"]._unlink_forecast_lines_for_tasks(dead)
        if "erp_task_type" in vals:
            for task in self:
                if task.erp_task_type == "other":
                    self.env["erp.forecast"]._unlink_forecast_lines_for_tasks(task)
                    continue
                side = "expense" if task.erp_task_type == "expense" else "income"
                task.erp_forecast_line_ids.filtered(lambda line: not line.display_type).write({"line_side": side})
        return res

    @api.onchange("cpabooks_shell_invoice_frequency", "service_amount")
    def _onchange_forecast_months_from_frequency(self):
        Forecast = self.env["erp.forecast"]
        for task in self:
            contract = (
                task.service_contract_id
                if "service_contract_id" in task._fields
                else self.env["erp.service.contract"]
            )
            for line in task.erp_forecast_line_ids:
                vals = Forecast._forecast_line_vals_from_task(task, contract, forecast=line.forecast_id)
                vals.pop("task_id", None)
                for key, value in vals.items():
                    setattr(line, key, value)


class ErpForecastAllocLink(models.Model):
    _name = "erp.forecast.alloc.link"
    _description = "Forecast Income/Expense Allocation Link"

    forecast_id = fields.Many2one("erp.forecast", required=True, ondelete="cascade", index=True)
    income_line_id = fields.Many2one("erp.forecast.line", required=True, ondelete="cascade", index=True)
    expense_line_id = fields.Many2one("erp.forecast.line", required=True, ondelete="cascade", index=True)
    amount = fields.Float(digits=(16, 0))

    _sql_constraints = [
        (
            "uniq_income_expense",
            "unique(income_line_id, expense_line_id)",
            "This income and expense pair is already allocated.",
        ),
    ]


class ErpServiceContractForecastSync(models.Model):
    _inherit = "erp.service.contract"

    erp_forecast_line_ids = fields.One2many(
        "erp.forecast.line",
        "contract_id",
        string="Forecast",
        domain=[("display_type", "=", False)],
    )
    erp_forecast_year_matrix_html = fields.Html(
        string="Forecast by Year",
        compute="_compute_erp_cpt_forecast_year_matrix_html",
        sanitize=False,
    )

    @api.depends(
        "erp_forecast_line_ids",
        "erp_forecast_line_ids.contract_amount",
        "erp_forecast_line_ids.amount_jul",
        "erp_forecast_line_ids.amount_aug",
        "erp_forecast_line_ids.amount_sep",
        "erp_forecast_line_ids.amount_oct",
        "erp_forecast_line_ids.amount_nov",
        "erp_forecast_line_ids.amount_dec",
        "erp_forecast_line_ids.amount_jan",
        "erp_forecast_line_ids.amount_feb",
        "erp_forecast_line_ids.amount_mar",
        "erp_forecast_line_ids.amount_apr",
        "erp_forecast_line_ids.amount_may",
        "erp_forecast_line_ids.amount_jun",
        "invoice_frequency",
        "contract_amount",
        "monthly_amount",
        "quarterly_amount",
        "yearly_amount",
        "contract_start_date",
        "contract_expiry_date",
        "task_ids",
        "task_ids.service_amount",
        "task_ids.cpabooks_shell_invoice_frequency",
    )
    def _compute_erp_cpt_forecast_year_matrix_html(self):
        """Monthly columns matrix for CPT (moved from Task Forecast tab)."""
        month_labels = [
            ("jul", "JUL"), ("aug", "AUG"), ("sep", "SEP"), ("oct", "OCT"),
            ("nov", "NOV"), ("dec", "DEC"), ("jan", "JAN"), ("feb", "FEB"),
            ("mar", "MAR"), ("apr", "APR"), ("may", "MAY"), ("jun", "JUN"),
        ]
        Forecast = self.env["erp.forecast"]

        def _fmt(amount):
            amount = amount or 0.0
            if not amount:
                return "-"
            return "{:,.0f}".format(amount)

        for contract in self:
            freq = contract.invoice_frequency or "monthly"
            start = contract.contract_start_date or fields.Date.context_today(contract)
            end = contract.contract_expiry_date
            amount = Forecast._invoice_amount_from_row(
                {
                    "invoice_frequency": freq,
                    "monthly_amount": contract.monthly_amount or 0.0,
                    "quarterly_amount": contract.quarterly_amount or 0.0,
                    "half_yearly_amount": contract.half_yearly_amount or 0.0,
                    "yearly_amount": contract.yearly_amount or 0.0,
                    "contract_amount": contract.contract_amount or 0.0,
                },
                freq,
            )
            year_map = {}
            if amount:
                year_map = Forecast._calendar_year_month_vals(amount, freq, start, end)
            lines = contract.erp_forecast_line_ids.filtered(lambda l: not l.display_type)
            if lines and not year_map:
                year_map = defaultdict(lambda: {m: 0.0 for m in FORECAST_MONTH_KEYS})
                for line in lines:
                    fy_start = line.forecast_id.period_from if line.forecast_id else False
                    fy_year = fy_start.year if fy_start else start.year
                    for key, _label in month_labels:
                        val = getattr(line, "amount_%s" % key, 0.0) or 0.0
                        cal_year = fy_year if FORECAST_MONTH_NUM[key] >= 7 else fy_year + 1
                        year_map[cal_year][key] += val
            if not year_map:
                contract.erp_forecast_year_matrix_html = (
                    "<p class='text-muted'>%s</p>"
                    % _("No forecast amounts yet — set Cont. Amount / Inv. Frequency, or Load CPT in Forecast.")
                )
                continue
            rows = []
            for year in sorted(year_map.keys()):
                months = year_map[year]
                cells = "".join(
                    "<td class='text-right'>%s</td>" % _fmt(months.get(key))
                    for key, _label in month_labels
                )
                total = sum(months.get(key, 0.0) for key, _label in month_labels)
                rows.append(
                    "<tr><td><strong>%s</strong></td>%s<td class='text-right'><strong>%s</strong></td></tr>"
                    % (year, cells, _fmt(total))
                )
            head = "".join("<th>%s</th>" % label for _key, label in month_labels)
            contract.erp_forecast_year_matrix_html = (
                "<div class='o_cpabooks_cpt_forecast_matrix'>"
                "<table class='table table-sm table-bordered'>"
                "<thead><tr><th>Year</th>%s<th>Total</th></tr></thead>"
                "<tbody>%s</tbody></table></div>"
            ) % (head, "".join(rows))

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get("skip_forecast_line_sync"):
            return res
        watch = (
            "invoice_frequency",
            "contract_amount",
            "monthly_amount",
            "quarterly_amount",
            "half_yearly_amount",
            "yearly_amount",
            "contract_start_date",
            "contract_expiry_date",
        )
        if any(key in vals for key in watch):
            tasks = self.mapped("primary_task_id") | self.mapped("task_ids")
            extra = self.env["project.task"].search([("service_contract_id", "in", self.ids)])
            self.env["erp.forecast.line"]._sync_from_tasks(tasks | extra)
        return res


class ErpServiceSptForecastSync(models.Model):
    _inherit = "erp.service.spt"

    erp_forecast_line_ids = fields.One2many(
        "erp.forecast.line",
        "spt_id",
        string="Forecast",
        domain=[("display_type", "=", False)],
    )
    erp_forecast_year_matrix_html = fields.Html(
        string="Forecast by Year",
        compute="_compute_erp_spt_forecast_year_matrix_html",
        sanitize=False,
    )

    @api.depends(
        "erp_forecast_line_ids",
        "erp_forecast_line_ids.contract_amount",
        "erp_forecast_line_ids.amount_jul",
        "erp_forecast_line_ids.amount_aug",
        "erp_forecast_line_ids.amount_sep",
        "erp_forecast_line_ids.amount_oct",
        "erp_forecast_line_ids.amount_nov",
        "erp_forecast_line_ids.amount_dec",
        "erp_forecast_line_ids.amount_jan",
        "erp_forecast_line_ids.amount_feb",
        "erp_forecast_line_ids.amount_mar",
        "erp_forecast_line_ids.amount_apr",
        "erp_forecast_line_ids.amount_may",
        "erp_forecast_line_ids.amount_jun",
        "frequency",
        "total_amount",
        "monthly_amount",
        "quarterly_amount",
        "yearly_amount",
        "contract_start_date",
        "contract_expiry_date",
        "start_date",
        "end_date",
    )
    def _compute_erp_spt_forecast_year_matrix_html(self):
        month_labels = [
            ("jul", "JUL"), ("aug", "AUG"), ("sep", "SEP"), ("oct", "OCT"),
            ("nov", "NOV"), ("dec", "DEC"), ("jan", "JAN"), ("feb", "FEB"),
            ("mar", "MAR"), ("apr", "APR"), ("may", "MAY"), ("jun", "JUN"),
        ]
        Forecast = self.env["erp.forecast"]

        def _fmt(amount):
            amount = amount or 0.0
            if not amount:
                return "-"
            return "{:,.0f}".format(amount)

        for spt in self:
            freq = spt.frequency or "monthly"
            start = spt.contract_start_date or spt.start_date or fields.Date.context_today(spt)
            end = spt.contract_expiry_date or spt.end_date
            amount = Forecast._invoice_amount_from_row(
                {
                    "invoice_frequency": freq,
                    "monthly_amount": spt.monthly_amount or 0.0,
                    "quarterly_amount": spt.quarterly_amount or 0.0,
                    "half_yearly_amount": 0.0,
                    "yearly_amount": spt.yearly_amount or 0.0,
                    "contract_amount": spt.total_amount or 0.0,
                },
                freq,
            )
            year_map = {}
            if amount:
                year_map = Forecast._calendar_year_month_vals(amount, freq, start, end)
            lines = spt.erp_forecast_line_ids.filtered(lambda l: not l.display_type)
            if lines and not year_map:
                year_map = defaultdict(lambda: {m: 0.0 for m in FORECAST_MONTH_KEYS})
                for line in lines:
                    fy_start = line.forecast_id.period_from if line.forecast_id else False
                    fy_year = fy_start.year if fy_start else start.year
                    for key, _label in month_labels:
                        val = getattr(line, "amount_%s" % key, 0.0) or 0.0
                        cal_year = fy_year if FORECAST_MONTH_NUM[key] >= 7 else fy_year + 1
                        year_map[cal_year][key] += val
            if year_map:
                last_year = max(year_map)
                template = year_map[last_year]
                for year in range(last_year + 1, FORECAST_PLAN_MAX_YEAR + 1):
                    year_map[year] = dict(template)
            if not year_map:
                spt.erp_forecast_year_matrix_html = (
                    "<p class='text-muted'>%s</p>"
                    % _("No forecast amounts yet — set contract amount / Inv. Frequency, or Load SPT in Forecast.")
                )
                continue
            rows = []
            for year in sorted(year_map.keys()):
                if year > FORECAST_PLAN_MAX_YEAR:
                    continue
                months = year_map[year]
                cells = "".join(
                    "<td class='text-right'>%s</td>" % _fmt(months.get(key))
                    for key, _label in month_labels
                )
                total = sum(months.get(key, 0.0) for key, _label in month_labels)
                rows.append(
                    "<tr><td><strong>%s</strong></td>%s<td class='text-right'><strong>%s</strong></td></tr>"
                    % (year, cells, _fmt(total))
                )
            head = "".join("<th>%s</th>" % label for _key, label in month_labels)
            spt.erp_forecast_year_matrix_html = (
                "<div class='o_cpabooks_cpt_forecast_matrix'>"
                "<table class='table table-sm table-bordered'>"
                "<thead><tr><th>Year</th>%s<th>Total</th></tr></thead>"
                "<tbody>%s</tbody></table></div>"
            ) % (head, "".join(rows))
