# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape


class ErpServiceBacklogCorrectScopeWizard(models.TransientModel):
    _name = "erp.service.backlog.correct.scope.wizard"
    _description = "Backlog - Correct Task Scope"
    _inherit = "erp.service.correct.scope.mixin"

    filter_current_scope_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Current scope filter",
        help="Optional. Limits records by scope on the selected source: task scope, CPT register scope, or cont. order contract scope.",
    )
    available_filter_scope_ids = fields.Many2many(
        "erp.service.contract.scope",
        compute="_compute_available_filter_scopes",
        string="Available scope filters",
    )
    show_mode = fields.Selection(
        [
            ("mismatches", "Only wrong / fixable"),
            ("all", "All tasks with a name-based suggestion"),
        ],
        string="Show",
        default="mismatches",
        required=True,
    )
    correct_scope_for = fields.Selection(
        [
            ("all_tasks", "All Tasks"),
            ("all_cpt_register", "All CPT Cont. Register"),
            ("cpt_cont_order", "CPT Cont. Order"),
        ],
        string="Correct scope for",
        default="all_tasks",
        required=True,
    )
    scope_register_task_id = fields.Many2one("project.task", string="Register task")
    scope_register_project_id = fields.Many2one("project.project", string="Register project")
    preview_html = fields.Html(string="Preview", compute="_compute_preview_html", sanitize=False)
    correction_count = fields.Integer(string="Corrections", compute="_compute_preview_html")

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
        return super()._scope_catalog()

    @api.model
    def _infer_scope_from_text(self, text):
        return self.infer_scope_from_text(text)

    @api.model
    def _current_scope_label(self, task):
        if task.contract_scope_id:
            return task.contract_scope_id.display_name
        if "cpabooks_shell_scope_id" in task._fields and task.cpabooks_shell_scope_id:
            return task.cpabooks_shell_scope_id.display_name
        return _("No Scope")

    @api.model
    def _current_scope_record(self, task):
        return self._task_scope(task)

    @api.model
    def _task_label(self, task):
        return task.display_name or task.name or ""

    def _scope_ids_for_source_filter(self):
        self.ensure_one()
        cr = self.env.cr
        if self.correct_scope_for == "all_cpt_register":
            cr.execute(
                """
                SELECT DISTINCT contract_scope_id
                  FROM erp_service_contract
                 WHERE contract_scope_id IS NOT NULL
                """
            )
        elif self.correct_scope_for == "cpt_cont_order":
            cr.execute(
                """
                SELECT DISTINCT c.contract_scope_id
                  FROM erp_service_contract_line l
                  JOIN erp_service_contract c ON c.id = l.contract_id
                 WHERE c.contract_scope_id IS NOT NULL
                """
            )
        else:
            cr.execute(
                """
                SELECT DISTINCT contract_scope_id
                  FROM project_task
                 WHERE contract_scope_id IS NOT NULL
                """
            )
        scope_ids = [row[0] for row in cr.fetchall()]
        return self.env["erp.service.contract.scope"].browse(scope_ids)

    @api.depends("correct_scope_for")
    def _compute_available_filter_scopes(self):
        for wizard in self:
            wizard.available_filter_scope_ids = wizard._scope_ids_for_source_filter()

    @api.onchange("correct_scope_for")
    def _onchange_correct_scope_for(self):
        allowed = self._scope_ids_for_source_filter()
        if self.filter_current_scope_id and self.filter_current_scope_id not in allowed:
            self.filter_current_scope_id = False

    def _contract_linked_tasks(self, contract):
        tasks = contract.all_task_ids
        if not tasks and contract.primary_task_id:
            tasks = contract.primary_task_id
        if not tasks:
            tasks = contract.task_ids
        if not tasks and contract.source_project_id:
            tasks = contract.source_project_id.task_ids
        return tasks

    def _contracts_for_task(self, task):
        Contract = self.env["erp.service.contract"].with_context(active_test=False)
        return Contract.search([
            "|", "|", "|",
            ("task_ids", "in", task.id),
            ("primary_task_id", "=", task.id),
            ("source_project_id.task_ids", "in", task.id),
            ("project_ids.task_ids", "in", task.id),
        ])

    def _candidate_tasks(self):
        self.ensure_one()
        Task = self.env["project.task"].with_context(active_test=False)
        if self.scope_register_task_id:
            tasks = self.scope_register_task_id
        elif self.correct_scope_for == "all_cpt_register":
            contract_domain = []
            if self.filter_current_scope_id:
                contract_domain.append(("contract_scope_id", "=", self.filter_current_scope_id.id))
            contracts = self.env["erp.service.contract"].with_context(active_test=False).search(
                contract_domain, order="name, id"
            )
            task_ids = []
            for contract in contracts:
                task_ids.extend(self._contract_linked_tasks(contract).ids)
            tasks = Task.browse(list(set(task_ids)))
        elif self.correct_scope_for == "cpt_cont_order":
            line_domain = []
            if self.filter_current_scope_id:
                line_domain.append(("contract_id.contract_scope_id", "=", self.filter_current_scope_id.id))
            lines = self.env["erp.service.contract.line"].with_context(active_test=False).search(
                line_domain, order="invoice_due_date, sequence, id"
            )
            contracts = lines.mapped("contract_id")
            task_ids = []
            for contract in contracts:
                task_ids.extend(self._contract_linked_tasks(contract).ids)
            tasks = Task.browse(list(set(task_ids)))
        else:
            domain = [("create_date", "<=", fields.Datetime.now())]
            if self.filter_current_scope_id:
                domain.append(("contract_scope_id", "=", self.filter_current_scope_id.id))
            tasks = Task.search(domain, order="name, id")
        return tasks.filtered(lambda t: not self._is_task_on_hold_or_cancelled(t))

    def _suggested_scope_for_task(self, task):
        self.ensure_one()
        if self.correct_scope_for in ("all_cpt_register", "cpt_cont_order"):
            contracts = self._contracts_for_task(task)
            if self.filter_current_scope_id:
                contracts = contracts.filtered(
                    lambda contract: contract.contract_scope_id == self.filter_current_scope_id
                )
            contract_scope = contracts[:1].contract_scope_id
            if contract_scope:
                return contract_scope
        suggested = self._infer_scope_from_text(self._task_label(task))
        return suggested

    def _correction_rows(self):
        self.ensure_one()
        rows = []
        for task in self._candidate_tasks():
            suggested = self._suggested_scope_for_task(task)
            if not suggested:
                continue
            current = self._current_scope_record(task)
            is_mismatch = not current or current.id != suggested.id
            if self.show_mode == "mismatches" and not is_mismatch:
                continue
            rows.append({
                "task": task,
                "task_label": self._task_label(task),
                "current_label": self._current_scope_label(task),
                "suggested": suggested,
                "suggested_label": suggested.display_name,
                "apply": is_mismatch,
            })
        return rows

    @api.depends(
        "filter_current_scope_id",
        "show_mode",
        "correct_scope_for",
        "scope_register_task_id",
    )
    def _compute_preview_html(self):
        for wizard in self:
            wizard.preview_html = wizard._render_preview_html()
            wizard.correction_count = len([
                row for row in wizard._correction_rows() if row["apply"]
            ])

    def _render_preview_html(self):
        self.ensure_one()
        rows = self._correction_rows()
        if not rows:
            return "<p>%s</p>" % html_escape(_("No tasks matched the selected filters."))
        apply_count = sum(1 for row in rows if row["apply"])
        summary = "<p><strong>%s</strong> %s &nbsp;|&nbsp; <strong>%s</strong> %s</p>" % (
            html_escape(_("Tasks shown:")),
            html_escape(str(len(rows))),
            html_escape(_("Will correct:")),
            html_escape(str(apply_count)),
        )
        body = "".join(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                html_escape(row["task_label"]),
                html_escape(row["current_label"]),
                html_escape(row["suggested_label"]),
                html_escape(_("Fix") if row["apply"] else _("OK")),
            )
            for row in rows[:500]
        )
        if len(rows) > 500:
            body += "<tr><td colspan='4'>%s</td></tr>" % html_escape(
                _("Showing first 500 of %s tasks.") % len(rows)
            )
        return (
            "%s<table class='table table-sm o_cpabooks_bulk_preview'>"
            "<thead><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr></thead>"
            "<tbody>%s</tbody></table>"
        ) % (
            summary,
            html_escape(_("Task / Summary")),
            html_escape(_("Current Scope")),
            html_escape(_("Suggested Scope")),
            html_escape(_("Action")),
            body,
        )

    def action_apply_corrections(self):
        self.ensure_one()
        rows = [row for row in self._correction_rows() if row["apply"]]
        if not rows:
            raise UserError(_("Nothing to correct for the selected filters."))
        updated = 0
        for row in rows:
            task = row["task"]
            suggested = row["suggested"]
            task.with_context(
                skip_erp_service_rollup=True,
                skip_registration_documents=True,
                skip_erp_tid_dedupe=True,
            ).write({"contract_scope_id": suggested.id})
            updated += 1
        message = _("%s scope correction(s) applied.") % updated
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Backlog - Correct Scope"),
                "message": message,
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
