# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape
from odoo.tools.misc import format_date


class ErpServiceDashboard(models.TransientModel):
    _name = "erp.service.dashboard"
    _description = "My Activity Dashboard"
    _rec_name = "name"

    @api.model
    def _default_assigned_users(self):
        return self.env.user

    name = fields.Char(default=lambda self: _("My Activity Dashboard"), readonly=True)
    total_profiles = fields.Integer(readonly=True)
    total_contracts = fields.Integer(readonly=True)
    active_contracts = fields.Integer(readonly=True)
    expiring_profiles = fields.Integer(readonly=True)
    open_billing_lines = fields.Integer(readonly=True)
    overdue_billing_lines = fields.Integer(readonly=True)
    monthly_revenue_value = fields.Monetary(readonly=True, currency_field="currency_id")
    quarterly_revenue_value = fields.Monetary(readonly=True, currency_field="currency_id")
    yearly_contract_value = fields.Monetary(readonly=True, currency_field="currency_id")
    open_tasks = fields.Integer(readonly=True)
    running_projects = fields.Integer(readonly=True)
    currency_id = fields.Many2one("res.currency", readonly=True)
    wrap_lines = fields.Boolean(string="Wrap Lines", default=True)
    assigned_scope = fields.Selection(
        [
            ("selected", "Selected Users"),
            ("all", "All Users"),
        ],
        string="Scope",
        default="selected",
    )
    assigned_user_ids = fields.Many2many(
        "res.users",
        "erp_service_dashboard_res_users_rel",
        "erp_service_dashboard_id",
        "res_users_id",
        string="Assigned To",
        default=_default_assigned_users,
    )
    dashboard_user_id = fields.Many2one(
        "res.users",
        string="Change User",
        default=lambda self: self.env.user,
    )
    my_task_html = fields.Html(sanitize=False, readonly=True)
    dashboard_user_bar_html = fields.Html(sanitize=False, readonly=True)
    live_projects_html = fields.Html(sanitize=False, readonly=True)
    my_task_sort = fields.Selection(
        [
            ("due", "By Due Date"),
            ("tid", "By TID"),
        ],
        string="My Task sort",
        default="due",
    )
    project_dashboard_html = fields.Html(sanitize=False, readonly=True)
    activity_status_html = fields.Html(sanitize=False, readonly=True)
    messaging_board_html = fields.Html(sanitize=False, readonly=True)
    timesheet_dashboard_html = fields.Html(sanitize=False, readonly=True)
    vtr_dashboard_html = fields.Html(sanitize=False, readonly=True)
    vtf_dashboard_html = fields.Html(sanitize=False, readonly=True)
    stagger_matrix_html = fields.Html(sanitize=False, readonly=True)
    attachment_dashboard_html = fields.Html(sanitize=False, readonly=True)
    all_activity_dashboard_html = fields.Html(sanitize=False, readonly=True)
    all_activity_total = fields.Integer(readonly=True)
    all_activity_overdue = fields.Integer(readonly=True)
    all_activity_done = fields.Integer(readonly=True)
    all_activity_users = fields.Integer(readonly=True)
    all_activity_companies = fields.Integer(readonly=True)
    # DB may still have print_date NOT NULL from an old schema; keep a default so create({}) works.
    print_date = fields.Date(default=fields.Date.context_today)
    print_preview_html = fields.Html(sanitize=False, readonly=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        values.update({
            "name": self.env.context.get("default_name") or _("My Activity Dashboard"),
            "currency_id": self.env.company.currency_id.id,
            "assigned_scope": "selected",
            "assigned_user_ids": [(6, 0, [self.env.user.id])],
            "dashboard_user_id": self.env.user.id,
            "print_date": fields.Date.context_today(self),
        })
        return values

    @api.model_create_multi
    def create(self, vals_list):
        today = fields.Date.context_today(self)
        for vals in vals_list:
            vals.setdefault("name", _("My Activity Dashboard"))
            vals.setdefault("print_date", today)
            if vals.get("assigned_scope", "selected") != "all" and not vals.get("dashboard_user_id"):
                vals["dashboard_user_id"] = self.env.user.id
            if vals.get("assigned_scope", "selected") == "selected" and not vals.get("assigned_user_ids"):
                uid = vals.get("dashboard_user_id") or self.env.user.id
                vals["assigned_user_ids"] = [(6, 0, [uid])]
        records = super().create(vals_list)
        for record in records.filtered(lambda dashboard: dashboard.assigned_scope == "selected" and not dashboard.assigned_user_ids):
            record.assigned_user_ids = [(6, 0, [self.env.user.id])]
        records._refresh_project_dashboard_html()
        return records

    def write(self, vals):
        if vals.get("dashboard_user_id"):
            vals = dict(vals)
            vals["assigned_scope"] = "selected"
            vals["assigned_user_ids"] = [(6, 0, [vals["dashboard_user_id"]])]
        result = super().write(vals)
        if {"assigned_scope", "assigned_user_ids", "wrap_lines", "my_task_sort", "dashboard_user_id"} & set(vals):
            self._refresh_project_dashboard_html()
        return result

    @api.onchange("assigned_scope", "assigned_user_ids")
    def _onchange_dashboard_filters(self):
        if self.assigned_scope == "selected" and not self.assigned_user_ids:
            self.assigned_user_ids = self.env.user
        self._refresh_project_dashboard_html()

    def action_refresh_dashboard(self):
        self.ensure_one()
        if self.assigned_scope == "selected" and not self.assigned_user_ids:
            self.assigned_user_ids = self.env.user
        self._refresh_project_dashboard_html()
        return {
            "type": "ir.actions.act_window",
            "name": _("My Activity Dashboard"),
            "res_model": self._name,
            "view_mode": "form",
            "view_id": self.env.ref("co_erp_tally.erp_service_dashboard_view_form").id,
            "res_id": self.id,
            "target": "current",
        }

    def action_toggle_wrap_lines(self):
        self.ensure_one()
        self.wrap_lines = not self.wrap_lines
        return self.action_refresh_dashboard()

    def action_create_activity(self):
        self.ensure_one()
        users = self._selected_users()
        assignee = users[:1] if len(users) == 1 else self.env.user
        ctx = dict(
            self.env.context,
            default_user_id=assignee.id,
        )
        action = self.env.ref("mail.mail_activity_action_my_activities", raise_if_not_found=False)
        if action:
            vals = action.read()[0]
            vals.update({
                "view_mode": "form",
                "views": [(False, "form")],
                "target": "current",
                "context": ctx,
            })
            return vals
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Activity"),
            "res_model": "mail.activity",
            "view_mode": "form",
            "target": "current",
            "context": ctx,
        }

    def _dashboard_assignee(self):
        self.ensure_one()
        users = self._selected_users()
        return users[:1] if len(users) == 1 else self.env.user

    def action_create_project(self):
        self.ensure_one()
        assignee = self._dashboard_assignee()
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Project"),
            "res_model": "project.project",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": dict(self.env.context, default_user_id=assignee.id),
        }

    def action_create_task(self):
        self.ensure_one()
        assignee = self._dashboard_assignee()
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Task"),
            "res_model": "project.task",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": dict(self.env.context, default_user_id=assignee.id),
        }

    def action_create_ticket(self):
        self.ensure_one()
        if "helpdesk.ticket" not in self.env:
            raise UserError(_("Helpdesk app is not installed in this database."))
        assignee = self._dashboard_assignee()
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Ticket"),
            "res_model": "helpdesk.ticket",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": dict(self.env.context, default_user_id=assignee.id),
        }

    def _user_caption(self):
        self.ensure_one()
        if self.assigned_scope == "all":
            return _("All Users")
        users = self._selected_users()
        if not users:
            return _("No User")
        return ", ".join(users.mapped("display_name"))

    def _role_tasks_for_dashboard(self):
        """Tasks this dashboard user works, checks, or approves."""
        self.ensure_one()
        Task = self.env["project.task"].with_context(active_test=False).sudo()
        if self.assigned_scope == "all":
            return Task.search([("active", "=", True)], order="date_deadline asc,id desc")
        user_ids = self._selected_user_ids()
        if not user_ids:
            return Task.browse()
        tasks = Task.search([
            ("active", "=", True),
            "|", "|", "|",
            ("user_id", "in", user_ids),
            ("erp_process_by_id", "in", user_ids),
            ("erp_checked_by_id", "in", user_ids),
            ("erp_approved_by_id", "in", user_ids),
        ], order="date_deadline asc,id desc")
        return tasks.filtered(lambda task: not task.stage_id or not task.stage_id.fold)

    def _get_dashboard_activities(self):
        self.ensure_one()
        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        domain = []
        user_ids = self._selected_user_ids()
        if self.assigned_scope != "all" and user_ids:
            # My Activities: only rows Assigned To the selected dashboard user.
            domain = [("user_id", "in", user_ids)]
        return Activity.search(domain, order="date_deadline asc,id desc")

    def _get_dashboard_tasks(self):
        self.ensure_one()
        tasks = self._role_tasks_for_dashboard()
        activity_tasks = self.env["project.task"]
        for activity in self._get_dashboard_activities():
            if getattr(activity, "erp_task_id", False):
                activity_tasks |= activity.erp_task_id
            elif activity.res_model == "project.task" and activity.res_id:
                activity_tasks |= self.env["project.task"].browse(activity.res_id)
            elif getattr(activity, "task_id", False):
                activity_tasks |= activity.task_id
        return (tasks | activity_tasks).exists()

    def _get_dashboard_projects(self):
        """Projects that have a task or activity for the selected user. Manager alone is not enough."""
        self.ensure_one()
        projects = self._get_dashboard_tasks().mapped("project_id")
        Project = self.env["project.project"].sudo()
        Task = self.env["project.task"].sudo()
        for activity in self._get_dashboard_activities():
            project = Project.browse()
            if "project_id" in activity._fields and activity.project_id:
                project = activity.project_id
            elif activity.res_model == "project.project" and activity.res_id:
                project = Project.browse(activity.res_id)
            elif getattr(activity, "erp_task_id", False):
                project = activity.erp_task_id.project_id
            elif activity.res_model == "project.task" and activity.res_id:
                project = Task.browse(activity.res_id).project_id
            if project:
                projects |= project
        return projects.exists()

    def _get_dashboard_contracts(self):
        self.ensure_one()
        Contract = self.env["erp.service.contract"].with_context(active_test=False).sudo()
        domain = []
        user_ids = self._selected_user_ids()
        if self.assigned_scope != "all" and user_ids:
            domain.append(("assigned_user_id", "in", user_ids))
        contracts = Contract.search(domain, order="id desc")
        task_contracts = self._get_dashboard_tasks().mapped("service_contract_id")
        return (contracts | task_contracts).exists()

    def _get_dashboard_billing_lines(self):
        self.ensure_one()
        Line = self.env["erp.service.contract.line"].with_context(active_test=False).sudo()
        contracts = self._get_dashboard_contracts()
        if not contracts:
            return Line.browse()
        return Line.search([("contract_id", "in", contracts.ids)], order="invoice_due_date asc,id desc")

    def _format_money(self, amount):
        self.ensure_one()
        currency = self.currency_id or self.env.company.currency_id
        return html_escape(currency.symbol and ("%s %.2f" % (currency.symbol, amount or 0.0)) or ("%.2f" % (amount or 0.0)))

    def _compact_money(self, amount):
        amount = amount or 0.0
        currency = self.currency_id or self.env.company.currency_id
        symbol = currency.symbol or ""
        if abs(amount) >= 1000000:
            return "%s%.1fM" % (symbol, amount / 1000000.0)
        if abs(amount) >= 1000:
            return "%s%.1fK" % (symbol, amount / 1000.0)
        return "%s%.0f" % (symbol, amount)

    def _format_dashboard_short_date(self, value):
        self.ensure_one()
        if not value:
            return "-"
        date_value = fields.Date.to_date(value)
        if not date_value:
            return "-"
        return format_date(self.env, date_value, date_format="MMM d")

    def _clean_paid_amount(self, paid_amount, amount_total):
        paid_amount = paid_amount or 0.0
        amount_total = amount_total or 0.0
        if paid_amount and amount_total and abs(paid_amount - amount_total) < 0.000001:
            return 0.0
        return paid_amount

    def _task_paid_amount(self, task, amount_total=False):
        amount_total = amount_total if amount_total is not False else (task.service_amount or getattr(task, "amount", 0.0) or 0.0)
        return self._clean_paid_amount(task.service_amount_paid or getattr(task, "amount_paid", 0.0) or 0.0, amount_total)

    def _record_url(self, model, record_id):
        return "/web#id=%s&model=%s&view_type=form" % (record_id, model)

    def _list_url(self, model):
        return "/web#model=%s&view_type=list" % model

    def _bar_html(self, label, value, total, color):
        percent = 0.0 if not total else max(min((value or 0.0) * 100.0 / total, 100.0), 0.0)
        return (
            "<div class='o_erp_project_bar_row'><span>%s</span>"
            "<div class='o_erp_project_bar'><i style='width:%.2f%%;background:%s;'></i></div>"
            "<strong>%s</strong></div>"
        ) % (html_escape(label), percent, html_escape(color), self._format_money(value))

    def _live_project_closed_names(self):
        return {"closed", "done", "cancelled", "canceled"}

    def _project_is_live(self, project):
        if not project.active:
            return False
        if "is_sample_data" in project._fields and project.is_sample_data:
            return False
        state = project.project_state_id
        if state and (state.name or "").strip().lower() in self._live_project_closed_names():
            return False
        return True

    def _get_live_projects(self):
        self.ensure_one()
        projects = self._get_dashboard_projects().filtered(lambda project: self._project_is_live(project))
        return projects.sorted(key=lambda project: ((project.name or "").lower(), project.id))

    def _build_dashboard_user_bar_html(self):
        self.ensure_one()
        users = self.env["res.users"].sudo().search([("share", "=", False), ("active", "=", True)], order="name")
        show_all = self.assigned_scope == "all"
        current_id = False if show_all else (self.dashboard_user_id.id or self.env.user.id)
        options = ["<option value='all'%s>All</option>" % (" selected='selected'" if show_all else "")]
        for user in users:
            selected = " selected='selected'" if (not show_all and user.id == current_id) else ""
            options.append(
                "<option value='%s'%s>%s</option>" % (user.id, selected, html_escape(user.name or user.login or ""))
            )
        return """
            <div class="o_erp_dashboard_user_bar">
                <label>Change User</label>
                <select class="o_erp_dashboard_user_select" data-dashboard-id="%s">%s</select>
                <div class="o_erp_gs_wrap">
                    <input type="search" class="o_erp_global_search" autocomplete="off"
                           placeholder="Search all tabs (keyword: project, task, customer, TID...)"/>
                    <span class="o_erp_gs_info"></span>
                </div>
            </div>
        """ % (self.id or 0, "".join(options))

    def _project_due_date(self, project):
        if "date" in project._fields and project.date:
            return fields.Date.to_date(project.date)
        open_tasks = project.task_ids.filtered(
            lambda task: task.active and not task.stage_id.fold and task.date_deadline
        )
        dates = open_tasks.mapped("date_deadline")
        return min(dates) if dates else False

    def _build_live_projects_html(self):
        self.ensure_one()
        projects = self._get_live_projects()
        user_ids = set(self._selected_user_ids())
        grouped = {key: [] for key, _label in self._due_bucket_labels()}
        for project in projects:
            grouped[self._due_bucket_key(self._project_due_date(project))].append(project)
        grouped_rows = {}
        for key, _label in self._due_bucket_labels():
            bucket = sorted(
                grouped[key],
                key=lambda project: (self._project_due_date(project) or fields.Date.context_today(self), project.id or 0),
            )
            rows = []
            for index, project in enumerate(bucket, start=1):
                customer = project.partner_id.display_name if project.partner_id else "-"
                state = project.project_state_id.name if project.project_state_id else "-"
                manager = project.user_id.display_name if project.user_id else "-"
                cpt = project.service_contract_id.display_name if project.service_contract_id else ""
                open_tasks = project.task_ids.filtered(
                    lambda task, ids=user_ids: task.active and (not task.stage_id or not task.stage_id.fold) and (
                        not ids
                        or task.user_id.id in ids
                        or ("erp_process_by_id" in task._fields and task.erp_process_by_id.id in ids)
                        or ("erp_checked_by_id" in task._fields and task.erp_checked_by_id.id in ids)
                        or ("erp_approved_by_id" in task._fields and task.erp_approved_by_id.id in ids)
                    )
                )
                due = self._project_due_date(project)
                rows.append(
                    "<tr><td>%s</td><td><a href='%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (
                        index,
                        self._record_url("project.project", project.id),
                        html_escape(project.display_name or project.name or "-"),
                        html_escape(customer),
                        html_escape(cpt or "-"),
                        html_escape(state),
                        html_escape(manager),
                        len(open_tasks),
                        html_escape(self._format_dashboard_short_date(due) if due else "-"),
                        self._aging_days(due),
                    )
                )
            grouped_rows[key] = rows
        return self._render_due_bucket_table(
            "My Projects",
            "project(s)",
            "<th>Sr.</th><th>Project</th><th>Customer</th><th>CPT</th><th>State</th><th>Manager</th><th>Open Tasks</th><th>Due Date</th><th>Aging Days</th>",
            grouped_rows,
            9,
        )

    def _refresh_project_dashboard_html(self):
        for dashboard in self:
            bar = dashboard._build_dashboard_user_bar_html()
            dashboard._refresh_summary_metrics()
            dashboard.project_dashboard_html = dashboard._build_project_dashboard_html()
            dashboard.dashboard_user_bar_html = bar
            dashboard.my_task_html = dashboard._build_my_task_html()
            dashboard.live_projects_html = dashboard._build_live_projects_html()
            dashboard.activity_status_html = dashboard._build_activity_status_html()
            dashboard.messaging_board_html = dashboard._build_messaging_board_html()
            dashboard.timesheet_dashboard_html = dashboard._build_timesheet_dashboard_html()
            dashboard.vtr_dashboard_html = dashboard._build_vtr_dashboard_html()
            dashboard.vtf_dashboard_html = dashboard._build_vtf_dashboard_html()
            dashboard.stagger_matrix_html = dashboard._build_stagger_matrix_html()
            dashboard.attachment_dashboard_html = dashboard._build_my_dt_html()
            dashboard.all_activity_dashboard_html = dashboard._build_all_activity_dashboard_html()

    def _refresh_summary_metrics(self):
        for dashboard in self:
            contracts = dashboard._get_dashboard_contracts()
            billing_lines = dashboard._get_dashboard_billing_lines()
            tasks = dashboard._get_dashboard_tasks()
            projects = dashboard._get_dashboard_projects()
            dashboard.total_profiles = len(contracts)
            dashboard.total_contracts = len(contracts)
            dashboard.active_contracts = len(contracts.filtered("active"))
            dashboard.expiring_profiles = len(contracts.filtered(lambda contract: contract.active and contract.is_expiring_soon))
            dashboard.open_billing_lines = len(billing_lines.filtered(lambda line: line.invoice_status in ("draft", "open", "manual")))
            dashboard.overdue_billing_lines = len(billing_lines.filtered(lambda line: line.invoice_due_date and line.invoice_due_date < fields.Date.context_today(dashboard) and line.invoice_status in ("draft", "open", "manual")))
            dashboard.monthly_revenue_value = sum(contracts.filtered(lambda contract: contract.active and contract.invoice_frequency == "monthly").mapped("invoice_value"))
            dashboard.quarterly_revenue_value = sum(contracts.filtered(lambda contract: contract.active and contract.invoice_frequency == "quarterly").mapped("invoice_value"))
            dashboard.yearly_contract_value = sum(contracts.filtered("active").mapped("yearly_amount"))
            dashboard.open_tasks = len(tasks.filtered(lambda task: not task.stage_id.fold))
            dashboard.running_projects = len(projects.filtered("active"))

    def _sorted_my_tasks(self):
        self.ensure_one()
        tasks = self._get_dashboard_tasks().filtered(lambda task: not task.stage_id.fold)
        if (self.my_task_sort or "due") == "tid":
            # Latest created / highest TID first
            return tasks.sorted(
                key=lambda task: (
                    -(task.id or 0),
                    (task.task_seq or "") if "task_seq" in task._fields else "",
                )
            )
        # Due date ascending (empty due dates last)
        today = fields.Date.context_today(self)

        def _due_key(task):
            due = task.date_deadline
            return (0 if due else 1, due or today, task.id or 0)

        return tasks.sorted(key=_due_key)

    def _get_my_task_status_data(self):
        """Club open tasks like Activity Status: Overdue / Today / Tomorrow / This Week."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        tomorrow = today + relativedelta(days=1)
        week_end = today + relativedelta(days=7)
        tasks = self._get_dashboard_tasks().filtered(lambda task: not task.stage_id.fold)
        grouped = {"overdue": [], "today": [], "tomorrow": [], "week": [], "later": [], "nodue": []}
        for task in tasks:
            due = task.date_deadline
            if not due:
                grouped["nodue"].append(task)
            elif due < today:
                grouped["overdue"].append(task)
            elif due == today:
                grouped["today"].append(task)
            elif due == tomorrow:
                grouped["tomorrow"].append(task)
            elif due <= week_end:
                grouped["week"].append(task)
            else:
                grouped["later"].append(task)
        labels = [
            ("overdue", "Overdue"),
            ("today", "Today"),
            ("tomorrow", "Tomorrow"),
            ("week", "This Week"),
            ("later", "Later"),
            ("nodue", "No Due Date"),
        ]
        data = []
        for key, label in labels:
            bucket = sorted(
                grouped[key],
                key=lambda record: (record.date_deadline or today, record.id or 0),
            )
            data.append({"key": key, "label": label, "tasks": bucket})
        return data

    def _task_aging_days(self, task):
        return self._aging_days(task.date_deadline)

    def _aging_days(self, due):
        if not due:
            return 0
        due = fields.Date.to_date(due)
        if not due:
            return 0
        return (fields.Date.context_today(self) - due).days

    def _due_bucket_key(self, due):
        today = fields.Date.context_today(self)
        if not due:
            return "nodue"
        due = fields.Date.to_date(due)
        if not due:
            return "nodue"
        if due < today:
            return "overdue"
        if due == today:
            return "today"
        if due == today + relativedelta(days=1):
            return "tomorrow"
        if due <= today + relativedelta(days=7):
            return "week"
        # This Month, then the next 3 months one by one, then Later (Abdus 2026-12-03).
        if (due.year, due.month) == (today.year, today.month):
            return "month"
        for offset in (1, 2, 3):
            month = today + relativedelta(months=offset)
            if (due.year, due.month) == (month.year, month.month):
                return "month_%s" % offset
        return "later"

    def _due_bucket_labels(self):
        today = fields.Date.context_today(self)
        months = tuple(
            ("month_%s" % offset, (today + relativedelta(months=offset)).strftime("%B"))
            for offset in (1, 2, 3)
        )
        return (
            ("overdue", "Overdue"),
            ("today", "Today"),
            ("tomorrow", "Tomorrow"),
            ("week", "This Week"),
            ("month", "This Month"),
        ) + months + (
            ("later", "Later"),
            ("nodue", "No Due Date"),
        )

    def _render_due_bucket_table(self, title, count_label, header_html, grouped_rows, colspan):
        """Same Overdue / Today / This Week clubs as My Task."""
        sections = []
        for key, label in self._due_bucket_labels():
            rows = grouped_rows.get(key) or []
            open_attr = ' open="open"' if key in ("overdue", "today") else ""
            body = "".join(rows) or ("<tr><td colspan='%s'>No records.</td></tr>" % colspan)
            sections.append("""
                <tr><td colspan="%s" style="padding:0;">
                    <details%s>
                        <summary class="o_erp_due_bucket_summary" style="list-style:none;cursor:pointer;background:#20485b !important;color:#ffffff !important;padding:8px 10px;">
                            <span style="color:#ffffff !important;font-weight:700;">%s</span><span style="color:#ffffff !important;"> - %s %s</span>
                        </summary>
                        <table class="table table-sm table-bordered mb-0 o_erp_dash_bucket_inner">
                            <thead><tr>%s</tr></thead>
                            <tbody>%s</tbody>
                        </table>
                    </details>
                </td></tr>
            """ % (
                colspan,
                open_attr,
                html_escape(label),
                len(rows),
                html_escape(count_label),
                header_html,
                body,
            ))
        return """
            <div class="o_erp_activity_status_box o_erp_dash_bucket_box" style="margin-bottom:22px; padding:14px; border:1px solid #456; background:#f7fbfb;">
                <div class="o_form_label" style="font-size:18px; margin-bottom:8px;">%s</div>
                <div style="margin-bottom:10px;"><strong>Assigned To:</strong> %s</div>
                <style>
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_table { width:100%%; table-layout:fixed; }
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_inner th,
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_inner td { vertical-align:top; padding:4px 6px; font-size:12px; color:#0f172a !important; background:#fff !important; }
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_inner thead th { color:#0f172a !important; background:#e2e8f0 !important; font-weight:700; }
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_inner a { color:#075985 !important; }
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_inner td { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dash_bucket_box .o_erp_dash_bucket_inner th,
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dash_bucket_box .o_erp_dash_bucket_inner td { color:#f8fafc !important; background:#0f172a !important; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dash_bucket_box .o_erp_dash_bucket_inner thead th { color:#f8fafc !important; background:#1e293b !important; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dash_bucket_box .o_erp_dash_bucket_inner a { color:#7dd3fc !important; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dash_bucket_box summary,
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dash_bucket_box summary strong { color:#fff !important; }
                </style>
                <table class="table table-sm table-bordered o_erp_dash_bucket_table">
                    <tbody>%s</tbody>
                </table>
            </div>
        """ % (
            html_escape(title),
            html_escape(self._user_caption()),
            "".join(sections),
        )

    def _render_my_task_action_buttons(self, task):
        return """
            <div class='o_erp_row_actions'>
                <button type='button' class='o_erp_row_action_toggle'>...</button>
                <div class='o_erp_row_action_menu'>
                    <a href='%s'>Edit</a>
                    <button type='button' data-erp-action='done'>Done</button>
                    <button type='button' class='o_erp_delete_button' data-erp-action='delete'>Delete</button>
                </div>
            </div>
        """ % self._record_url("project.task", task.id)

    def _build_my_task_html(self):
        self.ensure_one()
        data = self._get_my_task_status_data()
        rows = []
        for day in data:
            day_rows = []
            open_attr = ' open="open"' if day.get("key") in ("overdue", "today") else ""
            for index, task in enumerate(day["tasks"], start=1):
                tid = ""
                if "task_seq" in task._fields and task.task_seq:
                    tid = task.task_seq
                else:
                    tid = "T-%s" % task.id
                name = html_escape(task.display_name or task.name or "-")
                url = self._record_url("project.task", task.id)
                stage = html_escape(task.stage_id.name if task.stage_id else "-")
                project = html_escape(task.project_id.display_name if task.project_id else "-")
                due = html_escape(self._format_dashboard_short_date(task.date_deadline) if task.date_deadline else "-")
                aging = self._task_aging_days(task)
                day_rows.append("""
                    <tr class="o_erp_dashboard_my_task_row" data-task-id="%s">
                        <td class="o_erp_col_sr">%s</td>
                        <td class="o_erp_col_pick"><input type="checkbox" class="o_erp_my_task_pick" value="%s"/></td>
                        <td class="o_erp_col_ref">%s</td>
                        <td class="o_erp_col_activity"><a href="%s">%s</a></td>
                        <td class="o_erp_col_status">%s</td>
                        <td class="o_erp_col_project">%s</td>
                        <td class="o_erp_col_due">%s</td>
                        <td class="o_erp_col_age">%s</td>
                        <td class="o_erp_actions_cell">%s</td>
                    </tr>
                """ % (
                    task.id,
                    index,
                    task.id,
                    html_escape(tid),
                    url,
                    name,
                    stage,
                    project,
                    due,
                    aging,
                    self._render_my_task_action_buttons(task),
                ))
            rows.append("""
                <tr><td colspan="9" style="padding:0;">
                    <details%s>
                        <summary class="o_erp_due_bucket_summary" style="list-style:none;cursor:pointer;background:#20485b !important;color:#ffffff !important;padding:8px 10px;">
                            <span style="color:#ffffff !important;font-weight:700;">%s</span><span style="color:#ffffff !important;"> - %s task(s)</span>
                        </summary>
                        <table class="table table-sm table-bordered mb-0">
                            <colgroup>
                                <col style="width:3%%;"/>
                                <col style="width:4%%;"/>
                                <col style="width:12%%;"/>
                                <col style="width:24%%;"/>
                                <col style="width:12%%;"/>
                                <col style="width:16%%;"/>
                                <col style="width:10%%;"/>
                                <col style="width:6%%;"/>
                                <col style="width:13%%;"/>
                            </colgroup>
                            <thead>
                                <tr>
                                    <th>Sr.</th>
                                    <th><input type="checkbox" class="o_erp_my_task_pick_all"/></th>
                                    <th>TID</th>
                                    <th>Task</th>
                                    <th>Status</th>
                                    <th>Project</th>
                                    <th>Due Date</th>
                                    <th>Aging Days</th>
                                    <th class="o_erp_actions_cell">Action</th>
                                </tr>
                            </thead>
                            <tbody>%s</tbody>
                        </table>
                    </details>
                </td></tr>
            """ % (
                open_attr,
                html_escape(day["label"]),
                len(day["tasks"]),
                "".join(day_rows) or "<tr><td colspan='9'>No tasks.</td></tr>",
            ))
        return """
            <div class="o_erp_my_task_box o_erp_activity_status_box" style="margin-bottom:22px; padding:14px; border:1px solid #456; background:#f7fbfb;">
                <div style="display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:8px;">
                    <div class="o_form_label" style="font-size:18px; margin-bottom:0;">My Task</div>
                    <div style="display:flex; gap:8px; align-items:center;">
                        <button type="button" class="o_erp_activity_wrap_toggle o_erp_activity_wrap_button">Wrap</button>
                        <button type="button" class="o_erp_activity_wrap_toggle o_erp_activity_unwrap_button">Unwrap</button>
                        <button type="button" class="o_erp_activity_wrap_toggle o_erp_activity_done_selected">Done</button>
                        <button type="button" class="o_erp_activity_wrap_toggle o_erp_activity_delete_selected">Delete</button>
                    </div>
                </div>
                <div style="margin-bottom:10px;"><strong>Assigned To:</strong> %s</div>
                <style>
                    .o_erp_my_task_box .o_erp_activity_wrap_toggle { border:1px solid #385266; background:#0f1a22; color:#dbe7f0; padding:4px 10px; border-radius:4px; font-size:11px; font-weight:700; }
                    .o_erp_my_task_box .o_erp_activity_wrap_toggle:hover { background:#1183b5; color:#fff; }
                    .o_erp_my_task_box .o_erp_activity_done_selected { background:#14532d; border-color:#166534; }
                    .o_erp_my_task_box .o_erp_activity_done_selected:hover { background:#16a34a; color:#fff; }
                    .o_erp_my_task_box .o_erp_activity_delete_selected { background:#4a1616; border-color:#7a2a2a; }
                    .o_erp_my_task_box .o_erp_activity_delete_selected:hover { background:#b42318; color:#fff; }
                    .o_erp_dashboard_my_task_table { width:100%%; table-layout:fixed; }
                    .o_erp_dashboard_my_task_table th,
                    .o_erp_dashboard_my_task_table td { vertical-align:top; padding:4px 6px; font-size:12px; color:#0f172a; background:#fff; }
                    .o_erp_dashboard_my_task_table thead th { color:#0f172a !important; background:#e2e8f0 !important; font-weight:700; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dashboard_my_task_table th,
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dashboard_my_task_table td { color:#dbe3ee; background:transparent; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dashboard_my_task_table thead th { color:#f8fafc !important; background:#1e293b !important; }
                    .o_erp_dashboard_my_task_table th:not(.o_erp_actions_cell),
                    .o_erp_dashboard_my_task_table td:not(.o_erp_actions_cell) { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
                    .o_erp_dashboard_my_task_table .o_erp_col_activity,
                    .o_erp_dashboard_my_task_table .o_erp_col_activity a,
                    .o_erp_dashboard_my_task_table .o_erp_col_project { white-space:normal; overflow-wrap:anywhere; word-break:break-word; }
                    .o_erp_dashboard_my_task_table.o_erp_unwrapped_activity .o_erp_col_activity,
                    .o_erp_dashboard_my_task_table.o_erp_unwrapped_activity .o_erp_col_activity a,
                    .o_erp_dashboard_my_task_table.o_erp_unwrapped_activity .o_erp_col_project { white-space:nowrap !important; overflow:hidden; text-overflow:ellipsis; overflow-wrap:normal !important; word-break:normal !important; }
                    .o_erp_dashboard_my_task_table .o_erp_col_sr,
                    .o_erp_dashboard_my_task_table .o_erp_col_due,
                    .o_erp_dashboard_my_task_table .o_erp_col_age,
                    .o_erp_dashboard_my_task_table .o_erp_col_pick { text-align:center; }
                    .o_erp_dashboard_my_task_table td.o_erp_actions_cell { overflow:visible; }
                    .o_erp_dashboard_my_task_table .o_erp_row_actions { position:relative; display:inline-block; min-width:36px; }
                    .o_erp_dashboard_my_task_table .o_erp_row_action_toggle { cursor:pointer; padding:2px 8px; border:1px solid #385266; background:#0f1a22; color:#dbe7f0; border-radius:4px; font-size:16px; font-weight:700; line-height:1; text-align:center; }
                    .o_erp_dashboard_my_task_table .o_erp_row_action_toggle:hover { background:#d7f3ff; color:#0c2230; border-color:#39a8d6; }
                    .o_erp_dashboard_my_task_table .o_erp_row_action_menu { display:none; position:absolute; right:0; top:calc(100%% + 4px); z-index:120; min-width:110px; border:1px solid #39a8d6; background:#062433 !important; box-shadow:0 10px 24px rgba(0,0,0,.34); border-radius:6px; overflow:hidden; }
                    .o_erp_dashboard_my_task_table .o_erp_row_actions.is-open .o_erp_row_action_menu { display:block; }
                    .o_erp_dashboard_my_task_table .o_erp_row_action_menu a,
                    .o_erp_dashboard_my_task_table .o_erp_row_action_menu button { display:block; width:100%%; text-align:left; padding:7px 10px; color:#effaff; text-decoration:none; white-space:nowrap; border:0; border-top:1px solid rgba(215,243,255,.12); background:transparent; font-size:11px; font-weight:700; }
                    .o_erp_dashboard_my_task_table .o_erp_row_action_menu a:first-child,
                    .o_erp_dashboard_my_task_table .o_erp_row_action_menu button:first-child { border-top:0; }
                    .o_erp_dashboard_my_task_table .o_erp_row_action_menu a:hover,
                    .o_erp_dashboard_my_task_table .o_erp_row_action_menu button:hover { background:#1183b5; color:#fff; }
                    .o_erp_dashboard_my_task_table .o_erp_row_action_menu .o_erp_delete_button:hover { background:#b42318; }
                    .o_erp_my_task_box.o_erp_wrapped_mode .o_erp_activity_wrap_button { display:none; }
                    .o_erp_my_task_box:not(.o_erp_wrapped_mode) .o_erp_activity_unwrap_button { display:none; }
                </style>
                <table class="table table-sm table-bordered o_main_table o_erp_dashboard_my_task_table o_erp_unwrapped_activity">
                    <tbody>%s</tbody>
                </table>
                <script>
                    window.erpDashboardPostJson = window.erpDashboardPostJson || function(url, payload){
                        return fetch(url, {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json'},
                            body: JSON.stringify({jsonrpc:'2.0', method:'call', params: payload || {}, id: Date.now()})
                        }).then(function(response){ return response.json(); }).then(function(result){ return result && result.result ? result.result : result; });
                    };
                    window.erpDashboardToggleMyTaskWrap = window.erpDashboardToggleMyTaskWrap || function(button){
                        var box = button.closest('.o_erp_my_task_box');
                        if (!box) { return false; }
                        var table = box.querySelector('.o_erp_dashboard_my_task_table');
                        if (!table) { return false; }
                        table.classList.toggle('o_erp_unwrapped_activity');
                        box.classList.toggle('o_erp_wrapped_mode');
                        return false;
                    };
                    window.erpDashboardMyTaskAction = window.erpDashboardMyTaskAction || function(button, actionKey){
                        var row = button.closest('.o_erp_dashboard_my_task_row');
                        if (!row) { return false; }
                        var actionBox = button.closest('.o_erp_row_actions');
                        if (actionBox) { actionBox.classList.remove('is-open'); }
                        var taskId = parseInt(row.dataset.taskId || '0', 10);
                        if (!taskId) { return false; }
                        if (actionKey === 'delete' && !window.confirm('Delete this task?')) { return false; }
                        window.erpDashboardPostJson('/erp_services/planning/task/bulk_action', {task_ids: [taskId], action_key: actionKey}).then(function(result){
                            if (!result || result.ok === false) { return; }
                            if (actionKey === 'delete' || actionKey === 'done' || actionKey === 'close' || actionKey === 'archive') {
                                row.remove();
                            }
                        });
                        return false;
                    };
                    window.erpDashboardDoneSelectedMyTasks = window.erpDashboardDoneSelectedMyTasks || function(button){
                        var box = button.closest('.o_erp_my_task_box');
                        if (!box) { return false; }
                        var selected = Array.prototype.slice.call(box.querySelectorAll('.o_erp_my_task_pick:checked')).map(function(item){
                            return parseInt(item.value || '0', 10);
                        }).filter(Boolean);
                        if (!selected.length) { return false; }
                        window.erpDashboardPostJson('/erp_services/planning/task/bulk_action', {task_ids: selected, action_key: 'done'}).then(function(result){
                            if (!result || result.ok === false) { return; }
                            selected.forEach(function(taskId){
                                var row = box.querySelector('.o_erp_dashboard_my_task_row[data-task-id=\"' + taskId + '\"]');
                                if (row) { row.remove(); }
                            });
                            box.querySelectorAll('.o_erp_my_task_pick_all').forEach(function(item){ item.checked = false; });
                        });
                        return false;
                    };
                    window.erpDashboardDeleteSelectedMyTasks = window.erpDashboardDeleteSelectedMyTasks || function(button){
                        var box = button.closest('.o_erp_my_task_box');
                        if (!box) { return false; }
                        var selected = Array.prototype.slice.call(box.querySelectorAll('.o_erp_my_task_pick:checked')).map(function(item){
                            return parseInt(item.value || '0', 10);
                        }).filter(Boolean);
                        if (!selected.length) { return false; }
                        if (!window.confirm('Delete selected tasks?')) { return false; }
                        window.erpDashboardPostJson('/erp_services/planning/task/bulk_action', {task_ids: selected, action_key: 'delete'}).then(function(result){
                            if (!result || result.ok === false) { return; }
                            selected.forEach(function(taskId){
                                var row = box.querySelector('.o_erp_dashboard_my_task_row[data-task-id=\"' + taskId + '\"]');
                                if (row) { row.remove(); }
                            });
                            box.querySelectorAll('.o_erp_my_task_pick_all').forEach(function(item){ item.checked = false; });
                        });
                        return false;
                    };
                    document.querySelectorAll('.o_erp_my_task_pick_all').forEach(function(pickAll){
                        if (pickAll.dataset.erpBound) { return; }
                        pickAll.dataset.erpBound = '1';
                        pickAll.addEventListener('change', function(){
                            var table = this.closest('table');
                            if (!table) { return; }
                            table.querySelectorAll('.o_erp_my_task_pick').forEach(function(box){ box.checked = pickAll.checked; });
                        });
                    });
                    document.querySelectorAll('.o_erp_my_task_box .o_erp_row_action_toggle').forEach(function(button){
                        if (button.dataset.erpBound) { return; }
                        button.dataset.erpBound = '1';
                        button.addEventListener('click', function(event){
                            event.preventDefault();
                            event.stopPropagation();
                            var holder = button.closest('.o_erp_row_actions');
                            if (!holder) { return; }
                            document.querySelectorAll('.o_erp_row_actions.is-open').forEach(function(item){
                                if (item !== holder) { item.classList.remove('is-open'); }
                            });
                            holder.classList.toggle('is-open');
                        });
                    });
                    if (!window.erpDashboardCloseMenusBound) {
                        window.erpDashboardCloseMenusBound = true;
                        document.addEventListener('click', function(){
                            document.querySelectorAll('.o_erp_row_actions.is-open').forEach(function(item){
                                item.classList.remove('is-open');
                            });
                        });
                    }
                </script>
            </div>
        """ % (
            html_escape(self._user_caption()),
            "".join(rows),
        )

    def action_my_tasks_by_due(self):
        self.ensure_one()
        self.my_task_sort = "due"
        return self.action_refresh_dashboard()

    def action_my_tasks_by_tid(self):
        self.ensure_one()
        self.my_task_sort = "tid"
        return self.action_refresh_dashboard()

    def action_open_my_tasks_tree(self):
        """Open assigned open tasks as list/tree — order matches current My Task sort."""
        self.ensure_one()
        tasks = self._sorted_my_tasks()
        action = self.env.ref("project.action_view_task").read()[0]
        action["name"] = _("My Tasks")
        action["domain"] = [("id", "in", tasks.ids or [0])]
        action["view_mode"] = "tree,form,kanban"
        ctx = dict(self.env.context)
        if (self.my_task_sort or "due") == "tid":
            ctx["search_default_order"] = "id desc"
            action["context"] = ctx
        else:
            ctx["search_default_order"] = "date_deadline asc"
            action["context"] = ctx
        return action

    def _build_activity_status_html(self):
        self.ensure_one()
        data = self._get_activity_today_tomorrow_status_data()
        rows = []
        for day in data:
            day_rows = []
            open_attr = ' open="open"' if day.get("key") == "today" else ""
            for index, item in enumerate(day["activities"], start=1):
                activity = item.get("activity")
                task = item.get("task")
                if activity:
                    row_html = """
                    <tr class="o_erp_dashboard_activity_row" data-activity-id="%s">
                        <td class="o_erp_col_sr">%s</td>
                        <td class="o_erp_col_pick"><input type="checkbox" class="o_erp_activity_pick" value="%s"/></td>
                        <td class="o_erp_col_ref">%s</td>
                        <td class="o_erp_col_activity">%s</td>
                        <td class="o_erp_col_status">%s</td>
                        <td class="o_erp_col_task">%s</td>
                        <td class="o_erp_col_project">%s</td>
                        <td class="o_erp_col_due">%s</td>
                        <td class="o_erp_col_age">%s</td>
                        <td class="o_erp_actions_cell">%s</td>
                    </tr>
                """ % (
                        activity.id,
                        index,
                        activity.id,
                        html_escape(item["reference"]),
                        self._maybe_link_activity(activity),
                        html_escape(item["status"]),
                        html_escape(item["record_name"]),
                        html_escape(item["project_name"]),
                        html_escape(self._format_dashboard_short_date(activity.date_deadline)),
                        html_escape(str(getattr(activity, "aging_days", 0) or 0)),
                        self._render_activity_action_buttons(activity),
                    )
                else:
                    row_html = """
                    <tr class="o_erp_dashboard_activity_row" data-task-id="%s">
                        <td class="o_erp_col_sr">%s</td>
                        <td class="o_erp_col_pick"></td>
                        <td class="o_erp_col_ref">%s</td>
                        <td class="o_erp_col_activity"><a href="%s">%s</a></td>
                        <td class="o_erp_col_status">%s</td>
                        <td class="o_erp_col_task"><a href="%s">%s</a></td>
                        <td class="o_erp_col_project">%s</td>
                        <td class="o_erp_col_due">%s</td>
                        <td class="o_erp_col_age">-</td>
                        <td class="o_erp_actions_cell"><a href="%s">Open</a></td>
                    </tr>
                """ % (
                        task.id,
                        index,
                        html_escape(str(item["reference"] or "")),
                        self._record_url("project.task", task.id),
                        html_escape(task.name or "-"),
                        html_escape(item["status"]),
                        self._record_url("project.task", task.id),
                        html_escape(item["record_name"]),
                        html_escape(item["project_name"]),
                        html_escape(self._format_dashboard_short_date(task.date_deadline)),
                        self._record_url("project.task", task.id),
                    )
                day_rows.append(row_html)
            rows.append("""
                <tr><td colspan="10" style="padding:0;">
                    <details%s>
                        <summary class="o_erp_due_bucket_summary" style="list-style:none;cursor:pointer;background:#20485b !important;color:#ffffff !important;padding:8px 10px;">
                            <span style="color:#ffffff !important;font-weight:700;">%s</span><span style="color:#ffffff !important;"> - %s activity(s)</span>
                        </summary>
                        <table class="table table-sm table-bordered mb-0">
                            <colgroup>
                                <col style="width:3%%;"/>
                                <col style="width:4%%;"/>
                                <col style="width:10%%;"/>
                                <col style="width:20%%;"/>
                                <col style="width:10%%;"/>
                                <col style="width:16%%;"/>
                                <col style="width:14%%;"/>
                                <col style="width:8%%;"/>
                                <col style="width:5%%;"/>
                                <col style="width:10%%;"/>
                            </colgroup>
                            <thead>
                                <tr>
                                    <th>Sr.</th>
                                    <th><input type="checkbox" class="o_erp_activity_pick_all"/></th>
                                    <th>Activity / Ticket No.</th>
                                    <th>Activity</th>
                                    <th>Status</th>
                                    <th>Task / Ticket</th>
                                    <th>Project</th>
                                    <th>Due Date</th>
                                    <th>Aging Days</th>
                                    <th class="o_erp_actions_cell">Action</th>
                                </tr>
                            </thead>
                            <tbody>%s</tbody>
                        </table>
                    </details>
                </td></tr>
            """ % (
                open_attr,
                html_escape(day["label"]),
                len(day["activities"]),
                "".join(day_rows) or "<tr><td colspan='10'>No activities.</td></tr>",
            ))
        return """
            <div class="o_erp_activity_status_box" style="margin-bottom:22px; padding:14px; border:1px solid #456; background:#f7fbfb;">
                <div style="display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:8px;">
                    <div class="o_form_label" style="font-size:18px; margin-bottom:0;">My Activities</div>
                    <div style="display:flex; gap:8px; align-items:center;">
                        <button type="button" class="o_erp_activity_wrap_toggle o_erp_activity_wrap_button">Wrap</button>
                        <button type="button" class="o_erp_activity_wrap_toggle o_erp_activity_unwrap_button">Unwrap</button>
                        <button type="button" class="o_erp_activity_wrap_toggle o_erp_activity_done_selected">Done</button>
                        <button type="button" class="o_erp_activity_wrap_toggle o_erp_activity_delete_selected">Delete</button>
                    </div>
                </div>
                <div style="margin-bottom:10px;"><strong>Assigned To:</strong> %s</div>
                <style>
                    .o_erp_activity_status_box .o_erp_activity_wrap_toggle { border:1px solid #385266; background:#0f1a22; color:#dbe7f0; padding:4px 10px; border-radius:4px; font-size:11px; font-weight:700; }
                    .o_erp_activity_status_box .o_erp_activity_wrap_toggle:hover { background:#1183b5; color:#fff; }
                    .o_erp_activity_status_box .o_erp_activity_done_selected { background:#14532d; border-color:#166534; }
                    .o_erp_activity_status_box .o_erp_activity_done_selected:hover { background:#16a34a; color:#fff; }
                    .o_erp_activity_status_box .o_erp_activity_delete_selected { background:#4a1616; border-color:#7a2a2a; }
                    .o_erp_activity_status_box .o_erp_activity_delete_selected:hover { background:#b42318; color:#fff; }
                    .o_erp_dashboard_activity_table { width:100%%; table-layout:fixed; }
                    .o_erp_dashboard_activity_table th,
                    .o_erp_dashboard_activity_table td { vertical-align:top; padding:4px 6px; font-size:12px; color:#0f172a; background:#fff; }
                    .o_erp_dashboard_activity_table thead th { color:#0f172a !important; background:#e2e8f0 !important; font-weight:700; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dashboard_activity_table th,
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dashboard_activity_table td { color:#dbe3ee; background:transparent; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dashboard_activity_table thead th { color:#f8fafc !important; background:#1e293b !important; }
                    .o_erp_dashboard_activity_table th:not(.o_erp_actions_cell),
                    .o_erp_dashboard_activity_table td:not(.o_erp_actions_cell) { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
                    .o_erp_dashboard_activity_table .o_erp_col_activity,
                    .o_erp_dashboard_activity_table .o_erp_col_activity a,
                    .o_erp_dashboard_activity_table .o_erp_col_task,
                    .o_erp_dashboard_activity_table .o_erp_col_project { white-space:normal; overflow-wrap:anywhere; word-break:break-word; }
                    .o_erp_dashboard_activity_table.o_erp_unwrapped_activity .o_erp_col_activity,
                    .o_erp_dashboard_activity_table.o_erp_unwrapped_activity .o_erp_col_activity a,
                    .o_erp_dashboard_activity_table.o_erp_unwrapped_activity .o_erp_col_task,
                    .o_erp_dashboard_activity_table.o_erp_unwrapped_activity .o_erp_col_project { white-space:nowrap !important; overflow:hidden; text-overflow:ellipsis; overflow-wrap:normal !important; word-break:normal !important; }
                    .o_erp_dashboard_activity_table .o_erp_col_sr { text-align:center; }
                    .o_erp_dashboard_activity_table .o_erp_col_due,
                    .o_erp_dashboard_activity_table .o_erp_col_age { text-align:center; }
                    .o_erp_dashboard_activity_table .o_erp_col_pick { text-align:center; }
                    .o_erp_dashboard_activity_table .o_erp_task_state_buttons { display:flex; gap:4px; flex-wrap:wrap; }
                    .o_erp_dashboard_activity_table .o_erp_task_state_button { border:1px solid #415363; background:#18242d; color:#dbe7f0; padding:2px 8px; font-size:11px; font-weight:700; cursor:pointer; }
                    .o_erp_dashboard_activity_table .o_erp_task_state_button.is-active { background:#0f8f8b; border-color:#11c5bf; color:#fff; }
                    .o_erp_dashboard_activity_table td.o_erp_actions_cell { overflow:visible; }
                    .o_erp_dashboard_activity_table .o_erp_row_actions { position:relative; display:inline-block; min-width:36px; }
                    .o_erp_dashboard_activity_table .o_erp_row_action_toggle { cursor:pointer; padding:2px 8px; border:1px solid #385266; background:#0f1a22; color:#dbe7f0; border-radius:4px; font-size:16px; font-weight:700; line-height:1; text-align:center; }
                    .o_erp_dashboard_activity_table .o_erp_row_action_toggle:hover { background:#d7f3ff; color:#0c2230; border-color:#39a8d6; }
                    .o_erp_dashboard_activity_table .o_erp_row_action_menu { display:none; position:absolute; right:0; top:calc(100%% + 4px); z-index:120; min-width:110px; border:1px solid #39a8d6; background:#062433 !important; box-shadow:0 10px 24px rgba(0,0,0,.34); border-radius:6px; overflow:hidden; }
                    .o_erp_dashboard_activity_table .o_erp_row_actions.is-open .o_erp_row_action_menu { display:block; }
                    .o_erp_dashboard_activity_table .o_erp_row_action_menu a,
                    .o_erp_dashboard_activity_table .o_erp_row_action_menu button { display:block; width:100%%; text-align:left; padding:7px 10px; color:#effaff; text-decoration:none; white-space:nowrap; border:0; border-top:1px solid rgba(215,243,255,.12); background:transparent; font-size:11px; font-weight:700; }
                    .o_erp_dashboard_activity_table .o_erp_row_action_menu a:first-child,
                    .o_erp_dashboard_activity_table .o_erp_row_action_menu button:first-child { border-top:0; }
                    .o_erp_dashboard_activity_table .o_erp_row_action_menu a:hover,
                    .o_erp_dashboard_activity_table .o_erp_row_action_menu button:hover { background:#1183b5; color:#fff; }
                    .o_erp_dashboard_activity_table .o_erp_row_action_menu .o_erp_delete_button:hover { background:#b42318; }
                    .o_erp_activity_status_box.o_erp_wrapped_mode .o_erp_activity_wrap_button { display:none; }
                    .o_erp_activity_status_box:not(.o_erp_wrapped_mode) .o_erp_activity_unwrap_button { display:none; }
                </style>
                <table class="table table-sm table-bordered o_main_table o_erp_dashboard_activity_table o_erp_unwrapped_activity">
                    <tbody>%s</tbody>
                </table>
                <script>
                    window.erpDashboardPostJson = window.erpDashboardPostJson || function(url, payload){
                        return fetch(url, {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json'},
                            body: JSON.stringify({jsonrpc:'2.0', method:'call', params: payload || {}, id: Date.now()})
                        }).then(function(response){ return response.json(); }).then(function(result){ return result && result.result ? result.result : result; });
                    };
                    window.erpDashboardActivityRefreshState = window.erpDashboardActivityRefreshState || function(holder, activeButton){
                        if (!holder) { return; }
                        holder.querySelectorAll('.o_erp_task_state_button').forEach(function(item){
                            item.classList.toggle('is-active', item === activeButton);
                        });
                    };
                    window.erpDashboardActivityAction = window.erpDashboardActivityAction || function(button, actionKey){
                        var row = button.closest('.o_erp_dashboard_activity_row');
                        if (!row) { return false; }
                        var actionBox = button.closest('.o_erp_row_actions');
                        if (actionBox) { actionBox.classList.remove('is-open'); }
                        var activityId = parseInt(row.dataset.activityId || '0', 10);
                        if (!activityId) { return false; }
                        if (actionKey === 'delete' && !window.confirm('Delete this activity?')) { return false; }
                        window.erpDashboardPostJson('/erp_services/planning/activity/bulk_action', {activity_ids: [activityId], action_key: actionKey}).then(function(result){
                            if (!result || result.ok === false) { return; }
                            if (actionKey === 'delete' || actionKey === 'done' || actionKey === 'close' || actionKey === 'archive') {
                                row.remove();
                                return;
                            }
                            if (actionKey === 'cancel') {
                                var holder = row.querySelector('.o_erp_task_state_buttons');
                                var holdButton = holder ? holder.querySelector('[data-state=\"hold\"]') : null;
                                if (holdButton) { window.erpDashboardActivityRefreshState(holder, holdButton); }
                            }
                        });
                        return false;
                    };
                    window.erpDashboardToggleActivityWrap = window.erpDashboardToggleActivityWrap || function(button){
                        var box = button.closest('.o_erp_activity_status_box');
                        if (!box) { return false; }
                        var table = box.querySelector('.o_erp_dashboard_activity_table');
                        if (!table) { return false; }
                        table.classList.toggle('o_erp_unwrapped_activity');
                        box.classList.toggle('o_erp_wrapped_mode');
                        return false;
                    };
                    window.erpDashboardDoneSelectedActivities = window.erpDashboardDoneSelectedActivities || function(button){
                        var box = button.closest('.o_erp_activity_status_box');
                        if (!box) { return false; }
                        var selected = Array.prototype.slice.call(box.querySelectorAll('.o_erp_activity_pick:checked')).map(function(item){
                            return parseInt(item.value || '0', 10);
                        }).filter(Boolean);
                        if (!selected.length) { return false; }
                        window.erpDashboardPostJson('/erp_services/planning/activity/bulk_action', {activity_ids: selected, action_key: 'done'}).then(function(result){
                            if (!result || result.ok === false) { return; }
                            selected.forEach(function(activityId){
                                var row = box.querySelector('.o_erp_dashboard_activity_row[data-activity-id=\"' + activityId + '\"]');
                                if (row) { row.remove(); }
                            });
                            box.querySelectorAll('.o_erp_activity_pick_all').forEach(function(item){ item.checked = false; });
                        });
                        return false;
                    };
                    window.erpDashboardDeleteSelectedActivities = window.erpDashboardDeleteSelectedActivities || function(button){
                        var box = button.closest('.o_erp_activity_status_box');
                        if (!box) { return false; }
                        var selected = Array.prototype.slice.call(box.querySelectorAll('.o_erp_activity_pick:checked')).map(function(item){
                            return parseInt(item.value || '0', 10);
                        }).filter(Boolean);
                        if (!selected.length) { return false; }
                        if (!window.confirm('Delete selected activities?')) { return false; }
                        window.erpDashboardPostJson('/erp_services/planning/activity/bulk_action', {activity_ids: selected, action_key: 'delete'}).then(function(result){
                            if (!result || result.ok === false) { return; }
                            selected.forEach(function(activityId){
                                var row = box.querySelector('.o_erp_dashboard_activity_row[data-activity-id=\"' + activityId + '\"]');
                                if (row) { row.remove(); }
                            });
                            box.querySelectorAll('.o_erp_activity_pick_all').forEach(function(item){ item.checked = false; });
                        });
                        return false;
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
                    document.querySelectorAll('.o_erp_row_action_toggle').forEach(function(button){
                        if (button.dataset.erpBound) { return; }
                        button.dataset.erpBound = '1';
                        button.addEventListener('click', function(event){
                            event.preventDefault();
                            event.stopPropagation();
                            var holder = button.closest('.o_erp_row_actions');
                            if (!holder) { return; }
                            document.querySelectorAll('.o_erp_row_actions.is-open').forEach(function(item){
                                if (item !== holder) { item.classList.remove('is-open'); }
                            });
                            holder.classList.toggle('is-open');
                        });
                    });
                    if (!window.erpDashboardCloseMenusBound) {
                        window.erpDashboardCloseMenusBound = true;
                        document.addEventListener('click', function(){
                            document.querySelectorAll('.o_erp_row_actions.is-open').forEach(function(item){
                                item.classList.remove('is-open');
                            });
                        });
                    }
                </script>
            </div>
        """ % (
            html_escape(self._user_caption()),
            "".join(rows),
        )

    def _build_project_dashboard_html(self):
        self.ensure_one()
        activities = self._get_dashboard_activities()
        tasks = self._get_dashboard_tasks()
        projects = self._get_dashboard_projects()
        contracts = self._get_dashboard_contracts()
        helpdesk_activity_count = len(activities.filtered(lambda activity: activity.res_model == "helpdesk.ticket"))
        overdue_activities = activities.filtered(lambda activity: activity.date_deadline and activity.date_deadline < fields.Date.context_today(self) and activity.state != "done")
        today_activities = activities.filtered(lambda activity: activity.date_deadline == fields.Date.context_today(self) and activity.state != "done")
        open_tasks = tasks.filtered(lambda task: not task.stage_id.fold)
        cards = [
            ("Assigned Users", len(self._selected_users()), self._user_caption()),
            ("Activities", len(activities), "%s overdue" % len(overdue_activities)),
            ("Due Today", len(today_activities), "Need immediate follow-up"),
            ("Open Tasks", len(open_tasks), "%s total tasks" % len(tasks)),
            ("Helpdesk", helpdesk_activity_count, "Linked ticket activities"),
        ]
        card_html = "".join(
            "<div class='o_erp_project_card'><span>%s</span><strong>%s</strong><small>%s</small></div>"
            % (html_escape(title), value, html_escape(caption))
            for title, value, caption in cards
        )
        bar_html = self._build_overview_bar_chart(activities)
        pie_html = self._build_overview_pie_chart(activities)
        user_rows = self._build_user_overview_rows(activities)
        wrap_class = "" if self.wrap_lines else " o_erp_unwrapped"
        return """
            <style>
                .o_erp_project_cards{display:flex;gap:12px;flex-wrap:wrap;margin:0 0 14px;}
                .o_erp_project_card{min-width:150px;padding:13px 16px;background:#17212b;color:#dbe7f0;border:1px solid #314250;border-radius:6px;}
                .o_erp_project_card span{display:block;text-transform:uppercase;font-size:11px;color:#9fb0bf;}
                .o_erp_project_card strong{display:block;font-size:22px;color:#fff;margin:6px 0;}
                .o_erp_project_card small{color:#b7c5d0;}
                .o_erp_dash_meta{margin:10px 0 16px;padding:10px 12px;background:#eef4f8;border:1px solid #d5e0e8;}
                .o_erp_dash_graphs{display:grid;grid-template-columns:1.3fr 1fr;gap:16px;margin:14px 0 18px;}
                .o_erp_dash_box{padding:12px;border:1px solid #d5e0e8;background:#fff;border-radius:6px;}
                .o_erp_dash_table_wrap { overflow-x:auto; }
                .o_erp_dash_table th, .o_erp_dash_table td { white-space:normal; overflow-wrap:anywhere; word-break:break-word; }
                .o_erp_unwrapped .o_erp_dash_table,
                .o_erp_unwrapped .o_erp_dash_table th,
                .o_erp_unwrapped .o_erp_dash_table td,
                .o_erp_unwrapped .o_erp_dash_table td a,
                .o_erp_unwrapped .o_erp_dash_table td span,
                .o_erp_unwrapped .o_erp_dash_table td strong,
                .o_erp_unwrapped .o_erp_dash_table td div { white-space:nowrap !important; overflow:hidden; text-overflow:ellipsis; overflow-wrap:normal !important; word-break:normal !important; }
            </style>
            <div class="o_erp_report_page%s">
            <h3 class="o_erp_dashboard_overview_heading">My Activity Dashboard</h3>
            <div class="o_erp_project_cards">%s</div>
            <div class="o_erp_dash_meta">
                <strong>Assigned To:</strong> %s &nbsp;
                <strong>Projects:</strong> %s &nbsp;
                <strong>Contracts:</strong> %s
            </div>
            <div class="o_erp_dash_graphs">
                <div class="o_erp_dash_box">%s</div>
                <div class="o_erp_dash_box">%s</div>
            </div>
            <h4>User Overview</h4>
            <div class="o_erp_dash_table_wrap"><table class="table table-sm table-bordered o_erp_dash_table">
                <thead><tr><th>Assigned To</th><th>Total Activities</th><th>Overdue</th><th>Due Today</th><th>Done</th><th>Open Tasks</th><th>Projects</th><th>Helpdesk</th></tr></thead>
                <tbody>%s</tbody>
            </table></div></div>
        """ % (
            wrap_class,
            card_html,
            html_escape(self._user_caption()),
            len(projects),
            len(contracts),
            bar_html,
            pie_html,
            "".join(user_rows) or "<tr><td colspan='8'>No user activity found.</td></tr>",
        )

    def _build_overview_bar_chart(self, activities):
        self.ensure_one()
        today = fields.Date.context_today(self)
        values = [
            ("Overdue", len(activities.filtered(lambda activity: activity.date_deadline and activity.date_deadline < today and activity.state != "done")), "#b91c1c"),
            ("Today", len(activities.filtered(lambda activity: activity.date_deadline == today and activity.state != "done")), "#d97706"),
            ("Done", len(activities.filtered(lambda activity: activity.state == "done")), "#15803d"),
            ("Helpdesk", len(activities.filtered(lambda activity: activity.res_model == "helpdesk.ticket")), "#2563eb"),
        ]
        max_value = max([value for _label, value, _color in values] + [1])
        bars = []
        for index, (label, value, color) in enumerate(values):
            x = 30 + (index * 95)
            height = 140 * (float(value) / max_value)
            y = 170 - height
            bars.append(
                "<rect x='%s' y='%.2f' width='46' height='%.2f' rx='6' fill='%s'></rect>"
                "<text x='%s' y='188' text-anchor='middle' font-size='12'>%s</text>"
                "<text x='%s' y='%.2f' text-anchor='middle' font-size='12' font-weight='700'>%s</text>"
                % (x, y, height, color, x + 23, html_escape(label), x + 23, max(y - 8, 18), value)
            )
        return "<h4 style='margin:0 0 10px;'>Activity Distribution</h4><svg width='420' height='200' viewBox='0 0 420 200'>%s</svg>" % "".join(bars)

    def _build_overview_pie_chart(self, activities):
        self.ensure_one()
        source_data = [
            ("Project Tasks", len(activities.filtered(lambda activity: activity.res_model == "project.task")), "#0f766e"),
            ("Helpdesk Tickets", len(activities.filtered(lambda activity: activity.res_model == "helpdesk.ticket")), "#2563eb"),
            ("Others", len(activities.filtered(lambda activity: activity.res_model not in ("project.task", "helpdesk.ticket"))), "#7c3aed"),
        ]
        total = sum(value for _label, value, _color in source_data) or 1
        current = 0.0
        slices = []
        legends = []
        for index, (label, value, color) in enumerate(source_data):
            portion = float(value) / total
            start = current
            end = current + portion
            slices.append(
                "<circle r='62' cx='95' cy='95' fill='transparent' stroke='%s' stroke-width='32' stroke-dasharray='%.4f %.4f' transform='rotate(%.4f 95 95)'></circle>"
                % (color, portion * 389.6, 389.6, (start * 360.0) - 90.0)
            )
            legends.append(
                "<div style='display:flex;align-items:center;gap:8px;margin:6px 0;'><span style='display:inline-block;width:12px;height:12px;background:%s;border-radius:50%%;'></span><span>%s</span><strong style='margin-left:auto;'>%s</strong></div>"
                % (color, html_escape(label), value)
            )
            current = end
        return """
            <h4 style='margin:0 0 10px;'>Source Mix</h4>
            <div style='display:flex;gap:16px;align-items:center;'>
                <svg width='190' height='190' viewBox='0 0 190 190'>%s</svg>
                <div style='flex:1;'>%s</div>
            </div>
        """ % ("".join(slices), "".join(legends))

    def _build_user_overview_rows(self, activities):
        self.ensure_one()
        today = fields.Date.context_today(self)
        rows = []
        for user in self._selected_users():
            user_activities = activities.filtered(lambda activity: activity.user_id == user)
            user_tasks = self._get_dashboard_tasks().filtered(lambda task: task.user_id == user)
            user_projects = self._get_dashboard_projects().filtered(lambda project: project.user_id == user)
            rows.append(
                "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                % (
                    html_escape(user.display_name),
                    len(user_activities),
                    len(user_activities.filtered(lambda activity: activity.date_deadline and activity.date_deadline < today and activity.state != "done")),
                    len(user_activities.filtered(lambda activity: activity.date_deadline == today and activity.state != "done")),
                    len(user_activities.filtered(lambda activity: activity.state == "done")),
                    len(user_tasks.filtered(lambda task: not task.stage_id.fold)),
                    len(user_projects),
                    len(user_activities.filtered(lambda activity: activity.res_model == "helpdesk.ticket")),
                )
            )
        return rows

    def _get_activity_today_tomorrow_status_data(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        activities = self._get_dashboard_activities().filtered(
            lambda activity: getattr(activity, "active", True) and (getattr(activity, "state", False) or "") != "done"
        )
        grouped = {key: [] for key, _label in self._due_bucket_labels()}
        for activity in activities:
            grouped[self._due_bucket_key(activity.date_deadline)].append(activity)
        labels = self._due_bucket_labels()
        data = []
        for key, label in labels:
            items = []
            for activity in sorted(grouped[key], key=lambda record: (record.date_deadline or today, record.id)):
                linked_record = self._get_activity_linked_record(activity)
                items.append({
                    "activity": activity,
                    "status": self._get_activity_status_label(activity),
                    "reference": self._get_activity_reference(activity, linked_record=linked_record),
                    "record_name": self._get_activity_record_name(activity, linked_record=linked_record),
                    "project_name": self._get_activity_project_name(activity, linked_record=linked_record),
                })
            data.append({"key": key, "label": label, "activities": items})
        seen_task_ids = set()
        for day in data:
            for item in day["activities"]:
                activity = item["activity"]
                if getattr(activity, "erp_task_id", False):
                    seen_task_ids.add(activity.erp_task_id.id)
                elif activity.res_model == "project.task" and activity.res_id:
                    seen_task_ids.add(activity.res_id)
        extra_by_key = {key: [] for key, _label in labels}
        for task in self._role_tasks_for_dashboard():
            if task.id in seen_task_ids:
                continue
            extra_by_key[self._due_bucket_key(task.date_deadline)].append(task)
        by_key = {day["key"]: day for day in data}
        for key, tasks in extra_by_key.items():
            day = by_key.get(key)
            if not day:
                continue
            for task in tasks:
                day["activities"].append({
                    "activity": False,
                    "task": task,
                    "status": task.stage_id.name or "-",
                    "reference": task.task_seq or task.id,
                    "record_name": task.display_name or task.name or "-",
                    "project_name": task.project_id.display_name or "-",
                })
        return data

    def _get_activity_linked_record(self, activity):
        if not activity.res_model or not activity.res_id or activity.res_model not in self.env:
            return self.env["ir.model"].browse()
        return self.env[activity.res_model].browse(activity.res_id).exists()

    def _get_activity_status_label(self, activity):
        selection = dict(activity._fields["state"].selection) if "state" in activity._fields else {}
        return selection.get(activity.state, activity.state or "-")

    def _get_activity_reference(self, activity, linked_record=False):
        linked_record = linked_record if linked_record is not False else self._get_activity_linked_record(activity)
        candidates = [
            getattr(activity, "seq", False),
            getattr(linked_record, "ticket_seq", False),
            getattr(linked_record, "ticket_no", False),
            getattr(linked_record, "task_seq", False),
            getattr(linked_record, "name", False),
        ]
        for candidate in candidates:
            if candidate:
                return candidate
        return str(activity.id)

    def _get_activity_record_name(self, activity, linked_record=False):
        linked_record = linked_record if linked_record is not False else self._get_activity_linked_record(activity)
        if linked_record:
            return linked_record.display_name or getattr(linked_record, "name", False) or "-"
        return activity.res_name or activity.summary or "-"

    def _get_activity_project_name(self, activity, linked_record=False):
        linked_record = linked_record if linked_record is not False else self._get_activity_linked_record(activity)
        if getattr(activity, "project_id", False):
            return activity.project_id.display_name or "-"
        if getattr(activity, "task_id", False) and activity.task_id.project_id:
            return activity.task_id.project_id.display_name or "-"
        if linked_record and "project_id" in getattr(linked_record, "_fields", {}):
            return linked_record.project_id.display_name or "-"
        return "-"

    def _maybe_link_activity(self, activity):
        label = html_escape(activity.summary or activity.display_name or activity.activity_type_id.display_name or "-")
        return "<a href='%s' target='_blank'>%s</a>" % (self._record_url("mail.activity", activity.id), label)

    def _render_activity_action_buttons(self, activity):
        return """
            <div class='o_erp_row_actions'>
                <button type='button' class='o_erp_row_action_toggle'>...</button>
                <div class='o_erp_row_action_menu'>
                    <a href='%s'>Edit</a>
                    <button type='button' data-erp-action='progress_pending'>Pending</button>
                    <button type='button' data-erp-action='progress_in_progress'>In Progress</button>
                    <button type='button' data-erp-action='done'>Done</button>
                    <button type='button' data-erp-action='cancel'>Cancel</button>
                    <button type='button' class='o_erp_delete_button' data-erp-action='delete'>Delete</button>
                </div>
            </div>
        """ % self._record_url("mail.activity", activity.id)

    def _dashboard_messages(self):
        self.ensure_one()
        tasks = self._get_dashboard_tasks().filtered(lambda task: task.active and not task.stage_id.fold)
        if not tasks or "mail.message" not in self.env:
            return self.env["mail.message"].browse()
        return self.env["mail.message"].sudo().search(
            [("model", "=", "project.task"), ("res_id", "in", tasks.ids)],
            order="date desc,id desc",
            limit=400,
        )

    def _build_messaging_board_html(self):
        self.ensure_one()
        messages = self._dashboard_messages()
        tasks = self.env["project.task"].sudo().browse(messages.mapped("res_id")).exists()
        task_by_id = {task.id: task for task in tasks}
        grouped = {key: [] for key, _label in self._due_bucket_labels()}
        for message in messages:
            grouped[self._due_bucket_key(message.date)].append(message)
        grouped_rows = {}
        type_labels = dict(messages._fields["message_type"].selection) if messages and "message_type" in messages._fields else {}
        for key, _label in self._due_bucket_labels():
            bucket = sorted(
                grouped[key],
                key=lambda message: (
                    message.date or fields.Datetime.from_string("1970-01-01 00:00:00"),
                    message.id or 0,
                ),
                reverse=True,
            )
            rows = []
            total = len(bucket)
            for index, message in enumerate(bucket, start=1):
                sr = total - index + 1
                task = task_by_id.get(message.res_id)
                body = ""
                if task and hasattr(task, "_message_body_text"):
                    body = task._message_body_text(message)
                else:
                    body = message.subject or ""
                rows.append(
                    "<tr><td>%s</td><td><a href='%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (
                        sr,
                        "/web#id=%s&amp;model=mail.message&amp;view_type=form" % message.id,
                        html_escape(message.erp_task_message_ref or message.erp_global_message_ref or ("Msg-%s" % message.id)),
                        html_escape(self._format_dashboard_short_date(message.date) if message.date else "-"),
                        html_escape(message.author_id.display_name or message.email_from or "System"),
                        html_escape(task.display_name or task.name or "-") if task else "-",
                        html_escape(type_labels.get(message.message_type, message.message_type or "-")),
                        html_escape(body or "-"),
                        self._aging_days(message.date),
                    )
                )
            grouped_rows[key] = rows
        return self._render_due_bucket_table(
            "Messaging Board",
            "message(s)",
            "<th>Sr.</th><th>Message</th><th>Date</th><th>From</th><th>Task</th><th>Type</th><th>Text</th><th>Aging Days</th>",
            grouped_rows,
            8,
        )

    def _build_vtr_dashboard_html(self):
        self.ensure_one()
        import calendar as calendar_mod
        from .project_task_stagger_type import STAGGER_DUE_MONTHS

        month_names = {
            1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun",
            7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec",
        }
        stagger_labels = {
            "stagger_1": "Stagger 1",
            "stagger_2": "Stagger 2",
            "stagger_3": "Stagger 3",
        }
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        next_start = month_start + relativedelta(months=1)
        next_end = next_start + relativedelta(months=1, days=-1)
        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        activities = Activity.search([
            ("erp_vat_is_filing", "=", True),
            ("date_deadline", ">=", month_start),
            ("date_deadline", "<=", next_end),
        ], order="date_deadline, id")

        def task_name(activity):
            task = activity.erp_task_id if "erp_task_id" in activity._fields and activity.erp_task_id else activity.task_id
            if task:
                return task.display_name or task.name or activity.summary or "Activity"
            return activity.summary or "Activity"

        valid = []
        wrong = []
        for activity in activities:
            stagger = activity.erp_vat_stagger if activity.erp_vat_stagger in STAGGER_DUE_MONTHS else False
            due_months = STAGGER_DUE_MONTHS.get(stagger) or ()
            deadline = activity.date_deadline
            if stagger and deadline and deadline.month in due_months:
                valid.append(activity)
            else:
                wrong.append(activity)

        by_day = {}
        for activity in valid:
            due = activity.date_deadline
            by_day.setdefault((due.year, due.month, due.day), []).append(activity)

        def month_calendar(year, month):
            weeks = []
            for week in calendar_mod.Calendar(firstweekday=0).monthdayscalendar(year, month):
                cells = []
                for day in week:
                    if not day:
                        cells.append("<td class='o_vtr_empty'></td>")
                        continue
                    filings = by_day.get((year, month, day)) or []
                    bits = []
                    for activity in filings:
                        bits.append(
                            "<a class='o_vtr_filing' href='%s'>%s</a>"
                            % (
                                html_escape(self._record_url("mail.activity", activity.id)),
                                html_escape(task_name(activity)),
                            )
                        )
                    today_class = " o_vtr_today" if (year, month, day) == (today.year, today.month, today.day) else ""
                    cells.append("<td class='o_vtr_day%s'><div class='o_vtr_num'>%s</div>%s</td>" % (today_class, day, "".join(bits)))
                weeks.append("<tr>%s</tr>" % "".join(cells))
            title = "%s %s" % (month_names[month], year)
            return (
                "<h4 class='o_vtr_month'>%s</h4>"
                "<table><thead><tr><th>Mon</th><th>Tue</th><th>Wed</th><th>Thu</th><th>Fri</th><th>Sat</th><th>Sun</th></tr></thead>"
                "<tbody>%s</tbody></table>"
            ) % (html_escape(title), "".join(weeks))

        list_rows = []
        for index, activity in enumerate(valid, start=1):
            list_rows.append(
                "<tr><td>%s</td><td>%s</td><td><a href='%s'>%s</a></td></tr>"
                % (
                    index,
                    html_escape(self._format_dashboard_short_date(activity.date_deadline)),
                    html_escape(self._record_url("mail.activity", activity.id)),
                    html_escape(task_name(activity)),
                )
            )
        if not list_rows:
            list_rows.append("<tr><td colspan='3'>No VAT filing in these months with a matching stagger date.</td></tr>")

        wrong_rows = []
        for activity in wrong:
            stagger = activity.erp_vat_stagger if activity.erp_vat_stagger in STAGGER_DUE_MONTHS else False
            deadline = activity.date_deadline
            month_label = month_names[deadline.month] if deadline else ""
            if stagger:
                due_text = ", ".join(month_names[month] for month in STAGGER_DUE_MONTHS[stagger])
                note = "Correct the date. %s files in %s, not %s." % (
                    stagger_labels[stagger], due_text, month_label,
                )
            else:
                note = "Correct the date. Stagger is not set, so this date is not used."
            wrong_rows.append(
                "<tr><td><a href='%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td></tr>"
                % (
                    html_escape(self._record_url("mail.activity", activity.id)),
                    html_escape(task_name(activity)),
                    html_escape(self._format_dashboard_short_date(deadline) if deadline else "-"),
                    html_escape(stagger_labels.get(activity.erp_vat_stagger, activity.erp_vat_stagger or "Not set")),
                    html_escape(note),
                )
            )
        wrong_html = ""
        if wrong_rows:
            wrong_html = (
                "<h4 style='margin-top:16px;color:#9f1239;'>Correct the date</h4>"
                "<p>These dates are not used because the stagger does not file in that month.</p>"
                "<table class='table table-sm table-bordered'><thead><tr><th>Task</th><th>Date</th><th>Stagger</th><th>Note</th></tr></thead><tbody>%s</tbody></table>"
                % "".join(wrong_rows)
            )

        weekly_id = "o_vtr_weekly_%s" % self.id
        list_id = "o_vtr_list_%s" % self.id
        months_html = month_calendar(month_start.year, month_start.month) + month_calendar(next_start.year, next_start.month)
        return """
            <style>
                .o_vtr_toggle { display:flex; gap:8px; margin:0 0 12px; }
                .o_vtr_toggle label { margin:0; padding:6px 12px; border:1px solid #20485b; border-radius:4px; cursor:pointer; color:#20485b; background:#fff; font-weight:700; }
                .o_vtr_board input { position:absolute; opacity:0; pointer-events:none; }
                .o_vtr_list_pane { display:none; }
                #%s:checked ~ .o_vtr_toggle .o_vtr_weekly_btn,
                #%s:checked ~ .o_vtr_toggle .o_vtr_list_btn { background:#20485b; color:#fff; }
                #%s:checked ~ .o_vtr_weekly_pane { display:none; }
                #%s:checked ~ .o_vtr_list_pane { display:block; }
                .o_vtr_cal table { width:100%%; table-layout:fixed; background:#fff; margin-bottom:16px; }
                .o_vtr_cal th, .o_vtr_cal td { border:1px solid #cbd5e1; vertical-align:top; padding:4px; font-size:12px; color:#0f172a; }
                .o_vtr_cal th { background:#20485b; color:#fff; text-align:center; }
                .o_vtr_month { margin:8px 0; color:#20485b; }
                .o_vtr_day { min-height:72px; }
                .o_vtr_today { background:#ecfeff; }
                .o_vtr_empty { background:#f8fafc; }
                .o_vtr_num { font-weight:700; }
                .o_vtr_filing { display:block; margin-top:2px; color:#075985; font-weight:700; line-height:1.2; white-space:normal; word-break:break-word; }
            </style>
            <div class="o_vtr_board o_vtr_cal">
                <input type="radio" name="o_vtr_view_%s" id="%s" checked="checked"/>
                <input type="radio" name="o_vtr_view_%s" id="%s"/>
                <div class="o_vtr_toggle">
                    <label class="o_vtr_weekly_btn" for="%s">Weekly view</label>
                    <label class="o_vtr_list_btn" for="%s">List view</label>
                </div>
                <div class="o_vtr_weekly_pane">%s</div>
                <div class="o_vtr_list_pane">
                    <table class="table table-sm table-bordered">
                        <thead><tr><th>Sr.</th><th>Date</th><th>Task</th></tr></thead>
                        <tbody>%s</tbody>
                    </table>
                </div>
            </div>
            %s
        """ % (
            weekly_id,
            list_id,
            list_id,
            list_id,
            self.id,
            weekly_id,
            self.id,
            list_id,
            weekly_id,
            list_id,
            months_html,
            "".join(list_rows),
            wrong_html,
        )

    def _vtf_scope_is_vat_filing(self, task):
        scope = (task.contract_scope_id.name or "").strip().lower() if task.contract_scope_id else ""
        return "vat filing" in scope or scope == "vat 201"

    def _vtf_task_is_done(self, task):
        """Done / 3. Done VAT Filing stay green on the VTF calendar."""
        if "erp_task_status" in task._fields and task.erp_task_status == "done":
            return True
        name = " %s " % (task.stage_id.name or "").strip().lower()
        return " done " in name or name.strip() in ("completed", "complete")

    def _vtf_status_options_html(self, selected):
        options = [
            ("todo", "To Do"),
            ("in_progress", "In Progress"),
            ("done", "Done"),
            ("hold", "Hold"),
            ("follow_up", "Follow Up"),
            ("cancelled", "Cancelled"),
        ]
        bits = []
        for key, label in options:
            bits.append(
                "<option value='%s'%s>%s</option>"
                % (key, " selected='selected'" if key == selected else "", html_escape(label))
            )
        return "".join(bits)

    def _vtf_status_key(self, task):
        if "erp_task_status" in task._fields and task.erp_task_status:
            return task.erp_task_status
        if self._vtf_task_is_done(task):
            return "done"
        return "todo"

    def _vtf_status_label(self, status_key):
        return {
            "todo": "To Do",
            "in_progress": "In Progress",
            "done": "Done",
            "hold": "Hold",
            "follow_up": "Follow Up",
            "cancelled": "Cancelled",
            "undefined": "Undefined",
            "other": "Other",
        }.get(status_key or "todo", status_key or "To Do")

    def _vtf_task_stagger_key(self, task):
        """Inv. Frequency must be Stagger 1, 2, or 3. A leftover stagger_type does not count."""
        from .project_task_stagger_type import STAGGER_DUE_MONTHS
        freq = task.cpabooks_shell_invoice_frequency if "cpabooks_shell_invoice_frequency" in task._fields else False
        if freq in STAGGER_DUE_MONTHS:
            return freq
        return False

    def _vtf_repeat_dates(self, base_date, due_months, repeat_count):
        import calendar as calendar_mod
        months = sorted(due_months)
        if not base_date or base_date.month not in months:
            return []
        count = repeat_count if repeat_count and repeat_count > 0 else 4
        count = min(int(count), 40)
        year = base_date.year
        month = base_date.month
        day = base_date.day
        dates = []
        for _step in range(count):
            last_day = calendar_mod.monthrange(year, month)[1]
            dates.append(fields.Date.to_date("%04d-%02d-%02d" % (year, month, min(day, last_day))))
            index = months.index(month)
            if index + 1 < len(months):
                month = months[index + 1]
            else:
                month = months[0]
                year += 1
        return dates

    def _build_vtf_dashboard_html(self):
        self.ensure_one()
        import calendar as calendar_mod
        from .project_task_stagger_type import STAGGER_DUE_MONTHS

        month_names = {
            1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun",
            7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec",
        }
        stagger_labels = {
            "stagger_1": "Stagger 1",
            "stagger_2": "Stagger 2",
            "stagger_3": "Stagger 3",
        }
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        next_start = month_start + relativedelta(months=1)
        next_end = next_start + relativedelta(months=1, days=-1)
        Task = self.env["project.task"].sudo()
        vtf_domain = [
            "|",
            ("contract_scope_id.name", "ilike", "VAT Filing"),
            ("contract_scope_id.name", "ilike", "VAT 201"),
        ]
        # VTF is the exception to Change User: always every VAT filing of the quarter (Abdus 2026-11-26).
        tasks = Task.search(vtf_domain, order="date_deadline, id")
        by_day = {}
        list_rows = []
        wrong_rows = []
        for task in tasks:
            if not self._vtf_scope_is_vat_filing(task):
                continue
            stagger = self._vtf_task_stagger_key(task)
            if not stagger:
                continue
            name = task.display_name or task.name or "Task"
            link = html_escape(self._record_url("project.task", task.id))
            label = html_escape(name)
            done = self._vtf_task_is_done(task)
            status_key = self._vtf_status_key(task)
            status_label = self._vtf_status_label(status_key)
            task_class = "o_vtf_task o_vtf_done" if done else "o_vtf_task"
            if status_key == "in_progress" and not done:
                task_class = "o_vtf_task o_vtf_in_progress"
            last_action = (task.last_action or "") if "last_action" in task._fields else ""
            next_action = (task.next_action or "") if "next_action" in task._fields else ""
            due = task.date_deadline
            due_months = STAGGER_DUE_MONTHS.get(stagger) or ()
            if not due or due.month not in due_months:
                due_text = ", ".join(month_names[month] for month in sorted(due_months))
                note = "Correct the date. %s files in %s%s." % (
                    stagger_labels[stagger],
                    due_text,
                    (", not %s" % month_names[due.month]) if due else "",
                )
                wrong_rows.append(
                    "<tr><td><a href='%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (
                        link,
                        label,
                        html_escape(self._format_dashboard_short_date(due) if due else "-"),
                        html_escape(stagger_labels[stagger]),
                        html_escape(note),
                    )
                )
                continue
            repeat = task.erp_stagger_repeat if "erp_stagger_repeat" in task._fields else 4
            for filing_date in self._vtf_repeat_dates(due, due_months, repeat):
                if filing_date < month_start or filing_date > next_end:
                    continue
                by_day.setdefault((filing_date.year, filing_date.month, filing_date.day), []).append((task, name, task_class))
                list_rows.append({
                    "date": filing_date,
                    "task_id": task.id,
                    "link": link,
                    "label": label,
                    "stagger": stagger_labels[stagger],
                    "task_class": task_class,
                    "status_key": status_key,
                    "status_label": status_label,
                    "last_action": last_action,
                    "next_action": next_action,
                    "is_done": bool(done),
                    # Score = VTF checklist progress (reminders, documents, report, submitted, paid)
                    "score": (task.checklist_vtf_progress or 0.0) if "checklist_vtf_progress" in task._fields else 0.0,
                })
        # Follow Up first, then In Progress, the others, Done last (date order inside each status)
        status_order = {"follow_up": 0, "in_progress": 1, "todo": 2, "hold": 3, "cancelled": 5}
        list_rows.sort(key=lambda row: (
            4 if row["is_done"] else status_order.get(row["status_key"] or "todo", 2), row["date"], row["label"]))
        collect = self.env.context.get("erp_vtf_collect")
        if isinstance(collect, list):
            # VTF Excel download: same rows, same order as the table
            collect.extend(list_rows)
        list_month_blocks = []
        for year, month in ((month_start.year, month_start.month), (next_start.year, next_start.month)):
            month_rows = [row for row in list_rows if row["date"].year == year and row["date"].month == month]
            body = []
            def short_text(text):
                # read only: first 4 words, the rest "..." (full text on hover and in EDIT)
                words = (text or "").split()
                return " ".join(words[:4]) + (" …" if len(words) > 4 else "")

            for index, row in enumerate(month_rows, start=1):
                status_class = "o_vtf_status_%s" % (row["status_key"] or "todo")
                body.append(
                    "<tr class='o_vtf_list_row o_vtf_st_%s%s' data-task-id='%s' data-done='%s'>"
                    "<td class='o_vtf_sr'>%s</td><td class='o_vtf_date'>%s</td>"
                    "<td class='o_vtf_task_cell'><a class='%s' href='%s' title='%s'>%s</a></td>"
                    "<td class='o_vtf_status_cell %s'>"
                    "<select class='o_vtf_field o_vtf_status' data-task-id='%s' data-field='erp_task_status' disabled='disabled'>%s</select>"
                    "</td>"
                    "<td class='o_vtf_score' title='VTF checklist progress'><span class='o_vtf_score_bar'><i style='width:%s%%'></i></span>%s%%</td>"
                    "<td class='o_vtf_text_cell'><textarea class='o_vtf_field o_vtf_text' data-task-id='%s' data-field='last_action' rows='2' disabled='disabled'>%s</textarea>"
                    "<span class='o_vtf_short' title='%s'>%s</span></td>"
                    "<td class='o_vtf_text_cell'><textarea class='o_vtf_field o_vtf_text' data-task-id='%s' data-field='next_action' rows='2' disabled='disabled'>%s</textarea>"
                    "<span class='o_vtf_short' title='%s'>%s</span></td>"
                    "</tr>"
                    % (
                        row["status_key"] or "todo",
                        " o_vtf_row_done" if row["is_done"] else "",
                        row["task_id"],
                        "1" if row["is_done"] else "0",
                        index,
                        html_escape(self._format_dashboard_short_date(row["date"])),
                        row["task_class"],
                        row["link"],
                        row["label"],
                        row["label"],
                        status_class,
                        row["task_id"],
                        self._vtf_status_options_html(row["status_key"]),
                        int(round(min(max(row["score"], 0.0), 100.0))),
                        int(round(row["score"])),
                        row["task_id"],
                        html_escape(row["last_action"] or ""),
                        html_escape(row["last_action"] or ""),
                        html_escape(short_text(row["last_action"])),
                        row["task_id"],
                        html_escape(row["next_action"] or ""),
                        html_escape(row["next_action"] or ""),
                        html_escape(short_text(row["next_action"])),
                    )
                )
            if not body:
                body.append("<tr><td colspan='7'>No VAT filing task this month.</td></tr>")
            month_title = "%s %s" % (month_start.replace(year=year, month=month, day=1).strftime("%B"), year)
            stagger_order = {"Stagger 1": 1, "Stagger 2": 2, "Stagger 3": 3}
            month_staggers = sorted(
                {row["stagger"] for row in month_rows if row.get("stagger")},
                key=lambda label: stagger_order.get(label, 99),
            )
            stagger_badge = (
                "<span class='o_vtf_month_stagger'>%s</span>" % html_escape(", ".join(month_staggers))
                if month_staggers
                else ""
            )
            list_month_blocks.append(
                "<details class='o_vtf_month_fold' open='open'>"
                "<summary><span>%s</span>%s"
                # Inline colours: theme link rules (light + dark) were painting the text green on green.
                "<a class='btn btn-sm o_vtf_excel' href='/erp_services/dashboard/vtf_xlsx?year=%s&amp;month=%s' "
                "target='_blank' title='Download this month as Excel' onclick='event.stopPropagation();' "
                "style='background:#15803d !important;color:#ffffff !important;-webkit-text-fill-color:#ffffff !important;"
                "border:1px solid #166534 !important;opacity:1 !important;'>"
                "<i class='fa fa-file-excel-o' style='color:#ffffff !important;-webkit-text-fill-color:#ffffff !important;'></i>"
                "<span style='color:#ffffff !important;-webkit-text-fill-color:#ffffff !important;'> Excel</span></a>"
                "<button type='button' class='btn btn-sm o_vtf_reset_status' "
                "title='Set every VAT filing of this month to To Do (then change single lines to Done / In Progress)'>"
                "<i class='fa fa-undo'></i> Reset Status</button>"
                "<span class='o_vtf_month_count'>%s</span></summary>"
                "<table class='table table-sm table-bordered o_vtf_list_table'>"
                "<colgroup><col style='width:38px'/><col style='width:62px'/><col style='width:32%%'/>"
                "<col style='width:118px'/><col style='width:92px'/><col/><col/></colgroup>"
                "<thead><tr><th>Sr.</th><th>Date</th><th>Task</th><th>Status</th><th>Score</th>"
                "<th>Last Action</th><th>Next Action</th></tr></thead>"
                "<tbody>%s</tbody></table></details>"
                % (html_escape(month_title), stagger_badge, year, month, len(month_rows), "".join(body))
            )

        def month_calendar(year, month):
            weeks = []
            for week in calendar_mod.Calendar(firstweekday=0).monthdayscalendar(year, month):
                cells = []
                for day in week:
                    if not day:
                        cells.append("<td class='o_vtf_empty'></td>")
                        continue
                    filings = by_day.get((year, month, day)) or []
                    bits = []
                    for task, name, task_class in filings:
                        bits.append(
                            "<a class='%s' href='%s'>%s</a>"
                            % (task_class, html_escape(self._record_url("project.task", task.id)), html_escape(name))
                        )
                    today_class = " o_vtf_today" if (year, month, day) == (today.year, today.month, today.day) else ""
                    cells.append("<td class='o_vtf_day%s'><div class='o_vtf_num'>%s</div>%s</td>" % (today_class, day, "".join(bits)))
                weeks.append("<tr>%s</tr>" % "".join(cells))
            title = "%s %s" % (month_names[month], year)
            return (
                "<h4 class='o_vtf_month'>%s</h4><table><thead><tr><th>Mon</th><th>Tue</th><th>Wed</th><th>Thu</th><th>Fri</th><th>Sat</th><th>Sun</th></tr></thead><tbody>%s</tbody></table>"
                % (html_escape(title), "".join(weeks))
            )

        wrong_html = ""
        if wrong_rows:
            wrong_html = (
                "<h4 style='margin-top:16px;color:#9f1239;'>Stagger does not match</h4>"
                "<p>These tasks are not placed on the calendar. Correct the due date so it falls in that stagger's filing month.</p>"
                "<table class='table table-sm table-bordered'><thead><tr><th>Task</th><th>Date</th><th>Stagger</th><th>Note</th></tr></thead><tbody>%s</tbody></table>"
                % "".join(wrong_rows)
            )
        weekly_id = "o_vtf_weekly_%s" % self.id
        list_id = "o_vtf_list_%s" % self.id
        months_html = month_calendar(month_start.year, month_start.month) + month_calendar(next_start.year, next_start.month)
        return """
            <style>
                .o_vtf_toggle { display:flex; gap:8px; margin:0 0 12px; }
                .o_vtf_toggle label { margin:0; padding:6px 12px; border:1px solid #20485b; border-radius:4px; cursor:pointer; color:#20485b; background:#fff; font-weight:700; }
                .o_vtf_board input { position:absolute; opacity:0; pointer-events:none; }
                .o_vtf_list_pane { display:none; }
                #%s:checked ~ .o_vtf_toggle .o_vtf_weekly_btn,
                #%s:checked ~ .o_vtf_toggle .o_vtf_list_btn { background:#20485b; color:#fff; }
                #%s:checked ~ .o_vtf_weekly_pane { display:none; }
                #%s:checked ~ .o_vtf_list_pane { display:block; }
                .o_vtf_cal table { width:100%%; table-layout:fixed; background:#fff; margin-bottom:16px; }
                .o_vtf_cal th, .o_vtf_cal td { border:1px solid #cbd5e1; vertical-align:top; padding:4px; font-size:12px; color:#0f172a; }
                .o_vtf_cal th { background:#20485b; color:#fff; text-align:center; }
                .o_vtf_month { margin:8px 0; color:#20485b; }
                .o_vtf_day { min-height:72px; }
                .o_vtf_today { background:#ecfeff; }
                .o_vtf_empty { background:#f8fafc; }
                .o_vtf_num { font-weight:700; }
                .o_vtf_task { display:block; margin-top:2px; color:#075985; font-weight:700; line-height:1.2; white-space:normal; word-break:break-word; }
                .o_vtf_task.o_vtf_done { color:#15803d; }
                .o_vtf_task.o_vtf_in_progress { color:#1d4ed8; }
                .o_vtf_month_fold { border:1px solid #cbd5e1; border-radius:4px; margin:0 0 8px; background:#fff; }
                .o_vtf_month_fold summary { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:8px 12px; cursor:pointer; font-weight:700; color:#20485b; background:#f8fafc; list-style:none; }
                .o_vtf_month_fold summary::-webkit-details-marker { display:none; }
                .o_vtf_month_fold summary::before { content:"▸"; margin-right:8px; }
                .o_vtf_month_fold[open] summary::before { content:"▾"; }
                .o_vtf_month_fold summary span:first-of-type { flex:1 1 auto; }
                .o_vtf_month_stagger { margin-left:auto; margin-right:10px; color:#0f766e; font-weight:700; font-size:12px; white-space:nowrap; }
                .o_vtf_reset_status { margin-right:10px; padding:1px 8px; font-size:12px; font-weight:600; line-height:1.4; background:#fff; color:#20485b; border:1px solid #20485b; border-radius:4px; }
                .o_vtf_reset_status:hover { background:#20485b; color:#fff; }
                .o_vtf_month_count { background:#20485b; color:#fff; border-radius:999px; min-width:28px; padding:2px 8px; text-align:center; font-size:12px; }
                .o_vtf_list_pane table { width:100%%; table-layout:auto; margin:0; }
                .o_vtf_list_pane th, .o_vtf_list_pane td { border:1px solid #e2e8f0; padding:4px 8px; font-size:12px; vertical-align:top; }
                .o_vtf_list_pane th { background:#20485b; color:#fff; }
                .o_vtf_list_pane td.o_vtf_task_cell { max-width:280px; white-space:nowrap; }
                .o_vtf_list_pane td.o_vtf_task_cell a.o_vtf_task { font-size:11px; line-height:1.25; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; display:block; max-width:100%%; word-break:normal; }
                .o_vtf_field { width:100%%; min-width:110px; font-size:12px; border:1px solid #cbd5e1; border-radius:3px; padding:3px 6px; background:#f8fafc; color:#0f172a; resize:vertical; }
                .o_vtf_field:disabled { border-color:transparent; background:transparent; resize:none; cursor:default; opacity:1; }
                .o_form_view.o_form_editable .o_vtf_field:not(:disabled) { background:#fff; border-color:#94a3b8; }
                .o_vtf_status_cell select.o_vtf_status { font-weight:700; }
                .o_vtf_status_todo select, .o_vtf_status_todo { color:#475569; }
                .o_vtf_status_in_progress select, .o_vtf_status_in_progress { color:#1d4ed8; }
                .o_vtf_status_done select, .o_vtf_status_done { color:#15803d; }
                .o_vtf_status_hold select, .o_vtf_status_hold { color:#b45309; }
                .o_vtf_status_follow_up select, .o_vtf_status_follow_up { color:#7c3aed; }
                .o_vtf_status_cancelled select, .o_vtf_status_cancelled { color:#b91c1c; }
                .o_vtf_row_done { background:#f0fdf4; }
                /* List view: compact, fits the window, one line per task */
                .o_vtf_list_pane table.o_vtf_list_table { table-layout:fixed; width:100%%; }
                .o_vtf_list_pane .o_vtf_list_table th, .o_vtf_list_pane .o_vtf_list_table td { padding:2px 6px !important; line-height:1.3; vertical-align:middle !important; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; height:auto !important; }
                .o_vtf_list_pane td.o_vtf_task_cell { max-width:none; }
                .o_vtf_list_pane .o_vtf_list_table select.o_vtf_status { padding:0 2px; height:22px; min-width:0; width:100%%; font-size:12px; }
                .o_vtf_list_pane .o_vtf_list_table .o_vtf_field:disabled.o_vtf_text { display:none; }
                .o_vtf_list_pane .o_vtf_list_table .o_vtf_field:not(:disabled) + .o_vtf_short { display:none; }
                .o_vtf_list_pane .o_vtf_short { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
                .o_vtf_list_pane .o_vtf_list_table .o_vtf_field.o_vtf_text:not(:disabled) { min-width:0; }
                /* whole line coloured by status: green Done (submitted), orange In Progress, red Follow Up */
                .o_vtf_list_pane tr.o_vtf_list_row td { color:inherit; }
                .o_vtf_list_pane tr.o_vtf_list_row td, .o_vtf_list_pane tr.o_vtf_list_row td a.o_vtf_task,
                .o_vtf_list_pane tr.o_vtf_list_row td select.o_vtf_status, .o_vtf_list_pane tr.o_vtf_list_row td .o_vtf_short { color:var(--o_vtf_fg, inherit) !important; }
                .o_vtf_list_pane tr.o_vtf_list_row td { background:var(--o_vtf_bg, transparent) !important; }
                .o_vtf_list_pane tr.o_vtf_list_row td select.o_vtf_status:disabled { background:transparent !important; }
                .o_vtf_list_pane td.o_vtf_score { font-weight:700; white-space:nowrap; }
                .o_vtf_month_fold > summary .o_vtf_excel { margin-left:auto; margin-right:6px; background:#16a34a; color:#fff !important; border:0; font-weight:700; padding:2px 10px; }
                .o_vtf_month_fold > summary .o_vtf_excel + .o_vtf_reset_status { margin-left:0 !important; }
                .o_vtf_list_pane .o_vtf_score_bar { display:inline-block; width:40px; height:7px; margin-right:5px; vertical-align:middle;
                    background:#e2e8f0; border-radius:4px; overflow:hidden; }
                .o_vtf_list_pane .o_vtf_score_bar i { display:block; height:100%%; background:#16a34a; }
                .o_vtf_list_pane tr.o_vtf_st_done { --o_vtf_bg:rgba(22,163,74,.22); --o_vtf_fg:#16a34a; }
                .o_vtf_list_pane tr.o_vtf_st_in_progress { --o_vtf_bg:rgba(245,158,11,.22); --o_vtf_fg:#f59e0b; }
                .o_vtf_list_pane tr.o_vtf_st_follow_up { --o_vtf_bg:rgba(220,38,38,.22); --o_vtf_fg:#dc2626; }
                .o_vtf_list_pane tr.o_vtf_st_hold { --o_vtf_bg:rgba(168,85,247,.22); --o_vtf_fg:#a855f7; }
                .o_vtf_list_pane tr.o_vtf_st_cancelled { --o_vtf_bg:rgba(100,116,139,.22); --o_vtf_fg:#64748b; }
            </style>
            <div class="o_form_label" style="margin-bottom:8px;">%s and %s — VAT filing from tasks of all users (Change User does not filter VTF). Repeat stagger shows the next quarters without creating tasks. Only these two months are shown.</div>
            <div class="o_vtf_board o_vtf_cal">
                <input type="radio" name="o_vtf_view_%s" id="%s"/>
                <input type="radio" name="o_vtf_view_%s" id="%s" checked="checked"/>
                <div class="o_vtf_toggle">
                    <label class="o_vtf_list_btn" for="%s">List view</label>
                    <label class="o_vtf_weekly_btn" for="%s">Calendar view</label>
                </div>
                <div class="o_vtf_weekly_pane">%s</div>
                <div class="o_vtf_list_pane">%s</div>
            </div>
            %s
        """ % (
            weekly_id,
            list_id,
            list_id,
            list_id,
            html_escape(month_start.strftime("%B %Y")),
            html_escape(next_start.strftime("%B %Y")),
            self.id,
            weekly_id,
            self.id,
            list_id,
            list_id,
            weekly_id,
            months_html,
            "".join(list_month_blocks),
            wrong_html,
        )

    def _build_stagger_matrix_html(self):
        self.ensure_one()
        return self.env["project.task"]._erp_stagger_matrix_table_html()

    def _build_timesheet_dashboard_html(self):
        self.ensure_one()
        Line = self.env["account.analytic.line"].sudo()
        today = fields.Date.context_today(self)
        start = fields.Date.add(today, days=-30)
        domain = [
            ("date", ">=", fields.Date.to_string(start)),
            ("date", "<=", fields.Date.to_string(today)),
        ]
        if "project_id" in Line._fields:
            domain.append(("project_id", "!=", False))
        user_ids = self._selected_user_ids() if self.assigned_scope != "all" else []
        if user_ids and "employee_id" in Line._fields:
            domain = [
                "|",
                ("user_id", "in", user_ids),
                ("employee_id.user_id", "in", user_ids),
            ] + domain
        elif user_ids:
            domain.append(("user_id", "in", user_ids))
        lines = Line.search(domain, order="date desc, id desc", limit=500)
        rows = []
        for index, line in enumerate(lines, start=1):
            task = line.task_id if "task_id" in line._fields else self.env["project.task"]
            project = line.project_id if "project_id" in line._fields else (task.project_id if task else False)
            employee = ""
            if "employee_id" in line._fields and line.employee_id:
                employee = line.employee_id.display_name
            elif line.user_id:
                employee = line.user_id.display_name
            hours = "%.2f" % (getattr(line, "unit_amount", 0.0) or 0.0)
            rows.append(
                "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class='text-right'>%s</td></tr>"
                % (
                    index,
                    html_escape(self._format_dashboard_short_date(line.date) if line.date else "-"),
                    html_escape(employee or "-"),
                    html_escape(project.display_name if project else "-"),
                    html_escape(task.display_name or "-") if task else "-",
                    html_escape(line.name or "-"),
                    html_escape(hours),
                )
            )
        if not rows:
            rows = ["<tr><td colspan='6'>No timesheet lines in the last 30 days.</td></tr>"]
        return """
            <div class="o_form_label" style="margin-bottom:8px;">Last 30 days (%s to %s) — %s line(s)</div>
            <div class="table-responsive"><table class="table table-sm table-bordered">
                <thead><tr><th>Sr.</th><th>Date</th><th>Employee</th><th>Project</th><th>Task</th><th>Description</th><th class="text-right">Hours</th></tr></thead>
                <tbody>%s</tbody>
            </table></div>
        """ % (
            html_escape(self._format_dashboard_short_date(start)),
            html_escape(self._format_dashboard_short_date(today)),
            len(lines),
            "".join(rows),
        )

    def _get_dashboard_dt_logs(self):
        self.ensure_one()
        DT = self.env["document.transmission"].with_context(active_test=False).sudo()
        domain = []
        user_ids = self._selected_user_ids()
        if self.assigned_scope != "all" and user_ids:
            domain = [
                "|",
                ("user_id", "in", user_ids),
                ("cc_user_ids", "in", user_ids),
            ]
        return DT.search(domain, order="create_date desc,id desc", limit=300)

    def _build_my_dt_html(self):
        """My DT tab — document.transmission rows for assigned users (replaces Attachments)."""
        self.ensure_one()
        if "document.transmission" not in self.env:
            return "<div class='o_form_label'>%s</div>" % html_escape(
                _("DT-Log module is not installed.")
            )
        records = self._get_dashboard_dt_logs().filtered(lambda rec: (rec.state or "") != "closed")
        grouped = {key: [] for key, _label in self._due_bucket_labels()}
        for rec in records:
            grouped[self._due_bucket_key(rec.date or rec.create_date)].append(rec)
        state_labels = dict(records._fields["state"].selection) if records and "state" in records._fields else {}
        grouped_rows = {}
        for key, _label in self._due_bucket_labels():
            bucket = sorted(
                grouped[key],
                key=lambda rec: (fields.Date.to_date(rec.date or rec.create_date) or fields.Date.context_today(self), rec.id or 0),
            )
            rows = []
            for index, rec in enumerate(bucket, start=1):
                due = rec.date or rec.create_date
                rows.append(
                    "<tr><td>%s</td><td><a href='%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (
                        index,
                        self._record_url("document.transmission", rec.id),
                        html_escape(rec.name or "-"),
                        html_escape(rec.subject or "-"),
                        html_escape(rec.partner_id.display_name if rec.partner_id else "-"),
                        html_escape(rec.project_id.display_name if rec.project_id else "-"),
                        html_escape(rec.user_id.display_name if rec.user_id else "-"),
                        html_escape(state_labels.get(rec.state, rec.state or "-")),
                        html_escape(self._format_dashboard_short_date(due) if due else "-"),
                        self._aging_days(due),
                    )
                )
            grouped_rows[key] = rows
        return self._render_due_bucket_table(
            "My DT",
            "DT-Log(s)",
            "<th>Sr.</th><th>DT Number</th><th>Subject</th><th>Client</th><th>Project</th><th>Assigned To</th><th>Status</th><th>Date</th><th>Aging Days</th>",
            grouped_rows,
            9,
        )

    def read(self, fields=None, load="_classic_read"):
        """Rebuild activity buckets on each open so a new due date leaves Overdue immediately."""
        if fields and not {"activity_status_html", "my_task_html", "vtf_dashboard_html"}.intersection(fields):
            return super().read(fields, load)
        if not self.env.context.get("erp_skip_dashboard_live_refresh"):
            refreshed = getattr(self.env.cr, "_erp_dash_refreshed_ids", set())
            pending = self.filtered(lambda dashboard: dashboard.id not in refreshed)
            if pending:
                pending.with_context(erp_skip_dashboard_live_refresh=True)._refresh_live_activity_sections()
                refreshed = set(refreshed)
                refreshed.update(pending.ids)
                self.env.cr._erp_dash_refreshed_ids = refreshed
        return super().read(fields, load)

    def _refresh_live_activity_sections(self):
        self.env["project.task"].invalidate_cache()
        for dashboard in self:
            dashboard.with_context(erp_skip_dashboard_live_refresh=True).write({
                # User bar too: dashboards made before a bar change (e.g. global search) get it on open.
                "dashboard_user_bar_html": dashboard._build_dashboard_user_bar_html(),
                "activity_status_html": dashboard._build_activity_status_html(),
                "my_task_html": dashboard._build_my_task_html(),
                "vtf_dashboard_html": dashboard._build_vtf_dashboard_html(),
            })

    def action_refresh_live_activity_sections(self):
        """Public RPC for VTF/My Task HTML rebuild after Save."""
        self._refresh_live_activity_sections()
        return True

    def action_open_dashboard_payment(self):
        """Payment tab on My Activity Dashboard (moved off the Budget sidebar)."""
        return self.env["erp.forecast"].action_open_company_payment_plan()

    @api.model
    def open_dashboard_action(self):
        dashboard = self.create({})
        return {
            "type": "ir.actions.act_window",
            "name": _("My Dashboard"),
            "res_model": "erp.service.dashboard",
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_service_dashboard_view_form").id, "form")],
            "view_id": self.env.ref("co_erp_tally.erp_service_dashboard_view_form").id,
            "res_id": dashboard.id,
            "target": "current",
        }

    @api.model
    def open_all_activity_dashboard_action(self):
        dashboard = self.create({"name": _("All Activity Dashboard"), "assigned_scope": "all", "assigned_user_ids": [(5, 0, 0)]})
        dashboard._refresh_all_activity_dashboard_counters()
        return {
            "type": "ir.actions.act_window",
            "name": _("All Activity Dashboard"),
            "res_model": "erp.service.dashboard",
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_service_all_activity_dashboard_view_form").id, "form")],
            "view_id": self.env.ref("co_erp_tally.erp_service_all_activity_dashboard_view_form").id,
            "res_id": dashboard.id,
            "target": "current",
        }

    def _all_activity_records(self):
        self.ensure_one()
        return self.env["mail.activity"].with_context(active_test=False, allowed_company_ids=self.env["res.company"].sudo().search([]).ids).sudo().search([], order="date_deadline asc,id desc")

    def _all_activity_tasks(self):
        self.ensure_one()
        Task = self.env["project.task"].with_context(active_test=False).sudo()
        activity_tasks = self._all_activity_records().mapped("task_id")
        return (Task.search([]) | activity_tasks).exists()

    def _all_activity_projects(self):
        self.ensure_one()
        Project = self.env["project.project"].with_context(active_test=False).sudo()
        return (Project.search([]) | self._all_activity_tasks().mapped("project_id")).exists()

    def _all_activity_contracts(self):
        self.ensure_one()
        Contract = self.env["erp.service.contract"].with_context(active_test=False).sudo()
        return (Contract.search([]) | self._all_activity_tasks().mapped("service_contract_id")).exists()

    def _refresh_all_activity_dashboard_counters(self):
        for dashboard in self:
            activities = dashboard._all_activity_records()
            today = fields.Date.context_today(dashboard)
            dashboard.all_activity_total = len(activities)
            dashboard.all_activity_overdue = len(activities.filtered(lambda activity: activity.date_deadline and activity.date_deadline < today and activity.state != "done"))
            dashboard.all_activity_done = len(activities.filtered(lambda activity: activity.state == "done"))
            dashboard.all_activity_users = len(activities.mapped("user_id"))
            dashboard.all_activity_companies = len((activities.mapped("company_id") | dashboard.env["res.company"].sudo().search([])).exists())

    def _activity_state_label(self, activity):
        state = getattr(activity, "state", False) or getattr(activity, "activity_state", False) or "open"
        return dict(activity._fields.get("state").selection).get(state, state.title()) if "state" in activity._fields else state.title()

    def _build_all_activity_dashboard_html(self):
        self.ensure_one()
        self._refresh_all_activity_dashboard_counters()
        activities = self._all_activity_records()
        tasks = self._all_activity_tasks()
        projects = self._all_activity_projects()
        contracts = self._all_activity_contracts()
        partners = self.env["res.partner"].sudo().browse()
        if "partner_id" in activities._fields:
            partners |= activities.mapped("partner_id")
        if "partner_id" in tasks._fields:
            partners |= tasks.mapped("partner_id")
        if "partner_id" in contracts._fields:
            partners |= contracts.mapped("partner_id")
        customer_count = len(partners) or self.env["res.partner"].sudo().search_count([("customer_rank", ">", 0)])
        today = fields.Date.context_today(self)
        due_today = activities.filtered(lambda activity: activity.date_deadline == today and activity.state != "done")
        upcoming = activities.filtered(lambda activity: activity.date_deadline and today < activity.date_deadline <= today + relativedelta(days=7) and activity.state != "done")
        by_company = {}
        for activity in activities:
            company = activity.company_id or self.env.company
            by_company.setdefault(company.display_name, {"total": 0, "overdue": 0, "done": 0})
            by_company[company.display_name]["total"] += 1
            by_company[company.display_name]["overdue"] += 1 if activity.date_deadline and activity.date_deadline < today and activity.state != "done" else 0
            by_company[company.display_name]["done"] += 1 if activity.state == "done" else 0
        company_rows = "".join(
            "<tr><td>%s</td><td>%s</td><td class='o_erp_warn'>%s</td><td class='o_erp_good'>%s</td><td><span class='o_erp_mini_bar'><i style='width:%s%%'></i></span></td></tr>"
            % (
                html_escape(name),
                vals["total"],
                vals["overdue"],
                vals["done"],
                int((vals["done"] * 100.0 / vals["total"]) if vals["total"] else 0),
            )
            for name, vals in sorted(by_company.items(), key=lambda item: item[1]["total"], reverse=True)[:10]
        )
        user_rows = []
        for user in activities.mapped("user_id").sorted(lambda rec: rec.display_name or "")[:12]:
            rows = activities.filtered(lambda activity: activity.user_id == user)
            overdue = len(rows.filtered(lambda activity: activity.date_deadline and activity.date_deadline < today and activity.state != "done"))
            done = len(rows.filtered(lambda activity: activity.state == "done"))
            user_rows.append(
                "<tr><td>%s</td><td>%s</td><td class='o_erp_warn'>%s</td><td>%s</td><td class='o_erp_good'>%s%%</td></tr>"
                % (html_escape(user.display_name), len(rows), overdue, len(rows.filtered(lambda activity: activity.date_deadline == today)), int(done * 100.0 / len(rows)) if rows else 0)
            )
        recent_rows = []
        for index, activity in enumerate(activities[:18], start=1):
            record_name = activity.res_name or activity.summary or "-"
            recent_rows.append(
                "<tr><td>%s</td><td><a href='%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                % (
                    index,
                    self._record_url("mail.activity", activity.id),
                    html_escape(activity.summary or activity.activity_type_id.display_name or "Activity"),
                    html_escape(record_name),
                    html_escape(activity.user_id.display_name or "-"),
                    html_escape(activity.company_id.display_name or "-"),
                    html_escape(self._format_dashboard_short_date(activity.date_deadline)),
                )
            )
        source_values = [
            ("Tasks", len(activities.filtered(lambda activity: activity.res_model == "project.task")), "#14b8a6"),
            ("Tickets", len(activities.filtered(lambda activity: activity.res_model == "helpdesk.ticket")), "#2563eb"),
            ("Other", len(activities.filtered(lambda activity: activity.res_model not in ("project.task", "helpdesk.ticket"))), "#a855f7"),
        ]
        total_sources = sum(value for _label, value, _color in source_values) or 1
        source_legend = "".join(
            "<div class='o_erp_legend'><span style='background:%s'></span><em>%s</em><strong>%s (%s%%)</strong></div>"
            % (color, html_escape(label), value, int(value * 100.0 / total_sources))
            for label, value, color in source_values
        )
        max_chart = max([self.all_activity_overdue, len(due_today), len(upcoming), self.all_activity_done, 1])
        bars = [
            ("Overdue", self.all_activity_overdue, "#ef4444"),
            ("Today", len(due_today), "#f59e0b"),
            ("7 Days", len(upcoming), "#3b82f6"),
            ("Done", self.all_activity_done, "#22c55e"),
        ]
        bar_html = "".join(
            "<div class='o_erp_bar_col'><div><i style='height:%s%%;background:%s'></i></div><strong>%s</strong><span>%s</span></div>"
            % (int(value * 100.0 / max_chart), color, value, html_escape(label))
            for label, value, color in bars
        )
        financial_html = self._build_all_activity_financial_dashboard_html()
        forecast_html = self._build_all_activity_forecast_dashboard_html()
        return """
            <style>
                .o_erp_all_activity_dash{background:#070d13;color:#dbe3ee;padding:18px 20px 22px;border-radius:8px;margin-top:6px;}
                .o_erp_all_activity_dash h2{color:#fff;margin:0;font-size:24px;font-weight:700;}
                .o_erp_all_activity_dash .o_erp_sub{color:#b7c4d1;margin:6px 0 18px;}
                .o_erp_all_cards{display:grid;grid-template-columns:repeat(5,minmax(150px,1fr));gap:14px;margin-bottom:18px;}
                .o_erp_all_card{display:grid;grid-template-columns:52px 1fr;gap:12px;align-items:center;background:linear-gradient(135deg,#151f29,#0f1720);border:1px solid rgba(148,163,184,.26);border-radius:8px;padding:16px;min-height:96px;}
                .o_erp_all_card:hover{border-color:rgba(216,180,254,.55);text-decoration:none;}
                .o_erp_all_icon{width:52px;height:52px;border-radius:50%%;display:flex;align-items:center;justify-content:center;color:#fff;font-size:22px;}
                .o_erp_all_card span{display:block;color:#cbd5e1;font-size:13px;}
                .o_erp_all_card strong{display:block;color:#fff;font-size:27px;line-height:1.1;margin-top:4px;}
                .o_erp_all_grid{display:grid;grid-template-columns:1.08fr .92fr 1fr;gap:16px;margin-bottom:16px;}
                .o_erp_panel{background:linear-gradient(135deg,#121c25,#0d151d);border:1px solid rgba(148,163,184,.25);border-radius:8px;padding:16px;}
                .o_erp_panel h3{color:#fff;font-size:16px;margin:0 0 14px;display:flex;gap:8px;align-items:center;}
                .o_erp_legend{display:flex;align-items:center;gap:9px;margin:10px 0;color:#cbd5e1;}
                .o_erp_legend span{width:12px;height:12px;border-radius:50%%;display:inline-block;}
                .o_erp_legend em{font-style:normal;flex:1;}
                .o_erp_bars{height:210px;display:flex;align-items:flex-end;gap:22px;padding:10px 6px 0;}
                .o_erp_bar_col{flex:1;text-align:center;color:#cbd5e1;}
                .o_erp_bar_col div{height:150px;display:flex;align-items:flex-end;justify-content:center;border-bottom:1px solid rgba(148,163,184,.22);}
                .o_erp_bar_col i{width:34px;border-radius:6px 6px 0 0;display:block;min-height:4px;}
                .o_erp_bar_col strong{display:block;color:#fff;margin-top:8px;}
                .o_erp_all_table{width:100%%;border-collapse:collapse;color:#dbe3ee;}
                .o_erp_all_table th,.o_erp_all_table td{padding:10px;border-bottom:1px solid rgba(148,163,184,.18);font-size:13px;}
                .o_erp_all_table th{color:#c084fc;text-align:left;background:rgba(255,255,255,.03);}
                .o_erp_all_table a{color:#67e8f9;}
                .o_erp_good{color:#4ade80!important}.o_erp_warn{color:#f87171!important}
                .o_erp_mini_bar{display:block;height:7px;background:rgba(148,163,184,.16);border-radius:99px;overflow:hidden;min-width:90px;}
                .o_erp_mini_bar i{display:block;height:100%%;background:#4ade80;}
                .o_erp_filter_list{display:grid;gap:12px;}
                .o_erp_filter_row{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid rgba(148,163,184,.18);padding-bottom:10px;color:#cbd5e1;}
                .o_erp_pill{background:linear-gradient(135deg,#0f766e,#14b8a6);color:#fff;border-radius:6px;padding:6px 10px;font-weight:700;font-size:11px;}
                .o_erp_fin_grid{display:grid;grid-template-columns:1.05fr .95fr;gap:16px;margin-top:16px;}
                .o_erp_fin_cards{display:grid;grid-template-columns:repeat(4,minmax(120px,1fr));gap:10px;margin-bottom:14px;}
                .o_erp_fin_card{background:rgba(15,23,42,.72);border:1px solid rgba(148,163,184,.22);border-radius:8px;padding:12px;}
                .o_erp_fin_card span{display:block;color:#94a3b8;font-size:11px;text-transform:uppercase;}
                .o_erp_fin_card strong{display:block;color:#fff;font-size:20px;margin-top:5px;}
                .o_erp_forecast_note{color:#94a3b8;font-size:12px;margin-top:8px;}
                @media(max-width:1200px){.o_erp_all_cards{grid-template-columns:repeat(2,minmax(150px,1fr));}.o_erp_all_grid{grid-template-columns:1fr;}}
            </style>
            <div class="o_erp_all_activity_dash">
                <h2>All Activity Dashboard</h2>
                <div class="o_erp_sub">All users and all companies activity overview with live ERP Services data.</div>
                <div class="o_erp_all_cards">
                    <a class="o_erp_all_card" href="%s"><div class="o_erp_all_icon" style="background:#7c3aed"><i class="fa fa-calendar-check-o"></i></div><div><span>Total Activities</span><strong>%s</strong></div></a>
                    <a class="o_erp_all_card" href="%s"><div class="o_erp_all_icon" style="background:#ef4444"><i class="fa fa-warning"></i></div><div><span>Overdue</span><strong>%s</strong></div></a>
                    <a class="o_erp_all_card" href="%s"><div class="o_erp_all_icon" style="background:#22c55e"><i class="fa fa-check"></i></div><div><span>Done</span><strong>%s</strong></div></a>
                    <a class="o_erp_all_card" href="%s"><div class="o_erp_all_icon" style="background:#2563eb"><i class="fa fa-tasks"></i></div><div><span>Tasks</span><strong>%s</strong></div></a>
                    <a class="o_erp_all_card" href="%s"><div class="o_erp_all_icon" style="background:#a855f7"><i class="fa fa-users"></i></div><div><span>Customers</span><strong>%s</strong></div></a>
                </div>
                <div class="o_erp_all_grid">
                    <div class="o_erp_panel"><h3><i class="fa fa-bar-chart"></i> Activity Summary</h3><div class="o_erp_bars">%s</div></div>
                    <div class="o_erp_panel"><h3><i class="fa fa-pie-chart"></i> Source Overview</h3>%s</div>
                    <div class="o_erp_panel"><h3><i class="fa fa-sliders"></i> Selected Options</h3><div class="o_erp_filter_list">
                        <div class="o_erp_filter_row"><span>Scope</span><strong class="o_erp_pill">SHOW ALL</strong></div>
                        <div class="o_erp_filter_row"><span>Companies</span><strong>%s</strong></div>
                        <div class="o_erp_filter_row"><span>Users</span><strong>%s</strong></div>
                        <div class="o_erp_filter_row"><span>Projects</span><strong>%s</strong></div>
                        <div class="o_erp_filter_row"><span>CPTs</span><strong>%s</strong></div>
                    </div></div>
                </div>
                <div class="o_erp_panel" style="margin-bottom:16px;"><h3><i class="fa fa-building"></i> Company Activity KPIs</h3><table class="o_erp_all_table"><thead><tr><th>Company</th><th>Activities</th><th>Overdue</th><th>Done</th><th>Completion</th></tr></thead><tbody>%s</tbody></table></div>
                <div class="o_erp_all_grid" style="grid-template-columns:1fr 1.4fr;">
                    <div class="o_erp_panel"><h3><i class="fa fa-user"></i> User Workload</h3><table class="o_erp_all_table"><thead><tr><th>User</th><th>Total</th><th>Overdue</th><th>Today</th><th>Done %%</th></tr></thead><tbody>%s</tbody></table></div>
                    <div class="o_erp_panel"><h3><i class="fa fa-list"></i> Latest Activities</h3><table class="o_erp_all_table"><thead><tr><th>Sr.</th><th>Activity</th><th>Record</th><th>User</th><th>Company</th><th>Due</th></tr></thead><tbody>%s</tbody></table></div>
                </div>
                <div class="o_erp_fin_grid">%s%s</div>
            </div>
        """ % (
            self._list_url("mail.activity"),
            self.all_activity_total,
            self._list_url("mail.activity"),
            self.all_activity_overdue,
            self._list_url("mail.activity"),
            self.all_activity_done,
            self._list_url("project.task"),
            len(tasks),
            self._list_url("res.partner"),
            customer_count,
            bar_html,
            source_legend,
            self.all_activity_companies,
            self.all_activity_users,
            len(projects),
            len(contracts),
            company_rows or "<tr><td colspan='5'>No activity found.</td></tr>",
            "".join(user_rows) or "<tr><td colspan='5'>No user activity found.</td></tr>",
            "".join(recent_rows) or "<tr><td colspan='6'>No activities found.</td></tr>",
            financial_html,
            forecast_html,
        )

    def _month_range(self, month_date):
        start = month_date.replace(day=1)
        end = start + relativedelta(months=1, days=-1)
        return start, end

    def _financial_bucket(self, start, end):
        Contract = self.env["erp.service.contract"].with_context(active_test=False).sudo()
        Line = self.env["erp.service.contract.line"].with_context(active_test=False).sudo()
        contracts = Contract.search([("contract_initiated_date", ">=", start), ("contract_initiated_date", "<=", end)])
        if not contracts:
            contracts = Contract.search([("create_date", ">=", fields.Datetime.to_string(start)), ("create_date", "<=", fields.Datetime.to_string(end + relativedelta(days=1)))])
        lines = Line.search([("invoice_due_date", ">=", start), ("invoice_due_date", "<=", end)])
        order_value = sum(contracts.mapped("contract_amount")) or sum(contracts.mapped("invoice_value"))
        invoice_value = sum(lines.mapped("invoice_amount")) or sum(lines.mapped("amount"))
        payment_value = sum(lines.mapped("payment_amount")) or sum(lines.filtered(lambda line: line.invoice_status == "paid").mapped("amount"))
        forecast_value = sum(lines.filtered(lambda line: line.invoice_status in ("draft", "open", "manual")).mapped("amount"))
        return {
            "orders": order_value,
            "forecast": forecast_value,
            "invoice": invoice_value,
            "payment": payment_value,
        }

    def _build_all_activity_financial_dashboard_html(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        current_start, current_end = self._month_range(today)
        last_start, last_end = self._month_range(today - relativedelta(months=1))
        last_year_start, last_year_end = self._month_range(today - relativedelta(years=1))
        rows_data = [
            ("Current Month", self._financial_bucket(current_start, current_end)),
            ("Last Month", self._financial_bucket(last_start, last_end)),
            ("Last Year Same Month", self._financial_bucket(last_year_start, last_year_end)),
        ]
        current = rows_data[0][1]
        rows = "".join(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (
                html_escape(label),
                self._format_money(vals["orders"]),
                self._format_money(vals["forecast"]),
                self._format_money(vals["invoice"]),
                self._format_money(vals["payment"]),
            )
            for label, vals in rows_data
        )
        max_value = max([value for _label, vals in rows_data for value in vals.values()] + [1.0])
        bars = "".join(
            "<div class='o_erp_bar_col'><div><i style='height:%s%%;background:%s'></i></div><strong>%s</strong><span>%s</span></div>"
            % (int(value * 100.0 / max_value), color, self._compact_money(value), html_escape(label))
            for label, value, color in [
                ("Orders", current["orders"], "#a855f7"),
                ("Forecast", current["forecast"], "#3b82f6"),
                ("Invoice", current["invoice"], "#14b8a6"),
                ("Payment", current["payment"], "#22c55e"),
            ]
        )
        cards = "".join(
            "<div class='o_erp_fin_card'><span>%s</span><strong>%s</strong></div>"
            % (label, self._compact_money(value))
            for label, value in [
                ("Monthly Cont. Order", current["orders"]),
                ("Forecast", current["forecast"]),
                ("Invoice", current["invoice"]),
                ("Payment", current["payment"]),
            ]
        )
        return """
            <div class="o_erp_panel">
                <h3><i class="fa fa-money"></i> Financial Dashboard</h3>
                <div class="o_erp_fin_cards">%s</div>
                <div class="o_erp_bars">%s</div>
                <table class="o_erp_all_table">
                    <thead><tr><th>Period</th><th>Cont. Order</th><th>Forecast</th><th>Invoice</th><th>Payment</th></tr></thead>
                    <tbody>%s</tbody>
                </table>
            </div>
        """ % (cards, bars, rows)

    def _build_all_activity_forecast_dashboard_html(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        history = []
        for offset in range(6, 0, -1):
            start, end = self._month_range(today - relativedelta(months=offset))
            history.append(self._financial_bucket(start, end))
        weights = [1, 2, 3, 4, 5, 6]
        weight_total = float(sum(weights))
        base = {}
        for key in ("orders", "forecast", "invoice", "payment"):
            base[key] = sum(history[index].get(key, 0.0) * weights[index] for index in range(len(weights))) / weight_total if history else 0.0
        rows = []
        bar_values = []
        for offset in range(1, 13):
            month = today + relativedelta(months=offset)
            decay = max(0.86, 1.0 - ((offset - 1) * 0.012))
            growth = 1.0 + min(offset, 6) * 0.006
            vals = {
                "orders": base["orders"] * growth,
                "forecast": base["forecast"] * decay,
                "invoice": base["invoice"] * growth,
                "payment": base["payment"] * decay,
            }
            bar_values.append(vals["invoice"])
            rows.append(
                "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                % (
                    html_escape(month.strftime("%b %Y")),
                    self._format_money(vals["orders"]),
                    self._format_money(vals["forecast"]),
                    self._format_money(vals["invoice"]),
                    self._format_money(vals["payment"]),
                )
            )
        max_value = max(bar_values + [1.0])
        bars = "".join(
            "<div class='o_erp_bar_col'><div><i style='height:%s%%;background:#14b8a6'></i></div><strong>%s</strong><span>%s</span></div>"
            % (int(value * 100.0 / max_value), self._compact_money(value), html_escape((today + relativedelta(months=index + 1)).strftime("%b")))
            for index, value in enumerate(bar_values[:6])
        )
        return """
            <div class="o_erp_panel">
                <h3><i class="fa fa-line-chart"></i> Forecast</h3>
                <div class="o_erp_bars">%s</div>
                <table class="o_erp_all_table">
                    <thead><tr><th>Month</th><th>Cont. Order</th><th>Forecast</th><th>Invoice</th><th>Payment</th></tr></thead>
                    <tbody>%s</tbody>
                </table>
                <div class="o_erp_forecast_note">Forecast uses weighted average from the last 6 months. It does not create accounting or billing entries.</div>
            </div>
        """ % (bars, "".join(rows))

    def _open_mail_activity_action(self, domain=None, name=False):
        action = self.env.ref("co_erp_tally.mail_activity_all_action", raise_if_not_found=False)
        action = action.read()[0] if action else {
            "type": "ir.actions.act_window",
            "name": _("All Activities"),
            "res_model": "mail.activity",
            "view_mode": "tree,form,pivot,graph",
        }
        action["domain"] = list(domain or [])
        if name:
            action["name"] = name
        return action

    def action_open_all_activities(self):
        self.ensure_one()
        return self._open_mail_activity_action([("id", "in", self._all_activity_records().ids or [0])], _("All Activities"))

    def action_open_overdue_activities(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        activities = self._all_activity_records().filtered(lambda activity: activity.date_deadline and activity.date_deadline < today and activity.state != "done")
        return self._open_mail_activity_action([("id", "in", activities.ids or [0])], _("Overdue Activities"))

    def action_open_done_activities(self):
        self.ensure_one()
        activities = self._all_activity_records().filtered(lambda activity: activity.state == "done")
        return self._open_mail_activity_action([("id", "in", activities.ids or [0])], _("Done Activities"))

    def action_open_all_activity_tasks(self):
        action = self.env.ref("project.action_view_all_task").read()[0]
        action["domain"] = [("id", "in", self._all_activity_tasks().ids or [0])]
        return action

    def _open_contract_action(self, domain=None):
        action = self.env.ref("co_erp_tally.erp_service_contract_action").read()[0]
        combined_domain = list(domain or [])
        contracts = self._get_dashboard_contracts()
        combined_domain.append(("id", "in", contracts.ids or [0]))
        action["domain"] = combined_domain
        return action

    def action_open_all_contracts(self):
        return self._open_contract_action()

    def action_open_all_profiles(self):
        return self._open_contract_action()

    def action_open_active_contracts(self):
        return self._open_contract_action([("active", "=", True)])

    def action_open_expiring_contracts(self):
        return self._open_contract_action([("is_expiring_soon", "=", True), ("active", "=", True)])

    def action_open_billing_lines(self):
        action = self.env.ref("co_erp_tally.erp_service_contract_line_action").read()[0]
        domain = [("invoice_status", "in", ("draft", "open", "manual"))]
        contracts = self._get_dashboard_contracts()
        if contracts:
            domain.append(("contract_id", "in", contracts.ids))
        action["domain"] = domain
        return action

    def action_open_tasks(self):
        action = self.env.ref("project.action_view_task").read()[0]
        domain = [("id", "in", self._get_dashboard_tasks().ids or [0])]
        action["domain"] = domain
        return action

    def action_open_projects(self):
        action = self.env.ref("project.open_view_project_all").read()[0]
        action["domain"] = [("id", "in", self._get_dashboard_projects().ids or [0])]
        return action
