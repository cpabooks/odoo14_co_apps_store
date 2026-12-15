# -*- coding: utf-8 -*-
from collections import OrderedDict
from html import escape

from odoo import _, api, fields, models


class ErpServiceTaskOverdueReport(models.TransientModel):
    _name = "erp.service.task.overdue.report"
    _description = "ERP Service Task Overdue Report"

    show_all_tasks = fields.Boolean(string="Expand All Tasks")
    wrap_lines = fields.Boolean(string="Wrap Lines")
    breakdown_html = fields.Html(string="Breakdown", sanitize=False, readonly=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        values["show_all_tasks"] = False
        values["wrap_lines"] = False
        return values

    @api.model
    def open_report_action(self):
        report = self.create({})
        report._compute_breakdown_html()
        return report.open_report()

    def open_report(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Task Overdue"),
            "res_model": "erp.service.task.overdue.report",
            "view_mode": "form",
            "view_id": self.env.ref("co_erp_tally.erp_service_task_overdue_report_view_form").id,
            "res_id": self.id,
            "target": "current",
        }

    def action_toggle_all_tasks(self):
        self.ensure_one()
        self.show_all_tasks = not self.show_all_tasks
        self._compute_breakdown_html()
        return self.open_report()

    def action_toggle_wrap_lines(self):
        self.ensure_one()
        self.wrap_lines = not self.wrap_lines
        self._compute_breakdown_html()
        return self.open_report()

    def action_refresh_report(self):
        self.ensure_one()
        self._compute_breakdown_html()
        return self.open_report()

    def action_open_overdue_tasks(self):
        self.ensure_one()
        action = self.env.ref("project.action_view_task").read()[0]
        action["name"] = _("Overdue Tasks")
        action["domain"] = self._get_overdue_task_domain()
        action["context"] = dict(self.env.context, group_by="project_id")
        return action

    def _get_overdue_task_domain(self):
        today = fields.Date.context_today(self)
        return [
            "|",
            ("service_contract_id", "!=", False),
            ("project_id.service_contract_id", "!=", False),
            ("stage_id.fold", "=", False),
            ("date_deadline", "!=", False),
            ("date_deadline", "<", today),
        ]

    def _compute_breakdown_html(self):
        has_effective_hours = "effective_hours" in self.env["project.task"]._fields
        currency = self.env.company.currency_id
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        prior_label = _("Prior to %s") % month_start.strftime("%b %Y").upper()

        for report in self:
            tasks = self.env["project.task"].search(self._get_overdue_task_domain(), order="date_deadline asc, project_id asc, id asc")
            grouped_by_month = OrderedDict()
            for task in tasks:
                due_date = task.date_deadline
                if due_date and due_date < month_start:
                    month_key = ("prior", prior_label)
                else:
                    month_key = (
                        due_date.strftime("%Y-%m") if due_date else "undated",
                        due_date.strftime("%b %Y").upper() if due_date else _("No Due Date"),
                    )
                grouped_by_month.setdefault(month_key, OrderedDict())
                project = task.project_id
                project_key = project.id or 0
                grouped_by_month[month_key].setdefault(project_key, {"project": project, "tasks": self.env["project.task"]})
                grouped_by_month[month_key][project_key]["tasks"] |= task

            report.breakdown_html = report._render_breakdown_html(grouped_by_month, currency, has_effective_hours)

    def _render_breakdown_html(self, grouped_by_month, currency, has_effective_hours):
        if not grouped_by_month:
            return """
                <div class="o_erp_service_overdue_wrap">
                    <p>No overdue open tasks were found for ERP service projects.</p>
                </div>
            """

        sections = [self._render_styles()]
        sections.append("<div class='o_erp_service_overdue_wrap'>")
        sections.append("<h2>Month Wise Task Breakdown</h2>")
        sections.append("<p class='o_overdue_help'>Only open overdue tasks are shown. Click a project row to expand its tasks.</p>")
        sections.append(self._render_header())

        for (_month_key, month_label), projects in grouped_by_month.items():
            sections.append("<div class='o_month_section'>")
            sections.append("<h3>%s</h3>" % escape(month_label))
            for project_data in projects.values():
                sections.append(self._render_project_block(project_data["project"], project_data["tasks"], currency, has_effective_hours))
            sections.append("</div>")

        sections.append("</div>")
        return "".join(sections)

    def _render_styles(self):
        white_space = "normal" if self.wrap_lines else "nowrap"
        return """
            <style>
                .o_erp_service_overdue_wrap {padding: 8px 0 16px 0; color: #d9d9d9; overflow-x: auto;}
                .o_erp_service_overdue_wrap h2 {margin: 0 0 8px 0; color: #e8d7c0;}
                .o_erp_service_overdue_wrap h3 {margin: 18px 0 8px 0; color: #f0dfcb;}
                .o_erp_service_overdue_wrap .o_overdue_help {margin: 0 0 14px 0; color: #bca98b;}
                .o_overdue_table_header, .o_overdue_row {
                    display: grid;
                    grid-template-columns: 2.2fr 2fr 1.8fr 2fr 1.2fr 1.2fr 1.2fr 1.2fr 1.1fr 1.1fr 1.3fr 1.5fr;
                    gap: 0;
                    align-items: stretch;
                }
                .o_overdue_table_header {
                    background: #2d3136;
                    color: #dbc4a7;
                    border: 1px solid #45484d;
                    font-weight: 600;
                }
                .o_overdue_table_header > div, .o_overdue_row > div {
                    padding: 10px 8px;
                    border-right: 1px solid #45484d;
                    word-break: break-word;
                    white-space: %s;
                }
                .o_overdue_table_header > div:last-child, .o_overdue_row > div:last-child {border-right: 0;}
                .o_project_details {
                    margin-bottom: 8px;
                    border: 1px solid #45484d;
                    background: #171819;
                }
                .o_project_details summary {
                    list-style: none;
                    cursor: pointer;
                    outline: none;
                }
                .o_project_details summary::-webkit-details-marker {display: none;}
                .o_project_details[open] summary .o_project_toggle:before {content: "\\25BE";}
                .o_project_details summary .o_project_toggle:before {content: "\\25B8";}
                .o_project_summary {background: #202327; color: #e2e2e2; font-weight: 700;}
                .o_project_summary > div {text-transform: uppercase;}
                .o_project_summary:hover {background: #262a2f;}
                .o_project_toggle {display: inline-block; width: 14px; margin-right: 6px;}
                .o_task_rows .o_overdue_row {
                    background: #111214;
                    color: #d7d7d7;
                    border-top: 1px solid #33373b;
                }
                .o_task_rows .o_overdue_row:nth-child(even) {background: #151719;}
                .o_task_name {display: inline-block; padding-left: 18px;}
                .o_num {text-align: right;}
                @media (max-width: 1400px) {
                    .o_overdue_table_header, .o_overdue_row {
                        min-width: 1520px;
                    }
                }
            </style>
        """ % white_space

    def _render_header(self):
        labels = [
            _("Task"),
            _("Project"),
            _("Project Center"),
            _("Scope"),
            _("Cont. Amount"),
            _("Yearly Amount"),
            _("Paid Amount"),
            _("Due Amount"),
            _("Planned Hrs"),
            _("Actual Hrs"),
            _("Due Date"),
            _("Assigned User"),
        ]
        return "<div class='o_overdue_table_header'>%s</div>" % "".join("<div>%s</div>" % escape(label) for label in labels)

    def _render_project_block(self, project, tasks, currency, has_effective_hours):
        tasks = tasks.sorted(key=lambda task: (task.date_deadline or fields.Date.today(), task.name or "", task.id))
        summary = self._prepare_project_summary(project, tasks, has_effective_hours)
        rows = [
            "<details class='o_project_details' %s>" % ("open='open'" if self.show_all_tasks else ""),
            "<summary>%s</summary>" % self._render_row(summary, is_project=True, currency=currency),
            "<div class='o_task_rows'>",
        ]
        for task in tasks:
            rows.append(self._render_row(self._prepare_task_row(task, has_effective_hours), is_project=False, currency=currency))
        rows.append("</div></details>")
        return "".join(rows)

    def _prepare_project_summary(self, project, tasks, has_effective_hours):
        contracts = tasks.mapped("service_contract_id")
        if project and project.service_contract_id:
            contracts |= project.service_contract_id
        contracts = contracts.filtered(lambda contract: contract)
        paid_amount = sum(contracts.mapped("billing_line_ids").filtered(lambda line: line.invoice_status == "paid").mapped("amount"))
        due_amount = sum(contracts.mapped("billing_line_ids").filtered(lambda line: line.invoice_status in ("draft", "open", "manual")).mapped("amount"))
        scopes = ", ".join(sorted({name for name in tasks.mapped("contract_scope_id.name") if name})) or "-"
        users = ", ".join(sorted({name for name in tasks.mapped("user_id.name") if name})) or "-"
        due_dates = [due_date for due_date in tasks.mapped("date_deadline") if due_date]
        return {
            "task": _("%s task(s)") % len(tasks),
            "project": project.display_name if project else _("No Project"),
            "project_center": self._get_project_center(project),
            "scope": scopes,
            "contract_amount": sum(contracts.mapped("contract_amount")),
            "yearly_amount": sum(contracts.mapped("yearly_amount")),
            "paid_amount": paid_amount,
            "due_amount": due_amount,
            "planned_hours": sum(tasks.mapped("planned_hours")),
            "actual_hours": sum(tasks.mapped("effective_hours")) if has_effective_hours else 0.0,
            "due_date": min(due_dates).strftime("%Y-%m-%d") if due_dates else "-",
            "assigned_user": users,
        }

    def _prepare_task_row(self, task, has_effective_hours):
        contract = task.service_contract_id or task.project_id.service_contract_id
        paid_amount = sum(contract.billing_line_ids.filtered(lambda line: line.invoice_status == "paid").mapped("amount")) if contract else 0.0
        due_amount = sum(contract.billing_line_ids.filtered(lambda line: line.invoice_status in ("draft", "open", "manual")).mapped("amount")) if contract else 0.0
        scope = task.contract_scope_id.display_name or "-"
        if scope == "-" and contract and contract.contract_scope_id:
            scope = contract.contract_scope_id.display_name
        return {
            "task": task.display_name or "-",
            "project": task.project_id.display_name or "-",
            "project_center": self._get_project_center(task.project_id),
            "scope": scope,
            "contract_amount": contract.contract_amount if contract else 0.0,
            "yearly_amount": contract.yearly_amount if contract else 0.0,
            "paid_amount": paid_amount,
            "due_amount": due_amount,
            "planned_hours": task.planned_hours or 0.0,
            "actual_hours": task.effective_hours if has_effective_hours else 0.0,
            "due_date": task.date_deadline.strftime("%Y-%m-%d") if task.date_deadline else "-",
            "assigned_user": task.user_id.name or "-",
        }

    def _render_row(self, row, is_project, currency):
        task_label = row["task"]
        if is_project:
            task_label = "<span class='o_project_toggle'></span>%s" % escape(task_label)
        else:
            task_label = "<span class='o_task_name'>%s</span>" % escape(task_label)

        columns = [
            task_label,
            escape(row["project"]),
            escape(row["project_center"]),
            escape(row["scope"]),
            self._format_money(row["contract_amount"], currency),
            self._format_money(row["yearly_amount"], currency),
            self._format_money(row["paid_amount"], currency),
            self._format_money(row["due_amount"], currency),
            self._format_hours(row["planned_hours"]),
            self._format_hours(row["actual_hours"]),
            escape(row["due_date"]),
            escape(row["assigned_user"]),
        ]
        classes = ["", "", "", "", "o_num", "o_num", "o_num", "o_num", "o_num", "o_num", "", ""]
        return "<div class='o_overdue_row %s'>%s</div>" % (
            "o_project_summary" if is_project else "",
            "".join("<div class='%s'>%s</div>" % (css_class, value) for css_class, value in zip(classes, columns)),
        )

    def _get_project_center(self, project):
        if not project:
            return "-"
        analytic = getattr(project, "analytic_account_id", False)
        return analytic.display_name if analytic else "-"

    def _format_money(self, amount, currency):
        amount = amount or 0.0
        symbol = currency.symbol or currency.name or ""
        return "%s %0.2f" % (escape(symbol), amount) if symbol else "%0.2f" % amount

    def _format_hours(self, value):
        return "%0.2f" % (value or 0.0)
