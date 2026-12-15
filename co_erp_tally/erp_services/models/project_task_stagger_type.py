# -*- coding: utf-8 -*-
from calendar import monthrange

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.tools import html_escape

TASK_STAGGER_SERV_FREQ_SELECTION = [
    ('stagger_1', 'Stagger 1'),
    ('stagger_2', 'Stagger 2'),
    ('stagger_3', 'Stagger 3'),
    ('daily', 'Daily'),
    ('monthly', 'Monthly'),
    ('quarterly', 'Quarterly'),
    ('yearly', 'Yearly'),
]

TASK_SERV_FREQ_VALUES = frozenset({'daily', 'monthly', 'quarterly', 'yearly'})
TASK_VAT_STAGGER_VALUES = frozenset({'stagger_1', 'stagger_2', 'stagger_3'})

# Due / filing months (next month after the 3-month VAT coverage).
# S1: Jan–Mar → Apr (+ Jul, Oct, Jan)
# S2: Feb–Apr → May (+ Aug, Nov, Feb)
# S3: Jun–Aug → Sep (+ Dec, Mar, Jun)
STAGGER_BUDGET_INVOICE_MONTHS = {
    'stagger_1': ('apr', 'jul', 'oct', 'jan'),
    'stagger_2': ('may', 'aug', 'nov', 'feb'),
    'stagger_3': ('sep', 'dec', 'mar', 'jun'),
}

STAGGER_DUE_MONTHS = {
    'stagger_1': (4, 7, 10, 1),
    'stagger_2': (5, 8, 11, 2),
    'stagger_3': (9, 12, 3, 6),
}

STAGGER_BUDGET_COVERAGE_LABELS = {
    'stagger_1': 'Jan, Feb, Mar',
    'stagger_2': 'Feb, Mar, Apr',
    'stagger_3': 'Jun, Jul, Aug',
}

STAGGER_BUDGET_BILL_LABELS = {
    'stagger_1': 'Apr, Jul, Oct, Jan',
    'stagger_2': 'May, Aug, Nov, Feb',
    'stagger_3': 'Sep, Dec, Mar, Jun',
}

_MONTH_NAMES = {
    1: 'Jan', 2: 'Feb', 3: 'Mar', 4: 'Apr', 5: 'May', 6: 'Jun',
    7: 'Jul', 8: 'Aug', 9: 'Sep', 10: 'Oct', 11: 'Nov', 12: 'Dec',
}


def _clamp_day(year, month, day):
    last = monthrange(year, month)[1]
    return max(1, min(int(day or 1), last))


