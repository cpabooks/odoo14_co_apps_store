# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape

DEFAULT_AUTO_AMOUNT = 1.0
MAX_PERIOD_ITERATIONS = 600


class ErpServiceBulkActivityGenerator(models.AbstractModel):
    _name = "erp.service.bulk.activity.generator"
    _description = "Bulk Activity Period Generator"

    @api.model
    def _period_months(self, period_type):
        return {
            "month": 1,
            "quarter": 3,
            "year": 12,
            "once": 0,
        }.get(period_type or "once", 0)

    @api.model
    def _task_anchor_date(self, task):
        for field_name in (
            "date_start",
            "cpabooks_shell_contract_initiated",
            "cpabooks_shell_contract_start",
        ):
            if field_name in task._fields and task[field_name]:
                return fields.Date.to_date(task[field_name])
        if task.create_date:
            return fields.Date.to_date(task.create_date)
        return fields.Date.context_today(task)

    @api.model
    def _period_end_date(self, anchor, period_type, index):
        anchor = fields.Date.to_date(anchor)
        if period_type == "once":
            return anchor
        if period_type == "year":
            next_start = anchor + relativedelta(years=index + 1)
        else:
            months = self._period_months(period_type)
            next_start = anchor + relativedelta(months=months * (index + 1))
        return next_start - relativedelta(days=1)

    @api.model
    def _period_start_date(self, anchor, period_type, index):
        anchor = fields.Date.to_date(anchor)
        if index <= 0:
            return anchor
        return self._period_end_date(anchor, period_type, index - 1) + relativedelta(days=1)

    @api.model
    def _horizon_end(self, today, future_horizon):
        mapping = {
            "1_month": relativedelta(months=1),
            "2_months": relativedelta(months=2),
            "6_months": relativedelta(months=6),
            "1_year": relativedelta(years=1),
        }
        delta = mapping.get(future_horizon, relativedelta(months=1))
        return today + delta

    @api.model
    def _past_cutoff(self, today, past_period_mode):
        if past_period_mode == "last_month":
            return today - relativedelta(months=1)
        return False

    @api.model
    def _effective_period_type(self, task, scope):
        if task.period:
            return task.period
        if scope and scope.default_task_period:
            return scope.default_task_period
        return "once"

    @api.model
    def _scope_is_registration(self, scope):
        name = (scope.name or "").strip().lower() if scope else ""
        return name in ("vat registration", "ct registration")

    @api.model
    def _scope_is_vat_registration(self, scope):
        return (scope.name or "").strip().lower() == "vat registration"

    @api.model
    def _scope_is_ct_registration(self, scope):
        return (scope.name or "").strip().lower() == "ct registration"

    @api.model
    def _first_due_index(self, anchor, period_type, today, past_period_mode):
        if period_type == "once":
            return 0
        cutoff = self._past_cutoff(today, past_period_mode)
        index = 0
        while index < MAX_PERIOD_ITERATIONS:
            end = self._period_end_date(anchor, period_type, index)
            if end >= today and (not cutoff or end >= cutoff):
                return index
            index += 1
        return index

    @api.model
    def _registration_due_dates(self, task, scope, today, horizon_end):
        anchor = self._task_anchor_date(task)
        dates = []
        if self._scope_is_ct_registration(scope):
            reminder = anchor + relativedelta(years=1)
            if today <= reminder <= horizon_end:
                dates.append(reminder)
            return dates
        if self._scope_is_vat_registration(scope):
            first_quarter_end = self._period_end_date(anchor, "quarter", 0)
            index = self._first_due_index(anchor, "quarter", today, "all")
            for offset in range(2):
                due = self._period_end_date(anchor, "quarter", index + offset)
                if due < today or due > horizon_end:
                    continue
                if due > anchor + relativedelta(years=1):
                    break
                dates.append(due)
            if not dates and first_quarter_end >= today and first_quarter_end <= horizon_end:
                dates.append(first_quarter_end)
            return dates
        if scope and scope.default_task_period == "once":
            if anchor >= today and anchor <= horizon_end:
                dates.append(anchor)
        return dates

    @api.model
    def _filing_due_dates(self, task, scope, today, horizon_end, past_period_mode):
        anchor = self._task_anchor_date(task)
        period_type = self._effective_period_type(task, scope)
        if period_type == "once":
            if today <= anchor <= horizon_end:
                return [anchor]
            return []

        start_index = self._first_due_index(anchor, period_type, today, past_period_mode)
        dates = []
        index = start_index
        while index < MAX_PERIOD_ITERATIONS:
            due = self._period_end_date(anchor, period_type, index)
            if due > horizon_end:
                break
            if due >= today:
                dates.append(due)
            index += 1
        return dates

    @api.model
    def _index_for_deadline(self, anchor, period_type, deadline):
        index = 0
        while index < MAX_PERIOD_ITERATIONS:
            end = self._period_end_date(anchor, period_type, index)
            if end == deadline:
                return index
            if end > deadline:
                break
            index += 1
        return 0

    @api.model
    def _is_task_on_hold_or_cancelled(self, task):
        labels = []
        if task.stage_id and task.stage_id.name:
            labels.append(task.stage_id.name.strip().lower())
        if "state" in task._fields and task.state:
            labels.append(str(task.state).strip().lower())
        if "project_state_id" in task._fields and task.project_state_id and task.project_state_id.name:
            labels.append(task.project_state_id.name.strip().lower())
        for label in labels:
            if "hold" in label or label in ("cancelled", "canceled", "cancel"):
                return True
        return False

    @api.model
    def _scope_catalog(self):
        scopes = self.env["erp.service.contract.scope"].search([])
        return sorted(scopes, key=lambda scope: len(scope.name or ""), reverse=True)

    @api.model
    def _infer_scope_from_text(self, text):
        haystack = (text or "").lower()
        if not haystack:
            return self.env["erp.service.contract.scope"]
        for scope in self._scope_catalog():
            needle = (scope.name or "").strip().lower()
            if needle and needle in haystack:
                return scope
        return self.env["erp.service.contract.scope"]

    @api.model
    def _infer_scope_from_task(self, task):
        return self._infer_scope_from_text(task.display_name or task.name or "")

    @api.model
    def _resolved_scope_for_task(self, task, filter_scope=False):
        inferred = self._infer_scope_from_task(task)
        if inferred:
            return inferred
        return self._task_scope_record(task, filter_scope)

    @api.model
    def _task_scope_record(self, task, filter_scope=False):
        if task.contract_scope_id:
            return task.contract_scope_id
        if "cpabooks_shell_scope_id" in task._fields and task.cpabooks_shell_scope_id:
            return task.cpabooks_shell_scope_id
        if filter_scope:
            return filter_scope
        return self.env["erp.service.contract.scope"]

    @api.model
    def _task_name_matches_scope(self, task, scope):
        if not scope or not scope.name:
            return False
        task_name = (task.name or task.display_name or "").lower()
        return scope.name.strip().lower() in task_name

    @api.model
    def _task_matches_scope_filter(self, task, scope_filter):
        if not scope_filter:
            return True
        resolved = self._task_scope_record(task, False)
        if resolved and resolved == scope_filter:
            return True
        return self._task_name_matches_scope(task, scope_filter)

    @api.model
    def _bulk_task_base_domain(self, generation_mode, project_id, task_id):
        domain = [("create_date", "<=", fields.Datetime.now())]
        if generation_mode == "project" and project_id:
            domain.append(("project_id", "=", project_id.id))
        elif generation_mode == "task" and task_id:
            domain.append(("id", "=", task_id.id))
        return domain

    @api.model
    def _due_dates_for_task(self, task, past_period_mode, future_horizon, scope_override=False):
        scope = self._task_scope_record(task, scope_override)
        if not scope:
            return []
        today = fields.Date.context_today(task)
        horizon_end = self._horizon_end(today, future_horizon)
        if self._scope_is_registration(scope):
            return self._registration_due_dates(task, scope, today, horizon_end)
        return self._filing_due_dates(task, scope, today, horizon_end, past_period_mode)

    @api.model
    def _activity_amount(self, task):
        for field_name in ("service_amount", "amount", "invoice_value"):
            if field_name in task._fields and task[field_name]:
                return float(task[field_name] or 0.0)
        return DEFAULT_AUTO_AMOUNT

    @api.model
    def _activity_per(self, task, scope):
        period = self._effective_period_type(task, scope)
        return period if period in ("month", "quarter", "year", "once") else "once"

    @api.model
    def _auto_summary(self, scope):
        label = scope.name if scope else _("Service")
        return _("Auto Generated - %s") % label

    @api.model
    def _existing_auto_activity(self, task, scope, deadline):
        domain = [
            ("erp_auto_generated", "=", True),
            ("date_deadline", "=", deadline),
            ("active", "in", (True, False)),
        ]
        if "task_id" in self.env["mail.activity"]._fields:
            domain.append(("task_id", "=", task.id))
        else:
            domain += [("res_model", "=", "project.task"), ("res_id", "=", task.id)]
        if scope:
            domain.append(("erp_auto_generated_scope_id", "=", scope.id))
        return self.env["mail.activity"].search(domain, limit=1)

    @api.model
    def _prepare_activity_vals(self, task, scope, deadline, amount):
        activity_type = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
        user = task.user_id or self.env.user
        anchor = self._task_anchor_date(task)
        period_type = self._effective_period_type(task, scope)
        period_index = self._index_for_deadline(anchor, period_type, deadline)
        vals = {
            "res_model": "project.task",
            "res_id": task.id,
            "summary": self._auto_summary(scope),
            "date_deadline": deadline,
            "start_date": self._period_start_date(anchor, period_type, period_index),
            "end_date": deadline,
            "user_id": user.id,
            "amount": amount,
            "per": self._activity_per(task, scope),
            "erp_auto_generated": True,
            "erp_auto_generated_scope_id": scope.id if scope else False,
        }
        if activity_type:
            vals["activity_type_id"] = activity_type.id
        if "task_id" in self.env["mail.activity"]._fields:
            vals["task_id"] = task.id
        if "project_id" in self.env["mail.activity"]._fields and task.project_id:
            vals["project_id"] = task.project_id.id
        if "partner_id" in self.env["mail.activity"]._fields and task.partner_id:
            vals["partner_id"] = task.partner_id.id
        if "erp_task_id" in self.env["mail.activity"]._fields:
            vals["erp_task_id"] = task.id
        return vals

    @api.model
    def _set_contract_start_from_first_due(self, task, first_due):
        contract = task.cpabooks_shell_nav_contract_id if "cpabooks_shell_nav_contract_id" in task._fields else False
        if not contract:
            contract = task.service_contract_id if "service_contract_id" in task._fields else False
        if not contract or not first_due:
            return
        updates = {}
        if not contract.contract_start_date:
            updates["contract_start_date"] = first_due
        if not contract.contract_initiated_date:
            updates["contract_initiated_date"] = self._task_anchor_date(task)
        if updates:
            contract.sudo().write(updates)

    @api.model
    def generate_for_tasks(self, tasks, past_period_mode, future_horizon, filter_scope=False):
        Activity = self.env["mail.activity"].sudo()
        created = Activity
        skipped = 0
        for task in tasks:
            if not getattr(task, "auto_generate_activities", False):
                skipped += 1
                continue
            scope = self._resolved_scope_for_task(task, filter_scope)
            if not scope:
                skipped += 1
                continue
            due_dates = self._due_dates_for_task(
                task, past_period_mode, future_horizon, scope_override=scope
            )
            if not due_dates:
                skipped += 1
                continue
            amount = self._activity_amount(task)
            first_due = min(due_dates)
            for deadline in due_dates:
                if self._existing_auto_activity(task, scope, deadline):
                    skipped += 1
                    continue
                vals = self._prepare_activity_vals(task, scope, deadline, amount)
                if hasattr(Activity, "_erp_prepare_activity_vals"):
                    vals = Activity._erp_prepare_activity_vals(vals)
                act = Activity.with_context(skip_recurring_activity_generation=True).create(vals)
                summary = self._auto_summary(scope)
                if act.summary != summary:
                    act.write({"summary": summary})
                created |= act
            if self._scope_is_registration(scope):
                self._set_contract_start_from_first_due(task, first_due)
        return created, skipped


