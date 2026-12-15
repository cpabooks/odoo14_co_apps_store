# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools.sql import column_exists, create_column
from .project_task_stagger_type import TASK_STAGGER_SERV_FREQ_SELECTION


class ErpServiceAmcChecklistLine(models.Model):
    _name = "erp.service.amc.checklist.line"
    _description = "AMC Checklist Line"
    _order = "sequence, id"

    task_id = fields.Many2one("project.task", required=False, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    step_sr = fields.Integer(string="Sr.", compute="_compute_step_sr")
    name = fields.Char(required=True, string="Step")
    time_minutes = fields.Integer(string="Est. Minutes", default=30)
    remarks = fields.Char(string="Remarks")
    is_done = fields.Boolean(string="Done")

    @api.depends("sequence", "task_id", "task_id.amc_checklist_line_ids.sequence")
    def _compute_step_sr(self):
        for line in self:
            if line.task_id:
                ordered = line.task_id.amc_checklist_line_ids.sorted(lambda rec: (rec.sequence, rec.id))
                line.step_sr = ordered.ids.index(line.id) + 1 if line.id in ordered.ids else 0
            else:
                line.step_sr = 0


class ProjectTask(models.Model):
    _inherit = "project.task"

    erp_amc_scope_name = fields.Char(
        string="AMC Scope",
        compute="_compute_erp_amc_schedule_fields",
        store=True,
        readonly=True,
    )
    erp_amc_is_schedule = fields.Boolean(
        string="Is AMC Schedule",
        compute="_compute_erp_amc_schedule_fields",
        store=True,
        index=True,
    )
    erp_amc_serv_freq = fields.Selection(
        selection=TASK_STAGGER_SERV_FREQ_SELECTION,
        string="Serv Freq / Stagger",
        compute="_compute_erp_amc_schedule_fields",
        store=True,
        readonly=True,
    )
    erp_amc_filing_year = fields.Integer(
        string="AMC Year",
        compute="_compute_erp_amc_schedule_fields",
        store=True,
        index=True,
    )
    erp_amc_year_label = fields.Char(
        string="AMC Year Bucket",
        compute="_compute_erp_amc_schedule_fields",
        store=True,
        index=True,
    )
    erp_amc_info_html = fields.Html(
        string="AMC Info",
        compute="_compute_erp_amc_info_html",
        sanitize=False,
    )
    amc_checklist_line_ids = fields.One2many("erp.service.amc.checklist.line", "task_id", string="AMC Score")
    amc_score = fields.Float(string="Score %", compute="_compute_amc_checklist_metrics", store=True)
    amc_progress_percent = fields.Float(string="Progress %", compute="_compute_amc_checklist_metrics", store=True)
    amc_progress_graph_html = fields.Html(string="Progress Graph", compute="_compute_amc_progress_graph_html", sanitize=False)
    amc_return_remarks = fields.Text(string="AMC Remarks")
    erp_amc_has_scope = fields.Boolean(
        string="ERP AMC Scope",
        compute="_compute_erp_amc_schedule_fields",
        store=True,
        index=True,
    )
    erp_amc_is_parent_task = fields.Boolean(
        string="AMC Parent Task",
        compute="_compute_erp_amc_schedule_fields",
        store=True,
        index=True,
        help="Compatibility flag: ERP AMC scope task with AMC child lines (not a billing schedule row).",
    )
    # Compat for stale task form views that still reference pre-262 AMC parent UI.
    erp_amc_billing_child_count = fields.Integer(
        string="AMC Billing Children",
        compute="_compute_erp_amc_billing_children",
    )
    erp_amc_billing_parent_id = fields.Many2one(
        "project.task",
        string="AMC Billing Parent",
        related="parent_id",
        readonly=False,
        help="Compatibility alias of parent_id for older AMC parent/child views.",
    )
    erp_amc_billing_child_ids = fields.Many2many(
        "project.task",
        string="AMC Billing Child Tasks",
        compute="_compute_erp_amc_billing_child_ids",
    )

    def _auto_init(self):
        columns = {
            "erp_amc_scope_name": "varchar",
            "erp_amc_is_schedule": "bool",
            "erp_amc_serv_freq": "varchar",
            "erp_amc_filing_year": "int4",
            "erp_amc_year_label": "varchar",
            "amc_score": "float8",
            "amc_progress_percent": "float8",
            "amc_return_remarks": "text",
            "erp_amc_has_scope": "bool",
            "erp_amc_is_parent_task": "bool",
        }
        for column_name, column_type in columns.items():
            if not column_exists(self.env.cr, "project_task", column_name):
                create_column(self.env.cr, "project_task", column_name, column_type)
        return super(ProjectTask, self)._auto_init()

    @api.model
    def _erp_amc_calculate_values(self, task):
        values = {
            "erp_amc_scope_name": False,
            "erp_amc_is_schedule": False,
            "erp_amc_serv_freq": False,
            "erp_amc_filing_year": 0,
            "erp_amc_year_label": False,
            "erp_amc_has_scope": False,
            "erp_amc_is_parent_task": False,
        }
        scope = task.contract_scope_id
        if not scope:
            return values
        scope_name = (scope.name or "").strip().lower()
        if "erp" not in scope_name or "amc" not in scope_name:
            return values
        due_date = task.date_deadline and fields.Date.to_date(task.date_deadline)
        filing_year = due_date.year if due_date else 0
        serv_freq = task.stagger_type or "yearly"
        amc_children = task.child_ids.filtered(
            lambda child: child.erp_amc_has_scope
            or self._erp_amc_calculate_values(child).get("erp_amc_has_scope")
        )
        is_schedule = not bool(amc_children)
        values.update({
            "erp_amc_scope_name": scope.name or False,
            "erp_amc_has_scope": True,
            "erp_amc_is_schedule": is_schedule,
            "erp_amc_is_parent_task": not is_schedule,
            "erp_amc_serv_freq": serv_freq,
            "erp_amc_filing_year": filing_year,
            "erp_amc_year_label": str(filing_year) if filing_year else False,
        })
        return values

    @api.depends(
        "contract_scope_id",
        "stagger_type",
        "date_deadline",
        "child_ids",
        "child_ids.erp_amc_has_scope",
        "child_ids.contract_scope_id",
    )
    def _compute_erp_amc_schedule_fields(self):
        for task in self:
            values = self._erp_amc_calculate_values(task)
            task.erp_amc_scope_name = values["erp_amc_scope_name"]
            task.erp_amc_is_schedule = values["erp_amc_is_schedule"]
            task.erp_amc_serv_freq = values["erp_amc_serv_freq"]
            task.erp_amc_filing_year = values["erp_amc_filing_year"]
            task.erp_amc_year_label = values["erp_amc_year_label"]
            task.erp_amc_has_scope = values["erp_amc_has_scope"]
            task.erp_amc_is_parent_task = values["erp_amc_is_parent_task"]

    def _erp_amc_billing_child_tasks(self):
        """Children used by Schedule for AMC Billing (scope lines under this parent)."""
        self.ensure_one()
        children = self.child_ids.filtered(
            lambda child: child.erp_amc_has_scope
            or self._erp_amc_calculate_values(child).get("erp_amc_has_scope")
        )
        # Also support DBs that still have erp_amc_billing_parent_id column populated.
        if column_exists(self.env.cr, "project_task", "erp_amc_billing_parent_id"):
            self.env.cr.execute(
                "SELECT id FROM project_task WHERE erp_amc_billing_parent_id = %s",
                (self.id,),
            )
            linked_ids = [row[0] for row in self.env.cr.fetchall()]
            if linked_ids:
                children |= self.env["project.task"].browse(linked_ids)
        return children

    @api.depends(
        "child_ids",
        "child_ids.erp_amc_has_scope",
        "child_ids.contract_scope_id",
        "erp_amc_is_parent_task",
    )
    def _compute_erp_amc_billing_children(self):
        for task in self:
            task.erp_amc_billing_child_count = len(task._erp_amc_billing_child_tasks())

    @api.depends(
        "child_ids",
        "child_ids.erp_amc_has_scope",
        "child_ids.contract_scope_id",
        "erp_amc_is_parent_task",
    )
    def _compute_erp_amc_billing_child_ids(self):
        for task in self:
            task.erp_amc_billing_child_ids = task._erp_amc_billing_child_tasks()

    def action_set_erp_amc_parent_task(self):
        """Compat no-op: parent flag is computed from AMC children now."""
        return True

    def action_clear_erp_amc_parent_task(self):
        """Compat no-op: parent flag is computed from AMC children now."""
        return True

    def action_open_erp_amc_billing_children(self):
        self.ensure_one()
        children = self._erp_amc_billing_child_tasks()
        action = self.env.ref("co_erp_tally.erp_service_amc_schedule_action").read()[0]
        action["name"] = _("AMC Billing Children")
        action["domain"] = [("id", "in", children.ids)]
        action["context"] = dict(self.env.context, search_default_amc_schedule=0)
        if len(children) == 1:
            action["views"] = [(False, "form")]
            action["res_id"] = children.id
        return action

    def action_open_erp_amc_billing_parent(self):
        self.ensure_one()
        parent = self.parent_id
        if not parent and column_exists(self.env.cr, "project_task", "erp_amc_billing_parent_id"):
            self.env.cr.execute(
                "SELECT erp_amc_billing_parent_id FROM project_task WHERE id = %s",
                (self.id,),
            )
            row = self.env.cr.fetchone()
            if row and row[0]:
                parent = self.env["project.task"].browse(row[0])
        if not parent:
            raise UserError(_("No parent AMC task is linked on this billing line."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Parent Task"),
            "res_model": "project.task",
            "res_id": parent.id,
            "view_mode": "form",
            "target": "current",
        }

    @api.depends("erp_amc_is_schedule", "erp_amc_serv_freq", "erp_amc_filing_year", "date_deadline")
    def _compute_erp_amc_info_html(self):
        for task in self:
            if not task.erp_amc_is_schedule:
                task.erp_amc_info_html = False
                continue
            freq_label = dict(TASK_STAGGER_SERV_FREQ_SELECTION).get(task.erp_amc_serv_freq, task.erp_amc_serv_freq or _("Yearly"))
            year_label = task.erp_amc_year_label or _("Not set")
            due_label = task.date_deadline and fields.Date.to_string(task.date_deadline) or _("No due date")
            task.erp_amc_info_html = (
                "<div>"
                "<p><strong>%s</strong></p>"
                "<ul>"
                "<li>%s: <strong>%s</strong></li>"
                "<li>%s: <strong>%s</strong></li>"
                "<li>%s: <strong>%s</strong></li>"
                "</ul>"
                "<p>%s</p>"
                "</div>"
            ) % (
                _("ERP AMC Schedule"),
                _("Serv Freq / Stagger"),
                freq_label,
                _("Filing year (from due date)"),
                year_label,
                _("Due date"),
                due_label,
                _("ERP AMC tasks are grouped by due-date year. Set Serv Freq / Stagger on the task."),
            )

    @api.model
    def _erp_amc_checklist_table_exists(self):
        self._cr.execute("""
            SELECT 1
              FROM information_schema.tables
             WHERE table_name = 'erp_service_amc_checklist_line'
        """)
        return bool(self._cr.fetchone())

    @api.depends("amc_checklist_line_ids.is_done", "amc_checklist_line_ids.time_minutes")
    def _compute_amc_checklist_metrics(self):
        if not self._erp_amc_checklist_table_exists():
            for task in self:
                task.amc_score = 0.0
                task.amc_progress_percent = 0.0
            return
        for task in self:
            lines = task.amc_checklist_line_ids
            total_weight = sum(lines.mapped("time_minutes"))
            if not total_weight:
                total_weight = float(len(lines))
                done_weight = float(len(lines.filtered("is_done")))
            else:
                done_weight = float(sum(line.time_minutes for line in lines if line.is_done))
            score = (100.0 * done_weight / total_weight) if total_weight else 0.0
            task.amc_score = round(score, 2)
            task.amc_progress_percent = task.amc_score

    @api.depends("amc_progress_percent")
    def _compute_amc_progress_graph_html(self):
        for task in self:
            width = max(min(task.amc_progress_percent or 0.0, 100.0), 0.0)
            task.amc_progress_graph_html = (
                "<div style='max-width:420px'>"
                "<div style='display:flex;justify-content:space-between;font-weight:600;margin-bottom:6px;'>"
                "<span>AMC Progress</span><span>%s%%</span>"
                "</div>"
                "<div style='height:14px;background:#d9e2ec;border-radius:999px;overflow:hidden;'>"
                "<div style='height:14px;width:%s%%;background:linear-gradient(90deg,#059669,#10b981);'></div>"
                "</div></div>"
            ) % (round(width, 2), round(width, 2))

    @api.model
    def _erp_amc_default_checklist_steps(self):
        return [
            ("Invoice Sent to Client", 30),
            ("Server & DB Backup Checked", 30),
            ("System Health Check", 30),
            ("Modules & Patching Updated", 60),
            ("Client Review / Sign-off", 30),
        ]

    def _ensure_amc_checklist_lines(self):
        template = self._erp_amc_default_checklist_steps()
        for task in self.filtered("erp_amc_is_schedule"):
            existing_by_name = {line.name: line for line in task.amc_checklist_line_ids if line.name}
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
                task.write({"amc_checklist_line_ids": commands})

    @api.model
    def action_open_erp_amc_schedule(self):
        scope_record = self.env.ref("co_erp_tally.erp_service_scope_erp_amc", raise_if_not_found=False)
        domain = [("contract_scope_id", "=", scope_record.id)] if scope_record else [("contract_scope_id.name", "ilike", "amc")]
        tasks = self.search(domain)
        if tasks:
            for task in tasks:
                values = self._erp_amc_calculate_values(task)
                self._cr.execute(
                    """
                    UPDATE project_task
                       SET erp_amc_scope_name = %s,
                           erp_amc_is_schedule = %s,
                           erp_amc_serv_freq = %s,
                           erp_amc_filing_year = %s,
                           erp_amc_year_label = %s,
                           erp_amc_has_scope = %s
                      WHERE id = %s
                    """,
                    (
                        values["erp_amc_scope_name"],
                        values["erp_amc_is_schedule"],
                        values["erp_amc_serv_freq"],
                        values["erp_amc_filing_year"],
                        values["erp_amc_year_label"],
                        values["erp_amc_has_scope"],
                        task.id,
                    ),
                )
            self.invalidate_cache()
            amc_tasks = tasks.filtered(
                lambda rec: self._erp_amc_calculate_values(rec)["erp_amc_is_schedule"]
            )
            amc_tasks._ensure_amc_checklist_lines()
        action = self.env.ref("co_erp_tally.erp_service_amc_schedule_action").read()[0]
        action["domain"] = [("erp_amc_is_schedule", "=", True)]
        action["context"] = {
            "search_default_amc_schedule": 1,
            "search_default_group_by_due_year": 1,
        }
        return action

    @api.onchange("contract_scope_id", "service_contract_id", "cpabooks_shell_nav_contract_id")
    def _onchange_amc_schedule_defaults(self):
        scope_record = self.env.ref("co_erp_tally.erp_service_scope_erp_amc", raise_if_not_found=False)
        if scope_record and self.contract_scope_id == scope_record:
            contract = self.service_contract_id or self.cpabooks_shell_nav_contract_id
            if contract and contract.contract_expiry_date:
                self.date_deadline = contract.contract_expiry_date

    @api.model_create_multi
    def create(self, vals_list):
        scope_record = self.env.ref("co_erp_tally.erp_service_scope_erp_amc", raise_if_not_found=False)
        for vals in vals_list:
            if not vals.get("date_deadline") and scope_record:
                scope_id = vals.get("contract_scope_id")
                if scope_id == scope_record.id:
                    contract_id = vals.get("service_contract_id") or vals.get("cpabooks_shell_nav_contract_id")
                    if contract_id:
                        contract = self.env["erp.service.contract"].browse(contract_id)
                        if contract.contract_expiry_date:
                            vals["date_deadline"] = contract.contract_expiry_date
        tasks = super(ProjectTask, self).create(vals_list)
        tasks._ensure_amc_checklist_lines()
        return tasks

    def write(self, vals):
        old_parents = self.env["project.task"]
        if "parent_id" in vals:
            old_parents = self.mapped("parent_id")
        scope_record = self.env.ref("co_erp_tally.erp_service_scope_erp_amc", raise_if_not_found=False)
        if scope_record:
            for task in self:
                target_scope = vals.get("contract_scope_id", task.contract_scope_id.id)
                if target_scope == scope_record.id:
                    if "date_deadline" not in vals or not vals.get("date_deadline"):
                        if not vals.get("date_deadline") and not task.date_deadline:
                            contract_id = vals.get("service_contract_id") or vals.get("cpabooks_shell_nav_contract_id") or task.service_contract_id.id or task.cpabooks_shell_nav_contract_id.id
                            if contract_id:
                                contract = self.env["erp.service.contract"].browse(contract_id)
                                if contract.contract_expiry_date:
                                    vals["date_deadline"] = contract.contract_expiry_date
        result = super(ProjectTask, self).write(vals)
        if "parent_id" in vals:
            (old_parents | self.mapped("parent_id"))._compute_erp_amc_schedule_fields()
        if any(field in vals for field in (
            "contract_scope_id", "stagger_type", "date_deadline", "name", "parent_id",
        )):
            self._ensure_amc_checklist_lines()
        return result
