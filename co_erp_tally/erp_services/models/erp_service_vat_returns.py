# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.tools.sql import column_exists, create_column

from .project_task_stagger_type import TASK_SERV_FREQ_VALUES


class ErpServiceVatChecklistLine(models.Model):
    _name = "erp.service.vat.checklist.line"
    _description = "VAT Filing Score Checklist Line"
    _order = "sequence, id"

    activity_id = fields.Many2one("mail.activity", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    step_sr = fields.Integer(string="Sr.", compute="_compute_step_sr")
    name = fields.Char(required=True, string="Step")
    time_minutes = fields.Integer(string="Est. Minutes", default=30)
    remarks = fields.Char(string="Remarks")
    is_done = fields.Boolean(string="Done")

    @api.depends("sequence", "activity_id", "activity_id.vat_checklist_line_ids.sequence")
    def _compute_step_sr(self):
        for line in self:
            ordered = line.activity_id.vat_checklist_line_ids.sorted(lambda rec: (rec.sequence, rec.id))
            line.step_sr = ordered.ids.index(line.id) + 1 if line.id in ordered.ids else 0

    def _auto_init(self):
        res = super()._auto_init()
        if not column_exists(self._cr, self._table, "time_minutes"):
            create_column(self._cr, self._table, "time_minutes", "int4", "Estimated Minutes")
            self._cr.execute(
                "UPDATE %s SET time_minutes = 30 WHERE time_minutes IS NULL" % self._table
            )
        return res


class MailActivity(models.Model):
    _inherit = "mail.activity"

    _ERP_VAT_STAGGER_SELECTION = [
        ("stagger_1", "Stagger 1 (Jan–Mar → Apr)"),
        ("stagger_2", "Stagger 2 (Feb–Apr → May)"),
        ("stagger_3", "Stagger 3 (Jun–Aug → Sep)"),
        ("not_allocated", "Stagger Not Allocated"),
    ]
    _ERP_VAT_ALLOCATED_STAGGERS = frozenset({"stagger_1", "stagger_2", "stagger_3"})

    erp_vat_scope_name = fields.Char(string="Scope Name", compute="_compute_erp_vat_return_fields", store=True, readonly=True)
    erp_vat_is_filing = fields.Boolean(string="Is VAT Filing", compute="_compute_erp_vat_return_fields", store=True, index=True)
    erp_vat_stagger = fields.Selection(
        _ERP_VAT_STAGGER_SELECTION,
        string="Freq Staggers",
        compute="_compute_erp_vat_return_fields",
        store=True,
        index=True,
    )
    erp_vat_year = fields.Integer(string="VAT Year", compute="_compute_erp_vat_return_fields", store=True, index=True)
    erp_vat_period_label = fields.Char(string="VAT Period", compute="_compute_erp_vat_return_fields", store=True, index=True)
    erp_vat_period_start = fields.Date(string="VAT Period Start", compute="_compute_erp_vat_return_fields", store=True, index=True)
    erp_vat_period_end = fields.Date(string="VAT Period End", compute="_compute_erp_vat_return_fields", store=True, index=True)
    erp_vat_is_current_period = fields.Boolean(string="Current VAT Period", compute="_compute_erp_vat_return_fields", store=True, index=True)
    erp_vat_bucket_group = fields.Char(string="VAT Quarter Bucket", compute="_compute_erp_vat_return_fields", store=True, index=True)
    erp_vat_bucket_label = fields.Char(string="Quarter", compute="_compute_erp_vat_return_fields", store=True)
    erp_vat_bucket_order = fields.Integer(string="VAT Quarter Order", compute="_compute_erp_vat_return_fields", store=True, index=True)
    erp_vat_quarter = fields.Selection(
        [
            ("q1", "Q1"),
            ("q2", "Q2"),
            ("q3", "Q3"),
            ("q4", "Q4"),
        ],
        string="Quarter",
        compute="_compute_erp_vat_return_fields",
        store=True,
        index=True,
    )
    vat_checklist_line_ids = fields.One2many("erp.service.vat.checklist.line", "activity_id", string="VAT Filing Score")
    vat_score = fields.Float(string="Score %", compute="_compute_vat_checklist_metrics", store=True)
    vat_progress_percent = fields.Float(string="Progress %", compute="_compute_vat_checklist_metrics", store=True)
    vat_progress_graph_html = fields.Html(string="Progress Graph", compute="_compute_vat_progress_graph_html", sanitize=False)
    vat_return_remarks = fields.Text(string="VAT Remarks")
    erp_l4_cpt_cont_label = fields.Char(
        string="L4 CPT Cont.",
        compute="_compute_erp_l4_cpt_cont_label",
    )
    vat_returns_sr = fields.Integer(string="Sr.", compute="_compute_vat_returns_sr")
    erp_vat_cont_order_value = fields.Float(
        string="Cont. Ord Value",
        compute="_compute_erp_vat_return_fields",
        store=True,
    )
    erp_vat_stagger_coverage = fields.Char(
        string="Stagger Coverage",
        compute="_compute_erp_vat_return_fields",
        store=True,
        readonly=True,
    )
    erp_vat_stagger_info_html = fields.Html(
        string="Stagger Reference",
        compute="_compute_erp_vat_stagger_info_html",
        sanitize=False,
    )
    erp_vat_stagger_matrix_html = fields.Html(
        string="Stagger Matrix",
        compute="_compute_erp_vat_stagger_matrix_html",
        sanitize=False,
    )
    erp_vat_filing_user_id = fields.Many2one("res.users", string="VAT Filing Selected By", readonly=True, copy=False)
    erp_vat_filing_selected_on = fields.Datetime(string="VAT Filing Selected On", readonly=True, copy=False)

    def _auto_init(self):
        columns = {
            "erp_vat_scope_name": "varchar",
            "erp_vat_is_filing": "bool",
            "erp_vat_stagger": "varchar",
            "erp_vat_year": "int4",
            "erp_vat_period_label": "varchar",
            "erp_vat_period_start": "date",
            "erp_vat_period_end": "date",
            "erp_vat_is_current_period": "bool",
            "erp_vat_bucket_group": "varchar",
            "erp_vat_bucket_label": "varchar",
            "erp_vat_bucket_order": "int4",
            "erp_vat_quarter": "varchar",
            "vat_score": "float8",
            "vat_progress_percent": "float8",
            "vat_return_remarks": "text",
            "erp_vat_stagger_coverage": "varchar",
            "erp_vat_cont_order_value": "float8",
            "erp_vat_filing_user_id": "int4",
            "erp_vat_filing_selected_on": "timestamp",
        }
        for column_name, column_type in columns.items():
            if not column_exists(self.env.cr, "mail_activity", column_name):
                create_column(self.env.cr, "mail_activity", column_name, column_type)
        return super()._auto_init()

    @api.model
    def _erp_vat_allowed_names(self):
        return {"VAT Filing", "VAT 201 Submit", "VAT 201 File"}

    @api.model
    def _erp_vat_is_allowed_text(self, value):
        text = (value or "").strip().lower()
        if text in {name.lower() for name in self._erp_vat_allowed_names()}:
            return True
        return any(token in text for token in ("vat filing", "vat 201", "vat file"))

    @api.model
    def _erp_vat_default_checklist_steps(self):
        """Return checklist template as (step name, estimated minutes)."""
        return [
            ("Reminder 1", 30),
            ("Reminder 2", 30),
            ("Reminder 3", 30),
            ("Bills / Invoices Received", 30),
            ("DT Registered", 30),
            ("Entries booked", 60),
            ("Report Ran and shared to client / manager", 30),
            ("Report drafted in the FTA", 30),
            ("Report Submitted", 30),
        ]

    @api.model
    def _erp_vat_legacy_step_renames(self):
        return {
            "Document Received?": "Bills / Invoices Received",
            "Document Entered?": "Entries booked",
            "VAT Detailed in Excel File Ready?": "Report Ran and shared to client / manager",
            "VAT Uploaded into FTA?": "Report drafted in the FTA",
            "VAT Submitted?": "Report Submitted",
            "VAT Submission Confirmed to Client with Screen?": "Report Submitted",
            "VAT Report PDF Shared to Client, Summary, Sales & Purchase Register?": "Report Ran and shared to client / manager",
        }

    @api.model
    def _erp_vat_checklist_table_exists(self):
        self._cr.execute("""
            SELECT 1
              FROM information_schema.tables
             WHERE table_name = 'erp_service_vat_checklist_line'
        """)
        return bool(self._cr.fetchone())

    @api.model
    def _erp_vat_get_task_scope_name(self, task):
        if not task:
            return ""
        if "contract_scope_id" in task._fields and task.contract_scope_id:
            return task.contract_scope_id.name or ""
        if "scope_id" in task._fields and task.scope_id:
            return task.scope_id.name or ""
        return ""

    @api.model
    def _erp_vat_get_activity_scope_name(self, activity, task):
        scope_name = self._erp_vat_get_task_scope_name(task) if task else ""
        if not scope_name and activity and "erp_contract_scope_id" in activity._fields and activity.erp_contract_scope_id:
            scope_name = activity.erp_contract_scope_id.name or ""
        return (scope_name or "").strip()

    @api.model
    def _erp_vat_is_vat_filing_scope(self, scope_name):
        return "vat filing" in (scope_name or "").lower()

    @api.model
    def _erp_vat_activity_is_filing(self, scope_name, task_name, activity_text):
        if self._erp_vat_is_vat_filing_scope(scope_name):
            return True
        return (
            self._erp_vat_is_allowed_text(scope_name)
            or self._erp_vat_is_allowed_text(task_name)
            or self._erp_vat_is_allowed_text(activity_text)
        )

    @api.model
    def _erp_vat_returns_filing_domain(self):
        return [
            "|",
            ("erp_vat_is_filing", "=", True),
            ("erp_vat_scope_name", "ilike", "VAT Filing"),
        ]

    @api.model
    def _erp_activity_l4_cpt_contract(self, activity):
        task = self._erp_vat_get_activity_task(activity)
        if not task:
            return self.env["erp.service.contract"]
        if "cpabooks_shell_nav_contract_id" in task._fields and task.cpabooks_shell_nav_contract_id:
            return task.cpabooks_shell_nav_contract_id
        if task.service_contract_id:
            return task.service_contract_id
        if "linked_cpt_ids" in task._fields and task.linked_cpt_ids:
            return task.linked_cpt_ids[:1]
        return self.env["erp.service.contract"]

    @api.depends(
        "task_id",
        "erp_task_id",
        "res_model",
        "res_id",
        "task_id.cpabooks_shell_nav_contract_id",
        "task_id.service_contract_id",
        "task_id.linked_cpt_ids",
        "erp_task_id.cpabooks_shell_nav_contract_id",
        "erp_task_id.service_contract_id",
        "erp_task_id.linked_cpt_ids",
    )
    def _compute_erp_l4_cpt_cont_label(self):
        from . import erp_service_unified_shell_common as shell_common
        for activity in self:
            contract = self._erp_activity_l4_cpt_contract(activity)
            activity.erp_l4_cpt_cont_label = (
                shell_common._cpabooks_cpt_register_display_label(contract) if contract else ""
            )

    def _compute_vat_returns_sr(self):
        if not self:
            return
        ordered = self.sorted(
            lambda rec: (rec.date_deadline or fields.Date.from_string("1900-01-01"), -rec.id)
        )
        serial_by_id = {rec.id: index for index, rec in enumerate(ordered, 1)}
        for activity in self:
            activity.vat_returns_sr = serial_by_id.get(activity.id, 0)

    @api.model
    def _erp_vat_get_activity_task(self, activity):
        if activity.task_id:
            return activity.task_id
        if "erp_task_id" in activity._fields and activity.erp_task_id:
            return activity.erp_task_id
        if activity.res_model == "project.task" and activity.res_id:
            return self.env["project.task"].browse(activity.res_id).exists()[:1]
        return self.env["project.task"]

    @api.model
    def _erp_vat_get_stagger(self, activity, task):
        for record in (activity, task):
            if not record:
                continue
            for field_name in (
                "cpabooks_activity_stagger_type",
                "stagger_type",
                "stagger",
                "stagger_id",
                "freq_stagger",
                "frequency_stagger",
            ):
                if field_name not in record._fields:
                    continue
                value = record[field_name]
                if not value:
                    continue
                if value in TASK_SERV_FREQ_VALUES:
                    continue
                if hasattr(value, "name"):
                    name = (value.name or "").lower()
                    if "stagger 1" in name:
                        return "stagger_1"
                    if "stagger 2" in name:
                        return "stagger_2"
                    if "stagger 3" in name:
                        return "stagger_3"
                    continue
                if value in self._ERP_VAT_ALLOCATED_STAGGERS:
                    return value
        return False

    @api.model
    def _erp_vat_month_window(self, year, start_month):
        start = fields.Date.to_date("%04d-%02d-01" % (year, start_month))
        end = start + relativedelta(months=3, days=-1)
        return start, end

    @api.model
    def _erp_vat_stagger_reference_map(self):
        return {
            "stagger_1": _("Stagger 1 (Jan) covers Jan, Feb, Mar → due Apr"),
            "stagger_2": _("Stagger 2 (Feb) covers Feb, Mar, Apr → due May"),
            "stagger_3": _("Stagger 3 (Jun) covers Jun, Jul, Aug → due Sep"),
        }

    _ERP_VAT_STAGGER_CYCLES = (
        ("stagger_1", "Stagger 1", (
            ((1, 2, 3), 4),
            ((4, 5, 6), 7),
            ((7, 8, 9), 10),
            ((10, 11, 12), 1),
        )),
        ("stagger_2", "Stagger 2", (
            ((2, 3, 4), 5),
            ((5, 6, 7), 8),
            ((8, 9, 10), 11),
            ((11, 12, 1), 2),
        )),
        ("stagger_3", "Stagger 3", (
            ((6, 7, 8), 9),
            ((9, 10, 11), 12),
            ((12, 1, 2), 3),
            ((3, 4, 5), 6),
        )),
    )

    def _erp_stamp_vat_filing_selected(self):
        if self.env.context.get("skip_vat_filing_stamp"):
            return
        pending = self.filtered(lambda activity: activity.erp_vat_is_filing and not activity.erp_vat_filing_selected_on)
        if not pending:
            return
        pending.with_context(skip_vat_filing_stamp=True).sudo().write({
            "erp_vat_filing_user_id": self.env.user.id,
            "erp_vat_filing_selected_on": fields.Datetime.now(),
        })

    def _compute_erp_vat_stagger_matrix_html(self):
        from odoo.tools import html_escape
        month_names = {
            1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun",
            7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec",
        }
        today = fields.Date.context_today(self)
        rows = []
        for key, label, cycles in self._ERP_VAT_STAGGER_CYCLES:
            for coverage, due_month in cycles:
                current = due_month == today.month
                style = "background:#d1fae5;font-weight:700;" if current else ""
                rows.append(
                    "<tr style='%s'><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (
                        style,
                        html_escape(label),
                        html_escape(", ".join(month_names[month] for month in coverage)),
                        html_escape(month_names[due_month]),
                    )
                )
        table = (
            "<table class='table table-sm table-bordered' style='max-width:640px'>"
            "<thead><tr><th>Stagger</th><th>Period</th><th>Filing month</th></tr></thead>"
            "<tbody>%s</tbody></table>"
            "<p>Filing repeats every quarter. A date is used only when it falls in that stagger's filing month. "
            "Any other month must be corrected.</p>"
        ) % "".join(rows)
        for activity in self:
            activity.erp_vat_stagger_matrix_html = table

    @api.model
    def _erp_vat_format_month_names(self, start):
        return ", ".join(
            (start + relativedelta(months=offset)).strftime("%b")
            for offset in range(3)
        )

    @api.model
    def _erp_vat_stagger_start_months(self, stagger):
        """VAT coverage start months (3-month blocks ending the month before due)."""
        return {
            "stagger_1": (1, 4, 7, 10),   # Jan–Mar, Apr–Jun, Jul–Sep, Oct–Dec
            "stagger_2": (2, 5, 8, 11),   # Feb–Apr, May–Jul, Aug–Oct, Nov–Jan
            "stagger_3": (6, 9, 12, 3),   # Jun–Aug, Sep–Nov, Dec–Feb, Mar–May
        }.get(stagger, ())

    @api.model
    def _erp_vat_focus_six_month_bounds(self):
        """Last calendar month plus 5 forward months (6 total). e.g. today Jun -> May 1 through Oct 31."""
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        start = month_start - relativedelta(months=1)
        end = month_start + relativedelta(months=5) - relativedelta(days=1)
        return start, end

    @api.model
    def _erp_vat_returns_list_domain(self):
        start, end = self._erp_vat_focus_six_month_bounds()
        return [
            ("date_deadline", ">=", start),
            ("date_deadline", "<=", end),
        ] + self._erp_vat_returns_filing_domain()

    @api.model
    def _erp_vat_period_for(self, due_date, stagger):
        if not due_date:
            return {}
        due_date = fields.Date.to_date(due_date)
        if stagger not in ("stagger_1", "stagger_2", "stagger_3"):
            month_label = due_date.strftime("%B %Y")
            return {
                "stagger": "not_allocated",
                "year": due_date.year,
                "quarter": False,
                "start": due_date.replace(day=1),
                "end": due_date.replace(day=1) + relativedelta(months=1, days=-1),
                "label": _("Stagger Not Allocated / %s") % month_label,
                "bucket_label": month_label,
                "bucket_group": month_label,
                "stagger_coverage": month_label,
                "bucket_order": due_date.year * 100 + due_date.month,
            }
        stagger_label = dict(self._ERP_VAT_STAGGER_SELECTION).get(stagger, stagger)
        # Filing due sits in the month after coverage; also accept due inside coverage (legacy).
        due_months = {
            "stagger_1": (4, 7, 10, 1),
            "stagger_2": (5, 8, 11, 2),
            "stagger_3": (9, 12, 3, 6),
        }.get(stagger, ())
        if due_date.month in due_months:
            coverage_end = due_date.replace(day=1) - relativedelta(days=1)
            coverage_start = coverage_end.replace(day=1) - relativedelta(months=2)
            month_names = self._erp_vat_format_month_names(coverage_start)
            start_months = self._erp_vat_stagger_start_months(stagger)
            quarter = start_months.index(coverage_start.month) + 1 if coverage_start.month in start_months else 1
            return {
                "stagger": stagger,
                "year": coverage_start.year,
                "quarter": quarter,
                "start": coverage_start,
                "end": coverage_end,
                "label": "%s / %s" % (stagger_label, month_names),
                "bucket_label": month_names,
                "bucket_group": "%s / %s" % (stagger_label, month_names),
                "stagger_coverage": month_names,
                "bucket_order": quarter,
            }
        for year in (due_date.year - 1, due_date.year, due_date.year + 1):
            for quarter, start_month in enumerate(self._erp_vat_stagger_start_months(stagger), start=1):
                start, end = self._erp_vat_month_window(year, start_month)
                if start <= due_date <= end:
                    month_names = self._erp_vat_format_month_names(start)
                    return {
                        "stagger": stagger,
                        "year": start.year,
                        "quarter": quarter,
                        "start": start,
                        "end": end,
                        "label": "%s / %s" % (stagger_label, month_names),
                        "bucket_label": month_names,
                        "bucket_group": "%s / %s" % (stagger_label, month_names),
                        "stagger_coverage": month_names,
                        "bucket_order": quarter,
                    }
        return {}

    @api.model
    def _erp_vat_current_period(self):
        today = fields.Date.context_today(self)
        period_end_ref = today.replace(day=1) - relativedelta(days=1)
        # Last completed calendar month → stagger whose coverage just ended.
        # S1 ends Mar/Jun/Sep/Dec; S2 ends Apr/Jul/Oct/Jan; S3 ends May/Aug/Nov/Feb.
        month_to_stagger = {
            1: "stagger_2", 2: "stagger_3", 3: "stagger_1",
            4: "stagger_2", 5: "stagger_3", 6: "stagger_1",
            7: "stagger_2", 8: "stagger_3", 9: "stagger_1",
            10: "stagger_2", 11: "stagger_3", 12: "stagger_1",
        }
        stagger = month_to_stagger[period_end_ref.month]
        return self._erp_vat_period_for(period_end_ref, stagger)

    @api.model
    def _erp_vat_candidate_domain(self):
        return [
            "|",
            ("erp_vat_is_filing", "=", True),
            "|",
            ("res_model", "=", "project.task"),
            ("task_id", "!=", False),
        ]

    @api.model
    def _erp_vat_calculate_values(self, activity):
        values = {
            "erp_vat_scope_name": False,
            "erp_vat_is_filing": False,
            "erp_vat_stagger": False,
            "erp_vat_bucket_group": False,
            "erp_vat_stagger_coverage": False,
            "erp_vat_bucket_label": False,
            "erp_vat_bucket_order": 0,
            "erp_vat_quarter": False,
            "erp_vat_year": 0,
            "erp_vat_period_label": False,
            "erp_vat_period_start": False,
            "erp_vat_period_end": False,
            "erp_vat_is_current_period": False,
            "erp_vat_cont_order_value": 0.0,
        }
        task = self._erp_vat_get_activity_task(activity)
        scope_name = self._erp_vat_get_activity_scope_name(activity, task)
        task_name = (task.display_name or task.name or "") if task else ""
        activity_text = (activity.summary or "").strip()
        if not self._erp_vat_activity_is_filing(scope_name, task_name, activity_text):
            return values
        stagger = self._erp_vat_get_stagger(activity, task)
        period = self._erp_vat_period_for(activity.date_deadline, stagger)
        values["erp_vat_scope_name"] = scope_name or False
        current_period = self._erp_vat_current_period()
        report_stagger = period.get("stagger") or "not_allocated"
        period_start = period.get("start")
        period_end = period.get("end")
        is_current = False
        if report_stagger == "not_allocated":
            is_current = bool(
                activity.date_deadline
                and current_period.get("start")
                and current_period.get("end")
                and current_period["start"] <= activity.date_deadline <= current_period["end"]
            )
        else:
            is_current = (
                report_stagger == current_period.get("stagger")
                and period.get("year") == current_period.get("year")
                and period_start == current_period.get("start")
                and period_end == current_period.get("end")
            )

        contract = self._erp_activity_l4_cpt_contract(activity)
        cont_order_value = 0.0
        if contract and period_start and period_end:
            p_start = fields.Date.to_date(period_start)
            p_end = fields.Date.to_date(period_end)
            overlap_lines = contract.billing_line_ids.filtered(
                lambda l: l.period_start and l.period_end and
                          fields.Date.to_date(l.period_start) <= p_end and
                          fields.Date.to_date(l.period_end) >= p_start
            )
            if scope_name:
                scope_name_lower = scope_name.strip().lower()
                matched_lines = overlap_lines.filtered(
                    lambda l: (l.contract_scope or "").strip().lower() == scope_name_lower
                )
                if not matched_lines:
                    if "vat" in scope_name_lower:
                        matched_lines = overlap_lines.filtered(
                            lambda l: "vat" in (l.contract_scope or "").strip().lower()
                        )
                overlap_lines = matched_lines

            if overlap_lines:
                cont_order_value = sum(overlap_lines.mapped("amount"))

        if not cont_order_value and task:
            freq = getattr(activity, 'cpabooks_shell_invoice_frequency', False) or ''
            summary_lower = (activity.summary or '').lower()
            if freq == 'quarterly' or 'quarterly' in summary_lower:
                cont_order_value = task.service_quarterly_amount
            elif freq == 'monthly' or 'monthly' in summary_lower:
                cont_order_value = task.service_monthly_amount
            elif freq == 'yearly' or 'yearly' in summary_lower:
                cont_order_value = task.service_yearly_amount
            else:
                cont_order_value = task.service_quarterly_amount or task.service_monthly_amount or 0.0

        values.update({
            "erp_vat_is_filing": True,
            "erp_vat_stagger": report_stagger,
            "erp_vat_bucket_label": period.get("bucket_label") or False,
            "erp_vat_bucket_group": period.get("bucket_group") or False,
            "erp_vat_stagger_coverage": period.get("stagger_coverage") or False,
            "erp_vat_bucket_order": period.get("bucket_order") or 0,
            "erp_vat_quarter": (
                "q%s" % period["quarter"]
                if period.get("quarter") in (1, 2, 3, 4)
                else False
            ),
            "erp_vat_year": period.get("year") or 0,
            "erp_vat_period_label": period.get("label") or False,
            "erp_vat_period_start": period_start,
            "erp_vat_period_end": period_end,
            "erp_vat_is_current_period": is_current,
            "erp_vat_cont_order_value": cont_order_value,
        })
        return values

    @api.depends(
        "date_deadline",
        "summary",
        "task_id",
        "task_id.stagger_type",
        "task_id.contract_scope_id",
        "erp_task_id",
        "erp_task_id.stagger_type",
        "erp_task_id.contract_scope_id",
        "erp_contract_scope_id",
        "cpabooks_activity_stagger_type",
        "res_model",
        "res_id",
        "activity_type_id",
        "activity_type_id.name",
    )
    def _compute_erp_vat_return_fields(self):
        for activity in self:
            values = self._erp_vat_calculate_values(activity)
            activity.erp_vat_scope_name = values["erp_vat_scope_name"]
            activity.erp_vat_is_filing = values["erp_vat_is_filing"]
            activity.erp_vat_stagger = values["erp_vat_stagger"]
            activity.erp_vat_bucket_group = values["erp_vat_bucket_group"]
            activity.erp_vat_stagger_coverage = values["erp_vat_stagger_coverage"]
            activity.erp_vat_bucket_label = values["erp_vat_bucket_label"]
            activity.erp_vat_bucket_order = values["erp_vat_bucket_order"]
            activity.erp_vat_quarter = values["erp_vat_quarter"]
            activity.erp_vat_year = values["erp_vat_year"]
            activity.erp_vat_period_label = values["erp_vat_period_label"]
            activity.erp_vat_period_start = values["erp_vat_period_start"]
            activity.erp_vat_period_end = values["erp_vat_period_end"]
            activity.erp_vat_is_current_period = values["erp_vat_is_current_period"]
            activity.erp_vat_cont_order_value = values["erp_vat_cont_order_value"]

    @api.depends(
        "erp_vat_is_filing",
        "erp_vat_stagger",
        "erp_vat_stagger_coverage",
        "erp_vat_bucket_group",
        "date_deadline",
    )
    def _compute_erp_vat_stagger_info_html(self):
        reference = self._erp_vat_stagger_reference_map()
        rows = "".join(
            "<li><strong>%s</strong></li>" % line
            for line in reference.values()
        )
        for activity in self:
            current = ""
            if activity.erp_vat_is_filing and activity.date_deadline:
                stagger_label = dict(self._ERP_VAT_STAGGER_SELECTION).get(activity.erp_vat_stagger, "")
                coverage = activity.erp_vat_stagger_coverage or ""
                if stagger_label and coverage:
                    current = (
                        "<p style='margin-top:12px'><strong>%s</strong><br/>"
                        "%s: <strong>%s</strong></p>"
                    ) % (_("This activity"), stagger_label, coverage)
            activity.erp_vat_stagger_info_html = (
                "<div><p><strong>%s</strong></p><ul>%s</ul>%s</div>"
            ) % (_("VAT Stagger reference"), rows, current)

    @api.depends("vat_checklist_line_ids.is_done", "vat_checklist_line_ids.time_minutes")
    def _compute_vat_checklist_metrics(self):
        if not self._erp_vat_checklist_table_exists():
            for activity in self:
                activity.vat_score = 0.0
                activity.vat_progress_percent = 0.0
            return
        for activity in self:
            lines = activity.vat_checklist_line_ids
            total_weight = sum(lines.mapped("time_minutes"))
            if not total_weight:
                total_weight = float(len(lines))
                done_weight = float(len(lines.filtered("is_done")))
            else:
                done_weight = float(sum(line.time_minutes for line in lines if line.is_done))
            score = (100.0 * done_weight / total_weight) if total_weight else 0.0
            activity.vat_score = round(score, 2)
            activity.vat_progress_percent = activity.vat_score

    @api.depends("vat_progress_percent")
    def _compute_vat_progress_graph_html(self):
        for activity in self:
            width = max(min(activity.vat_progress_percent or 0.0, 100.0), 0.0)
            activity.vat_progress_graph_html = (
                "<div style='max-width:420px'>"
                "<div style='display:flex;justify-content:space-between;font-weight:600;margin-bottom:6px;'>"
                "<span>VAT 201 Progress</span><span>%s%%</span>"
                "</div>"
                "<div style='height:14px;background:#d9e2ec;border-radius:999px;overflow:hidden;'>"
                "<div style='height:14px;width:%s%%;background:linear-gradient(90deg,#0f766e,#14b8a6);'></div>"
                "</div></div>"
            ) % (round(width, 2), round(width, 2))

    def _ensure_vat_checklist_lines(self):
        if self.env.context.get("skip_vat_checklist_seed"):
            return
        if not self._erp_vat_checklist_table_exists():
            return
        template = self._erp_vat_default_checklist_steps()
        legacy_renames = self._erp_vat_legacy_step_renames()
        for activity in self.filtered("erp_vat_is_filing"):
            for line in activity.vat_checklist_line_ids:
                new_name = legacy_renames.get(line.name)
                if not new_name or new_name == line.name:
                    continue
                duplicate = activity.vat_checklist_line_ids.filtered(
                    lambda rec, line_id=line.id, target=new_name: rec.id != line_id and rec.name == target
                )
                if duplicate:
                    if line.is_done and not duplicate[:1].is_done:
                        duplicate[:1].write({"is_done": True})
                    line.unlink()
                else:
                    line.write({"name": new_name})
            existing_by_name = {line.name: line for line in activity.vat_checklist_line_ids if line.name}
            commands = []
            for index, (step_name, minutes) in enumerate(template, start=1):
                sequence = index * 10
                line = existing_by_name.get(step_name)
                if line:
                    updates = {}
                    if line.sequence != sequence:
                        updates["sequence"] = sequence
                    if line.time_minutes != minutes:
                        updates["time_minutes"] = minutes
                    if updates:
                        line.write(updates)
                else:
                    commands.append((0, 0, {
                        "sequence": sequence,
                        "name": step_name,
                        "time_minutes": minutes,
                    }))
            if commands:
                activity.write({"vat_checklist_line_ids": commands})

    @api.model_create_multi
    def create(self, vals_list):
        activities = super().create(vals_list)
        activities._ensure_vat_checklist_lines()
        return activities

    def write(self, vals):
        result = super().write(vals)
        if any(field in vals for field in ("activity_type_id", "task_id", "date_deadline", "res_model", "res_id", "summary", "cpabooks_activity_stagger_type")):
            self._ensure_vat_checklist_lines()
        return result

    @api.model
    def _search(self, args, offset=0, limit=None, order=None, count=False, access_rights_uid=None):
        args = list(args or [])
        if self.env.context.get("erp_vat_returns_six_month"):
            start, end = self._erp_vat_focus_six_month_bounds()
            args += [
                ("date_deadline", ">=", start),
                ("date_deadline", "<=", end),
            ]
        return super(MailActivity, self)._search(
            args,
            offset=offset,
            limit=limit,
            order=order,
            count=count,
            access_rights_uid=access_rights_uid,
        )

    @api.model
    def _erp_vat_returns_action_context(self):
        return {
            "search_default_vat_filing": 1,
            "search_default_focus_six_months": 1,
            "search_default_group_by_due_month": 1,
            "erp_vat_returns_six_month": 1,
            "active_test": False,
        }

    @api.model
    def _erp_mail_activity_action_with_views(self, action, tree_xmlid, form_xmlid=None):
        """Server actions must return views; read() alone omits them in Odoo 14."""
        form_xmlid = form_xmlid or "co_erp_tally.mail_activity_view_form"
        tree_view = self.env.ref(tree_xmlid, raise_if_not_found=False)
        form_view = self.env.ref(form_xmlid, raise_if_not_found=False)
        views = []
        if tree_view:
            views.append((tree_view.id, "tree"))
        if form_view:
            views.append((form_view.id, "form"))
        if not views:
            views = [(False, "tree"), (False, "form")]
        action["views"] = views
        action["view_mode"] = "tree,form"
        if tree_view:
            action["view_id"] = tree_view.id
        return action

    @api.model
    def action_open_erp_vat_returns(self):
        activities = self.with_context(active_test=False).search(self._erp_vat_candidate_domain())
        if activities:
            for activity in activities:
                values = self._erp_vat_calculate_values(activity)
                self._cr.execute(
                    """
                    UPDATE mail_activity
                       SET erp_vat_scope_name = %s,
                           erp_vat_is_filing = %s,
                           erp_vat_stagger = %s,
                           erp_vat_bucket_group = %s,
                           erp_vat_stagger_coverage = %s,
                           erp_vat_bucket_label = %s,
                           erp_vat_bucket_order = %s,
                           erp_vat_quarter = %s,
                           erp_vat_year = %s,
                           erp_vat_period_label = %s,
                           erp_vat_period_start = NULLIF(NULLIF(%s::text, 'false'), 'False')::date,
                           erp_vat_period_end = NULLIF(NULLIF(%s::text, 'false'), 'False')::date,
                           erp_vat_is_current_period = %s,
                           erp_vat_cont_order_value = %s
                     WHERE id = %s
                    """,
                    (
                        values["erp_vat_scope_name"],
                        values["erp_vat_is_filing"],
                        values["erp_vat_stagger"],
                        values["erp_vat_bucket_group"],
                        values["erp_vat_stagger_coverage"],
                        values["erp_vat_bucket_label"],
                        values["erp_vat_bucket_order"],
                        values["erp_vat_quarter"],
                        values["erp_vat_year"],
                        values["erp_vat_period_label"],
                        values["erp_vat_period_start"] or None,
                        values["erp_vat_period_end"] or None,
                        values["erp_vat_is_current_period"],
                        values["erp_vat_cont_order_value"],
                        activity.id,
                    ),
                )
            filing_activities = activities.filtered(
                lambda rec: self._erp_vat_calculate_values(rec)["erp_vat_is_filing"]
            )
            filing_activities._ensure_vat_checklist_lines()
        action = self.env.ref("co_erp_tally.erp_service_vat_returns_action").read()[0]
        action = self._erp_mail_activity_action_with_views(
            action,
            "co_erp_tally.erp_service_vat_returns_tree_view",
        )
        action["domain"] = self._erp_vat_returns_list_domain()
        action["context"] = self._erp_vat_returns_action_context()
        return action

    @api.model
    def action_create_erp_vat_activity(self):
        activity_type = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
        activity_model = self.env["ir.model"].search([("model", "=", "project.task")], limit=1)
        view = self.env.ref("co_erp_tally.mail_activity_view_form", raise_if_not_found=False)
        return {
            "name": _("L6- Create Activity"),
            "type": "ir.actions.act_window",
            "res_model": "mail.activity",
            "view_mode": "form",
            "views": [(view.id, "form")] if view else [(False, "form")],
            "target": "new",
            "context": {
                "default_activity_type_id": activity_type.id if activity_type else False,
                "default_res_model": "project.task",
                "default_res_model_id": activity_model.id if activity_model else False,
                "default_user_id": self.env.user.id,
                "default_date_deadline": fields.Date.context_today(self),
            },
        }
