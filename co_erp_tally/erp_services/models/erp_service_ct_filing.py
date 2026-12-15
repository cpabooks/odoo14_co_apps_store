# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.tools.sql import column_exists, create_column

from .project_task_stagger_type import TASK_STAGGER_SERV_FREQ_SELECTION


class ErpServiceCtChecklistLine(models.Model):
    _name = "erp.service.ct.checklist.line"
    _description = "CT Filing Score Checklist Line"
    _order = "sequence, id"

    activity_id = fields.Many2one("mail.activity", required=False, ondelete="cascade", index=True)
    task_id = fields.Many2one("project.task", required=False, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    step_sr = fields.Integer(string="Sr.", compute="_compute_step_sr")
    name = fields.Char(required=True, string="Step")
    time_minutes = fields.Integer(string="Est. Minutes", default=30)
    remarks = fields.Char(string="Remarks")
    is_done = fields.Boolean(string="Done")

    @api.depends("sequence", "activity_id", "activity_id.ct_checklist_line_ids.sequence", "task_id", "task_id.ct_checklist_line_ids.sequence")
    def _compute_step_sr(self):
        for line in self:
            if line.activity_id:
                ordered = line.activity_id.ct_checklist_line_ids.sorted(lambda rec: (rec.sequence, rec.id))
                line.step_sr = ordered.ids.index(line.id) + 1 if line.id in ordered.ids else 0
            elif line.task_id:
                ordered = line.task_id.ct_checklist_line_ids.sorted(lambda rec: (rec.sequence, rec.id))
                line.step_sr = ordered.ids.index(line.id) + 1 if line.id in ordered.ids else 0
            else:
                line.step_sr = 0


class MailActivity(models.Model):
    _inherit = "mail.activity"

    erp_ct_scope_name = fields.Char(
        string="CT Scope",
        compute="_compute_erp_ct_filing_fields",
        store=True,
        readonly=True,
    )
    erp_ct_is_filing = fields.Boolean(
        string="Is CT Filing",
        compute="_compute_erp_ct_filing_fields",
        store=True,
        index=True,
    )
    erp_ct_serv_freq = fields.Selection(
        selection=TASK_STAGGER_SERV_FREQ_SELECTION,
        string="Serv Freq / Stagger",
        compute="_compute_erp_ct_filing_fields",
        store=True,
        readonly=True,
    )
    erp_ct_filing_year = fields.Integer(
        string="Filing Year",
        compute="_compute_erp_ct_filing_fields",
        store=True,
        index=True,
    )
    erp_ct_year_label = fields.Char(
        string="CT Year Bucket",
        compute="_compute_erp_ct_filing_fields",
        store=True,
        index=True,
    )
    erp_ct_task_name = fields.Char(
        string="Task Name",
        compute="_compute_erp_ct_task_name",
        store=False,
    )
    erp_ct_info_html = fields.Html(
        string="CT Filing Info",
        compute="_compute_erp_ct_info_html",
        sanitize=False,
    )
    ct_checklist_line_ids = fields.One2many("erp.service.ct.checklist.line", "activity_id", string="CT Filing Score")
    ct_score = fields.Float(string="Score %", compute="_compute_ct_checklist_metrics", store=True)
    ct_progress_percent = fields.Float(string="Progress %", compute="_compute_ct_checklist_metrics", store=True)
    ct_progress_graph_html = fields.Html(string="Progress Graph", compute="_compute_ct_progress_graph_html", sanitize=False)
    ct_return_remarks = fields.Text(string="CT Remarks")

    def _auto_init(self):
        columns = {
            "erp_ct_scope_name": "varchar",
            "erp_ct_is_filing": "bool",
            "erp_ct_serv_freq": "varchar",
            "erp_ct_filing_year": "int4",
            "erp_ct_year_label": "varchar",
            "ct_score": "float8",
            "ct_progress_percent": "float8",
            "ct_return_remarks": "text",
        }
        for column_name, column_type in columns.items():
            if not column_exists(self.env.cr, "mail_activity", column_name):
                create_column(self.env.cr, "mail_activity", column_name, column_type)
        return super()._auto_init()

    @api.model
    def _erp_ct_default_checklist_steps(self):
        return [
            ("Reminder 1", 30),
            ("Reminder 2", 30),
            ("Reminder 3", 30),
            ("Data Received", 30),
            ("DT Registered", 30),
            ("Entries booked", 60),
            ("Report Ran and shared to client / manager", 30),
            ("Report drafted in the FTA", 30),
            ("Report Submitted", 30),
        ]

    @api.model
    def _erp_ct_legacy_step_renames(self):
        return {
            "Bills / Invoices Received": "Data Received",
            "Document Received?": "Data Received",
        }

    @api.model
    def _erp_ct_checklist_table_exists(self):
        self._cr.execute("""
            SELECT 1
              FROM information_schema.tables
             WHERE table_name = 'erp_service_ct_checklist_line'
        """)
        return bool(self._cr.fetchone())

    @api.depends("ct_checklist_line_ids.is_done", "ct_checklist_line_ids.time_minutes")
    def _compute_ct_checklist_metrics(self):
        if not self._erp_ct_checklist_table_exists():
            for activity in self:
                activity.ct_score = 0.0
                activity.ct_progress_percent = 0.0
            return
        for activity in self:
            lines = activity.ct_checklist_line_ids
            total_weight = sum(lines.mapped("time_minutes"))
            if not total_weight:
                total_weight = float(len(lines))
                done_weight = float(len(lines.filtered("is_done")))
            else:
                done_weight = float(sum(line.time_minutes for line in lines if line.is_done))
            score = (100.0 * done_weight / total_weight) if total_weight else 0.0
            activity.ct_score = round(score, 2)
            activity.ct_progress_percent = activity.ct_score

    @api.depends("ct_progress_percent")
    def _compute_ct_progress_graph_html(self):
        for activity in self:
            width = max(min(activity.ct_progress_percent or 0.0, 100.0), 0.0)
            activity.ct_progress_graph_html = (
                "<div style='max-width:420px'>"
                "<div style='display:flex;justify-content:space-between;font-weight:600;margin-bottom:6px;'>"
                "<span>CT Filing Progress</span><span>%s%%</span>"
                "</div>"
                "<div style='height:14px;background:#d9e2ec;border-radius:999px;overflow:hidden;'>"
                "<div style='height:14px;width:%s%%;background:linear-gradient(90deg,#1d4ed8,#3b82f6);'></div>"
                "</div></div>"
            ) % (round(width, 2), round(width, 2))

    def _ensure_ct_checklist_lines(self):
        if self.env.context.get("skip_ct_checklist_seed"):
            return
        if not self._erp_ct_checklist_table_exists():
            return
        template = self._erp_ct_default_checklist_steps()
        legacy_renames = self._erp_ct_legacy_step_renames()
        for activity in self.filtered("erp_ct_is_filing"):
            for line in activity.ct_checklist_line_ids:
                new_name = legacy_renames.get(line.name)
                if not new_name or new_name == line.name:
                    continue
                duplicate = activity.ct_checklist_line_ids.filtered(
                    lambda rec, line_id=line.id, target=new_name: rec.id != line_id and rec.name == target
                )
                if duplicate:
                    if line.is_done and not duplicate[:1].is_done:
                        duplicate[:1].write({"is_done": True})
                    line.unlink()
                else:
                    line.write({"name": new_name})
            existing_by_name = {line.name: line for line in activity.ct_checklist_line_ids if line.name}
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
                activity.write({"ct_checklist_line_ids": commands})

    @api.model_create_multi
    def create(self, vals_list):
        activities = super().create(vals_list)
        activities._ensure_ct_checklist_lines()
        return activities

    def write(self, vals):
        result = super().write(vals)
        if any(field in vals for field in (
            "activity_type_id", "task_id", "date_deadline", "res_model", "res_id",
            "summary", "cpabooks_activity_stagger_type", "erp_task_id",
        )):
            self._ensure_ct_checklist_lines()
        return result

    @api.model
    def _erp_ct_normalize_scope_name(self, scope_name):
        return (scope_name or "").strip().lower()

    @api.model
    def _erp_ct_filing_scope_record(self):
        return self.env.ref(
            "co_erp_tally.erp_service_scope_ct",
            raise_if_not_found=False,
        )

    @api.model
    def _erp_ct_is_filing_scope(self, scope_name):
        return self._erp_ct_normalize_scope_name(scope_name) == "ct filing"

    @api.model
    def _erp_ct_is_registration_scope(self, scope_name):
        return self._erp_ct_normalize_scope_name(scope_name) == "ct registration"

    @api.model
    def _erp_ct_activity_is_filing(self, scope_name, task_name, activity_text):
        if self._erp_ct_is_registration_scope(scope_name):
            return False
        return self._erp_ct_is_filing_scope(scope_name)

    @api.model
    def _erp_ct_resolve_serv_freq(self, activity, task):
        for record in (activity, task):
            if not record:
                continue
            for field_name in ("cpabooks_activity_stagger_type", "stagger_type"):
                if field_name not in record._fields:
                    continue
                value = record[field_name]
                if value:
                    return value
        return "yearly"

    @api.model
    def _erp_ct_serv_freq_label(self, value):
        if not value:
            return _("Yearly")
        return dict(TASK_STAGGER_SERV_FREQ_SELECTION).get(value, value)

    @api.model
    def _erp_ct_calculate_values(self, activity):
        values = {
            "erp_ct_scope_name": False,
            "erp_ct_is_filing": False,
            "erp_ct_serv_freq": False,
            "erp_ct_filing_year": 0,
            "erp_ct_year_label": False,
        }
        if activity.res_model != "project.task":
            return values
        task = self._erp_vat_get_activity_task(activity)
        scope_name = self._erp_vat_get_activity_scope_name(activity, task)
        if not self._erp_ct_activity_is_filing(scope_name, "", ""):
            return values
        due_date = activity.date_deadline and fields.Date.to_date(activity.date_deadline)
        filing_year = due_date.year if due_date else 0
        serv_freq = self._erp_ct_resolve_serv_freq(activity, task)
        values.update({
            "erp_ct_scope_name": scope_name or False,
            "erp_ct_is_filing": True,
            "erp_ct_serv_freq": serv_freq,
            "erp_ct_filing_year": filing_year,
            "erp_ct_year_label": str(filing_year) if filing_year else False,
        })
        return values

    @api.model
    def _erp_ct_filing_domain(self):
        return [("erp_ct_is_filing", "=", True)]

    @api.model
    def _erp_ct_candidate_domain(self):
        ct_filing_scope = self._erp_ct_filing_scope_record()
        ct_reg_scope = self.env.ref(
            "co_erp_tally.erp_service_scope_ct_registration",
            raise_if_not_found=False,
        )
        scope_ids = [scope.id for scope in (ct_filing_scope, ct_reg_scope) if scope]
        clauses = [("erp_ct_is_filing", "=", True)]
        if scope_ids:
            scope_match = [
                "|", "|", "|",
                ("task_id.contract_scope_id", "in", scope_ids),
                ("erp_task_id.contract_scope_id", "in", scope_ids),
                ("erp_contract_scope_id", "in", scope_ids),
                ("res_model", "=", "project.task"),
            ]
            return ["|"] + clauses + scope_match
        return [
            "|",
            ("erp_ct_is_filing", "=", True),
            "|",
            ("res_model", "=", "project.task"),
            ("task_id", "!=", False),
        ]

    @api.depends(
        "task_id",
        "erp_task_id",
        "res_model",
        "res_id",
        "task_id.name",
        "erp_task_id.name",
    )
    def _compute_erp_ct_task_name(self):
        for activity in self:
            task = self._erp_vat_get_activity_task(activity)
            activity.erp_ct_task_name = (task.display_name or task.name or "") if task else ""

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
        "activity_type_id",
        "activity_type_id.name",
    )
    def _compute_erp_ct_filing_fields(self):
        for activity in self:
            values = self._erp_ct_calculate_values(activity)
            activity.erp_ct_scope_name = values["erp_ct_scope_name"]
            activity.erp_ct_is_filing = values["erp_ct_is_filing"]
            activity.erp_ct_serv_freq = values["erp_ct_serv_freq"]
            activity.erp_ct_filing_year = values["erp_ct_filing_year"]
            activity.erp_ct_year_label = values["erp_ct_year_label"]

    @api.depends("erp_ct_is_filing", "erp_ct_serv_freq", "erp_ct_filing_year", "date_deadline")
    def _compute_erp_ct_info_html(self):
        for activity in self:
            if not activity.erp_ct_is_filing:
                activity.erp_ct_info_html = False
                continue
            freq_label = self._erp_ct_serv_freq_label(activity.erp_ct_serv_freq)
            year_label = activity.erp_ct_year_label or _("Not set")
            due_label = activity.date_deadline and fields.Date.to_string(activity.date_deadline) or _("No due date")
            activity.erp_ct_info_html = (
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
                _("Corporate Tax (CT) Filing"),
                _("Serv Freq / Stagger"),
                freq_label,
                _("Filing year (from due date)"),
                year_label,
                _("Due date"),
                due_label,
                _("CT filings are grouped by due-date year. Only tasks with scope CT Filing are included (CT Registration is excluded). Set Serv Freq / Stagger on the activity or linked task."),
            )

    @api.model
    def _erp_ct_action_context(self):
        return {
            "search_default_ct_filing": 1,
            "search_default_group_by_due_year": 1,
        }

    @api.model
    def action_open_erp_ct_filing(self):
        activities = self.with_context(active_test=False).search(self._erp_ct_candidate_domain())
        if activities:
            for activity in activities:
                values = self._erp_ct_calculate_values(activity)
                self._cr.execute(
                    """
                    UPDATE mail_activity
                       SET erp_ct_scope_name = %s,
                           erp_ct_is_filing = %s,
                           erp_ct_serv_freq = %s,
                           erp_ct_filing_year = %s,
                           erp_ct_year_label = %s
                     WHERE id = %s
                    """,
                    (
                        values["erp_ct_scope_name"],
                        values["erp_ct_is_filing"],
                        values["erp_ct_serv_freq"],
                        values["erp_ct_filing_year"],
                        values["erp_ct_year_label"],
                        activity.id,
                    ),
                )
            self.invalidate_cache()
            filing_activities = activities.filtered(
                lambda rec: self._erp_ct_calculate_values(rec)["erp_ct_is_filing"]
            )
            filing_activities._ensure_ct_checklist_lines()
        action = self.env.ref("co_erp_tally.erp_service_ct_filing_action").read()[0]
        action = self._erp_mail_activity_action_with_views(
            action,
            "co_erp_tally.erp_service_ct_filing_tree_view",
        )
        action["domain"] = self._erp_ct_filing_domain()
        action["context"] = self._erp_ct_action_context()
        return action

    @api.model
    def action_create_erp_ct_activity(self):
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
                "default_cpabooks_activity_stagger_type": "yearly",
            },
        }