class ProjectTaskStaggerType(models.Model):
    """Restore task stagger_type for unified shell / payment plan view validation."""

    _inherit = 'project.task'

    stagger_type = fields.Selection(
        selection=TASK_STAGGER_SERV_FREQ_SELECTION,
        string='Inv. Frequency',
    )
    erp_is_vat_stagger = fields.Boolean(
        string='Is VAT Stagger',
        compute='_compute_erp_task_stagger_budget_info',
    )
    erp_task_stagger_coverage = fields.Char(
        string='Stagger Coverage',
        compute='_compute_erp_task_stagger_budget_info',
    )
    erp_task_stagger_bill_months = fields.Char(
        string='Budget Bill Months',
        compute='_compute_erp_task_stagger_budget_info',
    )
    erp_task_stagger_info_html = fields.Html(
        string='Stagger Reference',
        compute='_compute_erp_task_stagger_budget_info',
        sanitize=False,
    )
    erp_task_stagger_matrix_html = fields.Html(
        string='Stagger Matrix',
        compute='_compute_erp_task_stagger_matrix_html',
        sanitize=False,
    )

    @api.model
    def _erp_stagger_matrix_table_html(self):
        month_names = {
            1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun",
            7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec",
        }
        labels = (("stagger_1", "Stagger 1"), ("stagger_2", "Stagger 2"), ("stagger_3", "Stagger 3"))
        today = fields.Date.context_today(self)
        focus = {today.month, (today.replace(day=1) + relativedelta(months=1)).month}
        rows = []
        for key, label in labels:
            for due_month in sorted(STAGGER_DUE_MONTHS[key]):
                covered = []
                month = due_month
                for _step in range(3):
                    month = 12 if month == 1 else month - 1
                    covered.append(month_names[month])
                covered.reverse()
                style = "background:#d1fae5;font-weight:700;" if due_month in focus else ""
                rows.append(
                    "<tr style='%s'><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (style, html_escape(label), html_escape(", ".join(covered)), html_escape(month_names[due_month]))
                )
        return (
            "<p>Each stagger repeats every quarter. Repeat stagger on the task shows that many future filing dates on VTF and does not create a new task. VTF shows only the current month and the next month.</p>"
            "<table class='table table-sm table-bordered' style='max-width:720px;'>"
            "<thead><tr><th>Stagger</th><th>Period</th><th>Filing month</th></tr></thead>"
            "<tbody>%s</tbody></table>"
        ) % "".join(rows)

    def _compute_erp_task_stagger_matrix_html(self):
        html = self._erp_stagger_matrix_table_html()
        for task in self:
            task.erp_task_stagger_matrix_html = html

    def _erp_task_resolve_stagger_key(self):
        """Prefer Inv. Frequency Stagger; fall back to Serv Freq / Stagger."""
        self.ensure_one()
        freq = False
        if 'cpabooks_shell_invoice_frequency' in self._fields:
            freq = self.cpabooks_shell_invoice_frequency
        if freq in TASK_VAT_STAGGER_VALUES:
            return freq
        if self.stagger_type in TASK_VAT_STAGGER_VALUES:
            return self.stagger_type
        return False

    @api.model
    def _erp_stagger_live_window(self, today=None):
        """Live = current calendar month … November of this year (cap Nov 2026 era)."""
        today = fields.Date.to_date(today or fields.Date.context_today(self))
        live_from = today.replace(day=1)
        # Cap filing due months at November of the current year (covers S1 Oct / S2 Nov / S3 Sep).
        horizon_year = today.year
        if today.month > 11:
            horizon_year = today.year + 1
        live_to = fields.Date.to_date('%s-11-30' % horizon_year)
        if live_to < live_from:
            live_to = live_from.replace(day=monthrange(live_from.year, live_from.month)[1])
        return live_from, live_to

    @api.model
    def _erp_stagger_due_candidates(self, stagger_key, live_from, live_to):
        """List (year, month) due slots for this stagger inside [live_from, live_to]."""
        months = STAGGER_DUE_MONTHS.get(stagger_key) or ()
        if not months or not live_from or not live_to:
            return []
        candidates = []
        # Scan a small year range covering the window.
        for year in range(live_from.year - 1, live_to.year + 2):
            for month in months:
                slot = fields.Date.to_date('%04d-%02d-01' % (year, month))
                if live_from.replace(day=1) <= slot <= live_to.replace(day=1):
                    candidates.append((year, month))
        candidates.sort()
        return candidates

    @api.model
    def _erp_stagger_pick_due_ym(self, stagger_key, current_due, live_from, live_to):
        """Pick due year/month in live window for this stagger."""
        candidates = self._erp_stagger_due_candidates(stagger_key, live_from, live_to)
        if not candidates:
            return False
        if current_due:
            cur = fields.Date.to_date(current_due)
            cur_ym = (cur.year, cur.month)
            if cur_ym in candidates:
                return cur_ym
            # Past → earliest live slot; beyond horizon → latest live slot.
            if cur.replace(day=1) < live_from.replace(day=1):
                return candidates[0]
            if cur.replace(day=1) > live_to.replace(day=1):
                return candidates[-1]
            # Between live months but not a due month for this stagger → next candidate on/after cur
            for ym in candidates:
                if ym >= cur_ym:
                    return ym
            return candidates[-1]
        return candidates[0]

    def _erp_stagger_schedule_from_days(self, due_year, due_month, start_day, due_day):
        """Build (start, end/due) preserving original days of month."""
        due_day = _clamp_day(due_year, due_month, due_day)
        end = fields.Date.to_date('%04d-%02d-%02d' % (due_year, due_month, due_day))
        # Coverage is the prior 3 calendar months ending on due month.
        start_anchor = end - relativedelta(months=3) + relativedelta(days=1)
        start_day = _clamp_day(start_anchor.year, start_anchor.month, start_day)
        start = fields.Date.to_date(
            '%04d-%02d-%02d' % (start_anchor.year, start_anchor.month, start_day)
        )
        return start, end

    def _erp_stagger_reset_dates(self, today=None):
        """Return (start, end) for this stagger task inside the live window, or False."""
        self.ensure_one()
        key = self._erp_task_resolve_stagger_key()
        if not key:
            return False
        live_from, live_to = self._erp_stagger_live_window(today=today)
        current_due = self.date_deadline
        ym = self._erp_stagger_pick_due_ym(key, current_due, live_from, live_to)
        if not ym:
            return False
        due_day = fields.Date.to_date(current_due).day if current_due else 9
        start_day = (
            fields.Date.to_date(self.date_start).day
            if self.date_start
            else due_day
        )
        return self._erp_stagger_schedule_from_days(ym[0], ym[1], start_day, due_day)

    @api.depends(
        'cpabooks_shell_invoice_frequency',
        'stagger_type',
        'date_start',
        'date_deadline',
        'cpabooks_shell_contract_expiry',
    )
    def _compute_erp_task_stagger_budget_info(self):
        rows = "".join(
            "<li><strong>%s</strong> — covers %s → due months %s</li>"
            % (
                dict(TASK_STAGGER_SERV_FREQ_SELECTION).get(key, key),
                STAGGER_BUDGET_COVERAGE_LABELS[key],
                STAGGER_BUDGET_BILL_LABELS[key],
            )
            for key in ('stagger_1', 'stagger_2', 'stagger_3')
        )
        for task in self:
            key = task._erp_task_resolve_stagger_key()
            task.erp_is_vat_stagger = bool(key)
            task.erp_task_stagger_coverage = STAGGER_BUDGET_COVERAGE_LABELS.get(key) or False
            task.erp_task_stagger_bill_months = STAGGER_BUDGET_BILL_LABELS.get(key) or False
            current = ''
            if key:
                label = dict(TASK_STAGGER_SERV_FREQ_SELECTION).get(key, key)
                start = task.date_start
                end = False
                if 'cpabooks_shell_contract_expiry' in task._fields and task.cpabooks_shell_contract_expiry:
                    end = task.cpabooks_shell_contract_expiry
                end = end or task.date_deadline
                due = task.date_deadline
                current = (
                    "<p style='margin-top:12px'><strong>%s</strong><br/>"
                    "%s<br/>%s: <strong>%s</strong><br/>%s: <strong>%s</strong><br/>"
                    "%s: <strong>%s</strong><br/>%s: <strong>%s</strong><br/>%s: <strong>%s</strong></p>"
                ) % (
                    _('This task'),
                    label,
                    _('Coverage (VAT period)'),
                    STAGGER_BUDGET_COVERAGE_LABELS[key],
                    _('Due months'),
                    STAGGER_BUDGET_BILL_LABELS[key],
                    _('Start'),
                    fields.Date.to_string(start) if start else '—',
                    _('End'),
                    fields.Date.to_string(end) if end else '—',
                    _('Due'),
                    fields.Date.to_string(due) if due else '—',
                )
                # Show live-window target for Reset Due Date
                reset = task._erp_stagger_reset_dates()
                if reset:
                    r_start, r_end = reset
                    current += (
                        "<p style='margin-top:8px;padding:8px 10px;background:#0f766e;color:#ecfdf5;"
                        "border-radius:6px'><strong>%s</strong><br/>%s → %s (%s)</p>"
                    ) % (
                        _('Live period on Reset Due Date'),
                        fields.Date.to_string(r_start),
                        fields.Date.to_string(r_end),
                        _('due'),
                    )
            task.erp_task_stagger_info_html = (
                "<div class='o_erp_stagger_notebook'><p><strong>%s</strong></p><ul>%s</ul>%s"
                "<p style='margin-top:8px;opacity:0.85'>%s</p></div>"
            ) % (
                _('VAT Stagger reference'),
                rows,
                current,
                _(
                    'S1 Jan–Mar due Apr; S2 Feb–Apr due May; S3 Jun–Aug due Sep. '
                    'Reset Due Date keeps your day-of-month and moves into the live window '
                    '(current month … November).'
                ),
            )