class ErpServiceBulkActivityWizard(models.TransientModel):
    _name = "erp.service.bulk.activity.wizard"
    _description = "Generate Bulk Activities"
    _inherit = "erp.service.bulk.activity.generator"

    generation_mode = fields.Selection(
        [
            ("all", "All Tasks"),
            ("project", "Selected Project"),
            ("task", "Selected Task"),
        ],
        string="Generate From",
        default="all",
        required=True,
    )
    project_id = fields.Many2one("project.project", string="Project")
    task_id = fields.Many2one("project.task", string="Task")
    scope_mode = fields.Selection(
        [("all", "All Scopes"), ("single", "Single Scope")],
        string="Scope",
        default="all",
        required=True,
    )
    contract_scope_id = fields.Many2one("erp.service.contract.scope", string="Scope Filter")
    past_period_mode = fields.Selection(
        [
            ("last_month", "Past: Last Month"),
            ("all", "Past: Skip All Lapsed"),
            ("year_by_year", "Past: Year by Year"),
        ],
        string="Past Periods",
        default="all",
        required=True,
    )
    future_horizon = fields.Selection(
        [
            ("1_month", "Next 1 Month"),
            ("2_months", "Next 2 Months"),
            ("6_months", "Next 6 Months"),
            ("1_year", "Next 1 Year"),
        ],
        string="Create For",
        default="2_months",
        required=True,
    )
    preview_html = fields.Html(string="Preview", compute="_compute_preview_html", sanitize=False)

    @api.onchange("generation_mode")
    def _onchange_generation_mode(self):
        if self.generation_mode != "project":
            self.project_id = False
        if self.generation_mode != "task":
            self.task_id = False

    @api.onchange("scope_mode")
    def _onchange_scope_mode(self):
        if self.scope_mode != "single":
            self.contract_scope_id = False

    @api.depends(
        "generation_mode",
        "project_id",
        "task_id",
        "scope_mode",
        "contract_scope_id",
        "past_period_mode",
        "future_horizon",
    )
    def _compute_preview_html(self):
        for wizard in self:
            wizard.preview_html = wizard._render_preview_html()

    def _filter_scope(self):
        self.ensure_one()
        if self.scope_mode == "single" and self.contract_scope_id:
            return self.contract_scope_id
        return False

    def _tasks_to_generate(self):
        self.ensure_one()
        Task = self.env["project.task"].with_context(active_test=False)
        tasks = Task.search(self._bulk_task_base_domain(
            self.generation_mode,
            self.project_id,
            self.task_id,
        ))
        tasks = tasks.filtered(lambda t: not self._is_task_on_hold_or_cancelled(t))
        tasks = tasks.filtered(lambda t: getattr(t, "auto_generate_activities", False))
        scope_filter = self._filter_scope()
        if scope_filter:
            tasks = tasks.filtered(
                lambda t: self._task_matches_scope_filter(t, scope_filter)
            )
        return tasks

    def _render_preview_html(self):
        self.ensure_one()
        tasks = self._tasks_to_generate()
        scope_filter = self._filter_scope()
        if not tasks:
            return "<p>%s</p>" % html_escape(_("No matching tasks found. Enable Auto-generate activities on tasks to include them."))
        rows = []
        for task in tasks:
            scope = self._resolved_scope_for_task(task, scope_filter)
            scope_label = scope.display_name if scope else _("No Scope")
            due_dates = (
                self._due_dates_for_task(
                    task,
                    self.past_period_mode,
                    self.future_horizon,
                    scope_override=scope,
                )
                if scope
                else []
            )
            amount = self._activity_amount(task)
            if not due_dates:
                rows.append({
                    "task": task.display_name,
                    "scope": scope_label,
                    "due": "-",
                    "amount": amount,
                    "exists": False,
                    "status": _("No due in period"),
                })
                continue
            for due in due_dates:
                exists = bool(self._existing_auto_activity(task, scope, due))
                rows.append({
                    "task": task.display_name,
                    "scope": scope_label,
                    "due": fields.Date.to_string(due),
                    "amount": amount,
                    "exists": exists,
                    "status": _("Exists") if exists else _("New"),
                })
        if not rows:
            return "<p>%s</p>" % html_escape(_("No tasks matched the selected filters."))
        body = "".join(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                html_escape(row["task"]),
                html_escape(row["scope"]),
                html_escape(row["due"]),
                html_escape("{:,.2f}".format(row["amount"])),
                html_escape(row["status"]),
            )
            for row in rows
        )
        summary = "<p><strong>%s</strong> %s</p>" % (
            html_escape(_("Tasks:")),
            html_escape(str(len(tasks))),
        )
        return (
            "%s"
            "<table class='table table-sm o_cpabooks_bulk_preview'>"
            "<thead><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr></thead>"
            "<tbody>%s</tbody></table>"
        ) % (
            summary,
            html_escape(_("Task")),
            html_escape(_("Scope")),
            html_escape(_("Due Date")),
            html_escape(_("Amount")),
            html_escape(_("Status")),
            body,
        )

    def action_generate(self):
        self.ensure_one()
        if self.generation_mode == "project" and not self.project_id:
            raise UserError(_("Select a project."))
        if self.generation_mode == "task" and not self.task_id:
            raise UserError(_("Select a task."))
        if self.scope_mode == "single" and not self.contract_scope_id:
            raise UserError(_("Select a scope filter."))
        tasks = self._tasks_to_generate()
        if not tasks:
            raise UserError(_("No tasks with Auto-generate activities enabled are available for generation."))
        created, skipped = self.generate_for_tasks(
            tasks,
            self.past_period_mode,
            self.future_horizon,
            filter_scope=self._filter_scope(),
        )
        message = _(
            "%(created)s activity(ies) created. %(skipped)s skipped (duplicate or no due date)."
        ) % {"created": len(created), "skipped": skipped}
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Bulk Activities"),
                "message": message,
                "type": "success" if created else "warning",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }
