# -*- coding: utf-8 -*-
import calendar
import csv
import io
import base64
from collections import OrderedDict, defaultdict
from datetime import date
from html import escape
from urllib.parse import quote

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models


class ErpServicePlanning(models.TransientModel):
    _name = "erp.service.planning"
    _description = "ERP Services Planning"

    SECTION_SELECTION = [
        ("contract", "Contract Overdues"),
        ("project", "Project Overdues"),
        ("task", "Task Overdues"),
        ("activity", "Activity Overdues"),
        ("timesheet", "Timesheet Overdues"),
        ("attendance", "Attendance Overdues"),
    ]
    DETAIL_LEVEL_SELECTION = [
        ("collapsed", "Show Monthly"),
        ("day", "Show Daily"),
        ("project", "Show Project Wise"),
        ("task", "Show Task Wise"),
        ("activity", "Show Activity Wise"),
        ("all", "Expand All"),
    ]

    name = fields.Char(default="Planning Overview", readonly=True)
    section = fields.Selection(SECTION_SELECTION, required=True, default="contract")
    month_anchor = fields.Date(required=True, default=lambda self: fields.Date.context_today(self).replace(day=1))
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    customer_id = fields.Many2one("res.partner", string="Customer")
    assigned_user_id = fields.Many2one("res.users", string="Assigned User")
    project_filter_id = fields.Many2one("project.project", string="Project Filter")
    print_status_filter = fields.Selection([
        ("pending", "Pending"),
        ("all", "All"),
        ("todo", "To Do"),
        ("in_progress", "In Progress"),
        ("planning", "Planning"),
        ("done", "Done"),
    ], string="Print Status", default="pending")
    detail_level = fields.Selection(DETAIL_LEVEL_SELECTION, string="Expand", default="collapsed")
    edit_mode = fields.Boolean(string="Editing Mode")
    close_until_date = fields.Date(string="Close Until Date")
    scope_filter_id = fields.Many2one("project.task.scope", string="Scope Filter")
    period_filter = fields.Selection([
        ("all", "All"),
        ("month", "Month"),
        ("quarter", "Quarter"),
        ("year", "Year"),
        ("once", "Once"),
    ], string="Per", default="all")
    wrap_lines = fields.Boolean(string="Wrap Lines")
    html_content = fields.Html(sanitize=False, readonly=True)

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        if self.env.context.get("default_section"):
            vals["section"] = self.env.context["default_section"]
        if "project_filter_id" in fields_list and not vals.get("project_filter_id"):
            project = self._get_default_project_filter()
            if project:
                vals["project_filter_id"] = project.id
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._compute_html_content()
        return records

    def write(self, vals):
        res = super().write(vals)
        if {"section", "month_anchor", "company_id", "customer_id", "assigned_user_id", "project_filter_id", "print_status_filter", "detail_level", "edit_mode", "scope_filter_id", "period_filter", "wrap_lines"} & set(vals):
            self._compute_html_content()
        return res

    def action_refresh(self):
        self._compute_html_content()
        return self._planning_action()

    def action_expand_all(self):
        self.ensure_one()
        self.detail_level = "all"
        return self._planning_action()

    def action_collapse_all(self):
        self.ensure_one()
        self.detail_level = "collapsed"
        return self._planning_action()

    def action_show_monthly(self):
        self.ensure_one()
        self.detail_level = "collapsed"
        return self._planning_action()

    def action_show_daily(self):
        self.ensure_one()
        self.detail_level = "day"
        return self._planning_action()

    def action_show_project_wise(self):
        self.ensure_one()
        self.detail_level = "project"
        return self._planning_action()

    def action_show_task_wise(self):
        self.ensure_one()
        self.detail_level = "task"
        return self._planning_action()

    def action_show_activity_wise(self):
        self.ensure_one()
        self.detail_level = "activity"
        return self._planning_action()

    def action_toggle_edit_mode(self):
        self.ensure_one()
        self.edit_mode = not self.edit_mode
        return self._planning_action()

    def action_close_activities_until_date(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Close Activities"),
            "res_model": "erp.service.activity.close.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_planning_id": self.id,
                "default_close_until_date": fields.Date.context_today(self),
            },
        }

    def action_reset_past_activities(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        reset_date = today - relativedelta(days=1)
        activities = self._get_linked_activities().filtered(
            lambda activity: activity.date_deadline
            and activity.date_deadline < today
            and getattr(activity, "state", False) not in ("done", "cancel")
        )
        activities.write({"date_deadline": reset_date})
        self._compute_html_content()
        return self._planning_action()

    def action_print_project_status_pdf(self):
        self.ensure_one()
        return self.env.ref("co_erp_tally.erp_service_project_status_report_action").report_action(self)

    @api.model
    def _get_default_project_filter(self):
        params = []
        where_parts = ["task.project_id IS NOT NULL", "project.active IS TRUE"]
        if self.env.company:
            where_parts.append("task.company_id = %s")
            params.append(self.env.company.id)
        self.env.cr.execute("""
            SELECT task.project_id
              FROM project_task task
              JOIN project_project project ON project.id = task.project_id
             WHERE %s
             GROUP BY task.project_id
             ORDER BY COUNT(task.id) DESC, task.project_id
             LIMIT 1
        """ % " AND ".join(where_parts), params)
        row = self.env.cr.fetchone()
        if row and row[0]:
            return self.env["project.project"].browse(row[0])
        return self.env["project.project"].search([("active", "=", True)], limit=1)

    def _planning_action(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "view_mode": "form",
            "res_id": self.id,
            "target": "current",
        }

    @api.model
    def open_planning_action(self, section):
        if section == "task":
            section = "project"
        vals = {"section": section}
        if section == "project":
            project = self._get_default_project_filter()
            if project:
                vals["project_filter_id"] = project.id
        record = self.create(vals)
        return {
            "type": "ir.actions.act_window",
            "name": dict(self.SECTION_SELECTION).get(section, _("Planning")),
            "res_model": self._name,
            "view_mode": "form",
            "res_id": record.id,
            "target": "current",
        }

    def _compute_html_content(self):
        for record in self:
            months = record._get_month_buckets()
            if record.section == "contract":
                record.html_content = record._render_contract_section(months)
            elif record.section == "project":
                record.html_content = record._render_project_section(months)
            elif record.section == "task":
                record.html_content = record._render_project_section(months)
            elif record.section == "activity":
                record.html_content = record._render_activity_section(months)
            elif record.section == "timesheet":
                record.html_content = record._render_timesheet_section(months)
            else:
                record.html_content = record._render_attendance_section(months)

    def _get_month_buckets(self):
        anchor = fields.Date.from_string(self.month_anchor) if self.month_anchor else fields.Date.context_today(self).replace(day=1)
        month_starts = [anchor - relativedelta(months=1)]
        for index in range(11):
            month_starts.append(anchor + relativedelta(months=index))
        return [{
            "start": month_start,
            "end": month_start + relativedelta(months=1, days=-1),
            "key": month_start.strftime("%Y-%m"),
            "label": month_start.strftime("%b %Y").upper(),
        } for month_start in month_starts]

    def _section_base_domain(self):
        domain = []
        if self.company_id:
            domain.append(("company_id", "=", self.company_id.id))
        return domain

    def _render_section_table(self, title, months, row_labels, row_data, older_label, link_map=None, cell_html_map=None, intro_text=False):
        headers = "".join("<th class='o_erp_section_month_cell'>%s</th>" % escape(month["label"]) for month in months)
        rows = []
        link_map = link_map or {}
        cell_html_map = cell_html_map or {}
        white_space = "normal" if self.wrap_lines else "nowrap"
        for row_key, row_title in row_labels:
            cells = []
            for month in months:
                value = row_data[row_key].get(month["key"], 0)
                url = link_map.get(row_key, {}).get(month["key"])
                custom_html = cell_html_map.get(row_key, {}).get(month["key"])
                if custom_html:
                    value_html = custom_html
                else:
                    value_text = self._format_number(value) if isinstance(value, float) else str(value)
                    if url and str(url).startswith("#"):
                        target_id = str(url)[1:]
                        value_html = (
                            "<a href='%s' onclick=\"var el=document.getElementById('%s');"
                            "if(el){el.setAttribute('open','open');"
                            "el.querySelectorAll('details').forEach(function(d){d.setAttribute('open','open');});"
                            "setTimeout(function(){el.scrollIntoView({block:'start'});},10);}\">%s</a>"
                        ) % (escape(url, quote=True), escape(target_id, quote=True), escape(value_text))
                    else:
                        value_html = "<a href='%s'>%s</a>" % (escape(url, quote=True), escape(value_text)) if url else escape(value_text)
                cells.append("<td class='o_erp_section_month_cell'>%s</td>" % value_html)
            older_value = row_data[row_key].get("older", 0)
            older_url = link_map.get(row_key, {}).get("older")
            older_custom_html = cell_html_map.get(row_key, {}).get("older")
            if older_custom_html:
                older_html = older_custom_html
            else:
                older_text = self._format_number(older_value) if isinstance(older_value, float) else str(older_value)
                if older_url and str(older_url).startswith("#"):
                    target_id = str(older_url)[1:]
                    older_html = (
                        "<a href='%s' onclick=\"var el=document.getElementById('%s');"
                        "if(el){el.setAttribute('open','open');"
                        "el.querySelectorAll('details').forEach(function(d){d.setAttribute('open','open');});"
                        "setTimeout(function(){el.scrollIntoView({block:'start'});},10);}\">%s</a>"
                    ) % (escape(older_url, quote=True), escape(target_id, quote=True), escape(older_text))
                else:
                    older_html = "<a href='%s'>%s</a>" % (escape(older_url, quote=True), escape(older_text)) if older_url else escape(older_text)
            rows.append("<tr><td class='o_erp_section_metric_cell'><strong>%s</strong></td>%s<td class='o_erp_section_month_cell'>%s</td></tr>" % (
                escape(row_title),
                "".join(cells),
                older_html,
            ))
        return """
            <div class="o_form_label" style="font-size:18px; margin-bottom:12px;">%s</div>
            <p style="margin-bottom:8px;">%s</p>
            <div style="overflow-x:auto;">
            <table class="table table-sm table-bordered o_main_table o_erp_section_summary_table" style="white-space:%s; table-layout:fixed; min-width:1180px;">
                <thead>
                    <tr><th class="o_erp_section_metric_cell">Metric</th>%s<th class="o_erp_section_month_cell">%s</th></tr>
                </thead>
                <tbody>%s</tbody>
            </table>
            </div>
        """ % (
            escape(title),
            escape(intro_text or "Last month, current month, and next 10 months are shown. Older backlog before last month is grouped at the end."),
            white_space,
            headers,
            escape(older_label),
            "".join(rows),
        )

    def _task_bucket_url(self, task_ids):
        task_ids = [task_id for task_id in task_ids if task_id]
        if not task_ids:
            return False
        action = self.env.ref("project.action_view_task")
        domain = quote(str([("id", "in", task_ids)]))
        return "/web#action=%s&model=project.task&view_type=list&domain=%s" % (action.id, domain)

    def _project_bucket_url(self, project_ids):
        project_ids = [project_id for project_id in project_ids if project_id]
        if not project_ids:
            return False
        action = self.env.ref("project.open_view_project_all")
        domain = quote(str([("id", "in", project_ids)]))
        return "/web#action=%s&model=project.project&view_type=list&domain=%s" % (action.id, domain)

    def _record_url(self, model, record_id, target=False):
        if not record_id:
            return False
        target_part = "&target=%s" % target if target else ""
        return "/web#id=%s&model=%s&view_type=form%s" % (record_id, model, target_part)

    def _maybe_edit_link(self, label, model, record_id, force=False, target=False, new_window=False):
        label = escape(label or "-")
        url = self._record_url(model, record_id, target=target)
        if not (self.edit_mode or force) or not url:
            return label
        target_attr = " target='_blank' rel='noopener'" if new_window else ""
        return "<a href='%s'%s>%s</a>" % (escape(url, quote=True), target_attr, label)

    def _record_action_url(self, model_key, record_id, action_key):
        return "/erp_services/planning/action/%s/%s/%s" % (
            quote(model_key or ""),
            int(record_id or 0),
            quote(action_key or ""),
        )

    def _render_row_actions(self, model_key, record_id):
        if not record_id:
            return ""
        if model_key == "project":
            labels = [("delete", "Delete"), ("archive", "Archive"), ("close", "Closed"), ("cancel", "Cancel")]
        else:
            labels = [("done", "Done"), ("delete", "Delete"), ("close", "Close"), ("cancel", "Cancel")]
        links = "".join(
            "<a href='%s' data-action-key='%s' onclick=\"return window.erpHandleRowAction(this);\">%s</a>" % (
                escape(self._record_action_url(model_key, record_id, key), quote=True),
                escape(key, quote=True),
                escape(label),
            )
            for key, label in labels
        )
        return """
            <details class="o_erp_row_actions">
                <summary>Action</summary>
                <div>%s</div>
            </details>
        """ % links

    def _normalize_state_key(self, value):
        token = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
        if token in ("todo", "to_do", "planned", "planning", "open", "new", "today", "overdue", "pending", "no_status"):
            return "todo"
        if token in ("in_progress", "progress", "working", "ongoing", "active"):
            return "in_progress"
        if token in ("done", "closed", "close", "complete", "completed"):
            return "done"
        if token in ("hold", "on_hold", "waiting", "blocked", "cancel", "cancelled", "archive", "archived"):
            return "hold"
        return False

    def _state_label(self, state_key, default="Todo"):
        labels = {
            "todo": "Todo",
            "in_progress": "In Progress",
            "done": "Done",
            "hold": "Hold",
        }
        return labels.get(state_key, default)

    def _get_task_state_key(self, task):
        raw_state = task.state if task and "state" in task._fields else False
        return self._normalize_state_key(raw_state) or "todo"

    def _get_activity_state_key(self, activity):
        raw_state = activity.state if activity and "state" in activity._fields else False
        return self._normalize_state_key(raw_state) or "todo"

    def _get_project_state_key(self, project, task_rows=False):
        if project:
            raw_state = False
            if "state" in project._fields:
                raw_state = project.state
            elif "project_state_id" in project._fields and project.project_state_id:
                raw_state = project.project_state_id.name
            normalized = self._normalize_state_key(raw_state)
            if normalized:
                return normalized
        keys = []
        for task_row in (task_rows or []):
            key = task_row.get("state_key") or self._normalize_state_key(task_row.get("task_status"))
            if key:
                keys.append(key)
        unique_keys = set(keys)
        if "in_progress" in unique_keys or ("todo" in unique_keys and "done" in unique_keys):
            return "in_progress"
        if "todo" in unique_keys:
            return "todo"
        if "hold" in unique_keys:
            return "hold"
        if "done" in unique_keys:
            return "done"
        return "in_progress" if project and project.active else "todo"

    def _get_state_options(self):
        task_model = self.env["project.task"]
        if "state" not in task_model._fields:
            return []
        selection_keys = {key for key, _label in task_model._fields["state"].selection}
        options = []
        for key, label in (
            ("todo", "Todo"),
            ("in_progress", "In Progress"),
            ("done", "Done"),
            ("hold", "Hold"),
        ):
            if key in selection_keys:
                options.append({"id": key, "name": label})
        return options

    def _is_cancelled_record(self, record):
        state = getattr(record, "state", False)
        if state == "cancel":
            return True
        if "stage_id" in record._fields and record.stage_id and (record.stage_id.name or "").strip().lower() in ("cancel", "cancelled"):
            return True
        if "project_state_id" in record._fields and record.project_state_id and (record.project_state_id.name or "").strip().lower() in ("cancel", "cancelled"):
            return True
        return False

    def _format_number(self, value):
        value = value or 0.0
        if abs(value - round(value)) < 0.000001:
            return str(int(round(value)))
        return ("%.2f" % value).rstrip("0").rstrip(".")

    def _clean_paid_amount(self, paid_amount, amount_total):
        paid_amount = paid_amount or 0.0
        amount_total = amount_total or 0.0
        if paid_amount and amount_total and abs(paid_amount - amount_total) < 0.000001:
            return 0.0
        return paid_amount

    def _get_task_paid_amount(self, task, amount_total=False):
        amount_total = amount_total if amount_total is not False else (getattr(task, "amount", 0.0) or task.service_amount or 0.0)
        return self._clean_paid_amount(task.service_amount_paid or getattr(task, "amount_paid", 0.0) or 0.0, amount_total)

    def _format_short_date(self, value):
        if not value:
            return ""
        if isinstance(value, str):
            try:
                value = fields.Date.from_string(value)
            except Exception:
                return value
        return value.strftime("%d/%b")

    def _get_project_status_label(self, project):
        if not project:
            return ""
        return self._state_label(self._get_project_state_key(project), "In Progress")

    def _get_task_status_label(self, task):
        return self._state_label(self._get_task_state_key(task))

    def _get_task_status_key(self, task):
        return self._get_task_state_key(task)

    def _get_activity_status_label(self, activity):
        return self._state_label(self._get_activity_state_key(activity))

    def _task_matches_print_status(self, task):
        status_filter = self.print_status_filter or "pending"
        if status_filter == "all":
            return True
        key = self._get_task_status_key(task)
        label = self._get_task_status_label(task).lower()
        if status_filter == "pending":
            return key in ("todo", "in_progress", "planning", "planned") or any(word in label for word in ("to do", "progress", "planning", "planned"))
        if status_filter == "todo":
            return key == "todo" or "to do" in label
        if status_filter == "in_progress":
            return key == "in_progress" or "progress" in label
        if status_filter == "planning":
            return key in ("planning", "planned") or "planning" in label or "planned" in label
        if status_filter == "done":
            return key == "done" or "done" in label
        return True

    def _get_print_status_filter_label(self):
        self.ensure_one()
        return dict(self._fields["print_status_filter"].selection).get(self.print_status_filter, self.print_status_filter or "")

    def _get_task_bucket_map(self, months, tasks):
        bucket_map = {}
        for month in months:
            bucket_map[month["key"]] = []
        bucket_map["older"] = []
        for task in tasks:
            key = self._bucket_key(task.date_deadline, months)
            if key:
                bucket_map.setdefault(key, []).append(task.id)
        return {"count": {key: self._task_bucket_url(task_ids) for key, task_ids in bucket_map.items() if task_ids}}

    def _render_task_detail_tables(self, months, tasks):
        if not tasks:
            return ""
        bucketed_tasks = defaultdict(lambda: defaultdict(list))
        for task in tasks:
            key = self._bucket_key(task.date_deadline, months)
            if key:
                bucketed_tasks[key][task.project_id.id or 0].append(task)
        if not bucketed_tasks:
            return ""
        white_space = "normal" if self.wrap_lines else "nowrap"
        intro_html = """
            <div style="margin-top:24px; padding-top:12px; border-top:1px solid #666;">
                <div class="o_form_label" style="font-size:18px; margin-bottom:10px;">Month Wise Task Breakdown</div>
                <p style="margin-bottom:8px;">Only open tasks are shown. Months with no open tasks are hidden.</p>
            </div>
        """
        detail_sections = []
        current_month_label = months[0]["label"] if months else ""
        ordered_keys = ["older"] + [month["key"] for month in months]
        for key in ordered_keys:
            month_projects = bucketed_tasks.get(key, {})
            if not month_projects:
                continue
            if key == "older":
                title = "Prior to %s" % current_month_label
            else:
                month = next((month for month in months if month["key"] == key), False)
                title = "%s Month" % month["label"].title() if month else key
            rows = []
            for project_id, project_tasks in sorted(month_projects.items(), key=lambda item: (
                item[1][0].project_id.display_name if item[1] and item[1][0].project_id else "",
                min(task.date_deadline or date.today() for task in item[1]) if item[1] else date.today(),
            )):
                project = project_tasks[0].project_id if project_tasks else self.env["project.project"]
                rows.append(self._render_task_month_project_row(project, project_tasks))
            detail_sections.append("""
                <div style="margin-top:18px;">
                    <div class="o_form_label" style="font-size:16px; margin-bottom:8px;">%s</div>
                    <div class="o_erp_month_table_wrap">
                    <div style="overflow-x:auto;">
                    <table class="table table-sm table-bordered o_main_table o_erp_month_table" style="white-space:%s;">
                        <thead>
                            <tr>
                                <th>Task</th>
                                <th>Project</th>
                                <th>Project Center</th>
                                <th>Scope</th>
                                <th>Cont. Amount</th>
                                <th>Yearly Amount</th>
                                <th>Paid Amount</th>
                                <th>Due Amount</th>
                                <th>Planned Hrs</th>
                                <th>Actual Hrs</th>
                                <th>Due Date</th>
                                <th>Assigned User</th>
                                <th class="o_erp_actions_cell">Action</th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                    </div>
                    </div>
                </div>
            """ % (escape(title), white_space, "".join(rows)))
        return intro_html + "".join(detail_sections)

    def _render_task_month_project_row(self, project, tasks):
        project_record = project if project else self.env["project.project"]
        project_contract = project_record.service_contract_id if project_record else self.env["erp.service.contract"]
        task_contracts = self.env["erp.service.contract"].browse([
            task.service_contract_id.id for task in tasks if task.service_contract_id
        ])
        contracts = (project_contract | task_contracts).filtered(lambda contract: contract)
        scopes = ", ".join(sorted({task.contract_scope_id.display_name for task in tasks if task.contract_scope_id})) or "-"
        users = ", ".join(sorted({task.user_id.display_name for task in tasks if task.user_id})) or "-"
        due_dates = [task.date_deadline for task in tasks if task.date_deadline]
        actual_hours = sum((getattr(task, "effective_hours", 0.0) or 0.0) for task in tasks)
        paid_amount = sum(
            contracts.mapped("billing_line_ids").filtered(lambda line: line.invoice_status == "paid").mapped("amount")
        )
        due_amount = sum(
            contracts.mapped("billing_line_ids").filtered(lambda line: line.invoice_status in ("draft", "open", "manual")).mapped("amount")
        )
        summary_cells = [
            "<strong>%s</strong>" % escape("%s task(s)" % len(tasks)),
            "<strong>%s</strong>" % escape(project_record.display_name or "-"),
            "<strong>%s</strong>" % escape(project_contract.display_name or "-"),
            escape(scopes),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(sum(contracts.mapped("contract_amount")), 2))),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(sum(contracts.mapped("yearly_amount")), 2))),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(paid_amount, 2))),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(due_amount, 2))),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(sum(task.planned_hours or 0.0 for task in tasks), 2))),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(actual_hours, 2))),
            escape(str(min(due_dates)) if due_dates else "-"),
            escape(users),
            self._render_row_actions("project", project_record.id),
        ]
        task_rows = "".join(self._render_task_month_task_row(task) for task in sorted(
            tasks, key=lambda rec: (rec.date_deadline or date.today(), rec.name or "", rec.id)
        ))
        return (
            "<tr><td colspan='13' style='padding:0;'>"
            "<details style='margin:0;' class='o_erp_month_project_fold'>"
            "<summary style='list-style:none;cursor:pointer;background:#eef2f6;padding:8px 10px;border-bottom:1px solid #d7dce2;'>"
            "<span style='display:inline-block;width:18px;font-weight:700;'>▸</span>"
            "<span style='display:grid;grid-template-columns:2.2fr 2fr 1.8fr 2fr 1.2fr 1.2fr 1.2fr 1.2fr 1.1fr 1.1fr 1.3fr 1.5fr 0.9fr;gap:0;align-items:center;font-weight:700;'>%s</span>"
            "</summary>"
            "<table class='table table-sm table-bordered mb-0'>"
            "<tbody>%s</tbody>"
            "</table>"
            "</details>"
            "</td></tr>"
        ) % (
            "".join("<span style='padding:0 8px;'>%s</span>" % cell for cell in summary_cells),
            task_rows,
        )

    def _render_task_month_task_row(self, task):
        actual_hours = getattr(task, "effective_hours", 0.0) or 0.0
        return (
            "<tr class='o_erp_month_task_row'>"
            "<td style='padding-left:24px;'>%s</td>"
            "<td>%s</td>"
            "<td>%s</td>"
            "<td>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td>%s</td>"
            "<td>%s</td>"
            "<td class='o_erp_actions_cell'>%s</td>"
            "</tr>"
        ) % (
            escape(task.name or "-"),
            escape(task.project_id.display_name or "-"),
            escape(task.service_contract_id.display_name or "-"),
            escape(task.contract_scope_id.display_name or "-"),
            escape(str(round(task.service_amount or 0.0, 2))),
            escape(str(round(task.service_yearly_amount or 0.0, 2))),
            escape(str(round(self._get_task_paid_amount(task, task.service_amount or 0.0), 2))),
            escape(str(round(task.service_amount_due or 0.0, 2))),
            escape(str(round(task.planned_hours or 0.0, 2))),
            escape(str(round(actual_hours, 2))),
            escape(str(task.date_deadline or "-")),
            escape(task.user_id.display_name or "-"),
            self._render_row_actions("task", task.id),
        )

    def _get_task_breakdown_rows(self, months):
        open_tasks = self._get_linked_tasks().filtered(lambda task: task.date_deadline and not task.stage_id.fold)
        bucketed_rows = []
        current_month_label = months[0]["label"] if months else ""
        ordered_keys = ["older"] + [month["key"] for month in months]
        for key in ordered_keys:
            month_tasks = []
            for task in open_tasks:
                if self._bucket_key(task.date_deadline, months) == key:
                    month_tasks.append(task)
            if not month_tasks:
                continue
            if key == "older":
                month_label = "Prior to %s" % current_month_label
            else:
                month = next((month for month in months if month["key"] == key), False)
                month_label = "%s Month" % month["label"].title() if month else key
            for task in sorted(month_tasks, key=lambda rec: (rec.date_deadline or date.today(), rec.project_id.name or "", rec.name or "")):
                actual_hours = getattr(task, "effective_hours", 0.0) or 0.0
                bucketed_rows.append([
                    month_label,
                    task.name or "",
                    task.project_id.display_name or "",
                    task.service_contract_id.display_name or "",
                    task.contract_scope_id.display_name or "",
                    task.service_amount or 0.0,
                    task.service_yearly_amount or 0.0,
                    self._get_task_paid_amount(task, task.service_amount or 0.0),
                    task.service_amount_due or 0.0,
                    task.planned_hours or 0.0,
                    actual_hours,
                    str(task.date_deadline or ""),
                    task.user_id.display_name or "",
                ])
        return bucketed_rows

    def action_export_excel(self):
        self.ensure_one()
        output = io.StringIO()
        writer = csv.writer(output)
        if self.section in ("project", "task"):
            data = self._get_project_status_report_data()
            project = data["project"]
            if project:
                writer.writerow(["Project Status Customer Report"])
                writer.writerow(["Project", project.display_name or ""])
                writer.writerow(["Customer", project.partner_id.display_name or ""])
                writer.writerow([])
                writer.writerow(["Status Group", "Sr.", "Task", "Status", "Cont. Amount", "Paid Amount", "Due Amount", "Planned Hrs", "Actual Hrs", "Due Date", "Assigned User"])
                serial = 0
                for status in data["statuses"]:
                    for task in status["tasks"]:
                        serial += 1
                        writer.writerow([
                            status["name"],
                            serial,
                            task.name or "",
                            self._get_task_status_label(task),
                            self._format_number(getattr(task, "amount", 0.0) or task.service_amount or 0.0),
                            self._format_number(self._get_task_paid_amount(task, getattr(task, "amount", 0.0) or task.service_amount or 0.0)),
                            self._format_number(task.service_amount_due or getattr(task, "amount_due", 0.0) or 0.0),
                            self._format_number(task.planned_hours or 0.0),
                            self._format_number(getattr(task, "actual_service_hours", 0.0) or getattr(task, "effective_hours", 0.0) or 0.0),
                            self._format_short_date(task.next_service_due or task.date_deadline),
                            task.user_id.display_name or "",
                        ])
                    for item in status.get("activities", []):
                        activity = item["activity"]
                        task = item["task"]
                        serial += 1
                        writer.writerow([
                            status["name"],
                            serial,
                            "Activity: %s" % (activity.summary or activity.display_name or activity.activity_type_id.display_name or ""),
                            item["status"],
                            self._format_number(getattr(activity, "amount", 0.0) or 0.0),
                            self._format_number(getattr(activity, "amount_paid", 0.0) or 0.0),
                            self._format_number(self._get_activity_due_amount(activity)),
                            self._format_number(getattr(activity, "initial_planned_hour", 0.0) or 0.0),
                            self._format_number(getattr(activity, "actual_timesheet_hours", 0.0) or 0.0),
                            self._format_short_date(activity.date_deadline),
                            activity.user_id.display_name or (task.user_id.display_name if task else ""),
                        ])
                writer.writerow([])
            filename = "project_status_plan.csv"
        if self.section == "task":
            writer.writerow([
                "Month Bucket",
                "Task",
                "Project",
                "Project Center",
                "Scope",
                "Cont. Amount",
                "Yearly Amount",
                "Paid Amount",
                "Due Amount",
                "Planned Hrs",
                "Actual Hrs",
                "Due Date",
                "Assigned User",
            ])
            for row in self._get_task_breakdown_rows(self._get_month_buckets()):
                writer.writerow(row)
            filename = "task_overdues_plan.csv"
        elif self.section != "project":
            writer.writerow(["Section", self.section or ""])
            writer.writerow(["Month Anchor", self.month_anchor or ""])
            writer.writerow(["Use Task Overdues section for detailed month-wise export."])
            filename = "planning_export.csv"
        attachment = self.env["ir.attachment"].create({
            "name": filename,
            "type": "binary",
            "datas": base64.b64encode(output.getvalue().encode("utf-8")),
            "res_model": self._name,
            "res_id": self.id,
            "mimetype": "text/csv",
        })
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % attachment.id,
            "target": "self",
        }

    def _bucket_key(self, due_date, months):
        if not due_date:
            return False
        if due_date < months[0]["start"]:
            return "older"
        for month in months:
            if month["start"] <= due_date <= month["end"]:
                return month["key"]
        return False

    def _get_linked_projects(self):
        domain = [("active", "=", True)] + self._section_base_domain()
        if self.project_filter_id:
            domain.append(("id", "=", self.project_filter_id.id))
        if self.customer_id:
            domain.append(("partner_id", "child_of", self.customer_id.id))
        return self.env["project.project"].search(domain)

    def _get_linked_tasks(self):
        project_ids = self._get_linked_projects().ids
        domain = [("project_id", "in", project_ids)]
        if self.customer_id:
            domain.append(("partner_id", "child_of", self.customer_id.id))
        if self.assigned_user_id:
            domain.append(("user_id", "=", self.assigned_user_id.id))
        if self.scope_filter_id and "scope_id" in self.env["project.task"]._fields:
            domain.append(("scope_id", "=", self.scope_filter_id.id))
        if self.period_filter and self.period_filter != "all" and "period" in self.env["project.task"]._fields:
            domain.append(("period", "=", self.period_filter))
        return self.env["project.task"].search(domain)

    def _get_activity_task(self, activity):
        if "task_id" in activity._fields and activity.task_id:
            return activity.task_id
        if activity.res_model == "project.task" and activity.res_id:
            task = self.env["project.task"].browse(activity.res_id)
            return task if task.exists() else self.env["project.task"]
        return self.env["project.task"]

    def _get_linked_activities(self):
        activity_model = self.env["mail.activity"].with_context(active_test=False).sudo()
        tasks = self._get_linked_tasks()
        task_ids = set(tasks.ids)
        activities = activity_model.search([
            ("date_deadline", "!=", False),
            "|",
            "&", ("res_model", "=", "project.task"), ("res_id", "in", list(task_ids)),
            ("task_id", "in", list(task_ids)) if "task_id" in activity_model._fields else ("id", "=", 0),
        ])
        return activities.filtered(lambda act: (
            (act.res_model == "project.task" and act.res_id in task_ids)
            or ("task_id" in act._fields and act.task_id and act.task_id.id in task_ids)
        ))

    def _render_contract_section(self, months):
        contracts = self.env["erp.service.contract"].search(self._section_base_domain() + [
            ("contract_status", "not in", ("done", "cancelled", "inactive")),
            ("next_invoice_due", "!=", False),
        ])
        if self.customer_id:
            contracts = contracts.filtered(lambda contract: contract.customer_id.commercial_partner_id == self.customer_id.commercial_partner_id)
        if self.assigned_user_id:
            contracts = contracts.filtered(lambda contract: contract.assigned_user_id == self.assigned_user_id)
        row_data = {
            "count": defaultdict(int),
            "amount": defaultdict(float),
        }
        for contract in contracts:
            key = self._bucket_key(contract.next_invoice_due, months)
            if not key:
                continue
            row_data["count"][key] += 1
            row_data["amount"][key] += contract.invoice_value or 0.0
        return self._render_section_table(
            "Contract Overdues / Plan",
            months,
            [("count", "Contracts"), ("amount", "Due Amount")],
            row_data,
            "Older than 1 Month",
        )

    def _render_project_section(self, months):
        project_months = months[1:] if len(months) > 1 else months
        row_data = {
            "projects": defaultdict(int),
            "tasks": defaultdict(int),
            "activities": defaultdict(int),
        }
        bucketed_projects = self._get_project_activity_buckets(project_months)
        link_map = {"projects": {}, "tasks": {}, "activities": {}}
        cell_html_map = {"projects": {}, "tasks": {}, "activities": {}}
        for key, day_map in bucketed_projects.items():
            counts = self._get_bucket_counts(day_map)
            for row_key, count_key in (("projects", "projects"), ("tasks", "tasks"), ("activities", "activities")):
                row_data[row_key][key] = counts[count_key]
                link_map[row_key][key] = "#erp_month_drill_%s" % key.replace("-", "_")
                cell_html_map[row_key][key] = self._render_project_plan_month_cell(key, counts[count_key])
        visible_months = [month for month in project_months if row_data["activities"].get(month["key"], 0)]
        summary_html = self._render_section_table(
            "Project Overdues / Plan",
            visible_months,
            [("projects", "Projects"), ("tasks", "Tasks"), ("activities", "Activities")],
            row_data,
            "Prior to %s" % (project_months[0]["label"] if project_months else ""),
            link_map=link_map,
            cell_html_map=cell_html_map,
            intro_text="Current month and future months with activities are shown. Earlier backlog is grouped before the current month.",
        )
        summary_html += self._render_active_projects_by_category()
        activity_html = self._render_activity_today_tomorrow_status()
        project_status_html = self._render_project_status_report()
        month_drill_html = self._render_project_summary_drilldown(project_months, bucketed_projects)
        detail_html = self._render_project_detail_tables(project_months, bucketed_projects)
        task_table_data = self._get_task_data_table()
        task_data_table_html = self._render_task_data_table_tab(task_table_data)
        activity_data_table_html = self._render_activity_data_table_tab(task_table_data)
        project_data_table_html = self._render_project_data_table_tab(task_table_data)
        vat_filing_table_html = self._render_vat_filing_table_tab()
        erp_amc_table_html = self._render_erp_amc_table_tab()
        one_time_services_html = self._render_one_time_services_tab()
        return self._render_project_dashboard_pages(
            project_months,
            bucketed_projects,
            activity_html,
            project_status_html,
            summary_html,
            month_drill_html,
            detail_html,
            task_data_table_html,
            activity_data_table_html,
            project_data_table_html,
            vat_filing_table_html,
            erp_amc_table_html,
            one_time_services_html,
        )

    def _get_bucket_counts(self, day_map):
        project_ids = set()
        task_ids = set()
        activity_count = 0
        for project_map in day_map.values():
            project_ids.update(project_map.keys())
            for task_map in project_map.values():
                task_ids.update(task_map.keys())
                activity_count += sum(len(activities) for activities in task_map.values())
        return {
            "projects": len(project_ids),
            "tasks": len(task_ids),
            "activities": activity_count,
        }

    def _render_project_dashboard_pages(self, months, bucketed_projects, activity_html, project_status_html, summary_html, month_drill_html, detail_html, task_data_table_html, activity_data_table_html, project_data_table_html, vat_filing_table_html, erp_amc_table_html, one_time_services_html):
        all_counts = self._get_bucket_counts({day: project_map for day_map in bucketed_projects.values() for day, project_map in day_map.items()})
        activity_days = self._get_activity_today_tomorrow_status_data()
        today_count = next((day["count"] for day in activity_days if day.get("key") == "today"), 0)
        tomorrow_count = next((day["count"] for day in activity_days if day.get("key") == "tomorrow"), 0)
        week_count = next((day["count"] for day in activity_days if day.get("key") == "week"), 0)
        project_data = self._get_project_status_report_data()
        project_totals = project_data.get("totals") or {}
        cards = [
            ("Projects", all_counts["projects"], "Open project buckets"),
            ("Tasks", all_counts["tasks"], "Tasks from activity due dates"),
            ("Activities", all_counts["activities"], "Pending planned activities"),
            ("Due Amount", self._format_number(project_totals.get("due_amount", 0.0)), "Selected customer report"),
            ("Today", today_count, "Activities due today"),
            ("Tomorrow", tomorrow_count, "Activities due tomorrow"),
            ("This Week", week_count, "Activities due this week"),
        ]
        nav_items = [
            ("erp_tab_project_data", "erp_page_project_data", "Project Data Table"),
            ("erp_tab_task_data", "erp_page_task_data", "Task Data Table"),
            ("erp_tab_activity_data", "erp_page_activity_data", "Activity Data Table"),
            ("erp_tab_vat_filing", "erp_page_vat_filing", "VAT Filing"),
            ("erp_tab_erp_amc", "erp_page_erp_amc", "ERP AMC"),
            ("erp_tab_one_time", "erp_page_one_time", "One-Time Services"),
            ("erp_tab_customer", "erp_page_customer", "Project Status Customer Report"),
            ("erp_tab_project_plan", "erp_page_project_plan", "Project Overdues / Plan"),
            ("erp_tab_month_drill", "erp_page_month_drill", "Month Summary Drill Down"),
            ("erp_tab_detail", "erp_page_detail", "Monthly / Daily Details"),
        ]
        tab_inputs = "".join(
            "<input type='radio' class='o_erp_tab_input' name='o_erp_report_tab' id='%s'%s/>" % (
                escape(tab_id, quote=True),
                " checked='checked'" if index == 0 else "",
            )
            for index, (tab_id, _panel_id, _label) in enumerate(nav_items)
        )
        nav_html = "".join(
            "<label for='%s'>%s</label>" % (escape(tab_id, quote=True), escape(label))
            for tab_id, _panel_id, label in nav_items
        )
        panels_html = """
            <div class="o_erp_tab_panels">
                %s
                %s
                %s
                %s
                %s
                %s
                %s
                %s
                %s
                %s
            </div>
        """ % (
            self._render_report_page("erp_page_project_data", "Project Data Table", "Project rows are grouped by scope and show project-side totals.", project_data_table_html),
            self._render_report_page("erp_page_task_data", "Task Data Table", "Task rows are grouped by scope and show task-side amounts and dates.", task_data_table_html),
            self._render_report_page("erp_page_activity_data", "Activity Data Table", "Activity rows are grouped by scope and show activity-side amounts and dates.", activity_data_table_html),
            self._render_report_page("erp_page_vat_filing", "VAT Filing", "VAT Filing tasks grouped by frequency with subtotals and grand total.", vat_filing_table_html),
            self._render_report_page("erp_page_erp_amc", "ERP AMC", "ERP AMC tasks bucketed by next billing month for the coming 12 months plus a future bucket.", erp_amc_table_html),
            self._render_report_page("erp_page_one_time", "One-Time Services", "One-time service tasks grouped by current status using the same filtered task data set.", one_time_services_html),
            self._render_report_page("erp_page_customer", "Project Status Customer Report", self._render_project_status_page_tools(), project_status_html),
            self._render_report_page("erp_page_project_plan", "Project Overdues / Plan", self._render_overview_page_tools(cards, "Click month totals to expand project, task, and activity drilldown.", "erp_tab_project_plan"), summary_html),
            self._render_report_page("erp_page_month_drill", "Month Summary Drill Down", self._render_overview_page_tools(cards, "Month summaries show project, task, and activity counts.", "erp_tab_month_drill"), month_drill_html),
            self._render_report_page("erp_page_detail", "Monthly / Daily Details", self._render_overview_page_tools(cards, "Monthly summary contains daily summary, then projects, tasks, and activities.", "erp_tab_detail"), detail_html),
        )
        return """
            <style>
                .o_erp_dashboard_shell { margin-top:12px; }
                .o_erp_dashboard_cards { display:flex; gap:10px; overflow-x:auto; padding:8px 0 14px; }
                .o_erp_dashboard_card { min-width:142px; border-radius:14px; padding:12px 14px; background:linear-gradient(135deg,#17212b,#263440); color:#dbe7f0; text-decoration:none; box-shadow:0 10px 18px rgba(0,0,0,.18); border:1px solid rgba(255,255,255,.08); cursor:pointer; margin:0; }
                .o_erp_dashboard_card:nth-child(2) { background:linear-gradient(135deg,#1a262d,#284152); }
                .o_erp_dashboard_card:nth-child(3) { background:linear-gradient(135deg,#122a25,#23493f); }
                .o_erp_dashboard_card:nth-child(4) { background:linear-gradient(135deg,#29250d,#514918); }
                .o_erp_dashboard_card:nth-child(5) { background:linear-gradient(135deg,#241a2b,#4d365e); }
                .o_erp_dashboard_card:nth-child(6) { background:linear-gradient(135deg,#112934,#24556b); }
                .o_erp_dashboard_card:nth-child(7) { background:linear-gradient(135deg,#1f2933,#465a69); }
                .o_erp_dashboard_card span { display:block; text-transform:uppercase; letter-spacing:.08em; font-size:10px; color:#a9bac8; }
                .o_erp_dashboard_card strong { display:block; font-size:22px; margin:8px 0 4px; color:#fff; }
                .o_erp_dashboard_card small { color:#b8c7d3; font-size:11px; line-height:1.25; }
                .o_erp_tab_input { display:none; }
                .o_erp_page_nav { display:flex; gap:0; overflow-x:auto; border-bottom:1px solid #3b4650; margin:6px 0 18px; }
                .o_erp_page_nav label { padding:11px 18px; border:1px solid #3b4650; border-bottom:0; color:#dbe7f0; text-decoration:none; background:#151b20; cursor:pointer; margin:0; white-space:nowrap; }
                .o_erp_page_nav label:hover { background:#24313b; color:#fff; }
                .o_erp_report_page { margin:0 0 24px; padding:16px; border:1px solid #38434d; background:#0f1418; border-radius:14px; box-shadow:0 8px 22px rgba(0,0,0,.16); }
                .o_erp_tab_panels .o_erp_report_page { display:none; }
                #erp_tab_customer:checked ~ .o_erp_tab_panels #erp_page_customer,
                #erp_tab_project_plan:checked ~ .o_erp_tab_panels #erp_page_project_plan,
                #erp_tab_month_drill:checked ~ .o_erp_tab_panels #erp_page_month_drill,
                #erp_tab_detail:checked ~ .o_erp_tab_panels #erp_page_detail,
                #erp_tab_task_data:checked ~ .o_erp_tab_panels #erp_page_task_data,
                #erp_tab_activity_data:checked ~ .o_erp_tab_panels #erp_page_activity_data,
                #erp_tab_vat_filing:checked ~ .o_erp_tab_panels #erp_page_vat_filing,
                #erp_tab_erp_amc:checked ~ .o_erp_tab_panels #erp_page_erp_amc,
                #erp_tab_one_time:checked ~ .o_erp_tab_panels #erp_page_one_time,
                #erp_tab_project_data:checked ~ .o_erp_tab_panels #erp_page_project_data { display:block; }
                #erp_tab_customer:checked ~ .o_erp_page_nav label[for='erp_tab_customer'],
                #erp_tab_project_plan:checked ~ .o_erp_page_nav label[for='erp_tab_project_plan'],
                #erp_tab_month_drill:checked ~ .o_erp_page_nav label[for='erp_tab_month_drill'],
                #erp_tab_detail:checked ~ .o_erp_page_nav label[for='erp_tab_detail'],
                #erp_tab_project_data:checked ~ .o_erp_page_nav label[for='erp_tab_project_data'],
                #erp_tab_task_data:checked ~ .o_erp_page_nav label[for='erp_tab_task_data'],
                #erp_tab_vat_filing:checked ~ .o_erp_page_nav label[for='erp_tab_vat_filing'],
                #erp_tab_erp_amc:checked ~ .o_erp_page_nav label[for='erp_tab_erp_amc'],
                #erp_tab_one_time:checked ~ .o_erp_page_nav label[for='erp_tab_one_time'],
                #erp_tab_activity_data:checked ~ .o_erp_page_nav label[for='erp_tab_activity_data'] { background:#263744; color:#fff; font-weight:700; }
                .o_erp_report_page h3 { margin:0 0 10px; color:#dbe7f0; font-size:18px; }
                .o_erp_report_tools { margin:0 0 12px; color:#9fb0bf; }
                .o_erp_report_tools strong { color:#dbe7f0; }
                .o_erp_page_filter_bar { display:flex; flex-wrap:wrap; gap:8px 14px; align-items:center; margin:0 0 12px; padding:10px 12px; border:1px solid #344552; background:#121a21; color:#aebdca; }
                .o_erp_page_filter_bar span { display:inline-flex; gap:5px; white-space:nowrap; }
                .o_erp_page_filter_bar strong { color:#dbe7f0; }
                .o_erp_page_action_link { display:inline-flex; align-items:center; min-height:26px; padding:4px 10px; border:1px solid #00a09d; color:#00d2ce; text-decoration:none; background:#0b272b; font-weight:600; }
                .o_erp_page_action_link:hover { color:#fff; background:#008784; text-decoration:none; }
                .o_erp_page_note { flex-basis:100%%; color:#8fa1b0; font-size:12px; }
                .o_erp_row_actions { position:relative; display:inline-block; min-width:88px; z-index:60; isolation:isolate; }
                .o_erp_row_actions summary { list-style:none; cursor:pointer; padding:4px 10px; border:1px solid #385266; background:#0f1a22; color:#dbe7f0; min-width:58px; text-align:center; border-radius:4px; font-weight:700; }
                .o_erp_row_actions summary::-webkit-details-marker { display:none; }
                .o_erp_row_actions[open] summary { background:#d7f3ff; color:#0c2230; border-color:#39a8d6; box-shadow:0 0 0 2px rgba(57,168,214,.18); }
                .o_erp_row_actions div { position:absolute; right:0; top:calc(100%% + 4px); z-index:120; min-width:120px; border:1px solid #39a8d6; background:#062433 !important; opacity:1 !important; box-shadow:0 10px 24px rgba(0,0,0,.34); border-radius:6px; overflow:hidden; isolation:isolate; contain:paint; }
                .o_erp_row_actions a { display:block; padding:7px 10px; color:#effaff; text-decoration:none; white-space:nowrap; border-top:1px solid rgba(215,243,255,.12); }
                .o_erp_row_actions a:first-child { border-top:0; }
                .o_erp_row_actions a:hover { background:#1183b5; color:#fff; }
                .o_erp_cancelled_row td, .o_erp_cancelled_row span { text-decoration:line-through; color:#8e9ba6 !important; }
                .o_erp_actions_cell { width:82px; text-align:right; }
                .o_erp_report_page .o_form_label { color:#dbe7f0; }
                .o_erp_report_page table { background:#101820; color:#dbe7f0; }
                .o_erp_report_page th { background:#202932; color:#cbd6df; }
                .o_erp_report_page td { border-color:#33404b !important; }
                .o_erp_month_table tbody td,
                .o_erp_month_table tbody td a,
                .o_erp_active_project_table tbody td,
                .o_erp_active_project_table tbody td a { color:#d7e2eb; }
                .o_erp_section_summary_table .o_erp_section_metric_cell { width:120px; text-align:left; }
                .o_erp_section_summary_table .o_erp_section_month_cell { width:88px; max-width:88px; text-align:right; overflow:hidden; text-overflow:ellipsis; }
                .o_erp_month_count_link { display:block; text-align:right; color:#00a09d; font-weight:600; text-decoration:none; }
                .o_erp_month_count_link:hover { color:#36d3cf; text-decoration:underline; }
                .o_erp_inline_tools { display:flex; gap:8px; flex-wrap:wrap; margin:14px 0 8px; align-items:center; }
                .o_erp_inline_tools button { border:1px solid #00a09d; background:#0b272b; color:#00d2ce; padding:4px 10px; font-weight:600; display:inline-flex; align-items:center; justify-content:center; min-height:30px; }
                .o_erp_inline_tools button:hover { background:#008784; color:#fff; }
                .o_erp_active_projects_panel { margin-top:18px; }
                .o_erp_active_project_group { margin:0 0 8px; border:1px solid #344552; background:#121a21; }
                .o_erp_active_project_group > summary { cursor:pointer; padding:8px 10px; color:#dbe7f0; background:#1b2730; }
                .o_erp_active_project_group > summary span { color:#9fb0bf; margin-left:8px; }
                .o_erp_active_project_table_wrap { overflow-x:auto; }
                .o_erp_active_project_table { table-layout:fixed; min-width:980px; width:100%%; white-space:normal; }
                .o_erp_active_project_table th, .o_erp_active_project_table td { padding:4px 6px !important; line-height:1.25; white-space:normal; overflow:hidden; text-overflow:ellipsis; overflow-wrap:anywhere; word-break:break-word; }
                .o_erp_active_project_table th:nth-child(4), .o_erp_active_project_table td:nth-child(4) { width:56px; }
                .o_erp_active_project_table th:nth-child(5), .o_erp_active_project_table td:nth-child(5) { width:78px; }
                .o_erp_active_project_table th:nth-child(7), .o_erp_active_project_table td:nth-child(7) { width:82px; }
                .o_erp_unwrapped .o_erp_active_project_table { white-space:nowrap; }
                .o_erp_unwrapped .o_erp_active_project_table th,
                .o_erp_unwrapped .o_erp_active_project_table td,
                .o_erp_unwrapped .o_erp_active_project_table td a,
                .o_erp_unwrapped .o_erp_active_project_table td span,
                .o_erp_unwrapped .o_erp_active_project_table td strong,
                .o_erp_unwrapped .o_erp_active_project_table td div { white-space:nowrap !important; overflow:hidden; text-overflow:ellipsis; overflow-wrap:normal !important; word-break:normal !important; }
                .o_erp_task_scope_table_wrap { overflow-x:auto; overflow-y:visible; margin-bottom:18px; width:100%%; }
                .o_erp_task_scope_caption { display:flex; flex-wrap:wrap; gap:10px 14px; align-items:center; margin:0 0 8px; padding:12px 14px; border-radius:10px 10px 0 0; color:#fff; font-weight:800; text-transform:uppercase; letter-spacing:.04em; font-size:15px; }
                .o_erp_task_scope_caption strong { font-size:18px; font-weight:900; color:#fff; }
                .o_erp_task_scope_caption.scope-even { background:#2f5d7e; }
                .o_erp_task_scope_caption.scope-odd { background:#5b4a7d; }
                .o_erp_task_group_block { margin-bottom:18px; }
                .o_erp_task_scope_subtotal td { background:#35506a !important; color:#ffffff !important; font-weight:900; border-top:2px solid #7fc4ff !important; }
                .o_erp_task_project_summary { cursor:pointer; }
                .o_erp_task_project_summary td { background:#16212a !important; color:#e7f1f8; font-weight:700; white-space:normal !important; overflow-wrap:anywhere; word-break:break-word; }
                .o_erp_task_project_summary .o_erp_toggle_icon { display:inline-block; width:14px; text-align:center; margin-right:6px; color:#9fd4d2; }
                .o_erp_task_project_block .o_erp_task_data_row { display:none; }
                .o_erp_task_project_block.is-open .o_erp_task_data_row { display:table-row; }
                .o_erp_task_project_block .o_erp_task_activity_row { display:none; }
                .o_erp_task_flat_mode .o_erp_task_project_summary { display:none; }
                .o_erp_task_flat_mode .o_erp_task_project_block .o_erp_task_data_row { display:table-row; }
                .o_erp_task_activity_mode .o_erp_task_project_summary { display:none; }
                .o_erp_task_activity_mode .o_erp_task_project_block .o_erp_task_data_row { display:none !important; }
                .o_erp_task_activity_mode .o_erp_task_project_block .o_erp_task_activity_row { display:table-row; }
                .o_erp_task_edit_only { display:none; }
                .o_erp_task_page_editing .o_erp_task_edit_only { display:block; }
                .o_erp_task_page_editing .o_erp_task_edit_only.o_erp_inline_button { display:inline-flex; }
                .o_erp_task_view_only { display:block; }
                .o_erp_task_page_editing .o_erp_task_view_only { display:none; }
                .o_erp_task_local_edit { border:1px solid #11c5bf !important; background:#0f8f8b !important; color:#fff !important; font-weight:800; min-width:120px; justify-content:center; display:inline-flex !important; visibility:visible !important; opacity:1 !important; }
                .o_erp_task_local_edit:hover { background:#0bb0aa !important; }
                .o_erp_task_state_buttons { display:flex; gap:4px; flex-wrap:wrap; }
                .o_erp_task_state_button { border:1px solid #415363; background:#18242d; color:#dbe7f0; padding:2px 8px; font-size:11px; font-weight:700; cursor:pointer; }
                .o_erp_task_state_button.is-active { background:#0f8f8b; border-color:#11c5bf; color:#fff; }
                .o_erp_row_actions { position:relative; display:inline-block; min-width:88px; }
                .o_erp_row_actions summary { list-style:none; cursor:pointer; padding:4px 10px; border:1px solid #385266; background:#0f1a22; color:#dbe7f0; border-radius:4px; font-weight:700; text-align:center; }
                .o_erp_row_actions summary::-webkit-details-marker { display:none; }
                .o_erp_row_actions[open] summary { background:#d7f3ff; color:#0c2230; border-color:#39a8d6; box-shadow:0 0 0 2px rgba(57,168,214,.18); }
                .o_erp_row_actions div { position:absolute; right:0; top:calc(100%% + 4px); z-index:120; min-width:120px; border:1px solid #39a8d6; background:#062433 !important; opacity:1 !important; box-shadow:0 10px 24px rgba(0,0,0,.34); border-radius:6px; overflow:hidden; isolation:isolate; contain:paint; }
                .o_erp_row_actions a { display:block; padding:7px 10px; color:#effaff; text-decoration:none; white-space:nowrap; border-top:1px solid rgba(215,243,255,.12); }
                .o_erp_row_actions a:first-child { border-top:0; }
                .o_erp_row_actions a:hover { background:#1183b5; color:#fff; }
                .o_erp_task_scope_table { width:100%%; min-width:0; table-layout:fixed; border-collapse:separate; border-spacing:0; }
                .o_erp_task_scope_table th, .o_erp_task_scope_table td { padding:3px 4px !important; line-height:1.2; vertical-align:top; }
                .o_erp_task_scope_table td, .o_erp_task_scope_table td a { color:#d7e2eb; }
                .o_erp_task_scope_table th, .o_erp_task_scope_table td { white-space:normal; overflow:hidden; text-overflow:ellipsis; overflow-wrap:anywhere; word-break:break-word; }
                .o_erp_task_scope_table td > *, .o_erp_task_scope_table th > * { max-width:100%%; box-sizing:border-box; }
                .o_erp_task_scope_table td a, .o_erp_task_scope_table td span, .o_erp_task_scope_table td strong, .o_erp_task_scope_table td div { white-space:inherit !important; overflow-wrap:inherit; word-break:inherit; }
                .o_erp_task_scope_table th:last-child,
                .o_erp_task_scope_table td:last-child { overflow:visible; position:relative; }
                .o_erp_task_scope_even td { background:#121a21; }
                .o_erp_task_scope_odd td { background:#16212a; }
                .o_erp_inline_select { width:100%%; min-width:0; background:#0f1418; color:#dbe7f0; border:1px solid #415363; padding:2px 4px; }
                .o_erp_unwrapped .o_erp_task_scope_table { table-layout:fixed; width:100%%; min-width:0; }
                .o_erp_unwrapped .o_erp_task_scope_table th,
                .o_erp_unwrapped .o_erp_task_scope_table td,
                .o_erp_unwrapped .o_erp_task_scope_table td a,
                .o_erp_unwrapped .o_erp_task_scope_table td span,
                .o_erp_unwrapped .o_erp_task_scope_table td strong,
                .o_erp_unwrapped .o_erp_task_scope_table td div { white-space:nowrap !important; overflow:hidden; text-overflow:ellipsis; overflow-wrap:normal !important; word-break:normal !important; }
                .o_erp_task_scope_table th:nth-child(1), .o_erp_task_scope_table td:nth-child(1) { width:34px; text-align:center; }
                .o_erp_task_scope_table th:nth-child(2), .o_erp_task_scope_table td:nth-child(2) { width:8%%; }
                .o_erp_task_scope_table th:nth-child(3), .o_erp_task_scope_table td:nth-child(3),
                .o_erp_task_scope_table th:nth-child(10), .o_erp_task_scope_table td:nth-child(10),
                .o_erp_task_scope_table th:nth-child(11), .o_erp_task_scope_table td:nth-child(11) { white-space:normal !important; text-overflow:clip; overflow-wrap:anywhere; word-break:break-word; }
                .o_erp_unwrapped .o_erp_task_scope_table th:nth-child(3), .o_erp_unwrapped .o_erp_task_scope_table td:nth-child(3),
                .o_erp_unwrapped .o_erp_task_scope_table th:nth-child(10), .o_erp_unwrapped .o_erp_task_scope_table td:nth-child(10),
                .o_erp_unwrapped .o_erp_task_scope_table th:nth-child(11), .o_erp_unwrapped .o_erp_task_scope_table td:nth-child(11) { white-space:nowrap !important; text-overflow:ellipsis; overflow-wrap:normal !important; word-break:normal !important; }
                .o_erp_task_scope_table th:nth-child(3), .o_erp_task_scope_table td:nth-child(3) { width:22%%; }
                .o_erp_task_scope_table th:nth-child(4), .o_erp_task_scope_table td:nth-child(4) { width:12%%; }
                .o_erp_task_scope_table th:nth-child(5), .o_erp_task_scope_table td:nth-child(5),
                .o_erp_task_scope_table th:nth-child(7), .o_erp_task_scope_table td:nth-child(7),
                .o_erp_task_scope_table th:nth-child(8), .o_erp_task_scope_table td:nth-child(8),
                .o_erp_task_scope_table th:nth-child(9), .o_erp_task_scope_table td:nth-child(9) { width:7%%; text-align:right; }
                .o_erp_task_scope_table th:nth-child(6), .o_erp_task_scope_table td:nth-child(6) { width:6%%; }
                .o_erp_task_scope_table th:nth-child(10), .o_erp_task_scope_table td:nth-child(10) { width:14%%; }
                .o_erp_task_scope_table th:nth-child(11), .o_erp_task_scope_table td:nth-child(11) { width:11%%; }
                .o_erp_task_scope_table th:nth-child(12), .o_erp_task_scope_table td:nth-child(12) { width:8%%; }
                .o_erp_task_scope_table th:nth-child(13), .o_erp_task_scope_table td:nth-child(13) { width:8%%; }
                .o_erp_task_scope_table th:nth-child(14), .o_erp_task_scope_table td:nth-child(14) { width:8%%; white-space:nowrap; }
                .o_erp_add_line_box { display:flex; gap:8px; align-items:center; flex-wrap:wrap; padding:8px 0; width:100%%; }
            </style>
            <div class="o_erp_dashboard_shell">
                %s
                <div class="o_erp_page_nav">%s</div>
                %s
            </div>
        """ % (
            tab_inputs,
            nav_html,
            panels_html,
        )

    def _render_report_page(self, anchor, title, tools, body):
        return """
            <section id="%s" class="o_erp_report_page">
                <h3>%s</h3>
                <div class="o_erp_report_tools">%s</div>
                %s
            </section>
        """ % (escape(anchor, quote=True), escape(title), tools or "", body or "<p>No data.</p>")

    def _render_page_cards(self, cards, default_target=False):
        return """
            <div class="o_erp_dashboard_cards">%s</div>
        """ % "".join("""
            <label%s class="o_erp_dashboard_card">
                <span>%s</span>
                <strong>%s</strong>
                <small>%s</small>
            </label>
        """ % (
            " for='%s'" % escape(target, quote=True) if target else "",
            escape(title),
            escape(str(value)),
            escape(caption),
        ) for title, value, caption, target in [
            (
                title,
                value,
                caption,
                (item.get("target") if isinstance(item, dict) else default_target)
                if isinstance(item, dict) else default_target
            )
            for item in cards
            for title, value, caption in [(item["title"], item["value"], item["caption"])] if isinstance(item, dict)
        ])

    def _render_overview_page_tools(self, cards, note, target):
        page_cards = [
            {"title": title, "value": value, "caption": caption, "target": target}
            for title, value, caption in cards
        ]
        return """
            %s
            <div class="o_erp_page_filter_bar">
                <span class="o_erp_page_note">%s</span>
            </div>
        """ % (self._render_page_cards(page_cards), escape(note))

    def _render_activity_page_tools(self):
        activity_days = self._get_activity_today_tomorrow_status_data()
        cards = [
            {"title": "Overdue", "value": next((day["count"] for day in activity_days if day.get("key") == "overdue"), 0), "caption": "Open overdue activities", "target": "erp_tab_activity"},
            {"title": "Today", "value": next((day["count"] for day in activity_days if day.get("key") == "today"), 0), "caption": "Activities due today", "target": "erp_tab_activity"},
            {"title": "Tomorrow", "value": next((day["count"] for day in activity_days if day.get("key") == "tomorrow"), 0), "caption": "Activities due tomorrow", "target": "erp_tab_activity"},
            {"title": "This Week", "value": next((day["count"] for day in activity_days if day.get("key") == "week"), 0), "caption": "Activities due this week", "target": "erp_tab_activity"},
        ]
        return """
            %s
            <div class="o_erp_page_filter_bar">
                <span><strong>Company:</strong> %s</span>
                <span><strong>Customer:</strong> %s</span>
                <span><strong>Assigned User:</strong> %s</span>
                <span><strong>Month:</strong> %s</span>
            </div>
        """ % (
            self._render_page_cards(cards),
            escape(self.company_id.display_name or "-"),
            escape(self.customer_id.display_name or "All"),
            escape(self.assigned_user_id.display_name or "All"),
            escape(self._format_short_date(self.month_anchor)),
        )

    def _render_project_status_page_tools(self):
        project = self.project_filter_id or self._get_default_project_filter()
        pdf_url = "/report/pdf/co_erp_tally.erp_service_project_status_report_template/%s" % self.id
        project_data = self._get_project_status_report_data()
        totals = project_data.get("totals") or {}
        cards = [
            {"title": "Tasks", "value": totals.get("count", 0), "caption": "Selected project tasks", "target": "erp_tab_customer"},
            {"title": "Cont. Amount", "value": self._format_number(totals.get("cont_amount", 0.0)), "caption": "Task-side contract amount", "target": "erp_tab_customer"},
            {"title": "Paid", "value": self._format_number(totals.get("paid_amount", 0.0)), "caption": "Task-side paid amount", "target": "erp_tab_customer"},
            {"title": "Due", "value": self._format_number(totals.get("due_amount", 0.0)), "caption": "Task-side due amount", "target": "erp_tab_customer"},
        ]
        return """
            %s
            <div class="o_erp_page_filter_bar">
                <span><strong>Project Filter:</strong> %s</span>
                <span><strong>Print Status:</strong> %s</span>
                <span><strong>Scope Filter:</strong> %s</span>
                <span><strong>Per:</strong> %s</span>
                <span><strong>Customer:</strong> %s</span>
                <a class="o_erp_page_action_link" href="%s" target="_blank">Print Project PDF</a>
                <span class="o_erp_page_note">Note: these settings belong only to Project Status Customer Report. They are kept inside this page instead of the global filter area.</span>
            </div>
        """ % (
            self._render_page_cards(cards),
            escape(project.display_name if project else "No project selected"),
            escape(self._get_print_status_filter_label() or "All"),
            escape(self.scope_filter_id.display_name or "All"),
            escape(dict(self._fields["period_filter"].selection).get(self.period_filter, self.period_filter or "All")),
            escape((project.partner_id.display_name if project and project.partner_id else self.customer_id.display_name) or "All"),
            escape(pdf_url, quote=True),
        )

    def _render_project_plan_month_cell(self, key, count):
        if not count:
            return "0"
        target_id = "erp_month_drill_%s" % key.replace("-", "_")
        return (
            "<a class='o_erp_month_count_link' href='#%s' "
            "onclick=\"var el=document.getElementById('%s');"
            "var tab=document.getElementById('erp_tab_month_drill');"
            "if(tab){tab.checked=true;}"
            "if(el){el.setAttribute('open','open');"
            "setTimeout(function(){el.scrollIntoView({block:'start'});},10);}"
            "return true;\">%s</a>"
        ) % (
            escape(target_id, quote=True),
            escape(target_id, quote=True),
            escape(str(count)),
        )

    def _get_project_category_label(self, project):
        if "activity_category_id" in project._fields and project.activity_category_id:
            return project.activity_category_id.display_name
        if "erp_service_project_category_id" in project._fields and project.erp_service_project_category_id:
            return project.erp_service_project_category_id.display_name
        if project.service_contract_id and "project_category_id" in project.service_contract_id._fields and project.service_contract_id.project_category_id:
            return project.service_contract_id.project_category_id.display_name
        return "Uncategorized"

    def _render_active_projects_by_category(self):
        projects = self._get_linked_projects()
        if not projects:
            return ""
        grouped = defaultdict(lambda: self.env["project.project"])
        for project in projects:
            grouped[self._get_project_category_label(project)] |= project
        sections = []
        for category, category_projects in sorted(grouped.items(), key=lambda item: item[0] or ""):
            rows = []
            for project in category_projects.sorted(lambda rec: (rec.display_name or "", rec.id)):
                open_tasks = project.task_ids.filtered(lambda task: not task.stage_id.fold)
                due_amount = project.service_amount_due or max((project.service_amount or 0.0) - (project.service_amount_paid or 0.0), 0.0)
                rows.append(
                    "<tr><td>%s</td><td>%s</td><td>%s</td>"
                    "<td class='text-right'>%s</td><td class='text-right'>%s</td>"
                    "<td>%s</td><td class='o_erp_actions_cell'>%s</td></tr>"
                    % (
                        self._maybe_edit_link(project.display_name or "-", "project.project", project.id, force=True),
                        escape(project.partner_id.display_name or "-"),
                        escape(self._get_project_status_label(project)),
                        escape(str(len(open_tasks))),
                        escape(self._format_number(due_amount)),
                        escape(project.user_id.display_name or "-"),
                        self._render_row_actions("project", project.id),
                    )
                )
            sections.append(
                "<details class='o_erp_active_project_group'>"
                "<summary><strong>%s</strong> <span>%s project(s)</span></summary>"
                "<div class='o_erp_active_project_table_wrap'>"
                "<table class='table table-sm table-bordered o_main_table o_erp_active_project_table'>"
                "<thead><tr><th>Project</th><th>Customer</th><th>Status</th><th class='text-right'>Tasks</th><th class='text-right'>Due</th><th>Manager</th><th class='o_erp_actions_cell'>Action</th></tr></thead>"
                "<tbody>%s</tbody></table></div></details>"
                % (escape(category), len(category_projects), "".join(rows))
            )
        return """
            <div class="o_erp_active_projects_panel" id="erp_active_projects_panel">
                <div class="o_erp_inline_tools">
                    <button type="button" onclick="var p=document.getElementById('erp_active_projects_panel'); if(p){p.classList.toggle('o_erp_unwrapped');}">Wrap / Unwrap</button>
                    <button type="button" onclick="var p=document.getElementById('erp_active_projects_panel'); if(p){var anyClosed=Array.prototype.some.call(p.querySelectorAll('details'),function(d){return !d.open;}); p.querySelectorAll('details').forEach(function(d){d.open=anyClosed;});}">Fold / Unfold</button>
                </div>
                <div class="o_form_label" style="font-size:18px; margin:10px 0 8px;">All Active Projects</div>
                %s
            </div>
        """ % "".join(sections)

    def _get_project_status_report_data(self):
        self.ensure_one()
        project = self.project_filter_id or self._get_default_project_filter()
        if not project:
            return {"project": False, "statuses": [], "totals": {}}
        tasks = project.task_ids.filtered(lambda task: task.project_id == project)
        if self.scope_filter_id and "scope_id" in tasks._fields:
            tasks = tasks.filtered(lambda task: task.scope_id == self.scope_filter_id)
        if self.period_filter and self.period_filter != "all" and "period" in tasks._fields:
            tasks = tasks.filtered(lambda task: task.period == self.period_filter)
        tasks = tasks.filtered(lambda task: self._task_matches_print_status(task))
        activity_rows = self._get_project_status_activity_rows(project, tasks)
        status_map = defaultdict(list)
        for task in tasks.sorted(lambda rec: (rec.stage_id.sequence if rec.stage_id else 9999, rec.stage_id.name or rec.state or "", rec.name or "")):
            status = self._get_task_status_label(task)
            status_map[status or "No Status"].append(task)
        activity_status_map = defaultdict(list)
        for item in activity_rows:
            task = item.get("task")
            status = self._get_task_status_label(task) if task else "Project Activities"
            activity_status_map[status or "No Status"].append(item)
        statuses = []
        for status in sorted(set(status_map.keys()) | set(activity_status_map.keys()), key=lambda item: item or ""):
            status_tasks = status_map.get(status, self.env["project.task"])
            status_activities = activity_status_map.get(status, [])
            statuses.append({
                "name": status,
                "count": len(status_tasks),
                "activity_count": len(status_activities),
                "tasks": status_tasks,
                "activities": status_activities,
                "cont_amount": sum((getattr(task, "amount", 0.0) or task.service_amount or 0.0) for task in status_tasks),
                "paid_amount": sum(self._get_task_paid_amount(task, getattr(task, "amount", 0.0) or task.service_amount or 0.0) for task in status_tasks),
                "due_amount": sum(task.service_amount_due or getattr(task, "amount_due", 0.0) or 0.0 for task in status_tasks),
                "planned_hours": sum(task.planned_hours or 0.0 for task in status_tasks),
                "actual_hours": sum(getattr(task, "actual_service_hours", 0.0) or getattr(task, "effective_hours", 0.0) or 0.0 for task in status_tasks),
            })
        totals = {
            "count": sum(item["count"] for item in statuses),
            "cont_amount": sum(item["cont_amount"] for item in statuses),
            "paid_amount": sum(item["paid_amount"] for item in statuses),
            "due_amount": sum(item["due_amount"] for item in statuses),
            "planned_hours": sum(item["planned_hours"] for item in statuses),
            "actual_hours": sum(item["actual_hours"] for item in statuses),
        }
        return {"project": project, "statuses": statuses, "totals": totals}

    def _get_task_data_scope(self, task):
        if "scope_id" in task._fields and task.scope_id:
            return task.scope_id
        if "contract_scope_id" in task._fields and task.contract_scope_id:
            return task.contract_scope_id
        return self.env["erp.service.contract.scope"]

    def _get_task_data_scope_name(self, task):
        scope = self._get_task_data_scope(task)
        scope_name = scope.display_name if scope else "No Scope"
        if scope_name and scope_name.strip().lower() == "vat filing" and "frequency_id" in task._fields and task.frequency_id:
            return "%s - %s" % (scope_name, task.frequency_id.display_name)
        return scope_name

    def _get_project_identifier(self, project):
        for field_name in ("project_pid", "project_number", "project_ref", "pid"):
            if field_name in project._fields and project[field_name]:
                value = str(project[field_name])
                return value if value.upper().startswith("PID") else "PID-%s" % value
        return "PID-%s" % project.id

    def _get_task_identifier(self, task):
        for field_name in ("task_seq", "crn_number", "task_number", "task_ref", "sequence_ref", "tid"):
            if field_name in task._fields and task[field_name]:
                value = str(task[field_name])
                return value if value.upper().startswith("TID") else "TID-%s" % value
        for field_name in ("crm_id",):
            if field_name in task._fields and task[field_name]:
                value = task[field_name].display_name
                return value if value.upper().startswith("TID") else "TID-%s" % value
        return "TID-%s" % task.id

    def _get_task_scope_group_label(self, task):
        if "scope_id" in task._fields and task.scope_id:
            return task.scope_id.display_name
        scope = self._get_task_data_scope(task)
        return scope.display_name if scope else "-"

    def _render_scope_group_link(self, label, model_name, record_id):
        if not (model_name and record_id):
            return escape(label or "-")
        return self._maybe_edit_link(label or "-", model_name, record_id, force=True, target="new", new_window=True)

    def _render_scope_add_line(self, model_key, scope_id, options, scope_options):
        select_class = "o_erp_add_line_record"
        scope_select = ""
        if scope_options:
            scope_select = "<select class='o_erp_inline_select o_erp_add_line_scope'>%s</select>" % "".join(
                "<option value='%s'%s>%s</option>" % (
                    option["id"],
                    " selected='selected'" if option["id"] == scope_id else "",
                    escape(option["name"]),
                )
                for option in scope_options
            )
        option_html = "".join(
            "<option value='%s'>%s</option>" % (item["id"], escape(item["name"]))
            for item in options
        )
        return """
            <tr class="o_erp_add_line_row">
                <td colspan="12">
                    <div class="o_erp_task_edit_only o_erp_add_line_box" data-model-key="%s">
                        <strong>Add Line</strong>
                        <select class="o_erp_inline_select %s"><option value="">Select</option>%s</select>
                        %s
                        <button type="button" onclick="window.erpScopeAddLine(this);">Add</button>
                    </div>
                </td>
            </tr>
        """ % (
            escape(model_key, quote=True),
            select_class,
            option_html,
            scope_select,
        )

    def _render_page_add_line(self, model_key, options, scope_options):
        if not options:
            return ""
        option_html = "".join(
            "<option value='%s'>%s</option>" % (item["id"], escape(item["name"]))
            for item in options
        )
        scope_html = "".join(
            "<option value='%s'>%s</option>" % (item["id"], escape(item["name"]))
            for item in scope_options
        )
        return """
            <div class="o_erp_add_line_box" data-model-key="%s">
                <strong>Add Line</strong>
                <select class="o_erp_inline_select o_erp_add_line_record"><option value="">Select</option>%s</select>
                <select class="o_erp_inline_select o_erp_add_line_scope"><option value="">Scope</option>%s</select>
                <button type="button" onclick="window.erpScopeAddLine(this);">Add</button>
            </div>
        """ % (
            escape(model_key, quote=True),
            option_html,
            scope_html,
        )

    def _get_company_planning_tasks(self):
        self.ensure_one()
        domain = []
        if self.company_id:
            domain.append(("company_id", "=", self.company_id.id))
        if self.project_filter_id:
            domain.append(("project_id", "=", self.project_filter_id.id))
        if self.customer_id:
            domain.append(("partner_id", "child_of", self.customer_id.id))
        if self.assigned_user_id:
            domain.append(("user_id", "=", self.assigned_user_id.id))
        if self.scope_filter_id and "scope_id" in self.env["project.task"]._fields:
            domain.append(("scope_id", "=", self.scope_filter_id.id))
        if self.period_filter and self.period_filter != "all" and "period" in self.env["project.task"]._fields:
            domain.append(("period", "=", self.period_filter))
        tasks = self.env["project.task"].with_context(active_test=False).search(domain)
        if "active" in tasks._fields:
            tasks = tasks.filtered("active")
        return tasks

    def _get_task_frequency_label(self, task):
        if "frequency_id" in task._fields and task.frequency_id:
            return task.frequency_id.display_name
        return getattr(task, "period", False) and dict(task._fields["period"].selection).get(task.period, task.period) or "No Freq"

    def _get_task_scope_name(self, task):
        scope = self._get_task_data_scope(task)
        return (scope.display_name or "").strip() if scope else ""

    def _task_matches_scope_name(self, task, scope_name):
        return self._get_task_scope_name(task).lower() == (scope_name or "").strip().lower()

    def _is_recurring_service_task(self, task):
        return self._task_matches_scope_name(task, "ERP AMC") or self._task_matches_scope_name(task, "VAT Filing")

    def _is_one_time_service_task(self, task):
        scope_name = self._get_task_scope_name(task).lower()
        if not scope_name:
            return True
        recurring_scopes = {"erp amc", "vat filing", "ct filing", "bookkeeping", "cfo services"}
        return scope_name not in recurring_scopes

    def _render_bucketed_task_report(self, title, bucket_label, bucket_map, empty_text):
        section_html = []
        grand_cont = grand_paid = grand_due = 0.0
        grand_count = 0
        for bucket_name, tasks in bucket_map.items():
            rows = []
            subtotal_cont = subtotal_paid = subtotal_due = 0.0
            for index, task in enumerate(tasks, start=1):
                cont_amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
                paid_amount = task.service_amount_paid or getattr(task, "amount_paid", 0.0) or 0.0
                due_amount = task.service_amount_due or getattr(task, "amount_due", 0.0) or max(cont_amount - paid_amount, 0.0)
                subtotal_cont += cont_amount
                subtotal_paid += paid_amount
                subtotal_due += due_amount
                rows.append("""
                    <tr class="%s">
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                    </tr>
                """ % (
                    "o_erp_task_scope_even" if index % 2 == 0 else "o_erp_task_scope_odd",
                    escape(self._get_task_identifier(task)),
                    self._maybe_edit_link(task.name or "-", "project.task", task.id, force=True),
                    self._maybe_edit_link(task.project_id.display_name or "-", "project.project", task.project_id.id, force=True) if task.project_id else "-",
                    escape(self._get_task_frequency_label(task)),
                    escape(self._get_task_status_label(task)),
                    escape(self._format_number(cont_amount)),
                    escape(self._format_number(paid_amount)),
                    escape(self._format_number(due_amount)),
                ))
            grand_count += len(tasks)
            grand_cont += subtotal_cont
            grand_paid += subtotal_paid
            grand_due += subtotal_due
            section_html.append("""
                <div class="o_erp_scope_table_block">
                    <div class="o_erp_task_scope_caption %s"><strong>%s</strong> <span>%s: %s</span></div>
                    <div class="o_erp_task_scope_table_wrap">
                        <table class="table table-sm table-bordered o_main_table o_erp_task_scope_table">
                            <thead>
                                <tr>
                                    <th>TID</th>
                                    <th>Task Name</th>
                                    <th>Project Name</th>
                                    <th>Freq</th>
                                    <th>State</th>
                                    <th class="text-right">Cont. Amount</th>
                                    <th class="text-right">Paid Amount</th>
                                    <th class="text-right">Due Amount</th>
                                </tr>
                            </thead>
                            <tbody>
                                %s
                                <tr class="o_erp_task_scope_subtotal">
                                    <td colspan="5"><strong>SUB TOTAL</strong></td>
                                    <td class="text-right"><strong>%s</strong></td>
                                    <td class="text-right"><strong>%s</strong></td>
                                    <td class="text-right"><strong>%s</strong></td>
                                </tr>
                            </tbody>
                        </table>
                    </div>
                </div>
            """ % (
                "scope-even" if grand_count % 2 == 0 else "scope-odd",
                escape(bucket_name),
                escape(bucket_label),
                escape(str(len(tasks))),
                "".join(rows),
                escape(self._format_number(subtotal_cont)),
                escape(self._format_number(subtotal_paid)),
                escape(self._format_number(subtotal_due)),
            ))
        if not section_html:
            return "<p>%s</p>" % escape(empty_text)
        return """
            <div class="o_erp_page_filter_bar">
                <span><strong>%s Buckets:</strong> %s</span>
                <span><strong>Total Tasks:</strong> %s</span>
                <span><strong>Grand Cont. Amount:</strong> %s</span>
                <span><strong>Grand Paid Amount:</strong> %s</span>
                <span><strong>Grand Due Amount:</strong> %s</span>
            </div>
            %s
            <div class="o_erp_task_scope_table_wrap">
                <table class="table table-sm table-bordered o_main_table o_erp_task_scope_table">
                    <tbody>
                        <tr class="o_erp_task_scope_subtotal">
                            <td colspan="5"><strong>ALL TABLE TOTAL</strong></td>
                            <td class="text-right"><strong>%s</strong></td>
                            <td class="text-right"><strong>%s</strong></td>
                            <td class="text-right"><strong>%s</strong></td>
                        </tr>
                    </tbody>
                </table>
            </div>
        """ % (
            escape(title),
            escape(str(len(bucket_map))),
            escape(str(grand_count)),
            escape(self._format_number(grand_cont)),
            escape(self._format_number(grand_paid)),
            escape(self._format_number(grand_due)),
            "".join(section_html),
            escape(self._format_number(grand_cont)),
            escape(self._format_number(grand_paid)),
            escape(self._format_number(grand_due)),
        )

    def _render_vat_filing_table_tab(self):
        tasks = self._get_company_planning_tasks().filtered(
            lambda task: self._task_matches_scope_name(task, "VAT Filing")
        )
        bucket_map = OrderedDict()
        for task in tasks.sorted(lambda rec: (self._get_task_frequency_label(rec) or "", rec.project_id.display_name or "", rec.name or "")):
            bucket_map.setdefault(self._get_task_frequency_label(task), self.env["project.task"])
            bucket_map[self._get_task_frequency_label(task)] |= task
        cards = [
            {"title": "VAT Filing", "value": len(tasks), "caption": "Tasks under VAT Filing scope", "target": "erp_tab_vat_filing"},
            {"title": "Freq Buckets", "value": len(bucket_map), "caption": "Tables split by frequency", "target": "erp_tab_vat_filing"},
        ]
        return """
            %s
            %s
        """ % (
            self._render_page_cards(cards),
            self._render_bucketed_task_report("VAT Filing", "Frequency Tables", bucket_map, "No VAT Filing tasks found."),
        )

    def _render_erp_amc_table_tab(self):
        tasks = self._get_company_planning_tasks().filtered(
            lambda task: self._task_matches_scope_name(task, "ERP AMC")
            and bool(getattr(task, "next_billing_date", False))
        )
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        month_limit = month_start + relativedelta(months=12)
        bucket_map = OrderedDict()
        future_bucket = self.env["project.task"]
        for task in tasks.sorted(lambda rec: (rec.next_billing_date or today, rec.project_id.display_name or "", rec.name or "")):
            bill_date = task.next_billing_date
            if not bill_date:
                continue
            if isinstance(bill_date, str):
                bill_date = fields.Date.from_string(bill_date)
            bucket_date = bill_date.replace(day=1)
            if bucket_date < month_start:
                continue
            if bucket_date >= month_limit:
                future_bucket |= task
                continue
            bucket_name = bucket_date.strftime("%B %Y")
            bucket_map.setdefault(bucket_name, self.env["project.task"])
            bucket_map[bucket_name] |= task
        if future_bucket:
            future_label = "After %s / Future Years" % ((month_limit - relativedelta(days=1)).strftime("%B %Y"))
            bucket_map[future_label] = future_bucket
        cards = [
            {"title": "ERP AMC", "value": len(tasks), "caption": "AMC tasks with next billing date", "target": "erp_tab_erp_amc"},
            {"title": "Months", "value": len(bucket_map), "caption": "Billing month buckets in next 12 months", "target": "erp_tab_erp_amc"},
        ]
        return """
            %s
            %s
        """ % (
            self._render_page_cards(cards),
            self._render_bucketed_task_report("ERP AMC", "Month Buckets", bucket_map, "No ERP AMC tasks found in the next 12 months."),
        )

    def _render_one_time_services_tab(self):
        tasks = self._get_company_planning_tasks().filtered(lambda task: self._is_one_time_service_task(task))
        bucket_map = OrderedDict()
        for task in tasks.sorted(lambda rec: (self._get_task_status_label(rec) or "", rec.date_deadline or date.today(), rec.name or "")):
            bucket_name = self._get_task_status_label(task) or "No Status"
            bucket_map.setdefault(bucket_name, self.env["project.task"])
            bucket_map[bucket_name] |= task
        overdue_count = len(tasks.filtered(lambda task: bool(task.date_deadline) and task.date_deadline < fields.Date.context_today(self) and not getattr(task.stage_id, "fold", False)))
        cards = [
            {"title": "One-Time Services", "value": len(tasks), "caption": "Non-recurring service tasks", "target": "erp_tab_one_time"},
            {"title": "In Progress", "value": len(tasks.filtered(lambda task: self._get_task_status_key(task) == "in_progress")), "caption": "Tasks currently being worked", "target": "erp_tab_one_time"},
            {"title": "Done", "value": len(tasks.filtered(lambda task: self._get_task_status_key(task) == "done")), "caption": "Completed one-time tasks", "target": "erp_tab_one_time"},
            {"title": "Overdue", "value": overdue_count, "caption": "Past-due one-time tasks", "target": "erp_tab_one_time"},
        ]
        return """
            %s
            %s
        """ % (
            self._render_page_cards(cards),
            self._render_bucketed_task_report("One-Time Services", "Status Buckets", bucket_map, "No one-time service tasks found for the selected filters."),
        )

    def _get_task_data_table(self):
        self.ensure_one()
        domain = []
        if self.company_id:
            domain.append(("company_id", "=", self.company_id.id))
        tasks = self.env["project.task"].with_context(active_test=False).search(domain)
        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        task_ids = tasks.ids
        open_task_ids = set()
        open_activity_map = defaultdict(list)
        if task_ids:
            activity_domain = [
                "|",
                "&", ("res_model", "=", "project.task"), ("res_id", "in", task_ids),
                ("task_id", "in", task_ids) if "task_id" in Activity._fields else ("id", "=", 0),
            ]
            activities = Activity.search(activity_domain)
            closed_states = {"done", "cancel", "cancelled", "closed"}
            for activity in activities:
                activity_state = (getattr(activity, "state", False) or "").lower()
                is_open = not activity_state or activity_state not in closed_states
                if not is_open:
                    continue
                task_id = False
                if "task_id" in activity._fields and activity.task_id:
                    task_id = activity.task_id.id
                elif activity.res_model == "project.task" and activity.res_id:
                    task_id = activity.res_id
                if task_id:
                    open_task_ids.add(task_id)
                    open_activity_map[task_id].append(activity)
        if open_task_ids:
            tasks = tasks.filtered(lambda task: task.id in open_task_ids)
        else:
            tasks = self.env["project.task"]
        scope_map = defaultdict(list)
        for task in tasks.sorted(lambda rec: (
            self._get_task_data_scope_name(rec) or "",
            rec.date_start or date.today(),
            rec.name or "",
            rec.id,
        )):
            scope_map[self._get_task_data_scope_name(task)].append(task)

        scope_tables = []
        stage_options = []
        period_options = []
        scope_group_options = []
        Task = self.env["project.task"]
        if "state" in Task._fields:
            stage_options = self._get_state_options()
        if "period" in Task._fields:
            period_options = [{"id": key, "name": label} for key, label in Task._fields["period"].selection]
        if "scope_id" in Task._fields:
            scope_group_model = self.env[Task._fields["scope_id"].comodel_name].sudo()
            scope_group_options = [{"id": item.id, "name": item.display_name} for item in scope_group_model.search([], order="name")]
        task_add_options = [{"id": task.id, "name": "%s | %s" % (self._get_task_identifier(task), task.name or "-")} for task in tasks.sorted(lambda rec: (rec.name or "", rec.id))]
        project_add_options = []
        seen_project_ids = set()
        for task in tasks.sorted(lambda rec: (rec.project_id.display_name or "", rec.project_id.id if rec.project_id else 0)):
            if not task.project_id or task.project_id.id in seen_project_ids:
                continue
            seen_project_ids.add(task.project_id.id)
            project_add_options.append({"id": task.project_id.id, "name": "%s | %s" % (self._get_project_identifier(task.project_id), task.project_id.display_name or "-")})
        activity_add_options = []
        seen_activity_ids = set()
        for activity_list in open_activity_map.values():
            for activity in activity_list:
                if activity.id in seen_activity_ids:
                    continue
                seen_activity_ids.add(activity.id)
                activity_add_options.append({
                    "id": activity.id,
                    "name": "%s | %s" % (
                        str(getattr(activity, "seq", False) or ("ACT-%s" % activity.id)),
                        activity.summary or activity.display_name or activity.activity_type_id.display_name or "-",
                    ),
                })
        for index, scope_name in enumerate(sorted(scope_map.keys(), key=lambda item: item or "")):
            rows = []
            project_map = defaultdict(list)
            current_scope_id = False
            for serial, task in enumerate(scope_map[scope_name], start=1):
                amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
                paid_amount = self._get_task_paid_amount(task, amount)
                row_cont_amount = getattr(task, "amount", 0.0) or amount
                row_paid_amount = getattr(task, "amount_paid", 0.0) or paid_amount
                current_scope_id = current_scope_id or (task.scope_id.id if "scope_id" in task._fields and task.scope_id else False)
                row = {
                    "serial": serial,
                    "task_record_id": task.id,
                    "task_id": self._get_task_identifier(task),
                    "task_name": task.name or "-",
                    "task_status": self._get_task_status_label(task),
                    "state": task.state if "state" in task._fields else False,
                    "state_key": self._get_task_state_key(task),
                    "cont_amount": row_cont_amount,
                    "period": getattr(task, "period", False) or False,
                    "amount_per_year": getattr(task, "amount_per_year", 0.0) or task.service_yearly_amount or 0.0,
                    "paid_amount": row_paid_amount,
                    "due_amount": getattr(task, "amount_due", 0.0) or task.service_amount_due or max(amount - paid_amount, 0.0),
                    "project_record_id": task.project_id.id or False,
                    "project_identifier": self._get_project_identifier(task.project_id) if task.project_id else "-",
                    "project_name": task.project_id.display_name or "-",
                    "scope_group": self._get_task_scope_group_label(task),
                    "scope_id": task.scope_id.id if "scope_id" in task._fields and task.scope_id else False,
                    "scope_model": task._fields["scope_id"].comodel_name if "scope_id" in task._fields else False,
                    "start_date": task.date_start or False,
                    "has_value": bool(row_cont_amount or row_paid_amount),
                    "activities": [
                        {
                            "record_id": activity.id,
                            "activity_seq": (
                                str(getattr(activity, "seq", False) or "")
                                if str(getattr(activity, "seq", False) or "").upper().startswith("ACT")
                                else "ACT-%s" % (getattr(activity, "seq", False) or activity.id)
                            ),
                            "name": activity.summary or activity.display_name or activity.activity_type_id.display_name or "-",
                            "status": self._get_activity_status_label(activity),
                            "state_key": self._get_activity_state_key(activity),
                            "cont_amount": getattr(activity, "amount", 0.0) or 0.0,
                            "paid_amount": getattr(activity, "amount_paid", 0.0) or 0.0,
                            "due_amount": self._get_activity_due_amount(activity),
                            "project_name": task.project_id.display_name or "-",
                            "scope_group": self._get_task_scope_group_label(task),
                            "has_value": bool((getattr(activity, "amount", 0.0) or 0.0) or (getattr(activity, "amount_paid", 0.0) or 0.0)),
                        }
                        for activity in open_activity_map.get(task.id, [])
                    ],
                }
                rows.append(row)
                project_map[task.project_id.display_name or "No Project"].append(row)
            scope_tables.append({
                "name": scope_name,
                "scope_id": current_scope_id,
                "row_class": "scope-even" if index % 2 == 0 else "scope-odd",
                "rows": rows,
                "projects": [
                    {
                        "project_record_id": project_rows[0].get("project_record_id") if project_rows else False,
                        "project_identifier": project_rows[0].get("project_identifier") if project_rows else "-",
                        "name": project_name,
                        "rows": project_rows,
                        "totals": {
                            "count": len(project_rows),
                            "cont_amount": sum(item["cont_amount"] for item in project_rows),
                            "paid_amount": sum(item["paid_amount"] for item in project_rows),
                            "due_amount": sum(item["due_amount"] for item in project_rows),
                        },
                    }
                    for project_name, project_rows in sorted(project_map.items(), key=lambda item: item[0] or "")
                ],
                "totals": {
                    "count": len(rows),
                    "cont_amount": sum(row["cont_amount"] for row in rows),
                    "paid_amount": sum(row["paid_amount"] for row in rows),
                    "due_amount": sum(row["due_amount"] for row in rows),
                },
            })
        return {
            "project": False,
            "scope_tables": scope_tables,
            "totals": {
                "count": len(tasks),
                "cont_amount": sum(task.service_amount or getattr(task, "amount", 0.0) or 0.0 for task in tasks),
                "paid_amount": sum(self._get_task_paid_amount(task, task.service_amount or getattr(task, "amount", 0.0) or 0.0) for task in tasks),
                "due_amount": sum(task.service_amount_due or getattr(task, "amount_due", 0.0) or 0.0 for task in tasks),
            },
            "stage_options": stage_options,
            "period_options": period_options,
            "scope_group_options": scope_group_options,
            "task_add_options": task_add_options,
            "project_add_options": project_add_options,
            "activity_add_options": activity_add_options,
        }

    def _get_activity_data_table(self, task_data=False):
        data = task_data or self._get_task_data_table()
        scope_tables = []
        total_count = total_cont = total_paid = total_due = 0.0
        for index, scope_table in enumerate(data.get("scope_tables", [])):
            rows = []
            for task_row in scope_table.get("rows", []):
                for activity_index, activity_row in enumerate(task_row.get("activities", []), start=1):
                    rows.append({
                        "serial": len(rows) + 1,
                        "record_id": activity_row.get("record_id"),
                        "activity_id": activity_row.get("activity_seq") or "-",
                        "activity_name": activity_row.get("name") or "-",
                        "activity_status": activity_row.get("status") or "-",
                        "state_key": activity_row.get("state_key") or "todo",
                        "cont_amount": activity_row.get("cont_amount", 0.0) or 0.0,
                        "paid_amount": activity_row.get("paid_amount", 0.0) or 0.0,
                        "due_amount": activity_row.get("due_amount", 0.0) or 0.0,
                        "task_id": task_row.get("task_id") or "-",
                        "task_name": task_row.get("task_name") or "-",
                        "project_name": activity_row.get("project_name") or task_row.get("project_name") or "-",
                        "scope_group": activity_row.get("scope_group") or task_row.get("scope_group") or "-",
                        "scope_id": task_row.get("scope_id"),
                        "scope_model": task_row.get("scope_model"),
                        "has_value": bool(activity_row.get("cont_amount", 0.0) or activity_row.get("paid_amount", 0.0)),
                    })
            scope_tables.append({
                "name": scope_table.get("name"),
                "scope_id": scope_table.get("scope_id"),
                "row_class": "scope-even" if index % 2 == 0 else "scope-odd",
                "rows": rows,
                "totals": {
                    "count": len(rows),
                    "cont_amount": sum(row["cont_amount"] for row in rows),
                    "paid_amount": sum(row["paid_amount"] for row in rows),
                    "due_amount": sum(row["due_amount"] for row in rows),
                },
            })
            total_count += len(rows)
            total_cont += sum(row["cont_amount"] for row in rows)
            total_paid += sum(row["paid_amount"] for row in rows)
            total_due += sum(row["due_amount"] for row in rows)
        return {
            "scope_tables": scope_tables,
            "totals": {
                "count": int(total_count),
                "cont_amount": total_cont,
                "paid_amount": total_paid,
                "due_amount": total_due,
            },
            "stage_options": data.get("stage_options") or [],
            "scope_group_options": data.get("scope_group_options") or [],
            "activity_add_options": data.get("activity_add_options") or [],
        }

    def _get_project_data_table(self, task_data=False):
        data = task_data or self._get_task_data_table()
        scope_tables = []
        total_count = total_cont = total_paid = total_due = 0.0
        for index, scope_table in enumerate(data.get("scope_tables", [])):
            project_map = OrderedDict()
            for task_row in scope_table.get("rows", []):
                project_key = task_row.get("project_record_id") or task_row.get("project_name") or "No Project"
                project_row = project_map.setdefault(project_key, {
                    "serial": len(project_map) + 1,
                    "record_id": task_row.get("project_record_id"),
                    "project_id": task_row.get("project_identifier") or "-",
                    "project_name": task_row.get("project_name") or "-",
                    "project_state": "",
                    "state_key": False,
                    "_state_keys": [],
                    "task_count": 0,
                    "activity_count": 0,
                    "cont_amount": 0.0,
                    "paid_amount": 0.0,
                    "due_amount": 0.0,
                    "scope_group": task_row.get("scope_group") or "-",
                    "active": True,
                    "has_value": False,
                })
                project_row["task_count"] += 1
                project_row["activity_count"] += len(task_row.get("activities", []))
                project_row["task_name"] = task_row.get("task_name") or "-"
                project_row["cont_amount"] += task_row.get("cont_amount", 0.0) or 0.0
                project_row["paid_amount"] += task_row.get("paid_amount", 0.0) or 0.0
                project_row["due_amount"] += task_row.get("due_amount", 0.0) or 0.0
                project_row["has_value"] = bool(project_row["cont_amount"] or project_row["paid_amount"])
                project_row["scope_id"] = task_row.get("scope_id")
                project_row["scope_model"] = task_row.get("scope_model")
                project_row["_state_keys"].append(task_row.get("state_key") or "todo")
                if task_row.get("project_record_id"):
                    project = self.env["project.project"].browse(task_row.get("project_record_id")).exists()
                    if project and "active" in project._fields:
                        project_row["active"] = bool(project.active)
            rows = list(project_map.values())
            for row in rows:
                row["state_key"] = self._get_project_state_key(False, task_rows=[{"state_key": key} for key in row.pop("_state_keys", [])])
                row["project_state"] = self._state_label(row["state_key"], "In Progress")
            scope_tables.append({
                "name": scope_table.get("name"),
                "scope_id": scope_table.get("scope_id"),
                "row_class": "scope-even" if index % 2 == 0 else "scope-odd",
                "rows": rows,
                "totals": {
                    "count": len(rows),
                    "cont_amount": sum(row["cont_amount"] for row in rows),
                    "paid_amount": sum(row["paid_amount"] for row in rows),
                    "due_amount": sum(row["due_amount"] for row in rows),
                },
            })
            total_count += len(rows)
            total_cont += sum(row["cont_amount"] for row in rows)
            total_paid += sum(row["paid_amount"] for row in rows)
            total_due += sum(row["due_amount"] for row in rows)
        return {
            "scope_tables": scope_tables,
            "totals": {
                "count": int(total_count),
                "cont_amount": total_cont,
                "paid_amount": total_paid,
                "due_amount": total_due,
            },
            "stage_options": data.get("stage_options") or [],
            "scope_group_options": data.get("scope_group_options") or [],
            "project_add_options": data.get("project_add_options") or [],
        }

    def _render_scope_value_filter_script(self, value_label):
        return """
            <script>
                window.erpTaskParseAmount = window.erpTaskParseAmount || function(value){
                    value = String(value || '').replace(/,/g, '').trim();
                    var parsed = parseFloat(value);
                    return isNaN(parsed) ? 0 : parsed;
                };
                window.erpScopeUpdateValueButton = window.erpScopeUpdateValueButton || function(page){
                    if (!page) { return; }
                    var btn = page.querySelector('.o_erp_task_value_toggle');
                    if (!btn) { return; }
                    var filter = page.dataset.valueFilter || 'all';
                    var prefix = page.dataset.valueLabel || 'Task';
                    if (filter === 'with') {
                        btn.textContent = prefix + ' Without Value';
                    } else if (filter === 'without') {
                        btn.textContent = 'Show All';
                    } else {
                        btn.textContent = prefix + ' With Value';
                    }
                };
                window.erpScopeCycleValueFilter = window.erpScopeCycleValueFilter || function(page, btn){
                    if (!page) { return; }
                    var filter = page.dataset.valueFilter || 'all';
                    page.dataset.valueFilter = filter === 'all' ? 'with' : (filter === 'with' ? 'without' : 'all');
                    if (window.erpScopeRefreshVisibleRows) { window.erpScopeRefreshVisibleRows(page); }
                    if (btn) { window.erpScopeUpdateValueButton(page); }
                };
                window.erpScopeRowHasValue = window.erpScopeRowHasValue || function(row){
                    if (!row || !row.children || row.children.length < 9) { return false; }
                    var contCell = row.children[4];
                    var paidCell = row.children[7];
                    var contInput = contCell && contCell.querySelector('input');
                    var paidInput = paidCell && paidCell.querySelector('input');
                    var contValue = window.erpTaskParseAmount(contInput ? contInput.value : (contCell ? contCell.textContent : '0'));
                    var paidValue = window.erpTaskParseAmount(paidInput ? paidInput.value : (paidCell ? paidCell.textContent : '0'));
                    var hasValue = !!(contValue || paidValue);
                    row.dataset.hasValue = hasValue ? '1' : '0';
                    return hasValue;
                };
                window.erpScopeRefreshVisibleRows = window.erpScopeRefreshVisibleRows || function(page){
                    if (!page) { return; }
                    var valueFilter = page.dataset.valueFilter || 'all';
                    page.querySelectorAll('.o_erp_value_filter_row').forEach(function(row){
                        var visible = true;
                        var hasValue = window.erpScopeRowHasValue(row);
                        if (valueFilter === 'with') { visible = hasValue; }
                        if (valueFilter === 'without') { visible = !hasValue; }
                        row.style.display = visible ? '' : 'none';
                    });
                    page.querySelectorAll('.o_erp_scope_table_block').forEach(function(block){
                        var hasVisible = Array.prototype.some.call(block.querySelectorAll('.o_erp_value_filter_row'), function(row){
                            return row.style.display !== 'none';
                        });
                        block.style.display = hasVisible ? '' : 'none';
                    });
                    window.erpScopeUpdateValueButton(page);
                };
                (function(){
                    var page = document.currentScript && document.currentScript.closest('.o_erp_report_page');
                    if (!page) { return; }
                    page.dataset.valueLabel = '%s';
                    if (!page.dataset.valueFilter) { page.dataset.valueFilter = 'all'; }
                    window.erpScopeRefreshVisibleRows(page);
                })();
            </script>
        """ % escape(value_label or "Task")

    def _render_task_data_table_tab(self, data=False):
        data = data or self._get_task_data_table()
        stage_options = data.get("stage_options") or []
        period_options = data.get("period_options") or []
        scope_group_options = data.get("scope_group_options") or []
        period_labels = dict((item["id"], item["name"]) for item in period_options)
        scope_tables_html = []
        for scope_table in data.get("scope_tables", []):
            rows_html = []
            for row in scope_table.get("rows", []):
                row_class = "o_erp_task_scope_even" if row.get("serial", 0) % 2 == 0 else "o_erp_task_scope_odd"
                stage_select = "<span class='o_erp_task_state_buttons'>%s</span>" % "".join(
                    "<button type='button' class='o_erp_task_state_button%s' data-task-id='%s' data-state='%s'>%s</button>" % (
                        " is-active" if option["id"] == row.get("state_key") else "",
                        row.get("task_record_id"),
                        escape(option["id"], quote=True),
                        escape(option["name"]),
                    )
                    for option in stage_options
                ) if stage_options else ""
                scope_group_display = self._render_scope_group_link(
                    row.get("scope_group") or "-",
                    row.get("scope_model"),
                    row.get("scope_id"),
                )
                amount_input = "<input type='number' step='0.01' class='o_erp_inline_select o_erp_task_amount' data-task-id='%s' value='%s'/>" % (
                    row.get("task_record_id"),
                    escape(str(row.get("cont_amount", 0.0))),
                )
                period_select = "<select class='o_erp_inline_select o_erp_task_period' data-task-id='%s'>%s</select>" % (
                    row.get("task_record_id"),
                    "".join(
                        "<option value='%s'%s>%s</option>" % (
                            option["id"],
                            " selected='selected'" if option["id"] == row.get("period") else "",
                            escape(option["name"]),
                        )
                        for option in period_options
                    ),
                ) if period_options else ""
                paid_input = "<input type='number' step='0.01' class='o_erp_inline_select o_erp_task_paid' data-task-id='%s' value='%s'/>" % (
                    row.get("task_record_id"),
                    escape(str(row.get("paid_amount", 0.0))),
                )
                rows_html.append("""
                    <tr class="%s o_erp_task_data_row o_erp_value_filter_row" data-task-id="%s" data-has-value="%s">
                        <td><span class="o_erp_task_edit_only"><input type='checkbox' class='o_erp_task_pick' value='%s'/></span></td>
                        <td>%s</td>
                        <td><span class='o_erp_task_view_only'>%s</span><span class='o_erp_task_edit_only'><input type='text' class='o_erp_inline_select o_erp_task_name' data-task-id='%s' value='%s'/></span></td>
                        <td><span class='o_erp_task_view_only'>%s</span><span class='o_erp_task_edit_only'>%s</span></td>
                        <td class="text-right"><span class='o_erp_task_view_only'>%s</span><span class='o_erp_task_edit_only'>%s</span></td>
                        <td><span class='o_erp_task_view_only'>%s</span><span class='o_erp_task_edit_only'>%s</span></td>
                        <td class="text-right">%s</td>
                        <td class="text-right"><span class='o_erp_task_view_only'>%s</span><span class='o_erp_task_edit_only'>%s</span></td>
                        <td class="text-right">%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td class="o_erp_actions_cell">%s</td>
                    </tr>
                """ % (
                    row_class,
                    row.get("task_record_id"),
                    "1" if row.get("has_value") else "0",
                    row.get("task_record_id"),
                    escape(row.get("task_id") or "-"),
                    self._maybe_edit_link(row.get("task_name") or "-", "project.task", row.get("task_record_id"), force=True),
                    row.get("task_record_id"),
                    escape(row.get("task_name") or "-", quote=True),
                    escape(row.get("task_status") or "-"),
                    stage_select,
                    escape(self._format_number(row.get("cont_amount", 0.0))),
                    amount_input,
                    escape(period_labels.get(row.get("period"), "") or "-"),
                    period_select,
                    escape(self._format_number(row.get("amount_per_year", 0.0))),
                    escape(self._format_number(row.get("paid_amount", 0.0))),
                    paid_input,
                    escape(self._format_number(row.get("due_amount", 0.0))),
                    escape(row.get("project_name") or "-"),
                    scope_group_display,
                    "-",
                    self._render_row_actions("task", row.get("task_record_id")),
                ))
            scope_tables_html.append("""
                <div class="o_erp_scope_table_block">
                    <div class="o_erp_task_scope_caption %s">
                        <strong>%s</strong>
                    </div>
                    <div class="o_erp_task_group_block">
                        <div class="o_erp_task_scope_table_wrap">
                            <table class="table table-sm table-bordered o_main_table o_erp_task_scope_table">
                                <thead>
                                    <tr>
                                        <th><span class="o_erp_task_edit_only"><input type="checkbox" class="o_erp_pick_all"/></span></th>
                                        <th>TID</th>
                                        <th>Task Name</th>
                                        <th>State</th>
                                        <th>Cont. Amount</th>
                                        <th>Per</th>
                                        <th>Amount Per Year</th>
                                        <th>Paid Amount</th>
                                        <th>Due Amount</th>
                                        <th>Project Name</th>
                                        <th>Scope Group</th>
                                        <th>Remarks</th>
                                        <th class="o_erp_actions_cell">Action</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    %s
                                    <tr class="o_erp_task_scope_subtotal">
                                        <td></td>
                                        <td></td>
                                        <td><strong>SUB TOTAL</strong></td>
                                        <td></td>
                                        <td class="text-right"><strong>%s</strong></td>
                                        <td></td>
                                        <td class="text-right"><strong>%s</strong></td>
                                        <td class="text-right"><strong>%s</strong></td>
                                        <td class="text-right"><strong>%s</strong></td>
                                        <td></td>
                                        <td></td>
                                        <td></td>
                                        <td></td>
                                    </tr>
                                </tbody>
                            </table>
                        </div>
                    </div>
                </div>
            """ % (
                escape(scope_table.get("row_class") or ""),
                escape(scope_table.get("name") or "No Scope"),
                "".join(rows_html) or "<tr><td colspan='13'>No task rows.</td></tr>",
                escape(self._format_number(scope_table.get("totals", {}).get("cont_amount", 0.0))),
                escape(self._format_number(sum(item.get("amount_per_year", 0.0) for item in scope_table.get("rows", [])))),
                escape(self._format_number(scope_table.get("totals", {}).get("paid_amount", 0.0))),
                escape(self._format_number(scope_table.get("totals", {}).get("due_amount", 0.0))),
            ))
        totals = data.get("totals") or {}
        cards = [
            {"title": "Tasks", "value": totals.get("count", 0), "caption": "All task rows", "target": "erp_tab_task_data"},
            {"title": "Cont. Amount", "value": self._format_number(totals.get("cont_amount", 0.0)), "caption": "Task-side contract amount", "target": "erp_tab_task_data"},
            {"title": "Paid", "value": self._format_number(totals.get("paid_amount", 0.0)), "caption": "Task-side paid amount", "target": "erp_tab_task_data"},
            {"title": "Due", "value": self._format_number(totals.get("due_amount", 0.0)), "caption": "Task-side due amount", "target": "erp_tab_task_data"},
        ]
        return """
            %s
            <div class="o_erp_page_filter_bar">
                <span><strong>Scope Source:</strong> scope_id with fallback to Contract Scope</span>
                <span><strong>Company:</strong> %s</span>
                <span><strong>ID Source:</strong> TID from task_seq</span>
                <span class="o_erp_page_note">This page is task-only and grouped by scope.</span>
            </div>
            <div class="o_erp_inline_tools">
                <button type="button" onclick="(function(w){w.classList.toggle('o_erp_unwrapped');})(this.closest('.o_erp_report_page'));">Wrap / Unwrap</button>
                <button type="button" class="o_erp_task_value_toggle" onclick="(function(page,btn){if(window.erpScopeCycleValueFilter){window.erpScopeCycleValueFilter(page, btn);}})(this.closest('.o_erp_report_page'), this);">Task With Value</button>
                <button type="button" class="o_erp_inline_button o_erp_task_local_edit" onclick="(function(page,btn){page.classList.toggle('o_erp_task_page_editing'); btn.textContent = page.classList.contains('o_erp_task_page_editing') ? 'DONE EDITING' : 'EDIT TABLE';})(this.closest('.o_erp_report_page'), this);">EDIT TABLE</button>
                %s
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpTaskBulkAction(this.closest('.o_erp_report_page'),'done');">Done Selected</button></span>
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpTaskBulkAction(this.closest('.o_erp_report_page'),'close');">Close Selected</button></span>
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpTaskBulkAction(this.closest('.o_erp_report_page'),'archive');">Archive Selected</button></span>
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpTaskBulkAction(this.closest('.o_erp_report_page'),'delete');">Delete Selected</button></span>
            </div>
            <script>
                window.erpTaskPostJson = window.erpTaskPostJson || function(url, payload){
                    return fetch(url, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({jsonrpc:'2.0', method:'call', params: payload, id: Date.now()})
                    }).then(function(r){ return r.json(); }).then(function(data){ return data.result || data; });
                };
                window.erpApplyRowActionResult = window.erpApplyRowActionResult || function(row, actionKey){
                    if (!row) { return; }
                    if (actionKey === 'delete') {
                        row.remove();
                    } else if (actionKey === 'archive') {
                        row.style.opacity = '0.55';
                    } else {
                        row.classList.add('o_erp_cancelled_row');
                    }
                    var menu = row.querySelector('.o_erp_row_actions[open]');
                    if (menu) { menu.removeAttribute('open'); }
                    var page = row.closest('.o_erp_report_page');
                    if (page && window.erpScopeRefreshVisibleRows) { window.erpScopeRefreshVisibleRows(page); }
                };
                window.erpHandleRowAction = window.erpHandleRowAction || function(link){
                    if (!link || !link.href) { return false; }
                    var actionKey = link.dataset.actionKey || '';
                    var row = link.closest('tr');
                    fetch(link.href, {credentials:'same-origin'}).then(function(){
                        window.erpApplyRowActionResult(row, actionKey);
                    });
                    return false;
                };
                if (!window.erpRowActionCloseBound) {
                    document.addEventListener('click', function(ev){
                        var menu = ev.target.closest('.o_erp_row_actions');
                        document.querySelectorAll('.o_erp_row_actions[open]').forEach(function(item){
                            if (item !== menu) { item.removeAttribute('open'); }
                        });
                    });
                    document.addEventListener('toggle', function(ev){
                        var menu = ev.target;
                        if (!menu.classList || !menu.classList.contains('o_erp_row_actions') || !menu.hasAttribute('open')) { return; }
                        document.querySelectorAll('.o_erp_row_actions[open]').forEach(function(item){
                            if (item !== menu) { item.removeAttribute('open'); }
                        });
                    }, true);
                    window.erpRowActionCloseBound = true;
                };
                window.erpBulkApply = window.erpBulkApply || function(page, selector, url, payloadKey, actionKey){
                    var picks = Array.prototype.slice.call(page.querySelectorAll(selector + ':checked'));
                    var ids = picks.map(function(el){ return parseInt(el.value, 10); }).filter(Boolean);
                    if (!ids.length) { return; }
                    var payload = {action_key: actionKey};
                    payload[payloadKey] = ids;
                    window.erpTaskPostJson(url, payload).then(function(){
                        picks.forEach(function(pick){
                            window.erpApplyRowActionResult(pick.closest('tr'), actionKey);
                            pick.checked = false;
                        });
                    });
                };
                window.erpTaskBulkAction = window.erpTaskBulkAction || function(page, actionKey){
                    window.erpBulkApply(page, '.o_erp_task_pick', '/erp_services/planning/task/bulk_action', 'task_ids', actionKey);
                };
                document.querySelectorAll('.o_erp_pick_all').forEach(function(pickAll){
                    if (pickAll.dataset.erpBound) { return; }
                    pickAll.dataset.erpBound = '1';
                    pickAll.addEventListener('change', function(){
                        var table = this.closest('table');
                        if (!table) { return; }
                        table.querySelectorAll('.o_erp_task_pick').forEach(function(box){ box.checked = pickAll.checked; });
                    });
                });
                document.querySelectorAll('.o_erp_task_state_button').forEach(function(button){
                    if (button.dataset.erpBound) { return; }
                    button.dataset.erpBound = '1';
                    button.addEventListener('click', function(){
                        var taskId = parseInt(button.dataset.taskId, 10);
                        var stateValue = button.dataset.state || false;
                        var holder = button.closest('.o_erp_task_state_buttons');
                        window.erpTaskPostJson('/erp_services/planning/task/update', {task_id: taskId, field_name: 'state', value: stateValue}).then(function(result){
                            if (holder) {
                                holder.querySelectorAll('.o_erp_task_state_button').forEach(function(item){
                                    item.classList.toggle('is-active', item === button);
                                });
                            }
                            var row = button.closest('tr');
                            if (row && result && typeof result.label !== 'undefined') {
                                var viewOnly = row.children[3] && row.children[3].querySelector('.o_erp_task_view_only');
                                if (viewOnly) { viewOnly.textContent = result.label || '-'; }
                            }
                        });
                    });
                });
                document.querySelectorAll('.o_erp_task_period').forEach(function(select){
                    if (select.dataset.erpBound) { return; }
                    select.dataset.erpBound = '1';
                    select.addEventListener('change', function(){
                        window.erpTaskPostJson('/erp_services/planning/task/update', {task_id: parseInt(select.dataset.taskId, 10), field_name: 'period', value: select.value || false}).then(function(result){
                            var row = select.closest('tr');
                            if (row && result && typeof result.amount_per_year !== 'undefined' && row.children[6]) {
                                row.children[6].textContent = Number(result.amount_per_year || 0).toFixed(2).replace(/\\.00$/, '');
                            }
                            var page = select.closest('.o_erp_report_page');
                            if (page && window.erpScopeRefreshVisibleRows) { window.erpScopeRefreshVisibleRows(page); }
                        });
                    });
                });
                document.querySelectorAll('.o_erp_task_amount, .o_erp_task_paid, .o_erp_task_name').forEach(function(input){
                    if (input.dataset.erpBound) { return; }
                    input.dataset.erpBound = '1';
                    input.addEventListener('change', function(){
                        var fieldName = input.classList.contains('o_erp_task_amount') ? 'amount' : (input.classList.contains('o_erp_task_paid') ? 'amount_paid' : 'name');
                        window.erpTaskPostJson('/erp_services/planning/task/update', {task_id: parseInt(input.dataset.taskId, 10), field_name: fieldName, value: input.value || false}).then(function(result){
                            var row = input.closest('tr');
                            if (!row || !result) { return; }
                            if (typeof result.amount_per_year !== 'undefined' && row.children[6]) { row.children[6].textContent = Number(result.amount_per_year || 0).toFixed(2).replace(/\\.00$/, ''); }
                            if (typeof result.amount_due !== 'undefined' && row.children[8]) { row.children[8].textContent = Number(result.amount_due || 0).toFixed(2).replace(/\\.00$/, ''); }
                            var page = input.closest('.o_erp_report_page');
                            if (page && window.erpScopeRefreshVisibleRows) { window.erpScopeRefreshVisibleRows(page); }
                        });
                    });
                });
                window.erpScopeAddLine = window.erpScopeAddLine || function(button){
                    var box = button.closest('.o_erp_add_line_box');
                    if (!box) { return; }
                    var modelKey = box.dataset.modelKey;
                    var record = box.querySelector('.o_erp_add_line_record');
                    var scope = box.querySelector('.o_erp_add_line_scope');
                    if (!record || !record.value) { return; }
                    window.erpTaskPostJson('/erp_services/planning/reallocate_scope', {
                        model_key: modelKey,
                        record_id: parseInt(record.value, 10),
                        scope_id: scope ? (scope.value || false) : false
                    }).then(function(){ window.location.reload(); });
                };
            </script>
            %s
            %s
        """ % (
            self._render_page_cards(cards),
            escape(self.company_id.display_name or "-"),
            self._render_page_add_line("task", data.get("task_add_options") or [], scope_group_options),
            "".join(scope_tables_html) or "<p>No task rows for selected project.</p>",
            self._render_scope_value_filter_script("Task"),
        )

    def _render_activity_data_table_tab(self, task_data=False):
        data = self._get_activity_data_table(task_data)
        state_options = data.get("stage_options") or []
        scope_options = data.get("scope_group_options") or []
        scope_tables_html = []
        for scope_table in data.get("scope_tables", []):
            rows_html = []
            for row in scope_table.get("rows", []):
                row_class = "o_erp_task_scope_even" if row.get("serial", 0) % 2 == 0 else "o_erp_task_scope_odd"
                state_select = "<span class='o_erp_task_state_buttons'>%s</span>" % "".join(
                    "<button type='button' class='o_erp_task_state_button%s o_erp_activity_state_button' data-activity-id='%s' data-state='%s'>%s</button>" % (
                        " is-active" if option["id"] == row.get("state_key") else "",
                        row.get("record_id"),
                        escape(option["id"], quote=True),
                        escape(option["name"]),
                    )
                    for option in state_options
                ) if state_options else ""
                scope_group_display = self._render_scope_group_link(
                    row.get("scope_group") or "-",
                    row.get("scope_model"),
                    row.get("scope_id"),
                )
                rows_html.append("""
                    <tr class="%s o_erp_value_filter_row o_erp_activity_data_row" data-activity-id="%s" data-has-value="%s">
                        <td><span class="o_erp_task_edit_only"><input type='checkbox' class='o_erp_activity_pick' value='%s'/></span></td>
                        <td>%s</td>
                        <td>%s</td>
                        <td><span class='o_erp_task_view_only'>%s</span><span class='o_erp_task_edit_only'>%s</span></td>
                        <td class="text-right">%s</td>
                        <td>-</td>
                        <td class="text-right">-</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td class="o_erp_actions_cell">%s</td>
                    </tr>
                """ % (
                    row_class,
                    row.get("record_id"),
                    "1" if row.get("has_value") else "0",
                    row.get("record_id"),
                    escape(row.get("activity_id") or "-"),
                    self._maybe_edit_link(row.get("activity_name") or "-", "mail.activity", row.get("record_id"), force=True, target="new", new_window=True),
                    escape(row.get("activity_status") or "-"),
                    state_select,
                    escape(self._format_number(row.get("cont_amount", 0.0))),
                    escape(self._format_number(row.get("paid_amount", 0.0))),
                    escape(self._format_number(row.get("due_amount", 0.0))),
                    escape(row.get("task_name") or "-"),
                    escape(row.get("project_name") or "-"),
                    scope_group_display,
                    self._render_row_actions("activity", row.get("record_id")),
                ))
            scope_tables_html.append("""
                <div class="o_erp_scope_table_block">
                    <div class="o_erp_task_scope_caption %s">
                        <strong>%s</strong>
                    </div>
                    <div class="o_erp_task_group_block">
                        <div class="o_erp_task_scope_table_wrap">
                            <table class="table table-sm table-bordered o_main_table o_erp_task_scope_table">
                                <thead>
                                    <tr>
                                        <th><span class="o_erp_task_edit_only"><input type="checkbox" class="o_erp_activity_pick_all"/></span></th>
                                        <th>ACT</th>
                                        <th>Activity Name</th>
                                        <th>State</th>
                                        <th>Cont. Amount</th>
                                        <th>Per</th>
                                        <th>Amount Per Year</th>
                                        <th>Paid Amount</th>
                                        <th>Due Amount</th>
                                        <th>Task Name</th>
                                        <th>Project Name</th>
                                        <th>Scope Group</th>
                                        <th class="o_erp_actions_cell">Action</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    %s
                                    <tr class="o_erp_task_scope_subtotal">
                                        <td></td>
                                        <td></td>
                                        <td><strong>SUB TOTAL</strong></td>
                                        <td></td>
                                        <td class="text-right"><strong>%s</strong></td>
                                        <td></td>
                                        <td></td>
                                        <td class="text-right"><strong>%s</strong></td>
                                        <td class="text-right"><strong>%s</strong></td>
                                        <td></td>
                                        <td></td>
                                        <td></td>
                                        <td></td>
                                    </tr>
                                </tbody>
                            </table>
                        </div>
                    </div>
                </div>
            """ % (
                escape(scope_table.get("row_class") or ""),
                escape(scope_table.get("name") or "No Scope"),
                "".join(rows_html) or "<tr><td colspan='13'>No activity rows.</td></tr>",
                escape(self._format_number(scope_table.get("totals", {}).get("cont_amount", 0.0))),
                escape(self._format_number(scope_table.get("totals", {}).get("paid_amount", 0.0))),
                escape(self._format_number(scope_table.get("totals", {}).get("due_amount", 0.0))),
            ))
        totals = data.get("totals") or {}
        cards = [
            {"title": "Activities", "value": totals.get("count", 0), "caption": "All activity rows", "target": "erp_tab_activity_data"},
            {"title": "Cont. Amount", "value": self._format_number(totals.get("cont_amount", 0.0)), "caption": "Activity-side contract amount", "target": "erp_tab_activity_data"},
            {"title": "Paid", "value": self._format_number(totals.get("paid_amount", 0.0)), "caption": "Activity-side paid amount", "target": "erp_tab_activity_data"},
            {"title": "Due", "value": self._format_number(totals.get("due_amount", 0.0)), "caption": "Activity-side due amount", "target": "erp_tab_activity_data"},
        ]
        return """
            %s
            <div class="o_erp_page_filter_bar">
                <span><strong>Scope Source:</strong> scope_id with fallback to Contract Scope</span>
                <span><strong>Company:</strong> %s</span>
                <span><strong>ID Source:</strong> ACT from seq</span>
                <span class="o_erp_page_note">This page is activity-only and grouped by scope.</span>
            </div>
            <div class="o_erp_inline_tools">
                <button type="button" onclick="(function(w){w.classList.toggle('o_erp_unwrapped');})(this.closest('.o_erp_report_page'));">Wrap / Unwrap</button>
                <button type="button" class="o_erp_task_value_toggle" onclick="(function(page,btn){if(window.erpScopeCycleValueFilter){window.erpScopeCycleValueFilter(page, btn);}})(this.closest('.o_erp_report_page'), this);">Activity With Value</button>
                <button type="button" class="o_erp_inline_button o_erp_task_local_edit" onclick="(function(page,btn){page.classList.toggle('o_erp_task_page_editing'); btn.textContent = page.classList.contains('o_erp_task_page_editing') ? 'DONE EDITING' : 'EDIT TABLE';})(this.closest('.o_erp_report_page'), this);">EDIT TABLE</button>
                %s
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpActivityBulkAction(this.closest('.o_erp_report_page'),'done');">Done Selected</button></span>
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpActivityBulkAction(this.closest('.o_erp_report_page'),'close');">Close Selected</button></span>
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpActivityBulkAction(this.closest('.o_erp_report_page'),'archive');">Archive Selected</button></span>
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpActivityBulkAction(this.closest('.o_erp_report_page'),'delete');">Delete Selected</button></span>
            </div>
            <script>
                window.erpActivityBulkAction = window.erpActivityBulkAction || function(page, actionKey){
                    window.erpBulkApply(page, '.o_erp_activity_pick', '/erp_services/planning/activity/bulk_action', 'activity_ids', actionKey);
                };
                document.querySelectorAll('.o_erp_activity_pick_all').forEach(function(pickAll){
                    if (pickAll.dataset.erpBound) { return; }
                    pickAll.dataset.erpBound = '1';
                    pickAll.addEventListener('change', function(){
                        var table = this.closest('table');
                        if (!table) { return; }
                        table.querySelectorAll('.o_erp_activity_pick').forEach(function(box){ box.checked = pickAll.checked; });
                    });
                });
                document.querySelectorAll('.o_erp_activity_state_button').forEach(function(button){
                    if (button.dataset.erpBound) { return; }
                    button.dataset.erpBound = '1';
                    button.addEventListener('click', function(){
                        var activityId = parseInt(button.dataset.activityId, 10);
                        var stateValue = button.dataset.state || false;
                        var holder = button.closest('.o_erp_task_state_buttons');
                        window.erpTaskPostJson('/erp_services/planning/activity/update', {activity_id: activityId, field_name: 'state', value: stateValue}).then(function(result){
                            if (holder) {
                                holder.querySelectorAll('.o_erp_task_state_button').forEach(function(item){
                                    item.classList.toggle('is-active', item === button);
                                });
                            }
                            var row = button.closest('tr');
                            if (row && result && typeof result.label !== 'undefined') {
                                var viewOnly = row.children[3] && row.children[3].querySelector('.o_erp_task_view_only');
                                if (viewOnly) { viewOnly.textContent = result.label || '-'; }
                            }
                        });
                    });
                });
                window.erpScopeAddLine = window.erpScopeAddLine || function(button){
                    var box = button.closest('.o_erp_add_line_box');
                    if (!box) { return; }
                    var modelKey = box.dataset.modelKey;
                    var record = box.querySelector('.o_erp_add_line_record');
                    var scope = box.querySelector('.o_erp_add_line_scope');
                    if (!record || !record.value) { return; }
                    window.erpTaskPostJson('/erp_services/planning/reallocate_scope', {
                        model_key: modelKey,
                        record_id: parseInt(record.value, 10),
                        scope_id: scope ? (scope.value || false) : false
                    }).then(function(){ window.location.reload(); });
                };
            </script>
            %s
            %s
        """ % (
            self._render_page_cards(cards),
            escape(self.company_id.display_name or "-"),
            self._render_page_add_line("activity", data.get("activity_add_options") or [], scope_options),
            "".join(scope_tables_html) or "<p>No activity rows for selected project.</p>",
            self._render_scope_value_filter_script("Activity"),
        )

    def _render_project_data_table_tab(self, task_data=False):
        data = self._get_project_data_table(task_data)
        state_options = data.get("stage_options") or []
        scope_options = data.get("scope_group_options") or []
        scope_tables_html = []
        for scope_table in data.get("scope_tables", []):
            rows_html = []
            for row in scope_table.get("rows", []):
                row_class = "o_erp_task_scope_even" if row.get("serial", 0) % 2 == 0 else "o_erp_task_scope_odd"
                state_select = "<span class='o_erp_task_state_buttons'>%s</span>" % "".join(
                    "<button type='button' class='o_erp_task_state_button%s o_erp_project_state_button' data-project-id='%s' data-state='%s'>%s</button>" % (
                        " is-active" if option["id"] == row.get("state_key") else "",
                        row.get("record_id"),
                        escape(option["id"], quote=True),
                        escape(option["name"]),
                    )
                    for option in state_options
                ) if state_options and row.get("record_id") else ""
                scope_group_display = self._render_scope_group_link(
                    row.get("scope_group") or "-",
                    row.get("scope_model"),
                    row.get("scope_id"),
                )
                rows_html.append("""
                    <tr class="%s o_erp_value_filter_row o_erp_project_data_row" data-project-id="%s" data-has-value="%s">
                        <td><span class="o_erp_task_edit_only"><input type='checkbox' class='o_erp_project_pick' value='%s'/></span></td>
                        <td>%s</td>
                        <td>%s</td>
                        <td><span class='o_erp_task_view_only'>%s</span><span class='o_erp_task_edit_only'>%s</span></td>
                        <td class="text-right">%s</td>
                        <td>-</td>
                        <td class="text-right">-</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td>%s task(s)</td>
                        <td>%s</td>
                        <td>-</td>
                        <td><span class='o_erp_task_view_only'>%s</span><span class='o_erp_task_edit_only'><label><input type='checkbox' class='o_erp_project_active_toggle' data-project-id='%s'%s/> Inactive</label></span></td>
                        <td class="o_erp_actions_cell">%s</td>
                    </tr>
                """ % (
                    row_class,
                    row.get("record_id"),
                    "1" if row.get("has_value") else "0",
                    row.get("record_id"),
                    escape(row.get("project_id") or "-"),
                    self._maybe_edit_link(row.get("project_name") or "-", "project.project", row.get("record_id"), force=True, target="new", new_window=True) if row.get("record_id") else escape(row.get("project_name") or "-"),
                    escape(row.get("project_state") or "In Progress"),
                    state_select,
                    escape(self._format_number(row.get("cont_amount", 0.0))),
                    escape(self._format_number(row.get("paid_amount", 0.0))),
                    escape(self._format_number(row.get("due_amount", 0.0))),
                    escape(row.get("task_name") or ("%s task(s)" % str(row.get("task_count") or 0))),
                    scope_group_display,
                    "Active" if row.get("active", True) else "Inactive",
                    row.get("record_id") or "",
                    " checked='checked'" if not row.get("active", True) else "",
                    self._render_row_actions("project", row.get("record_id")),
                ))
            scope_tables_html.append("""
                <div class="o_erp_scope_table_block">
                    <div class="o_erp_task_scope_caption %s">
                        <strong>%s</strong>
                    </div>
                    <div class="o_erp_task_group_block">
                        <div class="o_erp_task_scope_table_wrap">
                            <table class="table table-sm table-bordered o_main_table o_erp_task_scope_table">
                                <thead>
                                    <tr>
                                        <th><span class="o_erp_task_edit_only"><input type="checkbox" class="o_erp_project_pick_all"/></span></th>
                                        <th>PID</th>
                                        <th>Project Name</th>
                                        <th>State</th>
                                        <th>Cont. Amount</th>
                                        <th>Per</th>
                                        <th>Amount Per Year</th>
                                        <th>Paid Amount</th>
                                        <th>Due Amount</th>
                                        <th>Task Name</th>
                                        <th>Scope Group</th>
                                        <th>Remarks</th>
                                        <th>Active</th>
                                        <th class="o_erp_actions_cell">Action</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    %s
                                    <tr class="o_erp_task_scope_subtotal">
                                        <td></td>
                                        <td></td>
                                        <td><strong>SUB TOTAL</strong></td>
                                        <td></td>
                                        <td class="text-right"><strong>%s</strong></td>
                                        <td></td>
                                        <td></td>
                                        <td class="text-right"><strong>%s</strong></td>
                                        <td class="text-right"><strong>%s</strong></td>
                                        <td></td>
                                        <td></td>
                                        <td></td>
                                        <td></td>
                                        <td></td>
                                    </tr>
                                </tbody>
                            </table>
                        </div>
                    </div>
                </div>
            """ % (
                escape(scope_table.get("row_class") or ""),
                escape(scope_table.get("name") or "No Scope"),
                "".join(rows_html) or "<tr><td colspan='14'>No project rows.</td></tr>",
                escape(self._format_number(scope_table.get("totals", {}).get("cont_amount", 0.0))),
                escape(self._format_number(scope_table.get("totals", {}).get("paid_amount", 0.0))),
                escape(self._format_number(scope_table.get("totals", {}).get("due_amount", 0.0))),
            ))
        totals = data.get("totals") or {}
        cards = [
            {"title": "Projects", "value": totals.get("count", 0), "caption": "All project rows", "target": "erp_tab_project_data"},
            {"title": "Cont. Amount", "value": self._format_number(totals.get("cont_amount", 0.0)), "caption": "Project-side contract amount", "target": "erp_tab_project_data"},
            {"title": "Paid", "value": self._format_number(totals.get("paid_amount", 0.0)), "caption": "Project-side paid amount", "target": "erp_tab_project_data"},
            {"title": "Due", "value": self._format_number(totals.get("due_amount", 0.0)), "caption": "Project-side due amount", "target": "erp_tab_project_data"},
        ]
        return """
            %s
            <div class="o_erp_page_filter_bar">
                <span><strong>Scope Source:</strong> scope_id with fallback to Contract Scope</span>
                <span><strong>Company:</strong> %s</span>
                <span><strong>ID Source:</strong> PID from project_pid</span>
                <span class="o_erp_page_note">This page is project-only and grouped by scope.</span>
            </div>
            <div class="o_erp_inline_tools">
                <button type="button" onclick="(function(w){w.classList.toggle('o_erp_unwrapped');})(this.closest('.o_erp_report_page'));">Wrap / Unwrap</button>
                <button type="button" class="o_erp_task_value_toggle" onclick="(function(page,btn){if(window.erpScopeCycleValueFilter){window.erpScopeCycleValueFilter(page, btn);}})(this.closest('.o_erp_report_page'), this);">Project With Value</button>
                <button type="button" class="o_erp_inline_button o_erp_task_local_edit" onclick="(function(page,btn){page.classList.toggle('o_erp_task_page_editing'); btn.textContent = page.classList.contains('o_erp_task_page_editing') ? 'DONE EDITING' : 'EDIT TABLE';})(this.closest('.o_erp_report_page'), this);">EDIT TABLE</button>
                %s
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpProjectBulkAction(this.closest('.o_erp_report_page'),'done');">Done Selected</button></span>
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpProjectBulkAction(this.closest('.o_erp_report_page'),'close');">Close Selected</button></span>
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpProjectBulkAction(this.closest('.o_erp_report_page'),'archive');">Archive Selected</button></span>
                <span class="o_erp_task_edit_only o_erp_inline_button"><button type="button" onclick="window.erpProjectBulkAction(this.closest('.o_erp_report_page'),'delete');">Delete Selected</button></span>
            </div>
            <script>
                window.erpProjectBulkAction = window.erpProjectBulkAction || function(page, actionKey){
                    window.erpBulkApply(page, '.o_erp_project_pick', '/erp_services/planning/project/bulk_action', 'project_ids', actionKey);
                };
                document.querySelectorAll('.o_erp_project_pick_all').forEach(function(pickAll){
                    if (pickAll.dataset.erpBound) { return; }
                    pickAll.dataset.erpBound = '1';
                    pickAll.addEventListener('change', function(){
                        var table = this.closest('table');
                        if (!table) { return; }
                        table.querySelectorAll('.o_erp_project_pick').forEach(function(box){ box.checked = pickAll.checked; });
                    });
                });
                document.querySelectorAll('.o_erp_project_state_button').forEach(function(button){
                    if (button.dataset.erpBound) { return; }
                    button.dataset.erpBound = '1';
                    button.addEventListener('click', function(){
                        var projectId = parseInt(button.dataset.projectId, 10);
                        var stateValue = button.dataset.state || false;
                        var holder = button.closest('.o_erp_task_state_buttons');
                        window.erpTaskPostJson('/erp_services/planning/project/update', {project_id: projectId, field_name: 'state', value: stateValue}).then(function(result){
                            if (holder) {
                                holder.querySelectorAll('.o_erp_task_state_button').forEach(function(item){
                                    item.classList.toggle('is-active', item === button);
                                });
                            }
                            var row = button.closest('tr');
                            if (row && result && typeof result.label !== 'undefined') {
                                var viewOnly = row.children[3] && row.children[3].querySelector('.o_erp_task_view_only');
                                if (viewOnly) { viewOnly.textContent = result.label || '-'; }
                            }
                        });
                    });
                });
                document.querySelectorAll('.o_erp_project_active_toggle').forEach(function(input){
                    if (input.dataset.erpBound) { return; }
                    input.dataset.erpBound = '1';
                    input.addEventListener('change', function(){
                        var projectId = parseInt(input.dataset.projectId, 10);
                        window.erpTaskPostJson('/erp_services/planning/project/update', {project_id: projectId, field_name: 'active', value: !input.checked}).then(function(result){
                            var row = input.closest('tr');
                            if (row && result && typeof result.label !== 'undefined') {
                                var viewOnly = row.children[12] && row.children[12].querySelector('.o_erp_task_view_only');
                                if (viewOnly) { viewOnly.textContent = result.label || '-'; }
                            }
                        });
                    });
                });
                window.erpScopeAddLine = window.erpScopeAddLine || function(button){
                    var box = button.closest('.o_erp_add_line_box');
                    if (!box) { return; }
                    var modelKey = box.dataset.modelKey;
                    var record = box.querySelector('.o_erp_add_line_record');
                    var scope = box.querySelector('.o_erp_add_line_scope');
                    if (!record || !record.value) { return; }
                    window.erpTaskPostJson('/erp_services/planning/reallocate_scope', {
                        model_key: modelKey,
                        record_id: parseInt(record.value, 10),
                        scope_id: scope ? (scope.value || false) : false
                    }).then(function(){ window.location.reload(); });
                };
            </script>
            %s
            %s
        """ % (
            self._render_page_cards(cards),
            escape(self.company_id.display_name or "-"),
            self._render_page_add_line("project", data.get("project_add_options") or [], scope_options),
            "".join(scope_tables_html) or "<p>No project rows for selected project.</p>",
            self._render_scope_value_filter_script("Project"),
        )

    def _get_project_status_activity_rows(self, project, tasks):
        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        activity_records = Activity.browse()
        task_by_record = {}

        def add_records(model_name, records, task=False):
            existing = records.exists() if records else records
            if not existing:
                return
            task_by_record.setdefault(model_name, {})
            for record in existing:
                task_by_record[model_name].setdefault(record.id, task)

        add_records("project.project", project, False)
        for task in tasks:
            add_records("project.task", task, task)
            for field_name, field in task._fields.items():
                if field.type != "many2one" or field_name in ("project_id", "parent_id", "company_id", "user_id", "partner_id"):
                    continue
                related = task[field_name]
                if not related:
                    continue
                related_project = getattr(related, "project_id", self.env["project.project"])
                related_task = getattr(related, "task_id", self.env["project.task"])
                if related_project == project or related_task in tasks:
                    add_records(related._name, related, task)
        for field_name, field in project._fields.items():
            if field.type != "many2one" or field_name in ("company_id", "user_id", "partner_id"):
                continue
            related = project[field_name]
            if related:
                add_records(related._name, related, False)

        for model_name, record_map in task_by_record.items():
            ids = list(record_map.keys())
            if ids:
                activity_records |= Activity.search([("res_model", "=", model_name), ("res_id", "in", ids)])
        if "task_id" in Activity._fields and tasks:
            activity_records |= Activity.search([("task_id", "in", tasks.ids)])
        if "project_id" in Activity._fields and project:
            activity_records |= Activity.search([("project_id", "=", project.id)])

        rows = []
        seen = set()
        for activity in activity_records.exists():
            if activity.id in seen or getattr(activity, "state", False) == "done":
                continue
            task = self._get_activity_task(activity)
            if not task:
                task = task_by_record.get(activity.res_model, {}).get(activity.res_id, self.env["project.task"])
            if task and task.exists() and task not in tasks:
                continue
            seen.add(activity.id)
            rows.append({
                "activity": activity,
                "task": task if task and task.exists() else self.env["project.task"],
                "status": self._get_activity_status_label(activity),
            })
        return sorted(rows, key=lambda item: (
            item["task"].name if item["task"] else "",
            item["activity"].date_deadline or date.today(),
            item["activity"].summary or item["activity"].display_name or "",
            item["activity"].id,
        ))

    def _render_project_status_report(self):
        data = self._get_project_status_report_data()
        project = data["project"]
        if not project:
            return ""
        rows = []
        task_serial = 0
        for status in data["statuses"]:
            task_rows = []
            for task in status["tasks"]:
                task_serial += 1
                task_rows.append("""
                    <tr class="%s" style="background:#fbfcff;">
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td class="o_erp_actions_cell">%s</td>
                    </tr>
                """ % (
                    "o_erp_cancelled_row" if self._is_cancelled_record(task) else "",
                    task_serial,
                    self._maybe_edit_link(task.name or "-", "project.task", task.id, force=self.edit_mode),
                    escape(self._get_task_status_label(task)),
                    escape(self._format_number(getattr(task, "amount", 0.0) or task.service_amount or 0.0)),
                    escape(self._format_number(self._get_task_paid_amount(task, getattr(task, "amount", 0.0) or task.service_amount or 0.0))),
                    escape(self._format_number(task.service_amount_due or getattr(task, "amount_due", 0.0) or 0.0)),
                    escape(self._format_number(task.planned_hours or 0.0)),
                    escape(self._format_number(getattr(task, "actual_service_hours", 0.0) or getattr(task, "effective_hours", 0.0) or 0.0)),
                    escape(self._format_short_date(task.next_service_due or task.date_deadline)),
                    escape(task.user_id.display_name or ""),
                    self._render_row_actions("task", task.id),
                ))
            for item in status.get("activities", []):
                activity = item["activity"]
                task = item["task"]
                task_serial += 1
                task_rows.append("""
                    <tr class="%s" style="background:#f5ecff;">
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td class="text-right">%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td class="o_erp_actions_cell">%s</td>
                    </tr>
                """ % (
                    "o_erp_cancelled_row" if self._is_cancelled_record(activity) else "",
                    task_serial,
                    self._level_label("ACTIVITY", self._maybe_edit_link(
                        activity.summary or activity.display_name or activity.activity_type_id.display_name or "-",
                        "mail.activity",
                        activity.id,
                        force=True,
                        target="new",
                        new_window=True,
                    )),
                    escape(item["status"]),
                    escape(self._format_number(getattr(activity, "amount", 0.0) or 0.0)),
                    escape(self._format_number(getattr(activity, "amount_paid", 0.0) or 0.0)),
                    escape(self._format_number(self._get_activity_due_amount(activity))),
                    escape(self._format_number(getattr(activity, "initial_planned_hour", 0.0) or 0.0)),
                    escape(self._format_number(getattr(activity, "actual_timesheet_hours", 0.0) or 0.0)),
                    escape(self._format_short_date(activity.date_deadline)),
                    escape(activity.user_id.display_name or (task.user_id.display_name if task else "")),
                    self._render_row_actions("activity", activity.id),
                ))
            rows.append("""
                <tr><td colspan="11" style="padding:0;">
                    <details>
                        <summary style="list-style:none;cursor:pointer;background:#17324d;color:#fff;padding:7px 9px;">
                            <strong>%s</strong> - %s task(s), %s activity(s), Cont. %s, Due %s
                        </summary>
                        <table class="table table-sm table-bordered mb-0"><tbody>%s</tbody></table>
                    </details>
                </td></tr>
            """ % (
                escape(status["name"]),
                status["count"],
                status.get("activity_count", 0),
                escape(self._format_number(status["cont_amount"])),
                escape(self._format_number(status["due_amount"])),
                "".join(task_rows) or "<tr><td colspan='11'>No tasks or activities.</td></tr>",
            ))
        totals = data["totals"]
        return """
            <div style="margin-bottom:22px; padding:14px; border:1px solid #3b5870; background:#f8fbff;">
                <div class="o_form_label" style="font-size:18px; margin-bottom:8px;">Project Status Customer Report</div>
                <div style="margin-bottom:8px;">
                    <strong>Project:</strong> %s
                    &nbsp; <strong>Customer:</strong> %s
                    &nbsp; <strong>Total Tasks:</strong> %s
                    &nbsp; <strong>Due Amount:</strong> %s
                    &nbsp; <strong>Print Status:</strong> %s
                </div>
                <div style="overflow-x:auto;">
                <table class="table table-sm table-bordered o_main_table">
                    <thead>
                        <tr>
                            <th>Sr.</th><th>Task</th><th>Status</th><th class="text-right">Cont. Amount</th>
                            <th class="text-right">Paid Amount</th><th class="text-right">Due Amount</th>
                            <th class="text-right">Planned Hrs</th><th class="text-right">Actual Hrs</th>
                            <th>Due Date</th><th>Assigned User</th><th class="o_erp_actions_cell">Action</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
                </div>
            </div>
        """ % (
            self._maybe_edit_link(project.display_name or "-", "project.project", project.id, force=self.edit_mode),
            escape(project.partner_id.display_name or ""),
            totals["count"],
            escape(self._format_number(totals["due_amount"])),
            escape(self._get_print_status_filter_label()),
            "".join(rows) or "<tr><td colspan='11'>No tasks for selected project.</td></tr>",
        )

    def _render_activity_today_tomorrow_status(self):
        data = self._get_activity_today_tomorrow_status_data()
        rows = []
        for day in data:
            day_rows = []
            for item in day["activities"]:
                activity = item["activity"]
                task = item["task"]
                day_rows.append("""
                    <tr class="%s">
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td>%s</td>
                        <td class="o_erp_actions_cell">%s</td>
                    </tr>
                """ % (
                    "o_erp_cancelled_row" if self._is_cancelled_record(activity) else "",
                    self._maybe_edit_link(
                        activity.summary or activity.display_name or activity.activity_type_id.display_name or "-",
                        "mail.activity",
                        activity.id,
                        force=True,
                        target="new",
                        new_window=True,
                    ),
                    escape(item["status"]),
                    self._maybe_edit_link(task.name or "-", "project.task", task.id, force=self.edit_mode) if task else "",
                    self._maybe_edit_link(task.project_id.display_name or "-", "project.project", task.project_id.id, force=True) if task and task.project_id else "",
                    escape(activity.user_id.display_name or ""),
                    self._render_row_actions("activity", activity.id),
                ))
            rows.append("""
                <tr><td colspan="6" style="padding:0;">
                    <details open="open">
                        <summary style="list-style:none;cursor:pointer;background:#2f4f4f;color:#fff;padding:7px 9px;">
                            <strong>%s</strong> - %s activity(s)
                        </summary>
                        <table class="table table-sm table-bordered mb-0"><tbody>%s</tbody></table>
                    </details>
                </td></tr>
            """ % (
                escape(day["label"]),
                len(day["activities"]),
                "".join(day_rows) or "<tr><td colspan='6'>No activities.</td></tr>",
            ))
        return """
            <div style="margin-bottom:22px; padding:14px; border:1px solid #456; background:#f7fbfb;">
                <div class="o_form_label" style="font-size:18px; margin-bottom:8px;">Activity Status</div>
                <table class="table table-sm table-bordered o_main_table">
                    <thead>
                        <tr><th>Activity</th><th>Status</th><th>Task</th><th>Project</th><th>Assigned User</th><th class="o_erp_actions_cell">Action</th></tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
        """ % "".join(rows)

    def _get_activity_today_tomorrow_status_data(self):
        today = fields.Date.context_today(self)
        tomorrow = today + relativedelta(days=1)
        week_end = today + relativedelta(days=7)
        activities = self._get_linked_activities().filtered(
            lambda activity: activity.date_deadline and activity.date_deadline <= week_end
            and getattr(activity, "state", False) != "done"
        )
        grouped = {"overdue": [], "today": [], "tomorrow": [], "week": []}
        for activity in activities:
            if activity.date_deadline < today:
                grouped["overdue"].append(activity)
            elif activity.date_deadline == today:
                grouped["today"].append(activity)
            elif activity.date_deadline == tomorrow:
                grouped["tomorrow"].append(activity)
            elif activity.date_deadline <= week_end:
                grouped["week"].append(activity)
        data = []
        buckets = [
            ("overdue", today, "Overdue Tasks"),
            ("today", today, "Today %s" % self._format_short_date(today)),
            ("tomorrow", tomorrow, "Tomorrow %s" % self._format_short_date(tomorrow)),
            ("week", week_end, "This Week"),
        ]
        for key, due_date, label in buckets:
            day_activities = []
            for activity in sorted(grouped.get(key, []), key=lambda rec: (rec.date_deadline or today, self._get_activity_status_label(rec), rec.summary or rec.display_name or "", rec.id)):
                task = self._get_activity_task(activity)
                day_activities.append({
                    "activity": activity,
                    "task": task,
                    "status": self._get_activity_status_label(activity),
                })
            data.append({
                "key": key,
                "date": due_date,
                "label": label,
                "count": len(day_activities),
                "activities": day_activities,
            })
        return data

    def _get_project_activity_buckets(self, months):
        bucketed_projects = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: defaultdict(list))))
        activities = self._get_linked_activities().filtered(lambda act: getattr(act, "state", False) != "done" and act.date_deadline)
        for activity in activities:
            task = self._get_activity_task(activity)
            if not task or not task.exists() or not task.project_id:
                continue
            key = self._bucket_key(activity.date_deadline, months)
            if not key:
                continue
            bucketed_projects[key][activity.date_deadline][task.project_id.id][task.id].append(activity)
        return bucketed_projects

    def _mark_activities_done(self, activities):
        activities = activities.sudo().exists()
        if not activities:
            return
        for activity in activities:
            if hasattr(activity, "activity_done"):
                activity.activity_done()
            elif hasattr(activity, "_action_done"):
                activity._action_done()
            else:
                activity.write({"active": False})

    def _render_project_summary_drilldown(self, months, bucketed_projects):
        if not bucketed_projects:
            return ""
        white_space = "normal" if self.wrap_lines else "nowrap"
        ordered_keys = ["older"] + [month["key"] for month in months]
        current_month_label = months[0]["label"] if months else ""
        sections = []
        for key in ordered_keys:
            day_map = bucketed_projects.get(key, {})
            if not day_map:
                continue
            if key == "older":
                title = "Prior to %s" % current_month_label
            else:
                month = next((month for month in months if month["key"] == key), False)
                title = month["label"].title() if month else key
            project_map = defaultdict(lambda: defaultdict(list))
            for daily_project_map in day_map.values():
                for project_id, task_map in daily_project_map.items():
                    for task_id, activities in task_map.items():
                        project_map[project_id][task_id].extend(activities)
            counts = self._get_bucket_counts(day_map)
            project_serial = [0]
            task_serial = [0]
            rows = "".join(
                self._render_project_month_fold(project_id, task_map, project_serial, task_serial)
                for project_id, task_map in sorted(project_map.items(), key=lambda item: (
                    self.env["project.project"].browse(item[0]).display_name if item[0] else "",
                ))
            )
            sections.append("""
                <details id="erp_month_drill_%s" class="o_erp_month_fold" style="margin-top:12px;">
                    <summary style="list-style:none; cursor:pointer; background:#dfeaf5; padding:7px 8px; border:1px solid #c9d6e2;">
                        <strong>%s - %s project(s), %s task(s), %s activity(s)</strong>
                    </summary>
                    <div style="overflow-x:auto;">
                    <table class="table table-sm table-bordered o_main_table o_erp_month_breakdown" style="white-space:%s;">
                        <thead>
                            <tr>
                                <th>Sr.</th>
                                <th>Name</th>
                                <th>Project</th>
                                <th>Status</th>
                                <th class="o_erp_plan_num">Cont. Amount</th>
                                <th class="o_erp_plan_num">Paid Amount</th>
                                <th class="o_erp_plan_num">Due Amount</th>
                                <th class="o_erp_plan_num">Planned Hrs</th>
                                <th class="o_erp_plan_num">Actual Hrs</th>
                                <th>Due Date</th>
                                <th>Assigned User</th>
                                <th class="o_erp_actions_cell">Action</th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                    </div>
                </details>
            """ % (
                escape(key.replace("-", "_"), quote=True),
                escape(title),
                counts["projects"],
                counts["tasks"],
                counts["activities"],
                white_space,
                rows,
            ))
        if not sections:
            return ""
        return """
            <div style="margin-top:18px; padding-top:12px; border-top:1px solid #666;">
                <div class="o_form_label" style="font-size:18px; margin-bottom:8px;">Month Summary Drill Down</div>
                <p style="margin-bottom:8px;">Click a month, then project, then task to reach activity level. This summary does not split by day.</p>
                %s
            </div>
        """ % "".join(sections)

    def _render_project_detail_tables(self, months, bucketed_projects):
        if not bucketed_projects:
            return ""
        white_space = "normal" if self.wrap_lines else "nowrap"
        intro_html = """
            <div style="margin-top:24px; padding-top:12px; border-top:1px solid #666;">
                <div class="o_form_label" style="font-size:18px; margin-bottom:10px;">Month Wise Project Breakdown</div>
                <p style="margin-bottom:8px;">Each month is based on activity due date. Month rows fold into daily rows, daily rows fold into projects, projects fold into tasks, and tasks fold into activities.</p>
            </div>
            <style>
                .o_erp_plan_summary_grid { display:grid; grid-template-columns:0.55fr 3fr 2.2fr 1.1fr 1.15fr 1.15fr 1.15fr 0.95fr 0.95fr 1.15fr 1.35fr 0.9fr; gap:0; align-items:center; }
                .o_erp_plan_summary_grid > span { padding:2px 7px; min-width:0; overflow:hidden; text-overflow:ellipsis; }
                .o_erp_plan_num { text-align:right; }
                .o_erp_month_breakdown th.o_erp_plan_num { text-align:right; }
                .o_erp_month_breakdown th, .o_erp_month_breakdown td { padding:3px 6px !important; line-height:1.2; vertical-align:middle; }
                .o_erp_month_breakdown summary { min-height:25px; }
                .o_erp_month_breakdown tbody td,
                .o_erp_month_breakdown tbody td a,
                .o_erp_month_breakdown .o_erp_plan_summary_grid,
                .o_erp_month_breakdown .o_erp_plan_summary_grid a,
                .o_erp_month_breakdown details > summary,
                .o_erp_month_breakdown details > summary a { color:#17212b !important; }
                .o_erp_level_badge { display:inline-block; min-width:54px; margin-right:6px; padding:1px 5px; border-radius:8px; font-size:10px; text-align:center; letter-spacing:.03em; color:#fff; }
                .o_erp_badge_month { background:#4a6fa5; }
                .o_erp_badge_day { background:#5f8f5f; }
                .o_erp_badge_project { background:#1f6feb; }
                .o_erp_badge_task { background:#b56b00; }
                .o_erp_badge_activity { background:#7a3db8; }
            </style>
        """
        current_month_label = months[0]["label"] if months else ""
        ordered_keys = ["older"] + [month["key"] for month in months]
        detail_sections = []
        for key in ordered_keys:
            day_map = bucketed_projects.get(key, {})
            if not day_map:
                continue
            if key == "older":
                title = "Prior to %s" % current_month_label
            else:
                month = next((month for month in months if month["key"] == key), False)
                title = "%s Month" % month["label"].title() if month else key
            rows = self._render_project_month_summary_fold(title, day_map)
            detail_sections.append("""
                <div style="margin-top:18px;">
                    <div class="o_form_label" style="font-size:16px; margin-bottom:8px;">%s</div>
                    <div style="overflow-x:auto;">
                    <table class="table table-sm table-bordered o_main_table o_erp_month_breakdown" style="white-space:%s;">
                        <thead>
                            <tr>
                                <th>Sr.</th>
                                <th>Name</th>
                                <th>Project</th>
                                <th>Status</th>
                                <th class="o_erp_plan_num">Cont. Amount</th>
                                <th class="o_erp_plan_num">Paid Amount</th>
                                <th class="o_erp_plan_num">Due Amount</th>
                                <th class="o_erp_plan_num">Planned Hrs</th>
                                <th class="o_erp_plan_num">Actual Hrs</th>
                                <th>Due Date</th>
                                <th>Assigned User</th>
                                <th class="o_erp_actions_cell">Action</th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                    </div>
                </div>
            """ % (escape(title), white_space, rows))
        controls_html = """
            <div style="margin:10px 0 12px; color:#555;">
                Current detail level: <strong>%s</strong>. Use the Expand field above, or the Expand All / Collapse buttons in the header.
            </div>
        """ % escape(dict(self.DETAIL_LEVEL_SELECTION).get(self.detail_level, "Collapsed"))
        return intro_html + controls_html + "".join(detail_sections)

    def _render_project_month_fold(self, project, task_map):
        tasks = self.env["project.task"].browse(list(task_map.keys()))
        project_record = project if project else self.env["project.project"]
        project_contract = project_record.service_contract_id if project_record else self.env["erp.service.contract"]
        task_contracts = self.env["erp.service.contract"].browse([task.service_contract_id.id for task in tasks if task.service_contract_id])
        contracts = (project_contract | task_contracts).filtered(lambda contract: contract)
        scopes = ", ".join(sorted({task.contract_scope_id.display_name for task in tasks if task.contract_scope_id})) or "-"
        users = ", ".join(sorted({task.user_id.display_name for task in tasks if task.user_id})) or "-"
        due_dates = [
            activity.date_deadline
            for activities in task_map.values()
            for activity in activities
            if activity.date_deadline
        ]
        actual_hours = sum((getattr(task, "effective_hours", 0.0) or 0.0) for task in tasks)
        paid_amount = sum(contracts.mapped("billing_line_ids").filtered(lambda line: line.invoice_status == "paid").mapped("amount"))
        due_amount = sum(contracts.mapped("billing_line_ids").filtered(lambda line: line.invoice_status in ("draft", "open", "manual")).mapped("amount"))
        summary_cells = [
            "<strong>%s</strong>" % escape("%s task(s)" % len(tasks)),
            "<strong>%s</strong>" % escape(project_record.display_name or "-"),
            "<strong>%s</strong>" % escape(project_contract.display_name or "-"),
            escape(scopes),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(sum(contracts.mapped("contract_amount")), 2))),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(sum(contracts.mapped("yearly_amount")), 2))),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(paid_amount, 2))),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(due_amount, 2))),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(sum(task.planned_hours or 0.0 for task in tasks), 2))),
            "<span style='display:block;text-align:right;'>%s</span>" % escape(str(round(actual_hours, 2))),
            escape(str(min(due_dates)) if due_dates else "-"),
            escape(users),
        ]
        task_rows = "".join(
            self._render_project_month_task_fold(task, task_map.get(task.id, []))
            for task in sorted(tasks, key=lambda rec: (rec.name or "", rec.id))
        )
        project_open = " open='open'" if self.detail_level in ("task", "activity", "all") else ""
        return (
            "<tr><td colspan='12' style='padding:0;'>"
            "<details%s style='margin:0;' class='o_erp_month_project_fold'>"
            "<summary style='list-style:none;cursor:pointer;background:#eef2f6;padding:8px 10px;border-bottom:1px solid #d7dce2;'>"
            "<span style='display:inline-block;width:18px;font-weight:700;'>▸</span>"
            "<span style='display:grid;grid-template-columns:2.2fr 2fr 1.8fr 2fr 1.2fr 1.2fr 1.2fr 1.2fr 1.1fr 1.1fr 1.3fr 1.5fr;gap:0;align-items:center;font-weight:700;'>%s</span>"
            "</summary>"
            "<table class='table table-sm table-bordered mb-0'>"
            "<tbody>%s</tbody>"
            "</table>"
            "</details>"
            "</td></tr>"
        ) % (
            project_open,
            "".join("<span style='padding:0 8px;'>%s</span>" % cell for cell in summary_cells),
            task_rows,
        )

    def _render_project_month_task_fold(self, task, activities):
        actual_hours = getattr(task, "effective_hours", 0.0) or 0.0
        activity_rows = "".join(
            self._render_project_month_activity_row(task, activity)
            for activity in sorted(activities, key=lambda rec: (rec.date_deadline or date.today(), rec.summary or rec.display_name or "", rec.id))
        )
        task_open = " open='open'" if self.detail_level in ("activity", "all") else ""
        return (
            "<tr><td colspan='12' style='padding:0;'>"
            "<details%s style='margin:0 0 0 18px;' class='o_erp_month_task_fold'>"
            "<summary style='list-style:none;cursor:pointer;background:#fafbfd;padding:6px 8px;border-bottom:1px solid #e3e6ea;'>"
            "<span style='display:inline-block;width:18px;font-weight:700;'>▸</span>"
            "<span style='display:grid;grid-template-columns:2.2fr 2fr 1.8fr 2fr 1.2fr 1.2fr 1.2fr 1.2fr 1.1fr 1.1fr 1.3fr 1.5fr;gap:0;align-items:center;'>"
            "<span style='padding:0 8px;'>%s</span>"
            "<span style='padding:0 8px;'>%s</span>"
            "<span style='padding:0 8px;'>%s</span>"
            "<span style='padding:0 8px;'>%s</span>"
            "<span style='padding:0 8px;text-align:right;'>%s</span>"
            "<span style='padding:0 8px;text-align:right;'>%s</span>"
            "<span style='padding:0 8px;text-align:right;'>%s</span>"
            "<span style='padding:0 8px;text-align:right;'>%s</span>"
            "<span style='padding:0 8px;text-align:right;'>%s</span>"
            "<span style='padding:0 8px;text-align:right;'>%s</span>"
            "<span style='padding:0 8px;'>%s</span>"
            "<span style='padding:0 8px;'>%s</span>"
            "</span>"
            "</summary>"
            "<table class='table table-sm table-bordered mb-0'>"
            "<tbody>%s</tbody>"
            "</table>"
            "</details>"
            "</td></tr>"
        ) % (
            task_open,
            escape(task.name or "-"),
            escape(task.project_id.display_name or "-"),
            escape(task.service_contract_id.display_name or "-"),
            escape(task.contract_scope_id.display_name or "-"),
            escape(str(round(task.service_amount or 0.0, 2))),
            escape(str(round(task.service_yearly_amount or 0.0, 2))),
            escape(str(round(self._get_task_paid_amount(task, task.service_amount or 0.0), 2))),
            escape(str(round(task.service_amount_due or 0.0, 2))),
            escape(str(round(task.planned_hours or 0.0, 2))),
            escape(str(round(actual_hours, 2))),
            escape(str(min([activity.date_deadline for activity in activities if activity.date_deadline]) if activities else (task.date_deadline or "-"))),
            escape(task.user_id.display_name or "-"),
            activity_rows,
        )

    def _render_project_month_activity_row(self, task, activity):
        actual_hours = getattr(task, "effective_hours", 0.0) or 0.0
        label = activity.summary or activity.display_name or activity.activity_type_id.display_name or activity.res_name or "-"
        return (
            "<tr class='o_erp_month_activity_row'>"
            "<td style='padding-left:48px;'>%s</td>"
            "<td>%s</td>"
            "<td>%s</td>"
            "<td>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td class='text-right'>%s</td>"
            "<td>%s</td>"
            "<td>%s</td>"
            "</tr>"
        ) % (
            escape(label),
            escape(task.project_id.display_name or "-"),
            escape(task.service_contract_id.display_name or "-"),
            escape(task.contract_scope_id.display_name or "-"),
            escape(str(round(task.service_amount or 0.0, 2))),
            escape(str(round(task.service_yearly_amount or 0.0, 2))),
            escape(str(round(self._get_task_paid_amount(task, task.service_amount or 0.0), 2))),
            escape(str(round(task.service_amount_due or 0.0, 2))),
            escape(str(round(task.planned_hours or 0.0, 2))),
            escape(str(round(actual_hours, 2))),
            escape(str(activity.date_deadline or "-")),
            escape(activity.user_id.display_name or task.user_id.display_name or "-"),
        )

    def _render_project_month_summary_fold(self, title, day_map):
        project_serial = [0]
        task_serial = [0]
        rows = "".join(
            self._render_project_day_fold(day, project_map, project_serial, task_serial)
            for day, project_map in sorted(day_map.items(), key=lambda item: item[0] or date.today())
        )
        row = self._summary_values_from_day_map(day_map)
        project_count = len({project_id for project_map in day_map.values() for project_id in project_map.keys()})
        task_count = len({task_id for project_map in day_map.values() for task_map in project_map.values() for task_id in task_map.keys()})
        row.update({
            "serial": "",
            "name": self._level_label("MONTH", "Monthly Summary - %s project(s), %s task(s), %s activity(s)" % (project_count, task_count, row["activity_count"])),
            "project": "",
            "status": "",
            "period": "",
            "due_date": "",
            "user": "",
        })
        month_open = " open='open'" if self.detail_level in ("day", "project", "task", "activity", "all") else ""
        return self._render_fold_row("o_erp_month_fold", month_open, "#dfeaf5", row, rows, strong=True)

    def _render_project_day_fold(self, day, project_map, project_serial, task_serial):
        rows = "".join(
            self._render_project_month_fold(project_id, task_map, project_serial, task_serial)
            for project_id, task_map in sorted(project_map.items(), key=lambda item: (
                self.env["project.project"].browse(item[0]).display_name if item[0] else "",
            ))
        )
        row = self._summary_values_from_project_map(project_map)
        row.update({
            "serial": "",
            "name": self._level_label("DAY", "Day %s" % day.day if day else "No Day"),
            "project": "",
            "status": "",
            "period": "",
            "due_date": day or "",
            "user": "",
        })
        day_open = " open='open'" if self.detail_level in ("project", "task", "activity", "all") else ""
        return self._render_fold_row("o_erp_day_fold", day_open, "#eef5ec", row, rows, strong=True, indent=8)

    def _render_project_month_fold(self, project_id, task_map, project_serial, task_serial, force_open=False):
        project_serial[0] += 1
        tasks = self.env["project.task"].browse(list(task_map.keys()))
        project = self.env["project.project"].browse(project_id) if project_id else self.env["project.project"]
        rows = "".join(
            self._render_project_month_task_fold(task, task_map.get(task.id, []), task_serial, force_open=force_open)
            for task in sorted(tasks, key=lambda rec: (rec.name or "", rec.id))
        )
        row = self._summary_values_from_task_map(task_map)
        row.update({
            "serial": project_serial[0],
            "name": self._level_label("PROJECT", self._maybe_edit_link(project.display_name or "-", "project.project", project.id)),
            "project": "",
            "status": "",
            "period": ", ".join(sorted({self._get_task_period_label(task) for task in tasks if self._get_task_period_label(task)})) or "-",
            "user": ", ".join(sorted({task.user_id.display_name for task in tasks if task.user_id})) or "-",
            "action": self._render_row_actions("project", project.id),
        })
        project_open = " open='open'" if force_open or self.detail_level in ("task", "activity", "all") else ""
        return self._render_fold_row("o_erp_month_project_fold", project_open, "#e7f0ff", row, rows, strong=True, indent=18)

    def _render_project_month_task_fold(self, task, activities, task_serial, force_open=False):
        task_serial[0] += 1
        rows = "".join(
            self._render_project_month_activity_row(task, activity)
            for activity in sorted(activities, key=lambda rec: (rec.date_deadline or date.today(), rec.summary or rec.display_name or "", rec.id))
        )
        row = self._row_values_from_task(task, activities)
        row.update({
            "serial": task_serial[0],
            "name": self._level_label("TASK", self._maybe_edit_link(task.name or "-", "project.task", task.id)),
            "project": self._maybe_edit_link(task.project_id.display_name or "-", "project.project", task.project_id.id),
            "status": self._get_task_status_label(task),
            "action": self._render_row_actions("task", task.id),
        })
        task_open = " open='open'" if force_open or self.detail_level in ("activity", "all") else ""
        return self._render_fold_row("o_erp_month_task_fold", task_open, "#fff4df", row, rows, indent=36)

    def _render_project_month_activity_row(self, task, activity):
        row = self._row_values_from_task(task, [activity])
        row.update({
            "serial": "",
            "name": self._level_label("ACTIVITY", self._maybe_edit_link(
                activity.summary or activity.display_name or activity.activity_type_id.display_name or activity.res_name or "-",
                "mail.activity",
                activity.id,
                force=True,
                target="new",
                new_window=True,
            )),
            "project": self._maybe_edit_link(task.project_id.display_name or "-", "project.project", task.project_id.id),
            "status": self._get_activity_status_label(activity),
            "due_date": activity.date_deadline or "",
            "user": activity.user_id.display_name or task.user_id.display_name or "-",
            "action": self._render_row_actions("activity", activity.id),
        })
        return self._render_plain_row(row, indent=58, background="#f5ecff", css_class="o_erp_cancelled_row" if self._is_cancelled_record(activity) else "")

    def _level_label(self, level, label_html):
        return "<span class='o_erp_level_badge o_erp_badge_%s'>%s</span>%s" % (
            escape(level.lower()),
            escape(level),
            label_html,
        )

    def _get_task_period_label(self, task):
        if "period" not in task._fields or not task.period:
            return ""
        return dict(task._fields["period"].selection).get(task.period, task.period)

    def _render_fold_row(self, css_class, open_attr, background, row, inner_rows, strong=False, indent=0):
        return (
            "<tr><td colspan='12' style='padding:0;'>"
            "<details%s style='margin:0;' class='%s'>"
            "<summary style='list-style:none;cursor:pointer;background:%s;padding:7px 8px;border-bottom:1px solid #d7dce2;'>"
            "%s"
            "</summary>"
            "<table class='table table-sm table-bordered mb-0'><tbody>%s</tbody></table>"
            "</details>"
            "</td></tr>"
        ) % (
            open_attr,
            escape(css_class),
            escape(background),
            self._render_summary_grid(row, strong=strong, indent=indent),
            inner_rows,
        )

    def _render_plain_row(self, row, indent=0, background=False, css_class=""):
        tr_style = " style='background:%s;'" % escape(background) if background else ""
        tr_class = " class='%s'" % escape(css_class, quote=True) if css_class else ""
        return "<tr%s%s>%s</tr>" % (tr_class, tr_style, "".join(
            "<td%s>%s</td>" % (
                " class='text-right'" if key in ("contract_amount", "paid_amount", "due_amount", "planned_hours", "actual_hours") else (" class='o_erp_actions_cell'" if key == "action" else ""),
                value,
            )
            for key, value in self._planning_row_cells(row, indent=indent)
        ))

    def _render_summary_grid(self, row, strong=False, indent=0):
        content = "".join(
            "<span%s>%s</span>" % (
                " class='o_erp_plan_num'" if key in ("contract_amount", "paid_amount", "due_amount", "planned_hours", "actual_hours") else "",
                value,
            )
            for key, value in self._planning_row_cells(row, indent=indent)
        )
        wrapper = "strong" if strong else "span"
        return "<%s class='o_erp_plan_summary_grid'>%s</%s>" % (wrapper, content, wrapper)

    def _get_activity_due_amount(self, activity):
        due_amount = getattr(activity, "amount_due", 0.0) or 0.0
        if due_amount:
            return due_amount
        return max((getattr(activity, "amount", 0.0) or 0.0) - (getattr(activity, "amount_paid", 0.0) or 0.0), 0.0)

    def _planning_row_cells(self, row, indent=0):
        name_style = " style='padding-left:%spx;'" % indent if indent else ""
        return [
            ("serial", escape(str(row.get("serial") or ""))),
            ("name", "<span%s>%s</span>" % (name_style, row.get("name") or "-")),
            ("project", row.get("project") or ""),
            ("status", escape(str(row.get("status") or ""))),
            ("contract_amount", escape(self._format_number(row.get("contract_amount")))),
            ("paid_amount", escape(self._format_number(row.get("paid_amount")))),
            ("due_amount", escape(self._format_number(row.get("due_amount")))),
            ("planned_hours", escape(self._format_number(row.get("planned_hours")))),
            ("actual_hours", escape(self._format_number(row.get("actual_hours")))),
            ("due_date", escape(self._format_short_date(row.get("due_date")))),
            ("user", escape(str(row.get("user") or ""))),
            ("action", row.get("action") or ""),
        ]

    def _row_values_from_task(self, task, activities):
        actual_hours = getattr(task, "effective_hours", 0.0) or 0.0
        due_dates = [activity.date_deadline for activity in activities if activity.date_deadline]
        activity_contract_amount = sum(getattr(activity, "amount", 0.0) or 0.0 for activity in activities)
        activity_paid_amount = sum(getattr(activity, "amount_paid", 0.0) or 0.0 for activity in activities)
        activity_due_amount = sum(self._get_activity_due_amount(activity) for activity in activities)
        activity_planned_hours = sum(getattr(activity, "initial_planned_hour", 0.0) or 0.0 for activity in activities)
        activity_actual_hours = sum(getattr(activity, "actual_timesheet_hours", 0.0) or 0.0 for activity in activities)
        has_activity_values = len(activities) == 1 or any(
            amount for amount in (
                activity_contract_amount,
                activity_paid_amount,
                activity_due_amount,
                activity_planned_hours,
                activity_actual_hours,
            )
        )
        task_contract_amount = getattr(task, "amount", 0.0) or task.service_amount or 0.0
        task_paid_amount = self._get_task_paid_amount(task, task_contract_amount)
        return {
            "period": self._get_task_period_label(task),
            "contract_amount": activity_contract_amount if has_activity_values else task_contract_amount,
            "paid_amount": activity_paid_amount if has_activity_values else task_paid_amount,
            "due_amount": activity_due_amount if has_activity_values else (task.service_amount_due or getattr(task, "amount_due", 0.0) or max(task_contract_amount - task_paid_amount, 0.0)),
            "planned_hours": activity_planned_hours if has_activity_values else (task.planned_hours or 0.0),
            "actual_hours": activity_actual_hours if has_activity_values else actual_hours,
            "due_date": min(due_dates) if due_dates else (task.date_deadline or ""),
            "user": task.user_id.display_name or "",
            "status": self._get_task_status_label(task),
            "activity_count": len(activities),
        }

    def _summary_values_from_task_map(self, task_map):
        tasks = self.env["project.task"].browse(list(task_map.keys()))
        rows = [self._row_values_from_task(task, task_map.get(task.id, [])) for task in tasks]
        due_dates = [activity.date_deadline for activities in task_map.values() for activity in activities if activity.date_deadline]
        return {
            "contract_amount": sum(row["contract_amount"] for row in rows),
            "paid_amount": sum(row["paid_amount"] for row in rows),
            "due_amount": sum(row["due_amount"] for row in rows),
            "planned_hours": sum(row["planned_hours"] for row in rows),
            "actual_hours": sum(row["actual_hours"] for row in rows),
            "due_date": min(due_dates) if due_dates else "",
            "status": "",
            "activity_count": sum(row["activity_count"] for row in rows),
        }

    def _summary_values_from_project_map(self, project_map):
        rows = [self._summary_values_from_task_map(task_map) for task_map in project_map.values()]
        return {
            "contract_amount": sum(row["contract_amount"] for row in rows),
            "paid_amount": sum(row["paid_amount"] for row in rows),
            "due_amount": sum(row["due_amount"] for row in rows),
            "planned_hours": sum(row["planned_hours"] for row in rows),
            "actual_hours": sum(row["actual_hours"] for row in rows),
            "status": "",
            "activity_count": sum(row["activity_count"] for row in rows),
        }

    def _summary_values_from_day_map(self, day_map):
        rows = [self._summary_values_from_project_map(project_map) for project_map in day_map.values()]
        return {
            "contract_amount": sum(row["contract_amount"] for row in rows),
            "paid_amount": sum(row["paid_amount"] for row in rows),
            "due_amount": sum(row["due_amount"] for row in rows),
            "planned_hours": sum(row["planned_hours"] for row in rows),
            "actual_hours": sum(row["actual_hours"] for row in rows),
            "status": "",
            "activity_count": sum(row["activity_count"] for row in rows),
        }

    def _render_task_section(self, months):
        row_data = {
            "count": defaultdict(int),
            "planned": defaultdict(float),
            "actual": defaultdict(float),
        }
        has_effective_hours = "effective_hours" in self.env["project.task"]._fields
        open_tasks = self._get_linked_tasks().filtered(lambda task: task.date_deadline and not task.stage_id.fold)
        for task in open_tasks:
            key = self._bucket_key(task.date_deadline, months)
            if not key:
                continue
            row_data["count"][key] += 1
            row_data["planned"][key] += task.planned_hours or 0.0
            row_data["actual"][key] += task.effective_hours if has_effective_hours else 0.0
        link_map = self._get_task_bucket_map(months, open_tasks)
        summary_html = self._render_section_table(
            "Task Overdues / Plan",
            months,
            [("count", "Tasks"), ("planned", "Planned Hrs"), ("actual", "Actual Hrs")],
            row_data,
            "Older than 1 Month",
            link_map=link_map,
        )
        return summary_html + self._render_task_detail_tables(months, open_tasks)

    def _render_activity_section(self, months):
        row_data = {"count": defaultdict(int)}
        for activity in self._get_linked_activities():
            state = getattr(activity, "state", False)
            if state == "done":
                continue
            key = self._bucket_key(activity.date_deadline, months)
            if key:
                row_data["count"][key] += 1
        return self._render_section_table(
            "Activity Overdues / Plan",
            months,
            [("count", "Activities")],
            row_data,
            "Older than 1 Month",
        )

    def _render_timesheet_section(self, months):
        task_ids = self._get_linked_tasks().ids
        analytic_model = self.env["account.analytic.line"].sudo()
        lines = analytic_model.search([("task_id", "in", task_ids)]) if task_ids else analytic_model.browse()
        month_keys = [month["key"] for month in months]
        planned_map = defaultdict(lambda: defaultdict(float))
        actual_map = defaultdict(lambda: defaultdict(float))
        employees = {}
        for task in self._get_linked_tasks().filtered(lambda task: task.user_id):
            key = self._bucket_key(task.date_deadline or date.today(), months)
            if not key:
                continue
            employee = task.user_id.employee_id
            if not employee:
                continue
            employees[employee.id] = employee.name
            planned_map[employee.id][key] += task.planned_hours or 0.0
        for line in lines.filtered(lambda line: line.employee_id and line.date):
            key = self._bucket_key(line.date, months)
            if not key:
                continue
            employees[line.employee_id.id] = line.employee_id.name
            actual_map[line.employee_id.id][key] += line.unit_amount or 0.0
        rows = []
        for employee_id, employee_name in sorted(employees.items(), key=lambda item: item[1] or ""):
            cells = []
            for month_key in month_keys:
                cells.append("<td>%s / %s</td>" % (
                    escape(str(round(planned_map[employee_id].get(month_key, 0.0), 2))),
                    escape(str(round(actual_map[employee_id].get(month_key, 0.0), 2))),
                ))
            rows.append("<tr><td><strong>%s</strong></td>%s<td>%s / %s</td></tr>" % (
                escape(employee_name),
                "".join(cells),
                escape(str(round(planned_map[employee_id].get("older", 0.0), 2))),
                escape(str(round(actual_map[employee_id].get("older", 0.0), 2))),
            ))
        if not rows:
            rows = ["<tr><td colspan='%s'>No timesheet planning data found.</td></tr>" % (len(months) + 2)]
        headers = "".join("<th>%s</th>" % escape(month["label"]) for month in months)
        return """
            <div class="o_form_label" style="font-size:18px; margin-bottom:12px;">Timesheet Overdues / Plan</div>
            <p style="margin-bottom:8px;">Each cell shows Planned Hrs / Actual Hrs by employee.</p>
            <table class="table table-sm table-bordered o_main_table">
                <thead><tr><th>Employee</th>%s<th>Older than 1 Month</th></tr></thead>
                <tbody>%s</tbody>
            </table>
        """ % (headers, "".join(rows))

    def _render_attendance_section(self, months):
        if "hr.attendance" not in self.env:
            return "<div class='o_form_label'>HR Attendance is not installed.</div>"
        task_users = self._get_linked_tasks().mapped("user_id.employee_id")
        attendance_model = self.env["hr.attendance"].sudo()
        attendances = attendance_model.search([("employee_id", "in", task_users.ids)]) if task_users else attendance_model.browse()
        row_data = defaultdict(lambda: defaultdict(float))
        employees = {}
        for attendance in attendances.filtered(lambda rec: rec.check_in and rec.employee_id):
            key = self._bucket_key(fields.Datetime.to_datetime(attendance.check_in).date(), months)
            if not key:
                continue
            employees[attendance.employee_id.id] = attendance.employee_id.name
            row_data[attendance.employee_id.id][key] += attendance.worked_hours or 0.0
        month_headers = "".join("<th>%s</th>" % escape(month["label"]) for month in months)
        rows = []
        for employee_id, employee_name in sorted(employees.items(), key=lambda item: item[1] or ""):
            cells = "".join("<td>%s</td>" % escape(str(round(row_data[employee_id].get(month["key"], 0.0), 2))) for month in months)
            rows.append("<tr><td><strong>%s</strong></td>%s<td>%s</td></tr>" % (
                escape(employee_name),
                cells,
                escape(str(round(row_data[employee_id].get("older", 0.0), 2))),
            ))
        if not rows:
            rows = ["<tr><td colspan='%s'>No attendance records found for linked employees.</td></tr>" % (len(months) + 2)]
        return """
            <div class="o_form_label" style="font-size:18px; margin-bottom:12px;">Attendance Overdues / Plan</div>
            <table class="table table-sm table-bordered o_main_table">
                <thead><tr><th>Employee</th>%s<th>Older than 1 Month</th></tr></thead>
                <tbody>%s</tbody>
            </table>
        """ % (month_headers, "".join(rows))
