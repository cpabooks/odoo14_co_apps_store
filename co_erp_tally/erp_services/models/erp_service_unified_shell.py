# -*- coding: utf-8 -*-
"""Shared relational navigation + quick actions for CPT hierarchy forms (L1–L5)."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import erp_service_unified_shell_common as _usc

_CPABOOKS_SHELL_INVOICE_FREQ = _usc._CPABOOKS_SHELL_INVOICE_FREQ
_cpabooks_shell_safe_action = _usc._cpabooks_shell_safe_action
_cpabooks_shell_form_or_list_action = _usc._cpabooks_shell_form_or_list_action
_cpabooks_shell_activity_action_domain_tasks = _usc._cpabooks_shell_activity_action_domain_tasks
_cpabooks_shell_lvl_caption = _usc._cpabooks_shell_lvl_caption
_cpabooks_shell_hierarchy_defaults = _usc._cpabooks_shell_hierarchy_defaults
_cpabooks_shell_activity_create_defaults = _usc._cpabooks_shell_activity_create_defaults
_cpabooks_shell_task_create_defaults = _usc._cpabooks_shell_task_create_defaults
_cpabooks_shell_merge_action_context = _usc._cpabooks_shell_merge_action_context
_cpabooks_shell_open_create_wizard = _usc._cpabooks_shell_open_create_wizard
_cpabooks_shell_open_activity_form = _usc._cpabooks_shell_open_activity_form
_cpabooks_shell_open_task_create_form = _usc._cpabooks_shell_open_task_create_form
_cpabooks_shell_assign_lvl_nav = _usc._cpabooks_shell_assign_lvl_nav
_L1 = _usc.CPABOOKS_SHELL_L1_CRM_LABEL
_L2 = _usc.CPABOOKS_SHELL_L2_PROJECT_LABEL
_L3 = _usc.CPABOOKS_SHELL_L3_TASK_LABEL
_L4 = _usc.CPABOOKS_SHELL_L4_CONT_REGISTER_LABEL
_L5 = _usc.CPABOOKS_SHELL_L5_CONT_ORDER_LABEL
_L6 = _usc.CPABOOKS_SHELL_L6_ACTIVITY_LABEL


class ResPartnerCategory(models.Model):
    _inherit = "res.partner.category"

    erp_service_contract_ids = fields.One2many(
        "erp.service.contract",
        "customer_group_id",
        string="CPT Cont. Registers",
    )
    cpabooks_shell_register_count = fields.Integer(string="CPT Cont. Registers", compute="_compute_cpabooks_shell_rollups")
    cpabooks_shell_project_count = fields.Integer(string="Projects", compute="_compute_cpabooks_shell_rollups")
    cpabooks_shell_task_count = fields.Integer(string="L5 Task", compute="_compute_cpabooks_shell_rollups")
    cpabooks_shell_activity_count = fields.Integer(string="Activities", compute="_compute_cpabooks_shell_rollups")
    cpabooks_shell_cont_order_count = fields.Integer(string="Cont. Orders", compute="_compute_cpabooks_shell_rollups")
    cpabooks_shell_crm_count = fields.Integer(string="CRM", compute="_compute_cpabooks_shell_rollups")
    cpabooks_shell_lvl_nav_l1 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l2 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l3 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l4 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l5 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l6 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_due_total = fields.Monetary(
        string="Due (sum)",
        compute="_compute_cpabooks_shell_rollups",
        currency_field="cpabooks_shell_currency_id",
    )
    cpabooks_shell_currency_id = fields.Many2one("res.currency", compute="_compute_cpabooks_shell_rollups")

    cpabooks_shell_nav_project_id = fields.Many2one("project.project", string="Shell project", compute="_compute_cpabooks_shell_nav")
    cpabooks_shell_nav_task_id = fields.Many2one("project.task", string="Shell task", compute="_compute_cpabooks_shell_nav")
    cpabooks_shell_nav_contract_id = fields.Many2one("erp.service.contract", string="Shell CPT", compute="_compute_cpabooks_shell_nav")

    cpabooks_shell_contract_initiated = fields.Date(
        related="cpabooks_shell_nav_contract_id.contract_initiated_date", readonly=True, string="Cont. initiated"
    )
    cpabooks_shell_contract_start = fields.Date(
        related="cpabooks_shell_nav_contract_id.contract_start_date", readonly=True, string="Cont. starting"
    )
    cpabooks_shell_contract_expiry = fields.Date(
        related="cpabooks_shell_nav_contract_id.contract_expiry_date", readonly=True, string="Cont. ending"
    )
    cpabooks_shell_contract_renewal = fields.Date(
        related="cpabooks_shell_nav_contract_id.renewal_date", readonly=True, string="Cont. renewal"
    )
    cpabooks_shell_invoice_frequency = fields.Selection(
        selection=_CPABOOKS_SHELL_INVOICE_FREQ,
        related="cpabooks_shell_nav_contract_id.invoice_frequency",
        readonly=True,
        string="Invoice frequency",
    )
    cpabooks_shell_scope_id = fields.Many2one(
        related="cpabooks_shell_nav_contract_id.contract_scope_id", readonly=True, string="Scope name"
    )
    cpabooks_shell_crm_lead_id = fields.Many2one(related="cpabooks_shell_nav_contract_id.crm_lead_id", readonly=True)
    cpabooks_shell_contract_status = fields.Selection(related="cpabooks_shell_nav_contract_id.contract_status", readonly=True)
    cpabooks_shell_assigned_id = fields.Many2one(
        "res.users",
        related="cpabooks_shell_nav_contract_id.assigned_user_id",
        readonly=True,
        string="Assigned to",
    )
    cpabooks_shell_contract_amount = fields.Monetary(
        related="cpabooks_shell_nav_contract_id.contract_amount",
        readonly=True,
        currency_field="cpabooks_shell_currency_id",
    )
    cpabooks_shell_invoice_value = fields.Monetary(
        related="cpabooks_shell_nav_contract_id.invoice_value",
        readonly=True,
        currency_field="cpabooks_shell_currency_id",
    )
    cpabooks_shell_paid_amount = fields.Monetary(
        related="cpabooks_shell_nav_contract_id.paid_amount",
        readonly=True,
        currency_field="cpabooks_shell_currency_id",
    )

    @api.depends(
        "erp_service_contract_ids",
        "erp_service_contract_ids.project_ids",
        "erp_service_contract_ids.source_project_id",
        "erp_service_contract_ids.all_task_ids",
        "erp_service_contract_ids.due_amount",
        "erp_service_contract_ids.currency_id",
        "erp_service_contract_ids.billing_line_ids",
    )
    def _compute_cpabooks_shell_rollups(self):
        Activity = self.env["mail.activity"].sudo().with_context(active_test=False)
        for cat in self:
            contracts = cat.erp_service_contract_ids
            projects = contracts.mapped("project_ids") | contracts.mapped("source_project_id")
            tasks = contracts.mapped("all_task_ids")
            cat.cpabooks_shell_register_count = len(contracts)
            cat.cpabooks_shell_project_count = len(projects.filtered(lambda p: p))
            cat.cpabooks_shell_task_count = len(tasks)
            cat.cpabooks_shell_cont_order_count = len(contracts.mapped("billing_line_ids"))
            cat.cpabooks_shell_crm_count = len(contracts.mapped("crm_lead_id").filtered(lambda lead: lead))
            dom = _cpabooks_shell_activity_action_domain_tasks(tasks.ids) if tasks else [("id", "=", 0)]
            cat.cpabooks_shell_activity_count = Activity.search_count(dom)
            cat.cpabooks_shell_due_total = sum(contracts.mapped("due_amount"))
            cur = contracts[:1].currency_id or contracts[:1].company_id.currency_id or cat.env.company.currency_id
            cat.cpabooks_shell_currency_id = cur

    @api.depends(
        "cpabooks_shell_register_count",
        "cpabooks_shell_project_count",
        "cpabooks_shell_task_count",
        "cpabooks_shell_activity_count",
        "cpabooks_shell_cont_order_count",
        "cpabooks_shell_crm_count",
    )
    def _compute_cpabooks_shell_lvl_nav_captions(self):
        for cat in self:
            _cpabooks_shell_assign_lvl_nav(
                cat,
                crm=cat.cpabooks_shell_crm_count,
                register=cat.cpabooks_shell_register_count,
                cont_order=cat.cpabooks_shell_cont_order_count,
                project=cat.cpabooks_shell_project_count,
                task=cat.cpabooks_shell_task_count,
                activity=cat.cpabooks_shell_activity_count,
            )

    @api.depends(
        "erp_service_contract_ids",
        "erp_service_contract_ids.primary_project_id",
        "erp_service_contract_ids.all_task_ids",
    )
    def _compute_cpabooks_shell_nav(self):
        for cat in self:
            contracts = cat.erp_service_contract_ids
            c0 = contracts[:1]
            cat.cpabooks_shell_nav_contract_id = c0
            proj = c0.primary_project_id or contracts.mapped("project_ids")[:1] or contracts.mapped("source_project_id")[:1]
            cat.cpabooks_shell_nav_project_id = proj[:1] if proj else self.env["project.project"]
            tasks = contracts.mapped("all_task_ids")
            cat.cpabooks_shell_nav_task_id = tasks[:1] if tasks else self.env["project.task"]

    def action_cpabooks_shell_open_l1_crm(self):
        self.ensure_one()
        leads = self.erp_service_contract_ids.mapped("crm_lead_id").filtered(lambda lead: lead)
        return _cpabooks_shell_form_or_list_action(leads, "crm.crm_lead_action_pipeline", _(_L1))

    def action_cpabooks_shell_open_l1_group(self):
        self.ensure_one()
        return _cpabooks_shell_form_or_list_action(self, "co_erp_tally.erp_service_customer_group_action", _("CPT Group"))

    def action_cpabooks_shell_open_l2_register(self):
        self.ensure_one()
        return _cpabooks_shell_form_or_list_action(
            self.erp_service_contract_ids,
            "co_erp_tally.erp_service_contract_register_action",
            _(_L4),
        )

    def action_cpabooks_shell_open_l3_project(self):
        self.ensure_one()
        contracts = self.erp_service_contract_ids
        projects = contracts.mapped("project_ids") | contracts.mapped("source_project_id")
        return _cpabooks_shell_form_or_list_action(
            projects.filtered(lambda p: p),
            "project.open_view_project_all",
            _(_L2),
        )

    def action_cpabooks_shell_open_l4_task(self):
        self.ensure_one()
        tasks = self.erp_service_contract_ids.mapped("all_task_ids")
        return _cpabooks_shell_form_or_list_action(tasks, "project.action_view_task", _(_L3))

    def action_cpabooks_shell_open_l5_activity(self):
        self.ensure_one()
        tasks = self.erp_service_contract_ids.mapped("all_task_ids")
        action = _cpabooks_shell_safe_action(
            self.env,
            "co_erp_tally.mail_activity_all_action",
            raise_if_not_found=False,
        )
        action = action.read()[0] if action else {
            "type": "ir.actions.act_window",
            "name": _(_L6),
            "res_model": "mail.activity",
            "view_mode": "tree,form,pivot,graph",
        }
        action["domain"] = _cpabooks_shell_activity_action_domain_tasks(tasks.ids) if tasks else [("id", "=", 0)]
        return action

    def action_cpabooks_shell_open_cont_orders(self):
        self.ensure_one()
        lines = self.erp_service_contract_ids.mapped("billing_line_ids")
        return _cpabooks_shell_form_or_list_action(
            lines,
            "co_erp_tally.erp_service_contract_line_action",
            _(_L5),
        )

    def action_cpabooks_shell_stat_registers(self):
        return self.action_cpabooks_shell_open_l2_register()

    def action_cpabooks_shell_stat_projects(self):
        return self.action_cpabooks_shell_open_l3_project()

    def action_cpabooks_shell_stat_tasks(self):
        return self.action_cpabooks_shell_open_l4_task()

    def action_cpabooks_shell_stat_activities(self):
        return self.action_cpabooks_shell_open_l5_activity()

    def action_cpabooks_shell_create_activity(self):
        self.ensure_one()
        task = self.cpabooks_shell_nav_task_id
        if not task:
            raise UserError(_("Create a task under a CPT in this group first, or open a CPT register."))
        return task.action_cpabooks_shell_create_activity()

    def action_cpabooks_shell_create_task(self):
        self.ensure_one()
        return _cpabooks_shell_open_create_wizard(self, "task")

    def action_cpabooks_shell_create_project(self):
        self.ensure_one()
        contract = self.cpabooks_shell_nav_contract_id
        if not contract:
            raise UserError(_("Create a CPT register for this group first."))
        return contract.action_create_project()

    def action_cpabooks_shell_create_register(self):
        self.ensure_one()
        return _cpabooks_shell_open_create_wizard(self, "cpt_register")

    def action_cpabooks_shell_create_group(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("CPT Group"),
            "res_model": "res.partner.category",
            "view_mode": "form",
            "target": "current",
        }


class ErpServiceContract(models.Model):
    _inherit = "erp.service.contract"

    cpabooks_shell_project_count = fields.Integer(
        string="Projects",
        compute="_compute_cpabooks_shell_counts",
    )
    cpabooks_shell_task_count = fields.Integer(
        string="L5 Task",
        compute="_compute_cpabooks_shell_counts",
    )
    cpabooks_shell_activity_count = fields.Integer(
        string="Activities",
        compute="_compute_cpabooks_shell_counts",
    )
    cpabooks_shell_cont_order_count = fields.Integer(
        string="Cont. Orders",
        compute="_compute_cpabooks_shell_counts",
    )
    cpabooks_shell_crm_count = fields.Integer(string="CRM", compute="_compute_cpabooks_shell_counts")
    cpabooks_shell_lvl_nav_l1 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l2 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l3 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l4 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l5 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l6 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)

    cpabooks_shell_nav_group_id = fields.Many2one(
        "res.partner.category",
        related="customer_group_id",
        string="Shell group",
    )
    cpabooks_shell_nav_project_id = fields.Many2one(
        "project.project",
        related="primary_project_id",
        string="Shell project",
    )
    cpabooks_shell_nav_task_id = fields.Many2one(
        "project.task",
        related="primary_task_id",
        string="Shell task",
    )

    @api.depends("all_project_ids", "all_task_ids", "linked_activity_ids", "billing_line_ids", "crm_lead_id")
    def _compute_cpabooks_shell_counts(self):
        for contract in self:
            contract.cpabooks_shell_project_count = len(contract.all_project_ids)
            contract.cpabooks_shell_task_count = len(contract.all_task_ids)
            contract.cpabooks_shell_activity_count = len(contract.linked_activity_ids)
            contract.cpabooks_shell_cont_order_count = len(contract.billing_line_ids)
            contract.cpabooks_shell_crm_count = 1 if contract.crm_lead_id else 0

    @api.depends(
        "cpabooks_shell_project_count",
        "cpabooks_shell_task_count",
        "cpabooks_shell_activity_count",
        "cpabooks_shell_cont_order_count",
        "cpabooks_shell_crm_count",
    )
    def _compute_cpabooks_shell_lvl_nav_captions(self):
        for contract in self:
            _cpabooks_shell_assign_lvl_nav(
                contract,
                crm=contract.cpabooks_shell_crm_count,
                register=1,
                cont_order=contract.cpabooks_shell_cont_order_count,
                project=contract.cpabooks_shell_project_count,
                task=contract.cpabooks_shell_task_count,
                activity=contract.cpabooks_shell_activity_count,
            )

    def action_cpabooks_shell_open_l1_crm(self):
        self.ensure_one()
        if self.crm_lead_id:
            return _cpabooks_shell_form_or_list_action(self.crm_lead_id, "crm.crm_lead_action_pipeline", _(_L1))
        return _cpabooks_shell_form_or_list_action(self.env["crm.lead"], "crm.crm_lead_action_pipeline", _(_L1))

    def action_cpabooks_shell_open_l1_group(self):
        self.ensure_one()
        if not self.customer_group_id:
            return _cpabooks_shell_form_or_list_action(
                self.env["res.partner.category"],
                "co_erp_tally.erp_service_customer_group_action",
                _("CPT Group"),
            )
        return _cpabooks_shell_form_or_list_action(
            self.customer_group_id,
            "co_erp_tally.erp_service_customer_group_action",
            _("CPT Group"),
        )

    def action_cpabooks_shell_open_l2_register(self):
        return _cpabooks_shell_form_or_list_action(self, "co_erp_tally.erp_service_contract_register_action", _(_L4))

    def action_cpabooks_shell_open_l3_project(self):
        self.ensure_one()
        projects = self.project_ids | self.source_project_id
        return _cpabooks_shell_form_or_list_action(
            projects.filtered(lambda p: p),
            "project.open_view_project_all",
            _(_L2),
        )

    def action_cpabooks_shell_open_source_project(self):
        self.ensure_one()
        return _cpabooks_shell_form_or_list_action(
            self.source_project_id,
            "project.open_view_project_all",
            _(_L2),
        )

    def action_cpabooks_shell_open_shell_customer(self):
        self.ensure_one()
        return _cpabooks_shell_form_or_list_action(
            self.customer_id,
            "contacts.action_contacts",
            _("Customer"),
        )

    def action_cpabooks_shell_open_l4_task(self):
        self.ensure_one()
        return _cpabooks_shell_form_or_list_action(self.all_task_ids, "project.action_view_task", _(_L3))

    def action_open_l5_contract_tasks(self):
        self.ensure_one()
        tasks = self.task_ids or self.all_task_ids
        return _cpabooks_shell_form_or_list_action(tasks, "project.action_view_task", self.l5_contract_name or _(_L3))

    def _cpt_zero_task_service_values(self, tasks):
        """Clear task amounts; do not change unselected tasks."""
        if not tasks:
            return True
        tasks.with_context(
            skip_task_period_amount_sync=True,
            skip_erp_service_rollup=True,
            skip_fill_missing_cont=True,
            skip_registration_documents=True,
            skip_task_progress_refresh=True,
            skip_forecast_line_sync=True,
            skip_task_to_cpt_freq=True,
        ).write({
            "service_monthly_amount": 0.0,
            "service_quarterly_amount": 0.0,
            "service_yearly_amount": 0.0,
            "service_amount": 0.0,
            "amount": 0.0,
        })
        return True

    def action_cpt_zero_selected_task_values(self):
        self.ensure_one()
        raw_ids = self.env.context.get("cpt_zero_task_ids") or []
        try:
            wanted = {int(i) for i in raw_ids}
        except (TypeError, ValueError):
            wanted = set()
        if wanted:
            selected = self.task_ids.filtered(lambda task: task.id in wanted)
        else:
            selected = self.task_ids.filtered("cpt_zero_select")
        if not selected:
            raise UserError(_("Tick Select on the tasks whose amounts should become zero."))
        self._cpt_zero_task_service_values(selected)
        return True

    def action_cpt_zero_all_task_values(self):
        self.ensure_one()
        tasks = self.task_ids
        if not tasks:
            raise UserError(_("There are no contract tasks to reset."))
        self._cpt_zero_task_service_values(tasks)
        return True

    def action_cpabooks_shell_open_l5_activity(self):
        self.ensure_one()
        return self.action_open_activities()

    def action_cpabooks_shell_open_cont_orders(self):
        return self.action_open_billing_lines()

    def action_cpabooks_shell_stat_projects(self):
        return self.action_open_projects()

    def action_cpabooks_shell_stat_tasks(self):
        return self.action_open_tasks()

    def action_cpabooks_shell_stat_activities(self):
        return self.action_open_activities()

    def action_cpabooks_shell_stat_invoices(self):
        return self.action_open_invoices()

    def action_cpabooks_shell_create_activity(self):
        self.ensure_one()
        return _cpabooks_shell_open_activity_form(self)

    def action_cpabooks_shell_create_task(self):
        self.ensure_one()
        return _cpabooks_shell_open_create_wizard(self, "task")

    def action_cpabooks_shell_create_project(self):
        return self.action_create_project()

    def action_cpabooks_shell_create_register(self):
        self.ensure_one()
        return _cpabooks_shell_open_create_wizard(self, "cpt_register")

    def action_cpabooks_shell_create_group(self):
        self.ensure_one()
        if self.customer_group_id:
            return self.customer_group_id.action_cpabooks_shell_open_l1_group()
        return {
            "type": "ir.actions.act_window",
            "name": _("CPT Group"),
            "res_model": "res.partner.category",
            "view_mode": "form",
            "target": "current",
        }

    def action_cpabooks_convert_to(self, target_type):
        """Open create wizard prefilled from this CPT register (L1–L6 hierarchy)."""
        self.ensure_one()
        valid = {
            "crm",
            "project",
            "task",
            "cpt_register",
            "cpt_cont_order",
            "cpt_invoice",
            "cpt_payment",
            "invoice",
            "activity",
        }
        if target_type not in valid:
            raise UserError(_("Unknown convert target: %s") % target_type)
        if target_type == "cpt_register":
            raise UserError(_("Already on a CPT register."))
        if target_type == "cpt_cont_order":
            return self.action_cpabooks_cpt_convert_to("cpt_cont_order")
        if target_type in ("cpt_invoice", "cpt_payment", "invoice"):
            cpt_target = "cpt_invoice" if target_type in ("cpt_invoice", "invoice") else "cpt_payment"
            return self.action_cpabooks_cpt_convert_to(cpt_target)
        return _cpabooks_shell_open_create_wizard(self, target_type)


class ProjectTask(models.Model):
    _inherit = "project.task"

    cpabooks_shell_cont_order_count = fields.Integer(compute="_compute_cpabooks_shell_cont_order_count")
    cpabooks_shell_crm_count = fields.Integer(string="CRM", compute="_compute_cpabooks_shell_crm_count")
    cpabooks_shell_activity_count = fields.Integer(string="Activities", compute="_compute_cpabooks_shell_activity_count")
    cpabooks_shell_task_count = fields.Integer(string="Tasks", compute="_compute_cpabooks_shell_task_count")
    cpabooks_shell_stat_project_count = fields.Integer(
        string="Projects", compute="_compute_cpabooks_shell_stat_project_count"
    )
    cpabooks_shell_project_count = fields.Integer(
        string="Projects", compute="_compute_cpabooks_shell_stat_project_count"
    )
    cpabooks_shell_cpt_count = fields.Integer(string="CPT Registers", compute="_compute_erp_project_cpt_count")
    cpabooks_shell_register_count = fields.Integer(
        string="CPT Registers", compute="_compute_erp_project_cpt_count"
    )
    erp_project_cpt_count = fields.Integer(string="CPT Registers", compute="_compute_erp_project_cpt_count")
    cpabooks_shell_lvl_nav_l1 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l2 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l3 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l4 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l5 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l6 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)

    cpabooks_shell_nav_contract_id = fields.Many2one(
        "erp.service.contract",
        compute="_compute_cpabooks_shell_nav_contract",
        inverse="_inverse_cpabooks_shell_nav_contract_task",
        store=True,
        string="Shell CPT",
    )
    cpabooks_shell_invoice_frequency = fields.Selection(
        selection=_CPABOOKS_SHELL_INVOICE_FREQ,
        string="Invoice frequency",
        store=True,
        readonly=False,
    )
    # Schedule End is stored on the task (not only CPT-related), so Inv. Frequency
    # Monthly/Quarterly/… always drives what the form shows.
    erp_schedule_end_date = fields.Date(
        string="End Date",
        help="Start + Inv. Frequency period − 1 day. Same as Due Date.",
        copy=False,
    )
    erp_schedule_duration_days = fields.Integer(
        string="Duration (days)",
        compute="_compute_erp_schedule_duration",
        store=True,
    )
    erp_schedule_duration_formula = fields.Char(
        string="Formula",
        compute="_compute_erp_schedule_duration",
    )
    cpabooks_shell_contract_initiated = fields.Date(
        string="Cont. initiated",
        compute="_compute_cpabooks_shell_contract_dates_shell",
        inverse="_inverse_cpabooks_shell_contract_initiated",
    )
    cpabooks_shell_contract_start = fields.Date(
        string="Cont. starting",
        compute="_compute_cpabooks_shell_contract_dates_shell",
        inverse="_inverse_cpabooks_shell_contract_start",
    )
    cpabooks_shell_contract_expiry = fields.Date(
        string="Cont. ending",
        compute="_compute_cpabooks_shell_contract_dates_shell",
        inverse="_inverse_cpabooks_shell_contract_expiry",
    )
    cpabooks_shell_contract_renewal = fields.Date(
        string="Cont. renewal",
        compute="_compute_cpabooks_shell_contract_dates_shell",
        inverse="_inverse_cpabooks_shell_contract_renewal",
    )
    cpabooks_shell_crm_lead_id = fields.Many2one(related="crm_id", readonly=True)
    next_action = fields.Text(string="Next Action")

    @api.depends(
        "date_start",
        "erp_schedule_end_date",
        "date_deadline",
        "cpabooks_shell_invoice_frequency",
    )
    def _compute_erp_schedule_duration(self):
        freq_labels = dict(_CPABOOKS_SHELL_INVOICE_FREQ)
        for task in self:
            start = fields.Date.to_date(task.date_start) if task.date_start else False
            end = False
            if task.erp_schedule_end_date:
                end = fields.Date.to_date(task.erp_schedule_end_date)
            elif task.date_deadline:
                end = fields.Date.to_date(task.date_deadline)
            if start and end and end >= start:
                days = (end - start).days + 1
                freq = freq_labels.get(task.cpabooks_shell_invoice_frequency) or ""
                task.erp_schedule_duration_days = days
                task.erp_schedule_duration_formula = _(
                    "%(start)s → %(end)s = %(days)s days%(freq)s"
                ) % {
                    "start": fields.Date.to_string(start),
                    "end": fields.Date.to_string(end),
                    "days": days,
                    "freq": (" (%s)" % freq) if freq else "",
                }
            else:
                task.erp_schedule_duration_days = 0
                task.erp_schedule_duration_formula = False

    def _cpabooks_shell_task_resolve_nav_contract(self):
        self.ensure_one()
        c = self.service_contract_id or self.linked_cpt_ids[:1]
        if not c and self.parent_id:
            c = self.parent_id.service_contract_id or self.parent_id.linked_cpt_ids[:1]
        if not c and self.project_id:
            proj = self.project_id
            c = proj.service_contract_id
            if not c:
                from_tasks = proj.task_ids.mapped("service_contract_id") | proj.task_ids.mapped("linked_cpt_ids")
                c = from_tasks[:1]
        return c

    def _cpabooks_shell_task_shell_contract(self):
        """CPT for schedule sync: prefer Primary/nav CPT, then any with dates."""
        self.ensure_one()
        Contract = self.env["erp.service.contract"]
        c_nav = self._cpabooks_shell_task_resolve_nav_contract()
        if c_nav:
            return c_nav
        pool = (self.service_contract_id | self.linked_cpt_ids).filtered(lambda r: r)
        for cand in pool:
            if cand.contract_start_date or cand.contract_expiry_date or cand.contract_initiated_date:
                return cand
        return pool[:1] if pool else Contract

    def _cpabooks_shell_task_schedule_contracts(self):
        """All CPTs that should receive Start/End/Due when task schedule changes."""
        self.ensure_one()
        contracts = self.service_contract_id | self.linked_cpt_ids
        c_nav = self._cpabooks_shell_task_resolve_nav_contract()
        if c_nav:
            contracts |= c_nav
        return contracts.filtered(lambda r: r)

    def _sync_cpt_schedule_dates(self, start, end, frequency=None):
        """Write Start/End/Due (+ Inv. Frequency) on linked CPTs together."""
        self.ensure_one()
        start = fields.Date.to_date(start) if start else False
        end = fields.Date.to_date(end) if end else False
        if not start or not end:
            return
        write_vals = {
            "contract_start_date": start,
            "contract_expiry_date": end,
            "contract_due_date": end,
        }
        if frequency:
            write_vals["invoice_frequency"] = frequency
        contracts = self._cpabooks_shell_task_schedule_contracts()
        if contracts:
            contracts.with_context(
                skip_erp_service_rollup=True,
                skip_profile_link_sync=True,
                skip_cpt_freq_to_tasks=True,
                skip_budget_income_sync=True,
            ).write(write_vals)

    def _cpabooks_shell_task_project_schedule_defaults(self):
        self.ensure_one()
        if not self.project_id:
            return {}
        return _usc._cpabooks_shell_task_project_schedule(
            self.project_id,
            task=self,
            scope=self.contract_scope_id,
        )

    @api.depends(
        "service_contract_id",
        "service_contract_id.contract_initiated_date",
        "service_contract_id.contract_start_date",
        "service_contract_id.contract_expiry_date",
        "service_contract_id.renewal_date",
        "linked_cpt_ids",
        "linked_cpt_ids.contract_initiated_date",
        "linked_cpt_ids.contract_start_date",
        "linked_cpt_ids.contract_expiry_date",
        "linked_cpt_ids.renewal_date",
        "parent_id",
        "parent_id.service_contract_id",
        "parent_id.linked_cpt_ids",
        "project_id",
        "project_id.service_contract_id",
        "project_id.service_contract_id.contract_initiated_date",
        "project_id.service_contract_id.contract_start_date",
        "project_id.service_contract_id.contract_expiry_date",
        "project_id.service_contract_id.renewal_date",
        "project_id.task_ids",
        "project_id.task_ids.service_contract_id",
        "project_id.task_ids.linked_cpt_ids",
        "contract_scope_id",
        "date_start",
        "erp_schedule_end_date",
    )
    def _compute_cpabooks_shell_contract_dates_shell(self):
        for task in self:
            c = task._cpabooks_shell_task_shell_contract()
            if c and (c.contract_initiated_date or c.contract_start_date or c.contract_expiry_date):
                task.cpabooks_shell_contract_initiated = c.contract_initiated_date
                task.cpabooks_shell_contract_start = c.contract_start_date
                # Prefer task schedule End (Inv. Frequency) over stale CPT quarterly end.
                if task.erp_schedule_end_date:
                    expiry = fields.Date.to_date(task.erp_schedule_end_date)
                else:
                    expiry = c.contract_expiry_date
                    if c.contract_start_date and expiry:
                        expiry = c._normalize_term_end(c.contract_start_date, expiry)
                task.cpabooks_shell_contract_expiry = expiry
                task.cpabooks_shell_contract_renewal = c.renewal_date
            elif task.erp_schedule_end_date or task.date_start:
                task.cpabooks_shell_contract_initiated = False
                task.cpabooks_shell_contract_start = (
                    fields.Date.to_date(task.date_start) if task.date_start else False
                )
                task.cpabooks_shell_contract_expiry = (
                    fields.Date.to_date(task.erp_schedule_end_date)
                    if task.erp_schedule_end_date
                    else False
                )
                task.cpabooks_shell_contract_renewal = False
            elif task.project_id:
                sched = task._cpabooks_shell_task_project_schedule_defaults()
                task.cpabooks_shell_contract_initiated = sched.get("initiated")
                task.cpabooks_shell_contract_start = sched.get("start")
                task.cpabooks_shell_contract_expiry = sched.get("expiry")
                task.cpabooks_shell_contract_renewal = sched.get("renewal")
            else:
                task.cpabooks_shell_contract_initiated = False
                task.cpabooks_shell_contract_start = False
                task.cpabooks_shell_contract_expiry = False
                task.cpabooks_shell_contract_renewal = False

    def _inverse_cpabooks_shell_contract_initiated(self):
        for task in self:
            c = task._cpabooks_shell_task_shell_contract()
            if c:
                c.contract_initiated_date = task.cpabooks_shell_contract_initiated

    def _inverse_cpabooks_shell_contract_start(self):
        for task in self:
            c = task._cpabooks_shell_task_shell_contract()
            if not c:
                continue
            start = (
                fields.Date.to_date(task.cpabooks_shell_contract_start)
                if task.cpabooks_shell_contract_start
                else False
            )
            end = task._schedule_term_end(start) if start else False
            write_vals = {"contract_start_date": start}
            if end:
                write_vals["contract_expiry_date"] = end
                write_vals["contract_due_date"] = end
            c.write(write_vals)

    def _inverse_cpabooks_shell_contract_expiry(self):
        for task in self:
            start = fields.Date.to_date(task.date_start) if task.date_start else False
            end = (
                fields.Date.to_date(task.cpabooks_shell_contract_expiry)
                if task.cpabooks_shell_contract_expiry
                else False
            )
            if start and end and end < start:
                end = task._schedule_term_end(start) or end
            if end:
                task.with_context(skip_schedule_term_sync=True).write({
                    "erp_schedule_end_date": end,
                    "date_deadline": end,
                })
            if start and end:
                task._sync_cpt_schedule_dates(
                    start, end, frequency=task.cpabooks_shell_invoice_frequency
                )

    @api.onchange("cpabooks_shell_contract_expiry", "erp_schedule_end_date")
    def _onchange_cpabooks_shell_contract_expiry_due(self):
        """Due Date follows End Date (start + Inv. Frequency − 1 day)."""
        for task in self:
            end = task.erp_schedule_end_date or task.cpabooks_shell_contract_expiry
            if end:
                end = fields.Date.to_date(end)
                task.erp_schedule_end_date = end
                task.cpabooks_shell_contract_expiry = end
                task.date_deadline = end

    def _schedule_term_end(self, start, frequency=None):
        """End date from Start using Inv. Frequency (start + N months − 1 day)."""
        if not start:
            return False
        start = fields.Date.to_date(start)
        Contract = self.env["erp.service.contract"]
        freq = frequency
        if not freq and len(self) == 1:
            freq = self.cpabooks_shell_invoice_frequency or (
                self._get_task_invoice_frequency() if hasattr(self, "_get_task_invoice_frequency") else False
            )
        freq = freq or "yearly"
        return Contract._get_contract_end_date(start, freq)

    def _schedule_one_year_end(self, start):
        return self._schedule_term_end(start)

    def _apply_schedule_term_on_record(self, start, frequency=None):
        """Set End/Due from Start + Inv. Frequency − 1 day (Monthly = 1 calendar month)."""
        self.ensure_one()
        start = fields.Date.to_date(start) if start else False
        if not start:
            return False
        end = self._schedule_term_end(start, frequency=frequency)
        if not end:
            return False
        self.cpabooks_shell_contract_start = start
        self.erp_schedule_end_date = end
        self.cpabooks_shell_contract_expiry = end
        self.date_deadline = end
        return end

    @api.onchange("date_start")
    def _onchange_date_start_one_year_term(self):
        """Schedule Start Date drives End/Due: start + Inv. Frequency − 1 day."""
        for task in self:
            if not task.date_start:
                continue
            task._apply_schedule_term_on_record(task.date_start)

    def write(self, vals):
        vals = dict(vals)
        skip = self.env.context.get("skip_schedule_term_sync")
        freq_in_vals = vals.get("cpabooks_shell_invoice_frequency")
        if vals.get("erp_schedule_end_date") and not skip:
            end = fields.Date.to_date(vals["erp_schedule_end_date"])
            vals.setdefault("date_deadline", end)
        if vals.get("date_start") and not skip:
            start = fields.Date.to_date(vals["date_start"])
            if len(self) > 1:
                res = True
                for task in self:
                    res = task.write(vals) and res
                return res
            freq = freq_in_vals or self.cpabooks_shell_invoice_frequency
            end = self._schedule_term_end(start, frequency=freq)
            if end:
                vals.setdefault("date_deadline", end)
                vals["erp_schedule_end_date"] = end
            result = super().write(vals)
            if end:
                self._sync_cpt_schedule_dates(start, end, frequency=freq)
            return result
        result = super().write(vals)
        # Frequency change without Start change: recompute End/Due (fixes Quarterly→Monthly).
        if not skip and freq_in_vals and "date_start" not in vals:
            Contract = self.env["erp.service.contract"]
            for task in self:
                start = fields.Date.to_date(task.date_start) if task.date_start else False
                if not start:
                    continue
                end = Contract._get_contract_end_date(start, task.cpabooks_shell_invoice_frequency)
                if not end:
                    continue
                task.with_context(skip_schedule_term_sync=True).write({
                    "date_deadline": end,
                    "erp_schedule_end_date": end,
                })
                task._sync_cpt_schedule_dates(
                    start, end, frequency=task.cpabooks_shell_invoice_frequency
                )
        elif (
            not skip
            and vals.get("erp_schedule_end_date")
            and "date_start" not in vals
            and not freq_in_vals
        ):
            for task in self:
                start = fields.Date.to_date(task.date_start) if task.date_start else False
                end = fields.Date.to_date(task.erp_schedule_end_date) if task.erp_schedule_end_date else False
                if start and end:
                    task._sync_cpt_schedule_dates(
                        start, end, frequency=task.cpabooks_shell_invoice_frequency
                    )
        return result

    def _inverse_cpabooks_shell_contract_renewal(self):
        for task in self:
            c = task._cpabooks_shell_task_shell_contract()
            if c:
                c.renewal_date = task.cpabooks_shell_contract_renewal

    def _inverse_cpabooks_shell_invoice_frequency(self):
        """Task Inv. Frequency / Cont. Amount no longer auto-push to CPT.

        CPT amounts: use Load task info. CPT Inv. Frequency: edit manually.
        Tasks may keep different frequencies independently.
        """
        return

    @api.depends(
        "service_contract_id",
        "linked_cpt_ids",
        "project_id",
        "project_id.service_contract_id",
        "project_id.task_ids",
        "project_id.task_ids.service_contract_id",
        "project_id.task_ids.linked_cpt_ids",
        "parent_id",
        "parent_id.service_contract_id",
        "parent_id.linked_cpt_ids",
        "cpabooks_shell_nav_contract_id",
    )
    def _compute_cpabooks_shell_nav_contract(self):
        for task in self:
            current = task.cpabooks_shell_nav_contract_id
            pool = task.service_contract_id | task.linked_cpt_ids
            if current and current in pool:
                task.cpabooks_shell_nav_contract_id = current
            else:
                task.cpabooks_shell_nav_contract_id = task._cpabooks_shell_task_resolve_nav_contract()

    def _inverse_cpabooks_shell_nav_contract_task(self):
        link_ctx = dict(
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_erp_linked_cpt_from_primary=True,
        )
        for task in self:
            contract = task.cpabooks_shell_nav_contract_id
            if not contract:
                continue
            if task.service_contract_id != contract:
                task.with_context(**link_ctx).write({"service_contract_id": contract.id})
            elif contract not in task.linked_cpt_ids:
                task.with_context(**link_ctx).write({"linked_cpt_ids": [(4, contract.id)]})
            if task.project_id:
                updates = {}
                if not contract.source_project_id:
                    updates["source_project_id"] = task.project_id.id
                partner = task.partner_id or task.project_id.partner_id
                if partner and not contract.customer_id:
                    updates["customer_id"] = partner.commercial_partner_id.id or partner.id
                if updates:
                    contract.with_context(
                        skip_profile_link_sync=True,
                        skip_erp_service_rollup=True,
                    ).write(updates)


    @api.depends(
        "service_contract_id",
        "linked_cpt_ids",
        "service_contract_id.billing_line_ids",
        "linked_cpt_ids.billing_line_ids",
    )
    def _compute_cpabooks_shell_cont_order_count(self):
        Line = self.env["erp.service.contract.line"]
        task_contracts = {}
        all_contract_ids = set()
        for task in self:
            contracts = task.service_contract_id | task.linked_cpt_ids
            task_contracts[task.id] = contracts.ids
            all_contract_ids.update(contracts.ids)
        per_contract = {}
        if all_contract_ids:
            for row in Line.read_group(
                [("contract_id", "in", list(all_contract_ids))],
                ["contract_id"],
                ["contract_id"],
                lazy=False,
            ):
                cid = row["contract_id"][0]
                per_contract[cid] = row.get("__count") or row.get("contract_id_count") or 0
        for task in self:
            cids = task_contracts.get(task.id, [])
            task.cpabooks_shell_cont_order_count = sum(per_contract.get(cid, 0) for cid in cids)

    @api.depends("crm_id", "project_id", "project_id.crm_lead_id", "project_id.crm_id")
    def _compute_cpabooks_shell_crm_count(self):
        Lead = self.env["crm.lead"]
        has_project_id = "project_id" in Lead._fields
        projects_to_search = {
            task.project_id.id
            for task in self
            if task.project_id and has_project_id
        }
        leads_by_project = {}
        if projects_to_search:
            for lead in Lead.search([("project_id", "in", list(projects_to_search))]):
                pid = lead.project_id.id
                leads_by_project.setdefault(pid, Lead.browse())
                leads_by_project[pid] |= lead
        for task in self:
            leads = Lead.browse()
            if "crm_id" in task._fields and task.crm_id:
                leads |= task.crm_id
            project = task.project_id
            if project:
                if project.crm_lead_id:
                    leads |= project.crm_lead_id
                if "crm_id" in project._fields and project.crm_id:
                    leads |= project.crm_id
                if has_project_id:
                    leads |= leads_by_project.get(project.id, Lead.browse())
            task.cpabooks_shell_crm_count = len(leads)

    @api.depends("all_activity_ids")
    def _compute_cpabooks_shell_activity_count(self):
        for task in self:
            task.cpabooks_shell_activity_count = len(task.all_activity_ids)

    @api.depends("child_ids")
    def _compute_cpabooks_shell_task_count(self):
        for task in self:
            task.cpabooks_shell_task_count = len(task.child_ids)

    @api.depends("project_id")
    def _compute_cpabooks_shell_stat_project_count(self):
        for task in self:
            count = 1 if task.project_id else 0
            task.cpabooks_shell_stat_project_count = count
            task.cpabooks_shell_project_count = count

    @api.depends("service_contract_id", "linked_cpt_ids")
    def _compute_erp_project_cpt_count(self):
        for task in self:
            contracts = task.service_contract_id | task.linked_cpt_ids
            count = len(contracts)
            task.erp_project_cpt_count = count
            task.cpabooks_shell_cpt_count = count
            task.cpabooks_shell_register_count = count

    @api.depends(
        "service_contract_id",
        "linked_cpt_ids",
        "project_id",
        "project_id.task_ids",
        "service_activity_count",
        "cpabooks_shell_cont_order_count",
    )
    def _compute_cpabooks_shell_lvl_nav_captions(self):
        for task in self:
            n_register = len(task.service_contract_id | task.linked_cpt_ids)
            n_project = 1 if task.project_id else 0
            n_task = len(task.project_id.task_ids) if task.project_id else 1
            _cpabooks_shell_assign_lvl_nav(
                task,
                crm=task.cpabooks_shell_crm_count,
                register=n_register,
                cont_order=task.cpabooks_shell_cont_order_count,
                project=n_project,
                task=n_task,
                activity=task.service_activity_count,
            )

    def action_cpabooks_shell_open_l1_crm(self):
        return self.action_cpabooks_shell_stat_crm()

    def action_cpabooks_shell_open_l1_group(self):
        self.ensure_one()
        g = self.customer_group_id
        if not g:
            return _cpabooks_shell_form_or_list_action(
                self.env["res.partner.category"],
                "co_erp_tally.erp_service_customer_group_action",
                _("CPT Group"),
            )
        return g.action_cpabooks_shell_open_l1_group()

    def action_cpabooks_shell_open_l2_register(self):
        self.ensure_one()
        c = self.cpabooks_shell_nav_contract_id
        if not c:
            return _cpabooks_shell_form_or_list_action(
                self.env["erp.service.contract"],
                "co_erp_tally.erp_service_contract_register_action",
                _(_L4),
            )
        return c.action_cpabooks_shell_open_l2_register()

    def action_cpabooks_shell_open_l3_project(self):
        self.ensure_one()
        if not self.project_id:
            return _cpabooks_shell_form_or_list_action(
                self.env["project.project"],
                "project.open_view_project_all",
                _(_L2),
            )
        return _cpabooks_shell_form_or_list_action(self.project_id, "project.open_view_project_all", _(_L2))

    def action_cpabooks_shell_open_l4_task(self):
        return _cpabooks_shell_form_or_list_action(self, "project.action_view_task", _(_L3))

    def action_cpabooks_shell_tree_open_form(self):
        """Open task form in a dialog so CPT popup stays behind for edit."""
        self.ensure_one()
        view = self.env.ref(
            "co_erp_tally.view_project_task_form_cpabooks_unified_shell",
            raise_if_not_found=False,
        )
        if not view:
            view = self.env.ref("project.view_task_form2", raise_if_not_found=False)
        return {
            "type": "ir.actions.act_window",
            "name": _("Edit Task"),
            "res_model": "project.task",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(view.id, "form")] if view else [(False, "form")],
            "target": "new",
            "context": dict(self.env.context),
        }

    def action_cpabooks_shell_unlink_from_cpt(self):
        """Remove task from CPT Contract Tasks (detach only). Persist so Forecast return does not re-link."""
        for task in self:
            contract = task.service_contract_id
            if not contract:
                if "linked_cpt_ids" in task._fields and task.linked_cpt_ids:
                    task.with_context(
                        skip_erp_service_rollup=True,
                        skip_erp_linked_cpt_from_primary=True,
                    ).write({"linked_cpt_ids": [(5, 0, 0)]})
                continue
            contract._shell_detach_tasks_from_contract([task.id])
        # Drop Forecast rows for these tasks so closing CPT → Forecast does not look like a rollback
        if self.ids and "erp.forecast" in self.env:
            self.env["erp.forecast"]._unlink_forecast_lines_for_tasks(self)
        # True → FormController reloads CPT datapoint so Save cannot re-link via stale task_ids
        return True

    def action_cpabooks_shell_open_l5_activity(self):
        self.ensure_one()
        action = _cpabooks_shell_safe_action(
            self.env,
            "co_erp_tally.mail_activity_all_action",
            raise_if_not_found=False,
        )
        action = action.read()[0] if action else {
            "type": "ir.actions.act_window",
            "name": _(_L6),
            "res_model": "mail.activity",
            "view_mode": "tree,form,pivot,graph",
        }
        action["domain"] = _cpabooks_shell_activity_action_domain_tasks(self.ids)
        return _cpabooks_shell_merge_action_context(action, _cpabooks_shell_activity_create_defaults(self))

    def action_cpabooks_shell_open_cont_orders(self):
        self.ensure_one()
        contracts = self.service_contract_id | self.linked_cpt_ids
        Line = self.env["erp.service.contract.line"]
        lines = Line.search([("contract_id", "in", contracts.ids)]) if contracts else Line.browse()
        return _cpabooks_shell_form_or_list_action(
            lines,
            "co_erp_tally.erp_service_contract_line_action",
            _(_L5),
        )

    def action_cpabooks_shell_stat_project(self):
        return self.action_cpabooks_shell_open_l3_project()

    def action_cpabooks_shell_stat_cpt(self):
        return self.action_cpabooks_shell_open_l2_register()

    def action_cpabooks_shell_stat_activities(self):
        return self.action_cpabooks_shell_open_l5_activity()

    def action_cpabooks_shell_stat_crm(self):
        self.ensure_one()
        Lead = self.env["crm.lead"]
        leads = Lead.browse()
        if "crm_id" in self._fields and self.crm_id:
            leads |= self.crm_id
        if self.project_id:
            if self.project_id.crm_lead_id:
                leads |= self.project_id.crm_lead_id
            if "crm_id" in self.project_id._fields and self.project_id.crm_id:
                leads |= self.project_id.crm_id
            if "project_id" in Lead._fields:
                leads |= Lead.search([("project_id", "=", self.project_id.id)])
        return _cpabooks_shell_form_or_list_action(
            leads,
            "crm.crm_lead_action_pipeline",
            _("CRM"),
        )

    def action_cpabooks_shell_stat_tasks(self):
        self.ensure_one()
        tasks = self.child_ids
        if not tasks and self.project_id:
            tasks = self.project_id.task_ids.filtered(lambda t: t.id != self.id)
        return _cpabooks_shell_form_or_list_action(tasks, "project.action_view_task", _(_L3))

    def action_cpabooks_shell_stat_cpts(self):
        return self.action_cpabooks_shell_stat_cpt()

    def action_cpabooks_shell_create_activity(self):
        self.ensure_one()
        return _cpabooks_shell_open_activity_form(self)

    def action_cpabooks_shell_create_task(self):
        """Create another task on the same project (same behaviour as on the project form)."""
        self.ensure_one()
        if self.project_id:
            return self.project_id.action_cpabooks_shell_create_task()
        return _cpabooks_shell_open_task_create_form(self.env, self)

    def action_cpabooks_shell_create_project(self):
        self.ensure_one()
        if not self.project_id:
            return _cpabooks_shell_form_or_list_action(
                self.env["project.project"],
                "project.open_view_project_all",
                _(_L2),
            )
        return self.project_id.action_cpabooks_shell_create_project()

    def action_cpabooks_shell_create_register(self):
        self.ensure_one()
        return _cpabooks_shell_open_create_wizard(self, "cpt_register")

    def _cpabooks_shell_task_contract_or_raise(self):
        self.ensure_one()
        c = self._cpabooks_shell_task_shell_contract()
        if not c:
            raise UserError(_("No CPT register linked to this task. Please set 'Primary CPT' first."))
        return c

    def _sync_schedule_dates_from_contract(self, contract):
        vals = {}
        if contract.contract_start_date:
            vals["date_start"] = contract.contract_start_date
        if contract.contract_expiry_date:
            vals["date_deadline"] = contract.contract_expiry_date
            vals["erp_schedule_end_date"] = contract.contract_expiry_date
        if vals:
            self.with_context(skip_schedule_term_sync=True).write(vals)
        return True

    def action_reset_contract_dates_today(self):
        self.ensure_one()
        contract = self._cpabooks_shell_task_contract_or_raise()
        res = contract.action_reset_contract_dates_today()
        self._sync_schedule_dates_from_contract(contract)
        return res

    def action_reset_contract_dates_cy(self):
        self.ensure_one()
        contract = self._cpabooks_shell_task_contract_or_raise()
        res = contract.action_reset_contract_dates_cy()
        self._sync_schedule_dates_from_contract(contract)
        return res

    def action_reset_contract_dates_ly(self):
        self.ensure_one()
        contract = self._cpabooks_shell_task_contract_or_raise()
        res = contract.action_reset_contract_dates_ly()
        self._sync_schedule_dates_from_contract(contract)
        return res

    def action_reset_contract_dates_next(self):
        self.ensure_one()
        contract = self._cpabooks_shell_task_contract_or_raise()
        res = contract.action_reset_contract_dates_next()
        self._sync_schedule_dates_from_contract(contract)
        return res

    def action_cpabooks_shell_create_group(self):
        self.ensure_one()
        if self.customer_group_id:
            return self.customer_group_id.action_cpabooks_shell_open_l1_group()
        action = _cpabooks_shell_safe_action(self.env, "co_erp_tally.erp_service_customer_group_action").read()[0]
        action.update({"view_mode": "form", "views": [(False, "form")], "target": "current"})
        return action

    def action_cpabooks_convert_to(self, target_type):
        """Open create wizard prefilled from this task (CPT L1–L4 + legacy L1–L7)."""
        self.ensure_one()
        valid = {
            "crm",
            "project",
            "task",
            "cpt_register",
            "cpt_cont_order",
            "cpt_invoice",
            "cpt_payment",
            "invoice",
            "activity",
        }
        if target_type not in valid:
            raise UserError(_("Unknown convert target: %s") % target_type)
        if target_type == "task":
            return self.action_cpabooks_shell_create_task()
        if target_type in ("cpt_invoice", "cpt_payment", "invoice"):
            contract = self.service_contract_id or self.linked_cpt_ids[:1]
            if not contract:
                raise UserError(_("Create a CPT register on this task before opening invoices or receipts."))
            cpt_target = "cpt_invoice" if target_type in ("cpt_invoice", "invoice") else "cpt_payment"
            return contract.action_cpabooks_cpt_convert_to(cpt_target)
        return _cpabooks_shell_open_create_wizard(self, target_type)


class MailActivity(models.Model):
    _inherit = "mail.activity"

    cpabooks_shell_cont_order_count = fields.Integer(compute="_compute_cpabooks_shell_cont_order_count")
    cpabooks_shell_lvl_nav_l1 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l2 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l3 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l4 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l5 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l6 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)

    cpabooks_shell_contract_id = fields.Many2one(
        "erp.service.contract",
        compute="_compute_cpabooks_shell_contract",
        string="Shell CPT",
    )
    cpabooks_shell_scope_id = fields.Many2one(
        related="cpabooks_shell_contract_id.contract_scope_id",
        readonly=True,
        string="Primary scope",
    )
    cpabooks_shell_contract_initiated = fields.Date(related="cpabooks_shell_contract_id.contract_initiated_date", readonly=True)
    cpabooks_shell_contract_start = fields.Date(related="cpabooks_shell_contract_id.contract_start_date", readonly=True)
    cpabooks_shell_contract_expiry = fields.Date(related="cpabooks_shell_contract_id.contract_expiry_date", readonly=True)
    cpabooks_shell_contract_renewal = fields.Date(related="cpabooks_shell_contract_id.renewal_date", readonly=True)
    cpabooks_shell_invoice_frequency = fields.Selection(
        selection=_CPABOOKS_SHELL_INVOICE_FREQ,
        related="cpabooks_shell_contract_id.invoice_frequency",
        readonly=True,
    )
    cpabooks_shell_contract_status = fields.Selection(related="cpabooks_shell_contract_id.contract_status", readonly=True)
    cpabooks_shell_assigned_id = fields.Many2one(related="cpabooks_shell_contract_id.assigned_user_id", readonly=True)
    cpabooks_shell_crm_lead_id = fields.Many2one(related="cpabooks_shell_contract_id.crm_lead_id", readonly=True)
    erp_partners_partner_id = fields.Many2one(
        related="erp_customer_id.erp_partners_partner_id",
        string="Partner's Partner",
        readonly=True,
    )

    @api.depends("erp_task_id", "erp_task_id.service_contract_id", "erp_task_id.linked_cpt_ids", "task_id", "task_id.service_contract_id", "task_id.linked_cpt_ids")
    def _compute_cpabooks_shell_contract(self):
        for activity in self:
            task = activity.task_id if "task_id" in activity._fields and activity.task_id else activity.erp_task_id
            activity.cpabooks_shell_contract_id = (
                task.service_contract_id or task.linked_cpt_ids[:1] if task else self.env["erp.service.contract"]
            )

    @api.depends(
        "task_id",
        "task_id.service_contract_id",
        "task_id.linked_cpt_ids",
        "task_id.service_contract_id.billing_line_ids",
        "task_id.linked_cpt_ids.billing_line_ids",
        "erp_task_id",
        "erp_task_id.service_contract_id",
        "erp_task_id.linked_cpt_ids",
        "erp_task_id.service_contract_id.billing_line_ids",
        "erp_task_id.linked_cpt_ids.billing_line_ids",
    )
    def _compute_cpabooks_shell_cont_order_count(self):
        Line = self.env["erp.service.contract.line"]
        for activity in self:
            task = activity._cpabooks_shell_primary_task()
            if not task:
                activity.cpabooks_shell_cont_order_count = 0
                continue
            contracts = task.service_contract_id | task.linked_cpt_ids
            activity.cpabooks_shell_cont_order_count = Line.search_count(
                [("contract_id", "in", contracts.ids)]
            ) if contracts else 0

    @api.depends(
        "task_id",
        "task_id.service_contract_id",
        "task_id.linked_cpt_ids",
        "task_id.project_id",
        "task_id.project_id.task_ids",
        "task_id.all_activity_ids",
        "erp_task_id",
        "erp_task_id.service_contract_id",
        "erp_task_id.linked_cpt_ids",
        "erp_task_id.project_id",
        "erp_task_id.project_id.task_ids",
        "erp_task_id.all_activity_ids",
        "cpabooks_shell_cont_order_count",
        "res_model",
        "res_id",
    )
    def _compute_cpabooks_shell_lvl_nav_captions(self):
        for activity in self:
            task = activity._cpabooks_shell_primary_task()
            if not task:
                _cpabooks_shell_assign_lvl_nav(activity)
                continue
            n_register = len(task.service_contract_id | task.linked_cpt_ids)
            n_project = 1 if task.project_id else 0
            n_task = len(task.project_id.task_ids) if task.project_id else 1
            _cpabooks_shell_assign_lvl_nav(
                activity,
                crm=task.cpabooks_shell_crm_count,
                register=n_register,
                cont_order=activity.cpabooks_shell_cont_order_count,
                project=n_project,
                task=n_task,
                activity=len(task.all_activity_ids),
            )

    def _cpabooks_shell_primary_task(self):
        self.ensure_one()
        if "task_id" in self._fields and self.task_id:
            return self.task_id
        if self.erp_task_id:
            return self.erp_task_id
        if self.res_model == "project.task" and self.res_id:
            return self.env["project.task"].browse(self.res_id).exists()[:1]
        return self.env["project.task"]

    def action_cpabooks_shell_open_l1_crm(self):
        self.ensure_one()
        task = self._cpabooks_shell_primary_task()
        if task:
            return task.action_cpabooks_shell_stat_crm()
        return _cpabooks_shell_form_or_list_action(self.env["crm.lead"], "crm.crm_lead_action_pipeline", _(_L1))

    def action_cpabooks_shell_open_l1_group(self):
        self.ensure_one()
        task = self._cpabooks_shell_primary_task()
        g = task.customer_group_id if task else self.env["res.partner.category"]
        if not g:
            return _cpabooks_shell_form_or_list_action(
                self.env["res.partner.category"],
                "co_erp_tally.erp_service_customer_group_action",
                _("CPT Group"),
            )
        return g.action_cpabooks_shell_open_l1_group()

    def action_cpabooks_shell_open_l2_register(self):
        self.ensure_one()
        c = self.cpabooks_shell_contract_id
        if not c:
            return _cpabooks_shell_form_or_list_action(
                self.env["erp.service.contract"],
                "co_erp_tally.erp_service_contract_register_action",
                _(_L4),
            )
        return c.action_cpabooks_shell_open_l2_register()

    def action_cpabooks_shell_open_l3_project(self):
        self.ensure_one()
        task = self._cpabooks_shell_primary_task()
        proj = task.project_id if task else (self.project_id if "project_id" in self._fields else False)
        if not proj:
            return _cpabooks_shell_form_or_list_action(
                self.env["project.project"],
                "project.open_view_project_all",
                _(_L2),
            )
        return _cpabooks_shell_form_or_list_action(proj, "project.open_view_project_all", _(_L2))

    def action_cpabooks_shell_open_l4_task(self):
        self.ensure_one()
        self._cpabooks_shell_sync_linked_task_from_activity()
        task = self._cpabooks_shell_primary_task()
        if not task:
            return _cpabooks_shell_form_or_list_action(
                self.env["project.task"],
                "project.action_view_task",
                _(_L3),
            )
        return _cpabooks_shell_form_or_list_action(task, "project.action_view_task", _(_L3))

    def action_cpabooks_shell_open_shell_customer(self):
        self.ensure_one()
        customer = self.erp_customer_id
        if not customer and "partner_id" in self._fields:
            customer = self.partner_id
        return _cpabooks_shell_form_or_list_action(customer, "contacts.action_contacts", _("Customer"))

    def action_cpabooks_shell_open_l5_activity(self):
        return _cpabooks_shell_form_or_list_action(self, "co_erp_tally.mail_activity_all_action", _(_L6))

    def action_cpabooks_shell_open_cont_orders(self):
        self.ensure_one()
        task = self._cpabooks_shell_primary_task()
        if not task:
            return _cpabooks_shell_form_or_list_action(
                self.env["erp.service.contract.line"],
                "co_erp_tally.erp_service_contract_line_action",
                _(_L5),
            )
        contracts = task.service_contract_id | task.linked_cpt_ids
        Line = self.env["erp.service.contract.line"]
        lines = Line.search([("contract_id", "in", contracts.ids)]) if contracts else Line.browse()
        return _cpabooks_shell_form_or_list_action(
            lines,
            "co_erp_tally.erp_service_contract_line_action",
            _(_L5),
        )

    def action_cpabooks_shell_stat_task(self):
        return self.action_cpabooks_shell_open_l4_task()

    def action_cpabooks_shell_stat_cpt(self):
        return self.action_cpabooks_shell_open_l2_register()

    def action_cpabooks_shell_create_activity(self):
        self.ensure_one()
        return _cpabooks_shell_open_activity_form(self)

    def action_cpabooks_shell_create_task(self):
        self.ensure_one()
        return _cpabooks_shell_open_create_wizard(self, "task")

    def action_cpabooks_shell_create_project(self):
        self.ensure_one()
        project = self.project_id if "project_id" in self._fields and self.project_id else self._cpabooks_shell_primary_task().project_id
        if not project:
            return self.env["project.project"].action_cpabooks_shell_create_register()
        return project.action_cpabooks_shell_create_project()

    def action_cpabooks_shell_create_register(self):
        self.ensure_one()
        return _cpabooks_shell_open_create_wizard(self, "cpt_register")

    def action_cpabooks_shell_create_group(self):
        self.ensure_one()
        task = self._cpabooks_shell_primary_task()
        if task and task.customer_group_id:
            return task.customer_group_id.action_cpabooks_shell_open_l1_group()
        action = _cpabooks_shell_safe_action(self.env, "co_erp_tally.erp_service_customer_group_action").read()[0]
        action.update({"view_mode": "form", "views": [(False, "form")], "target": "current"})
        return action

    def action_cpabooks_convert_to(self, target_type):
        """Open create wizard prefilled from this activity (Create L1–L7)."""
        self.ensure_one()
        valid = {
            "crm",
            "project",
            "task",
            "cpt_register",
            "cpt_cont_order",
            "invoice",
            "activity",
        }
        if target_type not in valid:
            raise UserError(_("Unknown convert target: %s") % target_type)
        return _cpabooks_shell_open_create_wizard(self, target_type)


class ErpServiceContractLine(models.Model):
    _inherit = "erp.service.contract.line"

    cpabooks_shell_lvl_nav_l1 = fields.Char(related="contract_id.cpabooks_shell_lvl_nav_l1", readonly=True)
    cpabooks_shell_lvl_nav_l2 = fields.Char(related="contract_id.cpabooks_shell_lvl_nav_l2", readonly=True)
    cpabooks_shell_lvl_nav_l3 = fields.Char(related="contract_id.cpabooks_shell_lvl_nav_l3", readonly=True)
    cpabooks_shell_lvl_nav_l4 = fields.Char(related="contract_id.cpabooks_shell_lvl_nav_l4", readonly=True)
    cpabooks_shell_lvl_nav_l5 = fields.Char(related="contract_id.cpabooks_shell_lvl_nav_l5", readonly=True)
    cpabooks_shell_lvl_nav_l6 = fields.Char(related="contract_id.cpabooks_shell_lvl_nav_l6", readonly=True)
    cpabooks_shell_cont_order_task_id = fields.Many2one(
        "project.task",
        related="contract_id.primary_task_id",
        readonly=True,
        string="L5 Task",
    )
    cpabooks_shell_cont_order_scope_id = fields.Many2one(
        "erp.service.contract.scope",
        related="contract_id.contract_scope_id",
        readonly=False,
        string="Scope name",
    )
    cpabooks_shell_cont_order_status = fields.Selection(
        related="contract_id.contract_status",
        readonly=True,
        string="Status",
    )
    cpabooks_shell_cont_order_assigned_id = fields.Many2one(
        related="contract_id.assigned_user_id",
        readonly=True,
        string="Assigned to",
    )
    cpabooks_shell_cont_order_initiated = fields.Date(
        related="contract_id.contract_initiated_date",
        readonly=True,
        string="Cont. initiated",
    )
    cpabooks_shell_cont_order_start = fields.Date(
        related="contract_id.contract_start_date",
        readonly=True,
        string="Cont. starting",
    )
    cpabooks_shell_cont_order_expiry = fields.Date(
        related="contract_id.contract_expiry_date",
        readonly=True,
        string="Cont. ending",
    )
    cpabooks_shell_cont_order_renewal = fields.Date(
        related="contract_id.renewal_date",
        readonly=True,
        string="Cont. renewal",
    )
    cpabooks_shell_cont_order_contract_amount = fields.Monetary(
        related="contract_id.contract_amount",
        readonly=True,
        currency_field="currency_id",
        string="Contract amount",
    )
    cpabooks_shell_cont_order_invoice_value = fields.Monetary(
        related="contract_id.invoice_value",
        readonly=True,
        currency_field="currency_id",
        string="Invoice value",
    )
    cpabooks_shell_cont_order_paid = fields.Monetary(
        related="contract_id.paid_amount",
        readonly=True,
        currency_field="currency_id",
        string="Total paid",
    )
    cpabooks_shell_cont_order_due = fields.Monetary(
        related="contract_id.due_amount",
        readonly=True,
        currency_field="currency_id",
        string="Total due",
    )

    def _cpabooks_shell_cont_order_host(self):
        self.ensure_one()
        return self.contract_id

    def action_cpabooks_shell_open_l1_crm(self):
        return self._cpabooks_shell_cont_order_host().action_cpabooks_shell_open_l1_crm()

    def action_cpabooks_shell_open_l1_group(self):
        return self._cpabooks_shell_cont_order_host().action_cpabooks_shell_open_l1_group()

    def action_cpabooks_shell_open_l2_register(self):
        return self._cpabooks_shell_cont_order_host().action_cpabooks_shell_open_l2_register()

    def action_cpabooks_shell_open_l3_project(self):
        return self._cpabooks_shell_cont_order_host().action_cpabooks_shell_open_l3_project()

    def action_cpabooks_shell_open_l4_task(self):
        return self._cpabooks_shell_cont_order_host().action_cpabooks_shell_open_l4_task()

    def action_cpabooks_shell_open_l5_activity(self):
        return self._cpabooks_shell_cont_order_host().action_cpabooks_shell_open_l5_activity()

    def action_cpabooks_shell_open_cont_orders(self):
        return self._cpabooks_shell_cont_order_host().action_cpabooks_shell_open_cont_orders()

    def action_cpabooks_shell_create_activity(self):
        """Open Schedule Activity from Cont. Order with customer/scope/task prefilled."""
        self.ensure_one()
        return _cpabooks_shell_open_activity_form(self)

    def action_cpabooks_shell_create_task(self):
        return self._cpabooks_shell_cont_order_host().action_cpabooks_shell_create_task()

    def action_cpabooks_shell_create_project(self):
        return self._cpabooks_shell_cont_order_host().action_cpabooks_shell_create_project()

    def action_cpabooks_shell_create_register(self):
        return self._cpabooks_shell_cont_order_host().action_cpabooks_shell_create_register()

    def action_cpabooks_convert_to(self, target_type):
        """Open create wizard prefilled from this cont order (L1–L6 hierarchy)."""
        self.ensure_one()
        valid = {
            "crm",
            "project",
            "task",
            "cpt_register",
            "cpt_cont_order",
            "cpt_invoice",
            "cpt_payment",
            "invoice",
            "activity",
        }
        if target_type not in valid:
            raise UserError(_("Unknown convert target: %s") % target_type)
        if target_type == "cpt_cont_order":
            raise UserError(_("Already on a cont order."))
        if target_type == "cpt_register":
            return self.action_cpabooks_cpt_line_convert_to("cpt_register")
        if target_type in ("cpt_invoice", "cpt_payment", "invoice"):
            cpt_target = "cpt_invoice" if target_type in ("cpt_invoice", "invoice") else "cpt_payment"
            return self.action_cpabooks_cpt_line_convert_to(cpt_target)
        return _cpabooks_shell_open_create_wizard(self, target_type)


class ProjectProject(models.Model):
    _inherit = "project.project"

    def action_cpabooks_shell_create_task(self):
        self.ensure_one()
        return _cpabooks_shell_open_task_create_form(self.env, self)

    def action_cpabooks_convert_to(self, target_type):
        if target_type == "task":
            return self.action_cpabooks_shell_create_task()
        return super().action_cpabooks_convert_to(target_type)


class CrmLead(models.Model):
    _inherit = "crm.lead"

    cpabooks_shell_lvl_nav_l1 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l2 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l3 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l4 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l5 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l6 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_cont_order_count = fields.Integer(
        string="Cont. Orders", compute="_compute_cpabooks_shell_crm_extra_counts"
    )
    cpabooks_shell_activity_count = fields.Integer(
        string="Activities", compute="_compute_cpabooks_shell_crm_extra_counts"
    )

    def _cpabooks_shell_crm_contracts(self):
        self.ensure_one()
        return self.env["erp.service.contract"].search([("crm_lead_id", "=", self.id)])

    def _cpabooks_shell_crm_projects(self):
        self.ensure_one()
        Project = self.env["project.project"]
        projects = Project.search([("crm_lead_id", "=", self.id)])
        if "crm_id" in Project._fields:
            projects |= Project.search([("crm_id", "=", self.id)])
        return projects

    def _cpabooks_shell_crm_tasks(self):
        self.ensure_one()
        Task = self.env["project.task"]
        if "crm_id" in Task._fields:
            return Task.search([("crm_id", "=", self.id)])
        projects = self._cpabooks_shell_crm_projects()
        contracts = self._cpabooks_shell_crm_contracts()
        return Task.search([
            "|",
            ("project_id", "in", projects.ids),
            ("service_contract_id", "in", contracts.ids),
        ])

    @api.depends("erp_service_contract_count", "erp_service_project_count", "erp_service_task_count")
    def _compute_cpabooks_shell_crm_extra_counts(self):
        Line = self.env["erp.service.contract.line"]
        Activity = self.env["mail.activity"]
        for lead in self:
            contracts = lead._cpabooks_shell_crm_contracts()
            lead.cpabooks_shell_cont_order_count = Line.search_count(
                [("contract_id", "in", contracts.ids)]
            ) if contracts else 0
            tasks = lead._cpabooks_shell_crm_tasks()
            lead.cpabooks_shell_activity_count = Activity.search_count(
                _cpabooks_shell_activity_action_domain_tasks(tasks.ids)
            ) if tasks else 0

    @api.depends(
        "erp_service_contract_count",
        "erp_service_project_count",
        "erp_service_task_count",
        "cpabooks_shell_cont_order_count",
        "cpabooks_shell_activity_count",
    )
    def _compute_cpabooks_shell_lvl_nav_captions(self):
        for lead in self:
            _cpabooks_shell_assign_lvl_nav(
                lead,
                crm=1,
                register=lead.erp_service_contract_count,
                cont_order=lead.cpabooks_shell_cont_order_count,
                project=lead.erp_service_project_count,
                task=lead.erp_service_task_count,
                activity=lead.cpabooks_shell_activity_count,
            )

    def action_cpabooks_shell_open_l1_crm(self):
        return _cpabooks_shell_form_or_list_action(self, "crm.crm_lead_action_pipeline", _(_L1))

    def action_cpabooks_shell_open_l3_project(self):
        self.ensure_one()
        return _cpabooks_shell_form_or_list_action(
            self._cpabooks_shell_crm_projects(),
            "project.open_view_project_all",
            _(_L2),
        )

    def action_cpabooks_shell_open_l4_task(self):
        self.ensure_one()
        return _cpabooks_shell_form_or_list_action(
            self._cpabooks_shell_crm_tasks(),
            "project.action_view_task",
            _(_L3),
        )

    def action_cpabooks_shell_open_l2_register(self):
        self.ensure_one()
        return _cpabooks_shell_form_or_list_action(
            self._cpabooks_shell_crm_contracts(),
            "co_erp_tally.erp_service_contract_register_action",
            _(_L4),
        )

    def action_cpabooks_shell_open_cont_orders(self):
        self.ensure_one()
        contracts = self._cpabooks_shell_crm_contracts()
        lines = self.env["erp.service.contract.line"].search(
            [("contract_id", "in", contracts.ids)]
        ) if contracts else self.env["erp.service.contract.line"]
        return _cpabooks_shell_form_or_list_action(
            lines,
            "co_erp_tally.erp_service_contract_line_action",
            _(_L5),
        )

    def action_cpabooks_shell_open_l5_activity(self):
        self.ensure_one()
        tasks = self._cpabooks_shell_crm_tasks()
        action = _cpabooks_shell_safe_action(
            self.env,
            "co_erp_tally.mail_activity_all_action",
            raise_if_not_found=False,
        )
        action = action.read()[0] if action else {
            "type": "ir.actions.act_window",
            "name": _(_L6),
            "res_model": "mail.activity",
            "view_mode": "tree,form,pivot,graph",
        }
        action["domain"] = _cpabooks_shell_activity_action_domain_tasks(tasks.ids) if tasks else [("id", "=", 0)]
        return action


class ActivityTimesheetLine(models.Model):
    _inherit = "activity.timesheet.line"

    project_id = fields.Many2one(
        "project.project",
        string="Project Name",
        compute="_compute_activity_task_project",
        store=True,
        readonly=True,
    )
    task_id = fields.Many2one(
        "project.task",
        string="Task",
        compute="_compute_activity_task_project",
        store=True,
        readonly=True,
    )
    plan_time = fields.Float(string="Est Time", default=1.0)

    @api.depends(
        "activity_id",
        "activity_id.project_id",
        "activity_id.task_id",
        "activity_id.erp_project_id",
        "activity_id.erp_task_id",
    )
    def _compute_activity_task_project(self):
        for rec in self:
            act = rec.activity_id
            rec.project_id = False
            rec.task_id = False
            if not act:
                continue
            rec.project_id = (
                getattr(act, "erp_project_id", False)
                or getattr(act, "project_id", False)
                or False
            )
            rec.task_id = (
                getattr(act, "erp_task_id", False)
                or getattr(act, "task_id", False)
                or False
            )


class IrUiViewProjectTaskNextAction(models.Model):
    _inherit = "ir.ui.view"

    def _check_xml(self):
        if "project.task" in self.mapped("model") and "project.task" in self.env:
            task = self.env["project.task"]
            if "next_action" not in task._fields:
                field = fields.Text(string="Next Action")
                field.name = "next_action"
                task._add_field("next_action", field)
                try:
                    field.setup_full(self.env.registry["project.task"])
                except Exception:
                    pass
        return super()._check_xml()