class ProjectTask(models.Model):
    _inherit = "project.task"

    erp_ct_scope_name = fields.Char(
        string="CT Scope",
        compute="_compute_erp_ct_filing_fields",
        store=True,
        readonly=True,
    )
    erp_ct_is_filing = fields.Boolean(
        string="Is CT Filing",
        compute="_compute_erp_ct_filing_fields",
        store=True,
        index=True,
    )
    erp_ct_serv_freq = fields.Selection(
        selection=TASK_STAGGER_SERV_FREQ_SELECTION,
        string="Serv Freq / Stagger",
        compute="_compute_erp_ct_filing_fields",
        store=True,
        readonly=True,
    )
    erp_ct_filing_year = fields.Integer(
        string="Filing Year",
        compute="_compute_erp_ct_filing_fields",
        store=True,
        index=True,
    )
    erp_ct_year_label = fields.Char(
        string="CT Year Bucket",
        compute="_compute_erp_ct_filing_fields",
        store=True,
        index=True,
    )
    erp_ct_info_html = fields.Html(
        string="CT Filing Info",
        compute="_compute_erp_ct_info_html",
        sanitize=False,
    )
    ct_checklist_line_ids = fields.One2many("erp.service.ct.checklist.line", "task_id", string="CT Filing Score")
    ct_score = fields.Float(string="Score %", compute="_compute_ct_checklist_metrics", store=True)
    ct_progress_percent = fields.Float(string="Progress %", compute="_compute_ct_checklist_metrics", store=True)
    ct_progress_graph_html = fields.Html(string="Progress Graph", compute="_compute_ct_progress_graph_html", sanitize=False)
    ct_return_remarks = fields.Text(string="CT Remarks")
    erp_l4_cpt_cont_label = fields.Char(
        string="L4 CPT Cont.",
        compute="_compute_erp_l4_cpt_cont_label",
    )
    stage_name = fields.Char(
        string="Status",
        compute="_compute_stage_name",
        store=True,
    )

    def _auto_init(self):
        columns = {
            "erp_ct_scope_name": "varchar",
            "erp_ct_is_filing": "bool",
            "erp_ct_serv_freq": "varchar",
            "erp_ct_filing_year": "int4",
            "erp_ct_year_label": "varchar",
            "ct_score": "float8",
            "ct_progress_percent": "float8",
            "ct_return_remarks": "text",
            "stage_name": "varchar",
        }
        for column_name, column_type in columns.items():
            if not column_exists(self.env.cr, "project_task", column_name):
                create_column(self.env.cr, "project_task", column_name, column_type)
        return super()._auto_init()

    @api.model
    def _erp_ct_calculate_values(self, task):
        values = {
            "erp_ct_scope_name": False,
            "erp_ct_is_filing": False,
            "erp_ct_serv_freq": False,
            "erp_ct_filing_year": 0,
            "erp_ct_year_label": False,
        }
        scope_name = task.contract_scope_id.name
        if not self.env['mail.activity']._erp_ct_activity_is_filing(scope_name, "", ""):
            return values
        due_date = task.date_deadline and fields.Date.to_date(task.date_deadline)
        filing_year = due_date.year if due_date else 0
        serv_freq = task.stagger_type or "yearly"
        values.update({
            "erp_ct_scope_name": scope_name or False,
            "erp_ct_is_filing": True,
            "erp_ct_serv_freq": serv_freq,
            "erp_ct_filing_year": filing_year,
            "erp_ct_year_label": str(filing_year) if filing_year else False,
        })
        return values

    @api.depends("contract_scope_id", "stagger_type", "date_deadline")
    def _compute_erp_ct_filing_fields(self):
        for task in self:
            values = self._erp_ct_calculate_values(task)
            task.erp_ct_scope_name = values["erp_ct_scope_name"]
            task.erp_ct_is_filing = values["erp_ct_is_filing"]
            task.erp_ct_serv_freq = values["erp_ct_serv_freq"]
            task.erp_ct_filing_year = values["erp_ct_filing_year"]
            task.erp_ct_year_label = values["erp_ct_year_label"]

    @api.depends("erp_ct_is_filing", "erp_ct_serv_freq", "erp_ct_filing_year", "date_deadline")
    def _compute_erp_ct_info_html(self):
        for task in self:
            if not task.erp_ct_is_filing:
                task.erp_ct_info_html = False
                continue
            freq_label = self.env['mail.activity']._erp_ct_serv_freq_label(task.erp_ct_serv_freq)
            year_label = task.erp_ct_year_label or _("Not set")
            due_label = task.date_deadline and fields.Date.to_string(task.date_deadline) or _("No due date")
            task.erp_ct_info_html = (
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
                _("Corporate Tax (CT) Filing"),
                _("Serv Freq / Stagger"),
                freq_label,
                _("Filing year (from due date)"),
                year_label,
                _("Due date"),
                due_label,
                _("CT filings are grouped by due-date year. Set Serv Freq / Stagger on the task."),
            )

    @api.depends("ct_checklist_line_ids.is_done", "ct_checklist_line_ids.time_minutes")
    def _compute_ct_checklist_metrics(self):
        for task in self:
            lines = task.ct_checklist_line_ids
            total_weight = sum(lines.mapped("time_minutes"))
            if not total_weight:
                total_weight = float(len(lines))
                done_weight = float(len(lines.filtered("is_done")))
            else:
                done_weight = float(sum(line.time_minutes for line in lines if line.is_done))
            score = (100.0 * done_weight / total_weight) if total_weight else 0.0
            task.ct_score = round(score, 2)
            task.ct_progress_percent = task.ct_score

    @api.depends("ct_progress_percent")
    def _compute_ct_progress_graph_html(self):
        for task in self:
            width = max(min(task.ct_progress_percent or 0.0, 100.0), 0.0)
            task.ct_progress_graph_html = (
                "<div style='max-width:420px'>"
                "<div style='display:flex;justify-content:space-between;font-weight:600;margin-bottom:6px;'>"
                "<span>CT Filing Progress</span><span>%s%%</span>"
                "</div>"
                "<div style='height:14px;background:#d9e2ec;border-radius:999px;overflow:hidden;'>"
                "<div style='height:14px;width:%s%%;background:linear-gradient(90deg,#1d4ed8,#3b82f6);'></div>"
                "</div></div>"
            ) % (round(width, 2), round(width, 2))

    def _compute_erp_l4_cpt_cont_label(self):
        from . import erp_service_unified_shell_common as shell_common
        for task in self:
            contract = task.service_contract_id
            task.erp_l4_cpt_cont_label = (
                shell_common._cpabooks_cpt_register_display_label(contract) if contract else ""
            )

    @api.depends("stage_id", "stage_id.name")
    def _compute_stage_name(self):
        for task in self:
            task.stage_name = task.stage_id.name or _("Undefined")

    def _ensure_ct_checklist_lines(self):
        if self.env.context.get("skip_ct_checklist_seed"):
            return
        MailAct = self.env['mail.activity']
        template = MailAct._erp_ct_default_checklist_steps()
        legacy_renames = MailAct._erp_ct_legacy_step_renames()
        for task in self.filtered("erp_ct_is_filing"):
            for line in task.ct_checklist_line_ids:
                new_name = legacy_renames.get(line.name)
                if not new_name or new_name == line.name:
                    continue
                duplicate = task.ct_checklist_line_ids.filtered(
                    lambda rec, line_id=line.id, target=new_name: rec.id != line_id and rec.name == target
                )
                if duplicate:
                    if line.is_done and not duplicate[:1].is_done:
                        duplicate[:1].write({"is_done": True})
                    line.unlink()
                else:
                    line.write({"name": new_name})
            existing_by_name = {line.name: line for line in task.ct_checklist_line_ids if line.name}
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
                task.write({"ct_checklist_line_ids": commands})

    @api.model
    def action_open_erp_ct_filing(self):
        scope_record = self.env.ref("co_erp_tally.erp_service_scope_ct", raise_if_not_found=False)
        tasks = self.search([("contract_scope_id", "=", scope_record.id)]) if scope_record else self.env["project.task"]
        if tasks:
            for task in tasks:
                values = self._erp_ct_calculate_values(task)
                self._cr.execute(
                    """
                    UPDATE project_task
                       SET erp_ct_scope_name = %s,
                           erp_ct_is_filing = %s,
                           erp_ct_serv_freq = %s,
                           erp_ct_filing_year = %s,
                           erp_ct_year_label = %s
                     WHERE id = %s
                    """,
                    (
                        values["erp_ct_scope_name"],
                        values["erp_ct_is_filing"],
                        values["erp_ct_serv_freq"],
                        values["erp_ct_filing_year"],
                        values["erp_ct_year_label"],
                        task.id,
                    ),
                )
            self.invalidate_cache()
            filing_tasks = tasks.filtered(
                lambda rec: self._erp_ct_calculate_values(rec)["erp_ct_is_filing"]
            )
            filing_tasks._ensure_ct_checklist_lines()
        action = self.env.ref("co_erp_tally.erp_service_ct_filing_action").read()[0]
        action["domain"] = [("erp_ct_is_filing", "=", True)]
        action["context"] = {
            "search_default_ct_filing": 1,
            "search_default_group_by_due_year": 1,
        }
        return action

    @api.onchange("contract_scope_id", "service_contract_id", "cpabooks_shell_nav_contract_id")
    def _onchange_ct_filing_defaults(self):
        scope_record = self.env.ref("co_erp_tally.erp_service_scope_ct", raise_if_not_found=False)
        if scope_record and self.contract_scope_id == scope_record:
            contract = self.service_contract_id or self.cpabooks_shell_nav_contract_id
            if contract and contract.contract_expiry_date:
                self.date_deadline = contract.contract_expiry_date

    @api.model_create_multi
    def create(self, vals_list):
        scope_record = self.env.ref("co_erp_tally.erp_service_scope_ct", raise_if_not_found=False)
        for vals in vals_list:
            if not vals.get("date_deadline") and scope_record:
                scope_id = vals.get("contract_scope_id")
                if scope_id == scope_record.id:
                    contract_id = vals.get("service_contract_id") or vals.get("cpabooks_shell_nav_contract_id")
                    if contract_id:
                        contract = self.env["erp.service.contract"].browse(contract_id)
                        if contract.contract_expiry_date:
                            vals["date_deadline"] = contract.contract_expiry_date
        tasks = super().create(vals_list)
        tasks._ensure_ct_checklist_lines()
        return tasks

    def write(self, vals):
        scope_record = self.env.ref("co_erp_tally.erp_service_scope_ct", raise_if_not_found=False)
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
        result = super().write(vals)
        if any(field in vals for field in (
            "contract_scope_id", "stagger_type", "date_deadline", "name",
        )):
            self._ensure_ct_checklist_lines()
        return result
