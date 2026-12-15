# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import erp_service_unified_shell_common as _cp_shell_common

_cpabooks_shell_activity_create_defaults = _cp_shell_common._cpabooks_shell_activity_create_defaults


class ErpServiceSptRegisterExtend(models.Model):
    _name = "erp.service.spt"
    _inherit = [
        "erp.service.spt",
        "erp.service.cpt.task.embed.mixin",
        "erp.document.payment.plan.mixin",
        "erp.service.correct.scope.mixin",
    ]

    active = fields.Boolean(default=True)
    remarks = fields.Text(string="Remarks")
    source_project_id = fields.Many2one("project.project", string="Project")
    primary_task_id = fields.Many2one(
        "project.task",
        string="Task/Item/ Exp Name",
        compute="_compute_primary_task_fields",
        inverse="_inverse_primary_task_id",
        readonly=False,
    )
    task_link_ids = fields.Many2many(
        "project.task",
        "erp_service_spt_task_rel",
        "spt_id",
        "task_id",
        string="Linked Tasks",
    )
    all_task_ids = fields.Many2many(
        "project.task",
        compute="_compute_all_task_ids",
        string="All Linked Tasks",
    )
    all_project_ids = fields.Many2many(
        "project.project",
        compute="_compute_all_project_ids",
        string="All Related Projects",
    )
    project_count = fields.Integer(compute="_compute_register_counts")
    task_count = fields.Integer(compute="_compute_register_counts")
    activity_count = fields.Integer(compute="_compute_register_counts")
    primary_task_name = fields.Char(
        compute="_compute_primary_task_fields",
        inverse="_inverse_primary_task_name",
        string="Primary Service",
    )
    payment_plan_line_ids = fields.One2many(
        "erp.document.payment.plan.line",
        "spt_id",
        string="Payment Plan Lines",
    )
    frequency = fields.Selection(
        [
            ("monthly", "Monthly"),
            ("quarterly", "Quarterly"),
            ("yearly", "Yearly"),
            ("one_time", "One Time"),
        ],
        string="Frequency",
        default="monthly",
        store=True,
        tracking=True,
    )
    crm_lead_id = fields.Many2one("crm.lead", string="CRM Opportunity", tracking=True)
    contract_scope_id = fields.Many2one("erp.service.contract.scope", string="Scope Name", tracking=True)
    contract_initiated_date = fields.Date(string="Cont. Initiated", tracking=True)
    contract_period_months = fields.Integer(
        string="Cont Period in month",
        default=12,
        tracking=True,
    )
    contract_start_date = fields.Date(
        related="start_date",
        string="Cont. Starting",
        readonly=False,
        store=True,
    )
    contract_expiry_date = fields.Date(
        related="end_date",
        string="Cont. Ending",
        readonly=False,
        store=True,
    )
    renewal_date = fields.Date(string="Renewal Date", tracking=True)
    invoice_value = fields.Monetary(
        string="Invoice Value",
        currency_field="currency_id",
        compute="_compute_spt_invoice_value",
        store=True,
        readonly=True,
    )
    monthly_amount = fields.Monetary(
        string="Monthly Amount",
        currency_field="currency_id",
        compute="_compute_spt_invoice_value",
        store=True,
        readonly=True,
    )
    quarterly_amount = fields.Monetary(
        string="Quarterly Amount",
        currency_field="currency_id",
        compute="_compute_spt_invoice_value",
        store=True,
        readonly=True,
    )
    yearly_amount = fields.Monetary(
        string="Yearly Amount",
        currency_field="currency_id",
        compute="_compute_spt_invoice_value",
        store=True,
        readonly=True,
    )
    spt_register_sr = fields.Integer(string="Sr.", compute="_compute_spt_register_sr")

    def _sync_spt_item_frequency(self):
        """Keep the default expense item aligned with register Inv. Frequency (CPT-style)."""
        for spt in self:
            if not spt.frequency or not spt.item_ids:
                continue
            item = spt.item_ids[:1]
            if item.frequency == spt.frequency:
                continue
            if spt.id:
                item.write({"frequency": spt.frequency})
            else:
                item.frequency = spt.frequency

    @api.depends("total_amount", "frequency")
    def _compute_spt_invoice_value(self):
        for spt in self:
            amounts = spt._spt_financial_amounts()
            spt.invoice_value = amounts.get("invoice_value") or 0.0
            spt.monthly_amount = amounts.get("monthly_amount") or 0.0
            spt.quarterly_amount = amounts.get("quarterly_amount") or 0.0
            spt.yearly_amount = amounts.get("yearly_amount") or 0.0

    @api.depends("start_date", "name")
    def _compute_spt_register_sr(self):
        if not self:
            return
        ordered = self.sorted(
            lambda rec: (rec.start_date or fields.Date.from_string("1900-01-01"), rec.id)
        )
        serial_by_id = {rec.id: index for index, rec in enumerate(ordered, 1)}
        for spt in self:
            spt.spt_register_sr = serial_by_id.get(spt.id, 0)

    def _spt_shell_task_link_vals(self, task):
        self.ensure_one()
        if not task:
            return {}
        project = task.project_id or self.source_project_id
        vals = {}
        if project and not self.source_project_id:
            vals["source_project_id"] = project.id
        if "crm_id" in task._fields and task.crm_id:
            vals["crm_lead_id"] = task.crm_id.id
        elif project and "crm_id" in project._fields and project.crm_id:
            vals["crm_lead_id"] = project.crm_id.id
        if task.partner_id and not self.partner_id:
            vals["partner_id"] = task.partner_id.id
        return vals

    @api.model
    def _spt_contract_helpers(self):
        return self.env["erp.service.contract"]

    @api.model
    def _spt_frequency_selection(self):
        return {"monthly", "quarterly", "yearly", "one_time"}

    @api.model
    def _spt_frequency_from_contract(self, frequency):
        frequency = frequency or "monthly"
        allowed = self._spt_frequency_selection()
        if frequency in allowed:
            return frequency
        if frequency == "half_yearly":
            return "quarterly"
        if frequency == "quarterly_4m":
            return "quarterly"
        return "monthly"

    def _spt_period_months(self):
        self.ensure_one()
        months = int(self.contract_period_months or 12)
        return months if months > 0 else 12

    @api.model
    def _spt_end_date_from_start(self, start_date, period_months=12):
        if not start_date:
            return False
        months = int(period_months or 12)
        if months <= 0:
            months = 12
        return fields.Date.to_date(start_date) + relativedelta(months=months, days=-1)

    @api.model
    def _spt_renewal_date_from_start(self, start_date, period_months=12):
        end_date = self._spt_end_date_from_start(start_date, period_months)
        return end_date + relativedelta(days=-1) if end_date else False

    @api.model
    def _spt_task_base_date(self, task):
        if not task:
            return fields.Date.context_today(self)
        return (
            task.date_start
            or (task.create_date.date() if task.create_date else False)
            or task.date_deadline
            or getattr(task, "next_billing_date", False)
            or fields.Date.context_today(self)
        )

    def _spt_shell_task_date_vals(self, task):
        self.ensure_one()
        if not task:
            return {}
        contract = self._spt_contract_helpers()
        base_date = self._spt_task_base_date(task)
        contract_frequency = contract._map_task_invoice_frequency(task)
        frequency = self._spt_frequency_from_contract(contract_frequency)
        current_start, _, _ = contract._roll_forward_auto_renew_dates(
            base_date,
            contract_frequency,
            False,
        )
        period = self.contract_period_months or 12
        current_end = self._spt_end_date_from_start(current_start, period)
        current_renewal = self._spt_renewal_date_from_start(current_start, period)
        return {
            "contract_initiated_date": base_date,
            "start_date": current_start,
            "end_date": current_end,
            "renewal_date": current_renewal if self.status != "done" else False,
            "frequency": frequency,
        }

    @api.model
    def _spt_apply_contract_date_defaults(self, vals, status="draft"):
        vals = dict(vals)
        contract = self._spt_contract_helpers()
        frequency = self._spt_frequency_from_contract(vals.get("frequency") or "monthly")
        vals.setdefault("frequency", frequency)
        vals.setdefault("contract_period_months", 12)
        start_date = (
            vals.get("contract_initiated_date")
            or vals.get("start_date")
            or vals.get("contract_start_date")
        )
        if not start_date:
            return vals
        start_date = fields.Date.to_date(start_date)
        vals.setdefault("contract_initiated_date", start_date)
        vals.setdefault("start_date", start_date)
        current_start, _, _ = contract._roll_forward_auto_renew_dates(
            start_date,
            frequency,
            False,
        )
        period = vals.get("contract_period_months") or 12
        current_end = self._spt_end_date_from_start(current_start, period)
        current_renewal = self._spt_renewal_date_from_start(current_start, period)
        vals.setdefault("start_date", current_start)
        vals.setdefault("end_date", current_end)
        if status != "done" and frequency != "one_time" and "renewal_date" not in vals:
            vals["renewal_date"] = current_renewal
        return vals

    def _sync_spt_shell_contract_dates(self):
        contract = self._spt_contract_helpers()
        for spt in self:
            start_date = spt.contract_initiated_date or spt.start_date
            if not start_date:
                continue
            frequency = spt.frequency or "monthly"
            period = spt._spt_period_months()
            current_start, _, _ = contract._roll_forward_auto_renew_dates(
                start_date,
                frequency,
                False,
            )
            current_end = spt._spt_end_date_from_start(current_start, period)
            current_renewal = spt._spt_renewal_date_from_start(current_start, period)
            updates = {}
            if not spt.contract_initiated_date:
                updates["contract_initiated_date"] = start_date
            if not spt.start_date:
                updates["start_date"] = current_start
            if not spt.end_date:
                updates["end_date"] = current_end
            if spt.status != "done" and spt.frequency != "one_time" and not spt.renewal_date:
                updates["renewal_date"] = current_renewal
            if updates:
                spt.with_context(skip_spt_shell_date_sync=True).write(updates)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        return self._spt_apply_contract_date_defaults(res, status=res.get("status") or "draft")

    @api.model
    def create(self, vals):
        vals = self._spt_apply_contract_date_defaults(vals, status=vals.get("status") or "draft")
        record = super().create(vals)
        record._sync_spt_item_frequency()
        record._sync_spt_shell_contract_dates()
        record._ensure_spt_cont_order_schedule()
        if (
            not record.service_line_ids
            and record._spt_schedule_amount()
            and not self.env.context.get("skip_spt_auto_cont_orders")
        ):
            record._generate_spt_cont_order_lines()
        return record

    def write(self, vals):
        recalc_dates = {"frequency", "contract_initiated_date", "contract_period_months", "start_date", "contract_start_date"} & set(vals.keys())
        result = super().write(vals)
        if "frequency" in vals:
            self._sync_spt_item_frequency()
        if not self.env.context.get("skip_spt_shell_date_sync"):
            if recalc_dates:
                contract = self._spt_contract_helpers()
                for spt in self:
                    start_date = spt.start_date or spt.contract_initiated_date
                    if not start_date:
                        continue
                    period = spt._spt_period_months()
                    current_start, _, _ = contract._roll_forward_auto_renew_dates(
                        start_date,
                        spt.frequency or "monthly",
                        False,
                    )
                    current_end = spt._spt_end_date_from_start(current_start, period)
                    current_renewal = spt._spt_renewal_date_from_start(current_start, period)
                    patch = {"start_date": current_start, "end_date": current_end}
                    if spt.status != "done":
                        patch["renewal_date"] = current_renewal
                    spt.with_context(skip_spt_shell_date_sync=True).write(patch)
            elif {"start_date", "end_date", "renewal_date"} & set(vals.keys()):
                self._sync_spt_shell_contract_dates()
        if "primary_task_id" in vals or "source_project_id" in vals:
            for spt in self:
                if not spt.primary_task_id:
                    continue
                link_vals = {
                    key: value
                    for key, value in spt._spt_shell_task_link_vals(spt.primary_task_id).items()
                    if key in spt._fields and not spt[key]
                }
                date_vals = {
                    key: value
                    for key, value in spt._spt_shell_task_date_vals(spt.primary_task_id).items()
                    if key in spt._fields and not spt[key]
                }
                link_vals.update(date_vals)
                if link_vals:
                    spt.with_context(skip_spt_shell_date_sync=True).write(link_vals)
        schedule_fields = {"total_amount", "frequency", "start_date", "end_date", "expense_type_id", "contract_start_date", "contract_expiry_date"}
        if schedule_fields & set(vals.keys()):
            self._ensure_spt_cont_order_schedule()
        if {"expense_type_id", "expense_name_id", "partner_id"} & set(vals.keys()):
            self._spt_sync_order_register_fields()
        return result

    @api.depends("task_link_ids", "source_project_id", "source_project_id.task_ids")
    def _compute_all_task_ids(self):
        for spt in self:
            tasks = spt.task_link_ids | spt.source_project_id.task_ids
            spt.all_task_ids = tasks

    @api.depends("source_project_id", "all_task_ids.project_id")
    def _compute_all_project_ids(self):
        for spt in self:
            projects = spt.source_project_id | spt.all_task_ids.mapped("project_id")
            spt.all_project_ids = projects

    @api.depends("task_link_ids", "source_project_id", "source_project_id.task_ids")
    def _compute_primary_task_fields(self):
        for spt in self:
            linked = spt.task_link_ids
            if spt.primary_task_id and (not linked or spt.primary_task_id in linked):
                task = spt.primary_task_id
            elif linked:
                task = linked[:1]
            else:
                task = False
            spt.primary_task_id = task
            spt.primary_task_name = task.name if task else False

    def _inverse_primary_task_id(self):
        for spt in self:
            task = spt.primary_task_id
            if task and task not in spt.task_link_ids:
                spt.task_link_ids = [(4, task.id)]
            if task and task.project_id and not spt.source_project_id:
                spt.source_project_id = task.project_id

    @api.onchange("expense_type_id")
    def _onchange_spt_expense_type_id(self):
        """Do not copy Expenses Type into Expense Name / item name (group already shows type)."""
        return

    def _spt_apply_cpt_amount_onchange(self):
        Contract = self.env["erp.service.contract"]
        for spt in self:
            amounts = Contract._financial_amounts_from_contract_amount(
                spt.total_amount or 0.0,
                spt.frequency or "monthly",
            )
            spt.update({
                "monthly_amount": amounts["monthly_amount"],
                "quarterly_amount": amounts["quarterly_amount"],
                "yearly_amount": amounts["yearly_amount"],
                "invoice_value": amounts["invoice_value"],
            })

    @api.onchange("total_amount")
    def _onchange_spt_amount_fields(self):
        self._spt_apply_cpt_amount_onchange()

    @api.onchange("yearly_amount")
    def _onchange_spt_yearly_amount(self):
        for spt in self:
            if not spt.yearly_amount:
                continue
            if (spt.frequency or "monthly") in ("yearly", "one_time"):
                spt.total_amount = spt.yearly_amount
            spt._spt_apply_cpt_amount_onchange()

    @api.onchange("monthly_amount")
    def _onchange_spt_monthly_amount(self):
        for spt in self:
            if not spt.monthly_amount:
                continue
            if (spt.frequency or "monthly") == "monthly":
                spt.total_amount = spt.monthly_amount
            spt._spt_apply_cpt_amount_onchange()

    @api.onchange("quarterly_amount")
    def _onchange_spt_quarterly_amount(self):
        for spt in self:
            if not spt.quarterly_amount:
                continue
            if (spt.frequency or "monthly") == "quarterly":
                spt.total_amount = spt.quarterly_amount
            spt._spt_apply_cpt_amount_onchange()

    @api.onchange("primary_task_id", "source_project_id")
    def _onchange_spt_shell_links(self):
        contract = self._spt_contract_helpers()
        for spt in self:
            if spt.primary_task_id:
                for field_name, value in spt._spt_shell_task_link_vals(spt.primary_task_id).items():
                    setattr(spt, field_name, value)
                for field_name, value in spt._spt_shell_task_date_vals(spt.primary_task_id).items():
                    if field_name == "renewal_date" and spt.status == "done":
                        continue
                    setattr(spt, field_name, value)
            elif spt.source_project_id and "crm_id" in spt.source_project_id._fields and spt.source_project_id.crm_id:
                spt.crm_lead_id = spt.source_project_id.crm_id

    @api.onchange("contract_initiated_date")
    def _onchange_spt_contract_initiated_date(self):
        for spt in self:
            if not spt.contract_initiated_date:
                continue
            if not spt.start_date:
                spt.start_date = spt.contract_initiated_date
            period = spt._spt_period_months()
            spt.end_date = spt._spt_end_date_from_start(spt.start_date, period)
            if spt.status != "done":
                spt.renewal_date = spt._spt_renewal_date_from_start(spt.start_date, period)

    @api.onchange("contract_start_date", "start_date")
    def _onchange_spt_contract_start_date(self):
        for spt in self:
            if not spt.start_date:
                continue
            if not spt.contract_initiated_date:
                spt.contract_initiated_date = spt.start_date
            period = spt._spt_period_months()
            spt.end_date = spt._spt_end_date_from_start(spt.start_date, period)
            if spt.status != "done":
                spt.renewal_date = spt._spt_renewal_date_from_start(spt.start_date, period)

    @api.onchange("contract_period_months")
    def _onchange_spt_contract_period_months(self):
        for spt in self:
            if not spt.start_date:
                continue
            period = spt._spt_period_months()
            spt.end_date = spt._spt_end_date_from_start(spt.start_date, period)
            if spt.status != "done":
                spt.renewal_date = spt._spt_renewal_date_from_start(spt.start_date, period)

    @api.onchange("frequency")
    def _onchange_spt_frequency_contract_dates(self):
        for spt in self:
            spt._sync_spt_item_frequency()
            spt._spt_apply_cpt_amount_onchange()

    @api.onchange("contract_expiry_date", "end_date")
    def _onchange_spt_contract_expiry_date(self):
        for spt in self:
            if spt.end_date and spt.status != "done":
                spt.renewal_date = fields.Date.to_date(spt.end_date) + relativedelta(days=-1)

    def _inverse_primary_task_name(self):
        for spt in self:
            task = spt.primary_task_id or spt.all_task_ids[:1]
            if task and spt.primary_task_name and spt.primary_task_name != task.name:
                task.write({"name": spt.primary_task_name})

    @api.depends("all_project_ids", "all_task_ids", "service_line_ids")
    def _compute_register_counts(self):
        for spt in self:
            spt.project_count = len(spt.all_project_ids)
            spt.task_count = len(spt.all_task_ids)
            activities = self.env["mail.activity"]
            if spt.all_task_ids:
                activities = self.env["mail.activity"].search([
                    ("res_model", "=", "project.task"),
                    ("res_id", "in", spt.all_task_ids.ids),
                ])
            spt.activity_count = len(activities)

    @api.onchange("source_project_id")
    def _onchange_source_project_id(self):
        if not self.source_project_id:
            return {"domain": {"primary_task_id": []}}
        project = self.source_project_id
        if self.primary_task_id and self.primary_task_id.project_id != project:
            self.primary_task_id = False
        if "crm_id" in project._fields and project.crm_id:
            self.crm_lead_id = project.crm_id
        return {"domain": {"primary_task_id": [("project_id", "=", project.id)]}}

    def action_open_projects(self):
        self.ensure_one()
        action = self.env.ref("project.open_view_project_all").read()[0]
        action["view_mode"] = "tree,form,kanban"
        if self.all_project_ids:
            action["domain"] = [("id", "in", self.all_project_ids.ids)]
        elif self.source_project_id:
            action["domain"] = [("id", "=", self.source_project_id.id)]
        else:
            action["domain"] = [("id", "=", 0)]
        action["name"] = _("Projects for %s") % self.display_name
        return action

    def action_open_tasks(self):
        self.ensure_one()
        tasks = self.all_task_ids
        if not tasks and self.source_project_id:
            tasks = self.env["project.task"].search([("project_id", "=", self.source_project_id.id)])
        ctx = {}
        if self.partner_id:
            ctx["default_partner_id"] = self.partner_id.id
        if self.source_project_id:
            ctx["default_project_id"] = self.source_project_id.id
        return _cp_shell_common._cpabooks_task_window_action(
            self.env,
            tasks,
            _("Tasks"),
            ctx,
        )

    def action_open_activities(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Activities for %s") % self.display_name,
            "res_model": "mail.activity",
            "view_mode": "tree,form",
            "domain": [
                ("res_model", "=", "project.task"),
                ("res_id", "in", self.all_task_ids.ids),
            ] if self.all_task_ids else [("id", "=", 0)],
            "context": {
                "default_res_model": "project.task",
                "default_res_id": self.all_task_ids[:1].id if self.all_task_ids else False,
            },
        }

    def action_create_activity(self):
        self.ensure_one()
        task = self.all_task_ids[:1]
        if not task and self.source_project_id:
            task = self.source_project_id.task_ids[:1]
        if not task:
            raise UserError(_("Create or link a task before creating an activity from SPT."))
        ctx = _cpabooks_shell_activity_create_defaults(self)
        ctx.setdefault("default_res_model", "project.task")
        ctx.setdefault("default_res_id", task.id)
        return {
            "type": "ir.actions.act_window",
            "name": _("L5 Create Activity"),
            "res_model": "mail.activity",
            "view_mode": "form",
            "target": "new",
            "context": ctx,
        }

    def action_add_activity(self):
        return self.action_create_activity()

    def action_create_task_from_spt(self):
        self.ensure_one()
        Project = self.env["project.project"]
        project = self.source_project_id
        if not project:
            partner = self.partner_id
            if not partner:
                raise UserError(_("Set a vendor / payee on the SPT before creating a task."))
            project = Project.create({
                "name": "%s | %s" % (partner.display_name, self.name),
                "partner_id": partner.id,
                "user_id": self.responsible_user_id.id or self.env.user.id,
            })
            self.source_project_id = project
        task = self.env["project.task"].create({
            "name": _("%s - Task") % self.display_name,
            "project_id": project.id,
            "partner_id": (project.partner_id or self.partner_id).id if (project.partner_id or self.partner_id) else False,
        })
        self.task_link_ids = [(4, task.id)]
        self.primary_task_id = task
        return {
            "type": "ir.actions.act_window",
            "name": _("Task"),
            "res_model": "project.task",
            "res_id": task.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_reset_spt_register(self):
        """Clear register amounts/dates; hide cont orders on L1 but keep them in L2 list."""
        Line = self.env["erp.service.spt.line"].sudo()
        Contract = self.env["erp.service.contract"].sudo()
        today = fields.Date.context_today(self)
        for spt in self:
            Line.search([
                ("spt_id", "=", spt.id),
                ("register_active", "=", True),
            ]).write({"register_active": False})
            frequency = spt.frequency or "monthly"
            period = spt._spt_period_months()
            current_start, _, _ = Contract._roll_forward_auto_renew_dates(
                today,
                frequency,
                False,
            )
            end_date = spt._spt_end_date_from_start(current_start, period)
            renewal_date = (
                spt._spt_renewal_date_from_start(current_start, period)
                if spt.status != "done"
                else False
            )
            amounts = Contract._financial_amounts_from_contract_amount(0.0, frequency)
            spt.with_context(
                skip_spt_shell_date_sync=True,
                skip_spt_register_amount_sync=True,
            ).write({
                "status": "draft",
                "total_amount": 0.0,
                "paid_amount": 0.0,
                "due_amount": 0.0,
                "monthly_amount": amounts["monthly_amount"],
                "quarterly_amount": amounts["quarterly_amount"],
                "yearly_amount": amounts["yearly_amount"],
                "invoice_value": amounts["invoice_value"],
                "contract_initiated_date": today,
                "start_date": current_start,
                "end_date": end_date,
                "renewal_date": renewal_date,
                "payment_plan_line_ids": [(5, 0, 0)],
            })
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_cpabooks_spt_convert_to(self, target_type):
        """Convert current SPT register into L1–L4 next document with prefilled data."""
        self.ensure_one()
        dispatch = {
            "spt_register": self._spt_convert_open_register,
            "spt_cont_order": self._spt_convert_open_cont_order,
            "spt_bill": self._spt_convert_create_bill,
            "spt_payment": self._spt_convert_register_payment,
        }
        if target_type not in dispatch:
            raise UserError(_("Unknown convert target: %s") % target_type)
        return dispatch[target_type]()

    def _spt_convert_default_context(self):
        self.ensure_one()
        ctx = {
            "default_expense_type_id": self.expense_type_id.id,
            "default_partner_id": self.partner_id.id if self.partner_id else False,
            "default_source_project_id": self.source_project_id.id if self.source_project_id else False,
            "default_responsible_user_id": self.responsible_user_id.id if self.responsible_user_id else False,
            "default_total_amount": self.total_amount,
            "default_start_date": self.start_date,
            "default_end_date": self.end_date,
            "default_contract_initiated_date": self.contract_initiated_date,
            "default_contract_period_months": self.contract_period_months or 12,
            "default_renewal_date": self.renewal_date,
            "default_frequency": self.frequency,
            "default_crm_lead_id": self.crm_lead_id.id if self.crm_lead_id else False,
            "default_status": "draft",
            "default_note": self.note,
        }
        if self.primary_task_id:
            ctx["default_task_link_ids"] = [(4, self.primary_task_id.id)]
        return ctx

    def _spt_convert_open_register(self):
        self.ensure_one()
        action = self.env.ref("co_erp_tally.erp_service_spt_register_action").read()[0]
        action.update({"view_mode": "form", "views": [(False, "form")], "target": "current"})
        action["context"] = dict(self.env.context, **self._spt_convert_default_context())
        return action

    def _spt_convert_ensure_cont_order_line(self):
        self.ensure_one()
        if not self.item_ids:
            self._ensure_default_item()
        if not self.service_line_ids:
            self._generate_spt_cont_order_lines()
        line = self.service_line_ids.filtered(
            lambda rec: rec.status != "cancelled"
        ).sorted("service_date")[:1]
        if not line:
            raise UserError(_("Could not create SPT cont order line."))
        return line

    def _spt_convert_open_cont_order(self):
        self.ensure_one()
        return self.action_open_spt_cont_order_wizard()

    def _spt_convert_create_bill_for_line(self, line):
        self.ensure_one()
        if line.bill_id:
            return line
        line._create_spt_bill()
        return line

    def _spt_convert_create_bill(self):
        self.ensure_one()
        if not self.partner_id:
            raise UserError(_("Set vendor / payee on the register before creating a bill."))
        pending = self.service_line_ids.filtered(
            lambda rec: rec.status != "cancelled" and not rec.bill_id
        ).sorted("service_date")
        line = pending[:1] or self._spt_convert_ensure_cont_order_line()
        line = self._spt_convert_create_bill_for_line(line)
        if not line.bill_id:
            raise UserError(_("Could not create SPT bill."))
        return line.action_view_bill()

    def _spt_convert_register_payment(self):
        self.ensure_one()
        if not self.partner_id:
            raise UserError(_("Set vendor / payee on the register before registering payment."))
        unpaid = self.service_line_ids.filtered(
            lambda rec: rec.bill_id and rec.bill_id.payment_state != "paid"
        ).sorted("service_date")
        if unpaid:
            line = unpaid[0]
        else:
            pending = self.service_line_ids.filtered(
                lambda rec: rec.status != "cancelled" and not rec.bill_id
            ).sorted("service_date")
            line = pending[:1] or self._spt_convert_ensure_cont_order_line()
            line = self._spt_convert_create_bill_for_line(line)
        if not line.bill_id:
            raise UserError(_("Create an SPT bill before registering payment."))
        if line.bill_id.payment_state == "paid":
            raise UserError(_("This SPT bill is already paid."))
        return line.action_register_bill_payment()

    def action_create_task(self):
        return self.action_create_task_from_spt()

    def action_open_service_lines(self):
        self.ensure_one()
        return self.action_open_service_review()

    def _scope_correction_task(self):
        self.ensure_one()
        return self.primary_task_id or self.all_task_ids[:1]

    def _scope_correction_project(self):
        self.ensure_one()
        return self.source_project_id or self.all_project_ids[:1]


class ErpServiceSptLineRegisterExtend(models.Model):
    _name = "erp.service.spt.line"
    _inherit = [
        "erp.service.spt.line",
        "mail.thread",
        "mail.activity.mixin",
        "erp.service.cpt.task.embed.mixin",
        "erp.service.correct.scope.mixin",
        "erp.document.payment.plan.mixin",
    ]

    sequence = fields.Integer(default=10)
    remarks = fields.Char(string="Remarks")
    payment_plan_line_ids = fields.One2many(
        "erp.document.payment.plan.line",
        "spt_line_id",
        string="Payment Plan Lines",
    )
    allocated_amount = fields.Monetary(
        string="Allocated",
        compute="_compute_payment_plan_list_totals",
        store=True,
        currency_field="currency_id",
    )
    pending_allocated_amount = fields.Monetary(
        string="Pending Allocated",
        compute="_compute_payment_plan_list_totals",
        store=True,
        currency_field="currency_id",
    )
    payment_amount = fields.Monetary(
        string="Paid",
        compute="_compute_payment_plan_list_totals",
        store=True,
        currency_field="currency_id",
    )
    due_amount = fields.Monetary(
        string="Due",
        compute="_compute_payment_plan_list_totals",
        store=True,
        currency_field="currency_id",
    )
    bill_id = fields.Many2one("account.move", string="Bill", copy=False, index=True)

    def _unlink_linked_cont_order_documents(self):
        """Delete allocations, payment plan rows, and bills linked to SPT cont orders."""
        self = self.sudo()
        Allocation = self.env["erp.service.income.expense.allocation"]
        PlanLine = self.env["erp.document.payment.plan.line"]
        Move = self.env["account.move"]
        for line in self:
            Allocation.search([("expense_line_id", "=", line.id)]).unlink()
            PlanLine.search([
                "|",
                ("spt_line_id", "=", line.id),
                ("expense_spt_line_id", "=", line.id),
            ]).unlink()
            bills = line.bill_id | Move.search([("service_spt_line_id", "=", line.id)])
            if line.bill_id:
                line.write({"bill_id": False})
            if bills:
                bills._cpabooks_force_unlink_cont_order_moves()

    bill_state = fields.Selection(related="bill_id.state", string="Bill State", store=True, readonly=True)
    bill_payment_state = fields.Selection(related="bill_id.payment_state", string="Bill Payment", store=True, readonly=True)
    spt_register_name = fields.Char(related="spt_id.name", string="SPT No.", store=True, readonly=True)
    spt_register_task_name = fields.Char(related="spt_id.primary_task_name", string="Task Name", store=True, readonly=True)
    spt_register_project_id = fields.Many2one(related="spt_id.source_project_id", string="Project Name", store=True, readonly=True)
    spt_register_contract_amount = fields.Monetary(related="spt_id.total_amount", string="Contract Amount", store=True, readonly=True, currency_field="currency_id")
    spt_register_monthly_amount = fields.Monetary(related="spt_id.monthly_amount", string="Monthly Amount", store=True, readonly=True, currency_field="currency_id")
    spt_register_frequency = fields.Selection(related="spt_id.frequency", string="Inv. Frequency", store=True, readonly=True)
    spt_register_start_date = fields.Date(related="spt_id.start_date", string="Cont. Starting", store=True, readonly=True)
    spt_register_end_date = fields.Date(related="spt_id.end_date", string="Cont. Ending", store=True, readonly=True)
    spt_register_state = fields.Selection(related="spt_id.status", string="Register State", store=True, readonly=True)
    spt_register_yearly_amount = fields.Monetary(related="spt_id.yearly_amount", string="Yearly Amount", store=True, readonly=True, currency_field="currency_id")
    spt_register_quarterly_amount = fields.Monetary(related="spt_id.quarterly_amount", string="Quarterly Amount", store=True, readonly=True, currency_field="currency_id")
    spt_register_invoice_value = fields.Monetary(related="spt_id.invoice_value", string="Invoice Value", store=True, readonly=True, currency_field="currency_id")
    spt_register_paid_amount = fields.Monetary(related="spt_id.paid_amount", string="Register Paid", store=True, readonly=True, currency_field="currency_id")
    spt_register_due_amount = fields.Monetary(related="spt_id.due_amount", string="Register Due", store=True, readonly=True, currency_field="currency_id")
    spt_register_responsible_user_id = fields.Many2one(related="spt_id.responsible_user_id", string="Assigned to", store=True, readonly=True)
    spt_register_contract_period_months = fields.Integer(related="spt_id.contract_period_months", string="Cont Period in month", store=True, readonly=True)
    spt_register_contract_initiated_date = fields.Date(related="spt_id.contract_initiated_date", string="Cont. initiated", store=True, readonly=True)
    spt_register_renewal_date = fields.Date(related="spt_id.renewal_date", string="Cont. renewal", store=True, readonly=True)
    spt_register_crm_lead_id = fields.Many2one(related="spt_id.crm_lead_id", string="CRM", store=True, readonly=True)
    spt_register_contract_scope_id = fields.Many2one(related="spt_id.contract_scope_id", string="Scope Name", store=True, readonly=True)

    @api.depends("amount", "payment_plan_line_ids.esd_allocated_amount", "payment_plan_line_ids.esd_paid_amount")
    def _compute_payment_plan_list_totals(self):
        for line in self:
            amount = line.amount or 0.0
            allocated = sum(line.payment_plan_line_ids.mapped("esd_allocated_amount"))
            paid = sum(line.payment_plan_line_ids.mapped("esd_paid_amount"))
            line.allocated_amount = allocated
            line.pending_allocated_amount = max(amount - allocated, 0.0)
            line.payment_amount = paid
            line.due_amount = max(amount - paid, 0.0)

    def action_mark_paid(self):
        for line in self:
            for plan_line in line.payment_plan_line_ids:
                if not plan_line.esd_paid_amount:
                    plan_line.esd_paid_amount = plan_line.esd_amount or line.amount or 0.0
            line.write({"status": "paid"})

    def name_get(self):
        if self.env.context.get("payment_plan_spt2_display"):
            result = []
            for line in self:
                project = line.spt_id.source_project_id if line.spt_id else False
                label = (project.name if project else line.name or _("SPT Cont. Order")).strip()
                result.append((line.id, label))
            return result
        return super().name_get()

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        spt_id = self.env.context.get("default_spt_id")
        if not spt_id:
            return res
        spt = self.env["erp.service.spt"].browse(spt_id).exists()
        if not spt:
            return res
        defaults = spt._apply_spt_line_create_defaults({"spt_id": spt.id})
        for key, value in defaults.items():
            if key in fields_list and key not in res:
                res[key] = value
        return res

    def _get_spt_expense_account(self):
        self.ensure_one()
        company = self.company_id or self.env.company
        Account = self.env["account.account"]
        expense_type = self.expense_type_id or (self.spt_id.expense_type_id if self.spt_id else False)
        if expense_type and expense_type.name:
            search_name = expense_type.name.replace("GT ", "").strip()
            account = Account.search([
                ("company_id", "=", company.id),
                ("deprecated", "=", False),
                ("internal_group", "=", "expense"),
                ("name", "ilike", search_name),
            ], limit=1)
            if account:
                return account
        account = Account.search([
            ("company_id", "=", company.id),
            ("deprecated", "=", False),
            ("internal_group", "=", "expense"),
        ], limit=1)
        if not account:
            raise UserError(_("Create at least one active expense account before creating SPT bills."))
        return account

    def _get_spt_bill_line_name(self):
        self.ensure_one()
        parts = []
        if self.expense_type_id:
            parts.append(self.expense_type_id.name)
        if self.name and self.name not in parts:
            parts.append(self.name)
        spt = self.spt_id
        if spt and spt.primary_task_name and spt.primary_task_name not in parts:
            parts.append(spt.primary_task_name)
        if self.service_date:
            parts.append(fields.Date.to_string(self.service_date))
        return " - ".join(parts) or _("SPT Expense")

    def _get_spt_bill_amount(self):
        self.ensure_one()
        if self.amount:
            return self.amount
        spt = self.spt_id
        if spt:
            return spt.invoice_value or spt.total_amount or 0.0
        return 0.0

    def _prepare_spt_bill_line_vals(self, expense_account=False):
        self.ensure_one()
        expense_account = expense_account or self._get_spt_expense_account()
        return {
            "name": self._get_spt_bill_line_name(),
            "quantity": 1.0,
            "price_unit": self._get_spt_bill_amount(),
            "account_id": expense_account.id,
        }

    def _prepare_spt_bill_vals(self, expense_account=False):
        self.ensure_one()
        spt = self.spt_id
        if not self.partner_id:
            raise UserError(_("Set vendor / payee on the SPT register before creating a bill."))
        expense_account = expense_account or self._get_spt_expense_account()
        bill_date = self.service_date or fields.Date.context_today(self)
        bill_vals = {
            "move_type": "in_invoice",
            "partner_id": self.partner_id.id,
            "invoice_date": bill_date,
            "service_spt_id": spt.id if spt else False,
            "service_spt_line_id": self.id,
            "invoice_origin": spt.name if spt else self.name,
            "ref": self.name,
            "invoice_line_ids": [(0, 0, self._prepare_spt_bill_line_vals(expense_account=expense_account))],
        }
        if self.company_id:
            bill_vals["company_id"] = self.company_id.id
        move_fields = self.env["account.move"]._fields
        if "esd_payment_date" in move_fields:
            bill_vals["esd_payment_date"] = bill_date
        if "invoice_date_due" in move_fields:
            bill_vals["invoice_date_due"] = bill_date
        if "invoice_payment_ref" in move_fields:
            bill_vals["invoice_payment_ref"] = self.name
        elif "payment_reference" in move_fields:
            bill_vals["payment_reference"] = self.name
        return bill_vals

    def _create_spt_bill(self):
        self.ensure_one()
        if self.bill_id:
            return self.bill_id
        bill = self.env["account.move"].create(self._prepare_spt_bill_vals())
        if self.payment_plan_line_ids and hasattr(self, "_copy_payment_plan_to_move"):
            self._copy_payment_plan_to_move(bill)
        return bill

    def action_create_bill(self):
        self.ensure_one()
        if self.bill_id:
            return self.action_view_bill()
        self._create_spt_bill()
        return self.action_view_bill()

    def action_view_bill(self):
        self.ensure_one()
        if not self.bill_id:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": self.bill_id.display_name,
            "res_model": "account.move",
            "res_id": self.bill_id.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_register_bill_payment(self):
        self.ensure_one()
        if not self.bill_id:
            raise UserError(_("Create a bill before registering payment."))
        bill = self.bill_id
        if bill.state == "draft" and hasattr(bill, "action_post"):
            bill.action_post()
        if hasattr(bill, "action_register_payment"):
            return bill.action_register_payment()
        raise UserError(_("Bill payment registration is not available."))

    def action_cpabooks_spt_line_convert_to(self, target_type):
        """Convert current SPT cont order line into L3/L4 documents."""
        self.ensure_one()
        dispatch = {
            "spt_register": self._spt_line_convert_open_register,
            "spt_cont_order": self._spt_line_convert_open_cont_order,
            "spt_bill": self._spt_line_convert_bill,
            "spt_payment": self._spt_line_convert_payment,
        }
        if target_type not in dispatch:
            raise UserError(_("Unknown convert target: %s") % target_type)
        return dispatch[target_type]()

    def _spt_line_convert_open_register(self):
        self.ensure_one()
        if not self.spt_id:
            raise UserError(_("No SPT register is linked to this cont order line."))
        return self.action_open_spt_form()

    def _spt_line_convert_open_cont_order(self):
        self.ensure_one()
        form_view = self.env.ref("co_erp_tally.erp_service_spt_cont_order_form_view")
        return {
            "type": "ir.actions.act_window",
            "name": self.display_name,
            "res_model": "erp.service.spt.line",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(form_view.id, "form")],
            "target": "current",
        }

    def _spt_line_convert_bill(self):
        self.ensure_one()
        return self.action_create_bill()

    def _spt_line_convert_payment(self):
        self.ensure_one()
        return self.action_register_bill_payment()

    def action_open_spt_form(self):
        self.ensure_one()
        if not self.spt_id:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": self.spt_id.display_name,
            "res_model": "erp.service.spt",
            "res_id": self.spt_id.id,
            "view_mode": "form",
            "target": "current",
        }

    def _scope_correction_task(self):
        self.ensure_one()
        spt = self.spt_id
        if not spt:
            return self.env["project.task"]
        return spt.primary_task_id or spt.all_task_ids[:1]

    def _scope_correction_project(self):
        self.ensure_one()
        spt = self.spt_id
        if not spt:
            return self.env["project.project"]
        return spt.source_project_id or spt.all_project_ids[:1]
